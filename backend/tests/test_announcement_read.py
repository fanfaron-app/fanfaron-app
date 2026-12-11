from datetime import UTC, date, datetime, timedelta
from uuid import uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import AnnouncementReadReceipt, ExpenseStatus, MusicianRole
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AnnouncementFactory,
    AnnouncementReadReceiptFactory,
    AttendanceFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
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


async def _setup_member(
    session: AsyncSession, fake_redis, client: AsyncClient, *, is_board=False
):
    """Create a fanfare with an active non-pending musician and authenticate."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
        is_pending=False,
    )
    session.add(musician)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare, user, musician


# --- mark-read endpoint ---


@pytest.mark.asyncio
async def test_mark_read_no_announcements(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Mark-read on a fanfare with no announcements succeeds."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )
    assert response.status_code == 200
    assert response.json() == {"success": True}


@pytest.mark.asyncio
async def test_mark_read_creates_receipts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Mark-read creates receipts for all unread announcements."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a1 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    a2 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add_all([a1, a2])
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )
    assert response.status_code == 200

    from sqlmodel import select

    result = await async_session.execute(
        select(AnnouncementReadReceipt).where(
            AnnouncementReadReceipt.musician_id == musician.id
        )
    )
    receipts = result.scalars().all()
    assert len(receipts) == 2


@pytest.mark.asyncio
async def test_mark_read_idempotent(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Calling mark-read twice does not create duplicate receipts."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(a)
    await async_session.commit()

    # First call
    await test_client.post(f"/api/fanfare/{fanfare.slug}/announcements/mark-read")

    # Second call
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )
    assert response.status_code == 200

    from sqlmodel import select

    result = await async_session.execute(
        select(AnnouncementReadReceipt).where(
            AnnouncementReadReceipt.musician_id == musician.id
        )
    )
    receipts = result.scalars().all()
    assert len(receipts) == 1


@pytest.mark.asyncio
async def test_mark_read_partial(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Mark-read only creates receipts for unread announcements."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a1 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    a2 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add_all([a1, a2])
    await async_session.commit()

    # Pre-read a1
    receipt = AnnouncementReadReceiptFactory(
        announcement_id=a1.id, musician_id=musician.id
    )
    async_session.add(receipt)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )
    assert response.status_code == 200

    from sqlmodel import select

    result = await async_session.execute(
        select(AnnouncementReadReceipt).where(
            AnnouncementReadReceipt.musician_id == musician.id
        )
    )
    receipts = result.scalars().all()
    assert len(receipts) == 2


# --- badge-counts endpoint ---


@pytest.mark.asyncio
async def test_badge_counts_empty(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Badge counts returns zeros when no events or announcements."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get("/api/auth/badge-counts")
    assert response.status_code == 200
    data = response.json()
    assert data[fanfare.slug]["unanswered_events"] == 0
    assert data[fanfare.slug]["unread_announcements"] == 0


@pytest.mark.asyncio
async def test_badge_counts_unanswered_events(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Counts future events without attendance as unanswered."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = datetime.now(UTC) + timedelta(days=7)
    e1 = EventFactory(
        fanfare_id=fanfare.id, start_date=future, confirmation_status="CONFIRMED"
    )
    e2 = EventFactory(
        fanfare_id=fanfare.id, start_date=future, confirmation_status="PENDING"
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unanswered_events"] == 2


@pytest.mark.asyncio
async def test_badge_counts_answered_event_not_counted(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events with attendance are not counted as unanswered."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = datetime.now(UTC) + timedelta(days=7)
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=future, confirmation_status="CONFIRMED"
    )
    async_session.add(event)
    await async_session.commit()

    att = AttendanceFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(att)
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unanswered_events"] == 0


@pytest.mark.asyncio
async def test_badge_counts_cancelled_event_excluded(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cancelled events are not counted."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = datetime.now(UTC) + timedelta(days=7)
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=future, confirmation_status="CANCELLED"
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unanswered_events"] == 0


@pytest.mark.asyncio
async def test_badge_counts_past_event_excluded(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Past events are not counted."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    past = datetime.now(UTC) - timedelta(days=7)
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=past, confirmation_status="CONFIRMED"
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unanswered_events"] == 0


@pytest.mark.asyncio
async def test_badge_counts_unread_announcements(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Counts announcements without read receipts as unread."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a1 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    a2 = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add_all([a1, a2])
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unread_announcements"] == 2


@pytest.mark.asyncio
async def test_badge_counts_read_announcement_not_counted(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Read announcements are not counted as unread."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(a)
    await async_session.commit()

    receipt = AnnouncementReadReceiptFactory(
        announcement_id=a.id, musician_id=musician.id
    )
    async_session.add(receipt)
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["unread_announcements"] == 0


@pytest.mark.asyncio
async def test_badge_counts_no_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Returns empty dict when user has no active fanfares."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/badge-counts")
    assert response.status_code == 200
    assert response.json() == {}


@pytest.mark.asyncio
async def test_badge_counts_deleted_fanfare_excluded(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Fanfares with deletion requested are excluded."""
    fanfare = FanfareFactory(deletion_requested_at=datetime.now(UTC))
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
        is_pending=False,
    )
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/badge-counts")
    assert response.status_code == 200
    assert response.json() == {}


@pytest.mark.asyncio
async def test_badge_counts_multiple_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Badge counts returns data per fanfare slug."""
    user = UserFactory()
    f1 = FanfareFactory()
    f2 = FanfareFactory()
    async_session.add_all([user, f1, f2])
    await async_session.commit()

    m1 = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=f1.id, is_pending=False
    )
    m2 = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=f2.id, is_pending=False
    )
    async_session.add_all([m1, m2])
    await async_session.commit()

    # Add an announcement to f1 only
    a = AnnouncementFactory(fanfare_id=f1.id, author_id=m1.id)
    async_session.add(a)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[f1.slug]["unread_announcements"] == 1
    assert data[f2.slug]["unread_announcements"] == 0


@pytest.mark.asyncio
async def test_badge_counts_pending_expenses(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board members see the pending expense count, claims with no event
    included; other statuses are ignored."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    pending1 = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    pending2 = ExpenseFactory(
        fanfare_id=fanfare.id, musician_id=musician.id, spent_on=date(2099, 1, 1)
    )
    reimbursed = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add_all([pending1, pending2, reimbursed])
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["pending_expenses"] == 2


@pytest.mark.asyncio
async def test_badge_counts_pending_expenses_hidden_for_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board members never see a pending expense count."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.get("/api/auth/badge-counts")
    data = response.json()
    assert data[fanfare.slug]["pending_expenses"] == 0


# --- Model tests ---


def test_announcement_read_receipt_str():
    """Test the model can be instantiated."""
    receipt = AnnouncementReadReceipt(
        id=uuid7(), announcement_id=uuid7(), musician_id=uuid7()
    )
    assert receipt.id is not None
