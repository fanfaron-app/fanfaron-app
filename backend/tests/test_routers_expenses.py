from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import uuid4, uuid7
from zipfile import ZipFile

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from odfdo import Document
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.i18n import DEFAULT_LOCALE
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    AttendanceStatus,
    EventGroup,
    EventType,
    Expense,
    ExpenseAttachment,
    ExpenseCategory,
    ExpenseStatus,
    MusicianRole,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.activity import record_expense_decision
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests import files
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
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
    )
    session.add(musician)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare, user, musician


async def _create_event(session: AsyncSession, fanfare_id):
    """Create an event in the given fanfare."""
    event = EventFactory(fanfare_id=fanfare_id)
    session.add(event)
    await session.commit()
    return event


# --- Create expense ---


@pytest.mark.asyncio
async def test_create_expense(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member files an expense for an event, and it starts out pending."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "amount": "3500",
            "event_id": str(event.id),
            "comment": "Highway toll",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["amount"] == 3500
    assert data["comment"] == "Highway toll"
    assert data["status"] == "PENDING"
    assert data["event_id"] == str(event.id)
    assert data["musician_id"] == str(musician.id)
    assert data["attachments"] == []


@pytest.mark.asyncio
async def test_create_expense_with_attachments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A receipt sent with an expense is kept and stored as WebP."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    # Create a fake file
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Receipt",
            "amount": "1500",
            "event_id": str(event.id),
        },
        files=[("files", ("receipt.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 201
    data = response.json()
    assert len(data["attachments"]) == 1
    assert data["attachments"][0]["original_name"] == "receipt.png"
    # Re-encoded on the way in: a receipt is stored as WebP whatever it arrived as.
    assert data["attachments"][0]["content_type"] == "image/webp"


@pytest.mark.asyncio
async def test_create_expense_invalid_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expense for an unknown event is refused with a 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Gas",
            "amount": "3500",
            "event_id": str(uuid4()),
        },
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_create_expense_invalid_file_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expense with a file type that is not allowed is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Receipt",
            "amount": "1500",
            "event_id": str(event.id),
        },
        files=[("files", ("virus.exe", BytesIO(b"bad"), "application/x-executable"))],
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_create_expense_file_too_large(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """File exceeding max_attachment_size is rejected."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    monkeypatch.setattr(settings, "max_attachment_size", 100)

    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Receipt",
            "amount": "1500",
            "event_id": str(event.id),
        },
        files=[("files", ("big.png", BytesIO(b"\x00" * 200), "image/png"))],
    )
    assert response.status_code == 400
    assert "exceeds" in response.json()["detail"]


@pytest.mark.asyncio
async def test_create_expense_too_many_files(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expense with more than 10 files is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    files = [
        ("files", (f"file{i}.png", BytesIO(b"\x00" * 10), "image/png"))
        for i in range(11)
    ]
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Many",
            "amount": "100",
            "event_id": str(event.id),
        },
        files=files,
    )
    assert response.status_code == 400
    assert "10" in response.json()["detail"]


# --- List expenses ---


@pytest.mark.asyncio
async def test_list_expenses_member_sees_own(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board members only see their own expenses."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    # Create another musician with an expense
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    own_expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Mine",
    )
    other_expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=other_musician.id,
        comment="Theirs",
    )
    async_session.add_all([own_expense, other_expense])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["comment"] == "Mine"


@pytest.mark.asyncio
async def test_list_expenses_board_sees_all(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board members see all expenses."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


@pytest.mark.asyncio
async def test_list_expenses_filter_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The list filters on the valid statuses given and ignores unknown ones."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.PENDING,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    # Invalid status tokens are ignored; valid ones are applied.
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?status=PENDING,BOGUS"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["status"] == "PENDING"


@pytest.mark.asyncio
async def test_list_expenses_filter_multiple_statuses(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The status filter accepts several comma-separated values.

    REFUSED stays a valid value: older clients still send it.
    """
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    pending = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.PENDING,
    )
    reimbursed = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    refused = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REFUSED,
    )
    async_session.add_all([pending, reimbursed, refused])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?status=PENDING,REFUSED"
    )
    assert response.status_code == 200
    statuses = {i["status"] for i in response.json()["items"]}
    assert statuses == {"PENDING", "REFUSED"}


@pytest.mark.asyncio
async def test_list_expenses_empty(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with no expense gives an empty list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses")
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_list_expenses_filter_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can filter the list by event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event1 = await _create_event(async_session, fanfare.id)
    event2 = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event1.fanfare_id,
        event_id=event1.id,
        musician_id=musician.id,
        comment="One",
    )
    e2 = ExpenseFactory(
        fanfare_id=event2.fanfare_id,
        event_id=event2.id,
        musician_id=musician.id,
        comment="Two",
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?event_id={event1.id}"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["comment"] == "One"


@pytest.mark.asyncio
async def test_list_expenses_filter_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can filter the list by musician."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    mine = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Mine",
    )
    theirs = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=other_musician.id,
        comment="Theirs",
    )
    async_session.add_all([mine, theirs])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?musician_id={other_musician.id}"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["comment"] == "Theirs"


@pytest.mark.asyncio
async def test_list_expenses_member_ignores_musician_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member only ever sees their own claims, even with a musician filter."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    mine = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Mine",
    )
    theirs = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add_all([mine, theirs])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?musician_id={other_musician.id}"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["comment"] == "Mine"


@pytest.mark.asyncio
async def test_list_expenses_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cursor pagination returns pages newest-first with a next_cursor."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    base = datetime(2026, 1, 1, tzinfo=UTC)
    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Oldest",
        created_at=base,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Middle",
        created_at=base + timedelta(hours=1),
    )
    e3 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Newest",
        created_at=base + timedelta(hours=2),
    )
    async_session.add_all([e1, e2, e3])
    await async_session.commit()

    first = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses?limit=2")
    assert first.status_code == 200
    body = first.json()
    assert [i["comment"] for i in body["items"]] == ["Newest", "Middle"]
    assert body["next_cursor"] is not None

    second = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?limit=2&cursor={body['next_cursor']}"
    )
    assert second.status_code == 200
    body2 = second.json()
    assert [i["comment"] for i in body2["items"]] == ["Oldest"]
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_expenses_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unparsable cursor yields a 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses?cursor=garbage"
    )
    assert response.status_code == 400


# --- Get expense ---


