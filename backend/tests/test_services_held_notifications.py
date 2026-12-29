from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import ANY, AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlmodel import select, update

from fanfaron import tasks
from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ActivityType,
    ConfirmationStatus,
    ExpenseStatus,
    HeldTopic,
    InvitationKind,
    MusicianRole,
    PendingNotification,
    Setlist,
)
from fanfaron.services import held_notifications
from fanfaron.services.held_notifications import (
    BY_BOARD,
    BY_SELF,
    hold,
    hold_change,
    release,
    run_held_check,
)
from fanfaron.services.notification_kinds import (
    PIECE_ARCHIVED,
    PIECE_CREATED,
    PIECE_RESTORED,
    SETLIST_CREATED,
)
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
    """Hold a notification and commit it, as a request would.

    An event is created pending, unless the test says otherwise.
    """
    if topic == HeldTopic.EVENT_CREATED and before is None:
        before = ConfirmationStatus.PENDING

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
    await _stale(async_session)

    await _held(async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, True)

    [row] = await _rows(async_session)
    await async_session.refresh(row)
    assert row.before is True


async def test_release_says_whether_a_notification_waited(async_session):
    """Release reports whether a notification was waiting."""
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
    """A check that finds a newer change sends nothing and leaves it waiting."""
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
        async_session, fanfare.id, announcement.id, "Rehearsal moved", actor.id
    )


async def test_a_new_piece_is_told_by_its_title(async_session):
    """A new piece is announced with its title and a link to it."""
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
        async_session,
        PIECE_CREATED,
        fanfare.id,
        f"partitions/{piece.id}",
        "Zombie",
        actor.id,
        also_knows=None,
    )


async def test_a_copied_setlist_renamed_at_once_is_told_by_its_new_name(
    async_session,
):
    """A setlist renamed while it waits is announced by its new name."""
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
        async_session,
        SETLIST_CREATED,
        fanfare.id,
        f"partitions/setlists/{setlist.id}",
        "Summer Concert",
        actor.id,
    )


async def test_a_new_expense_claim_reaches_the_board(async_session):
    """A new expense claim is sent to the board once the wait ends."""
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
        [((async_session, member.id, actor.name, fanfare.slug),)] if sent else []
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
    """A band deletion request or its cancelling is told if it holds after the wait."""
    fanfare, actor, _ = await _band(async_session)
    fanfare.deletion_requested_at = datetime.now(UTC) if requested else None
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, actor.id, before
    )

    notify = await _check(
        async_session, HeldTopic.BAND_DELETION, fanfare.id, change, sender
    )

    notify.assert_awaited_once_with(async_session, fanfare.id, actor.id)


async def test_a_deletion_of_the_band_cancelled_at_once_reaches_nobody(
    async_session,
):
    """A band deletion requested and cancelled within the wait sends nothing."""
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
    """The delayed check opens its own session and runs on it, with the topic
    and each id in its place."""
    calls = []

    @asynccontextmanager
    async def fake_session():
        yield async_session

    async def check(*args):
        """Keep what the check was called with."""
        calls.append(args)

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    monkeypatch.setattr("fanfaron.tasks.run_held_check", check)
    subject, change = uuid4(), uuid4()

    await tasks.evaluate_held_impl("band_deletion", str(subject), str(change))

    assert calls == [(async_session, HeldTopic.BAND_DELETION, subject, change)]


async def test_a_held_notification_is_checked_after_the_wait(
    async_session, monkeypatch
):
    """A held notification queues its check to run after the wait."""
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
        thing = PieceFactory(fanfare_id=fanfare.id, title="Zombie", is_active=False)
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


async def _state_check(session, piece, sender="notify_library_change"):
    """Run the check of the piece's held archive."""
    [held] = [row for row in await _rows(session) if row.topic == HeldTopic.PIECE_STATE]
    return await _check(
        session, HeldTopic.PIECE_STATE, piece.id, held.change_id, sender
    )


