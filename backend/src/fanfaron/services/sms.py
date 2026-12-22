import hashlib
import json
import logging
import time
import unicodedata

import httpx2
from redis.asyncio import Redis

from fanfaron.config import settings
from fanfaron.i18n import Msg
from fanfaron.services.rate_limit import check_sms_allowed, record_sms_send

logger = logging.getLogger(__name__)

_SMS_TIMEOUT = 10.0

# The GSM 7-bit alphabet and its extension table (3GPP TS 23.038 §6.2.1). A
# message written in it holds 160 characters a segment. A single other
# character sends the whole message as UCS-2, 70 characters a segment.
_GSM7 = frozenset(
    "@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?"
    "¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà"
    "^{}\\[~]|€\f"
)
_GSM7_LOOKALIKES = str.maketrans(
    {
        "\u00a0": " ",
        "\u202f": " ",
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "«": '"',
        "»": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "œ": "oe",
        "Œ": "OE",
    }
)


def _closest_gsm7(char: str) -> str:
    """The character, or the same letter without its accent if only that one
    is in the GSM alphabet."""
    if char in _GSM7:
        return char

    bare = "".join(
        c for c in unicodedata.normalize("NFD", char) if not unicodedata.combining(c)
    )
    return bare if bare and all(c in _GSM7 for c in bare) else char


def gsm7(message: str) -> str:
    """The message in the GSM 7-bit alphabet as far as it goes: ã becomes a,
    ’ becomes ', « becomes ". What has no close character, such as an emoji,
    stays."""
    for space in ("\u00a0", "\u202f"):
        message = message.replace(f"«{space}", "«").replace(f"{space}»", "»")

    return "".join(_closest_gsm7(c) for c in message.translate(_GSM7_LOOKALIKES))


def _sign_headers(method: str, url: str, body: str, timestamp: str) -> dict[str, str]:
    """Build the signed OVHcloud API headers for a request."""
    to_sign = "+".join(
        [
            settings.ovh_application_secret,
            settings.ovh_consumer_key,
            method,
            url,
            body,
            timestamp,
        ]
    )
    signature = "$1$" + hashlib.sha1(to_sign.encode()).hexdigest()
    return {
        "X-Ovh-Application": settings.ovh_application_key,
        "X-Ovh-Consumer": settings.ovh_consumer_key,
        "X-Ovh-Timestamp": timestamp,
        "X-Ovh-Signature": signature,
        "Content-Type": "application/json",
    }


async def _send_via_ovh(to: str, message: str) -> bool:
    """POST an SMS job to the OVHcloud API; True if OVH accepted the number."""
    url = f"{settings.ovh_sms_endpoint}/sms/{settings.ovh_sms_service_name}/jobs"
    # noStopClause: service SMS only, so drop the marketing "STOP" mention.
    body = json.dumps(
        {
            "message": message,
            "sender": settings.sms_sender,
            "receivers": [to],
            "noStopClause": True,
            "charset": "UTF-8",
        }
    )
    timestamp = str(int(time.time()))
    headers = _sign_headers("POST", url, body, timestamp)

    async with httpx2.AsyncClient(timeout=_SMS_TIMEOUT) as client:
        response = await client.post(url, headers=headers, content=body)

    if response.status_code >= 400:
        logger.error(
            "OVH SMS API error %s for %s: %s", response.status_code, to, response.text
        )
        return False

    return bool(response.json().get("validReceivers"))


async def send_sms(to: str, message: str, redis: Redis) -> bool:
    """Send an SMS via the OVHcloud API (mocked in debug only).

    The kill-switch, the region and mobile filters and the global cap are checked
    here rather than by each caller: they are properties of the channel, and the
    invitation path used to reach the provider without meeting a single one.
    Expects an E.164 number — every caller normalizes (see services.identifier).
    """
    check = await check_sms_allowed(redis, to)
    if not check.allowed:
        logger.warning("SMS to %s refused: %s", to, check.reason)
        return False

    # Short of a letter with an accent, a message costs three times more.
    message = gsm7(message)

    # Counted before delivery, like the OTP counters: a caller hammering a
    # provider that times out must not get an unbounded budget out of it.
    await record_sms_send(redis)

    # Same reasoning as send_email: mocking on a missing application key turned a
    # vault that lost its credentials into an API that reports success for an SMS
    # nobody sent. `sms_enabled` is the deliberate switch, and site.yml refuses to
    # set it without the credentials.
    if settings.debug:
        logger.info("[MOCK SMS] To %s: %s", to, message)
        return True

    try:
        return await _send_via_ovh(to, message)
    except Exception:
        logger.exception("Failed to send SMS to %s", to)
        return False


# TRANSLATORS: a text message. Use only letters of the GSM 7-bit alphabet
# (no á, í, ó, ú, ã, õ, ê, ç…): a single other letter halves its length and
# doubles its cost.
_OTP_SMS = Msg("{host} - Code: {code} (valid {minutes} min)")

# Android's SMS Retriever reads a message only if it starts with this prefix,
# carries the app hash and fits in 140 bytes. Miss any of the three and it
# ignores the message without a word.
_RETRIEVER_PREFIX = "<#> "


def _otp_message(locale: str, code: str) -> str:
    """Format an OTP message that browsers and the Android app can fill in."""
    host = settings.app_host
    text = _OTP_SMS.render(
        locale, host=host, code=code, minutes=settings.otp_ttl_minutes
    )
    # Per the origin-bound one-time codes spec (§3.2), browsers read the site and
    # the code from the last line. They offer the code on that site only.
    last_line = f"@{host} #{code}"
    if not settings.sms_app_hash:
        return f"{text}\n\n{last_line}"

    # The spec ignores text after the code. Older SMS Retriever versions want the
    # hash at the very end, so it goes there.
    return f"{_RETRIEVER_PREFIX}{text}\n\n{last_line} {settings.sms_app_hash}"


async def send_otp_sms(to: str, code: str, redis: Redis, locale: str = "en") -> bool:
    """Send OTP code via SMS, localized to the given locale."""
    return await send_sms(to, _otp_message(locale, code), redis)
