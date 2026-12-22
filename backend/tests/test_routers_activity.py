import json
from datetime import UTC, datetime, timedelta
from io import BytesIO

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import func, select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    EventGroup,
    MusicianRole,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import activity as activity_service
from fanfaron.services.account import close_account
from fanfaron.services.session import SESSION_COOKIE, create_session
from fanfaron.services.visibility import ANONYMIZED_NAME
from tests.factories import (
    AnnouncementFactory,
    AttendanceFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """An HTTP client on the app, wired to the test session and fake Redis."""

    async def override_session():
        yield async_session

    async def override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def _auth(client: AsyncClient, fake_redis, user_id):
    session_id = await create_session(fake_redis, user_id)
    client.cookies.set(SESSION_COOKIE, session_id)


async def _setup_member(session, fake_redis, client, *, is_board=False):
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()
    await _auth(client, fake_redis, user.id)
    return fanfare, user, musician


def _stage(
    session,
    *,
    fanfare_id,
    visibility=ActivityVisibility.ALL,
    visible_to_user_id=None,
    activity_type=ActivityType.EVENT_CREATED,
    payload=None,
    **target,
):
    return activity_service._add(
        session,
        fanfare_id=fanfare_id,
        activity_type=activity_type,
        actor_id=None,
        payload=payload or {},
        **target,
        visibility=visibility,
        visible_to_user_id=visible_to_user_id,
    )


async def _activities(session, activity_type=None):
    stmt = select(Activity)
    if activity_type is not None:
        stmt = stmt.where(Activity.type == activity_type)

    return (await session.execute(stmt.order_by(Activity.id))).scalars().all()


# --- Multi-band feed ---


async def test_multi_activity_filters_by_audience(
    test_client, async_session, fake_redis
):
    """The feed across bands shows only the entries the user is allowed to see."""
    user = UserFactory()
    f1 = FanfareFactory()
    f2 = FanfareFactory()
    async_session.add_all([user, f1, f2])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(
                role=MusicianRole.BOARD,
                user_id=user.id,
                fanfare_id=f1.id,
            ),
            MusicianFactory(user_id=user.id, fanfare_id=f2.id),
        ]
    )
    await async_session.commit()

    stranger = UserFactory()
    async_session.add(stranger)
    await async_session.commit()

    a_all_f1 = _stage(async_session, fanfare_id=f1.id)
    a_all_f2 = _stage(async_session, fanfare_id=f2.id)
    a_board_f1 = _stage(
        async_session, fanfare_id=f1.id, visibility=ActivityVisibility.BOARD
    )
    a_board_f2 = _stage(
        async_session, fanfare_id=f2.id, visibility=ActivityVisibility.BOARD
    )
    a_user_me = _stage(
        async_session,
        fanfare_id=f1.id,
        visibility=ActivityVisibility.USER,
        visible_to_user_id=user.id,
    )
    a_user_other = _stage(
        async_session,
        fanfare_id=f2.id,
        visibility=ActivityVisibility.USER,
        visible_to_user_id=stranger.id,
    )
    await async_session.commit()

    await _auth(test_client, fake_redis, user.id)
    response = await test_client.get("/api/auth/activity")
    assert response.status_code == 200
    data = response.json()
    ids = [item["id"] for item in data["items"]]
    assert set(ids) == {
        str(a_all_f1.id),
        str(a_all_f2.id),
        str(a_board_f1.id),
        str(a_user_me.id),
    }
    assert str(a_board_f2.id) not in ids
    assert str(a_user_other.id) not in ids
    assert ids == sorted(ids, reverse=True)
    assert all(item["is_new"] for item in data["items"])


async def test_multi_activity_skips_guest_bands(test_client, async_session, fake_redis):
    """The feed follows the bands the user plays in, not the ones they guest for."""
    user = UserFactory()
    roster_band = FanfareFactory()
    guest_band = FanfareFactory()
    async_session.add_all([user, roster_band, guest_band])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=roster_band.id),
            MusicianFactory(
                user_id=user.id,
                fanfare_id=guest_band.id,
                role=MusicianRole.GUEST,
            ),
        ]
    )
    await async_session.commit()

    mine = _stage(async_session, fanfare_id=roster_band.id)
    theirs = _stage(async_session, fanfare_id=guest_band.id)
    await async_session.commit()

    await _auth(test_client, fake_redis, user.id)
    response = await test_client.get("/api/auth/activity")
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == [str(mine.id)]
    assert str(theirs.id) not in ids


