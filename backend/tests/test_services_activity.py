import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import col, func, select

from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    Announcement,
    Event,
    Expense,
    ExpenseStatus,
    Musician,
    Piece,
)
from fanfaron.models.activity import TARGET_COLUMNS
from fanfaron.services import activity as activity_service
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

START = datetime(2027, 7, 24, 20, 0, tzinfo=UTC)


async def _band(session) -> uuid.UUID:
    """Persist a band and return its id: an activity hangs off a real one."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.commit()
    return fanfare.id


async def _account(session) -> uuid.UUID:
    """Persist a user and return its id, for actors and personal audiences."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    return user.id


async def _member(session, fanfare_id) -> Musician:
    """Persist a musician of the band, for the entries that are about one."""
    musician = MusicianFactory(user_id=await _account(session), fanfare_id=fanfare_id)
    session.add(musician)
    await session.commit()
    return musician


async def _claim(session, fanfare_id, **kw) -> Expense:
    """Persist an expense with the event and the member it hangs off."""
    event = await _persist(
        session, Event(name="Gig", start_date=START, fanfare_id=fanfare_id)
    )
    member = await _member(session, fanfare_id)
    return await _persist(
        session,
        Expense(fanfare_id=fanfare_id, event_id=event.id, musician_id=member.id, **kw),
    )


async def _persist(session, obj):
    """Persist an artifact an entry points at: the column is a foreign key now,
    so an entry about something that was never stored no longer inserts."""
    session.add(obj)
    await session.commit()
    return obj


async def _one(session) -> Activity:
    return (await session.execute(select(Activity))).scalars().one()


async def _count(session) -> int:
    return (
        await session.execute(select(func.count()).select_from(Activity))
    ).scalar_one()


