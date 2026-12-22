"""The getting started card: the first steps that bring a new band to life.

The board of a new band sees the steps on the activity page. Each step is done
for the whole band, whoever on the board did it. It is read from what the band
holds, so nothing needs to be recorded when a step gets done.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal

from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, exists, func, select

from fanfaron.config import settings
from fanfaron.models import Announcement, Event, Fanfare, Invitation, Musician, Piece
from fanfaron.models.base import InvitationOutcome, MusicianRole
from fanfaron.models.fanfare import feature_available

StepKey = Literal["invite", "event", "sheet_music", "announcement"]

# Each step after the invitations, with the feature it needs.
_FEATURE_STEPS: tuple[tuple[StepKey, str], ...] = (
    ("event", "events"),
    ("sheet_music", "partitions"),
    ("announcement", "announcements"),
)


@dataclass
class GettingStarted:
    """The steps of a band's getting started card."""

    steps: dict[StepKey, bool]
    """Each step, in the order shown, and whether it is done."""
    invited: int
    """How many musicians the board invited, joined or not."""

    @property
    def finished(self) -> bool:
        """Whether every step is done."""
        return all(self.steps.values())


async def getting_started(session: AsyncSession, fanfare: Fanfare) -> GettingStarted:
    """Where a band stands on its first steps.

    The invitations count the members who still have an account, and the
    invitations to join as a member still waiting or left unanswered: the
    board founded the band, the musicians are the ones it invites. An
    invitation that lapsed still counts, so a card the board finished does not
    come back when nobody answers.
    """
    result = await session.execute(
        select(
            select(func.count())
            .where(
                col(Musician.fanfare_id) == fanfare.id,
                col(Musician.role) == MusicianRole.MEMBER,
                col(Musician.left_at).is_(None),
            )
            .scalar_subquery()
            + select(func.count())
            .where(
                col(Invitation.fanfare_id) == fanfare.id,
                col(Invitation.role) == MusicianRole.MEMBER,
                or_(
                    col(Invitation.resolved_at).is_(None),
                    col(Invitation.outcome) == InvitationOutcome.EXPIRED,
                ),
            )
            .scalar_subquery(),
            exists().where(col(Event.fanfare_id) == fanfare.id),
            exists().where(col(Piece.fanfare_id) == fanfare.id),
            exists().where(col(Announcement.fanfare_id) == fanfare.id),
        )
    )
    invited, *held = result.one()
    steps: dict[StepKey, bool] = {"invite": invited > 0}
    for (step, feature), done in zip(_FEATURE_STEPS, held, strict=True):
        if feature_available(fanfare, feature):
            steps[step] = bool(done)

    return GettingStarted(steps=steps, invited=invited)


def getting_started_until(fanfare: Fanfare) -> datetime | None:
    """Until when the band's board sees the card, or None when it never does:
    a band created before the card, a demo band, or a band about to be
    deleted."""
    if not fanfare.shows_getting_started or fanfare.deletion_requested_at:
        return None

    return fanfare.created_at + timedelta(days=settings.getting_started_lifetime_days)


async def card_for(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> GettingStarted | None:
    """The band's card, or None when it has none to show. A board member who
    closed it still reaches it from the navigation."""
    until = getting_started_until(fanfare)
    if until is None or now >= until:
        return None

    card = await getting_started(session, fanfare)
    return None if card.finished else card


async def close_card(session: AsyncSession, musician: Musician, now: datetime) -> None:
    """Hide the card for this board member."""
    musician.getting_started_closed_at = now
    session.add(musician)
    await session.commit()
