"""The export of a whole band: one ZIP archive that a board member downloads.

The archive holds `fanfare.json`, every record of the band; `agenda.ics`, its
events; the files as they were uploaded; and `README.txt`, which describes the
rest. It holds what the board reads in the app, nothing more. The server
prepares it in the background, keeps it a few days in the private bucket, then
deletes it.
"""

import asyncio
import json
import logging
import re
import shutil
import tempfile
import zipfile
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import PurePosixPath
from typing import IO, Any
from uuid import UUID

from sqlalchemy import exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.formatting import Day
from fanfaron.hidden_events import WITH_DRAFT_EVENTS
from fanfaron.i18n import DEFAULT_LOCALE, Msg, Param
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    Attendance,
    BandExport,
    BandExportStatus,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventOrganizer,
    EventSetlist,
    Expense,
    ExpenseAttachment,
    ExpenseCategory,
    Fanfare,
    Instrument,
    Invoice,
    Musician,
    Part,
    PartInstrumentLink,
    Piece,
    PieceArranger,
    PieceAttachment,
    Pupitre,
    Setlist,
    SetlistItem,
    User,
)
from fanfaron.models.fanfare import FEATURE_TOGGLES
from fanfaron.services.billing import paris_today
from fanfaron.services.calendar import build_fanfare_calendar
from fanfaron.services.cover import day_start
from fanfaron.services.email import Mail, localize_texts, render_html, send_mail
from fanfaron.services.notification_kinds import BAND_EXPORT_READY
from fanfaron.services.notifications import notify_musicians, recipient_locale
from fanfaron.services.roster import has_left
from fanfaron.services.storage import Storage, private_files, public_files
from fanfaron.services.visibility import (
    visible_identity,
    visible_logistics,
    visible_name,
)
from fanfaron.team_time import PARIS

logger = logging.getLogger(__name__)

FORMAT = "fanfaron-band-export"
FORMAT_VERSION = 1
KEPT_FOR = timedelta(days=7)
"""How long an archive stays downloadable."""
GIVEN_UP_AFTER = timedelta(hours=1)
"""An export still being prepared after this has failed: its worker died or
hit its time limit, which is shorter."""
MEDIA_TYPE = "application/zip"
_NAME_LENGTH = 100
_UNSAFE = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]+')
_SUFFIX_LENGTH = 10
_CHUNK = 1024 * 1024
# The date ZIP gives the stored files: the one of the export, known only when
# the archive is written, matters to nobody.
_ZIP_TIME = (1980, 1, 1, 0, 0, 0)
# Names Windows keeps for its devices, whatever their extension.
_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{n}" for n in range(1, 10)),
    *(f"lpt{n}" for n in range(1, 10)),
}
# Already compressed: deflating them again costs time and saves nothing.
_TEXT_TYPES = ("application/json", "text/")


class TooSoon(Exception):
    """The band was already exported today."""

    def __init__(self, retry_after: int) -> None:
        """Say how long to wait."""
        super().__init__("The band was already exported today.")
        self.retry_after = retry_after
        """Seconds until the next day in France."""


def _iso(value: date | datetime | None) -> str | None:
    """A date or a moment as ISO 8601, or None."""
    return value.isoformat() if value else None


def _id(value: UUID | None) -> str | None:
    """A UUID as text, or None."""
    return str(value) if value else None


def _safe(name: str, fallback: str) -> str:
    """A name that is valid as a file name on every system. A long name is
    cut before its extension, so the file still opens."""
    cleaned = _UNSAFE.sub("_", name).strip().lstrip(".").rstrip(". ")
    suffix = PurePosixPath(cleaned).suffix
    if len(suffix) > _SUFFIX_LENGTH:
        suffix = ""

    stem = cleaned.removesuffix(suffix)[: _NAME_LENGTH - len(suffix)].rstrip(". ")
    if not stem:
        return fallback

    if stem.split(".")[0].casefold() in _RESERVED:
        stem = f"_{stem}"

    return stem + suffix


