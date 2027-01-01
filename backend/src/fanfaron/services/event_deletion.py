"""Deleting an event, restoring it, and erasing it once it cannot be restored.

A deleted event stays in the database for a few days, hidden from every query
(`fanfaron.deleted_events`). The board can restore it until the scheduled job
in `fanfaron.tasks` erases it.
"""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.deleted_events import WITH_DELETED_EVENTS
from fanfaron.models import Event, Expense, HeldTopic
from fanfaron.services.event_groups import drop_empty_groups
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.held_notifications import release
from fanfaron.services.thumbnails import delete_private_files

TIME_ZONE = ZoneInfo(settings.default_user_timezone)


def erased_on(deleted_at: datetime) -> date:
    """The last day the board can restore an event. It is erased that night."""
    day = deleted_at.astimezone(TIME_ZONE).date()
    return day + timedelta(days=settings.event_restore_days)


async def _date_claims(session: AsyncSession, event: Event) -> None:
    """Give the claims of an event its day, as they no longer show the event.
    A claim already dated was edited since the event was deleted."""
    day = event_mention(event).day(TIME_ZONE)
    await session.execute(
        update(Expense)
        .where(col(Expense.event_id) == event.id, col(Expense.spent_on).is_(None))
        .values(spent_on=day)
    )


async def hide_event(session: AsyncSession, event: Event) -> None:
    """Delete an event the board can still restore, without committing."""
    event.deleted_at = datetime.now(UTC)
    session.add(event)
    await _date_claims(session, event)


async def restore_event(session: AsyncSession, event: Event) -> None:
    """Bring a deleted event back as it was, without committing. Its claims go
    by its day again."""
    event.deleted_at = None
    session.add(event)
    await session.execute(
        update(Expense).where(col(Expense.event_id) == event.id).values(spent_on=None)
    )


async def delete_event_rows(session: AsyncSession, event: Event) -> list[str]:
    """Erase an event for good, without committing. Load its attachments first.

    Its claims stay, with the event's day. A group left with no event goes too.
    Returns the private files to delete once committed: the event's and those
    of its emptied group.
    """
    files = [attachment.filename for attachment in event.attachments]
    # The claims outlive the event, so the money paid back stays in the
    # accounts. The database unlinks them; they keep the event's day.
    await _date_claims(session, event)
    await session.delete(event)
    group_files = await drop_empty_groups(session, [event.group_id])
    for topic in (
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_STATUS,
        HeldTopic.EVENT_DELETION,
    ):
        await release(session, topic, event.id)

    return [*files, *group_files]


async def purge_deleted_events(session: AsyncSession, now: datetime) -> int:
    """Erase the events deleted too long ago to be restored, and return how
    many."""
    # An event can be restored until the end of its last day.
    first_day = now.astimezone(TIME_ZONE).date() - timedelta(
        days=settings.event_restore_days
    )
    cutoff = datetime.combine(first_day, time.min, TIME_ZONE).astimezone(UTC)
    due = col(Event.deleted_at) < cutoff
    ids = (
        (
            await session.execute(
                select(Event.id).where(due).execution_options(**WITH_DELETED_EVENTS)
            )
        )
        .scalars()
        .all()
    )
    count = 0
    for event_id in ids:
        # Locked and read again: the board may have restored it meanwhile.
        result = await session.execute(
            select(Event)
            .where(Event.id == event_id, due)
            .options(selectinload(Event.attachments))
            .with_for_update()
            .execution_options(**WITH_DELETED_EVENTS)
        )
        event = result.scalar_one_or_none()
        if event is None:
            continue

        files = await delete_event_rows(session, event)
        await session.commit()
        # Files after the commit: an object left in a bucket costs storage, a
        # row pointing at a file that is already gone breaks a page.
        await delete_private_files(files)
        count += 1

    return count