@pytest.mark.parametrize(
    ("before", "now", "kind"),
    [(True, False, PIECE_ARCHIVED), (False, True, PIECE_RESTORED), (True, True, None)],
)
async def test_an_archive_is_told_when_it_stands(async_session, before, now, kind):
    """A piece archived or brought back reaches the band; one put back at once
    reaches nobody."""
    fanfare, actor, _ = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Zombie", is_active=now)
    async_session.add(piece)
    await async_session.commit()
    await _held(async_session, HeldTopic.PIECE_STATE, piece.id, actor.id, before)

    notify = await _state_check(async_session, piece)

    assert notify.await_args_list == (
        [
            (
                (
                    async_session,
                    kind,
                    fanfare.id,
                    f"partitions/{piece.id}",
                    "Zombie",
                    actor.id,
                ),
            )
        ]
        if kind
        else []
    )


async def _event_with_status(session, fanfare, actor, before, now):
    """An upcoming event whose status went from `before` to `now`, held."""
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
        confirmation_status=now,
    )
    session.add(event)
    await session.commit()
    change = await _held(session, HeldTopic.EVENT_STATUS, event.id, actor.id, before)
    return event, change


async def _activities(session):
    """The types of the activities in the feed."""
    return [a.type for a in (await session.execute(select(Activity))).scalars()]


@pytest.mark.parametrize(
    ("now", "sender", "activity"),
    [
        ("CANCELLED", "notify_event_cancelled", ActivityType.EVENT_CANCELLED),
        ("CONFIRMED", "notify_event_confirmed", ActivityType.EVENT_CONFIRMED),
    ],
)
async def test_a_status_change_is_told_when_it_stands(
    async_session, now, sender, activity
):
    """A status change that still holds after the wait is told and goes to the feed."""
    fanfare, actor, _ = await _band(async_session)
    event, change = await _event_with_status(
        async_session, fanfare, actor, "PENDING", now
    )

    notify = await _check(
        async_session, HeldTopic.EVENT_STATUS, event.id, change, sender
    )

    notify.assert_awaited_once()
    assert await _activities(async_session) == [activity]


async def test_a_status_put_back_at_once_reaches_nobody(async_session):
    """A status put back within the wait sends nothing and adds nothing to the feed."""
    fanfare, actor, _ = await _band(async_session)
    event, change = await _event_with_status(
        async_session, fanfare, actor, "PENDING", "PENDING"
    )

    notify = await _check(
        async_session,
        HeldTopic.EVENT_STATUS,
        event.id,
        change,
        "notify_event_cancelled",
    )

    notify.assert_not_awaited()
    assert await _activities(async_session) == []


async def test_a_status_change_of_an_event_gone_reaches_nobody(async_session):
    """A status change of an event deleted meanwhile sends nothing."""
    _, actor, _ = await _band(async_session)
    gone = uuid4()
    change = await _held(
        async_session, HeldTopic.EVENT_STATUS, gone, actor.id, "PENDING"
    )

    notify = await _check(
        async_session, HeldTopic.EVENT_STATUS, gone, change, "notify_event_cancelled"
    )

    notify.assert_not_awaited()


async def _role_change(session, member, actor, before, now, origin, **fields):
    """A member whose role went from `before` to `now`, held."""
    member.role = now
    for name, value in fields.items():
        setattr(member, name, value)

    await session.commit()
    change = await hold(
        session, HeldTopic.MEMBER_ROLE, member.id, actor.id, before, origin
    )
    await session.commit()
    return change


@pytest.mark.parametrize(
    ("origin", "sender"),
    [
        (BY_SELF, "notify_board_own_role_changed"),
        (BY_BOARD, "notify_musician_role_changed"),
    ],
)
async def test_the_last_change_of_a_role_says_who_hears_of_it(
    async_session, origin, sender
):
    """Who made the last role change decides who hears of it.

    A move to guest stays out of the feed.
    """
    fanfare, actor, member = await _band(async_session)
    change = await _role_change(
        async_session, member, actor, MusicianRole.MEMBER, MusicianRole.GUEST, origin
    )

    notify = await _check(
        async_session, HeldTopic.MEMBER_ROLE, member.id, change, sender
    )

    notify.assert_awaited_once()
    assert await _activities(async_session) == []


async def test_a_seat_on_the_board_goes_to_the_feed(async_session):
    """A member moved onto the board shows in the feed."""
    fanfare, actor, member = await _band(async_session)
    change = await _role_change(
        async_session, member, actor, MusicianRole.MEMBER, MusicianRole.BOARD, BY_BOARD
    )

    await _check(
        async_session,
        HeldTopic.MEMBER_ROLE,
        member.id,
        change,
        "notify_musician_role_changed",
    )

    assert await _activities(async_session) == [ActivityType.BOARD_GRANTED]


