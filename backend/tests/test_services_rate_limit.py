from uuid import uuid7

import fakeredis.aioredis
import pytest

from fanfaron.config import settings
from fanfaron.services.rate_limit import (
    check_export_quota,
    check_invite_quota,
    check_otp_send,
    check_otp_verify,
    check_sms_allowed,
    classify_sms_number,
    record_invite,
    record_otp_send,
    record_otp_verify_failure,
    record_sms_send,
    reset_otp_limits,
)

IP = "1.2.3.4"


@pytest.fixture
async def redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


def test_classify_sms_number():
    """Only French mobile numbers may receive an SMS by default."""
    # FR mobile is allowed by default; a foreign mobile and a landline are not.
    assert classify_sms_number("+33612345678") == "ok"
    assert classify_sms_number("+32470123456") == "region_blocked"
    assert classify_sms_number("+33123456789") == "not_mobile"


@pytest.mark.asyncio
async def test_check_send_ok_email(redis):
    """A first code to an e-mail address is allowed."""
    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.allowed is True
    assert check.reason == "ok"


@pytest.mark.asyncio
async def test_check_send_ok_phone(redis):
    """A first code to a French mobile number is allowed."""
    check = await check_otp_send(redis, "+33612345678", IP)
    assert check.allowed is True


@pytest.mark.asyncio
async def test_check_send_region_blocked(redis):
    """A code to a mobile outside the allowed regions is refused, with no retry time."""
    check = await check_otp_send(redis, "+32470123456", IP)
    assert check.allowed is False
    assert check.reason == "region_blocked"
    assert check.retry_after is None


@pytest.mark.asyncio
async def test_check_send_not_mobile(redis):
    """A code to a landline is refused."""
    check = await check_otp_send(redis, "+33123456789", IP)
    assert check.allowed is False
    assert check.reason == "not_mobile"


@pytest.mark.asyncio
async def test_check_send_sms_disabled_blocks_phone(redis, monkeypatch):
    """The SMS kill-switch blocks phone sends but leaves email untouched."""
    monkeypatch.setattr(settings, "sms_enabled", False)

    phone = await check_otp_send(redis, "+33612345678", IP)
    assert phone.allowed is False
    assert phone.reason == "sms_disabled"

    email = await check_otp_send(redis, "user@example.com", IP)
    assert email.allowed is True


@pytest.mark.asyncio
async def test_cooldown_blocks_second_send(redis):
    """A second code right after the first waits for the cooldown."""
    cooldown = await record_otp_send(redis, "user@example.com", IP)
    assert cooldown == settings.otp_resend_base_cooldown_seconds

    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.allowed is False
    assert check.reason == "rate_limited"
    assert check.retry_after == cooldown


@pytest.mark.asyncio
async def test_identifier_hourly_cap(redis):
    """An address at its hourly cap is refused, with a retry time."""
    await redis.set(
        "otp:c:email:h:user@example.com", settings.otp_max_per_hour_email, ex=3600
    )
    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.reason == "rate_limited"
    assert check.retry_after is not None and check.retry_after > 0


@pytest.mark.asyncio
async def test_identifier_daily_cap(redis):
    """An address at its daily cap is refused."""
    await redis.set(
        "otp:c:email:d:user@example.com", settings.otp_max_per_day_email, ex=86400
    )
    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.reason == "rate_limited"


@pytest.mark.asyncio
async def test_ip_hourly_cap(redis):
    """An IP address at its hourly cap is refused."""
    await redis.set(f"otp:c:ip:h:{IP}", settings.otp_max_per_hour_ip, ex=3600)
    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.reason == "rate_limited"


@pytest.mark.asyncio
async def test_global_sms_hourly_cap(redis):
    """Once the hourly SMS cap of the whole app is reached, codes by SMS are refused."""
    await redis.set("sms:g:h", settings.sms_global_max_per_hour, ex=3600)
    check = await check_otp_send(redis, "+33612345678", IP)
    assert check.allowed is False
    assert check.reason == "global_cap"


@pytest.mark.asyncio
async def test_global_sms_daily_cap(redis):
    """Once the daily SMS cap of the whole app is reached, codes by SMS are refused."""
    await redis.set("sms:g:d", settings.sms_global_max_per_day, ex=86400)
    check = await check_otp_send(redis, "+33612345678", IP)
    assert check.reason == "global_cap"


@pytest.mark.asyncio
async def test_exceeded_counter_without_ttl_falls_back(redis):
    """A counter over its cap with no expiry asks to retry in one second."""
    # A counter over its cap but with no expiry yields a minimal retry hint.
    await redis.set("otp:c:email:h:user@example.com", settings.otp_max_per_hour_email)
    check = await check_otp_send(redis, "user@example.com", IP)
    assert check.retry_after == 1