@pytest.mark.asyncio
async def test_get_expense(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can read their own expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 200
    assert response.json()["id"] == str(expense.id)


@pytest.mark.asyncio
async def test_get_expense_lists_receipts_in_upload_order(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The receipts of a claim come back in the order they were sent."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.flush()
    sent = datetime(2027, 3, 1, 12, tzinfo=UTC)
    # Stored newest first, so the order of the rows is not the order sent.
    for name, minutes in (("second.pdf", 5), ("first.pdf", 0)):
        async_session.add(
            ExpenseAttachment(
                expense_id=expense.id,
                filename=name,
                original_name=name,
                content_type="application/pdf",
                created_at=sent + timedelta(minutes=minutes),
            )
        )

    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )

    names = [a["original_name"] for a in response.json()["attachments"]]
    assert names == ["first.pdf", "second.pdf"]


@pytest.mark.asyncio
async def test_receipts_sent_in_the_same_instant_keep_their_order(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Receipts stamped with the same instant come back in the order they were
    created."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.flush()
    sent = datetime(2027, 3, 1, 12, tzinfo=UTC)
    first, second = uuid7(), uuid7()
    # Stored second first, so the order of the rows is not the order created.
    for row_id, name in ((second, "second.pdf"), (first, "first.pdf")):
        async_session.add(
            ExpenseAttachment(
                id=row_id,
                expense_id=expense.id,
                filename=name,
                original_name=name,
                content_type="application/pdf",
                created_at=sent,
            )
        )

    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )

    names = [a["original_name"] for a in response.json()["attachments"]]
    assert names == ["first.pdf", "second.pdf"]


@pytest.mark.asyncio
async def test_get_expense_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unknown expense gives a 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{uuid4()}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_expense_other_member_denied(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot view another member's expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_get_expense_board_can_view_others(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can view any member's expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_get_expense_neighbors(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The detail exposes previous (newer) and next (older) neighbors."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    base = datetime(2026, 1, 1, tzinfo=UTC)
    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        created_at=base,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        created_at=base + timedelta(hours=1),
    )
    e3 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        created_at=base + timedelta(hours=2),
    )
    async_session.add_all([e1, e2, e3])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{e2.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["previous_id"] == str(e3.id)
    assert data["next_id"] == str(e1.id)

    # Newest has no previous; oldest has no next.
    newest = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{e3.id}")
    assert newest.json()["previous_id"] is None
    oldest = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{e1.id}")
    assert oldest.json()["next_id"] is None


@pytest.mark.asyncio
async def test_get_expense_neighbors_respect_event_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Neighbors are computed within the same filtered list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event1 = await _create_event(async_session, fanfare.id)
    event2 = await _create_event(async_session, fanfare.id)

    base = datetime(2026, 1, 1, tzinfo=UTC)
    a = ExpenseFactory(
        fanfare_id=event1.fanfare_id,
        event_id=event1.id,
        musician_id=musician.id,
        created_at=base,
    )
    b = ExpenseFactory(
        fanfare_id=event2.fanfare_id,
        event_id=event2.id,
        musician_id=musician.id,
        created_at=base + timedelta(hours=1),
    )
    c = ExpenseFactory(
        fanfare_id=event1.fanfare_id,
        event_id=event1.id,
        musician_id=musician.id,
        created_at=base + timedelta(hours=2),
    )
    async_session.add_all([a, b, c])
    await async_session.commit()

    # Without filter, c's next neighbor is b (event2).
    unfiltered = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{c.id}")
    assert unfiltered.json()["next_id"] == str(b.id)

    # Filtered on event1, c's next neighbor skips b and is a.
    filtered = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{c.id}?event_id={event1.id}"
    )
    assert filtered.json()["next_id"] == str(a.id)


@pytest.mark.asyncio
async def test_get_expense_neighbors_member_scope(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member's neighbors only include their own claims."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    base = datetime(2026, 1, 1, tzinfo=UTC)
    mine_old = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        created_at=base,
    )
    theirs_mid = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=other_musician.id,
        created_at=base + timedelta(hours=1),
    )
    mine_new = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        created_at=base + timedelta(hours=2),
    )
    async_session.add_all([mine_old, theirs_mid, mine_new])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{mine_new.id}"
    )
    assert response.status_code == 200
    data = response.json()
    # The other musician's claim (between the two) is skipped.
    assert data["next_id"] == str(mine_old.id)
    assert data["previous_id"] is None


# --- Cancel expense ---


@pytest.mark.asyncio
async def test_cancel_expense(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can delete their own expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 204


@pytest.mark.asyncio
async def test_cancel_expense_not_owner(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot cancel another member's expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_cancel_expense_not_pending(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot cancel a reimbursed expense."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_cancel_expense_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an unknown expense gives a 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{uuid4()}"
    )
    assert response.status_code == 404


# --- Batch reimburse ---


@pytest.mark.asyncio
async def test_batch_reimburse(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board reimburses several expenses at once, each with its own amount."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=10000,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=5000,
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={
            "items": [
                {"id": str(e1.id), "reimbursed_amount": 8000},
                {"id": str(e2.id), "reimbursed_amount": 5000},
            ]
        },
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 2
    for item in items:
        assert item["status"] == "REIMBURSED"

    amounts = {i["id"]: i["reimbursed_amount"] for i in items}
    assert amounts[str(e1.id)] == 8000
    assert amounts[str(e2.id)] == 5000
    # The reply says when the board decided, for the claim's page.
    assert all(i["decided_at"] for i in items)
    await async_session.refresh(e1)
    assert e1.decided_at is not None


@pytest.mark.asyncio
async def test_batch_reimburse_with_a_note(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A claim settled for nothing keeps the board's note; a blank note is none."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=3000,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=2000,
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    with patch(
        "fanfaron.routers.expenses.send_expenses_settled", new_callable=AsyncMock
    ) as send:
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
            json={
                "items": [
                    {"id": str(e1.id), "reimbursed_amount": 0, "note": " No receipt "},
                    {"id": str(e2.id), "reimbursed_amount": 2000, "note": "  "},
                ]
            },
        )

    assert response.status_code == 200
    send.assert_awaited_once_with(musician.id, 2, 2000, None)
    by_id = {i["id"]: i for i in response.json()["items"]}
    assert by_id[str(e1.id)]["status"] == "REIMBURSED"
    assert by_id[str(e1.id)]["reimbursed_amount"] == 0
    assert by_id[str(e1.id)]["board_note"] == "No receipt"
    assert by_id[str(e2.id)]["board_note"] is None


@pytest.mark.asyncio
async def test_batch_reimburse_above_amount(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The band pays back at most what was spent: more is refused, and the
    whole batch is left pending."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=3000,
    )
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=5000,
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={
            "items": [
                {"id": str(e1.id), "reimbursed_amount": 3000},
                {"id": str(e2.id), "reimbursed_amount": 5001},
            ]
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "reimbursed_above_spent"
    await async_session.refresh(e1)
    assert e1.status == ExpenseStatus.PENDING


@pytest.mark.asyncio
async def test_batch_reimburse_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot reimburse expenses."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={"items": [{"id": str(uuid4()), "reimbursed_amount": 100}]},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_batch_reimburse_not_pending(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expense that is no longer pending cannot be reimbursed."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={"items": [{"id": str(expense.id), "reimbursed_amount": 100}]},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_batch_reimburse_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reimbursing an unknown expense gives a 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={"items": [{"id": str(uuid4()), "reimbursed_amount": 100}]},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_batch_reimburse_cross_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reimburse expenses from different events in one batch."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event1 = await _create_event(async_session, fanfare.id)
    event2 = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event1.fanfare_id,
        event_id=event1.id,
        musician_id=musician.id,
        amount=3000,
    )
    e2 = ExpenseFactory(
        fanfare_id=event2.fanfare_id,
        event_id=event2.id,
        musician_id=musician.id,
        amount=2000,
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={
            "items": [
                {"id": str(e1.id), "reimbursed_amount": 3000},
                {"id": str(e2.id), "reimbursed_amount": 2000},
            ]
        },
    )
    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


# --- Create on behalf of another musician ---


@pytest.mark.asyncio
async def test_create_expense_on_behalf_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can submit a claim on behalf of another musician."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "On behalf",
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(other_musician.id),
        },
    )
    assert response.status_code == 201
    assert response.json()["musician_id"] == str(other_musician.id)