async def test_record_fanfare_created(async_session):
    """A new band adds an entry for everyone, with no target and no payload."""
    fid, actor = await _band(async_session), await _account(async_session)
    activity_service.record_fanfare_created(
        async_session, fanfare_id=fid, actor_id=actor
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.FANFARE_CREATED
    assert a.fanfare_id == fid
    assert a.actor_id == actor
    assert all(getattr(a, column) is None for column in TARGET_COLUMNS)
    assert a.payload == {}
    assert a.visibility == ActivityVisibility.ALL


async def test_record_event_created(async_session):
    """A new event adds an entry for everyone that points at the event."""
    fid, actor = await _band(async_session), await _account(async_session)
    event = await _persist(
        async_session, Event(name="Street Show", start_date=START, fanfare_id=fid)
    )
    activity_service.record_event_created(async_session, event=event, actor_id=actor)
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.EVENT_CREATED
    assert a.fanfare_id == fid
    assert a.actor_id == actor
    assert a.event_id == event.id
    assert a.payload == {}
    assert a.visibility == ActivityVisibility.ALL


async def test_record_event_status_confirmed(async_session):
    """A confirmed event adds an event confirmed entry."""
    event = await _persist(
        async_session,
        Event(
            name="Rehearsal",
            start_date=START,
            fanfare_id=await _band(async_session),
            confirmation_status="CONFIRMED",
        ),
    )
    result = activity_service.record_event_status_change(
        async_session,
        event=event,
        actor_id=await _account(async_session),
    )
    await async_session.commit()
    assert result is not None
    a = await _one(async_session)
    assert a.type == ActivityType.EVENT_CONFIRMED
    assert a.payload == {}


async def test_record_event_status_cancelled(async_session):
    """A cancelled event adds an event cancelled entry."""
    event = await _persist(
        async_session,
        Event(
            name="Gig",
            start_date=START,
            fanfare_id=await _band(async_session),
            confirmation_status="CANCELLED",
        ),
    )
    activity_service.record_event_status_change(
        async_session,
        event=event,
        actor_id=await _account(async_session),
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.EVENT_CANCELLED


async def test_record_event_status_pending_skipped(async_session):
    """An event still pending adds no entry."""
    event = Event(name="Gig", start_date=START, fanfare_id=uuid.uuid4())
    result = activity_service.record_event_status_change(
        async_session, event=event, actor_id=uuid.uuid4()
    )
    await async_session.commit()
    assert result is None
    assert await _count(async_session) == 0


async def _event_at(session, start, end, status="CONFIRMED", fid=None) -> Event:
    """Persist a timed event of a band."""
    return await _persist(
        session,
        Event(
            name="Gig",
            start_date=start,
            end_date=end,
            fanfare_id=fid or await _band(session),
            confirmation_status=status,
        ),
    )


async def test_record_held_events_records_confirmed_events_just_over(async_session):
    """A confirmed event that ended lately joins the feed, for everyone."""
    event = await _event_at(
        async_session, START - timedelta(hours=3), START - timedelta(hours=1)
    )

    assert await activity_service.record_held_events(async_session, START) == 1
    await async_session.commit()

    a = await _one(async_session)
    assert a.type == ActivityType.EVENT_HELD
    assert a.event_id == event.id
    assert a.fanfare_id == event.fanfare_id
    assert a.actor_id is None
    assert a.visibility == ActivityVisibility.ALL


async def test_record_held_events_records_an_event_once(async_session):
    """A second run does not record the same event again."""
    await _event_at(
        async_session, START - timedelta(hours=3), START - timedelta(hours=1)
    )

    await activity_service.record_held_events(async_session, START)
    await async_session.commit()
    assert await activity_service.record_held_events(async_session, START) == 0
    await async_session.commit()

    assert await _count(async_session) == 1


@pytest.mark.parametrize("status", ["PENDING", "CANCELLED"])
async def test_record_held_events_skips_unconfirmed_events(async_session, status):
    """An event that was never confirmed, or was cancelled, did not take place."""
    await _event_at(
        async_session, START - timedelta(hours=3), START - timedelta(hours=1), status
    )

    assert await activity_service.record_held_events(async_session, START) == 0


@pytest.mark.parametrize(
    "band", [{"events_enabled": False}, {"deletion_requested_at": START}]
)
async def test_record_held_events_skips_bands_without_events(async_session, band):
    """A band that turned events off, or is being deleted, gets no entry."""
    fanfare = FanfareFactory(**band)
    async_session.add(fanfare)
    await async_session.commit()
    await _event_at(
        async_session,
        START - timedelta(hours=3),
        START - timedelta(hours=1),
        fid=fanfare.id,
    )

    assert await activity_service.record_held_events(async_session, START) == 0


async def test_record_held_events_skips_ongoing_and_long_over_events(async_session):
    """Only events that ended within the lookback window are recorded."""
    fid = await _band(async_session)
    # Still going on.
    await _event_at(
        async_session, START - timedelta(hours=1), START + timedelta(hours=1), fid=fid
    )
    # Over before the window: a first run must not flood the feed.
    long_ago = START - activity_service.HELD_LOOKBACK - timedelta(hours=1)
    await _event_at(async_session, long_ago - timedelta(hours=2), long_ago, fid=fid)

    assert await activity_service.record_held_events(async_session, START) == 0


async def test_record_piece_added(async_session):
    """A new piece adds an entry that points at the piece, with its title."""
    piece = await _persist(
        async_session, Piece(title="Caravan", fanfare_id=await _band(async_session))
    )
    activity_service.record_piece_added(
        async_session,
        piece=piece,
        actor_id=await _account(async_session),
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.PIECE_ADDED
    assert a.piece_id == piece.id
    assert a.payload["subject"] == "Caravan"


async def test_record_announcement_published_without_title(async_session):
    """An announcement with no title gets an empty subject and a short excerpt."""
    fid = await _band(async_session)
    announcement = await _persist(
        async_session,
        Announcement(
            content="x" * 250,
            fanfare_id=fid,
            author_id=(await _member(async_session, fid)).id,
        ),
    )
    activity_service.record_announcement_published(
        async_session,
        announcement=announcement,
        actor_id=await _account(async_session),
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.ANNOUNCEMENT_PUBLISHED
    assert a.payload["subject"] == ""
    assert len(a.payload["excerpt"]) == 200


async def test_announcement_excerpt_strips_markdown(async_session):
    """The announcement excerpt keeps the text and drops the Markdown marks."""
    fid = await _band(async_session)
    announcement = await _persist(
        async_session,
        Announcement(
            content="Please **bring water** and read [the doc](http://x).\n# Title\n- item",
            fanfare_id=fid,
            author_id=(await _member(async_session, fid)).id,
        ),
    )
    activity_service.record_announcement_published(
        async_session,
        announcement=announcement,
        actor_id=await _account(async_session),
    )
    await async_session.commit()
    excerpt = (await _one(async_session)).payload["excerpt"]
    assert "*" not in excerpt
    assert "[" not in excerpt
    assert "#" not in excerpt
    assert "bring water" in excerpt
    assert "the doc" in excerpt
    assert "Title" in excerpt


async def test_record_expense_submitted_is_board_visible(async_session):
    """A new expense adds an entry for the board, with its amount."""
    fid, actor = await _band(async_session), await _account(async_session)
    expense = await _claim(async_session, fid, comment="Gas", amount=2400)
    activity_service.record_expense_submitted(
        async_session,
        expense=expense,
        fanfare_id=fid,
        actor_id=actor,
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.EXPENSE_SUBMITTED
    assert a.visibility == ActivityVisibility.BOARD
    # Without a category the claim reads as nothing: the app says "No category".
    assert a.payload == {"subject": "", "amount": 2400}


async def test_record_expense_reimbursed_uses_reimbursed_amount(async_session):
    """A reimbursed expense adds an entry for its owner, with the amount paid back."""
    fid, owner = await _band(async_session), await _account(async_session)
    expense = await _claim(
        async_session,
        fid,
        comment="Snacks",
        amount=1250,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=1000,
    )
    activity_service.record_expense_decision(
        async_session,
        expense=expense,
        fanfare_id=fid,
        actor_id=await _account(async_session),
        owner_user_id=owner,
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.EXPENSE_REIMBURSED
    assert a.visibility == ActivityVisibility.USER
    assert a.visible_to_user_id == owner
    assert a.payload["amount"] == 1000


async def test_record_expense_settled_keeps_the_note(async_session):
    """A claim settled for nothing records its amount and the board's note."""
    fid = await _band(async_session)
    expense = await _claim(
        async_session,
        fid,
        comment="Toll",
        amount=500,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
        board_note="Out of policy",
    )
    activity_service.record_expense_decision(
        async_session,
        expense=expense,
        fanfare_id=fid,
        actor_id=await _account(async_session),
        owner_user_id=await _account(async_session),
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.EXPENSE_REIMBURSED
    assert a.payload["amount"] == 0
    assert a.payload["note"] == "Out of policy"


async def test_record_expense_decision_pending_skipped(async_session):
    """An expense still pending adds no entry."""
    expense = Expense(
        amount=100,
        fanfare_id=uuid.uuid4(),
        event_id=uuid.uuid4(),
        musician_id=uuid.uuid4(),
    )
    result = activity_service.record_expense_decision(
        async_session,
        expense=expense,
        fanfare_id=uuid.uuid4(),
        actor_id=uuid.uuid4(),
        owner_user_id=uuid.uuid4(),
    )
    await async_session.commit()
    assert result is None
    assert await _count(async_session) == 0


async def test_record_member_joined_and_left(async_session):
    """A member joining and leaving adds one entry each, in that order."""
    fid = await _band(async_session)
    actor = await _account(async_session)
    mid = (await _member(async_session, fid)).id
    activity_service.record_member_joined(
        async_session, fanfare_id=fid, musician_id=mid, actor_id=actor
    )
    activity_service.record_member_left(
        async_session, fanfare_id=fid, musician_id=mid, actor_id=actor
    )
    await async_session.commit()
    rows = (
        (await async_session.execute(select(Activity).order_by(Activity.id)))
        .scalars()
        .all()
    )
    assert [r.type for r in rows] == [
        ActivityType.MEMBER_JOINED,
        ActivityType.MEMBER_LEFT,
    ]
    assert [r.payload for r in rows] == [{}, {}]


async def test_record_board_change_granted(async_session):
    """A member joining the board adds a board granted entry."""
    fid = await _band(async_session)
    activity_service.record_board_change(
        async_session,
        fanfare_id=fid,
        musician_id=(await _member(async_session, fid)).id,
        actor_id=await _account(async_session),
        granted=True,
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.BOARD_GRANTED
    assert a.payload == {}


async def test_record_board_change_revoked(async_session):
    """A member leaving the board adds a board revoked entry."""
    fid = await _band(async_session)
    activity_service.record_board_change(
        async_session,
        fanfare_id=fid,
        musician_id=(await _member(async_session, fid)).id,
        actor_id=await _account(async_session),
        granted=False,
    )
    await async_session.commit()
    a = await _one(async_session)
    assert a.type == ActivityType.BOARD_REVOKED


def _stage(session, fanfare_id, **kw):
    return activity_service._add(
        session,
        fanfare_id=fanfare_id,
        activity_type=kw.pop("activity_type", ActivityType.EVENT_CREATED),
        actor_id=kw.pop("actor_id", None),
        payload=kw.pop("payload", {}),
        visibility=kw.pop("visibility", ActivityVisibility.ALL),
        visible_to_user_id=kw.pop("visible_to_user_id", None),
        **kw,
    )


async def test_list_activity_filters_by_audience(async_session):
    """The list holds only the entries the user may see, newest first."""
    me, other = await _account(async_session), await _account(async_session)
    f1 = await _band(async_session)
    f2 = await _band(async_session)
    f3 = await _band(async_session)
    a_all_f1 = _stage(async_session, f1)
    a_all_f2 = _stage(async_session, f2)
    a_board_f1 = _stage(async_session, f1, visibility=ActivityVisibility.BOARD)
    a_board_f2 = _stage(async_session, f2, visibility=ActivityVisibility.BOARD)
    a_user_me = _stage(
        async_session, f1, visibility=ActivityVisibility.USER, visible_to_user_id=me
    )
    a_user_other = _stage(
        async_session, f2, visibility=ActivityVisibility.USER, visible_to_user_id=other
    )
    a_foreign = _stage(async_session, f3)
    await async_session.commit()

    items, cursor = await activity_service.list_activity(
        async_session,
        all_fanfare_ids=[f1, f2],
        board_fanfare_ids=[f1],
        user_id=me,
        limit=50,
    )
    got = {a.id for a in items}
    assert got == {a_all_f1.id, a_all_f2.id, a_board_f1.id, a_user_me.id}
    assert a_board_f2.id not in got
    assert a_user_other.id not in got
    assert a_foreign.id not in got
    assert cursor is None
    ids = [a.id for a in items]
    assert ids == sorted(ids, reverse=True)


async def test_list_activity_pagination(async_session):
    """The list comes in pages that cover every entry once, newest first."""
    me, f1 = uuid.uuid4(), await _band(async_session)
    for i in range(5):
        _stage(async_session, f1, payload={"i": i})

    await async_session.commit()

    page1, cur1 = await activity_service.list_activity(
        async_session, all_fanfare_ids=[f1], board_fanfare_ids=[], user_id=me, limit=2
    )
    page2, cur2 = await activity_service.list_activity(
        async_session,
        all_fanfare_ids=[f1],
        board_fanfare_ids=[],
        user_id=me,
        cursor=cur1,
        limit=2,
    )
    page3, cur3 = await activity_service.list_activity(
        async_session,
        all_fanfare_ids=[f1],
        board_fanfare_ids=[],
        user_id=me,
        cursor=cur2,
        limit=2,
    )
    assert len(page1) == 2
    assert len(page2) == 2
    assert len(page3) == 1
    assert cur1 is not None
    assert cur2 is not None
    assert cur3 is None
    all_ids = [a.id for a in page1 + page2 + page3]
    assert len(set(all_ids)) == 5
    assert all_ids == sorted(all_ids, reverse=True)


async def test_list_activity_no_bands(async_session):
    """A user with no band gets an empty list and no cursor."""
    items, cursor = await activity_service.list_activity(
        async_session, all_fanfare_ids=[], board_fanfare_ids=[], user_id=uuid.uuid4()
    )
    assert items == []
    assert cursor is None


async def test_count_unseen_respects_audience_and_since(async_session):
    """The unseen count covers the entries the user may see, after the given date."""
    me = await _account(async_session)
    other = await _account(async_session)
    f1 = await _band(async_session)
    _stage(async_session, f1)
    _stage(async_session, f1, visibility=ActivityVisibility.BOARD)
    _stage(async_session, f1, visibility=ActivityVisibility.USER, visible_to_user_id=me)
    _stage(
        async_session, f1, visibility=ActivityVisibility.USER, visible_to_user_id=other
    )
    await async_session.commit()

    not_board = await activity_service.count_unseen(
        async_session, fanfare_id=f1, user_id=me, is_board=False, since=None
    )
    board = await activity_service.count_unseen(
        async_session, fanfare_id=f1, user_id=me, is_board=True, since=None
    )
    future = await activity_service.count_unseen(
        async_session,
        fanfare_id=f1,
        user_id=me,
        is_board=True,
        since=datetime.now(UTC) + timedelta(hours=1),
    )
    assert not_board == 2
    assert board == 3
    assert future == 0


async def test_entries_go_with_the_artifact_they_are_about(async_session):
    """No caller deletes these any more: the database takes them along, which
    is what also covers an artifact swept up by a cascade of its own."""
    fid = await _band(async_session)
    event = await _persist(
        async_session, Event(name="Gig", start_date=START, fanfare_id=fid)
    )
    piece = await _persist(async_session, Piece(title="Caravan", fanfare_id=fid))
    _stage(
        async_session,
        fanfare_id=fid,
        activity_type=ActivityType.EVENT_CREATED,
        event_id=event.id,
    )
    _stage(
        async_session,
        fanfare_id=fid,
        activity_type=ActivityType.EVENT_CONFIRMED,
        event_id=event.id,
    )
    _stage(
        async_session,
        fanfare_id=fid,
        activity_type=ActivityType.PIECE_ADDED,
        piece_id=piece.id,
    )
    await async_session.commit()

    await async_session.execute(delete(Event).where(col(Event.id) == event.id))
    await async_session.commit()

    remaining = (await async_session.execute(select(Activity))).scalars().all()
    assert len(remaining) == 1
    assert remaining[0].piece_id == piece.id


async def test_entries_go_with_the_member_they_name(async_session):
    """Same for a member: the entries about them are not theirs to keep."""
    fid = await _band(async_session)
    member = await _member(async_session, fid)
    _stage(
        async_session,
        fanfare_id=fid,
        activity_type=ActivityType.MEMBER_JOINED,
        musician_id=member.id,
    )
    await async_session.commit()

    await async_session.execute(delete(Musician).where(col(Musician.id) == member.id))
    await async_session.commit()

    assert await _count(async_session) == 0


async def test_an_entry_cannot_be_about_two_things(async_session):
    """The check constraint is what keeps the derived target unambiguous."""
    fid = await _band(async_session)
    event = await _persist(
        async_session, Event(name="Gig", start_date=START, fanfare_id=fid)
    )
    piece = await _persist(async_session, Piece(title="Caravan", fanfare_id=fid))
    _stage(async_session, fanfare_id=fid, event_id=event.id, piece_id=piece.id)
    with pytest.raises(IntegrityError):
        await async_session.commit()

    await async_session.rollback()


async def test_purge_old_activities(async_session):
    """Entries older than the cutoff are deleted, and newer ones stay."""
    fid = await _band(async_session)
    old = _stage(async_session, fanfare_id=fid)
    recent = _stage(async_session, fanfare_id=fid)
    await async_session.commit()
    old.created_at = datetime(2020, 1, 1)
    recent.created_at = datetime(2030, 1, 1)
    await async_session.commit()

    removed = await activity_service.purge_old_activities(
        async_session, datetime(2025, 1, 1)
    )
    await async_session.commit()

    assert removed == 1
    remaining = (await async_session.execute(select(Activity))).scalars().all()
    assert len(remaining) == 1
    assert remaining[0].id == recent.id


def test_is_unseen_handles_mixed_timezones():
    """An entry newer than the last seen date is unseen, with or without a time zone."""
    aware = datetime(2027, 1, 1, 12, 0, tzinfo=UTC)
    naive_after = datetime(2027, 1, 1, 13, 0)
    assert activity_service.is_unseen(aware, None) is True
    assert activity_service.is_unseen(naive_after, aware) is True
    assert activity_service.is_unseen(aware, naive_after) is False


async def test_mark_seen_sets_high_water_mark(async_session):
    """Marking entries seen stores the current time on the musicians given."""
    fanfare = FanfareFactory()
    users = [UserFactory(), UserFactory()]
    async_session.add_all([fanfare, *users])
    await async_session.commit()

    reader, other = (
        MusicianFactory(user_id=u.id, fanfare_id=fanfare.id) for u in users
    )
    async_session.add_all([reader, other])
    await async_session.commit()

    before = datetime.now(UTC)
    await activity_service.mark_seen(async_session, [reader.id, uuid.uuid4()])
    await async_session.commit()

    await async_session.refresh(reader)
    await async_session.refresh(other)
    assert reader.last_activity_seen_at is not None
    assert reader.last_activity_seen_at.replace(tzinfo=UTC) >= before
    assert other.last_activity_seen_at is None


async def _held_feed(session, *, board: bool):
    """A band with an event over and its feed entry, two claims on the event
    (one by the reader), and the reader's feed serialized."""
    event = await _event_at(
        session, START - timedelta(hours=3), START - timedelta(hours=1)
    )
    await activity_service.record_held_events(session, START)
    other_event = await _event_at(
        session,
        START - timedelta(hours=5),
        START - timedelta(hours=4),
        fid=event.fanfare_id,
    )
    await activity_service.record_held_events(session, START)
    reader = await _member(session, event.fanfare_id)
    other = await _member(session, event.fanfare_id)
    for musician in (reader, other):
        await _persist(
            session,
            Expense(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=musician.id,
                amount=100,
            ),
        )

    activity_service.record_piece_added(
        session,
        piece=await _persist(session, Piece(title="Tune", fanfare_id=event.fanfare_id)),
        actor_id=reader.user_id,
    )
    await session.commit()
    items, _ = await activity_service.list_activity(
        session,
        all_fanfare_ids=[event.fanfare_id],
        board_fanfare_ids=[event.fanfare_id] if board else [],
        user_id=reader.user_id,
    )
    feed = await activity_service.serialize_feed(
        session,
        items,
        reader_musician_ids=[reader.id],
        board_fanfare_ids=[event.fanfare_id] if board else [],
        seen_by_fanfare={},
    )
    by_event = {e.target_id: e for e in feed if e.type == ActivityType.EVENT_HELD}
    piece = next(e for e in feed if e.type == ActivityType.PIECE_ADDED)
    return by_event[event.id], by_event[other_event.id], piece


async def test_the_board_counts_every_claim_on_an_event_held(async_session):
    """The board's feed counts everybody's claims on an event that took place."""
    held, _, _ = await _held_feed(async_session, board=True)
    assert held.claim_count == 2


async def test_a_member_counts_their_own_claims_on_an_event_held(async_session):
    """A member's feed counts only their own claims on it."""
    held, _, _ = await _held_feed(async_session, board=False)
    assert held.claim_count == 1


async def test_an_event_held_without_claims_counts_none(async_session):
    """An event with no claim counts nothing, and the other entries no count."""
    _, empty, piece = await _held_feed(async_session, board=True)
    assert empty.claim_count == 0
    assert piece.claim_count is None


async def test_the_feed_leaves_out_the_entries_of_a_band_just_deleted(async_session):
    """A band deleted while the feed loads takes its entries with it."""
    session = async_session
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.commit()
    reader = await _member(session, fanfare.id)
    for title in ("Kept", "Gone"):
        activity_service.record_piece_added(
            session,
            piece=await _persist(session, Piece(title=title, fanfare_id=fanfare.id)),
            actor_id=reader.user_id,
        )

    await session.commit()
    items, _ = await activity_service.list_activity(
        session,
        all_fanfare_ids=[fanfare.id],
        board_fanfare_ids=[],
        user_id=reader.user_id,
    )
    # As when the second query of the load no longer finds the band.
    set_committed_value(items[0], "fanfare", None)

    feed = await activity_service.serialize_feed(
        session,
        items,
        reader_musician_ids=[reader.id],
        board_fanfare_ids=[],
        seen_by_fanfare={},
    )

    assert [e.id for e in feed] == [items[1].id]
