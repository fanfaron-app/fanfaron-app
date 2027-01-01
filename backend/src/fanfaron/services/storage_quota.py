"""How much a band stores, against its quota."""

from dataclasses import dataclass
from typing import Any

from fastapi import status
from sqlalchemy import Float, Subquery, cast, union_all
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, func, select

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.hidden_events import WITH_DRAFT_EVENTS
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    Expense,
    ExpenseAttachment,
    Fanfare,
    Part,
    Piece,
    PieceAttachment,
)

GIB = 1024**3


def _files() -> Subquery:
    """Every stored file, as its band and its size."""
    pairs: list[tuple[Any, Any, Any, Any]] = [
        (Part, Piece, Part.piece_id, Piece.fanfare_id),
        (PieceAttachment, Piece, PieceAttachment.piece_id, Piece.fanfare_id),
        (EventAttachment, Event, EventAttachment.event_id, Event.fanfare_id),
        (
            EventGroupAttachment,
            EventGroup,
            EventGroupAttachment.group_id,
            EventGroup.fanfare_id,
        ),
        (
            AnnouncementAttachment,
            Announcement,
            AnnouncementAttachment.announcement_id,
            Announcement.fanfare_id,
        ),
        (ExpenseAttachment, Expense, ExpenseAttachment.expense_id, Expense.fanfare_id),
    ]
    return union_all(
        *(
            select(col(band).label("fanfare_id"), col(file.size).label("size"))
            .select_from(file)
            .join(parent, col(parent.id) == col(link))
            for file, parent, link, band in pairs
        )
    ).subquery()


def received(*uploads: list[tuple[str, bytes, str]]) -> int:
    """The bytes of validated uploads, as `read_valid_files` returns them."""
    return sum(len(content) for files in uploads for _, content, _ in files)


def band_quota(fanfare: Fanfare) -> int:
    """The bytes a band may store: its own quota, or the one every band has."""
    if fanfare.storage_quota is None:
        return settings.band_storage_quota

    return fanfare.storage_quota


@dataclass(frozen=True)
class BandStorage:
    """What one band stores."""

    fanfare: Fanfare
    files: int
    used: int
    quota: int

    @property
    def share(self) -> float:
        """The share of its quota the band uses."""
        return self.used / self.quota


async def band_storage(session: AsyncSession, fanfare: Fanfare) -> BandStorage:
    """What a band stores, against its quota."""
    files = _files()
    count, used = (
        await session.execute(
            select(func.count(), func.coalesce(func.sum(files.c.size), 0))
            .where(files.c.fanfare_id == fanfare.id)
            .execution_options(**WITH_DRAFT_EVENTS)
        )
    ).one()
    return BandStorage(fanfare, count, int(used), band_quota(fanfare))


async def ensure_room(
    session: AsyncSession, fanfare: Fanfare, added: int, freed: int = 0
) -> None:
    """Refuse an upload that would take the band past its quota.

    `freed` is what the same request removes. A change that adds no more than
    it frees always passes, even for a band already past a lowered quota. Two
    uploads at the same moment can pass a little over the quota: each checks
    before the other is stored.
    """
    if added <= freed:
        return

    stored = await band_storage(session, fanfare)
    if stored.used - freed + added <= stored.quota:
        return

    raise ApiError(
        status.HTTP_400_BAD_REQUEST,
        ErrorCode.STORAGE_QUOTA_EXCEEDED,
        "The band has no room left for these files",
        params={"quota_gb": round(stored.quota / GIB, 1)},
    )


@dataclass(frozen=True)
class StorageOverview:
    """What the bands store, for the backoffice."""

    fullest: list[BandStorage]
    """The bands that use the largest share of their quota, fullest first."""
    total: int
    """The bytes all real bands store."""
    bands: int
    """How many real bands store at least one file."""
    quota: int
    """The quota every band has, unless the team sets another."""


async def storage_overview(session: AsyncSession, shown: int = 10) -> StorageOverview:
    """The fullest bands, and what all of them store. Demo bands are left
    out: they are rebuilt from the same seed files."""
    files = _files()
    used = func.coalesce(func.sum(files.c.size), 0)
    quota = func.coalesce(Fanfare.storage_quota, settings.band_storage_quota)
    rows = (
        await session.execute(
            select(Fanfare, func.count(), used)
            .join(files, files.c.fanfare_id == Fanfare.id)
            .where(col(Fanfare.demo_owner_id).is_(None))
            .group_by(col(Fanfare.id))
            .order_by(
                (cast(used, Float) / quota).desc(), used.desc(), col(Fanfare.name)
            )
        )
    ).all()
    bands = [
        BandStorage(fanfare, count, int(size), band_quota(fanfare))
        for fanfare, count, size in rows
    ]
    return StorageOverview(
        fullest=bands[:shown],
        total=sum(band.used for band in bands),
        bands=len(bands),
        quota=settings.band_storage_quota,
    )
