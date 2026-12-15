from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlmodel import select

from fanfaron import tasks
from fanfaron.config import settings
from fanfaron.models import (
    ConfirmationStatus,
    ExpenseStatus,
    HeldTopic,
    InvitationKind,
    MusicianRole,
    PendingNotification,
    Setlist,
)
from fanfaron.services import held_notifications
from fanfaron.services.held_notifications import hold, release, run_held_check
from fanfaron.services.notification_kinds import PIECE_CREATED, SETLIST_CREATED
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)
from tests.test_services_event_notifications import _race_after_read, _stored

pytestmark = pytest.mark.asyncio


async def _band(session):
    """A band with one member, and the user who acts."""
    fanfare, actor, member_user = FanfareFactory(), UserFactory(), UserFactory()
    session.add_all([fanfare, actor, member_user])
    await session.flush()
    member = MusicianFactory(fanfare_id=fanfare.id, user_id=member_user.id)
    session.add(member)
    await session.commit()
    return fanfare, actor, member


async def _held(session, topic, subject_id, actor_id, before=None):
    """Hold a notification and commit it, as a request would."""
    change_id = await hold(session, topic, subject_id, actor_id, before)
    await session.commit()
    return change_id


async def _check(session, topic, subject_id, change_id, sender):
    """Run the check with one notification patched, and return its mock."""
    with patch.object(held_notifications, sender, new_callable=AsyncMock) as notify:
        await run_held_check(session, topic, subject_id, change_id)
    return notify


async def _rows(session):
    """The notifications still held."""
    return (await session.execute(select(PendingNotification))).scalars().all()


async def test_the_first_change_keeps_the_state_before(async_session):
    """A burst keeps the state before its first change, and its last author."""
    fanfare, actor, _ = await _band(async_session)
    other = uuid4()

    first = await _held(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, False
    )
    last = await _held(async_session, HeldTopic.BAND_DELETION, fanfare.id, other, True)

    [row] = await _rows(async_session)
    await async_session.refresh(row)
    assert first != last == row.change_id
    assert (row.before, row.actor_user_id) == (False, other)
    assert str(row) == f"band_deletion {fanfare.id}"


async def test_a_row_whose_check_was_lost_starts_a_new_burst(async_session):
    """A row long past its wait lost its check: its state before is stale."""
    fanfare, actor, _ = await _band(async_session)
    await _held(async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, False)
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    await async_session.execute(
        text("UPDATE pending_notification SET updated_at = :at"), {"at": long_ago}
    )
    await async_session.commit()

    await _held(async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, True)

    [row] = await _rows(async_session)
    await async_session.refresh(row)
    assert row.before is True


async def test_release_says_whether_a_notification_waited(async_session):
    fanfare, actor, _ = await _band(async_session)
    await _held(async_session, HeldTopic.EVENT_CREATED, fanfare.id, actor.id)

    assert await release(async_session, HeldTopic.EVENT_CREATED, fanfare.id) is True
    assert await release(async_session, HeldTopic.EVENT_CREATED, fanfare.id) is False


async def test_a_check_of_an_older_change_does_nothing(async_session):
    """Only the check queued by the last change acts."""
    fanfare, actor, _ = await _band(async_session)
    event = EventFactory(fanfare_id=fanfare.id, start_date=datetime.now(UTC))
    async_session.add(event)
    await async_session.commit()
    await _held(async_session, HeldTopic.EVENT_CREATED, event.id, actor.id)

    notify = await _check(
        async_session,
        HeldTopic.EVENT_CREATED,
        event.id,
        uuid4(),
        "notify_event_created",
    )

    notify.assert_not_awaited()
    assert len(await _rows(async_session)) == 1


async def test_a_check_leaves_a_newer_change_to_its_own_check(
    async_session, monkeypatch
):
    fanfare, actor, _ = await _band(async_session)
    first = await _held(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, False
    )
    newer = uuid4()
    _race_after_read(
        monkeypatch,
        async_session,
        "execute",
        "UPDATE pending_notification SET change_id = :newer",
        newer=newer.hex,
    )

    notify = await _check(
        async_session,
        HeldTopic.BAND_DELETION,
        fanfare.id,
        first,
        "notify_deletion_requested",
    )

    notify.assert_not_awaited()
    sql = "SELECT change_id FROM pending_notification"
    assert await _stored(async_session, sql) == newer


@pytest.mark.parametrize(
    ("start", "sent"),
    [(timedelta(days=3), True), (timedelta(days=-7), False)],
)
async def test_a_new_event_is_told_until_it_is_over(async_session, start, sent):
    """An event entered after the fact sends no push."""
    fanfare, actor, _ = await _band(async_session)
    event = EventFactory(fanfare_id=fanfare.id, start_date=datetime.now(UTC) + start)
    async_session.add(event)
    await async_session.commit()
    change = await _held(async_session, HeldTopic.EVENT_CREATED, event.id, actor.id)

    notify = await _check(
        async_session,
        HeldTopic.EVENT_CREATED,
        event.id,
        change,
        "notify_event_created",
    )

    assert notify.await_count == sent
    assert await _rows(async_session) == []