async def test_multi_activity_no_bands(test_client, async_session, fake_redis):
    """A user with no band gets an empty feed."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await _auth(test_client, fake_redis, user.id)
    response = await test_client.get("/api/auth/activity")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


async def test_multi_activity_invalid_cursor(test_client, async_session, fake_redis):
    """A cursor that is not a UUID is refused with a 400."""
    _, user, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.get("/api/auth/activity?cursor=not-a-uuid")
    assert response.status_code == 400


async def test_multi_activity_marks_seen(test_client, async_session, fake_redis):
    """Entries are new on the first read and seen on the next one."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    _stage(async_session, fanfare_id=fanfare.id)
    await async_session.commit()

    first = await test_client.get("/api/auth/activity")
    assert all(item["is_new"] for item in first.json()["items"])

    second = await test_client.get("/api/auth/activity")
    assert all(not item["is_new"] for item in second.json()["items"])


async def test_multi_activity_pagination(test_client, async_session, fake_redis):
    """The feed across bands comes in pages, with a cursor to the next one."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    for _ in range(3):
        _stage(async_session, fanfare_id=fanfare.id)

    await async_session.commit()

    page1 = (await test_client.get("/api/auth/activity?limit=2")).json()
    assert len(page1["items"]) == 2
    assert page1["next_cursor"] is not None

    page2 = (
        await test_client.get(
            f"/api/auth/activity?limit=2&cursor={page1['next_cursor']}"
        )
    ).json()
    assert len(page2["items"]) == 1
    assert page2["next_cursor"] is None


async def test_event_activity_carries_my_status(test_client, async_session, fake_redis):
    """An event entry carries the user's answer, and other entries carry none."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    async_session.add(AttendanceFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()
    _stage(
        async_session,
        fanfare_id=fanfare.id,
        event_id=event.id,
    )
    _stage(async_session, fanfare_id=fanfare.id)
    await async_session.commit()

    data = (await test_client.get("/api/auth/activity")).json()
    by_target = {item["target_id"]: item for item in data["items"]}
    assert by_target[str(event.id)]["my_status"] == "PRESENT"
    non_event = [item for item in data["items"] if item["target_type"] is None]
    assert non_event and all(item["my_status"] is None for item in non_event)


# --- Single-band feed ---


async def test_mono_activity_scoped_to_band(test_client, async_session, fake_redis):
    """A band's feed shows only that band's entries, with its logo and target."""
    fanfare, user, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.logo = "logo.png"
    other_fanfare = FanfareFactory()
    async_session.add_all([fanfare, other_fanfare])
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    mine = _stage(
        async_session,
        fanfare_id=fanfare.id,
        event_id=event.id,
    )
    board = _stage(
        async_session, fanfare_id=fanfare.id, visibility=ActivityVisibility.BOARD
    )
    elsewhere = _stage(async_session, fanfare_id=other_fanfare.id)
    await async_session.commit()

    data = (await test_client.get(f"/api/fanfare/{fanfare.slug}/activity")).json()
    ids = {item["id"] for item in data["items"]}
    assert ids == {str(mine.id), str(board.id)}
    assert str(elsewhere.id) not in ids
    mine_item = next(item for item in data["items"] if item["id"] == str(mine.id))
    assert mine_item["fanfare_logo"] == "/uploads/logo.png"
    assert mine_item["target_id"] == str(event.id)
    assert mine_item["target_type"] == "EVENT"


async def test_mono_activity_non_board_excludes_board(
    test_client, async_session, fake_redis
):
    """A band's feed hides board entries from a plain member."""
    fanfare, user, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    _stage(async_session, fanfare_id=fanfare.id, visibility=ActivityVisibility.BOARD)
    visible = _stage(async_session, fanfare_id=fanfare.id)
    await async_session.commit()

    data = (await test_client.get(f"/api/fanfare/{fanfare.slug}/activity")).json()
    ids = {item["id"] for item in data["items"]}
    assert ids == {str(visible.id)}