@pytest.mark.asyncio
async def test_record_backoff_is_exponential(redis):
    """Each new code doubles the cooldown before the next one."""
    first = await record_otp_send(redis, "user@example.com", IP)
    second = await record_otp_send(redis, "user@example.com", IP)
    assert first == settings.otp_resend_base_cooldown_seconds
    assert second == settings.otp_resend_base_cooldown_seconds * 2


@pytest.mark.asyncio
async def test_record_backoff_capped(redis, monkeypatch):
    """The cooldown between codes never goes past its maximum."""
    monkeypatch.setattr(settings, "otp_resend_base_cooldown_seconds", 30)
    monkeypatch.setattr(settings, "otp_resend_max_cooldown_seconds", 50)
    await record_otp_send(redis, "user@example.com", IP)
    capped = await record_otp_send(redis, "user@example.com", IP)
    assert capped == 50


@pytest.mark.asyncio
async def test_record_email_does_not_touch_global_sms(redis):
    """A code sent by e-mail does not count against the global SMS cap."""
    await record_otp_send(redis, "user@example.com", IP)
    assert await redis.get("sms:g:h") is None
    assert await redis.get("sms:g:d") is None


@pytest.mark.asyncio
async def test_record_otp_send_leaves_the_global_counters_to_send_sms(redis):
    """Counting an SMS twice would halve the cap; `send_sms` is the one that counts."""
    await record_otp_send(redis, "+33612345678", IP)
    assert await redis.get("sms:g:h") is None
    assert await redis.get("otp:c:sms:h:+33612345678") is not None


@pytest.mark.asyncio
async def test_record_sms_send_counts_against_the_global_cap(redis):
    """Each SMS sent counts once against the hourly and daily global caps."""
    await record_sms_send(redis)
    assert await redis.get("sms:g:h") == b"1"
    assert await redis.get("sms:g:d") == b"1"


@pytest.mark.asyncio
async def test_check_sms_allowed_covers_the_channel_only(redis, monkeypatch):
    """No identifier and no IP: this guard answers "may an SMS go out at all"."""
    assert (await check_sms_allowed(redis, "+33612345678")).allowed is True

    monkeypatch.setattr(settings, "sms_enabled", False)
    assert (await check_sms_allowed(redis, "+33612345678")).reason == "sms_disabled"


@pytest.mark.asyncio
async def test_invite_quota_bounds_the_band(redis):
    """A band has an hourly invitation cap that does not affect other bands."""
    fanfare_id = uuid7()
    # A different invitee each time, or the per-identifier cap fires first.
    for i in range(settings.invite_max_per_hour_fanfare):
        assert await check_invite_quota(redis, fanfare_id, f"{i}@example.org") is None
        await record_invite(redis, fanfare_id, f"{i}@example.org")

    assert await check_invite_quota(redis, fanfare_id, "new@example.org") is not None
    assert await check_invite_quota(redis, uuid7(), "new@example.org") is None


@pytest.mark.asyncio
async def test_invite_quota_bounds_one_invitee_across_bands(redis):
    """Cancelling deletes the invitation, so nothing else stops a repeat send."""
    for _ in range(settings.invite_max_per_day_identifier):
        await record_invite(redis, uuid7(), "victim@example.org")

    assert await check_invite_quota(redis, uuid7(), "victim@example.org") is not None


@pytest.mark.asyncio
async def test_invite_quota_daily_band_cap(redis):
    """A band at its daily invitation cap must wait until the counter expires."""
    fanfare_id = uuid7()
    await redis.set(
        f"invite:f:d:{fanfare_id}", settings.invite_max_per_day_fanfare, ex=86400
    )
    assert await check_invite_quota(redis, fanfare_id, "a@example.org") == 86400


@pytest.mark.asyncio
async def test_invite_quota_can_leave_the_band_out(redis):
    """A bulk inviter is held only by the per-invitee cap."""
    fanfare_id = uuid7()
    await redis.set(f"invite:f:h:{fanfare_id}", settings.invite_max_per_hour_fanfare)
    await record_invite(redis, None, "a@example.org")

    assert await check_invite_quota(redis, None, "a@example.org") is None
    assert await redis.get("invite:t:d:a@example.org") == b"1"


@pytest.mark.asyncio
async def test_invite_quota_can_leave_the_invitee_out(redis):
    """A silent invitation counts against the band only."""
    for _ in range(settings.invite_max_per_day_identifier):
        await record_invite(redis, uuid7(), "victim@example.org")

    fanfare_id = uuid7()
    await record_invite(redis, fanfare_id, None)

    assert await check_invite_quota(redis, fanfare_id, None) is None
    assert await redis.get(f"invite:f:h:{fanfare_id}") == b"1"