@pytest.mark.parametrize(
    ("topic", "sender"),
    [
        (HeldTopic.EVENT_CREATED, "notify_event_created"),
        (HeldTopic.ANNOUNCEMENT_CREATED, "notify_announcement_created"),
        (HeldTopic.PIECE_CREATED, "notify_library_change"),
        (HeldTopic.SETLIST_CREATED, "notify_library_change"),
        (HeldTopic.EXPENSE_SUBMITTED, "notify_expense_submitted"),
        (HeldTopic.BOARD_INVITATION, "notify_board_invitation"),
        (HeldTopic.BAND_DELETION, "notify_deletion_requested"),
    ],
)
async def test_something_deleted_while_it_waits_reaches_nobody(
    async_session, topic, sender
):
    """A thing created by mistake and deleted at once is never announced."""
    _, actor, _ = await _band(async_session)
    gone = uuid4()
    change = await _held(async_session, topic, gone, actor.id, False)

    notify = await _check(async_session, topic, gone, change, sender)

    notify.assert_not_awaited()
    assert await _rows(async_session) == []


async def test_a_new_announcement_shows_its_text_as_it_stands(async_session):
    """A typo fixed while the announcement waits never shows."""
    fanfare, actor, member = await _band(async_session)
    announcement = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=member.id, title="", content="Rehersal"
    )
    async_session.add(announcement)
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.ANNOUNCEMENT_CREATED, announcement.id, actor.id
    )
    announcement.content = "**Rehearsal** moved"
    await async_session.commit()

    notify = await _check(
        async_session,
        HeldTopic.ANNOUNCEMENT_CREATED,
        announcement.id,
        change,
        "notify_announcement_created",
    )

    notify.assert_awaited_once_with(
        async_session, fanfare.id, "Rehearsal moved", actor.id
    )


async def test_a_new_piece_is_told_by_its_title(async_session):
    fanfare, actor, _ = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Zombie")
    async_session.add(piece)
    await async_session.commit()
    change = await _held(async_session, HeldTopic.PIECE_CREATED, piece.id, actor.id)

    notify = await _check(
        async_session,
        HeldTopic.PIECE_CREATED,
        piece.id,
        change,
        "notify_library_change",
    )

    notify.assert_awaited_once_with(
        async_session, PIECE_CREATED, fanfare.id, "Zombie", actor.id
    )


async def test_a_copied_setlist_renamed_at_once_is_told_by_its_new_name(
    async_session,
):
    fanfare, actor, _ = await _band(async_session)
    setlist = Setlist(fanfare_id=fanfare.id, name="Spring Concert (copy)")
    async_session.add(setlist)
    await async_session.commit()
    change = await _held(async_session, HeldTopic.SETLIST_CREATED, setlist.id, actor.id)
    setlist.name = "Summer Concert"
    await async_session.commit()

    notify = await _check(
        async_session,
        HeldTopic.SETLIST_CREATED,
        setlist.id,
        change,
        "notify_library_change",
    )

    notify.assert_awaited_once_with(
        async_session, SETLIST_CREATED, fanfare.id, "Summer Concert", actor.id
    )


async def test_a_new_expense_claim_reaches_the_board(async_session):
    fanfare, actor, member = await _band(async_session)
    expense = ExpenseFactory(fanfare_id=fanfare.id, musician_id=member.id)
    async_session.add(expense)
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.EXPENSE_SUBMITTED, expense.id, actor.id
    )

    notify = await _check(
        async_session,
        HeldTopic.EXPENSE_SUBMITTED,
        expense.id,
        change,
        "notify_expense_submitted",
    )

    _session, fanfare_id, sent, actor_id = notify.await_args.args
    assert (fanfare_id, sent.id, actor_id) == (fanfare.id, expense.id, actor.id)


@pytest.mark.parametrize(("withdrawn", "sent"), [(False, True), (True, False)])
async def test_a_board_invitation_is_told_while_it_stands(
    async_session, withdrawn, sent
):
    """An invitation onto the board withdrawn at once reaches nobody."""
    fanfare, actor, member = await _band(async_session)
    invitation = InvitationFactory(
        kind=InvitationKind.BOARD,
        role=MusicianRole.BOARD,
        fanfare_id=fanfare.id,
        user_id=member.user_id,
        musician_id=member.id,
        invited_by_id=actor.id,
        resolved_at=datetime.now(UTC) if withdrawn else None,
    )
    async_session.add(invitation)
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.BOARD_INVITATION, invitation.id, actor.id
    )

    notify = await _check(
        async_session,
        HeldTopic.BOARD_INVITATION,
        invitation.id,
        change,
        "notify_board_invitation",
    )

    assert notify.await_args_list == (
        [((async_session, member.id, actor.name),)] if sent else []
    )


