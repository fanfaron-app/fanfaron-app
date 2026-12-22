"""What a member leaving a band takes with them."""

from collections.abc import Iterable
from datetime import datetime
from uuid import UUID

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.models import Attendance, AttendanceNotice, Event
from fanfaron.services.event_dates import upcoming_clause
from fanfaron.tasks import evaluate_event_notification, schedule_debounced


async def drop_upcoming_answers(
    session: AsyncSession, musician_ids: Iterable[UUID], now: datetime
) -> list[UUID]:
    """Delete the answers of members who leave to the events still to come,
    and return those events.

    They will not be there, so their answers would only mislead the line-up,
    the counts and the meal totals. Their answers to past events stay: they
    say who was there. A member who comes back answers again. A pending notice
    of a board change goes too, so nobody tells them about an event they left.
    """
    ids = list(musician_ids)
    if not ids:
        return []

    upcoming = select(Event.id).where(upcoming_clause(now))
    answered = await session.execute(
        select(Attendance.event_id)
        .where(
            col(Attendance.musician_id).in_(ids),
            col(Attendance.event_id).in_(upcoming),
        )
        .distinct()
    )
    event_ids = list(answered.scalars().all())
    for model in (Attendance, AttendanceNotice):
        await session.execute(
            delete(model).where(
                col(model.musician_id).in_(ids),
                col(model.event_id).in_(upcoming),
            )
        )

    return event_ids


def recheck_line_ups(event_ids: Iterable[UUID]) -> None:
    """Queue the playability check of events whose line-up changed, once the
    change is committed: a departure, or a musician's new main instrument. A
    line-up that falls short is then announced, as after any answer. The check
    itself skips a band that turned playability off."""
    for event_id in event_ids:
        schedule_debounced(evaluate_event_notification, str(event_id))