async def test_a_role_put_back_or_a_member_gone_reaches_nobody(async_session):
    """A role put back, a member who left or an unknown member sends nothing."""
    fanfare, actor, member = await _band(async_session)
    change = await _role_change(
        async_session, member, actor, MusicianRole.MEMBER, MusicianRole.MEMBER, BY_BOARD
    )
    put_back = await _check(
        async_session,
        HeldTopic.MEMBER_ROLE,
        member.id,
        change,
        "notify_musician_role_changed",
    )
    change = await _role_change(
        async_session,
        member,
        actor,
        MusicianRole.MEMBER,
        MusicianRole.GUEST,
        BY_BOARD,
        left_at=datetime.now(UTC),
    )
    gone = await _check(
        async_session,
        HeldTopic.MEMBER_ROLE,
        member.id,
        change,
        "notify_musician_role_changed",
    )
    unknown = uuid4()
    change = await _held(
        async_session, HeldTopic.MEMBER_ROLE, unknown, actor.id, MusicianRole.MEMBER
    )
    missing = await _check(
        async_session,
        HeldTopic.MEMBER_ROLE,
        unknown,
        change,
        "notify_musician_role_changed",
    )

    put_back.assert_not_awaited()
    gone.assert_not_awaited()
    missing.assert_not_awaited()


async def test_the_detail_follows_the_last_change(async_session):
    """Two role changes keep the first role before and the origin of the last one."""
    fanfare, actor, member = await _band(async_session)
    await hold(
        async_session, HeldTopic.MEMBER_ROLE, member.id, actor.id, "MEMBER", BY_SELF
    )
    await hold(
        async_session, HeldTopic.MEMBER_ROLE, member.id, actor.id, "GUEST", BY_BOARD
    )
    await async_session.commit()

    [row] = await _rows(async_session)
    await async_session.refresh(row)
    assert (row.before, row.detail) == ("MEMBER", BY_BOARD)


async def _stale(session):
    """Age every held notification well past its wait."""
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    await session.execute(update(PendingNotification).values(updated_at=long_ago))
    await session.commit()


async def _new_event(session, fanfare, now, days=3):
    """An event whose status is now `now`."""
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=days),
        confirmation_status=now,
    )
    session.add(event)
    await session.commit()
    return event


