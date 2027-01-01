"""Notifications held back until a change settles.

A change that can be undone at once waits 30 seconds before it reaches the
band (see `tasks.schedule_held`). When the time is up, the notification
describes what stands then: a change undone in the meantime reaches nobody,
and a typo fixed in the meantime never shows.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID, uuid7

from sqlalchemy import case, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, delete, select

from fanfaron.config import settings
from fanfaron.database import affected_rows
from fanfaron.deleted_events import WITH_DELETED_EVENTS
from fanfaron.models import (
    Announcement,
    ConfirmationStatus,
    Event,
    Expense,
    ExpenseStatus,
    Fanfare,
    HeldTopic,
    Invitation,
    Musician,
    MusicianRole,
    PendingNotification,
    Piece,
    Setlist,
)
from fanfaron.services.activity import (
    plain_excerpt,
    record_board_change,
    record_event_status_change,
)
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.notification_kinds import (
    PIECE_ARCHIVED,
    PIECE_CREATED,
    PIECE_RESTORED,
    SETLIST_CREATED,
)
from fanfaron.services.notifications import (
    notify_announcement_created,
    notify_board_invitation,
    notify_board_own_role_changed,
    notify_deletion_cancelled,
    notify_deletion_requested,
    notify_event_cancelled,
    notify_event_confirmed,
    notify_event_created,
    notify_event_deleted,
    notify_event_restored,
    notify_expense_submitted,
    notify_library_change,
    notify_musician_role_changed,
)
from fanfaron.services.visibility import display_name

# A sender reads what it needs, and records the feed, before the check
# commits. It returns the push to send once committed, or None.
type Send = Callable[[], Awaitable[None]] | None
type Sender = Callable[[AsyncSession, PendingNotification], Awaitable[Send]]

# Well past the wait, so a check held up by a busy worker still counts.
_STALE_AFTER = timedelta(seconds=settings.event_notification_debounce_seconds * 10)

# Who changed a member's role, which says who hears of it.
BY_SELF = "self"
BY_BOARD = "board"


async def hold(
    session: AsyncSession,
    topic: HeldTopic,
    subject_id: UUID,
    actor_user_id: UUID,
    before: Any = None,
    detail: Any = None,
) -> UUID:
    """Hold a notification back until the change settles. Not committed.

    The first change of a burst keeps the state before it. Each change stamps a
    new change id, returned for the check to queue, and its own author and
    detail. One upsert, so two changes arriving together cannot both open a
    row.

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
        detail=detail,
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
                "detail": statement.excluded.detail,
                "change_id": change_id,
                "actor_user_id": actor_user_id,
                "updated_at": now,
            },
        )
    )
    return change_id


async def hold_change(
    session: AsyncSession,
    creation: HeldTopic,
    topic: HeldTopic,
    subject_id: UUID,
    actor_user_id: UUID,
    before: Any,
) -> tuple[HeldTopic, UUID]:
    """Hold a change back, and return the topic and change id to check. Not committed.

    While the creation still waits, the band has not heard of the subject: the
    change joins the creation, whose wait starts again. Its check then tells
    of the subject as it stands. The creation keeps its author; the change's
    author goes in its detail. A creation whose check was lost joins too, and
    is told at last.
    """
    change_id = uuid7()
    now = datetime.now(UTC)
    joined = await session.execute(
        update(PendingNotification)
        .where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == creation,
        )
        .values(change_id=change_id, detail=str(actor_user_id), updated_at=now)
    )
    if affected_rows(joined) > 0:
        return creation, change_id

    return topic, await hold(session, topic, subject_id, actor_user_id, before)


async def release(session: AsyncSession, topic: HeldTopic, subject_id: UUID) -> bool:
    """Drop a held notification, and say whether one was waiting. Not committed.

    A row whose check was lost still counts: nobody heard of its change.
    """
    result = await session.execute(
        delete(PendingNotification).where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == topic,
        )
    )
    return affected_rows(result) > 0


