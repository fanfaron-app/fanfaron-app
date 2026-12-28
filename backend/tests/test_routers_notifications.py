import json
from unittest.mock import patch

from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import (
    NotificationPreference,
    PushSubscription,
    PushTransport,
)
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    NotificationPreferenceFactory,
    PushSubscriptionFactory,
    UserFactory,
)
from tests.helpers import setup_member

# ---------------------------------------------------------------------------
# Push subscription tests
# ---------------------------------------------------------------------------


async def test_subscribe_creates_push_subscription(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Subscribing saves the device token and its transport for the user."""
    _fanfare, user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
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


async def test_subscribe_upserts_existing_token(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Subscribing twice with the same token keeps a single subscription."""
    _fanfare, user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    # First subscribe
    await api_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "same-token"},
    )

    # Subscribe again with same token
    response = await api_client.post(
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


async def test_subscribe_hands_a_shared_device_to_whoever_logged_in_last(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A token names a device, not a person, so the last login takes it over.

    Pinned on purpose: refusing the handover would leave the previous owner's
    notifications being pushed to a phone somebody else is now holding.
    """
    _fanfare, first, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    await api_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "shared-device"},
    )

    second = UserFactory()
    async_session.add(second)
    await async_session.commit()
    api_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, second.id))

    response = await api_client.post(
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


async def test_subscribe_accepts_a_browser_push_endpoint(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A genuine Web Push subscription is stored verbatim."""
    _fanfare, _user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    token = _browser_subscription()

    response = await api_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": token},
    )

    assert response.status_code == 200
    result = await async_session.execute(
        select(PushSubscription).where(PushSubscription.token == token)
    )
    assert result.scalar_one().transport == PushTransport.WEB_PUSH


async def test_subscribe_refuses_an_endpoint_pointing_at_our_own_network(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A subscription is a URL the server will fetch later: it never reaches the
    database unless a browser's push service is on the other end."""
    _fanfare, _user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    token = _browser_subscription("https://169.254.169.254/latest/meta-data/")

    response = await api_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": token},
    )

    assert response.status_code == 422
    result = await async_session.execute(select(PushSubscription))
    assert result.scalars().all() == []


async def test_subscribe_refuses_a_malformed_web_push_token(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An opaque string is fine for FCM but not for Web Push."""
    _fanfare, _user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        "/api/push/subscribe",
        json={"transport": "WEB_PUSH", "token": "some-device-token"},
    )

    assert response.status_code == 422


async def test_unsubscribe_removes_subscription(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Unsubscribing deletes the subscription for that token."""
    _fanfare, user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    sub = PushSubscriptionFactory(user_id=user.id, token="to-remove")
    async_session.add(sub)
    await async_session.commit()

    response = await api_client.request(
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


async def test_unsubscribe_nonexistent_token_no_error(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Unsubscribing an unknown token still succeeds."""
    await setup_member(async_session, fake_redis, api_client, is_board=False)

    response = await api_client.request(
        "DELETE",
        "/api/push/subscribe",
        json={"token": "nonexistent-token"},
    )
    assert response.status_code == 200


async def test_vapid_key_returned(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The client gets the VAPID public key when one is set."""
    await setup_member(async_session, fake_redis, api_client, is_board=False)

    with patch("fanfaron.routers.notifications.settings") as mock_settings:
        mock_settings.vapid_public_key = "BPubKey123"

        response = await api_client.get("/api/push/vapid-key")
        assert response.status_code == 200
        assert response.json()["vapid_public_key"] == "BPubKey123"


async def test_vapid_key_not_configured(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Asking for the VAPID key answers 404 when none is set."""
    await setup_member(async_session, fake_redis, api_client, is_board=False)

    with patch("fanfaron.routers.notifications.settings") as mock_settings:
        mock_settings.vapid_public_key = ""

        response = await api_client.get("/api/push/vapid-key")
        assert response.status_code == 404


async def test_subscribe_requires_auth(api_client: AsyncClient):
    """Subscribing to push needs a signed-in user."""
    response = await api_client.post(
        "/api/push/subscribe",
        json={"transport": "FCM", "token": "tok"},
    )
    assert response.status_code == 401


# ---------------------------------------------------------------------------
# Notification preference tests
# ---------------------------------------------------------------------------


async def test_get_preferences_default_values(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member with no saved preferences gets every notification kind turned on."""
    fanfare, _user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.get(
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


async def test_update_preferences_creates_row(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member's first change saves their preferences and keeps the others on."""
    fanfare, _user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.patch(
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


async def test_update_preferences_partial_update(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A later change only touches the preferences it sends."""
    fanfare, _user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    # First update: create row
    await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"events": False, "announcements": False},
    )

    # Partial update: only change management
    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/notification-preferences",
        json={"management": False},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["events"] is False
    assert data["announcements"] is False
    assert data["management"] is False


async def test_update_preferences_expenses(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The expenses category can be muted like any other."""
    fanfare, _user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.patch(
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


async def test_get_preferences_with_existing_row(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """When a preference row already exists, return its values."""
    fanfare, _user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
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

    response = await api_client.get(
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


async def test_preferences_require_auth(api_client: AsyncClient):
    """Notification preferences need a signed-in user."""
    response = await api_client.get("/api/fanfare/some-slug/notification-preferences")
    assert response.status_code == 401