@pytest.mark.asyncio
async def test_create_expense_on_behalf_non_board_forbidden(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot submit on behalf of someone else."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Sneaky",
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(uuid4()),
        },
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_create_expense_on_behalf_musician_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board submitting for an unknown musician yields 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Ghost",
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(uuid4()),
        },
    )
    assert response.status_code == 404


# --- Edit expense ---


@pytest.mark.asyncio
async def test_edit_expense(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can edit their own pending claim."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Old",
        amount=1000,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "amount": "2500",
            "event_id": str(event.id),
            "comment": "Revised",
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["amount"] == 2500
    assert data["comment"] == "Revised"


@pytest.mark.asyncio
async def test_an_empty_value_the_field_refuses_is_a_validation_error(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An empty value is read as sent, so an empty event id is refused as
    before rather than taken for a missing one."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"amount": "2500", "event_id": "", "spent_on": "2026-12-01"},
    )
    assert response.status_code == 422
    [error] = response.json()["detail"]
    assert error["loc"] == ["body", "event_id"]


@pytest.mark.asyncio
async def test_edit_expense_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing an unknown expense gives a 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{uuid4()}",
        data={"comment": "X", "amount": "100", "event_id": str(event.id)},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_edit_expense_other_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot edit a claim whose event belongs to another fanfare."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    other_fanfare = FanfareFactory()
    async_session.add(other_fanfare)
    await async_session.commit()
    other_event = EventFactory(fanfare_id=other_fanfare.id)
    async_session.add(other_event)
    await async_session.commit()
    expense = ExpenseFactory(
        fanfare_id=other_event.fanfare_id,
        event_id=other_event.id,
        musician_id=musician.id,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"comment": "X", "amount": "100", "event_id": str(other_event.id)},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_edit_expense_not_owner(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot edit another member's claim."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"comment": "X", "amount": "100", "event_id": str(event.id)},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_edit_expense_not_pending(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Only pending claims can be edited."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"comment": "X", "amount": "100", "event_id": str(event.id)},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_edit_expense_board_any_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can edit a claim even after it has been processed."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Old",
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=1000,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "comment": "Fixed typo",
            "amount": "1200",
            "event_id": str(event.id),
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["comment"] == "Fixed typo"
    assert data["status"] == "REIMBURSED"


async def _bandmate(
    async_session: AsyncSession, fanfare_id, *, invited=False, left=False
):
    """Another musician of the band, an invitation to it, or a member who left
    it."""
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    if invited:
        other_musician = InvitationFactory(user_id=other_user.id, fanfare_id=fanfare_id)
    else:
        other_musician = MusicianFactory(
            user_id=other_user.id,
            fanfare_id=fanfare_id,
            left_at=datetime.now(UTC) if left else None,
        )

    async_session.add(other_musician)
    await async_session.commit()
    return other_musician


@pytest.mark.asyncio
async def test_edit_expense_board_changes_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board gives a pending claim to another musician."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    other_musician = await _bandmate(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(other_musician.id),
        },
    )
    assert response.status_code == 200
    assert response.json()["musician_id"] == str(other_musician.id)


@pytest.mark.asyncio
async def test_edit_expense_keeps_musician_when_left_out(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A client that does not send the musician leaves the claim's own."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    other_musician = await _bandmate(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=other_musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"amount": "1000", "event_id": str(event.id)},
    )
    assert response.status_code == 200
    assert response.json()["musician_id"] == str(other_musician.id)


@pytest.mark.asyncio
async def test_edit_expense_member_cannot_change_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot give their claim to somebody else."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    other_musician = await _bandmate(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(other_musician.id),
        },
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_edit_expense_member_sends_own_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member who sends their own name back changes nothing."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(musician.id),
        },
    )
    assert response.status_code == 200
    assert response.json()["musician_id"] == str(musician.id)


@pytest.mark.asyncio
async def test_edit_expense_settled_moves_to_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A settled claim can go to another musician, who then reads that it was
    settled. The musician it was taken from no longer does."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    other_musician = await _bandmate(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id,
        event_id=event.id,
        musician_id=musician.id,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=1000,
    )
    async_session.add(expense)
    await async_session.commit()
    activity = record_expense_decision(
        async_session,
        expense=expense,
        fanfare_id=fanfare.id,
        actor_id=user.id,
        owner_user_id=user.id,
    )
    assert activity is not None
    activity_id = activity.id
    other_user_id = other_musician.user_id
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={
            "amount": "1000",
            "event_id": str(event.id),
            "musician_id": str(other_musician.id),
        },
    )
    assert response.status_code == 200
    assert response.json()["musician_id"] == str(other_musician.id)
    assert response.json()["status"] == "REIMBURSED"
    async_session.expire_all()
    moved = (
        await async_session.execute(select(Activity).where(Activity.id == activity_id))
    ).scalar_one()
    assert moved.visible_to_user_id == other_user_id