async def resume(
    session: AsyncSession, topic: HeldTopic, subject_id: UUID
) -> UUID | None:
    """Start the wait of a held notification again, if there is one. Returns
    the change id for the check to queue. Not committed."""
    change_id = uuid7()
    resumed = await session.execute(
        update(PendingNotification)
        .where(
            col(PendingNotification.subject_id) == subject_id,
            col(PendingNotification.topic) == topic,
        )
        .values(change_id=change_id, updated_at=datetime.now(UTC))
    )
    return change_id if affected_rows(resumed) > 0 else None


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

    # Claim the row with a conditional write: a change committed since the
    # read stamps a new id, and its own check must still find its row waiting.
    claim_id = uuid7()
    claimed = await session.execute(
        update(PendingNotification)
        .where(
            col(PendingNotification.id) == held.id,
            col(PendingNotification.change_id) == change_id,
        )
        .values(change_id=claim_id)
    )
    if affected_rows(claimed) == 0:
        await session.rollback()
        return

    # Read before the claim commits: a change waiting on the row then lands
    # after this read. A sender keeping the row stamps it anew, which spares
    # it here; the waiting change then joins that same row.
    send = await _SENDERS[topic](session, held)
    await session.execute(
        delete(PendingNotification).where(
            col(PendingNotification.id) == held.id,
            col(PendingNotification.change_id) == claim_id,
        )
    )
    await session.commit()
    if send is not None:
        await send()


async def _load_event(session: AsyncSession, event_id: UUID) -> Event | None:
    """An event, deleted or not, with its group, which its name in a push
    needs."""
    result = await session.execute(
        select(Event)
        .where(col(Event.id) == event_id)
        .options(selectinload(Event.group))
        .execution_options(**WITH_DELETED_EVENTS)
    )
    return result.scalar_one_or_none()


async def _send_event_created(session: AsyncSession, held: PendingNotification) -> Send:
    """Tell the band about a new event, as it stands, unless it is gone or over.

    Status changes made while it waited are part of the news. An event
    cancelled before anyone heard of it is not new to anyone: only the
    musicians who already answered present hear of it, as cancelled. An event
    confirmed meanwhile is new, and confirmed to those who already answered.

    An event deleted before anyone heard of it reaches the same musicians as
    a cancelled one. It stays untold, for the band to hear of it if the board
    restores it.
    """
    event = await _load_event(session, held.subject_id)
    if event is None:
        return None

    status_user_id = UUID(held.detail) if held.detail else held.actor_user_id
    if event.deleted_at is not None:
        await _still_untold(session, held, held.before)
        if event.has_ended():
            return None

        return partial(
            notify_event_deleted,
            session,
            event.id,
            event_mention(event),
            event.fanfare_id,
            status_user_id,
            board=False,
        )

    changed = event.confirmation_status != held.before
    if changed:
        record_event_status_change(session, event=event, actor_id=status_user_id)

    # Nobody needs a push for an event that is already over, such as one
    # entered after the fact.
    if event.has_ended():
        return None

    mention = event_mention(event)
    if event.confirmation_status == ConfirmationStatus.CANCELLED:
        await _still_untold(session, held, event.confirmation_status)
        if not changed:
            return None

        return partial(
            notify_event_cancelled,
            session,
            event.id,
            mention,
            event.fanfare_id,
            status_user_id,
            board=False,
        )

    created = partial(
        notify_event_created,
        session,
        event.fanfare_id,
        event.id,
        mention,
        held.actor_user_id,
        also_knows=status_user_id,
    )
    if not changed or event.confirmation_status != ConfirmationStatus.CONFIRMED:
        return created

    async def created_then_confirmed() -> None:
        """Tell the band of the event, then who answered of its confirmation."""
        await created()
        await notify_event_confirmed(session, event.id, mention, status_user_id)

    return created_then_confirmed