async def _someone(session):
    """Another user, who changes the status of an event."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    return user.id


async def test_a_change_joins_a_creation_that_waits(async_session):
    """The creation waits again, from the change, and keeps its author."""
    fanfare, creator, _ = await _band(async_session)
    canceller = await _someone(async_session)
    event = await _new_event(async_session, fanfare, "CANCELLED")
    first = await _held(async_session, HeldTopic.EVENT_CREATED, event.id, creator.id)

    topic, change = await hold_change(
        async_session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_STATUS,
        event.id,
        canceller,
        "PENDING",
    )
    await async_session.commit()
    stale_check = await _check(
        async_session,
        HeldTopic.EVENT_CREATED,
        event.id,
        first,
        "notify_event_cancelled",
    )

    [row] = await _rows(async_session)
    await async_session.refresh(row)
    assert topic == HeldTopic.EVENT_CREATED
    assert row.change_id == change != first
    assert (row.actor_user_id, row.detail) == (creator.id, str(canceller))
    stale_check.assert_not_awaited()


async def test_a_change_after_the_creation_was_told_waits_on_its_own(async_session):
    """With no creation waiting, a status change waits and is told on its own."""
    fanfare, actor, _ = await _band(async_session)
    event = await _new_event(async_session, fanfare, "CONFIRMED")

    topic, change = await hold_change(
        async_session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_STATUS,
        event.id,
        actor.id,
        "PENDING",
    )
    await async_session.commit()
    notify = await _check(
        async_session, topic, event.id, change, "notify_event_confirmed"
    )

    assert topic == HeldTopic.EVENT_STATUS
    notify.assert_awaited_once()


async def test_a_creation_whose_check_was_lost_is_told_with_the_next_change(
    async_session,
):
    """Nobody heard of the event: it is new, and its deletion would reach only
    who answered present."""
    fanfare, actor, _ = await _band(async_session)
    event = await _new_event(async_session, fanfare, "CONFIRMED")
    event_id, actor_id = event.id, actor.id
    await _held(async_session, HeldTopic.EVENT_CREATED, event_id, actor_id)
    await _stale(async_session)
    assert await release(async_session, HeldTopic.EVENT_CREATED, event_id) is True
    await async_session.rollback()

    topic, change = await hold_change(
        async_session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_STATUS,
        event_id,
        actor_id,
        "PENDING",
    )
    await async_session.commit()
    notify = await _check(
        async_session, topic, event_id, change, "notify_event_created"
    )

    assert topic == HeldTopic.EVENT_CREATED
    notify.assert_awaited_once()


@pytest.mark.parametrize(
    ("before", "now", "changed_by", "told", "feed"),
    [
        # Cancelled while it waited: only who answered present hears of it.
        ("PENDING", "CANCELLED", "other", "cancelled", [ActivityType.EVENT_CANCELLED]),
        # Cancelled, then put back: simply new.
        ("PENDING", "PENDING", "other", "created", []),
        # Confirmed while it waited: new, then confirmed to who answered.
        ("PENDING", "CONFIRMED", "other", "confirmed", [ActivityType.EVENT_CONFIRMED]),
        # Created confirmed: simply new.
        ("CONFIRMED", "CONFIRMED", None, "created", []),
        # Cancelled already, as nobody was told: no news.
        ("CANCELLED", "CANCELLED", None, None, []),
    ],
)
async def test_a_new_event_is_told_as_it_stands(
    async_session, before, now, changed_by, told, feed
):
    """After the wait, a new event is told according to its status at that time."""
    fanfare, creator, _ = await _band(async_session)
    other = await _someone(async_session)
    event = await _new_event(async_session, fanfare, now)
    change = await _held(
        async_session, HeldTopic.EVENT_CREATED, event.id, creator.id, before
    )
    if changed_by:
        _, change = await hold_change(
            async_session,
            HeldTopic.EVENT_CREATED,
            HeldTopic.EVENT_STATUS,
            event.id,
            other,
            before,
        )
        await async_session.commit()

    status_user = other if changed_by else creator.id

    with (
        patch.object(
            held_notifications, "notify_event_created", new_callable=AsyncMock
        ) as created,
        patch.object(
            held_notifications, "notify_event_cancelled", new_callable=AsyncMock
        ) as cancelled,
        patch.object(
            held_notifications, "notify_event_confirmed", new_callable=AsyncMock
        ) as confirmed,
    ):
        await run_held_check(async_session, HeldTopic.EVENT_CREATED, event.id, change)

    assert (confirmed.await_args.args[1:] if confirmed.await_count else None) == (
        (event.id, ANY, status_user) if told == "confirmed" else None
    )
    if told is None:
        created.assert_not_awaited()
        cancelled.assert_not_awaited()
    elif told == "cancelled":
        created.assert_not_awaited()
        _session, event_id, _mention, _fanfare, actor = cancelled.await_args.args
        assert (event_id, actor, cancelled.await_args.kwargs) == (
            event.id,
            status_user,
            {"board": False},
        )
    else:
        cancelled.assert_not_awaited()
        _session, _fanfare, event_id, _mention, actor = created.await_args.args
        assert (event_id, actor) == (event.id, creator.id)
        # Who changed its status knows of it too.
        assert created.await_args.kwargs == {"also_knows": status_user}

    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert [(a.type, a.actor_id) for a in activities] == [
        (kind, status_user) for kind in feed
    ]


async def test_a_new_event_over_still_records_its_status(async_session):
    """An event entered after the fact sends no push, but the feed keeps
    the status change."""
    fanfare, creator, _ = await _band(async_session)
    event = await _new_event(async_session, fanfare, "CONFIRMED", days=-7)
    change = await _held(async_session, HeldTopic.EVENT_CREATED, event.id, creator.id)

    notify = await _check(
        async_session, HeldTopic.EVENT_CREATED, event.id, change, "notify_event_created"
    )

    notify.assert_not_awaited()
    assert await _activities(async_session) == [ActivityType.EVENT_CONFIRMED]


async def test_an_archive_joins_a_piece_that_waits(async_session):
    """A piece archived, then brought back, before anyone heard of it is
    simply new."""
    fanfare, creator, member = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Zombie", is_active=True)
    async_session.add(piece)
    await async_session.commit()
    await _held(async_session, HeldTopic.PIECE_CREATED, piece.id, creator.id, True)
    for before in (True, False):
        topic, change = await hold_change(
            async_session,
            HeldTopic.PIECE_CREATED,
            HeldTopic.PIECE_STATE,
            piece.id,
            member.user_id,
            before,
        )
        await async_session.commit()

    notify = await _check(
        async_session, topic, piece.id, change, "notify_library_change"
    )

    assert topic == HeldTopic.PIECE_CREATED
    assert notify.await_args.args[1:] == (
        PIECE_CREATED,
        fanfare.id,
        f"partitions/{piece.id}",
        "Zombie",
        creator.id,
    )


async def test_a_change_landing_as_the_creation_commits_comes_after_it(
    async_session, monkeypatch
):
    """The check reads the event before its row goes. A cancellation landing
    just after comes later: the band hears of a new event, then of its
    cancellation, from the cancellation's own check."""
    fanfare, creator, _ = await _band(async_session)
    event = await _new_event(async_session, fanfare, "PENDING")
    change = await _held(async_session, HeldTopic.EVENT_CREATED, event.id, creator.id)
    original = async_session.commit

    async def commit_then_cancel():
        """Commit, then let a cancellation land, once."""
        monkeypatch.setattr(async_session, "commit", original)
        await original()
        await async_session.execute(
            text("UPDATE event SET confirmation_status = 'CANCELLED' WHERE id = :id"),
            {"id": event_id.hex},
        )
        await original()

    monkeypatch.setattr(async_session, "commit", commit_then_cancel)
    event_id = event.id
    # The worker starts with an empty session.
    async_session.expunge_all()

    created = await _check(
        async_session, HeldTopic.EVENT_CREATED, event_id, change, "notify_event_created"
    )

    created.assert_awaited_once()
    assert await _activities(async_session) == []


