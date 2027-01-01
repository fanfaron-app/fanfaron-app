import json
from datetime import UTC, date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4, uuid7
from zoneinfo import ZoneInfo

import httpx2
import pytest
import requests
from pywebpush import WebPushException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.formatting import Day
from fanfaron.i18n import Localized, Msg, Verbatim
from fanfaron.models import (
    AttendanceStatus,
    Musician,
    MusicianRole,
    PushSubscription,
    PushTransport,
)
from fanfaron.services.event_mentions import EventMention
from fanfaron.services.notification_kinds import (
    EVENT_CREATED,
    EXPENSE_SUBMITTED,
    PIECE_CREATED,
    ROLE_CHANGED,
)
from fanfaron.services.notifications import (
    PUSH_TIMEOUT,
    WEB_PUSH_TTL,
    _band_logo,
    _get_attending_musician_ids,
    _get_board_musician_ids,
    _get_fcm_credentials,
    _get_roster_musician_ids,
    _load_fcm_credentials,
    notify_announcement_created,
    notify_board_attendance_set,
    notify_board_invitation,
    notify_board_own_role_changed,
    notify_cover_ending,
    notify_deletion_cancelled,
    notify_deletion_requested,
    notify_event_cancelled,
    notify_event_confirmed,
    notify_event_created,
    notify_event_deleted,
    notify_event_restored,
    notify_expense_processed,
    notify_expense_submitted,
    notify_library_change,
    notify_musician_left,
    notify_musician_role_changed,
    notify_musicians,
    send_fcm,
    send_web_push,
    settlement,
    validate_web_push_token,
)
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    NotificationPreferenceFactory,
    PushSubscriptionFactory,
    UserFactory,
)

# Captured before any patching so the factory below never recurses into a mock.
_RealAsyncClient = httpx2.AsyncClient


def _mock_fcm_client(handler):
    """Patch target: build an AsyncClient backed by a MockTransport handler.

    Returns a factory usable as `patch(..., side_effect=...)` so the real
    request-building code runs while the transport is mocked.
    """
    transport = httpx2.MockTransport(handler)

    def factory(*args, **kwargs):
        kwargs.setdefault("transport", transport)
        return _RealAsyncClient(*args, **kwargs)

    return factory


# ---------------------------------------------------------------------------
# FCM sender tests
# ---------------------------------------------------------------------------


def _mention(label: Localized) -> EventMention:
    """An event starting on Monday, June 1, 2099 at noon UTC: far enough
    ahead that its year always shows."""
    return EventMention(
        label=label, start=datetime(2099, 6, 1, 12, tzinfo=UTC), all_day=False
    )


