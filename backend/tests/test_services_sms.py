import json
from datetime import date
from unittest.mock import AsyncMock, MagicMock, patch

import fakeredis.aioredis
import pytest

from fanfaron.config import settings
from fanfaron.formatting import Day
from fanfaron.i18n import SUPPORTED_LOCALES
from fanfaron.services.billing_notices import _SMS_FAILED
from fanfaron.services.cover_reminders import _SMS_ENDING, _SMS_READ_ONLY
from fanfaron.services.invitations import _BOARD_SMS, _SMS
from fanfaron.services.sms import _GSM7, _OTP_SMS, gsm7, send_otp_sms, send_sms


@pytest.fixture
async def redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


def _mock_ovh_client(response=None, post_side_effect=None):
    """Build a mocked httpx2.AsyncClient async context manager and its client."""
    client = AsyncMock()
    if post_side_effect is not None:
        client.post.side_effect = post_side_effect
    else:
        client.post.return_value = response

    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=client)
    cm.__aexit__ = AsyncMock(return_value=False)
    return cm, client


def _ovh_settings(mock_settings):
    """Configure a mocked settings object with valid OVH credentials."""
    mock_settings.debug = False
    mock_settings.ovh_application_key = "AK"
    mock_settings.ovh_application_secret = "AS"
    mock_settings.ovh_consumer_key = "CK"
    mock_settings.ovh_sms_endpoint = "https://eu.api.ovh.com/1.0"
    mock_settings.ovh_sms_service_name = "sms-ff-1"
    mock_settings.sms_sender = "FanfaronApp"


@pytest.mark.asyncio
async def test_send_sms_debug_mode(redis):
    """In debug, sending an SMS reports success without calling OVH."""
    with patch("fanfaron.services.sms.settings") as mock_settings:
        mock_settings.debug = True
        mock_settings.ovh_application_key = "AK"

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is True


@pytest.mark.asyncio
async def test_send_sms_unconfigured_still_calls_ovh(redis):
    """Missing credentials are not a mock: OVH rejects the call and we report it."""
    response = MagicMock()
    response.status_code = 401
    response.text = "This application key is invalid"
    cm, client = _mock_ovh_client(response=response)

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)
        mock_settings.ovh_application_key = ""

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False
    client.post.assert_awaited_once()


@pytest.mark.asyncio
async def test_send_sms_ovh_success(redis):
    """An SMS sent through OVH goes out as a signed job without a STOP clause."""
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {
        "validReceivers": ["+33612345678"],
        "invalidReceivers": [],
        "ids": [42],
    }
    cm, client = _mock_ovh_client(response=response)

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is True
    client.post.assert_awaited_once()
    call = client.post.await_args
    assert "sms-ff-1/jobs" in call.args[0]
    payload = json.loads(call.kwargs["content"])
    assert payload["noStopClause"] is True
    assert payload["sender"] == "FanfaronApp"
    assert payload["receivers"] == ["+33612345678"]
    assert payload["message"] == "Test message"
    headers = call.kwargs["headers"]
    assert headers["X-Ovh-Application"] == "AK"
    assert headers["X-Ovh-Consumer"] == "CK"
    assert headers["X-Ovh-Signature"].startswith("$1$")
    assert headers["X-Ovh-Timestamp"]


@pytest.mark.asyncio
async def test_send_sms_replaces_no_break_spaces(redis):
    """A date written with a no-break space would turn the SMS into UCS-2."""
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"validReceivers": ["+33612345678"], "ids": [42]}
    cm, client = _mock_ovh_client(response=response)

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)
        await send_sms("+33612345678", "le 1er\u00a0juin\u202f!", redis)

    payload = json.loads(client.post.await_args.kwargs["content"])
    assert payload["message"] == "le 1er juin !"


@pytest.mark.asyncio
async def test_send_sms_ovh_no_valid_receivers(redis):
    """OVH accepted the request but rejected the number: not a success."""
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {"validReceivers": [], "invalidReceivers": ["+33..."]}
    cm, _ = _mock_ovh_client(response=response)

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False


@pytest.mark.asyncio
async def test_send_sms_ovh_http_error(redis):
    """An HTTP error from OVH makes the send report failure."""
    response = MagicMock()
    response.status_code = 403
    response.text = "Forbidden"
    cm, _ = _mock_ovh_client(response=response)

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False


@pytest.mark.asyncio
async def test_send_sms_ovh_exception(redis):
    """A network error makes the send report failure instead of raising."""
    cm, _ = _mock_ovh_client(post_side_effect=Exception("network error"))

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)

        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False