@pytest.mark.asyncio
async def test_edit_expense_to_pending_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A claim cannot go to a pending invitation, a member who left, nor out
    of the band."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    invited = await _bandmate(async_session, fanfare.id, invited=True)
    departed = await _bandmate(async_session, fanfare.id, left=True)
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    for target in (invited.id, departed.id, uuid4()):
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
            data={
                "amount": "1000",
                "event_id": str(event.id),
                "musician_id": str(target),
            },
        )
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_edit_expense_new_event_invalid(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reassigning a claim to an event outside the fanfare yields 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"comment": "X", "amount": "100", "event_id": str(uuid4())},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_edit_expense_add_attachment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing a claim adds a new attachment while keeping the existing ones."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    create_resp = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"comment": "Trip", "amount": "1000", "event_id": str(event.id)},
        files=[("files", ("first.png", BytesIO(files.PNG), "image/png"))],
    )
    assert create_resp.status_code == 201
    expense_id = create_resp.json()["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense_id}",
        data={"comment": "Updated", "amount": "1000", "event_id": str(event.id)},
        files=[("files", ("second.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 200
    assert len(response.json()["attachments"]) == 2


@pytest.mark.asyncio
async def test_edit_expense_remove_attachment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing a claim can remove an existing attachment."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    create_resp = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "With receipt",
            "amount": "1000",
            "event_id": str(event.id),
        },
        files=[("files", ("receipt.png", BytesIO(files.PNG), "image/png"))],
    )
    assert create_resp.status_code == 201
    created = create_resp.json()
    expense_id = created["id"]
    attachment_id = created["attachments"][0]["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense_id}",
        data={
            "comment": "With receipt",
            "amount": "1000",
            "event_id": str(event.id),
            "remove_attachment_ids": attachment_id,
        },
    )
    assert response.status_code == 200
    assert response.json()["attachments"] == []


@pytest.mark.asyncio
async def test_edit_expense_too_many_attachments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Adding attachments beyond the limit is rejected."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()

    files = [
        ("files", (f"file{i}.png", BytesIO(b"\x00" * 10), "image/png"))
        for i in range(11)
    ]
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"comment": "Many", "amount": "100", "event_id": str(event.id)},
        files=files,
    )
    assert response.status_code == 400
    assert "10" in response.json()["detail"]


@pytest.mark.asyncio
async def test_delete_expense_board_any(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can delete any claim, including a processed one from another member."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=other_musician.id,
        status=ExpenseStatus.REIMBURSED,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 204


# --- Model __str__ coverage ---


def test_expense_str():
    """The amount and the day it was spent."""
    e = Expense(
        id=uuid7(),
        amount=3500,
        event_id=uuid7(),
        musician_id=uuid7(),
        spent_on=date(2027, 2, 1),
    )
    assert str(e) == "35.00€ · 2027-02-01"


def test_expense_attachment_str():
    """The file name as uploaded."""
    a = ExpenseAttachment(
        id=uuid7(),
        expense_id=uuid7(),
        filename="test.jpg",
        original_name="receipt.jpg",
        content_type="image/jpeg",
    )
    assert str(a) == "receipt.jpg"


# --- Edge case: expense from another fanfare ---


@pytest.mark.asyncio
async def test_cancel_expense_other_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot cancel expense belonging to another fanfare."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    other_fanfare = FanfareFactory()
    async_session.add(other_fanfare)
    await async_session.commit()

    other_event = EventFactory(fanfare_id=other_fanfare.id)
    async_session.add(other_event)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=other_event.fanfare_id,
        event_id=other_event.id,
        musician_id=musician.id,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_cancel_expense_with_attachments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cancelling an expense deletes its attachment files."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    # Create expense with attachment via API
    create_resp = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "With receipt",
            "amount": "1000",
            "event_id": str(event.id),
        },
        files=[("files", ("receipt.png", BytesIO(files.PNG), "image/png"))],
    )
    assert create_resp.status_code == 201
    expense_id = create_resp.json()["id"]

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense_id}"
    )
    assert response.status_code == 204


@pytest.mark.asyncio
async def test_batch_reimburse_other_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot reimburse expenses belonging to another fanfare."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    other_fanfare = FanfareFactory()
    async_session.add(other_fanfare)
    await async_session.commit()

    other_event = EventFactory(fanfare_id=other_fanfare.id)
    async_session.add(other_event)
    await async_session.commit()

    expense = ExpenseFactory(
        fanfare_id=other_event.fanfare_id,
        event_id=other_event.id,
        musician_id=musician.id,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses/reimburse",
        json={"items": [{"id": str(expense.id), "reimbursed_amount": 100}]},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_expense_other_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot access expense from a different fanfare."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    # Create another fanfare with an event and expense
    other_fanfare = FanfareFactory()
    async_session.add(other_fanfare)
    await async_session.commit()

    other_event = EventFactory(fanfare_id=other_fanfare.id)
    async_session.add(other_event)
    await async_session.commit()

    other_expense = ExpenseFactory(
        fanfare_id=other_event.fanfare_id,
        event_id=other_event.id,
        musician_id=musician.id,
    )
    async_session.add(other_expense)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/{other_expense.id}"
    )
    assert response.status_code == 404


# --- Aggregation: by musician ---


@pytest.mark.asyncio
async def test_expenses_by_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board gets each musician with their pending count and total."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    user.avatar = "avatar.png"
    async_session.add(user)
    await async_session.commit()
    event = await _create_event(async_session, fanfare.id)

    e1 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=4400,
        status=ExpenseStatus.PENDING,
    )
    # A meal at half: 765 × 50 % = 382.5, which rounds up to 383.
    meals = ExpenseCategory(fanfare_id=fanfare.id, name="Meals", rate=50)
    async_session.add(meals)
    await async_session.commit()
    e2 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=765,
        status=ExpenseStatus.PENDING,
        category_id=meals.id,
    )

    # Another musician whose only claim is already reimbursed → up to date.
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other)
    await async_session.commit()
    e3 = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=other.id,
        amount=2000,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=2000,
    )
    async_session.add_all([e1, e2, e3])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician"
    )
    assert response.status_code == 200
    body = response.json()
    by_id = {i["musician_id"]: i for i in body["items"]}
    assert by_id[str(musician.id)]["pending_count"] == 2
    assert by_id[str(musician.id)]["pending_total"] == 5165
    # What the board would reimburse: the meal at its category's share.
    assert by_id[str(musician.id)]["pending_due"] == 4400 + 383
    assert by_id[str(musician.id)]["musician_avatar"] == "/uploads/avatar.png"
    assert by_id[str(other.id)]["pending_count"] == 0
    assert by_id[str(other.id)]["pending_total"] == 0
    assert by_id[str(other.id)]["musician_avatar"] is None
    assert body["next_offset"] is None


