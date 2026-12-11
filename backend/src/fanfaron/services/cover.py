"""Whether a band may still be changed: its free months, or the cover it has.

A band is free for six months. After that it needs cover, or it becomes
read-only: everyone can still read it, nobody can change it. Nothing here is
stored. The state follows from the band's creation date, the billing launch
date and the cover rows, so a launch date moved in the settings or a cover
taken back applies at once.
"""

from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from enum import StrEnum
from uuid import UUID

from sqlalchemy import true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.backoffice_text import BackofficeError, backoffice_text
from fanfaron.config import settings
from fanfaron.models import (
    BandCover,
    CoverSource,
    Fanfare,
    Musician,
    MusicianRole,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.team_time import PARIS

FREE_MONTHS = 6


class CoverState(StrEnum):
    """What a band's members may do with it right now."""

    FREE = "free"
    """In its free months."""
    COVERED = "covered"
    """With cover from the team, or before billing is launched."""
    READ_ONLY = "read_only"
    """Neither: readable by everyone, changeable by nobody."""


@dataclass(frozen=True)
class Cover:
    """A band's state, and until when it lasts."""

    state: CoverState
    until: datetime | None
    """End of the current run of free months and cover. None when it has no
    end, and for a read-only band."""


class CoverError(BackofficeError):
    """The team asked for cover that cannot be given. The text says why."""


def add_months(moment: datetime, months: int) -> datetime:
    """The same day and time, some months later.

    A day the target month lacks becomes its last day: 31 August plus six
    months is 28 or 29 February.
    """
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    day = min(moment.day, monthrange(year, month)[1])
    return moment.replace(year=year, month=month, day=day)


def anchored_due(day: date, anchor_day: int, months: int) -> date:
    """The due day some months after `day`, on the anchor day of the month.

    A month without the anchor day uses its last day, and the next month goes
    back to the anchor day: 31 January, 28 February, 31 March.
    """
    month_index = day.month - 1 + months
    year = day.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(anchor_day, monthrange(year, month)[1]))


def day_start(day: date) -> datetime:
    """Midnight in France at the start of that day."""
    return datetime.combine(day, time(), PARIS).astimezone(UTC)


def _launch_moment() -> datetime | None:
    """Midnight UTC on the launch day, or None while no launch is set."""
    launch = settings.billing_launch_date
    return None if launch is None else datetime.combine(launch, time(), UTC)


def launched(now: datetime) -> bool:
    """Whether billing applies at `now`. A launch set in advance waits its day."""
    launch = _launch_moment()
    return launch is not None and launch <= now


def free_period_end(fanfare: Fanfare) -> datetime | None:
    """When the band's free months end, or None while no launch is set.

    A band created before the launch counts its months from the launch.
    """
    launch = _launch_moment()
    if launch is None:
        return None
    return add_months(max(fanfare.created_at, launch), FREE_MONTHS)


async def covers_by_band(
    session: AsyncSession, fanfare_ids: list[UUID], *, revoked: bool = False
) -> dict[UUID, list[BandCover]]:
    """The cover rows the team has not taken back, per band, oldest first.

    With `revoked`, the rows taken back too. One query for all the bands, so a
    screen listing several stays cheap.
    """
    covers: dict[UUID, list[BandCover]] = {fanfare_id: [] for fanfare_id in fanfare_ids}
    if not fanfare_ids:
        return covers
    result = await session.execute(
        select(BandCover)
        .where(
            col(BandCover.fanfare_id).in_(fanfare_ids),
            true() if revoked else col(BandCover.revoked_at).is_(None),
        )
        .order_by(col(BandCover.starts_at))
    )
    for cover in result.scalars():
        covers[cover.fanfare_id].append(cover)
    return covers


async def active_covers(session: AsyncSession, fanfare: Fanfare) -> list[BandCover]:
    """The band's cover rows the team has not taken back, oldest first."""
    return (await covers_by_band(session, [fanfare.id]))[fanfare.id]


def _runs_at(cover: BandCover, moment: datetime) -> bool:
    """Whether the cover holds at that moment."""
    return cover.starts_at <= moment and (
        cover.ends_at is None or moment < cover.ends_at
    )


def _covered_until(
    now: datetime, free_end: datetime, covers: list[BandCover]
) -> datetime | None:
    """The end of the run of free months and cover that holds now.

    Back-to-back periods make one run: offered months that start where the
    free months end extend them. None when a cover in the run has no end.
    """
    reach = now
    while True:
        ends = [free_end] if reach < free_end else []
        for cover in covers:
            if _runs_at(cover, reach):
                if cover.ends_at is None:
                    return None
                ends.append(cover.ends_at)
        further = max(ends, default=reach)
        if further <= reach:
            return reach
        reach = further


def cover_from(fanfare: Fanfare, covers: list[BandCover], now: datetime) -> Cover:
    """The band's state at `now`, from cover rows already loaded. A demo band
    is never billed."""
    free_end = free_period_end(fanfare)
    if free_end is None or not launched(now) or fanfare.is_demo:
        return Cover(CoverState.COVERED, None)
    if any(_runs_at(cover, now) for cover in covers):
        state = CoverState.COVERED
    elif now < free_end:
        state = CoverState.FREE
    else:
        return Cover(CoverState.READ_ONLY, None)
    return Cover(state, _covered_until(now, free_end, covers))


def _stopped_at(cover: BandCover) -> datetime | None:
    """When the cover stopped holding: its end, or earlier if taken back.

    None when it has no end and was not taken back, or was taken back before it
    started.
    """
    stops = [moment for moment in (cover.ends_at, cover.revoked_at) if moment]
    if not stops or min(stops) <= cover.starts_at:
        return None
    return min(stops)