async def test_mono_activity_not_member(test_client, async_session, fake_redis):
    """A user outside the band cannot read its feed."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()
    await _auth(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/activity")
    assert response.status_code == 403


async def test_mono_activity_invalid_cursor(test_client, async_session, fake_redis):
    """A band's feed refuses a cursor that is not a UUID with a 400."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/activity?cursor=nope"
    )
    assert response.status_code == 400


async def test_mono_activity_pagination(test_client, async_session, fake_redis):
    """A band's feed comes in pages, with a cursor to the next one."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    for _ in range(3):
        _stage(async_session, fanfare_id=fanfare.id)

    await async_session.commit()

    page1 = (
        await test_client.get(f"/api/fanfare/{fanfare.slug}/activity?limit=2")
    ).json()
    assert len(page1["items"]) == 2
    assert page1["next_cursor"] is not None
    page2 = (
        await test_client.get(
            f"/api/fanfare/{fanfare.slug}/activity?limit=2&cursor={page1['next_cursor']}"
        )
    ).json()
    assert len(page2["items"]) == 1
    assert page2["next_cursor"] is None


# --- Instrumentation: mutations record activity ---


async def test_create_event_records_activity(test_client, async_session, fake_redis):
    """Creating an event adds an entry to the feed."""
    fanfare, user, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={"name": "Street Show", "start_date": "2027-09-20T19:00:00"},
    )
    assert response.status_code == 201
    activities = await _activities(async_session, ActivityType.EVENT_CREATED)
    assert len(activities) == 1
    assert activities[0].event_id is not None


async def test_confirm_event_records_activity(
    test_client, async_session, fake_redis, debounced
):
    """Confirming an event adds an entry to the feed."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, confirmation_status="PENDING")
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"confirmation_status": "CONFIRMED"},
    )
    assert response.status_code == 200
    await debounced.settle(async_session)
    activities = await _activities(async_session, ActivityType.EVENT_CONFIRMED)
    assert len(activities) == 1


async def test_update_event_without_status_change_records_nothing(
    test_client, async_session, fake_redis
):
    """Editing an event without changing its status adds no entry."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, confirmation_status="CONFIRMED")
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Renamed"},
    )
    assert response.status_code == 200
    count = (
        await async_session.execute(select(func.count()).select_from(Activity))
    ).scalar_one()
    assert count == 0


async def test_expense_submitted_records_board_activity(
    test_client, async_session, fake_redis
):
    """A new expense adds an entry for the board, with its amount."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"amount": "2400", "event_id": str(event.id)},
    )
    assert response.status_code == 201
    activities = await _activities(async_session, ActivityType.EXPENSE_SUBMITTED)
    assert len(activities) == 1
    assert activities[0].visibility == ActivityVisibility.BOARD
    assert activities[0].payload["amount"] == 2400


async def test_expense_reimbursed_records_owner_activity(
    test_client, async_session, fake_redis
):
    """A reimbursement adds an entry that only the expense owner sees."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=5000,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={"items": [{"id": str(expense.id), "reimbursed_amount": 4000}]},
    )
    assert response.status_code == 200
    activities = await _activities(async_session, ActivityType.EXPENSE_REIMBURSED)
    assert len(activities) == 1
    assert activities[0].visibility == ActivityVisibility.USER
    assert activities[0].visible_to_user_id == user.id
    assert activities[0].payload["amount"] == 4000


async def test_accept_invitation_records_activity(
    test_client, async_session, fake_redis
):
    """Accepting an invitation adds a member joined entry."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(InvitationFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    await _auth(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")
    assert response.status_code == 200
    activities = await _activities(async_session, ActivityType.MEMBER_JOINED)
    assert len(activities) == 1