@pytest.mark.asyncio
async def test_expenses_by_musician_sorts_on_what_is_due(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The list sorts on the amount it shows: what the board would reimburse,
    not what was spent."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    quarter = ExpenseCategory(fanfare_id=fanfare.id, name="Quarter", rate=25)
    other_user = UserFactory()
    async_session.add_all([quarter, other_user])
    await async_session.commit()
    other = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other)
    await async_session.commit()
    async_session.add_all(
        [
            # Spent more, but only a quarter of it is due: 1250.
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=musician.id,
                amount=5000,
                status=ExpenseStatus.PENDING,
                category_id=quarter.id,
            ),
            # Spent less, all of it due: 2000.
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=other.id,
                amount=2000,
                status=ExpenseStatus.PENDING,
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician"
    )
    ids = [i["musician_id"] for i in response.json()["items"]]
    assert ids.index(str(other.id)) < ids.index(str(musician.id))


@pytest.mark.asyncio
async def test_expenses_by_musician_lists_full_roster(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The directory lists every current member (even with no expense) and
    excludes pending invitations and members who left with nothing pending."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    active_user = UserFactory()
    pending_user = UserFactory()
    left_user = UserFactory()
    async_session.add_all([active_user, pending_user, left_user])
    await async_session.commit()

    active = MusicianFactory(user_id=active_user.id, fanfare_id=fanfare.id)
    pending_invite = InvitationFactory(user_id=pending_user.id, fanfare_id=fanfare.id)
    left = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([active, pending_invite, left])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician"
    )
    assert response.status_code == 200
    by_id = {i["musician_id"]: i for i in response.json()["items"]}

    # The board member and the active member appear despite having no expense.
    assert by_id[str(musician.id)]["pending_count"] == 0
    assert by_id[str(active.id)]["pending_count"] == 0
    assert by_id[str(active.id)]["pending_total"] == 0
    # Pending invitations and former members are excluded.
    assert str(pending_invite.id) not in by_id
    assert str(left.id) not in by_id
    assert by_id[str(active.id)]["has_left"] is False


@pytest.mark.asyncio
async def test_expenses_by_musician_keeps_an_unsettled_departure(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Leaving does not settle a debt, so somebody who left stays listed while a
    claim of theirs is pending — and drops off once it is decided. Nothing else
    shows that debt: the roster drops them and their contact details go with the
    membership."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    owed_user = UserFactory()
    settled_user = UserFactory()
    async_session.add_all([owed_user, settled_user])
    await async_session.commit()

    owed = MusicianFactory(
        user_id=owed_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    settled = MusicianFactory(
        user_id=settled_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([owed, settled])
    await async_session.commit()

    async_session.add_all(
        [
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=owed.id,
                amount=3300,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=settled.id,
                amount=1200,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=1200,
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician"
    )
    assert response.status_code == 200
    by_id = {i["musician_id"]: i for i in response.json()["items"]}

    assert by_id[str(owed.id)]["has_left"] is True
    assert by_id[str(owed.id)]["pending_count"] == 1
    assert by_id[str(owed.id)]["pending_total"] == 3300
    assert str(settled.id) not in by_id


@pytest.mark.asyncio
async def test_expenses_by_musician_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot access the by-musician directory."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician"
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_expenses_by_musician_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The by-musician directory paginates with next_offset."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    for _ in range(2):
        u = UserFactory()
        async_session.add(u)
        await async_session.commit()
        m = MusicianFactory(user_id=u.id, fanfare_id=fanfare.id)
        async_session.add(m)
        await async_session.commit()
        async_session.add(
            ExpenseFactory(
                fanfare_id=event.fanfare_id, event_id=event.id, musician_id=m.id
            )
        )
        await async_session.commit()

    async_session.add(
        ExpenseFactory(
            fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
        )
    )
    await async_session.commit()

    first = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician?limit=2"
    )
    assert first.status_code == 200
    assert len(first.json()["items"]) == 2
    assert first.json()["next_offset"] == 2

    second = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/expenses/by-musician?limit=2&offset=2"
    )
    assert len(second.json()["items"]) == 1
    assert second.json()["next_offset"] is None


# --- Aggregation: by event ---


@pytest.mark.asyncio
async def test_expenses_by_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cost = reimbursed amount once processed, requested while pending, 0 if refused.

    A refused claim counts as settled too: the board is done with it either way.
    """
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    quarter = ExpenseCategory(fanfare_id=fanfare.id, name="Quarter", rate=25)
    async_session.add(quarter)
    await async_session.commit()
    pending = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=4400,
        status=ExpenseStatus.PENDING,
        category_id=quarter.id,
    )
    reimbursed = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=3000,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=2500,
    )
    for_nothing = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        amount=9999,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
    )
    async_session.add_all([pending, reimbursed, for_nothing])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/by-event")
    assert response.status_code == 200
    body = response.json()
    item = next(i for i in body["items"] if i["event_id"] == str(event.id))
    assert item["total_cost"] == 6900  # 4400 pending + 2500 + 0 reimbursed
    assert item["pending_due"] == 1100  # the pending claim at its category's 25 %
    assert item["reimbursed_total"] == 2500
    assert item["claim_count"] == 3
    assert item["pending_count"] == 1
    assert item["person_count"] == 1
    assert body["next_offset"] is None


@pytest.mark.asyncio
async def test_expenses_by_event_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot access the by-event directory."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/by-event")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_an_invited_account_is_never_named_on_an_expense(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Billing somebody who never accepted must not read back their name.

    The board types an address, invites it, then submits on that line's behalf.
    Answering with the name on the account behind the address is an enumeration
    oracle: it says whether the address belongs to anybody, and to whom.
    """
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)

    invitee = UserFactory(name="Camille Dupont", email="camille@example.com")
    async_session.add(invitee)
    await async_session.commit()
    pending = InvitationFactory(
        user_id=invitee.id,
        fanfare_id=fanfare.id,
        identifier="camille@example.com",
    )
    async_session.add(pending)
    await async_session.commit()

    # Filing it is refused outright, and 404 rather than a reason so the answer
    # says nothing about whether the line exists.
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={
            "comment": "Gas",
            "amount": "3500",
            "event_id": str(event.id),
            "musician_id": str(pending.id),
        },
    )
    assert response.status_code == 404