@dataclass(frozen=True)
class ArchiveFile:
    """A stored file to copy into the archive."""

    path: str
    store: Storage
    key: str
    compress: bool = False


class _Layout:
    """The paths in the archive. Two folders or two files never share one."""

    def __init__(self) -> None:
        """An empty archive."""
        self._taken: set[str] = set()
        self.files: list[ArchiveFile] = []

    def _unique(self, path: PurePosixPath) -> str:
        """The path, or the path with a number when it is taken."""
        candidate, number = path, 2
        while str(candidate).casefold() in self._taken:
            candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
            number += 1

        self._taken.add(str(candidate).casefold())
        return str(candidate)

    def folder(self, parent: str, name: str) -> str:
        """A new folder for one record."""
        return self._unique(PurePosixPath(parent, _safe(name, "untitled")))

    def add(
        self,
        folder: str,
        name: str,
        key: str,
        *,
        store: Storage = private_files,
        content_type: str | None = None,
    ) -> str:
        """Put a stored file in a folder, and return its path in the archive."""
        path = self._unique(PurePosixPath(folder, _safe(name, "file")))
        compress = (content_type or "").startswith(_TEXT_TYPES)
        self.files.append(ArchiveFile(path, store, key, compress))
        return path


def _attachment(layout: _Layout, folder: str, row: Any) -> dict[str, Any]:
    """An attached file, copied into the folder of its record."""
    return {
        "name": row.original_name,
        "content_type": row.content_type,
        "path": layout.add(
            folder, row.original_name, row.filename, content_type=row.content_type
        ),
    }


async def _all(session: AsyncSession, statement: Any) -> list[Any]:
    """Every row a query returns."""
    return list((await session.execute(statement)).scalars().all())


def _grouped(rows: list[Any], key: str) -> dict[Any, list[Any]]:
    """Rows sorted by the value of one of their columns."""
    grouped: dict[Any, list[Any]] = defaultdict(list)
    for row in rows:
        grouped[getattr(row, key)].append(row)

    return grouped


def _day(moment: datetime | None) -> str:
    """The day of a moment in France, to start a folder name."""
    return f"{moment.astimezone(PARIS):%Y-%m-%d}" if moment else ""


async def _members(session: AsyncSession, fanfare: Fanfare) -> list[dict[str, Any]]:
    """The band's members as its board sees them. A member who left keeps
    their name and nothing else. Pending invitations are left out."""
    musicians = await _all(
        session,
        select(Musician)
        .options(selectinload(Musician.user))
        .where(
            col(Musician.fanfare_id) == fanfare.id,
        )
        .order_by(col(Musician.created_at)),
    )
    members: list[dict[str, Any]] = []
    for musician in musicians:
        if has_left(musician):
            members.append({"id": str(musician.id), "name": visible_name(musician)})
            continue

        email, phone, _avatar = visible_identity(
            musician, viewer_is_board=True, viewer_user_id=musician.user_id
        )
        cut, size, diet = visible_logistics(
            musician, viewer_is_board=True, viewer_user_id=musician.user_id
        )
        members.append(
            {
                "id": str(musician.id),
                "name": visible_name(musician),
                "role": musician.role.value,
                "instrument_id": _id(musician.primary_instrument_id),
                "joined_at": _iso(musician.created_at),
                "email": email,
                "phone": phone,
                "garment_cut": cut.value if cut else None,
                "garment_size": size.value if size else None,
                "diet": diet.value if diet else None,
            }
        )

    return members


