"""Redis-backed rate limiting and anti-abuse.

Mostly the OTP login flow, which it protects against: repeated code requests
for one identifier (bombing) via an exponential resend backoff, high volume
from one IP, brute-forcing the code at verification, and SMS pumping via a
per-region whitelist (resolved with phonenumbers) plus a mobile-only guard and
a global SMS circuit breaker. Distributed pumping (a botnet across many IPs and
numbers) is only bounded by the region whitelist and the global cap, not by
per-key limits. The personal data export borrows the same counters, and so do
identity changes: a code carries no scope, so one budget of guesses per
identifier covers whichever route the code is redeemed on. That budget is only
spent by a guess made while a code is actually in flight, and a new code resets
it, so it bounds an attacker without handing them a way to lock its owner out.

The channel guard (`check_sms_allowed`) is deliberately separate from the OTP
one: an authenticated board member inviting musicians sends SMS and mail too,
and that path used to reach the provider with no limit of any kind.
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import phonenumbers
from fastapi import status
from phonenumbers import PhoneNumberType
from redis.asyncio import Redis

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode

SendReason = Literal[
    "ok", "region_blocked", "not_mobile", "rate_limited", "global_cap", "sms_disabled"
]

_HOUR = 3600
_DAY = 86400


@dataclass
class SendCheck:
    """Outcome of a pre-send rate-limit check."""

    allowed: bool
    reason: SendReason
    retry_after: int | None = None


def _is_phone(identifier: str) -> bool:
    """Whether the identifier is a phone number rather than an email."""
    return "@" not in identifier


_MOBILE_TYPES = {PhoneNumberType.MOBILE, PhoneNumberType.FIXED_LINE_OR_MOBILE}


def classify_sms_number(identifier: str) -> SendReason:
    """Return 'ok' if the number may receive an SMS, else the blocking reason.

    Expects an already-validated E.164 number (see services.identifier): the
    region is self-contained so parsing never fails and shared calling codes
    (+1, +44) resolve to the right country.
    """
    parsed = phonenumbers.parse(identifier, None)
    region = phonenumbers.region_code_for_number(parsed)
    if region not in settings.sms_allowed_regions:
        return "region_blocked"

    if phonenumbers.number_type(parsed) not in _MOBILE_TYPES:
        return "not_mobile"

    return "ok"


def raise_if_phone_unusable(reason: SendReason) -> None:
    """Raise the 400 for a number that can never get an SMS from us."""
    if reason == "region_blocked":
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PHONE_NOT_SUPPORTED,
            detail="This phone number is not supported",
        )

    if reason == "not_mobile":
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PHONE_NOT_MOBILE,
            detail="Please use a mobile phone number",
        )


async def _incr(redis: Redis, key: str, ttl: int) -> int:
    """Increment a counter, setting its expiry on first use."""
    value = await redis.incr(key)
    if value == 1:
        await redis.expire(key, ttl)

    return value


async def _exceeded_ttl(redis: Redis, checks: list[tuple[str, int]]) -> int | None:
    """Return the largest remaining TTL among exceeded counters, or None."""
    ttls: list[int] = []
    for key, cap in checks:
        count = int(await redis.get(key) or 0)
        if count >= cap:
            ttl = await redis.ttl(key)
            ttls.append(ttl if ttl > 0 else 1)

    return max(ttls) if ttls else None


async def check_sms_allowed(redis: Redis, to: str) -> SendCheck:
    """Decide whether an SMS may be sent at all: kill-switch, number, global cap.

    Everything here is about the channel rather than about who asked, which is
    why `send_sms` runs it on every send instead of leaving it to each caller.
    """
    if not settings.sms_enabled:
        return SendCheck(allowed=False, reason="sms_disabled")

    reason = classify_sms_number(to)
    if reason != "ok":
        return SendCheck(allowed=False, reason=reason)

    global_ttl = await _exceeded_ttl(
        redis,
        [
            ("sms:g:h", settings.sms_global_max_per_hour),
            ("sms:g:d", settings.sms_global_max_per_day),
        ],
    )
    if global_ttl is not None:
        return SendCheck(allowed=False, reason="global_cap", retry_after=global_ttl)

    return SendCheck(allowed=True, reason="ok")


async def record_sms_send(redis: Redis) -> None:
    """Count one SMS against the global circuit breaker."""
    await _incr(redis, "sms:g:h", _HOUR)
    await _incr(redis, "sms:g:d", _DAY)


async def check_otp_send(redis: Redis, identifier: str, ip: str) -> SendCheck:
    """Decide whether an OTP send is allowed, without recording it.

    Runs the channel guard up front so a blocked send never reaches the point of
    creating a code, on top of `send_sms` enforcing it again at delivery.
    """
    is_phone = _is_phone(identifier)

    if is_phone:
        channel = await check_sms_allowed(redis, identifier)
        if not channel.allowed:
            return channel

    cooldown_ttl = await redis.ttl(f"otp:cooldown:{identifier}")
    if cooldown_ttl > 0:
        return SendCheck(allowed=False, reason="rate_limited", retry_after=cooldown_ttl)

    chan = "sms" if is_phone else "email"
    per_hour = (
        settings.otp_max_per_hour_sms if is_phone else settings.otp_max_per_hour_email
    )
    per_day = (
        settings.otp_max_per_day_sms if is_phone else settings.otp_max_per_day_email
    )
    limit_ttl = await _exceeded_ttl(
        redis,
        [
            (f"otp:c:{chan}:h:{identifier}", per_hour),
            (f"otp:c:{chan}:d:{identifier}", per_day),
            (f"otp:c:ip:h:{ip}", settings.otp_max_per_hour_ip),
        ],
    )
    if limit_ttl is not None:
        return SendCheck(allowed=False, reason="rate_limited", retry_after=limit_ttl)

    return SendCheck(allowed=True, reason="ok")


async def record_otp_send(redis: Redis, identifier: str, ip: str) -> int:
    """Record a send across all counters and return the cooldown now applied."""
    is_phone = _is_phone(identifier)
    chan = "sms" if is_phone else "email"

    # The global SMS counters are not here: `send_sms` owns them, so invitations
    # and any future sender count against the same bill.
    await _incr(redis, f"otp:c:{chan}:h:{identifier}", _HOUR)
    await _incr(redis, f"otp:c:{chan}:d:{identifier}", _DAY)
    await _incr(redis, f"otp:c:ip:h:{ip}", _HOUR)

    sends = await _incr(
        redis, f"otp:backoff:{identifier}", settings.otp_backoff_window_seconds
    )
    cooldown: int = min(
        settings.otp_resend_base_cooldown_seconds * (2 ** (sends - 1)),
        settings.otp_resend_max_cooldown_seconds,
    )
    # A new code is a new budget of guesses. Without this, attempts spent
    # against a code that is now dead kept denying the person the fresh one they
    # just asked for, which is what made the denial above worth sustaining.
    await redis.delete(f"otp:verify:{identifier}")

    await redis.set(f"otp:cooldown:{identifier}", "1", ex=cooldown)
    return cooldown


async def check_otp_verify(redis: Redis, identifier: str, ip: str) -> int | None:
    """Return a retry delay if too many verification attempts, else None.

    Two axes, because the budget of guesses at one person's code cannot be the
    only thing bounding the endpoint: the per-identifier counter is spent only
    on real guesses (see `record_otp_verify_failure`), so the per-IP one is what
    keeps everything else from being unlimited.
    """
    return await _exceeded_ttl(
        redis,
        [
            (f"otp:verify:{identifier}", settings.otp_verify_max_attempts),
            (f"otp:verify:ip:{ip}", settings.otp_verify_max_per_hour_ip),
        ],
    )


async def record_otp_verify_failure(
    redis: Redis, identifier: str, ip: str, *, code_pending: bool
) -> None:
    """Count a failed verification: always per IP, per identifier only when
    there was in fact a code to guess at.

    Charging the identifier unconditionally let an anonymous caller lock someone
    out of their own login: five requests naming a victim, no code needed, and
    the victim's real code was then refused. An attempt against an identifier
    with nothing in flight guesses at nothing, so it spends the budget of
    nobody; the IP axis is what stops it from being free.
    """
    await _incr(redis, f"otp:verify:ip:{ip}", _HOUR)
    if code_pending:
        await _incr(redis, f"otp:verify:{identifier}", settings.otp_ttl_minutes * 60)


async def check_export_quota(redis: Redis, user_id: UUID) -> int | None:
    """Count one data export and return a retry delay once the cap is passed.

    Counted before the work rather than after it, so a caller hammering the
    endpoint cannot make the server assemble the dataset over and over.
    """
    key = f"export:{user_id}"
    count = await _incr(redis, key, _DAY)
    if count <= settings.export_max_per_day:
        return None

    ttl = await redis.ttl(key)
    return ttl if ttl > 0 else 1


async def check_demo_build_quota(redis: Redis, user_id: UUID) -> int | None:
    """Count one build of a demo band and return a retry delay once the cap is
    passed. Opening it the first time, starting it over or opening it after
    leaving it all build one."""
    key = f"demo:build:{user_id}"
    count = await _incr(redis, key, _DAY)
    if count <= settings.demo_builds_max_per_day:
        return None

    ttl = await redis.ttl(key)
    return ttl if ttl > 0 else 1


async def check_invite_quota(
    redis: Redis, fanfare_id: UUID | None, identifier: str | None
) -> int | None:
    """Return a retry delay once a band, or one invitee, has had enough.

    Two axes because they answer different abuses: the band caps bound the mail
    and SMS an authenticated board member can pump out, and how many identifiers
    it can test; the per-identifier one bounds how often a given person can be
    notified whoever invites them. None leaves an axis out.
    """
    checks = []
    if fanfare_id is not None:
        checks += [
            (f"invite:f:h:{fanfare_id}", settings.invite_max_per_hour_fanfare),
            (f"invite:f:d:{fanfare_id}", settings.invite_max_per_day_fanfare),
        ]

    if identifier is not None:
        checks.append(
            (f"invite:t:d:{identifier}", settings.invite_max_per_day_identifier)
        )

    return await _exceeded_ttl(redis, checks)


async def record_invite(
    redis: Redis, fanfare_id: UUID | None, identifier: str | None
) -> None:
    """Count one invitation against the band and the invitee. None skips one."""
    if fanfare_id is not None:
        await _incr(redis, f"invite:f:h:{fanfare_id}", _HOUR)
        await _incr(redis, f"invite:f:d:{fanfare_id}", _DAY)

    if identifier is not None:
        await _incr(redis, f"invite:t:d:{identifier}", _DAY)


async def reset_otp_limits(redis: Redis, identifier: str) -> None:
    """Clear cooldown, backoff and verify counters after a successful login."""
    await redis.delete(
        f"otp:cooldown:{identifier}",
        f"otp:backoff:{identifier}",
        f"otp:verify:{identifier}",
    )