# --- Report ---


async def _expense(session, event, musician, **fields):
    """Add an expense to the event."""
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        **fields,
    )
    session.add(expense)
    await session.commit()
    return expense


async def _report(client, fanfare, **params):
    """Download the report of the band."""
    return await client.get(f"/api/fanfare/{fanfare.slug}/report", params=params)


def _sheet(content: bytes, index: int) -> list[list]:
    """The values of a sheet of an ODS file, row by row."""
    table = Document(BytesIO(content)).body.get_table(index)
    return [row.get_values() for row in table.traverse()]


@pytest.mark.asyncio
async def test_report_keeps_the_expenses_of_the_period(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Decided in the year, or still pending at its end: in the report."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    in_year = datetime(2025, 6, 1, tzinfo=UTC)
    await _expense(
        async_session,
        event,
        musician,
        comment="Fuel",
        amount=1250,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=1200,
        decided_at=in_year,
    )
    await _expense(
        async_session,
        event,
        musician,
        comment="Toll",
        created_at=in_year,
    )
    await _expense(
        async_session,
        event,
        musician,
        comment="Last year",
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
        decided_at=datetime(2024, 12, 1, tzinfo=UTC),
    )
    await _expense(
        async_session,
        event,
        musician,
        comment="Owed at year end",
        created_at=datetime(2025, 12, 20, tzinfo=UTC),
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=4000,
        decided_at=datetime(2026, 1, 10, tzinfo=UTC),
    )
    await _expense(
        async_session,
        event,
        musician,
        comment="Claimed after",
        created_at=datetime(2026, 2, 1, tzinfo=UTC),
    )
    other_band = FanfareFactory()
    async_session.add(other_band)
    await async_session.commit()
    other = await _create_event(async_session, other_band.id)
    await _expense(async_session, other, musician, comment="Other band")

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="fr"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == (
        "application/vnd.oasis.opendocument.spreadsheet"
    )
    assert (
        f"export-{fanfare.slug}-2025-01-01-2025-12-31.ods"
        in (response.headers["content-disposition"])
    )
    rows = _sheet(response.content, 1)
    assert {row[4] for row in rows[1:-1]} == {"Sans catégorie"}
    details = {row[5] for row in rows[1:-1]}
    assert details == {"Fuel", "Toll", "Owed at year end"}
    assert rows[-1][0] == "Total"
    assert rows[-1][7] == Decimal("52")


@pytest.mark.asyncio
async def test_report_gives_the_group_of_each_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The festival an event is part of has a column of its own, on the events
    and on their claims, to sort or filter by."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    group = EventGroup(fanfare_id=fanfare.id, name="Dunkirk carnival")
    async_session.add(group)
    await async_session.commit()
    parade = EventFactory(
        fanfare_id=fanfare.id,
        name="Parade",
        group_id=group.id,
        start_date=datetime(2025, 3, 9, 10, 0, tzinfo=UTC),
    )
    async_session.add(parade)
    await async_session.commit()
    await _expense(
        async_session,
        parade,
        musician,
        comment="Fuel",
        created_at=datetime(2025, 3, 10, tzinfo=UTC),
    )

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="en"
    )

    events = _sheet(response.content, 0)
    claims = _sheet(response.content, 1)
    assert events[1][3:5] == ["Dunkirk carnival", "Parade"]
    assert claims[0][1] == "Group"
    assert claims[1][1:3] == ["Dunkirk carnival", "Parade"]


@pytest.mark.asyncio
async def test_report_lists_the_events_of_the_period(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Each event of the year, with who came and what it cost."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    concert = EventFactory(
        fanfare_id=fanfare.id,
        name="Carnival",
        event_type="CONTRACT",
        location="Town hall",
        confirmation_status="CONFIRMED",
        start_date=datetime(2025, 3, 9, 19, 30, tzinfo=UTC),
        end_date=datetime(2025, 3, 9, 22, 0, tzinfo=UTC),
    )
    rehearsal = EventFactory(
        fanfare_id=fanfare.id,
        name=None,
        event_type="REHEARSAL",
        confirmation_status="CANCELLED",
        start_date=datetime(2025, 5, 1, 18, 0, tzinfo=UTC),
    )
    last_year = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime(2024, 12, 20, tzinfo=UTC)
    )
    async_session.add_all([concert, rehearsal, last_year])
    await async_session.commit()
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other)
    await async_session.commit()
    async_session.add_all(
        [
            AttendanceFactory(event_id=concert.id, musician_id=musician.id),
            AttendanceFactory(
                event_id=concert.id,
                musician_id=other.id,
                status=AttendanceStatus.MAYBE,
            ),
        ]
    )
    await async_session.commit()
    await _expense(
        async_session,
        concert,
        musician,
        amount=1250,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=1200,
        decided_at=datetime(2025, 3, 20, tzinfo=UTC),
    )
    # Decided the next year, it still counts in the cost of the concert.
    await _expense(
        async_session,
        concert,
        musician,
        amount=800,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=800,
        decided_at=datetime(2026, 1, 5, tzinfo=UTC),
    )

    response = await _report(
        test_client,
        fanfare,
        start="2025-01-01",
        end="2025-12-31",
        tz="Europe/Paris",
        lang="fr",
    )

    sheet = Document(BytesIO(response.content)).body.get_table(0)
    assert sheet.name == "Événements"
    rows = _sheet(response.content, 0)
    assert rows[0][:5] == ["Début", "Fin", "Type", "Groupe", "Événement"]
    assert rows[1][:11] == [
        datetime(2025, 3, 9, 20, 30),
        datetime(2025, 3, 9, 23, 0),
        "Contrat",
        None,
        "Carnival",
        "Town hall",
        "Confirmé",
        1,
        2,
        Decimal("20.5"),
        Decimal("20"),
    ]
    assert rows[1][11].endswith(f"/fanfare/{fanfare.slug}/events/{concert.id}")
    assert rows[2][:11] == [
        datetime(2025, 5, 1, 20, 0),
        None,
        "Répétition",
        None,
        "Répétition",
        None,
        "Annulé",
        0,
        0,
        Decimal("0"),
        Decimal("0"),
    ]
    assert rows[3][0] == "Total"
    assert rows[3][4] == 2
    assert rows[3][8:11] == [2, Decimal("20.5"), Decimal("20")]