async def test_leave_band_records_activity(test_client, async_session, fake_redis):
    """Leaving a band adds a member left entry."""
    fanfare = FanfareFactory()
    leaver = UserFactory()
    stayer = UserFactory()
    async_session.add_all([fanfare, leaver, stayer])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(user_id=leaver.id, fanfare_id=fanfare.id),
            MusicianFactory(user_id=stayer.id, fanfare_id=fanfare.id),
        ]
    )
    await async_session.commit()

    await _auth(test_client, fake_redis, leaver.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")
    assert response.status_code == 200
    activities = await _activities(async_session, ActivityType.MEMBER_LEFT)
    assert len(activities) == 1


async def test_joining_the_board_records_activity(
    test_client, async_session, fake_redis, debounced
):
    """A board entry is added when the member accepts the seat, not when invited."""
    fanfare = FanfareFactory()
    board_user = UserFactory()
    target_user = UserFactory()
    async_session.add_all([fanfare, board_user, target_user])
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=board_user.id,
            fanfare_id=fanfare.id,
        )
    )
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add(target)
    await async_session.commit()

    # The board invites; the seat is taken when the member accepts.
    await _auth(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"role": "BOARD"},
    )
    assert response.status_code == 200
    await debounced.settle(async_session)
    assert await _activities(async_session, ActivityType.BOARD_GRANTED) == []

    await _auth(test_client, fake_redis, target_user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")
    assert response.status_code == 200
    await debounced.settle(async_session)
    activities = await _activities(async_session, ActivityType.BOARD_GRANTED)
    assert len(activities) == 1


async def test_demote_board_records_activity(
    test_client, async_session, fake_redis, debounced
):
    """Removing a member from the board adds an entry."""
    fanfare = FanfareFactory()
    board_user = UserFactory()
    other_board = UserFactory()
    async_session.add_all([fanfare, board_user, other_board])
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=board_user.id,
            fanfare_id=fanfare.id,
        )
    )
    target = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=other_board.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target)
    await async_session.commit()

    await _auth(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"role": "MEMBER"},
    )
    assert response.status_code == 200
    await debounced.settle(async_session)
    activities = await _activities(async_session, ActivityType.BOARD_REVOKED)
    assert len(activities) == 1


async def test_update_musician_without_board_change_records_nothing(
    test_client, async_session, fake_redis, debounced
):
    """Setting the role a board member already has adds no entry."""
    fanfare = FanfareFactory()
    board_user = UserFactory()
    target_user = UserFactory()
    async_session.add_all([fanfare, board_user, target_user])
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=board_user.id,
            fanfare_id=fanfare.id,
        )
    )
    target = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target)
    await async_session.commit()

    await _auth(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"role": "BOARD"},
    )
    assert response.status_code == 200
    await debounced.settle(async_session)
    activities = await _activities(async_session, ActivityType.BOARD_GRANTED)
    assert len(activities) == 0


async def test_create_announcement_records_activity(
    test_client, async_session, fake_redis
):
    """Publishing an announcement adds an entry with its title."""
    fanfare, user, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"title": "Notice", "content": "Bring water"},
    )
    assert response.status_code == 201
    activities = await _activities(async_session, ActivityType.ANNOUNCEMENT_PUBLISHED)
    assert len(activities) == 1
    assert activities[0].payload["subject"] == "Notice"


async def test_create_piece_records_activity(test_client, async_session, fake_redis):
    """Adding a piece adds an entry with its title."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={
            "title": "Caravan",
            "parts_meta": json.dumps(
                [{"instrument_ids": [str(instrument.id)], "label": None}]
            ),
        },
        files=[
            (
                "files",
                ("part.pdf", BytesIO(b"%PDF-1.4\n" + b"0" * 32), "application/pdf"),
            )
        ],
    )
    assert response.status_code == 201
    activities = await _activities(async_session, ActivityType.PIECE_ADDED)
    assert len(activities) == 1
    assert activities[0].payload["subject"] == "Caravan"


async def test_badge_counts_include_unseen_activity(
    test_client, async_session, fake_redis
):
    """The badge counts include the number of unseen entries."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    _stage(async_session, fanfare_id=fanfare.id)
    _stage(async_session, fanfare_id=fanfare.id)
    await async_session.commit()

    data = (await test_client.get("/api/auth/badge-counts")).json()
    assert data[fanfare.slug]["unseen_activity"] == 2


