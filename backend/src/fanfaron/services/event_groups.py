"""Groups of events: a festival, a weekend, a tour.

A group has no event of its own to show once its last one is gone, so it never
stays empty: whatever takes the last event out of it deletes it, with its notes
and its files.

The board and the group's organizers edit a group. An organizer of a group edits
each of its events too, adds to it the events they organize, and may take any
event out of it or delete it.
"""

from collections.abc import Iterable
from uuid import UUID

from fastapi import status
from sqlalchemy import delete, exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.database import get_or_404
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.hidden_events import WITH_DRAFT_EVENTS, WITH_HIDDEN_EVENTS, drafts_for
from fanfaron.models import (
    Event,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventOrganizer,
    Musician,
)
from fanfaron.services.roster import is_on_roster


async def band_group(
    session: AsyncSession, fanfare_id: UUID, group_id: UUID, musician: Musician
) -> EventGroup:
    """The band's group, or a 404. A group with no event the musician may see
    is not found either."""
    group = await get_or_404(
        session,
        select(EventGroup)
        .where(
            EventGroup.id == group_id,
            EventGroup.fanfare_id == fanfare_id,
            exists().where(col(Event.group_id) == col(EventGroup.id)),
        )
        .execution_options(**drafts_for(musician)),
        "Group",
    )
    return group


async def organizes_group(
    session: AsyncSession, group_id: UUID, musician: Musician
) -> bool:
    """Whether the musician is an organizer of the group."""
    found = await session.execute(
        select(EventGroupOrganizer.id)
        .where(
            EventGroupOrganizer.group_id == group_id,
            EventGroupOrganizer.musician_id == musician.id,
        )
        .limit(1)
    )
    return found.scalar_one_or_none() is not None


async def can_edit_group(
    session: AsyncSession, group_id: UUID, musician: Musician
) -> bool:
    """Whether the musician edits the group: the board, or one of its
    organizers still on the line-up."""
    if not is_on_roster(musician):
        return False

    return musician.is_board or await organizes_group(session, group_id, musician)


async def require_group_editor(
    session: AsyncSession, group_id: UUID, musician: Musician
) -> None:
    """Refuse unless the musician edits the group."""
    if not await can_edit_group(session, group_id, musician):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members or the group's organizers only",
        )


async def organizes_event(
    session: AsyncSession, event_id: UUID, musician: Musician
) -> bool:
    """Whether the musician is one of the event's own organizers."""
    found = await session.execute(
        select(EventOrganizer.id)
        .where(
            EventOrganizer.event_id == event_id,
            EventOrganizer.musician_id == musician.id,
        )
        .limit(1)
    )
    return found.scalar_one_or_none() is not None


async def may_put_in_group(
    session: AsyncSession, event_id: UUID, group_id: UUID, musician: Musician
) -> bool:
    """Whether the musician may put the event in the group: the board, or an
    organizer of the group who organizes the event too. Putting an event in a
    group gives its organizers rights on it, so it takes rights on both."""
    if musician.is_board:
        return True

    return await can_edit_group(session, group_id, musician) and await organizes_event(
        session, event_id, musician
    )


async def may_take_out_of_group(
    session: AsyncSession, group_id: UUID, musician: Musician
) -> bool:
    """Whether the musician may take an event out of the group: the board, or
    an organizer of the group. It gives them no right."""
    return await can_edit_group(session, group_id, musician)


async def drop_empty_groups(
    session: AsyncSession, group_ids: Iterable[UUID | None]
) -> list[str]:
    """Delete those of the groups that no longer hold any event, and return
    the names of their files, for the caller to delete once committed. Reads
    the session's pending changes, so call it once the events have moved.

    A deleted event keeps its group: both come back if the board restores it.
    Until then the group does not show."""
    ids = {group_id for group_id in group_ids if group_id is not None}
    if not ids:
        return []

    await session.flush()
    empty = list(
        (
            await session.execute(
                select(EventGroup.id)
                .where(
                    col(EventGroup.id).in_(ids),
                    ~exists().where(col(Event.group_id) == col(EventGroup.id)),
                )
                .execution_options(**WITH_HIDDEN_EVENTS)
            )
        )
        .scalars()
        .all()
    )
    if not empty:
        return []

    files = list(
        (
            await session.execute(
                select(EventGroupAttachment.filename).where(
                    col(EventGroupAttachment.group_id).in_(empty)
                )
            )
        )
        .scalars()
        .all()
    )
    await session.execute(delete(EventGroup).where(col(EventGroup.id).in_(empty)))
    return files


async def groups_of(
    session: AsyncSession, events: Iterable[Event]
) -> dict[UUID, EventGroup]:
    """The groups of these events, by id, in one query. The group of a deleted
    event is left out when it holds no other event: it does not show. A group
    with only drafts is kept: whoever sees a draft is on the board."""
    ids = {event.group_id for event in events if event.group_id is not None}
    if not ids:
        return {}

    rows = await session.execute(
        select(EventGroup)
        .where(
            col(EventGroup.id).in_(ids),
            exists().where(col(Event.group_id) == col(EventGroup.id)),
        )
        .execution_options(**WITH_DRAFT_EVENTS)
    )
    return {group.id: group for group in rows.scalars().all()}