@pytest.mark.asyncio
async def test_check_verify_under_limit(redis):
    """A first attempt at a code is allowed."""
    assert await check_otp_verify(redis, "user@example.com", IP) is None


@pytest.mark.asyncio
async def test_check_verify_over_limit(redis):
    """Too many wrong codes for an address block further attempts for a while."""
    await redis.set(
        "otp:verify:user@example.com", settings.otp_verify_max_attempts, ex=300
    )
    retry = await check_otp_verify(redis, "user@example.com", IP)
    assert retry is not None and retry > 0


@pytest.mark.asyncio
async def test_check_verify_over_limit_without_ttl(redis):
    """A blocked address whose counter has no expiry may retry in one second."""
    await redis.set("otp:verify:user@example.com", settings.otp_verify_max_attempts)
    assert await check_otp_verify(redis, "user@example.com", IP) == 1


@pytest.mark.asyncio
async def test_check_verify_blocks_a_source_across_identifiers(redis):
    """The per-IP axis catches what the per-identifier budget ignores."""
    for n in range(settings.otp_verify_max_per_hour_ip):
        assert await check_otp_verify(redis, f"target{n}@example.com", IP) is None
        await record_otp_verify_failure(
            redis, f"target{n}@example.com", IP, code_pending=False
        )

    retry = await check_otp_verify(redis, "fresh@example.com", IP)
    assert retry is not None and retry > 0
    assert await check_otp_verify(redis, "fresh@example.com", "9.9.9.9") is None


@pytest.mark.asyncio
async def test_check_verify_over_ip_limit_without_ttl(redis):
    """A blocked IP address whose counter has no expiry may retry in one second."""
    await redis.set(f"otp:verify:ip:{IP}", settings.otp_verify_max_per_hour_ip)
    assert await check_otp_verify(redis, "user@example.com", IP) == 1


@pytest.mark.asyncio
async def test_export_quota_allows_up_to_the_daily_cap(redis):
    """A user can export their data a set number of times a day, then must wait."""
    user_id = uuid7()
    for _ in range(settings.export_max_per_day):
        assert await check_export_quota(redis, user_id) is None

    retry = await check_export_quota(redis, user_id)
    assert retry is not None and retry > 0


@pytest.mark.asyncio
async def test_export_quota_over_limit_without_ttl(redis):
    """A user at the export cap, with no counter expiry, may retry in one second."""
    user_id = uuid7()
    await redis.set(f"export:{user_id}", settings.export_max_per_day)
    assert await check_export_quota(redis, user_id) == 1


@pytest.mark.asyncio
async def test_export_quota_counts_each_user_separately(redis):
    """One user reaching the export cap does not block another."""
    first, second = uuid7(), uuid7()
    for _ in range(settings.export_max_per_day + 1):
        await check_export_quota(redis, first)

    assert await check_export_quota(redis, second) is None


@pytest.mark.asyncio
async def test_record_verify_failure_increments(redis):
    """A wrong code counts against both the address and the IP address."""
    await record_otp_verify_failure(redis, "user@example.com", IP, code_pending=True)
    assert int(await redis.get("otp:verify:user@example.com")) == 1
    assert int(await redis.get(f"otp:verify:ip:{IP}")) == 1


@pytest.mark.asyncio
async def test_record_verify_failure_spares_an_identifier_with_no_code_in_flight(redis):
    """A guess at nothing spends the caller's budget, never the identifier's."""
    await record_otp_verify_failure(redis, "victim@example.com", IP, code_pending=False)
    assert await redis.get("otp:verify:victim@example.com") is None
    assert int(await redis.get(f"otp:verify:ip:{IP}")) == 1


@pytest.mark.asyncio
async def test_a_new_code_restores_the_budget_of_guesses(redis):
    """Attempts burnt against a dead code must not follow the person to the next."""
    for _ in range(settings.otp_verify_max_attempts):
        await record_otp_verify_failure(
            redis, "user@example.com", IP, code_pending=True
        )

    assert await check_otp_verify(redis, "user@example.com", IP) is not None

    await record_otp_send(redis, "user@example.com", IP)

    assert await check_otp_verify(redis, "user@example.com", IP) is None


@pytest.mark.asyncio
async def test_reset_clears_all_counters(redis):
    """A reset clears the cooldown, backoff and failed attempts of an address."""
    await record_otp_send(redis, "user@example.com", IP)
    await record_otp_verify_failure(redis, "user@example.com", IP, code_pending=True)
    await reset_otp_limits(redis, "user@example.com")
    assert await redis.get("otp:cooldown:user@example.com") is None
    assert await redis.get("otp:backoff:user@example.com") is None
    assert await redis.get("otp:verify:user@example.com") is None