def read_only_since(
    fanfare: Fanfare, covers: list[BandCover], now: datetime
) -> datetime:
    """When a read-only band became so: the last of its free months and of the
    covers it had, including those taken back. `covers` holds them all."""
    free_end = free_period_end(fanfare)
    assert free_end is not None  # a read-only band means billing is launched
    stops = [_stopped_at(cover) for cover in covers]
    return max([free_end, *(stop for stop in stops if stop and stop <= now)])


async def band_cover(session: AsyncSession, fanfare: Fanfare, now: datetime) -> Cover:
    """The band's state at `now`."""
    if not launched(now):
        return Cover(CoverState.COVERED, None)
    return cover_from(fanfare, await active_covers(session, fanfare), now)


async def is_read_only(session: AsyncSession, fanfare: Fanfare, now: datetime) -> bool:
    """Whether nobody may change the band at `now`."""
    cover = await band_cover(session, fanfare, now)
    return cover.state == CoverState.READ_ONLY


def _has_cover_to_come(covers: list[BandCover], now: datetime) -> bool:
    """Whether a cover runs now or is scheduled later."""
    return any(cover.ends_at is None or now < cover.ends_at for cover in covers)


async def _covers_to_offer_on(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> list[BandCover]:
    """The band's cover rows, once checked that the team may offer more."""
    if not launched(now):
        raise CoverError(
            backoffice_text("Billing is not launched yet: every band is covered.")
        )
    covers = await active_covers(session, fanfare)
    if any(cover.ends_at is None for cover in covers):
        raise CoverError(backoffice_text("This band already has cover with no end."))
    return covers


async def _subscription_to_push_back(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> Subscription | None:
    """The subscription that keeps the band covered with no end, if any: active
    and not cancelled."""
    if not launched(now):
        raise CoverError(
            backoffice_text("Billing is not launched yet: every band is covered.")
        )

    # Locked, as billing does: the daily job may be charging it right now.
    result = await session.execute(
        select(Subscription)
        .where(
            Subscription.fanfare_id == fanfare.id,
            Subscription.status == SubscriptionStatus.ACTIVE,
            col(Subscription.cancelled_at).is_(None),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalars().first()


async def _push_back(
    session: AsyncSession, subscription: Subscription, months: int, note: str | None
) -> BandCover:
    """Move the subscription's next payment some months later. A gift row keeps
    the offered months in the history."""
    assert subscription.fanfare_id is not None  # a subscription that holds
    start = subscription.next_due_on
    subscription.next_due_on = anchored_due(start, subscription.anchor_day, months)
    gift = BandCover(
        fanfare_id=subscription.fanfare_id,
        source=CoverSource.GIFT,
        starts_at=day_start(start),
        ends_at=day_start(subscription.next_due_on),
        note=note,
    )
    session.add(gift)
    await session.flush()
    return gift


async def offer_months(
    session: AsyncSession,
    fanfare: Fanfare,
    months: int,
    note: str | None,
    now: datetime,
) -> BandCover:
    """Offer the band some months, after the free months and every cover it has.

    A read-only band gets them from now on. A band paying by subscription pays
    its next payment that many months later.
    """
    if months < 1:
        raise CoverError(backoffice_text("Offer at least one month."))
    subscription = await _subscription_to_push_back(session, fanfare, now)
    if subscription is not None:
        return await _push_back(session, subscription, months, note)

    covers = await _covers_to_offer_on(session, fanfare, now)
    free_end = free_period_end(fanfare)
    assert free_end is not None  # billing is launched
    ends = [cover.ends_at for cover in covers if cover.ends_at is not None]
    start = max([now, free_end, *ends])
    gift = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=start,
        ends_at=add_months(start, months),
        note=note,
    )
    session.add(gift)
    await session.flush()
    return gift


async def offer_without_end(
    session: AsyncSession, fanfare: Fanfare, note: str | None, now: datetime
) -> BandCover:
    """Offer the band cover with no end, from now on."""
    await _covers_to_offer_on(session, fanfare, now)
    gift = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=now,
        note=note,
    )
    session.add(gift)
    await session.flush()
    return gift


def revoke(cover: BandCover, now: datetime) -> None:
    """Take the cover back. The row stays, for the history."""
    cover.revoked_at = now


async def band_blocking_creation(
    session: AsyncSession, user: User, now: datetime
) -> Fanfare | None:
    """The band that keeps this account from founding another one, if any.

    That is a band whose board the account sits on, with no cover running or to
    come: in its free months or read-only. Founding a band starts six free
    months, so one at a time. Accounts the team allowed to found bands are not
    held back. A band on its way out, or a demo band, holds nobody back either.
    """
    if not launched(now) or user.can_create_bands:
        return None
    result = await session.execute(
        select(Fanfare)
        .join(Musician, col(Musician.fanfare_id) == Fanfare.id)
        .where(
            Musician.user_id == user.id,
            Musician.role == MusicianRole.BOARD,
            col(Musician.is_pending).is_(False),
            col(Musician.left_at).is_(None),
            col(Fanfare.deletion_requested_at).is_(None),
            col(Fanfare.demo_owner_id).is_(None),
        )
        .order_by(col(Fanfare.created_at))
    )
    fanfares = list(result.scalars())
    covers = await covers_by_band(session, [fanfare.id for fanfare in fanfares])
    for fanfare in fanfares:
        if not _has_cover_to_come(covers[fanfare.id], now):
            return fanfare
    return None
