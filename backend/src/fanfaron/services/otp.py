import secrets
from datetime import UTC, datetime, timedelta

from redis.asyncio import Redis
from sqlalchemy import delete, inspect
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.models import OTPCode, OTPPurpose
from fanfaron.services.email import send_otp_email
from fanfaron.services.sms import send_otp_sms


def generate_otp_code() -> str:
    """Generate a random OTP code."""
    return "".join(secrets.choice("0123456789") for _ in range(settings.otp_length))


async def purge_expired_otps(session: AsyncSession) -> None:
    """Delete OTP codes whose expiry has passed (caller commits)."""
    await session.execute(
        delete(OTPCode).where(col(OTPCode.expires_at) < datetime.now(UTC))
    )


async def create_otp(
    session: AsyncSession,
    identifier: str,
    purpose: OTPPurpose,
) -> OTPCode:
    """Create a new OTP code, invalidating any previous one of the same purpose.

    Scoped to the purpose so that asking for one code never silently kills a
    code the person is in the middle of typing for the other flow.
    """
    await session.execute(
        delete(OTPCode).where(
            col(OTPCode.identifier) == identifier,
            col(OTPCode.purpose) == purpose,
        )
    )

    code = generate_otp_code()
    expires_at = datetime.now(UTC) + timedelta(minutes=settings.otp_ttl_minutes)

    otp = OTPCode(
        identifier=identifier,
        code=code,
        purpose=purpose,
        expires_at=expires_at,
    )
    session.add(otp)
    await session.commit()
    await session.refresh(otp)
    return otp


async def send_otp(otp: OTPCode, redis: Redis, locale: str = "en") -> tuple[bool, str]:
    """Send OTP via email or SMS based on identifier format, localized."""
    identifier = otp.identifier

    if "@" in identifier:
        success = await send_otp_email(identifier, otp.code, "Fanfaron", locale)
        return success, "email"

    success = await send_otp_sms(identifier, otp.code, redis, locale)
    return success, "phone"


async def find_valid_otp(
    session: AsyncSession,
    identifier: str,
    code: str,
    purpose: OTPPurpose,
) -> OTPCode | None:
    """Find a valid OTP for that purpose without consuming it. In debug,
    "000000" stands for any code, whatever the purpose: login, or adding an
    address or a phone number."""
    if settings.debug and code == "000000":
        return OTPCode(
            identifier=identifier,
            code=code,
            purpose=purpose,
            expires_at=datetime.now(UTC),
        )

    stmt = (
        select(OTPCode)
        .where(OTPCode.identifier == identifier)
        .where(OTPCode.code == code)
        .where(OTPCode.purpose == purpose)
        .where(OTPCode.expires_at > datetime.now(UTC))
    )

    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def has_pending_otp(session: AsyncSession, identifier: str) -> bool:
    """Whether an unexpired code exists for that identifier, whatever its purpose.

    Purpose-agnostic because the verification budget is shared across the login
    and identity flows: what makes a failed attempt worth counting is that
    something was guessable, not which route it was guessed on.
    """
    stmt = (
        select(OTPCode.id)
        .where(OTPCode.identifier == identifier)
        .where(col(OTPCode.expires_at) > datetime.now(UTC))
        .limit(1)
    )
    result = await session.execute(stmt)
    return result.first() is not None


async def consume_otp(session: AsyncSession, otp: OTPCode) -> None:
    """Delete an OTP code after successful verification. The debug code is in
    no table: there is nothing to delete."""
    if inspect(otp).transient:
        return

    await session.delete(otp)
    await session.commit()


async def verify_otp(
    session: AsyncSession,
    identifier: str,
    code: str,
    purpose: OTPPurpose,
) -> OTPCode | None:
    """Verify an OTP code, consume it, and return it if valid."""
    otp = await find_valid_otp(session, identifier, code, purpose)
    if otp:
        await consume_otp(session, otp)

    return otp