async def _still_untold(
    session: AsyncSession, held: PendingNotification, now: Any
) -> None:
    """Keep a change nobody was told of, with no check of its own.

    The band hears of it if a later change brings the subject back. The row
    goes with its subject.
    """
    await session.execute(
        update(PendingNotification)
        .where(col(PendingNotification.id) == held.id)
        .values(change_id=uuid7(), before=now, detail=None)
    )


async def _send_event_status(session: AsyncSession, held: PendingNotification) -> Send:
    """Tell the musicians an event was confirmed or cancelled, if that stands.

    The change of an event deleted meanwhile stays untold, for them to hear
    of it if the board restores the event."""
    event = await _load_event(session, held.subject_id)
    if event is None or event.confirmation_status == held.before:
        return None

    if event.deleted_at is not None:
        await _still_untold(session, held, held.before)
        return None

    record_event_status_change(session, event=event, actor_id=held.actor_user_id)
    if event.has_ended():
        return None

    mention = event_mention(event)
    if event.confirmation_status == ConfirmationStatus.CANCELLED:
        return partial(
            notify_event_cancelled,
            session,
            event.id,
            mention,
            event.fanfare_id,
            held.actor_user_id,
        )

    if event.confirmation_status == ConfirmationStatus.CONFIRMED:
        return partial(
            notify_event_confirmed, session, event.id, mention, held.actor_user_id
        )

    return None


async def _send_event_deletion(
    session: AsyncSession, held: PendingNotification
) -> Send:
    """Tell who expected an event that it was deleted or is back, if that
    stands. Nobody hears of an event already over. Nor of a cancelled one
    restored: it would read as if it took place after all."""
    event = await _load_event(session, held.subject_id)
    if event is None or event.has_ended():
        return None

    deleted = event.deleted_at is not None
    if deleted == held.before:
        return None

    if not deleted and event.confirmation_status == ConfirmationStatus.CANCELLED:
        return None

    return partial(
        notify_event_deleted if deleted else notify_event_restored,
        session,
        event.id,
        event_mention(event),
        event.fanfare_id,
        held.actor_user_id,
    )


async def _send_member_role(session: AsyncSession, held: PendingNotification) -> Send:
    """Announce a role change, if the role that stands differs from the one before.

    The last change says who hears of it: the board when the member changed
    their own role, the member when the board did, unless they have left since.
    A seat on the board won or lost goes to the band's feed either way.
    """
    result = await session.execute(
        select(Musician)
        .where(col(Musician.id) == held.subject_id)
        .options(selectinload(Musician.user), selectinload(Musician.fanfare))
    )
    musician = result.scalar_one_or_none()
    if musician is None or musician.role == held.before:
        return None

    if musician.is_board != (held.before == MusicianRole.BOARD):
        record_board_change(
            session,
            fanfare_id=musician.fanfare_id,
            musician_id=musician.id,
            actor_id=held.actor_user_id,
            granted=musician.is_board,
        )

    if held.detail == BY_SELF:
        return partial(
            notify_board_own_role_changed,
            session,
            musician.fanfare_id,
            display_name(musician.user),
            musician.role,
            held.actor_user_id,
        )

    if musician.left_at is None:
        return partial(
            notify_musician_role_changed,
            session,
            musician.id,
            musician.role,
        )

    return None


async def _send_announcement_created(
    session: AsyncSession, held: PendingNotification
) -> Send:
    """Tell the band about a new announcement, unless it is gone."""
    announcement = await session.get(Announcement, held.subject_id)
    if announcement is None:
        return None

    # The title is plain text; only the content is Markdown.
    return partial(
        notify_announcement_created,
        session,
        announcement.fanfare_id,
        announcement.id,
        announcement.title or plain_excerpt(announcement.content),
        held.actor_user_id,
    )