async def test_badge_counts_zero_for_disabled_sections(
    test_client, async_session, fake_redis
):
    """Disabled sections contribute no badges even when they hold data."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.events_enabled = False
    fanfare.announcements_enabled = False
    fanfare.expenses_enabled = False
    async_session.add(fanfare)
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                start_date=datetime.now(UTC) + timedelta(days=3),
            ),
            AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id),
        ]
    )
    await async_session.commit()

    data = (await test_client.get("/api/auth/badge-counts")).json()
    assert data[fanfare.slug]["unanswered_events"] == 0
    assert data[fanfare.slug]["unread_announcements"] == 0
    assert data[fanfare.slug]["pending_expenses"] == 0


# --- Cascade: deleting an artifact removes its activity ---


async def test_delete_event_cascades_activity(test_client, async_session, fake_redis):
    """Deleting an event deletes its entries and keeps the others."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    _stage(
        async_session,
        fanfare_id=fanfare.id,
        event_id=event.id,
    )
    piece = PieceFactory(fanfare_id=fanfare.id, created_by_musician_id=musician.id)
    async_session.add(piece)
    await async_session.commit()
    survivor = _stage(
        async_session,
        fanfare_id=fanfare.id,
        piece_id=piece.id,
    )
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )
    assert response.status_code == 204
    remaining = await _activities(async_session)
    assert [a.id for a in remaining] == [survivor.id]


async def test_delete_piece_cascades_activity(test_client, async_session, fake_redis):
    """Deleting a piece deletes its entries."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    piece = PieceFactory(fanfare_id=fanfare.id, created_by_musician_id=musician.id)
    async_session.add(piece)
    await async_session.commit()
    _stage(
        async_session,
        fanfare_id=fanfare.id,
        piece_id=piece.id,
    )
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"
    )
    assert response.status_code == 204
    assert await _activities(async_session) == []


async def test_delete_announcement_cascades_activity(
    test_client, async_session, fake_redis
):
    """Deleting an announcement deletes its entries."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(announcement)
    await async_session.commit()
    _stage(
        async_session,
        fanfare_id=fanfare.id,
        announcement_id=announcement.id,
    )
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/announcements/{announcement.id}"
    )
    assert response.status_code == 204
    assert await _activities(async_session) == []


async def test_delete_expense_cascades_activity(test_client, async_session, fake_redis):
    """Deleting an expense deletes its entries."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()
    _stage(
        async_session,
        fanfare_id=fanfare.id,
        expense_id=expense.id,
    )
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 204
    assert await _activities(async_session) == []


# --- Names are resolved when the feed is read, never copied into a row ---


async def _feed_entry(client, activity_id):
    """The one feed entry with the given id, from the aggregated feed."""
    items = (await client.get("/api/auth/activity")).json()["items"]
    return next(item for item in items if item["id"] == str(activity_id))


async def test_feed_names_the_actor_from_their_account(
    test_client, async_session, fake_redis
):
    """The positive control: an actor is named, and named correctly."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    entry = _stage(async_session, fanfare_id=fanfare.id)
    entry.actor_id = user.id
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["actor_name"] == user.name


async def test_feed_reads_the_event_at_display_time(
    test_client, async_session, fake_redis
):
    """An event entry carries the event's current name, type and start.

    A rehearsal has no name: without its date, the reader cannot tell which
    one the entry is about.
    """
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    start = datetime(2027, 3, 9, 19, 30, tzinfo=UTC)
    event = EventFactory(
        fanfare_id=fanfare.id, name="", event_type="REHEARSAL", start_date=start
    )
    async_session.add(event)
    await async_session.commit()
    entry = _stage(
        async_session,
        fanfare_id=fanfare.id,
        activity_type=ActivityType.EVENT_BECAME_PLAYABLE,
        event_id=event.id,
        payload={"subject": "Copy from before"},
    )
    await async_session.commit()

    event.name = "Spring rehearsal"
    async_session.add(event)
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["event_name"] == "Spring rehearsal"
    assert item["payload"]["event_type"] == "REHEARSAL"
    assert datetime.fromisoformat(item["payload"]["event_start"]) == start
    assert "subject" not in item["payload"]