@pytest.mark.parametrize(
    ("before", "requested", "sender"),
    [
        (False, True, "notify_deletion_requested"),
        (True, False, "notify_deletion_cancelled"),
    ],
)
async def test_a_deletion_of_the_band_is_told_when_it_stands(
    async_session, before, requested, sender
):
    fanfare, actor, _ = await _band(async_session)
    fanfare.deletion_requested_at = datetime.now(UTC) if requested else None
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, before
    )

    notify = await _check(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, change, sender
    )

    notify.assert_awaited_once_with(async_session, fanfare.id, fanfare.name, actor.id)


async def test_a_deletion_of_the_band_cancelled_at_once_reaches_nobody(
    async_session,
):
    fanfare, actor, _ = await _band(async_session)
    change = await _held(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, False
    )

    with (
        patch.object(
            held_notifications, "notify_deletion_requested", new_callable=AsyncMock
        ) as requested,
        patch.object(
            held_notifications, "notify_deletion_cancelled", new_callable=AsyncMock
        ) as cancelled,
    ):
        await run_held_check(async_session, HeldTopic.BAND_DELETION, fanfare.id, change)

    requested.assert_not_awaited()
    cancelled.assert_not_awaited()


async def test_the_held_actor_opens_a_session(async_session, monkeypatch):
    """The delayed check opens its own session; an unknown id leaves nothing."""

    @asynccontextmanager
    async def fake_session():
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    await tasks.evaluate_held_impl("band_deletion", str(uuid4()), str(uuid4()))


async def test_a_held_notification_is_checked_after_the_wait(
    async_session, monkeypatch
):
    sent = []
    monkeypatch.setattr(
        tasks.evaluate_held, "send_with_options", lambda **kw: sent.append(kw)
    )
    subject, change = uuid4(), uuid4()

    await tasks.schedule_held(HeldTopic.PIECE_CREATED, subject, change)

    assert sent == [
        {
            "args": ("piece_created", str(subject), str(change)),
            "delay": settings.event_notification_debounce_seconds * 1000,
        }
    ]


async def test_without_a_broker_the_notification_goes_out_at_once(
    async_session, monkeypatch, caplog
):
    """A notification that cannot wait is sent at once rather than lost."""

    def explode(**kwargs):
        raise RuntimeError("broker down")

    @asynccontextmanager
    async def fake_session():
        yield async_session

    monkeypatch.setattr(tasks.evaluate_held, "send_with_options", explode)
    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    fanfare, actor, _ = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Zombie")
    async_session.add(piece)
    await async_session.commit()
    change = await _held(async_session, HeldTopic.PIECE_CREATED, piece.id, actor.id)

    with patch.object(
        held_notifications, "notify_library_change", new_callable=AsyncMock
    ) as notify:
        await tasks.schedule_held(HeldTopic.PIECE_CREATED, piece.id, change)

    notify.assert_awaited_once()
    assert "sending it now" in caplog.text


async def _undone(session, topic, fanfare, member):
    """Something new, undone while its notification waits."""
    if topic == HeldTopic.EVENT_CREATED:
        thing = EventFactory(
            fanfare_id=fanfare.id,
            start_date=datetime.now(UTC) + timedelta(days=3),
            confirmation_status=ConfirmationStatus.CANCELLED,
        )
    elif topic == HeldTopic.PIECE_CREATED:
        thing = PieceFactory(fanfare_id=fanfare.id, is_active=False)
    elif topic == HeldTopic.SETLIST_CREATED:
        thing = Setlist(fanfare_id=fanfare.id, name="Spring Concert", is_active=False)
    else:
        thing = ExpenseFactory(
            fanfare_id=fanfare.id,
            musician_id=member.id,
            status=ExpenseStatus.REIMBURSED,
        )
    session.add(thing)
    await session.commit()
    return thing


@pytest.mark.parametrize(
    ("topic", "sender"),
    [
        (HeldTopic.EVENT_CREATED, "notify_event_created"),
        (HeldTopic.PIECE_CREATED, "notify_library_change"),
        (HeldTopic.SETLIST_CREATED, "notify_library_change"),
        (HeldTopic.EXPENSE_SUBMITTED, "notify_expense_submitted"),
    ],
)
async def test_something_undone_while_it_waits_is_not_new(async_session, topic, sender):
    """An event cancelled, a piece or setlist archived, a claim already settled
    while the notification waits: nobody is told it is new."""
    fanfare, actor, member = await _band(async_session)
    thing = await _undone(async_session, topic, fanfare, member)
    change = await _held(async_session, topic, thing.id, actor.id)

    notify = await _check(async_session, topic, thing.id, change, sender)

    notify.assert_not_awaited()