async def _send_piece_created(session: AsyncSession, held: PendingNotification) -> Send:
    """Tell the band about a new piece, unless it is gone or archived.

    A piece archived while it waits is never announced, nor is its archiving.
    """
    piece = await session.get(Piece, held.subject_id)
    if piece is None:
        return None

    if not piece.is_active:
        await _still_untold(session, held, piece.is_active)
        return None

    restored_by = UUID(held.detail) if held.detail else None
    return partial(
        notify_library_change,
        session,
        PIECE_CREATED,
        piece.fanfare_id,
        f"partitions/{piece.id}",
        piece.title,
        held.actor_user_id,
        also_knows=restored_by,
    )


async def _send_piece_state(session: AsyncSession, held: PendingNotification) -> Send:
    """Tell the band a piece was archived or restored, if that stands."""
    piece = await session.get(Piece, held.subject_id)
    if piece is None or piece.is_active == held.before:
        return None

    return partial(
        notify_library_change,
        session,
        PIECE_RESTORED if piece.is_active else PIECE_ARCHIVED,
        piece.fanfare_id,
        f"partitions/{piece.id}",
        piece.title,
        held.actor_user_id,
    )


async def _send_setlist_created(
    session: AsyncSession, held: PendingNotification
) -> Send:
    """Tell the band about a new setlist, unless it is gone or archived."""
    setlist = await session.get(Setlist, held.subject_id)
    if setlist is None or not setlist.is_active:
        return None

    return partial(
        notify_library_change,
        session,
        SETLIST_CREATED,
        setlist.fanfare_id,
        f"partitions/setlists/{setlist.id}",
        setlist.name,
        held.actor_user_id,
    )


async def _send_expense_submitted(
    session: AsyncSession, held: PendingNotification
) -> Send:
    """Tell the board about a new expense claim, unless it is gone or settled."""
    result = await session.execute(
        select(Expense)
        .where(col(Expense.id) == held.subject_id)
        .options(selectinload(Expense.category))
    )
    expense = result.scalar_one_or_none()
    if expense is None or expense.status != ExpenseStatus.PENDING:
        return None

    return partial(
        notify_expense_submitted,
        session,
        expense.fanfare_id,
        expense,
        held.actor_user_id,
    )


async def _send_board_invitation(
    session: AsyncSession, held: PendingNotification
) -> Send:
    """Tell a member they are invited onto the board, if it still stands."""
    result = await session.execute(
        select(Invitation)
        .where(col(Invitation.id) == held.subject_id)
        .options(selectinload(Invitation.invited_by), selectinload(Invitation.fanfare))
    )
    invitation = result.scalar_one_or_none()
    if invitation is None or not invitation.is_pending:
        return None

    assert invitation.musician_id is not None  # a board invitation has its member
    return partial(
        notify_board_invitation,
        session,
        invitation.musician_id,
        display_name(invitation.invited_by),
        invitation.fanfare.slug,
    )


async def _send_band_deletion(session: AsyncSession, held: PendingNotification) -> Send:
    """Tell the band its deletion was asked for or cancelled, if that stands."""
    fanfare = await session.get(Fanfare, held.subject_id)
    if fanfare is None:
        return None

    requested = fanfare.deletion_requested_at is not None
    if requested == held.before:
        return None

    notify = notify_deletion_requested if requested else notify_deletion_cancelled
    return partial(notify, session, fanfare.id, held.actor_user_id)


_SENDERS: dict[HeldTopic, Sender] = {
    HeldTopic.EVENT_CREATED: _send_event_created,
    HeldTopic.EVENT_STATUS: _send_event_status,
    HeldTopic.EVENT_DELETION: _send_event_deletion,
    HeldTopic.MEMBER_ROLE: _send_member_role,
    HeldTopic.ANNOUNCEMENT_CREATED: _send_announcement_created,
    HeldTopic.PIECE_CREATED: _send_piece_created,
    HeldTopic.PIECE_STATE: _send_piece_state,
    HeldTopic.SETLIST_CREATED: _send_setlist_created,
    HeldTopic.EXPENSE_SUBMITTED: _send_expense_submitted,
    HeldTopic.BOARD_INVITATION: _send_board_invitation,
    HeldTopic.BAND_DELETION: _send_band_deletion,
}