async def test_feed_entry_names_the_group_of_its_event(
    test_client, async_session, fake_redis
):
    """Out of its group, an event is named after it: the entry says its group."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    group = EventGroup(fanfare_id=fanfare.id, name="Dunkirk carnival")
    async_session.add(group)
    await async_session.commit()
    event = EventFactory(fanfare_id=fanfare.id, name="Parade", group_id=group.id)
    async_session.add(event)
    await async_session.commit()
    entry = _stage(
        async_session,
        fanfare_id=fanfare.id,
        activity_type=ActivityType.EVENT_BECAME_PLAYABLE,
        event_id=event.id,
    )
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["event_group_name"] == "Dunkirk carnival"


async def test_feed_entry_without_an_event_carries_no_event_fields(
    test_client, async_session, fake_redis
):
    """A piece entry has no event to read."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    entry = _stage(
        async_session, fanfare_id=fanfare.id, activity_type=ActivityType.PIECE_ADDED
    )
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert not {"event_name", "event_type", "event_start"} & item["payload"].keys()


async def test_renaming_an_account_renames_it_in_the_feed(
    test_client, async_session, fake_redis
):
    """What tells a resolved name from a copied one: the row never changed."""
    fanfare, user, _ = await _setup_member(async_session, fake_redis, test_client)
    entry = _stage(async_session, fanfare_id=fanfare.id)
    entry.actor_id = user.id
    await async_session.commit()

    user.name = "Renamed Since"
    async_session.add(user)
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["actor_name"] == "Renamed Since"


async def test_closing_an_account_anonymizes_it_in_the_feed(
    test_client, async_session, fake_redis
):
    """Closing an account takes the name out of the feed it authored."""
    fanfare, reader, _ = await _setup_member(async_session, fake_redis, test_client)
    author = UserFactory(name="Nina Author")
    async_session.add(author)
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=author.id, fanfare_id=fanfare.id))
    await async_session.commit()
    entry = _stage(async_session, fanfare_id=fanfare.id)
    entry.actor_id = author.id
    await async_session.commit()

    await close_account(async_session, fake_redis, author)

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["actor_name"] == ANONYMIZED_NAME
    assert "Nina Author" not in json.dumps(item)


async def test_no_activity_row_stores_a_name(test_client, async_session, fake_redis):
    """Read the column, not the response: an API that resolves names would look
    just as correct while the payload kept a copy of every one of them."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    instrument = InstrumentFactory(fanfare_id=fanfare.id)
    async_session.add(instrument)
    await async_session.commit()

    created = [
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/events",
            json={"name": "Named Event", "start_date": "2030-01-01T10:00:00Z"},
        ),
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/announcements",
            data={"title": "Notice", "content": "Body"},
        ),
        await test_client.post(
            "/api/fanfares", data={"name": "Another Band", "instruments": ["TRUMPET"]}
        ),
    ]
    # A write that quietly 4xx'd would leave no row to find a name in, which
    # reads exactly like a payload that holds none.
    assert [r.status_code for r in created] == [201, 201, 201]

    rows = await _activities(async_session)
    assert len(rows) == 3
    for row in rows:
        assert user.name not in json.dumps(row.payload)


async def test_a_state_change_names_nobody(test_client, async_session, fake_redis):
    """An entry no account triggered carries no actor at all, rather than a
    placeholder standing in for one."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    entry = _stage(
        async_session,
        fanfare_id=fanfare.id,
        activity_type=ActivityType.EVENT_BECAME_PLAYABLE,
    )
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert "actor_name" not in item["payload"]


async def test_member_entry_names_the_musician_it_points_at(
    test_client, async_session, fake_redis
):
    """A member entry is named from the account behind the musician."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    joiner = UserFactory(name="Ines Joiner")
    async_session.add(joiner)
    await async_session.commit()
    musician = MusicianFactory(user_id=joiner.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()
    entry = _stage(
        async_session,
        fanfare_id=fanfare.id,
        activity_type=ActivityType.MEMBER_JOINED,
        musician_id=musician.id,
    )
    await async_session.commit()

    item = await _feed_entry(test_client, entry.id)
    assert item["payload"]["member_name"] == "Ines Joiner"
