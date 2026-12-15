"""Debounced evaluation of event state changes.

A change queues a delayed task; when it runs, this module compares what stands
then with what people last heard about, and notifies only on a genuine change.
This absorbs rapid back-and-forth edits, such as a slip put right at once.

Three changes go through it: the band becoming complete or not (for the
organizers' feed), the event's status (for the musicians attending), and an
answer the board set for a musician (for that musician).
"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, delete, select, update

from fanfaron.database import affected_rows
from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    Event,
    EventOrganizer,
    Musician,
    feature_available,
)
from fanfaron.models.base import ActivityType, AttendanceStatus, ConfirmationStatus
from fanfaron.services.activity import (
    record_event_state_change,
    record_event_status_change,
)
from fanfaron.services.event_dates import is_upcoming
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.notifications import (
    notify_board_attendance_set,
    notify_event_cancelled,
    notify_event_confirmed,
)
from fanfaron.services.playability import is_complete, load_playability_status


async def _load_organizers(session: AsyncSession, event: Event) -> list[Musician]:
    """Return the musicians organizing an event."""
    result = await session.execute(
        select(Musician)
        .join(EventOrganizer, col(EventOrganizer.musician_id) == col(Musician.id))
        .where(col(EventOrganizer.event_id) == event.id)
    )
    return list(result.scalars().all())


async def _check_playability(session: AsyncSession, event: Event) -> None:
    """Emit a playability activity if the band became complete or stopped being so."""
    # Playability alerts only make sense for events still to come.
    if not is_upcoming(event, datetime.now(UTC)):
        return
    complete = is_complete(await load_playability_status(session, event))
    if complete == event.notified_complete:
        return
    activity_type = (
        ActivityType.EVENT_BECAME_PLAYABLE
        if complete
        else ActivityType.EVENT_BECAME_UNPLAYABLE
    )
    record_event_state_change(
        session,
        event=event,
        organizers=await _load_organizers(session, event),
        activity_type=activity_type,
    )
    event.notified_complete = complete
    await session.commit()


async def run_event_notification_check(session: AsyncSession, event_id: UUID) -> None:
    """Re-evaluate one event's playability and emit a debounced activity on a real change."""
    result = await session.execute(
        select(Event)
        .where(col(Event.id) == event_id)
        .options(selectinload(Event.fanfare))
    )
    event = result.scalar_one_or_none()
    if event is None:
        return
    # The band may have turned playability off while this task was in flight.
    if not feature_available(event.fanfare, "playability"):
        return
    await _check_playability(session, event)


async def run_event_status_check(
    session: AsyncSession, event_id: UUID, change_id: UUID, actor_user_id: UUID
) -> None:
    """Announce an event's status once its edits settle, if it really changed.

    Each change queues a check; only the one queued by the last change acts,
    on behalf of whoever made it.
    """
    event = await session.get(Event, event_id, options=[selectinload(Event.group)])
    if event is None or event.status_change_id != change_id:
        return
    changed = event.confirmation_status != event.status_before_change
    # Conditional: an edit committed since the read stamps a new id, and its
    # own check must still find its change waiting.
    cleared = await session.execute(
        update(Event)
        .where(col(Event.id) == event_id, col(Event.status_change_id) == change_id)
        .values(status_before_change=None, status_change_id=None)
    )
    if affected_rows(cleared) == 0:
        await session.rollback()
        return
    if changed:
        record_event_status_change(session, event=event, actor_id=actor_user_id)
    await session.commit()
    if not changed or event.has_ended():
        return
    mention = event_mention(event)
    if event.confirmation_status == ConfirmationStatus.CANCELLED:
        await notify_event_cancelled(
            session, event.id, mention, event.fanfare_id, actor_user_id
        )
    elif event.confirmation_status == ConfirmationStatus.CONFIRMED:
        await notify_event_confirmed(session, event.id, mention, actor_user_id)


async def run_attendance_check(
    session: AsyncSession,
    event_id: UUID,
    musician_id: UUID,
    change_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Tell a musician the board changed their answer, once the edits settle.

    The answer counts with the instrument it is given for.
    """
    notice = await session.get(AttendanceNotice, (event_id, musician_id))
    if notice is None or notice.change_id != change_id:
        return
    before = (notice.status_before, notice.instrument_before)
    deleted = await session.execute(
        delete(AttendanceNotice).where(
            col(AttendanceNotice.event_id) == event_id,
            col(AttendanceNotice.musician_id) == musician_id,
            col(AttendanceNotice.change_id) == change_id,
        )
    )
    await session.commit()
    if affected_rows(deleted) == 0:
        return
    attendance = (
        await session.execute(
            select(Attendance).where(
                col(Attendance.event_id) == event_id,
                col(Attendance.musician_id) == musician_id,
            )
        )
    ).scalar_one_or_none()
    after = (
        (attendance.status, attendance.alternate_instrument_id)
        if attendance
        else (AttendanceStatus.NOT_ANSWERED, None)
    )
    event = await session.get(Event, event_id, options=[selectinload(Event.group)])
    musician = await session.get(Musician, musician_id)
    if (
        after == before
        or event is None
        or event.has_ended()
        or musician is None
        or musician.left_at is not None
    ):
        return
    await notify_board_attendance_set(
        session, musician_id, event.id, event_mention(event), actor_user_id
    )
