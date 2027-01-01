"""Carrying out a band deletion once its grace period has run out.

Asking for a deletion only freezes the band; what actually removes it lives
here, driven by the scheduled job in `fanfaron.tasks`. The rows go with the
band through the schema's ON DELETE cascades, so this module is only concerned
with the two things the database cannot do: knowing which bands are due, and
deleting the files they own.
"""

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.deleted_events import WITH_DELETED_EVENTS
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    BandExport,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    Expense,
    ExpenseAttachment,
    Fanfare,
    Part,
    PendingNotification,
    Piece,
    PieceAttachment,
    User,
)
from fanfaron.services.logos import delete_logo_files
from fanfaron.services.storage import public_files
from fanfaron.services.thumbnails import delete_private_files


def deletion_due_at(fanfare: Fanfare) -> datetime | None:
    """When a band scheduled for deletion is due to be purged, if it is."""
    if fanfare.deletion_requested_at is None:
        return None

    return fanfare.deletion_requested_at + timedelta(
        days=settings.fanfare_deletion_grace_days
    )


async def due_fanfares(session: AsyncSession, now: datetime) -> list[Fanfare]:
    """The bands whose grace period has run out."""
    cutoff = now - timedelta(days=settings.fanfare_deletion_grace_days)
    result = await session.execute(
        select(Fanfare).where(
            col(Fanfare.deletion_requested_at).is_not(None),
            col(Fanfare.deletion_requested_at) <= cutoff,
        )
    )
    return list(result.scalars().all())


async def _stored_files(session: AsyncSession, fanfare_id: UUID) -> list[str]:
    """The private objects a band owns.

    Everything a band uploads is private: sheet music, posters, running orders,
    receipts. The public bucket holds only what has to be readable without a
    signature — a logo, an avatar — and the logo is the caller's business, so
    one list is the whole of it.
    """
    announcement_files = (
        select(AnnouncementAttachment.filename)
        .join(
            Announcement,
            col(Announcement.id) == col(AnnouncementAttachment.announcement_id),
        )
        .where(col(Announcement.fanfare_id) == fanfare_id)
    )
    event_files = (
        select(EventAttachment.filename)
        .join(Event, col(Event.id) == col(EventAttachment.event_id))
        .where(col(Event.fanfare_id) == fanfare_id)
        .execution_options(**WITH_DELETED_EVENTS)
    )
    group_files = (
        select(EventGroupAttachment.filename)
        .join(EventGroup, col(EventGroup.id) == col(EventGroupAttachment.group_id))
        .where(col(EventGroup.fanfare_id) == fanfare_id)
    )
    piece_files = (
        select(PieceAttachment.filename)
        .join(Piece, col(Piece.id) == col(PieceAttachment.piece_id))
        .where(col(Piece.fanfare_id) == fanfare_id)
    )
    part_files = (
        select(Part.filename)
        .join(Piece, col(Piece.id) == col(Part.piece_id))
        .where(col(Piece.fanfare_id) == fanfare_id)
    )
    expense_files = (
        select(ExpenseAttachment.filename)
        .join(Expense, col(Expense.id) == col(ExpenseAttachment.expense_id))
        .where(col(Expense.fanfare_id) == fanfare_id)
    )
    export_files = select(BandExport.filename).where(
        col(BandExport.fanfare_id) == fanfare_id,
        col(BandExport.filename).is_not(None),
    )

    private: list[str] = []
    for statement in (
        announcement_files,
        event_files,
        group_files,
        piece_files,
        part_files,
        expense_files,
        export_files,
    ):
        private.extend((await session.execute(statement)).scalars().all())

    return private


@dataclass(frozen=True)
class BandFiles:
    """The files of a band whose rows are deleted: to delete once that is
    committed, as an object left in a bucket costs storage, while a row
    pointing at a file already gone breaks a page.

    `public` holds other public files, such as the avatars of a demo band's
    made-up musicians. `others` holds the files of the bands deleted with it:
    a demo band's second band."""

    private: list[str] = field(default_factory=list)
    logo: str | None = None
    public: list[str] = field(default_factory=list)
    others: list["BandFiles"] = field(default_factory=list)

    async def delete(self) -> None:
        """Delete the private files, their thumbnails, the logo and the
        avatars, then those of the bands deleted with it."""
        await delete_private_files(self.private)
        await delete_logo_files(self.logo)
        for name in self.public:
            await public_files.delete(name)

        for files in self.others:
            await files.delete()


async def delete_band_rows(session: AsyncSession, fanfare: Fanfare) -> BandFiles:
    """Delete a band's rows, without committing. Returns its files, for the
    caller to delete once the deletion is committed. A demo band takes its
    second band with it."""
    seconds = await session.execute(
        select(Fanfare).where(col(Fanfare.demo_parent_id) == fanfare.id)
    )
    others = [await delete_band_rows(session, second) for second in seconds.scalars()]
    private = await _stored_files(session, fanfare.id)
    logo = fanfare.logo

    # No foreign key ties a held notification to its subject. A creation
    # nobody was told of waits as long as its event stays cancelled or its
    # piece archived.
    subjects = (
        select(Event.id)
        .where(col(Event.fanfare_id) == fanfare.id)
        .union(select(Piece.id).where(col(Piece.fanfare_id) == fanfare.id))
    )
    await session.execute(
        delete(PendingNotification).where(
            or_(
                col(PendingNotification.subject_id) == fanfare.id,
                col(PendingNotification.subject_id).in_(subjects),
            )
        )
    )
    # Plain SQL rather than session.delete: the ORM would first try to null the
    # fanfare_id of the rows it holds, which are NOT NULL columns. Straight to
    # the database, the cascades take the whole band down in one statement.
    await session.execute(delete(Fanfare).where(col(Fanfare.id) == fanfare.id))
    # No foreign key ties a demo band's made-up musicians to it.
    avatars = await session.execute(
        delete(User)
        .where(col(User.demo_fanfare_id) == fanfare.id)
        .returning(col(User.avatar))
    )
    return BandFiles(
        private, logo, [name for name in avatars.scalars() if name], others
    )


async def purge_fanfare(session: AsyncSession, fanfare: Fanfare) -> None:
    """Delete a band for good: its rows, its files and its thumbnails."""
    files = await delete_band_rows(session, fanfare)
    await session.commit()
    await files.delete()


async def _still_due(session: AsyncSession, fanfare: Fanfare, now: datetime) -> bool:
    """Whether a band is still due, locking its row until the purge commits.
    The board may have cancelled the deletion since it was listed."""
    cutoff = now - timedelta(days=settings.fanfare_deletion_grace_days)
    result = await session.execute(
        select(Fanfare.id)
        .where(
            col(Fanfare.id) == fanfare.id,
            col(Fanfare.deletion_requested_at) <= cutoff,
        )
        .with_for_update()
    )
    return result.first() is not None


async def purge_due_fanfares(session: AsyncSession) -> list[str]:
    """Purge every band that is due, returning the slugs that were deleted."""
    now = datetime.now(UTC)
    purged = []
    for fanfare in await due_fanfares(session, now):
        if await _still_due(session, fanfare, now):
            await purge_fanfare(session, fanfare)
            purged.append(fanfare.slug)

    return purged