async def test_send_fcm_success():
    """FCM send succeeds with a 200 response."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-access-token"

    def handler(request):
        return httpx2.Response(200, json={"name": "projects/my-project/messages/123"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        result = await send_fcm("device-token", "Title", "Body")
        assert result is True


async def test_send_fcm_stale_token_returns_false():
    """FCM returns False on 404 (stale token)."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-access-token"

    def handler(request):
        return httpx2.Response(404, json={"error": "not found"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        result = await send_fcm("stale-token", "Title", "Body")
        assert result is False


async def test_send_fcm_skipped_when_not_configured():
    """FCM send returns True (skip) when credentials are not configured."""
    with patch(
        "fanfaron.services.notifications._get_fcm_credentials",
        return_value=None,
    ):
        result = await send_fcm("token", "Title", "Body")
        assert result is True


async def test_send_fcm_refreshes_expired_credentials():
    """FCM refreshes credentials when they are not valid."""
    fake_creds = MagicMock()
    fake_creds.valid = False
    fake_creds.token = "refreshed-token"

    def handler(request):
        return httpx2.Response(200, json={"name": "ok"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        result = await send_fcm("token", "Title", "Body")
        assert result is True
        fake_creds.refresh.assert_called_once()


async def test_send_fcm_with_data():
    """FCM send includes data payload."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-token"

    captured = {}

    def handler(request):
        captured["url"] = str(request.url)
        captured["content"] = request.content
        return httpx2.Response(200, json={"name": "ok"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        result = await send_fcm("token", "Title", "Body", data={"key": "value"})
        assert result is True
        assert (
            captured["url"]
            == "https://fcm.googleapis.com/v1/projects/my-project/messages:send"
        )
        sent_body = json.loads(captured["content"])
        assert sent_body["message"]["data"] == {"key": "value"}


async def test_send_fcm_server_error_returns_true():
    """FCM returns True on server errors (non-404) — don't remove subscription."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-token"

    def handler(request):
        return httpx2.Response(500, json={"error": "internal"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        result = await send_fcm("token", "Title", "Body")
        assert result is True


# ---------------------------------------------------------------------------
# Web Push sender tests
# ---------------------------------------------------------------------------


def _browser_subscription(
    endpoint: str = "https://fcm.googleapis.com/fcm/send/abc",
) -> str:
    """A subscription shaped like the one a browser hands the page."""
    return json.dumps({"endpoint": endpoint, "keys": {"p256dh": "key", "auth": "auth"}})


async def test_send_web_push_success():
    """Web Push send succeeds."""
    subscription = _browser_subscription()

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch(
            "fanfaron.services.notifications.send_web_push.__module__",
            "fanfaron.services.notifications",
        ),
        patch("fanfaron.services.notifications.webpush") as mock_webpush,
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"
        mock_webpush.return_value = None

        result = await send_web_push(subscription, "Title", "Body")
        assert result is True


async def test_send_web_push_expired_returns_false():
    """Web Push returns False on 410 (expired subscription)."""
    subscription = _browser_subscription()

    mock_response = MagicMock()
    mock_response.status_code = 410

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch(
            "fanfaron.services.notifications.webpush",
            side_effect=WebPushException("Gone", response=mock_response),
        ),
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"

        result = await send_web_push(subscription, "Title", "Body")
        assert result is False


async def test_send_web_push_skipped_when_not_configured():
    """Web Push returns True (skip) when VAPID key is not set."""
    with patch("fanfaron.services.notifications.settings") as mock_settings:
        mock_settings.vapid_private_key = ""

        result = await send_web_push("{}", "Title", "Body")
        assert result is True


async def test_send_web_push_drops_an_endpoint_off_the_allowlist():
    """A row stored before the endpoint was ever checked is dropped, not fetched."""
    subscription = _browser_subscription("https://169.254.169.254/latest/meta-data/")

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch("fanfaron.services.notifications.webpush") as mock_webpush,
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"

        result = await send_web_push(subscription, "Title", "Body")

        assert result is False
        mock_webpush.assert_not_called()


def test_validate_web_push_token_accepts_every_browser_service():
    """Each vendor's own host passes, including the per-region legacy Edge ones."""
    for endpoint in (
        "https://updates.push.services.mozilla.com/wpush/v2/abc",
        "https://fcm.googleapis.com/fcm/send/abc",
        "https://web.push.apple.com/abc",
        "https://par02p.notify.windows.com/w/?token=abc",
    ):
        validate_web_push_token(_browser_subscription(endpoint))


def test_validate_web_push_token_refuses_an_internal_address():
    """The whole point: the server must not be pointed at its own network."""
    with pytest.raises(ValueError, match="Unknown Web Push service"):
        validate_web_push_token(
            _browser_subscription("https://169.254.169.254/latest/meta-data/")
        )


def test_validate_web_push_token_refuses_a_lookalike_host():
    """A suffix match must not let an attacker-owned domain through."""
    with pytest.raises(ValueError, match="Unknown Web Push service"):
        validate_web_push_token(
            _browser_subscription("https://fcm.googleapis.com.evil.example/x")
        )


def test_validate_web_push_token_requires_https():
    """Plain HTTP is refused even on an allowed host."""
    with pytest.raises(ValueError, match="must use HTTPS"):
        validate_web_push_token(
            _browser_subscription("http://fcm.googleapis.com/fcm/send/abc")
        )


def test_validate_web_push_token_refuses_a_malformed_subscription():
    """Anything that is not a subscription is refused before it is stored."""
    for token in (
        "not json at all",
        "[]",
        '{"endpoint": "https://fcm.googleapis.com/fcm/send/abc"}',
        '{"keys": {"p256dh": "key", "auth": "auth"}}',
        '{"endpoint": "not-a-url", "keys": {"p256dh": "k", "auth": "a"}}',
    ):
        with pytest.raises(ValueError, match="Malformed Web Push subscription"):
            validate_web_push_token(token)


async def test_send_web_push_404_returns_false():
    """Web Push returns False on 404 (not found)."""
    subscription = _browser_subscription()

    mock_response = MagicMock()
    mock_response.status_code = 404

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch(
            "fanfaron.services.notifications.webpush",
            side_effect=WebPushException("Not found", response=mock_response),
        ),
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"

        result = await send_web_push(subscription, "Title", "Body")
        assert result is False


async def test_send_web_push_other_error_returns_true():
    """Web Push returns True on non-stale errors (don't remove subscription)."""
    subscription = _browser_subscription()

    exc = WebPushException("Server error")
    # No response attribute set => should not trigger removal

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch("fanfaron.services.notifications.webpush", side_effect=exc),
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"

        result = await send_web_push(subscription, "Title", "Body")
        assert result is True


async def test_send_web_push_non_stale_error_with_response_returns_true():
    """Web Push returns True when response has non-stale status code (e.g. 500)."""
    subscription = _browser_subscription()

    mock_response = MagicMock()
    mock_response.status_code = 500

    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch(
            "fanfaron.services.notifications.webpush",
            side_effect=WebPushException("Server error", response=mock_response),
        ),
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"

        result = await send_web_push(subscription, "Title", "Body")
        assert result is True


async def test_send_web_push_keeps_the_notification_for_an_offline_browser():
    """The push service keeps the notification until the browser comes back."""
    with (
        patch.object(settings, "vapid_private_key", "fake-key"),
        patch("fanfaron.services.notifications.webpush") as mock_webpush,
    ):
        await send_web_push(_browser_subscription(), "Title", "Body")

    assert mock_webpush.call_args.kwargs["ttl"] == WEB_PUSH_TTL
    assert mock_webpush.call_args.kwargs["timeout"] == PUSH_TIMEOUT


async def test_send_web_push_network_error_keeps_the_subscription():
    """A push service that cannot be reached does not mean the browser is gone."""
    with (
        patch.object(settings, "vapid_private_key", "fake-key"),
        patch(
            "fanfaron.services.notifications.webpush",
            side_effect=requests.Timeout("read timed out"),
        ),
    ):
        assert await send_web_push(_browser_subscription(), "Title", "Body") is True


async def test_send_fcm_network_error_keeps_the_token():
    """An FCM call that times out does not mean the device is gone."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-token"

    def handler(request):
        raise httpx2.ConnectTimeout("timed out", request=request)

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        assert await send_fcm("token", "Title", "Body") is True


# ---------------------------------------------------------------------------
# Dispatch tests (notify_musicians)
# ---------------------------------------------------------------------------


async def test_notify_skips_musician_with_disabled_preference(
    async_session: AsyncSession,
):
    """Musicians with disabled preference category are skipped."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    pref = NotificationPreferenceFactory(musician_id=musician.id, events=False)
    async_session.add(pref)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tok-disabled")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
        )
        mock_fcm.assert_not_called()


async def test_notify_skips_actor(async_session: AsyncSession):
    """The actor (exclude_user_ids) should not receive notifications."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tok-actor")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
            exclude_user_ids=(user.id,),
        )
        mock_fcm.assert_not_called()


async def test_notify_defaults_enabled_when_no_preference_row(
    async_session: AsyncSession,
):
    """When no preference row exists, all categories are enabled by default."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tok-default")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
        )
        mock_fcm.assert_called_once()


async def test_notify_expenses_muted_when_disabled(async_session: AsyncSession):
    """The expenses category is muted when the member disabled it."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    pref = NotificationPreferenceFactory(musician_id=musician.id, expenses=False)
    async_session.add(pref)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tok-exp")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            EXPENSE_SUBMITTED,
            Verbatim("Body"),
        )
        mock_fcm.assert_not_called()


async def test_notify_personal_category_never_muted(async_session: AsyncSession):
    """Personal notifications have no preference column, so they are always sent."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    # Every muteable category is off, yet a personal notification still goes out.
    pref = NotificationPreferenceFactory(
        musician_id=musician.id,
        events=False,
        announcements=False,
        expenses=False,
        management=False,
    )
    async_session.add(pref)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tok-perso")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            ROLE_CHANGED,
            Verbatim("Body"),
        )
        mock_fcm.assert_called_once()


async def test_notify_empty_musician_ids(async_session: AsyncSession):
    """notify_musicians returns immediately with empty list."""
    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        await notify_musicians(
            async_session,
            [],
            EVENT_CREATED,
            Verbatim("Body"),
        )
        mock_fcm.assert_not_called()


async def test_notify_web_push_transport(async_session: AsyncSession):
    """Web Push subscriptions are sent via send_web_push."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    sub = PushSubscriptionFactory(
        user_id=user.id,
        transport=PushTransport.WEB_PUSH,
        token='{"endpoint":"https://push.example.com"}',
    )
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_web_push", new_callable=AsyncMock
    ) as mock_wp:
        mock_wp.return_value = True
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
        )
        mock_wp.assert_called_once()


async def test_notify_reaches_every_device_when_one_is_unreachable(
    async_session: AsyncSession,
):
    """One device whose push service times out does not stop the others."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    for endpoint in ("https://fcm.googleapis.com/a", "https://fcm.googleapis.com/b"):
        async_session.add(
            PushSubscriptionFactory(
                user_id=user.id,
                transport=PushTransport.WEB_PUSH,
                token=_browser_subscription(endpoint),
            )
        )

    await async_session.commit()

    with (
        patch.object(settings, "vapid_private_key", "fake-key"),
        patch(
            "fanfaron.services.notifications.webpush",
            side_effect=[requests.ConnectionError("unreachable"), None],
        ) as mock_webpush,
    ):
        await notify_musicians(
            async_session, [musician.id], EVENT_CREATED, Verbatim("Body")
        )

    assert mock_webpush.call_count == 2
    subscriptions = await async_session.execute(
        select(PushSubscription).where(PushSubscription.user_id == user.id)
    )
    assert len(subscriptions.scalars().all()) == 2


async def test_stale_subscription_deleted_on_failed_send(async_session: AsyncSession):
    """Stale subscriptions are deleted when send returns False."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="stale-tok")
    async_session.add(sub)
    await async_session.commit()
    sub_id = sub.id

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = False
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
        )

    result = await async_session.get(PushSubscription, sub_id)
    assert result is None


async def test_stale_subscription_already_deleted(async_session: AsyncSession, caplog):
    """No error when stale subscription was already deleted before cleanup."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="vanishing-tok")
    async_session.add(sub)
    await async_session.commit()
    sub_id = sub.id

    original_get = async_session.get

    async def mock_get(model, pk, **kwargs):
        """Simulate subscription already deleted between send and cleanup."""
        if model is PushSubscription and pk == sub_id:
            return None

        return await original_get(model, pk, **kwargs)

    with (
        patch(
            "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
        ) as mock_fcm,
        patch.object(async_session, "get", side_effect=mock_get),
    ):
        mock_fcm.return_value = False
        await notify_musicians(
            async_session,
            [musician.id],
            EVENT_CREATED,
            Verbatim("Body"),
        )

    assert mock_fcm.call_args.args[0] == "vanishing-tok"
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


async def test_notify_exception_does_not_raise(async_session: AsyncSession, caplog):
    """notify_musicians catches all exceptions, logs them and doesn't raise."""
    with patch(
        "fanfaron.services.notifications.select",
        side_effect=RuntimeError("DB error"),
    ):
        await notify_musicians(
            async_session,
            [uuid7()],
            EVENT_CREATED,
            Verbatim("Body"),
        )

    (record,) = [r for r in caplog.records if r.levelname == "ERROR"]
    assert record.getMessage() == "Failed to send notifications"
    assert str(record.exc_info[1]) == "DB error"


# ---------------------------------------------------------------------------
# Convenience function tests
# ---------------------------------------------------------------------------


async def test_notify_event_created_sends_to_active_musicians(
    async_session: AsyncSession,
):
    """notify_event_created sends to all active musicians."""
    user1 = UserFactory()
    user2 = UserFactory(email="other@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user1, user2, fanfare])
    await async_session.commit()

    m1 = MusicianFactory(user_id=user1.id, fanfare_id=fanfare.id)
    m2 = MusicianFactory(user_id=user2.id, fanfare_id=fanfare.id)
    async_session.add_all([m1, m2])
    await async_session.commit()

    sub1 = PushSubscriptionFactory(user_id=user1.id, token="t1")
    sub2 = PushSubscriptionFactory(user_id=user2.id, token="t2")
    async_session.add_all([sub1, sub2])
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        event_id = uuid7()
        await notify_event_created(
            async_session,
            fanfare.id,
            event_id,
            _mention(Verbatim("Concert")),
            user1.id,
        )
        # user1 is excluded (actor), only user2 gets notified
        assert mock_fcm.call_count == 1
        assert mock_fcm.call_args[0][0] == "t2"
        assert mock_fcm.call_args[0][3] == {
            "link": f"/fanfare/{fanfare.slug}/events/{event_id}"
        }


async def test_notify_event_cancelled_sends_to_present_and_board(
    async_session: AsyncSession,
):
    """notify_event_cancelled sends to PRESENT musicians + board."""
    user_present = UserFactory(email="present@example.com")
    user_board = UserFactory(email="board@example.com")
    user_absent = UserFactory(email="absent@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user_present, user_board, user_absent, fanfare])
    await async_session.commit()

    m_present = MusicianFactory(user_id=user_present.id, fanfare_id=fanfare.id)
    m_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user_board.id,
        fanfare_id=fanfare.id,
    )
    m_absent = MusicianFactory(user_id=user_absent.id, fanfare_id=fanfare.id)
    async_session.add_all([m_present, m_board, m_absent])
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    from fanfaron.models import AttendanceStatus

    att_present = AttendanceFactory(
        event_id=event.id, musician_id=m_present.id, status=AttendanceStatus.PRESENT
    )
    att_absent = AttendanceFactory(
        event_id=event.id, musician_id=m_absent.id, status=AttendanceStatus.ABSENT
    )
    async_session.add_all([att_present, att_absent])
    await async_session.commit()

    sub_present = PushSubscriptionFactory(user_id=user_present.id, token="tp")
    sub_board = PushSubscriptionFactory(user_id=user_board.id, token="tb")
    sub_absent = PushSubscriptionFactory(user_id=user_absent.id, token="ta")
    async_session.add_all([sub_present, sub_board, sub_absent])
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_event_cancelled(
            async_session, event.id, _mention(Verbatim("Concert")), fanfare.id, uuid7()
        )
        tokens_called = {call[0][0] for call in mock_fcm.call_args_list}
        assert tokens_called == {"tp", "tb"}


async def test_notify_event_confirmed_sends_to_present_and_maybe(
    async_session: AsyncSession,
):
    """notify_event_confirmed sends to PRESENT + MAYBE musicians."""
    user_present = UserFactory(email="p@example.com")
    user_maybe = UserFactory(email="m@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user_present, user_maybe, fanfare])
    await async_session.commit()

    m_present = MusicianFactory(user_id=user_present.id, fanfare_id=fanfare.id)
    m_maybe = MusicianFactory(user_id=user_maybe.id, fanfare_id=fanfare.id)
    async_session.add_all([m_present, m_maybe])
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    from fanfaron.models import AttendanceStatus

    att1 = AttendanceFactory(
        event_id=event.id, musician_id=m_present.id, status=AttendanceStatus.PRESENT
    )
    att2 = AttendanceFactory(
        event_id=event.id, musician_id=m_maybe.id, status=AttendanceStatus.MAYBE
    )
    async_session.add_all([att1, att2])
    await async_session.commit()

    sub1 = PushSubscriptionFactory(user_id=user_present.id, token="sp")
    sub2 = PushSubscriptionFactory(user_id=user_maybe.id, token="sm")
    async_session.add_all([sub1, sub2])
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_event_confirmed(
            async_session, event.id, _mention(Verbatim("Concert")), uuid7()
        )
        tokens_called = {call[0][0] for call in mock_fcm.call_args_list}
        assert tokens_called == {"sp", "sm"}


@pytest.mark.parametrize(
    ("notify", "options", "tokens"),
    [
        (notify_event_deleted, {}, {"tp", "tb"}),
        (notify_event_deleted, {"board": False}, {"tp"}),
        (notify_event_restored, {}, {"tp", "tb"}),
    ],
)
async def test_an_event_deleted_or_restored_reaches_who_expected_it(
    async_session: AsyncSession, notify, options, tokens
):
    """Both reach who answered present and the board. A deletion leaves out
    the board when the band never heard of the event."""
    present_user, board_user = UserFactory(), UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([present_user, board_user, fanfare])
    await async_session.flush()
    present = MusicianFactory(user_id=present_user.id, fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add_all(
        [
            present,
            event,
            MusicianFactory(
                role=MusicianRole.BOARD, user_id=board_user.id, fanfare_id=fanfare.id
            ),
            PushSubscriptionFactory(user_id=present_user.id, token="tp"),
            PushSubscriptionFactory(user_id=board_user.id, token="tb"),
        ]
    )
    await async_session.flush()
    async_session.add(AttendanceFactory(event_id=event.id, musician_id=present.id))
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify(
            async_session,
            event.id,
            _mention(Verbatim("Concert")),
            fanfare.id,
            uuid7(),
            **options,
        )

    assert {call.args[0] for call in mock_fcm.call_args_list} == tokens


async def test_notify_announcement_created(async_session: AsyncSession):
    """notify_announcement_created sends to all active musicians."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(m)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tann")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        announcement_id = uuid7()
        await notify_announcement_created(
            async_session, fanfare.id, announcement_id, "Big news!", uuid7()
        )
        mock_fcm.assert_called_once()
        assert mock_fcm.call_args[0][3] == {
            "link": f"/fanfare/{fanfare.slug}/announcements/{announcement_id}"
        }


async def test_notify_deletion_requested(async_session: AsyncSession):
    """notify_deletion_requested sends to all active musicians."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(m)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tdel-req")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_deletion_requested(async_session, fanfare.id, uuid7())
        mock_fcm.assert_called_once()
        # Nothing of its own to open: a tap opens the app.
        assert mock_fcm.call_args[0][3] is None


async def test_notify_musician_role_changed(async_session: AsyncSession):
    """notify_musician_role_changed sends to the target musician."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(m)
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user.id, token="tprom")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musician_role_changed(async_session, m.id, MusicianRole.BOARD)
        mock_fcm.assert_called_once()


async def test_notify_musician_left_notifies_board(async_session: AsyncSession):
    """notify_musician_left sends to board members."""
    user_board = UserFactory(email="board@example.com")
    user_leaving = UserFactory(email="leaving@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user_board, user_leaving, fanfare])
    await async_session.commit()

    m_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user_board.id,
        fanfare_id=fanfare.id,
    )
    m_leaving = MusicianFactory(user_id=user_leaving.id, fanfare_id=fanfare.id)
    async_session.add_all([m_board, m_leaving])
    await async_session.commit()

    sub = PushSubscriptionFactory(user_id=user_board.id, token="tboard")
    async_session.add(sub)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_musician_left(async_session, fanfare.id, "John", user_leaving.id)
        mock_fcm.assert_called_once()
        assert mock_fcm.call_args[0][0] == "tboard"


# ---------------------------------------------------------------------------
# Helper query tests
# ---------------------------------------------------------------------------


async def _member_of_another_band(
    session: AsyncSession, role: MusicianRole = MusicianRole.MEMBER
) -> Musician:
    """An active musician of a band of their own."""
    user = UserFactory()
    fanfare = FanfareFactory()
    session.add_all([user, fanfare])
    await session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, role=role)
    session.add(musician)
    await session.commit()
    return musician


async def test_get_roster_musician_ids(async_session: AsyncSession):
    """_get_roster_musician_ids returns only the band's line-up: no invitation,
    no guest, nobody of another band."""
    user1 = UserFactory(email="a1@example.com")
    user2 = UserFactory(email="a2@example.com")
    user3 = UserFactory(email="a3@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user1, user2, user3, fanfare])
    await async_session.commit()

    m_active = MusicianFactory(user_id=user1.id, fanfare_id=fanfare.id)
    m_pending = InvitationFactory(user_id=user2.id, fanfare_id=fanfare.id)
    m_guest = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=user3.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([m_active, m_pending, m_guest])
    await async_session.commit()

    await _member_of_another_band(async_session)

    ids = await _get_roster_musician_ids(async_session, fanfare.id)
    assert ids == [m_active.id]


async def test_get_attending_musician_ids(async_session: AsyncSession):
    """_get_attending_musician_ids filters by attendance status, on this event
    only."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(m)
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    att = AttendanceFactory(
        event_id=event.id, musician_id=m.id, status=AttendanceStatus.PRESENT
    )
    async_session.add(att)
    other_user = UserFactory()
    other_event = EventFactory(fanfare_id=fanfare.id)
    async_session.add_all([other_user, other_event])
    await async_session.commit()
    other = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add(other)
    await async_session.commit()
    async_session.add(
        AttendanceFactory(
            event_id=other_event.id,
            musician_id=other.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    ids = await _get_attending_musician_ids(
        async_session, event.id, [AttendanceStatus.PRESENT]
    )
    assert ids == [m.id]

    ids_maybe = await _get_attending_musician_ids(
        async_session, event.id, [AttendanceStatus.MAYBE]
    )
    assert ids_maybe == []


async def test_get_attending_musician_ids_drops_the_ones_who_left(
    async_session: AsyncSession,
):
    """Answering an event does not keep somebody in the audience forever.

    A member who left is dropped, answer or not. Guests
    stay: unlike the two audiences around this one, a guest is brought in for a
    single event and their answer is what makes the event theirs.
    """
    fanfare = FanfareFactory()
    users = [UserFactory(email=f"att{i}@example.com") for i in range(3)]
    async_session.add_all([fanfare, *users])
    await async_session.commit()

    member = MusicianFactory(user_id=users[0].id, fanfare_id=fanfare.id)
    guest = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=users[1].id,
        fanfare_id=fanfare.id,
    )
    departed = MusicianFactory(
        user_id=users[2].id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([member, guest, departed])
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    async_session.add_all(
        [
            AttendanceFactory(
                event_id=event.id, musician_id=m.id, status=AttendanceStatus.PRESENT
            )
            for m in (member, guest, departed)
        ]
    )
    await async_session.commit()

    ids = await _get_attending_musician_ids(
        async_session, event.id, [AttendanceStatus.PRESENT]
    )
    assert set(ids) == {member.id, guest.id}


async def test_get_board_musician_ids(async_session: AsyncSession):
    """_get_board_musician_ids returns only the band's board members."""
    user1 = UserFactory(email="b1@example.com")
    user2 = UserFactory(email="b2@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user1, user2, fanfare])
    await async_session.commit()

    m_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user1.id,
        fanfare_id=fanfare.id,
    )
    m_normal = MusicianFactory(user_id=user2.id, fanfare_id=fanfare.id)
    async_session.add_all([m_board, m_normal])
    await async_session.commit()

    await _member_of_another_band(async_session, MusicianRole.BOARD)

    ids = await _get_board_musician_ids(async_session, fanfare.id)
    assert ids == [m_board.id]


# ---------------------------------------------------------------------------
# _get_fcm_credentials tests
# ---------------------------------------------------------------------------


FCM_ACCOUNT = json.dumps({"type": "service_account", "project_id": "test-project"})
FROM_ACCOUNT_INFO = (
    "google.oauth2.service_account.Credentials.from_service_account_info"
)


@pytest.fixture
def fresh_fcm_cache():
    """Start and end with no FCM credentials loaded."""
    _load_fcm_credentials.cache_clear()
    yield
    _load_fcm_credentials.cache_clear()


def test_get_fcm_credentials_empty_config(monkeypatch, fresh_fcm_cache):
    """No credentials when none are set."""
    monkeypatch.setattr(settings, "fcm_service_account_json", "")

    assert _get_fcm_credentials() is None


def test_get_fcm_credentials_from_json(monkeypatch, fresh_fcm_cache):
    """The credentials come from the JSON of the service account."""
    monkeypatch.setattr(settings, "fcm_service_account_json", FCM_ACCOUNT)
    credentials = MagicMock()

    with patch(FROM_ACCOUNT_INFO, return_value=credentials) as load:
        assert _get_fcm_credentials() == (credentials, "test-project")
        assert _get_fcm_credentials() == (credentials, "test-project")

    load.assert_called_once()


@pytest.mark.parametrize("account_json", ["/etc/fcm.json", '["a"]', '"a"', "3"])
def test_get_fcm_credentials_invalid_json(monkeypatch, fresh_fcm_cache, account_json):
    """No credentials when the setting is not a JSON object, such as a file path."""
    monkeypatch.setattr(settings, "fcm_service_account_json", account_json)

    assert _get_fcm_credentials() is None


def test_get_fcm_credentials_retries_after_a_failure(monkeypatch, fresh_fcm_cache):
    """A failure to load is not kept: the next push tries again."""
    monkeypatch.setattr(settings, "fcm_service_account_json", FCM_ACCOUNT)
    credentials = MagicMock()

    with patch(FROM_ACCOUNT_INFO, side_effect=[ValueError("bad key"), credentials]):
        assert _get_fcm_credentials() is None
        assert _get_fcm_credentials() == (credentials, "test-project")


async def test_notify_board_own_role_changed_reaches_the_board(
    async_session: AsyncSession,
):
    """The board hears when someone steps off the line-up by themselves."""
    user_board = UserFactory(email="board-lineup@example.com", locale="en")
    user_stepping = UserFactory(email="stepping@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user_board, user_stepping, fanfare])
    await async_session.commit()

    m_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user_board.id,
        fanfare_id=fanfare.id,
    )
    m_stepping = MusicianFactory(user_id=user_stepping.id, fanfare_id=fanfare.id)
    async_session.add_all([m_board, m_stepping])
    await async_session.commit()

    async_session.add(PushSubscriptionFactory(user_id=user_board.id, token="tlineup"))
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_board_own_role_changed(
            async_session,
            fanfare.id,
            "Stepping Player",
            MusicianRole.GUEST,
            user_stepping.id,
        )
        mock_fcm.assert_called_once()
        assert "is now a guest" in mock_fcm.call_args.args[2]


async def test_notify_board_own_role_changed_skips_the_actor(
    async_session: AsyncSession,
):
    """A board member stepping off does not notify themselves."""
    user_board = UserFactory(email="self-step@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user_board, fanfare])
    await async_session.commit()

    m_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user_board.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(m_board)
    await async_session.commit()

    async_session.add(PushSubscriptionFactory(user_id=user_board.id, token="tself"))
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_board_own_role_changed(
            async_session,
            fanfare.id,
            "Board Player",
            MusicianRole.MEMBER,
            user_board.id,
        )
        mock_fcm.assert_not_called()


# ---------------------------------------------------------------------------
# Band name and logo
# ---------------------------------------------------------------------------


async def test_send_fcm_with_image():
    """FCM send puts the picture in the notification."""
    fake_creds = MagicMock()
    fake_creds.valid = True
    fake_creds.token = "fake-token"
    captured = {}

    def handler(request):
        captured["content"] = request.content
        return httpx2.Response(200, json={"name": "ok"})

    with (
        patch(
            "fanfaron.services.notifications._get_fcm_credentials",
            return_value=(fake_creds, "my-project"),
        ),
        patch(
            "fanfaron.services.notifications.httpx2.AsyncClient",
            side_effect=_mock_fcm_client(handler),
        ),
    ):
        await send_fcm("token", "Title", "Body", image="https://media.test/logo.webp")

    sent = json.loads(captured["content"])
    assert sent["message"]["notification"] == {
        "title": "Title",
        "body": "Body",
        "image": "https://media.test/logo.webp",
    }


async def test_send_web_push_with_icon():
    """Web Push send puts the icon in the payload."""
    with (
        patch("fanfaron.services.notifications.settings") as mock_settings,
        patch("fanfaron.services.notifications.webpush") as mock_webpush,
    ):
        mock_settings.vapid_private_key = "fake-key"
        mock_settings.vapid_claim_email = "mailto:test@test.com"
        await send_web_push(
            _browser_subscription(),
            "Title",
            "Body",
            icon="https://media.test/logo.webp",
        )

    payload = json.loads(mock_webpush.call_args.kwargs["data"])
    assert payload == {
        "title": "Title",
        "body": "Body",
        "icon": "https://media.test/logo.webp",
    }


def test_band_logo_none_without_logo():
    """A band without a logo gives no picture."""
    assert _band_logo(FanfareFactory(logo=None)) is None


def test_band_logo_local_file_on_this_site():
    """A file served by this site gets the site's address."""
    with patch("fanfaron.services.storage.settings") as mock_settings:
        mock_settings.app_url = "https://fanfaron.test"
        url = _band_logo(FanfareFactory(logo="logo-1.webp"))

    assert url == "https://fanfaron.test/uploads/logo-1.webp"


def test_band_logo_keeps_a_media_domain_url():
    """A logo already on a media domain is kept as is."""
    with patch(
        "fanfaron.services.notifications.logo_url",
        return_value="https://media.test/logo-1.webp",
    ):
        url = _band_logo(FanfareFactory(logo="logo-1.webp"))

    assert url == "https://media.test/logo-1.webp"


async def test_notify_shows_the_band_name_and_logo(async_session: AsyncSession):
    """Each notification starts with the band name and carries its logo."""
    fcm_user = UserFactory(locale="en")
    web_user = UserFactory(locale="en")
    fanfare = FanfareFactory(name="Pistons Pressés", logo="logo-1.webp")
    async_session.add_all([fcm_user, web_user, fanfare])
    await async_session.commit()

    fcm_musician = MusicianFactory(user_id=fcm_user.id, fanfare_id=fanfare.id)
    web_musician = MusicianFactory(user_id=web_user.id, fanfare_id=fanfare.id)
    async_session.add_all([fcm_musician, web_musician])
    async_session.add_all(
        [
            PushSubscriptionFactory(user_id=fcm_user.id, token="tok-fcm"),
            PushSubscriptionFactory(
                user_id=web_user.id,
                transport=PushTransport.WEB_PUSH,
                token='{"endpoint":"https://push.example.com"}',
            ),
        ]
    )
    await async_session.commit()

    with (
        patch("fanfaron.services.storage.settings") as mock_settings,
        patch(
            "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
        ) as mock_fcm,
        patch(
            "fanfaron.services.notifications.send_web_push", new_callable=AsyncMock
        ) as mock_wp,
    ):
        mock_settings.app_url = "https://fanfaron.test"
        mock_fcm.return_value = True
        mock_wp.return_value = True
        await notify_musicians(
            async_session,
            [fcm_musician.id, web_musician.id],
            EVENT_CREATED,
            Verbatim("Concert"),
        )

    logo = "https://fanfaron.test/uploads/logo-1.webp"
    assert mock_fcm.call_args.args[1] == "Pistons Pressés · New event"
    assert mock_fcm.call_args.kwargs["image"] == logo
    assert mock_wp.call_args.args[1] == "Pistons Pressés · New event"
    assert mock_wp.call_args.kwargs["icon"] == logo


async def test_notify_writes_in_the_language_of_each_user(
    async_session: AsyncSession,
):
    """Each user reads the notification in their own language. A user whose
    language is unknown or no longer supported gets the default one."""
    fanfare = FanfareFactory(name="Pistons Pressés")
    english = UserFactory(locale="en")
    french = UserFactory(locale="fr")
    unknown = UserFactory()
    dropped = UserFactory(locale="ja")
    async_session.add_all([fanfare, english, french, unknown, dropped])
    await async_session.commit()
    for user, token in (
        (english, "en"),
        (french, "fr"),
        (unknown, "unknown"),
        (dropped, "dropped"),
    ):
        async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
        async_session.add(PushSubscriptionFactory(user_id=user.id, token=token))

    await async_session.commit()

    with (
        patch.object(settings, "default_user_locale", "fr"),
        patch(
            "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
        ) as mock_fcm,
    ):
        mock_fcm.return_value = True
        await notify_event_created(
            async_session,
            fanfare.id,
            uuid7(),
            _mention(Msg("Rehearsal")),
            uuid7(),
        )

    sent = {call.args[0]: call.args[1:3] for call in mock_fcm.call_args_list}
    assert sent == {
        "en": ("Pistons Pressés · New event", "Rehearsal on Monday, June 1, 2099"),
        "fr": (
            "Pistons Pressés · Nouvel événement",
            "Répétition du lundi 1 juin 2099",
        ),
        "unknown": (
            "Pistons Pressés · Nouvel événement",
            "Répétition du lundi 1 juin 2099",
        ),
        "dropped": (
            "Pistons Pressés · Nouvel événement",
            "Répétition du lundi 1 juin 2099",
        ),
    }


# A session that finds no musician.
_NO_MUSICIAN = SimpleNamespace(get=AsyncMock(return_value=None))


@pytest.mark.parametrize(
    ("amounts", "body"),
    [
        ([1250], "1 défraiement traité — 12,50\u00a0€"),
        ([1250, 0], "2 défraiements traités — 12,50\u00a0€"),
    ],
)
async def test_notify_expense_processed_counts_the_claims(amounts, body):
    """One claim reads in the singular, several in the plural."""
    expenses = [
        SimpleNamespace(reimbursed_amount=amount, board_note=None) for amount in amounts
    ]
    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as mock_notify:
        await notify_expense_processed(_NO_MUSICIAN, uuid7(), *settlement(expenses))  # type: ignore[arg-type]

    assert mock_notify.call_args.args[2].title.render("fr") == "Défraiements traités"
    assert mock_notify.call_args.args[3].render("fr") == body


async def test_notify_expense_processed_carries_the_note_of_one_claim():
    """A single claim settled for nothing says why, from the board's note."""
    expenses = [SimpleNamespace(reimbursed_amount=0, board_note="**No** receipt")]
    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as mock_notify:
        await notify_expense_processed(_NO_MUSICIAN, uuid7(), *settlement(expenses))  # type: ignore[arg-type]

    assert mock_notify.call_args.args[3]("fr", ZoneInfo("Europe/Paris")) == (
        "1 défraiement traité — 0,00\u00a0€ · No receipt"
    )


@pytest.mark.parametrize("role", [MusicianRole.MEMBER, MusicianRole.BOARD])
async def test_settled_claims_open_the_claims_of_the_musician(
    async_session: AsyncSession, role
):
    """A member's claims are their expenses page. A board member's are in the
    board's list, under their name."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, role=role)
    async_session.add(musician)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as notify:
        await notify_expense_processed(async_session, musician.id, 1, 500, None)

    assert notify.await_args.kwargs["page"] == (
        f"expenses/by-musician/{musician.id}"
        if role == MusicianRole.BOARD
        else "expenses"
    )


def test_several_claims_settled_leave_the_notes_out():
    """The notes of several claims do not fit one notification."""
    expenses = [
        SimpleNamespace(reimbursed_amount=500, board_note="Train"),
        SimpleNamespace(reimbursed_amount=700, board_note="Hotel"),
    ]

    assert settlement(expenses) == (2, 1200, None)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("read_only", "title", "body"),
    [
        (
            False,
            "Bientôt en lecture seule",
            "Brass passera en lecture seule le 1 juillet. Les détails ont "
            "été envoyés au bureau.",
        ),
        (
            True,
            "En lecture seule",
            "Brass est désormais en lecture seule. Les détails ont été envoyés au "
            "bureau.",
        ),
    ],
)
async def test_notify_cover_ending_tells_the_board_neutrally(
    async_session: AsyncSession, read_only, title, body
):
    """The board hears when the band becomes read-only, in neutral words."""
    board_ids = [uuid4()]

    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as notify:
        await notify_cover_ending(
            async_session,
            board_ids,
            "Brass",
            Day(date(2027, 7, 1), weekday=False, year=False),
            read_only=read_only,
        )

    _session, ids, kind, sent_body = notify.await_args.args
    assert ids == board_ids
    assert kind.title.render("fr") == title
    assert sent_body.render("fr") == body


async def test_notify_dates_an_event_in_the_time_zone_of_each_user(
    async_session: AsyncSession,
):
    """A timed event falls on the reader's own day. A user whose time zone is
    unknown, or no longer known, gets the default one."""
    fanfare = FanfareFactory()
    new_york = UserFactory(locale="en", timezone="America/New_York")
    unknown = UserFactory(locale="en")
    forgotten = UserFactory(locale="en", timezone="Atlantis/Lost")
    async_session.add_all([fanfare, new_york, unknown, forgotten])
    await async_session.commit()
    for user, token in (
        (new_york, "new_york"),
        (unknown, "unknown"),
        (forgotten, "forgotten"),
    ):
        async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
        async_session.add(PushSubscriptionFactory(user_id=user.id, token=token))

    await async_session.commit()
    # 02:00 UTC: 22:00 the evening before in New York, 04:00 in Paris.
    late = EventMention(
        label=Verbatim("Gig"),
        start=datetime(2099, 6, 1, 2, tzinfo=UTC),
        all_day=False,
    )

    with (
        patch.object(settings, "default_user_timezone", "Europe/Paris"),
        patch(
            "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
        ) as mock_fcm,
    ):
        mock_fcm.return_value = True
        await notify_event_created(async_session, fanfare.id, uuid7(), late, uuid7())

    sent = {call.args[0]: call.args[2] for call in mock_fcm.call_args_list}
    assert sent == {
        "new_york": "Gig on Sunday, May 31, 2099",
        "unknown": "Gig on Monday, June 1, 2099",
        "forgotten": "Gig on Monday, June 1, 2099",
    }


async def test_a_library_change_reaches_the_line_up_but_its_author(
    async_session: AsyncSession,
):
    """The members hear of a new piece by its name. Its author, a guest and a
    musician who muted the library do not."""
    fanfare = FanfareFactory(name="Brass")
    users = [UserFactory(locale="en") for _ in range(4)]
    async_session.add_all([fanfare, *users])
    await async_session.commit()
    member, author, guest, muted = (
        MusicianFactory(user_id=user.id, fanfare_id=fanfare.id) for user in users
    )
    guest.role = MusicianRole.GUEST
    async_session.add_all([member, author, guest, muted])
    await async_session.commit()
    async_session.add_all(
        [
            NotificationPreferenceFactory(musician_id=muted.id, pieces=False),
            *(
                PushSubscriptionFactory(user_id=user.id, token=f"tok-{i}")
                for i, user in enumerate(users)
            ),
        ]
    )
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_library_change(
            async_session,
            PIECE_CREATED,
            fanfare.id,
            "partitions/zombie",
            "Zombie",
            author.user_id,
        )

    mock_fcm.assert_called_once()
    token, title, body, data = mock_fcm.call_args.args[:4]
    assert (token, title, body) == ("tok-0", "Brass · New piece", "Zombie")
    assert data == {"link": f"/fanfare/{fanfare.slug}/partitions/zombie"}


@pytest.mark.parametrize(
    ("send", "title", "body"),
    [
        (
            lambda session, fanfare, _musician: notify_deletion_cancelled(
                session, fanfare.id, uuid7()
            ),
            "Brass · Deletion cancelled",
            "The deletion of the band has been cancelled",
        ),
        (
            lambda session, fanfare, musician: notify_board_invitation(
                session, musician.id, "Alice", fanfare.slug
            ),
            "Brass · Board invitation",
            "Alice invites you to join the board",
        ),
        (
            lambda session, fanfare, _musician: notify_expense_submitted(
                session,
                fanfare.id,
                ExpenseFactory(amount=5000, category=None),
                uuid7(),
            ),
            "Brass · New expense claim",
            None,
        ),
    ],
)
async def test_a_held_notification_reaches_a_board_member(
    async_session: AsyncSession, send, title, body
):
    """Each notification held back while its change settles reaches the board."""
    user = UserFactory(locale="en")
    fanfare = FanfareFactory(name="Brass")
    async_session.add_all([user, fanfare])
    await async_session.commit()
    musician = MusicianFactory(
        user_id=user.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
    )
    async_session.add_all(
        [musician, PushSubscriptionFactory(user_id=user.id, token="tok-held")]
    )
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await send(async_session, fanfare, musician)

    mock_fcm.assert_called_once()
    _token, sent_title, sent_body = mock_fcm.call_args.args[:3]
    assert sent_title == title
    assert body is None or sent_body == body


async def test_a_board_invitation_opens_the_invitation(async_session: AsyncSession):
    """A tap on a board invitation opens the invitation, where it is answered."""
    user = UserFactory(locale="en")
    fanfare = FanfareFactory(name="Brass")
    async_session.add_all([user, fanfare])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all(
        [musician, PushSubscriptionFactory(user_id=user.id, token="tok-board")]
    )
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as mock_fcm:
        mock_fcm.return_value = True
        await notify_board_invitation(async_session, musician.id, "Alice", fanfare.slug)

    data = mock_fcm.call_args.args[3]
    assert data == {
        "link": f"/fanfare/{fanfare.slug}/activity/invitation/{fanfare.slug}"
    }


@pytest.mark.parametrize("sender", ["event", "library"])
async def test_a_new_thing_spares_who_brought_it_back(async_session, sender):
    """Who created it and who brought it back both know of it."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    creator, restorer = uuid4(), uuid4()

    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as notify:
        if sender == "event":
            await notify_event_created(
                async_session,
                fanfare.id,
                uuid7(),
                _mention(Verbatim("Gig")),
                creator,
                also_knows=restorer,
            )
        else:
            await notify_library_change(
                async_session,
                PIECE_CREATED,
                fanfare.id,
                "partitions/zombie",
                "Zombie",
                creator,
                also_knows=restorer,
            )

    assert notify.await_args.kwargs["exclude_user_ids"] == {creator, restorer}


SUBJECT = UUID("01a27a40-0000-7000-8000-000000000001")


@pytest.mark.parametrize(
    ("send", "page"),
    [
        (
            lambda session, fanfare: notify_event_cancelled(
                session, SUBJECT, _mention(Verbatim("Gig")), fanfare.id, uuid7()
            ),
            f"events/{SUBJECT}",
        ),
        (
            lambda session, _fanfare: notify_event_confirmed(
                session, SUBJECT, _mention(Verbatim("Gig")), uuid7()
            ),
            f"events/{SUBJECT}",
        ),
        (
            lambda session, _fanfare: notify_board_attendance_set(
                session, uuid7(), SUBJECT, _mention(Verbatim("Gig")), uuid7()
            ),
            f"events/{SUBJECT}",
        ),
        (
            lambda session, fanfare: notify_expense_submitted(
                session, fanfare.id, ExpenseFactory(id=SUBJECT), uuid7()
            ),
            f"expenses/{SUBJECT}",
        ),
    ],
    ids=["event-cancelled", "event-confirmed", "attendance-set", "expense"],
)
async def test_a_tap_opens_the_page_of_the_change(
    async_session: AsyncSession, send, page
):
    """A notification about one thing opens its page."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as notify:
        await send(async_session, fanfare)

    assert notify.await_args.kwargs["page"] == page
