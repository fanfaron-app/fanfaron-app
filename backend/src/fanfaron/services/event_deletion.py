"""Deleting an event, from the app or from the backoffice."""

from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col

from fanfaron.config import settings
from fanfaron.models import Event, Expense, HeldTopic
from fanfaron.services.event_groups import drop_empty_groups
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.held_notifications import release


@dataclass(frozen=True)
class DeletedEvent:
    """What is left to do once the deletion of an event is committed."""

    # The private files to delete: the event's and those of its emptied group.
    files: list[str]
    # Whether the band never heard of the event.
    unannounced: bool


async def delete_event_rows(session: AsyncSession, event: Event) -> DeletedEvent:
    """Delete an event, without committing. Load its attachments first.

    Its claims stay, with the event's day. A group left with no event goes too.
    """
    files = [attachment.filename for attachment in event.attachments]
    # The claims outlive the event, so the money paid back stays in the
    # accounts. The database unlinks them; they keep the event's day.
    day = event_mention(event).day(ZoneInfo(settings.default_user_timezone))
    await session.execute(
        update(Expense).where(col(Expense.event_id) == event.id).values(spent_on=day)
    )
    await session.delete(event)
    group_files = await drop_empty_groups(session, [event.group_id])
    unannounced = await release(session, HeldTopic.EVENT_CREATED, event.id)
    return DeletedEvent([*files, *group_files], unannounced)
