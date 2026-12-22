"""Debounced evaluation of event state changes.

A change queues a delayed task; when it runs, this module compares what stands
then with what people last heard about, and notifies only on a genuine change.
This absorbs rapid back-and-forth edits, such as a slip put right at once.

Two changes go through it: the band becoming complete or not (for the
organizers' feed), and an answer the board set for a musician (for that
musician). An event's status goes through the held notifications.
"""

from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, delete, select

from fanfaron.database import affected_rows
from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    Event,
    EventOrganizer,
    Musician,
    feature_available,
)
from fanfaron.models.base import ActivityType, AttendanceStatus
from fanfaron.services.activity import (
    record_event_state_change,
)
from fanfaron.services.event_dates import is_upcoming
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.notifications import (
    notify_board_attendance_set,
)
from fanfaron.services.playability import is_complete, load_playability_status


async def _note_board_answer(
    session: AsyncSession,
    event_id: UUID,
    musician_id: UUID,
    before: Attendance | None,
) -> UUID:
    """Record a board edit to someone's answer, for the check that announces it.

    The first edit of a burst keeps the answer from before it. Each edit stamps
    a new change id, so only the check queued by the last one acts. One upsert,
    so two edits arriving together cannot both open a notice.
    """
    change_id = uuid7()
    now = datetime.now(UTC)
    insert = (
        postgresql_insert
        if session.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    await session.execute(
        insert(AttendanceNotice)
        .values(
            event_id=event_id,
            musician_id=musician_id,
            status_before=before.status if before else AttendanceStatus.NOT_ANSWERED,
            instrument_before=before.alternate_instrument_id if before else None,
            change_id=change_id,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["event_id", "musician_id"],
            set_={"change_id": change_id, "updated_at": now},
        )
    )
    return change_id


async def close_board_notice(
    session: AsyncSession, event_id: UUID, musician_id: UUID
) -> None:
    """Drop the announcement of a board edit the musician has answered over."""
    await session.execute(
        delete(AttendanceNotice).where(
            col(AttendanceNotice.event_id) == event_id,
            col(AttendanceNotice.musician_id) == musician_id,
        )
    )


async def note_board_edit(
    session: AsyncSession,
    event_id: UUID,
    musician_id: UUID,
    status: AttendanceStatus,
    before: Attendance | None,
) -> UUID | None:
    """Record a board edit to someone else's answer, unless nothing will announce it.

    Clearing an answer is announced only when an edit before it is still waiting.
    """
    if status == AttendanceStatus.NOT_ANSWERED and not await session.get(
        AttendanceNotice, (event_id, musician_id)
    ):
        return None

    return await _note_board_answer(session, event_id, musician_id, before)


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
    # Locked: a board change to the desks holds the band's events while it
    # moves their announced state, and this check must see that state.
    result = await session.execute(
        select(Event)
        .where(col(Event.id) == event_id)
        .options(selectinload(Event.fanfare))
        .with_for_update(of=Event, key_share=True)
        .execution_options(populate_existing=True)
    )
    event = result.scalar_one_or_none()
    if event is None:
        return

    # The band may have turned playability off while this task was in flight.
    if not feature_available(event.fanfare, "playability"):
        return

    await _check_playability(session, event)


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