@pytest.mark.asyncio
async def test_report_cuts_the_days_in_the_reader_time_zone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """23:30 UTC on Dec 31 is already the next year in Paris."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    await _expense(
        async_session,
        event,
        musician,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
        decided_at=datetime(2025, 12, 31, 23, 30, tzinfo=UTC),
    )
    year = {"start": "2025-01-01", "end": "2025-12-31"}

    in_utc = await _report(test_client, fanfare, **year)
    in_paris = await _report(test_client, fanfare, **year, tz="Europe/Paris")

    assert len(_sheet(in_utc.content, 1)) == 3
    assert len(_sheet(in_paris.content, 1)) == 2


@pytest.mark.asyncio
async def test_report_is_for_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member cannot download the band's report."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)

    response = await _report(test_client, fanfare, start="2025-01-01", end="2025-12-31")

    assert response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "params",
    [
        {"start": "2025-12-31", "end": "2025-01-01"},
        {"start": "2025-01-01", "end": "2025-12-31", "tz": "Mars/Olympus"},
        {"start": "2025-01-01", "end": "9999-12-31"},
        {"start": "0001-01-01", "end": "2025-12-31", "tz": "Europe/Paris"},
    ],
)
async def test_report_refuses_a_bad_period_or_time_zone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, params
):
    """A period that ends before it starts, or an unknown zone, is refused."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await _report(test_client, fanfare, **params)

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_report_falls_back_to_the_default_language(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unknown language gets the default one, headers included."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="ja"
    )

    expected = "Start" if DEFAULT_LOCALE == "en" else "Début"
    assert _sheet(response.content, 0)[0][0] == expected


@pytest.mark.asyncio
async def test_report_writes_dates_and_amounts_as_the_language_does(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The number formats come from CLDR: day first, and the euro sign after
    the amount, in Portugal's Portuguese, whose separators are Portugal's."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="pt-PT"
    )

    content = ZipFile(BytesIO(response.content)).read("content.xml").decode()
    assert _sheet(response.content, 0)[0][0] == "Início"
    assert (
        '<number:day number:style="long"/><number:text>/</number:text>'
        '<number:month number:style="long"/>'
    ) in content
    assert (
        '<number:currency-style style:name="euros" number:language="pt"'
        ' number:country="PT">'
    ) in content


@pytest.mark.asyncio
async def test_report_totals_an_empty_sheet_without_a_formula(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """With no row, the total range would hold the total itself: a plain zero."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await _report(test_client, fanfare, start="2025-01-01", end="2025-12-31")

    table = Document(BytesIO(response.content)).body.get_table(0)
    total = table.get_row(1)
    assert total.get_cell(4).value == 0
    assert all(cell.formula is None for cell in total.traverse())


@pytest.mark.asyncio
async def test_report_leaves_out_expenses_when_the_band_does_not_use_them(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Without expenses, the report holds the events only, without their costs."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.expenses_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="en"
    )

    assert response.status_code == 200
    tables = Document(BytesIO(response.content)).body.get_tables()
    assert [table.name for table in tables] == ["Events"]
    assert _sheet(response.content, 0)[0] == [
        "Start",
        "End",
        "Type",
        "Group",
        "Event",
        "Location",
        "Status",
        "Musicians present",
        "Link",
    ]


@pytest.mark.asyncio
async def test_report_shows_the_days_of_an_all_day_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An all-day event shows its days, without a time and in no time zone."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    residency = EventFactory(
        fanfare_id=fanfare.id,
        name="Residency",
        start_date=datetime(2025, 6, 13, tzinfo=UTC),
        end_date=datetime(2025, 6, 15, tzinfo=UTC),
        all_day=True,
    )
    async_session.add(residency)
    await async_session.commit()
    await _expense(
        async_session,
        residency,
        musician,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
        decided_at=datetime(2025, 6, 20, tzinfo=UTC),
    )

    response = await _report(
        test_client,
        fanfare,
        start="2025-01-01",
        end="2025-12-31",
        tz="America/New_York",
    )

    events = _sheet(response.content, 0)
    assert events[1][:2] == [date(2025, 6, 13), date(2025, 6, 15)]
    assert _sheet(response.content, 1)[1][0] == date(2025, 6, 13)


@pytest.mark.asyncio
async def test_report_takes_all_day_events_by_their_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """West of UTC, an all-day event on the first day of the period is in it,
    and one on the day after its end is not."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                name="New Year",
                start_date=datetime(2025, 1, 1, tzinfo=UTC),
                all_day=True,
            ),
            EventFactory(
                fanfare_id=fanfare.id,
                name="Next Year",
                start_date=datetime(2026, 1, 1, tzinfo=UTC),
                all_day=True,
            ),
        ]
    )
    await async_session.commit()

    response = await _report(
        test_client,
        fanfare,
        start="2025-01-01",
        end="2025-12-31",
        tz="America/Guadeloupe",
    )

    names = [row[4] for row in _sheet(response.content, 0)[1:-1]]
    assert names == ["New Year"]


# --- Claims with no event ---


async def _no_event_claim(session, fanfare, musician, **fields):
    """Add a claim with no event to the band."""
    expense = ExpenseFactory(
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        spent_on=fields.pop("spent_on", date(2099, 3, 4)),
        **fields,
    )
    session.add(expense)
    await session.commit()
    return expense


@pytest.mark.asyncio
async def test_create_expense_without_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A purchase outside any event carries the day it was made."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"amount": "4500", "spent_on": "2099-03-04", "comment": "Stands"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["event_id"] is None
    assert data["event_name"] is None
    assert data["spent_on"] == "2099-03-04"


@pytest.mark.asyncio
async def test_create_expense_without_event_needs_a_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Neither an event nor a day: the claim would have no date at all."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses", data={"amount": "4500"}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_expense_for_an_event_drops_the_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A claim for an event goes by the event's day, whatever is sent."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"amount": "4500", "event_id": str(event.id), "spent_on": "2099-03-04"},
    )

    assert response.status_code == 201
    assert response.json()["spent_on"] is None


