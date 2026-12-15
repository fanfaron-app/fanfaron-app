"""Notifications held back until a change settles.

A change that can be undone at once waits 30 seconds before it reaches the
band (see `tasks.schedule_held`). When the time is up, the notification
describes what stands then: a change undone in the meantime reaches nobody,
and a typo fixed in the meantime never shows.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid7

from sqlalchemy import case
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, delete, select

from fanfaron.config import settings
from fanfaron.database import affected_rows
from fanfaron.models import (
    Announcement,
    ConfirmationStatus,
    Event,
    Expense,
    ExpenseStatus,
    Fanfare,
    HeldTopic,
    Invitation,
    PendingNotification,
    Piece,
    Setlist,
)
from fanfaron.services.activity import plain_excerpt
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.notification_kinds import PIECE_CREATED, SETLIST_CREATED
from fanfaron.services.notifications import (
    notify_announcement_created,
    notify_board_invitation,
    notify_deletion_cancelled,
    notify_deletion_requested,
    notify_event_created,
    notify_expense_submitted,
    notify_library_change,
)
from fanfaron.services.visibility import display_name

type Sender = Callable[[AsyncSession, UUID, Any, UUID], Awaitable[None]]

# Well past the wait, so a check held up by a busy worker still counts.
_STALE_AFTER = timedelta(seconds=settings.event_notification_debounce_seconds * 10)


async def hold(
    session: AsyncSession,
    topic: HeldTopic,
    subject_id: UUID,
    actor_user_id: UUID,
    before: Any = None,
) -> UUID:
    """Hold a notification back until the change settles. Not committed.

    The first change of a burst keeps the state before it. Each change stamps a
    new change id, returned for the check to queue. One upsert, so two changes
    arriving together cannot both open a row.

    A row left long after its wait lost its check, to a broker restart for
    instance: its state before is stale, and this change starts a new burst.
    """
    change_id = uuid7()
    now = datetime.now(UTC)
    insert = (
        postgresql_insert
        if session.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    statement = insert(PendingNotification).values(
        id=uuid7(),
        topic=topic,
        subject_id=subject_id,
        before=before,
        change_id=change_id,
        actor_user_id=actor_user_id,
        created_at=now,
        updated_at=now,
    )
    stale = col(PendingNotification.updated_at) < now - _STALE_AFTER
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["subject_id", "topic"],
            set_={
                "before": case(
                    (stale, statement.excluded.before),
                    else_=col(PendingNotification.before),
                ),
                "change_id": change_id,
                "actor_user_id": actor_user_id,
                "updated_at": now,
            },
        )
    )
    return change_id


async def is_held(session: AsyncSession, topic: HeldTopic, subject_id: UUID) -> bool:
    """Whether a notification on this subject and topic still waits."""
    result = await session.execute(
        select(PendingNotification.id).where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == topic,
        )
    )
    return result.first() is not None


async def release(session: AsyncSession, topic: HeldTopic, subject_id: UUID) -> bool:
    """Drop a held notification, and say whether one was waiting. Not committed."""
    result = await session.execute(
        delete(PendingNotification).where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == topic,
        )
    )
    return affected_rows(result) > 0


async def run_held_check(
    session: AsyncSession, topic: HeldTopic, subject_id: UUID, change_id: UUID
) -> None:
    """Send a held notification once its change settles.

    Only the check queued by the last change acts.
    """
    result = await session.execute(
        select(PendingNotification).where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == topic,
        )
    )
    held = result.scalar_one_or_none()
    if held is None or held.change_id != change_id:
        return
    before, actor_user_id = held.before, held.actor_user_id
    # Conditional: a change committed since the read stamps a new id, and its
    # own check must still find its row waiting.
    cleared = await session.execute(
        delete(PendingNotification).where(
            col(PendingNotification.id) == held.id,
            col(PendingNotification.change_id) == change_id,
        )
    )
    if affected_rows(cleared) == 0:
        await session.rollback()
        return
    await session.commit()
    await _SENDERS[topic](session, subject_id, before, actor_user_id)


async def _send_event_created(
    session: AsyncSession, event_id: UUID, _before: Any, actor_user_id: UUID
) -> None:
    """Tell the band about a new event, unless it is gone, over or cancelled.

    An event cancelled while it waits is not new to anyone. Its own status
    check tells the musicians who answered it.
    """
    result = await session.execute(
        select(Event)
        .where(col(Event.id) == event_id)
        .options(selectinload(Event.group))
    )
    event = result.scalar_one_or_none()
    # Nobody needs a push for an event that is already over, such as one
    # entered after the fact.
    if (
        event is None
        or event.has_ended()
        or event.confirmation_status == ConfirmationStatus.CANCELLED
    ):
        return
    await notify_event_created(
        session, event.fanfare_id, event_mention(event), actor_user_id
    )


async def _send_announcement_created(
    session: AsyncSession, announcement_id: UUID, _before: Any, actor_user_id: UUID
) -> None:
    """Tell the band about a new announcement, unless it is gone."""
    announcement = await session.get(Announcement, announcement_id)
    if announcement is None:
        return
    # The title is plain text; only the content is Markdown.
    await notify_announcement_created(
        session,
        announcement.fanfare_id,
        announcement.title or plain_excerpt(announcement.content),
        actor_user_id,
    )


async def _send_piece_created(
    session: AsyncSession, piece_id: UUID, _before: Any, actor_user_id: UUID
) -> None:
    """Tell the band about a new piece, unless it is gone or archived.

    A piece archived while it waits is never announced, nor is its archiving.
    """
    piece = await session.get(Piece, piece_id)
    if piece is None or not piece.is_active:
        return
    await notify_library_change(
        session, PIECE_CREATED, piece.fanfare_id, piece.title, actor_user_id
    )


async def _send_setlist_created(
    session: AsyncSession, setlist_id: UUID, _before: Any, actor_user_id: UUID
) -> None:
    """Tell the band about a new setlist, unless it is gone or archived."""
    setlist = await session.get(Setlist, setlist_id)
    if setlist is None or not setlist.is_active:
        return
    await notify_library_change(
        session, SETLIST_CREATED, setlist.fanfare_id, setlist.name, actor_user_id
    )


async def _send_expense_submitted(
    session: AsyncSession, expense_id: UUID, _before: Any, actor_user_id: UUID
) -> None:
    """Tell the board about a new expense claim, unless it is gone or settled."""
    result = await session.execute(
        select(Expense)
        .where(col(Expense.id) == expense_id)
        .options(selectinload(Expense.category))
    )
    expense = result.scalar_one_or_none()
    if expense is None or expense.status != ExpenseStatus.PENDING:
        return
    await notify_expense_submitted(session, expense.fanfare_id, expense, actor_user_id)


async def _send_board_invitation(
    session: AsyncSession, invitation_id: UUID, _before: Any, _actor: UUID
) -> None:
    """Tell a member they are invited onto the board, if it still stands."""
    result = await session.execute(
        select(Invitation)
        .where(col(Invitation.id) == invitation_id)
        .options(selectinload(Invitation.invited_by))
    )
    invitation = result.scalar_one_or_none()
    if invitation is None or not invitation.is_pending:
        return
    assert invitation.musician_id is not None  # a board invitation has its member
    await notify_board_invitation(
        session, invitation.musician_id, display_name(invitation.invited_by)
    )


async def _send_band_deletion(
    session: AsyncSession, fanfare_id: UUID, before: Any, actor_user_id: UUID
) -> None:
    """Tell the band its deletion was asked for or cancelled, if that stands."""
    fanfare = await session.get(Fanfare, fanfare_id)
    if fanfare is None:
        return
    requested = fanfare.deletion_requested_at is not None
    if requested == before:
        return
    notify = notify_deletion_requested if requested else notify_deletion_cancelled
    await notify(session, fanfare.id, fanfare.name, actor_user_id)


_SENDERS: dict[HeldTopic, Sender] = {
    HeldTopic.EVENT_CREATED: _send_event_created,
    HeldTopic.ANNOUNCEMENT_CREATED: _send_announcement_created,
    HeldTopic.PIECE_CREATED: _send_piece_created,
    HeldTopic.SETLIST_CREATED: _send_setlist_created,
    HeldTopic.EXPENSE_SUBMITTED: _send_expense_submitted,
    HeldTopic.BOARD_INVITATION: _send_board_invitation,
    HeldTopic.BAND_DELETION: _send_band_deletion,
}