async def _event_groups(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The groups of events, with their notes, organizers and files."""
    groups = await _all(
        session,
        select(EventGroup)
        .where(
            col(EventGroup.fanfare_id) == fanfare.id,
            # A group whose events are all deleted does not show.
            exists().where(col(Event.group_id) == col(EventGroup.id)),
        )
        .order_by(col(EventGroup.created_at))
        .execution_options(**WITH_DRAFT_EVENTS),
    )
    ids = [group.id for group in groups]
    organizers = _grouped(
        await _all(
            session,
            select(EventGroupOrganizer)
            .where(col(EventGroupOrganizer.group_id).in_(ids))
            .order_by(col(EventGroupOrganizer.created_at)),
        ),
        "group_id",
    )
    attachments = _grouped(
        await _all(
            session,
            select(EventGroupAttachment)
            .where(col(EventGroupAttachment.group_id).in_(ids))
            .order_by(col(EventGroupAttachment.position)),
        ),
        "group_id",
    )
    exported = []
    for group in groups:
        files = attachments[group.id]
        folder = layout.folder("groups", group.name) if files else ""
        exported.append(
            {
                "id": str(group.id),
                "name": group.name,
                "notes": group.notes,
                "private_notes": group.private_notes,
                "organizer_ids": [str(row.musician_id) for row in organizers[group.id]],
                "attachments": [_attachment(layout, folder, row) for row in files],
                "created_at": _iso(group.created_at),
                "updated_at": _iso(group.updated_at),
            }
        )

    return exported


async def _events(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The events, with their answers, organizers, setlists and files. The
    board asks for this export, so it holds the drafts too."""
    events = await _all(
        session,
        select(Event)
        .where(col(Event.fanfare_id) == fanfare.id)
        .order_by(col(Event.start_date))
        .execution_options(**WITH_DRAFT_EVENTS),
    )
    ids = [event.id for event in events]
    attendances = _grouped(
        await _all(
            session,
            select(Attendance)
            .where(col(Attendance.event_id).in_(ids))
            .order_by(col(Attendance.created_at)),
        ),
        "event_id",
    )
    organizers = _grouped(
        await _all(
            session,
            select(EventOrganizer)
            .where(col(EventOrganizer.event_id).in_(ids))
            .order_by(col(EventOrganizer.created_at)),
        ),
        "event_id",
    )
    setlists = _grouped(
        await _all(
            session,
            select(EventSetlist)
            .where(col(EventSetlist.event_id).in_(ids))
            .order_by(col(EventSetlist.position)),
        ),
        "event_id",
    )
    attachments = _grouped(
        await _all(
            session,
            select(EventAttachment)
            .where(col(EventAttachment.event_id).in_(ids))
            .order_by(col(EventAttachment.position)),
        ),
        "event_id",
    )
    exported = []
    for event in events:
        files = attachments[event.id]
        folder = (
            layout.folder("events", f"{_day(event.start_date)} {event.name or ''}")
            if files
            else ""
        )
        exported.append(
            {
                "id": str(event.id),
                "name": event.name,
                "type": event.event_type,
                "status": event.confirmation_status,
                "is_draft": event.is_draft,
                "is_public": event.is_public,
                "meal_provided": event.meal_provided,
                "start_date": _iso(event.start_date),
                "end_date": _iso(event.end_date),
                "all_day": event.all_day,
                "location": event.location,
                "gps_lat": event.gps_lat,
                "gps_lon": event.gps_lon,
                "notes": event.notes,
                "private_notes": event.private_notes,
                "group_id": _id(event.group_id),
                "organizer_ids": [str(row.musician_id) for row in organizers[event.id]],
                "setlist_ids": [str(row.setlist_id) for row in setlists[event.id]],
                "attendances": [
                    {
                        "musician_id": str(row.musician_id),
                        "answer": row.status.value,
                        "instrument_id": _id(row.alternate_instrument_id),
                        "comment": row.comment,
                        "updated_at": _iso(row.updated_at),
                    }
                    for row in attendances[event.id]
                ],
                "attachments": [_attachment(layout, folder, row) for row in files],
                "created_at": _iso(event.created_at),
                "updated_at": _iso(event.updated_at),
            }
        )

    return exported


async def _pieces(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The pieces, with their parts and their files."""
    pieces = await _all(
        session,
        select(Piece)
        .where(col(Piece.fanfare_id) == fanfare.id)
        .order_by(col(Piece.title)),
    )
    ids = [piece.id for piece in pieces]
    parts = _grouped(
        await _all(
            session,
            select(Part)
            .where(col(Part.piece_id).in_(ids))
            .order_by(col(Part.created_at)),
        ),
        "piece_id",
    )
    part_instruments = _grouped(
        await _all(
            session,
            select(PartInstrumentLink).where(
                col(PartInstrumentLink.part_id).in_(
                    [part.id for rows in parts.values() for part in rows]
                )
            ),
        ),
        "part_id",
    )
    arrangers = _grouped(
        await _all(
            session,
            select(PieceArranger)
            .where(col(PieceArranger.piece_id).in_(ids))
            .order_by(col(PieceArranger.position)),
        ),
        "piece_id",
    )
    attachments = _grouped(
        await _all(
            session,
            select(PieceAttachment)
            .where(col(PieceAttachment.piece_id).in_(ids))
            .order_by(col(PieceAttachment.created_at)),
        ),
        "piece_id",
    )
    exported = []
    for piece in pieces:
        folder = layout.folder("pieces", piece.title)
        # Before the parts, so that a part cannot take the folder's name.
        attachments_folder = (
            layout.folder(folder, "attachments") if attachments[piece.id] else ""
        )
        exported.append(
            {
                "id": str(piece.id),
                "title": piece.title,
                "composer": piece.composer,
                "active": piece.is_active,
                "notes": piece.notes,
                "duration_seconds": piece.duration_seconds,
                "arrangers": [
                    {"musician_id": _id(row.musician_id), "name": row.name}
                    for row in arrangers[piece.id]
                ],
                "parts": [
                    {
                        "label": part.label,
                        "instrument_ids": [
                            str(link.instrument_id)
                            for link in part_instruments[part.id]
                        ],
                        "name": part.original_name,
                        "content_type": part.content_type,
                        "path": layout.add(
                            folder,
                            part.original_name,
                            part.filename,
                            content_type=part.content_type,
                        ),
                    }
                    for part in parts[piece.id]
                ],
                "attachments": [
                    _attachment(layout, attachments_folder, row)
                    for row in attachments[piece.id]
                ],
                "created_at": _iso(piece.created_at),
                "updated_at": _iso(piece.updated_at),
            }
        )

    return exported


async def _setlists(session: AsyncSession, fanfare: Fanfare) -> list[dict[str, Any]]:
    """The setlists, each with its pieces in order."""
    setlists = await _all(
        session,
        select(Setlist)
        .where(col(Setlist.fanfare_id) == fanfare.id)
        .order_by(col(Setlist.created_at)),
    )
    items = _grouped(
        await _all(
            session,
            select(SetlistItem)
            .where(col(SetlistItem.setlist_id).in_([row.id for row in setlists]))
            .order_by(col(SetlistItem.position)),
        ),
        "setlist_id",
    )
    return [
        {
            "id": str(setlist.id),
            "name": setlist.name,
            "active": setlist.is_active,
            "piece_ids": [str(item.piece_id) for item in items[setlist.id]],
            "created_at": _iso(setlist.created_at),
            "updated_at": _iso(setlist.updated_at),
        }
        for setlist in setlists
    ]


async def _announcements(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The announcements and their files."""
    announcements = await _all(
        session,
        select(Announcement)
        .where(col(Announcement.fanfare_id) == fanfare.id)
        .order_by(col(Announcement.created_at)),
    )
    attachments = _grouped(
        await _all(
            session,
            select(AnnouncementAttachment)
            .where(
                col(AnnouncementAttachment.announcement_id).in_(
                    [row.id for row in announcements]
                )
            )
            .order_by(col(AnnouncementAttachment.position)),
        ),
        "announcement_id",
    )
    exported = []
    for announcement in announcements:
        files = attachments[announcement.id]
        folder = (
            layout.folder(
                "announcements",
                f"{_day(announcement.created_at)} {announcement.title}",
            )
            if files
            else ""
        )
        exported.append(
            {
                "id": str(announcement.id),
                "title": announcement.title,
                "content": announcement.content,
                "author_id": _id(announcement.author_id),
                "attachments": [_attachment(layout, folder, row) for row in files],
                "created_at": _iso(announcement.created_at),
                "updated_at": _iso(announcement.updated_at),
            }
        )

    return exported


async def _expenses(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The expense claims and their receipts."""
    expenses = await _all(
        session,
        select(Expense)
        .where(col(Expense.fanfare_id) == fanfare.id)
        .options(selectinload(Expense.event))
        .order_by(col(Expense.created_at)),
    )
    receipts = _grouped(
        await _all(
            session,
            select(ExpenseAttachment)
            .where(col(ExpenseAttachment.expense_id).in_([row.id for row in expenses]))
            .order_by(col(ExpenseAttachment.created_at)),
        ),
        "expense_id",
    )
    exported = []
    for expense in expenses:
        files = receipts[expense.id]
        folder = (
            layout.folder("expenses", f"{_day(expense.created_at)} {expense.id}")
            if files
            else ""
        )
        exported.append(
            {
                "id": str(expense.id),
                "musician_id": _id(expense.musician_id),
                # Nothing for a deleted event, which is not in the export.
                "event_id": _id(expense.event.id if expense.event else None),
                "category_id": _id(expense.category_id),
                "spent_on": _iso(expense.spent_on),
                "amount_cents": expense.amount,
                "comment": expense.comment,
                "status": expense.status.value,
                "reimbursed_amount_cents": expense.reimbursed_amount,
                "board_note": expense.board_note,
                "decided_at": _iso(expense.decided_at),
                "receipts": [_attachment(layout, folder, row) for row in files],
                "created_at": _iso(expense.created_at),
                "updated_at": _iso(expense.updated_at),
            }
        )

    return exported


async def _invoices(
    session: AsyncSession, fanfare: Fanfare, layout: _Layout
) -> list[dict[str, Any]]:
    """The invoices and credit notes issued to the band."""
    invoices = await _all(
        session,
        select(Invoice)
        .where(
            col(Invoice.fanfare_id) == fanfare.id,
            col(Invoice.number).is_not(None),
        )
        .order_by(col(Invoice.issued_at)),
    )
    return [
        {
            "number": invoice.number,
            "kind": invoice.kind.value,
            "issued_at": _iso(invoice.issued_at),
            "amount_cents": invoice.amount_cents,
            "cancelled_at": _iso(invoice.cancelled_at),
            "path": (
                layout.add(
                    "invoices",
                    f"{invoice.number}.pdf",
                    invoice.pdf_key,
                    content_type="application/pdf",
                )
                if invoice.pdf_key
                else None
            ),
        }
        for invoice in invoices
    ]


async def band_data(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> tuple[dict[str, Any], list[ArchiveFile]]:
    """Every record of the band, and the stored files the archive copies."""
    layout = _Layout()
    instruments = await _all(
        session,
        select(Instrument)
        .where(col(Instrument.fanfare_id) == fanfare.id)
        .order_by(col(Instrument.position)),
    )
    pupitres = await _all(
        session, select(Pupitre).where(col(Pupitre.fanfare_id) == fanfare.id)
    )
    categories = await _all(
        session,
        select(ExpenseCategory)
        .where(col(ExpenseCategory.fanfare_id) == fanfare.id)
        .order_by(col(ExpenseCategory.name)),
    )
    logo = (
        layout.add(
            "",
            f"logo{PurePosixPath(fanfare.logo).suffix}",
            fanfare.logo,
            store=public_files,
        )
        if fanfare.logo
        else None
    )
    data = {
        "format": FORMAT,
        "version": FORMAT_VERSION,
        "exported_at": _iso(now),
        "band": {
            "name": fanfare.name,
            "tagline": fanfare.tagline,
            "slug": fanfare.slug,
            "logo": logo,
            "features": {
                name: getattr(fanfare, f"{name}_enabled") for name in FEATURE_TOGGLES
            },
            "created_at": _iso(fanfare.created_at),
        },
        "instruments": [
            {
                "id": str(row.id),
                "kind": row.kind,
                "position": row.position,
                "on_line_up": row.on_line_up,
            }
            for row in instruments
        ],
        "sections": [
            {"instrument_id": str(row.instrument_id), "minimum": row.minimum_required}
            for row in pupitres
        ],
        "expense_categories": [
            {"id": str(row.id), "name": row.name, "rate": row.rate}
            for row in categories
        ],
        "members": await _members(session, fanfare),
        "event_groups": await _event_groups(session, fanfare, layout),
        "events": await _events(session, fanfare, layout),
        "pieces": await _pieces(session, fanfare, layout),
        "setlists": await _setlists(session, fanfare),
        "announcements": await _announcements(session, fanfare, layout),
        "expenses": await _expenses(session, fanfare, layout),
        "invoices": await _invoices(session, fanfare, layout),
    }
    return data, layout.files


_README = (
    Msg("This archive holds the data of {band} on Fanfaron.app, on {date}."),
    Msg(
        "fanfare.json holds every record of the band: members, events and "
        "answers, pieces, setlists, announcements, expenses and invoices. "
        "Records point to each other by their id, and to their files by their "
        "path in this archive. Another service can read it back."
    ),
    Msg("agenda.ics holds the events. Most calendar applications can import it."),
    Msg(
        "The folders hold the files as they were uploaded: sheet music, "
        "attachments, receipts and invoices."
    ),
    Msg(
        "The contact details of the members are personal data. Keep this "
        "archive safe, and share it only with people who need it."
    ),
)


def readme(band: str, day: date, locale: str) -> str:
    """The README of the archive, in the language of who asked for it."""
    day_text = Day(day, weekday=False, year=True)
    return (
        "\n\n".join(text.render(locale, band=band, date=day_text) for text in _README)
        + "\n"
    )


def write_archive(
    out: IO[bytes], texts: dict[str, bytes], files: list[ArchiveFile]
) -> None:
    """Write the archive: the generated texts, then the stored files. A file
    missing from the storage is left out."""
    with zipfile.ZipFile(out, "w") as archive:
        for path, content in texts.items():
            archive.writestr(path, content, compress_type=zipfile.ZIP_DEFLATED)

        for item in files:
            try:
                source = item.store.sync.open(item.key)
            except FileNotFoundError:
                logger.warning("Band export: %s is missing from the storage", item.key)
                continue

            entry = zipfile.ZipInfo(item.path, date_time=_ZIP_TIME)
            entry.compress_type = (
                zipfile.ZIP_DEFLATED if item.compress else zipfile.ZIP_STORED
            )
            # Copied in chunks rather than read whole: a recording can weigh
            # more than a gigabyte.
            with source, archive.open(entry, "w", force_zip64=True) as target:
                shutil.copyfileobj(source, target, _CHUNK)


def archive_name(fanfare: Fanfare, now: datetime) -> str:
    """The archive's file name, as the browser saves it."""
    return f"fanfaron-{fanfare.slug}-{paris_today(now).isoformat()}.zip"


def exports_url(slug: str) -> str:
    """The band's exports page, on the website."""
    return f"{settings.app_url}/fanfare/{slug}/settings/exports"


async def latest_export(session: AsyncSession, fanfare_id: UUID) -> BandExport | None:
    """The band's last export, whatever its state."""
    result = await session.execute(
        select(BandExport)
        .where(col(BandExport.fanfare_id) == fanfare_id)
        .order_by(col(BandExport.created_at).desc())
        .limit(1)
    )
    return result.scalars().first()


def given_up(export: BandExport, now: datetime) -> bool:
    """Whether an export is still being prepared long after its worker should
    have finished: it failed without saying so."""
    return (
        export.status is BandExportStatus.PREPARING
        and export.created_at <= now - GIVEN_UP_AFTER
    )


async def request_export(
    session: AsyncSession, fanfare: Fanfare, user: User, now: datetime
) -> BandExport:
    """Record a new export of the band, being prepared. One a day in France:
    the second one raises `TooSoon`, unless the first one failed. The caller
    commits, then queues it."""
    # Locked, so that two requests at once do not both pass the check.
    await session.execute(
        select(Fanfare.id).where(col(Fanfare.id) == fanfare.id).with_for_update()
    )
    today = paris_today(now)
    last = await latest_export(session, fanfare.id)
    if last is not None and given_up(last, now):
        last.status = BandExportStatus.FAILED

    if (
        last is not None
        and last.status is not BandExportStatus.FAILED
        and last.created_at >= day_start(today)
    ):
        tomorrow = day_start(today + timedelta(days=1))
        raise TooSoon(max(1, int((tomorrow - now).total_seconds())))

    export = BandExport(
        fanfare_id=fanfare.id, requested_by_user_id=user.id, created_at=now
    )
    session.add(export)
    await session.flush()
    return export


_SUBJECT = Msg("The export of {band} is ready")
_MAIL = {
    "greeting": Msg("Hello,"),
    "intro": Msg(
        "The archive holds all the data of {band}: members, events, sheet "
        "music, expenses and their files."
    ),
    "until": Msg("Download it from the band's exports page until {date}."),
    "button": Msg("Download the export"),
    "action": Msg("To download it: {url}"),
    "link": Msg("Or open this link:"),
    "footer": Msg("You get this email because you asked for the export of {band} on"),
}
EXPORT_READY_PUSH = Msg("The export of {band} is ready to download")
"""The text of the notification that says an export is ready."""


def export_ready_mail(band: str, slug: str, until: date, locale: str) -> Mail:
    """The mail that says an export is ready, in the reader's language."""
    url = exports_url(slug)
    values: dict[str, Param] = {
        "band": band,
        "url": url,
        "date": Day(until, weekday=False, year=True),
    }
    subject = _SUBJECT.render(locale, **values)
    text = localize_texts(_MAIL, locale, **values)
    text["title"] = subject
    body = "\n\n".join(
        [text["greeting"], subject, text["intro"], text["until"], text["action"]]
    )
    html = render_html(
        "band_export.html",
        locale=locale,
        subject=subject,
        preheader=text["until"],
        text=text,
        url=url,
    )
    return Mail(subject, body + "\n", html)


async def _tell_ready(
    session: AsyncSession, user: User, fanfare: Fanfare, until: date
) -> None:
    """Tell who asked for the export that it is ready: by mail when their
    account has an address, and by a push notification."""
    if user.email:
        locale = recipient_locale(user)
        await send_mail(
            user.email, export_ready_mail(fanfare.name, fanfare.slug, until, locale)
        )

    musician_ids = await _all(
        session,
        select(Musician.id).where(
            col(Musician.fanfare_id) == fanfare.id,
            col(Musician.user_id) == user.id,
        ),
    )
    await notify_musicians(
        session,
        musician_ids,
        BAND_EXPORT_READY,
        EXPORT_READY_PUSH.bind(band=fanfare.name),
        page="settings/exports",
    )


def _build_and_store(
    name: str, texts: dict[str, bytes], files: list[ArchiveFile]
) -> tuple[str, int]:
    """Write the archive to a temporary file and store it. Returns its key and
    its size. Runs in a thread: it reads and writes for a while."""
    with tempfile.TemporaryFile() as out:
        write_archive(out, texts, files)
        size = out.tell()
        key = private_files.sync.save_file(out, name)

    return key, size


async def _fail(session: AsyncSession, export_id: UUID, name: str) -> None:
    """Record that an export failed, once the session is clean again. When
    its band was deleted meanwhile, the archive it may have stored goes too."""
    await session.rollback()
    export = await session.get(BandExport, export_id)
    if export is None:
        await private_files.delete(name)
        return

    export.status = BandExportStatus.FAILED
    await session.commit()


async def _record_ready(
    session: AsyncSession, export_id: UUID, key: str, size: int
) -> datetime | None:
    """Record the stored archive, and return when it expires. When the export
    is gone, its band deleted meanwhile, or was given up on and asked again,
    the archive is deleted and nothing is recorded."""
    export = await session.get(BandExport, export_id, populate_existing=True)
    if export is None or export.status is not BandExportStatus.PREPARING:
        await private_files.delete(key)
        return None

    finished = datetime.now(UTC)
    export.status = BandExportStatus.READY
    export.filename = key
    export.size = size
    export.ready_at = finished
    export.expires_at = finished + KEPT_FOR
    await session.commit()
    return export.expires_at


async def prepare_export(session: AsyncSession, export_id: UUID, now: datetime) -> None:
    """Build the archive of an export being prepared, store it, and tell who
    asked for it. A failure leaves the export failed: even a cancelled job,
    stopped by its time limit or by the worker shutting down."""
    export = await session.get(BandExport, export_id)
    if export is None or export.status is not BandExportStatus.PREPARING:
        return

    fanfare = await session.get_one(Fanfare, export.fanfare_id)
    asker = (
        await session.get(User, export.requested_by_user_id)
        if export.requested_by_user_id
        else None
    )
    locale = recipient_locale(asker) if asker else DEFAULT_LOCALE
    name = f"band-exports/{export.id}/{archive_name(fanfare, now)}"
    # Recorded first, so that the purge finds an archive a failed job stored.
    export.filename = name
    await session.commit()
    try:
        data, files = await band_data(session, fanfare, now)
        calendar = await build_fanfare_calendar(session, fanfare, locale)
        texts = {
            "README.txt": readme(fanfare.name, paris_today(now), locale).encode(),
            "fanfare.json": json.dumps(data, ensure_ascii=False, indent=2).encode(),
            "agenda.ics": calendar.to_ical(),
        }
        # Ends the reading transaction: writing and storing the archive can
        # take minutes, and an open transaction holds a connection meanwhile.
        await session.commit()
        key, size = await asyncio.to_thread(_build_and_store, name, texts, files)
        expires_at = await _record_ready(session, export_id, key, size)
    except BaseException as error:
        logger.exception("Band export %s failed", export_id)
        await _fail(session, export_id, name)
        if not isinstance(error, Exception):
            raise

        return

    if expires_at is None or asker is None:
        return

    last_day = (expires_at - timedelta(days=1)).astimezone(PARIS).date()
    await _tell_ready(session, asker, fanfare, last_day)


async def purge_exports(session: AsyncSession, now: datetime) -> int:
    """Delete the archives past their days, and give up on the exports whose
    worker died. Returns how many archives were deleted."""
    expired = await _all(
        session,
        select(BandExport).where(
            col(BandExport.status) == BandExportStatus.READY,
            col(BandExport.expires_at) <= now,
        ),
    )
    archives = []
    for export in expired:
        assert export.filename is not None  # a ready export has its archive
        archives.append(export.filename)
        export.status = BandExportStatus.EXPIRED
        export.filename = None

    stuck = await _all(
        session,
        select(BandExport).where(
            col(BandExport.status) == BandExportStatus.PREPARING,
            col(BandExport.created_at) <= now - GIVEN_UP_AFTER,
        ),
    )
    for export in stuck:
        export.status = BandExportStatus.FAILED

    # A failed job may have stored its archive, or part of it.
    failed = await _all(
        session,
        select(BandExport).where(
            col(BandExport.status) == BandExportStatus.FAILED,
            col(BandExport.filename).is_not(None),
        ),
    )
    for export in failed:
        assert export.filename is not None  # selected for it
        archives.append(export.filename)
        export.filename = None

    await session.commit()
    for archive in archives:
        await private_files.delete(archive)

    return len(expired)