async def test_an_event_put_back_after_a_cancellation_nobody_heard_of_is_new(
    async_session,
):
    """Cancelled before the band heard of it, then put back much later: the
    band hears of a new event, from who created it."""
    fanfare, creator, _ = await _band(async_session)
    event = await _new_event(async_session, fanfare, "CANCELLED")
    change = await _held(async_session, HeldTopic.EVENT_CREATED, event.id, creator.id)
    await _check(
        async_session,
        HeldTopic.EVENT_CREATED,
        event.id,
        change,
        "notify_event_cancelled",
    )
    await async_session.execute(
        text("UPDATE event SET confirmation_status = 'PENDING' WHERE id = :id"),
        {"id": event.id.hex},
    )
    await _stale(async_session)

    topic, change = await hold_change(
        async_session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_STATUS,
        event.id,
        creator.id,
        "CANCELLED",
    )
    await async_session.commit()
    async_session.expunge_all()
    created = await _check(
        async_session, topic, event.id, change, "notify_event_created"
    )

    assert topic == HeldTopic.EVENT_CREATED
    created.assert_awaited_once()
    assert await _rows(async_session) == []


async def test_a_piece_restored_after_an_archive_nobody_heard_of_is_new(
    async_session,
):
    """A piece archived before anyone heard of it, then restored, is told as new."""
    fanfare, creator, member = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Zombie", is_active=False)
    async_session.add(piece)
    await async_session.commit()
    change = await _held(
        async_session, HeldTopic.PIECE_CREATED, piece.id, creator.id, True
    )
    [waiting] = await _rows(async_session)
    quiet = await _check(
        async_session,
        HeldTopic.PIECE_CREATED,
        piece.id,
        change,
        "notify_library_change",
    )
    [untold] = await _rows(async_session)
    piece.is_active = True
    await async_session.commit()

    topic, change = await hold_change(
        async_session,
        HeldTopic.PIECE_CREATED,
        HeldTopic.PIECE_STATE,
        piece.id,
        member.user_id,
        False,
    )
    await async_session.commit()
    told = await _check(async_session, topic, piece.id, change, "notify_library_change")

    quiet.assert_not_awaited()
    # The same row, written over in place: a restore waiting on it joins it.
    assert (untold.id, untold.before) == (waiting.id, False)
    assert told.await_args.args[1:] == (
        PIECE_CREATED,
        fanfare.id,
        f"partitions/{piece.id}",
        "Zombie",
        creator.id,
    )
    assert told.await_args.kwargs == {"also_knows": member.user_id}
