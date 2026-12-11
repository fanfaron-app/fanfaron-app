"""Debounced announcement of a member's role change.

A role change queues a delayed task, the same way an event's changes do (see
`event_notifications`). When it runs, the change is announced only if the role
that stands then differs from the one before the first change: a wrong pick put
right at once reaches nobody.
"""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select, update

from fanfaron.database import affected_rows
from fanfaron.models import Musician
from fanfaron.models.base import MusicianRole
from fanfaron.services.activity import record_board_change
from fanfaron.services.notifications import (
    notify_board_own_role_changed,
    notify_musician_role_changed,
)
from fanfaron.services.visibility import display_name


async def run_role_check(
    session: AsyncSession,
    musician_id: UUID,
    change_id: UUID,
    actor_user_id: UUID,
    *,
    by_self: bool,
) -> None:
    """Announce a role change once the edits settle, if the role really changed.

    Only the check queued by the last change acts, and that change says who
    hears of it: the board when the member changed their own role, the member
    when the board did, unless they have left since. A seat on the board won
    or lost goes to the band's feed either way.
    """
    result = await session.execute(
        select(Musician)
        .where(col(Musician.id) == musician_id)
        .options(
            selectinload(Musician.user),
            selectinload(Musician.fanfare),
        )
    )
    musician = result.scalar_one_or_none()
    if musician is None or musician.role_change_id != change_id:
        return
    before = musician.role_before_change
    # Conditional: an edit committed since the read stamps a new id, and its
    # own check must still find its change waiting.
    cleared = await session.execute(
        update(Musician)
        .where(
            col(Musician.id) == musician_id, col(Musician.role_change_id) == change_id
        )
        .values(role_before_change=None, role_change_id=None)
    )
    if affected_rows(cleared) == 0:
        await session.rollback()
        return
    if musician.role == before:
        await session.commit()
        return
    if musician.is_board != (before == MusicianRole.BOARD):
        record_board_change(
            session,
            fanfare_id=musician.fanfare_id,
            musician_id=musician.id,
            actor_id=actor_user_id,
            granted=musician.is_board,
        )
    await session.commit()
    if by_self:
        await notify_board_own_role_changed(
            session,
            musician.fanfare_id,
            display_name(musician.user),
            musician.role,
            actor_user_id,
        )
    elif musician.left_at is None:
        await notify_musician_role_changed(
            session, musician.id, musician.fanfare.name, musician.role
        )