@pytest.mark.asyncio
async def test_send_sms_refuses_when_the_kill_switch_is_off(redis, monkeypatch):
    """The guard lives here, so no caller can reach the provider without it."""
    monkeypatch.setattr(settings, "sms_enabled", False)
    cm, client = _mock_ovh_client(response=MagicMock(status_code=200))

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)
        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False
    client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_sms_refuses_a_number_outside_the_allowed_regions(redis):
    """A number outside the allowed regions is refused before OVH is called."""
    cm, client = _mock_ovh_client(response=MagicMock(status_code=200))

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)
        result = await send_sms("+32470123456", "Test message", redis)

    assert result is False
    client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_sms_refuses_once_the_global_cap_is_reached(redis):
    """Once the hourly global cap is reached, no SMS goes to OVH."""
    await redis.set("sms:g:h", settings.sms_global_max_per_hour, ex=3600)
    cm, client = _mock_ovh_client(response=MagicMock(status_code=200))

    with (
        patch("fanfaron.services.sms.settings") as mock_settings,
        patch("fanfaron.services.sms.httpx2.AsyncClient", return_value=cm),
    ):
        _ovh_settings(mock_settings)
        result = await send_sms("+33612345678", "Test message", redis)

    assert result is False
    client.post.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_sms_counts_against_the_global_cap(redis):
    """Including in debug: mocking simulates delivery, never the policy."""
    with patch("fanfaron.services.sms.settings") as mock_settings:
        mock_settings.debug = True
        await send_sms("+33612345678", "Test message", redis)

    assert await redis.get("sms:g:h") == b"1"


async def _sent_otp(
    redis, app_hash: str = "", locale: str = "en", host: str = "fanfaron.app"
) -> str:
    """Send a login code with the given app hash and return the message text."""
    with (
        patch("fanfaron.services.sms.send_sms") as mock_send,
        patch("fanfaron.services.sms.settings") as mock_settings,
    ):
        mock_send.return_value = True
        mock_settings.app_host = host
        mock_settings.otp_ttl_minutes = 5
        mock_settings.sms_app_hash = app_hash

        assert await send_otp_sms("+33612345678", "123456", redis, locale) is True

    assert mock_send.call_args[0][0] == "+33612345678"
    return mock_send.call_args[0][1]


@pytest.mark.asyncio
async def test_send_otp_sms_names_the_site(redis):
    """The message says which site the code is for."""
    message = await _sent_otp(redis)

    assert message.startswith("fanfaron.app - Code: 123456 (valid 5 min)")


@pytest.mark.asyncio
async def test_send_otp_sms_ends_with_an_origin_bound_line(redis):
    """Browsers offer the code on fanfaron.app only, from the last line."""
    message = await _sent_otp(redis)

    assert message.splitlines()[-1] == "@fanfaron.app #123456"


@pytest.mark.asyncio
async def test_send_otp_sms_with_app_hash(redis):
    """The Android app reads the message, and browsers still do too."""
    message = await _sent_otp(redis, app_hash="FA+9qCX9VSu")

    # What SMS Retriever checks before it reads a message.
    assert message.startswith("<#> fanfaron.app - Code: 123456")
    assert message.endswith("FA+9qCX9VSu")
    assert len(message.encode()) <= 140
    # The hash comes after the code on the last line, where browsers ignore it.
    assert message.splitlines()[-1] == "@fanfaron.app #123456 FA+9qCX9VSu"


@pytest.mark.asyncio
async def test_send_otp_sms_localized_fr(redis):
    """The SMS body is localized to the requested locale."""
    message = await _sent_otp(redis, locale="fr")

    assert message.startswith("fanfaron.app - Code : 123456 (valide 5 min)")


@pytest.mark.asyncio
async def test_send_otp_sms_fits_sms_retriever_on_staging(redis):
    """The longest message we send still fits the 140 bytes SMS Retriever reads."""
    message = await _sent_otp(
        redis, app_hash="FA+9qCX9VSu", locale="fr", host="dev.fanfaron.app"
    )

    assert len(message.encode()) <= 140


def test_gsm7_drops_the_accents_the_alphabet_lacks():
    """A letter outside the GSM alphabet loses its accent, one inside keeps it."""
    assert gsm7("Ação não é Über façade") == "Acao nao é Über facade"


def test_gsm7_writes_typography_with_plain_signs():
    """Curly quotes, French quotes, dashes and the ellipsis have plain twins."""
    text = "l\u2019abonnement «\u00a0Brass\u00a0» \u2014 cœur\u2026"
    assert gsm7(text) == 'l\'abonnement "Brass" - coeur...'


def test_gsm7_keeps_what_has_no_twin():
    """An emoji has no GSM equivalent: it stays, and the SMS goes as UCS-2."""
    assert gsm7("Brass 🎺") == "Brass 🎺"


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
@pytest.mark.parametrize(
    ("text", "values"),
    [
        (_OTP_SMS, {"host": "fanfaron.app", "code": "123456", "minutes": 10}),
        (_SMS, {"band": "Brass", "url": "https://fanfaron.app"}),
        (_BOARD_SMS, {"band": "Brass", "url": "https://fanfaron.app"}),
        (_SMS_READ_ONLY, {"band": "Brass", "url": "https://fanfaron.app"}),
        (
            _SMS_ENDING,
            {
                "band": "Brass",
                "date": Day(date(2027, 8, 1), weekday=False, year=True),
                "url": "https://fanfaron.app",
            },
        ),
        (
            _SMS_FAILED,
            {
                "band": "Brass",
                "date": Day(date(2027, 8, 1), weekday=False, year=True),
                "url": "https://fanfaron.app",
            },
        ),
    ],
)
def test_every_text_message_fits_the_gsm_alphabet(locale, text, values):
    """Every SMS the app sends, in every language, goes at the GSM price."""
    assert set(gsm7(text.render(locale, **values))) <= _GSM7
