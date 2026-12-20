import json
from unittest.mock import patch

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    MusicianRole,
    NotificationPreference,
    PushSubscription,
    PushTransport,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    MusicianFactory,
    NotificationPreferenceFactory,
    PushSubscriptionFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client of the app, on the test database and Redis."""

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


# ---------------------------------------------------------------------------
# Push subscription tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_subscribe_creates_push_subscription(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Subscribing saves the device token and its transport for the user."""
    _fanfare, user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "new-device-token"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "subscribed"

    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.user_id == user.id)
    )
    sub = result.scalar_one()
    assert sub.token == "new-device-token"
    assert sub.transport == PushTransport.FCM


@pytest.mark.asyncio
async def test_subscribe_upserts_existing_token(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Subscribing twice with the same token keeps a single subscription."""
    _fanfare, user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    # First subscribe
    await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "same-token"},
    )

    # Subscribe again with same token
    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "same-token"},
    )
    assert response.status_code == 200

    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.token == "same-token")
    )
    subs = result.scalars().all()
    assert len(subs) == 1
    assert subs[0].transport == PushTransport.FCM


@pytest.mark.asyncio
async def test_subscribe_hands_a_shared_device_to_whoever_logged_in_last(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A token names a device, not a person, so the last login takes it over.

    Pinned on purpose: refusing the handover would leave the previous owner's
    notifications being pushed to a phone somebody else is now holding.
    """
    _fanfare, first, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "shared-device"},
    )

    second = UserFactory()
    async_session.add(second)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, second.id))

    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "shared-device"},
    )

    assert response.status_code == 200
    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.token == "shared-device")
    )
    subs = result.scalars().all()
    assert len(subs) == 1
    assert subs[0].user_id == second.id
    assert subs[0].user_id != first.id


def _browser_subscription(
    endpoint: str = "https://fcm.googleapis.com/fcm/send/abc",
) -> str:
    """A subscription shaped like the one a browser hands the page."""
    return json.dumps({"endpoint": endpoint, "keys": {"p256dh": "key", "auth": "auth"}})


@pytest.mark.asyncio
async def test_subscribe_accepts_a_browser_push_endpoint(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A genuine Web Push subscription is stored verbatim."""
    _fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    token = _browser_subscription()

    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": token},
    )

    assert response.status_code == 200
    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.token == token)
    )
    assert result.scalar_one().transport == PushTransport.WEB_PUSH


@pytest.mark.asyncio
async def test_subscribe_refuses_an_endpoint_pointing_at_our_own_network(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A subscription is a URL the server will fetch later: it never reaches the
    database unless a browser's push service is on the other end."""
    _fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    token = _browser_subscription("https://169.254.169.254/latest/meta-data/")

    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": token},
    )

    assert response.status_code == 422
    result = await async_session.execute(select(PushSubscription))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_subscribe_refuses_a_malformed_web_push_token(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An opaque string is fine for FCM but not for Web Push."""
    _fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": "some-device-token"},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_unsubscribe_removes_subscription(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Unsubscribing deletes the subscription for that token."""
    _fanfare, user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    sub = PushSubscriptionFactory(user_id=user.id, token="to-remove")
    async_session.add(sub)
    await async_session.commit()

    response = await test_client.request(
        "DELETE",
        "/api/push/subscribe",
        json={"token": "to-remove"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "unsubscribed"

    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.token == "to-remove")
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_unsubscribe_nonexistent_token_no_error(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Unsubscribing an unknown token still succeeds."""
    await _setup_member(async_session, fake_redis, test_client)

    response = await test_client.request(
        "DELETE",
        "/api/push/subscribe",
        json={"token": "nonexistent-token"},
    )
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_vapid_key_returned(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The client gets the VAPID public key when one is set."""
    await _setup_member(async_session, fake_redis, test_client)

    with patch("fanfaron.routers.notifications.settings") as mock_settings:
        mock_settings.vapid_public_key = "BPubKey123"

        response = await test_client.get("/api/push/vapid-key")
        assert response.status_code == 200
        assert response.json()["vapid_public_key"] == "BPubKey123"


@pytest.mark.asyncio
async def test_vapid_key_not_configured(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Asking for the VAPID key answers 404 when none is set."""
    await _setup_member(async_session, fake_redis, test_client)

    with patch("fanfaron.routers.notifications.settings") as mock_settings:
        mock_settings.vapid_public_key = ""

        response = await test_client.get("/api/push/vapid-key")
        assert response.status_code == 404


@pytest.mark.asyncio
async def test_subscribe_requires_auth(test_client: AsyncClient):
    """Subscribing to push needs a signed-in user."""
    response = await test_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "tok"},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Notification preference tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_preferences_default_values(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member with no saved preferences gets every notification kind turned on."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/notification-preferences"
    )
    assert response.status_code == 200
    data = response.json()
    assert data == {
        "events": True,
        "announcements": True,
        "expenses": True,
        "management": True,
        "pieces": True,
    }


@pytest.mark.asyncio
async def test_update_preferences_creates_row(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member's first change saves their preferences and keeps the others on."""
    fanfare, _user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"events": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["events"] is False
    assert data["announcements"] is True
    assert data["management"] is True

    result = await async_session.execute(
        select(NotificationPreference).where(
            NotificationPreference.musician_id == musician.id
        )
    )
    pref = result.scalar_one()
    assert pref.events is False


@pytest.mark.asyncio
async def test_update_preferences_partial_update(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A later change only touches the preferences it sends."""
    fanfare, _user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    # First update: create row
    await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"events": False, "announcements": False},
    )

    # Partial update: only change management
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"management": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["events"] is False
    assert data["announcements"] is False
    assert data["management"] is False


@pytest.mark.asyncio
async def test_update_preferences_expenses(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The expenses category can be muted like any other."""
    fanfare, _user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"expenses": False, "pieces": False},
    )
    assert response.status_code == 200
    assert response.json()["expenses"] is False
    assert response.json()["pieces"] is False

    result = await async_session.execute(
        select(NotificationPreference).where(
            NotificationPreference.musician_id == musician.id
        )
    )
    pref = result.scalar_one()
    assert pref.expenses is False
    assert pref.pieces is False


@pytest.mark.asyncio
async def test_get_preferences_with_existing_row(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """When a preference row already exists, return its values."""
    fanfare, _user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pref = NotificationPreferenceFactory(
        musician_id=musician.id,
        events=False,
        announcements=True,
        expenses=False,
        management=False,
    )
    async_session.add(pref)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/notification-preferences"
    )
    assert response.status_code == 200
    data = response.json()
    assert data == {
        "events": False,
        "announcements": True,
        "expenses": False,
        "management": False,
        "pieces": True,
    }


@pytest.mark.asyncio
async def test_preferences_require_auth(test_client: AsyncClient):
    """Notification preferences need a signed-in user."""
    response = await test_client.get("/api/fanfare/some-slug/notification-preferences")
    assert response.status_code == 401