@pytest.mark.asyncio
async def test_edit_moves_a_claim_off_its_event_and_back(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An edit can detach a claim from its event, and attach it again."""
    fanfare, _, musician = await _setup_member(async_session, fake_redis, test_client)
    event = await _create_event(async_session, fanfare.id)
    expense = await _expense(async_session, event, musician)
    url = f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"

    detached = await test_client.patch(
        url, data={"amount": "2500", "spent_on": "2099-05-06"}
    )
    attached = await test_client.patch(
        url, data={"amount": "2500", "event_id": str(event.id)}
    )

    assert detached.status_code == 200
    assert detached.json()["event_id"] is None
    assert detached.json()["spent_on"] == "2099-05-06"
    assert attached.json()["event_id"] == str(event.id)
    assert attached.json()["spent_on"] is None


@pytest.mark.asyncio
async def test_list_and_detail_filter_the_claims_with_no_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """`event_id=none` keeps the claims with no event, in the list and in the
    neighbors of an opened claim."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    now = datetime.now(UTC)
    older = await _no_event_claim(
        async_session, fanfare, musician, created_at=now - timedelta(hours=2)
    )
    await _expense(async_session, event, musician, created_at=now - timedelta(hours=1))
    newer = await _no_event_claim(async_session, fanfare, musician, created_at=now)
    base = f"/api/fanfare/{fanfare.slug}/expenses"

    listed = await test_client.get(base, params={"event_id": "none"})
    opened = await test_client.get(f"{base}/{newer.id}", params={"event_id": "none"})

    ids = [item["id"] for item in listed.json()["items"]]
    assert ids == [str(newer.id), str(older.id)]
    assert opened.json()["previous_id"] is None
    assert opened.json()["next_id"] == str(older.id)


@pytest.mark.asyncio
async def test_an_event_with_no_name_is_sent_with_its_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The client names an event that has no name of its own, from its type and
    in its own language: a claim and the per-event row send both, unlabelled."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, name=None, event_type=EventType.REHEARSAL
    )
    async_session.add(event)
    await async_session.commit()
    claim = await _expense(async_session, event, musician)
    base = f"/api/fanfare/{fanfare.slug}/expenses"

    opened = (await test_client.get(f"{base}/{claim.id}")).json()
    row = (await test_client.get(f"{base}/by-event")).json()["items"][0]

    assert (opened["event_name"], opened["event_type"]) == (None, "REHEARSAL")
    assert (row["event_name"], row["event_type"]) == (None, "REHEARSAL")


@pytest.mark.asyncio
async def test_by_event_adds_the_no_event_row_on_request(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Older clients cannot open a row with no event, so it shows only when
    asked for, before the events."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    await _expense(async_session, event, musician)
    await _no_event_claim(async_session, fanfare, musician, amount=1000)
    await _no_event_claim(
        async_session,
        fanfare,
        musician,
        amount=3000,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=2000,
    )
    url = f"/api/fanfare/{fanfare.slug}/expenses/by-event"

    plain = await test_client.get(url)
    asked = await test_client.get(url, params={"include_no_event": "true"})

    assert [row["event_id"] for row in plain.json()["items"]] == [str(event.id)]
    rows = asked.json()["items"]
    assert [row["event_id"] for row in rows] == [None, str(event.id)]
    assert rows[0]["event_name"] is None
    assert rows[0]["event_type"] is None
    assert rows[0]["event_start_date"] is None
    assert rows[0]["claim_count"] == 2
    assert rows[0]["pending_count"] == 1
    assert rows[0]["total_cost"] == 3000


@pytest.mark.asyncio
async def test_settle_and_delete_claims_with_no_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board settles and deletes a claim with no event like any other,
    and only in its own band."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    settled = await _no_event_claim(async_session, fanfare, musician)
    deleted = await _no_event_claim(async_session, fanfare, musician)
    other_band = FanfareFactory()
    async_session.add(other_band)
    await async_session.commit()
    elsewhere = await _no_event_claim(async_session, other_band, musician)
    base = f"/api/fanfare/{fanfare.slug}/expenses"

    settle = await test_client.post(
        f"{base}/reimburse",
        json={"items": [{"id": str(settled.id), "reimbursed_amount": 100}]},
    )
    foreign = await test_client.post(
        f"{base}/reimburse",
        json={"items": [{"id": str(elsewhere.id), "reimbursed_amount": 100}]},
    )
    delete = await test_client.delete(f"{base}/{deleted.id}")

    assert settle.status_code == 200
    assert foreign.status_code == 404
    assert delete.status_code == 204


@pytest.mark.asyncio
async def test_report_lists_the_claims_with_no_event_on_their_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A claim with no event goes by the day of the purchase, among the
    others."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, all_day=True, start_date=datetime(2025, 6, 1, tzinfo=UTC)
    )
    async_session.add(event)
    await async_session.commit()
    in_year = datetime(2025, 6, 2, tzinfo=UTC)
    await _expense(async_session, event, musician, comment="Fuel", created_at=in_year)
    await _no_event_claim(
        async_session,
        fanfare,
        musician,
        comment="Stands",
        spent_on=date(2025, 5, 20),
        created_at=in_year,
    )

    response = await _report(
        test_client, fanfare, start="2025-01-01", end="2025-12-31", lang="fr"
    )

    rows = _sheet(response.content, 1)
    assert [(row[0], row[2], row[5]) for row in rows[1:-1]] == [
        (date(2025, 5, 20), "Hors événement", "Stands"),
        (date(2025, 6, 1), event.name, "Fuel"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["edit", "delete"])
async def test_a_failed_commit_keeps_the_receipts(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    failing_commit,
    change: str,
):
    """Receipts removed with a claim stay when the change is not saved."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)
    data = {"comment": "With receipt", "amount": "1000", "event_id": str(event.id)}
    created = (
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/expenses",
            data=data,
            files=[("files", ("receipt.png", BytesIO(files.PNG), "image/png"))],
        )
    ).json()
    before = files.stored(private_storage_dir)
    url = f"/api/fanfare/{fanfare.slug}/expenses/{created['id']}"
    failing_commit()

    with pytest.raises(RuntimeError):
        if change == "edit":
            await test_client.patch(
                url,
                data={
                    **data,
                    "remove_attachment_ids": created["attachments"][0]["id"],
                },
            )
        else:
            await test_client.delete(url)

    assert files.stored(private_storage_dir) == before


@pytest.mark.asyncio
async def test_a_pdf_receipt_has_no_thumbnail(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """No thumbnail is drawn for a receipt, so none is offered."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    event = await _create_event(async_session, fanfare.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"comment": "Train", "amount": "1000", "event_id": str(event.id)},
        files=[("files", ("ticket.pdf", BytesIO(files.PDF), "application/pdf"))],
    )

    [receipt] = response.json()["attachments"]
    assert receipt["content_type"] == "application/pdf"
    assert receipt["thumbnail_url"] is None
