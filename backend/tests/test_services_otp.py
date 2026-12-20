from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import OTPCode, OTPPurpose
from fanfaron.services.otp import (
    create_otp,
    generate_otp_code,
    send_otp,
    verify_otp,
)
from tests.factories import OTPCodeFactory


@pytest.fixture
async def redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


def test_generate_otp_code_format():
    """A login code is six digits."""
    code = generate_otp_code()
    assert len(code) == 6
    assert code.isdigit()


def test_generate_otp_code_unique():
    """New login codes rarely repeat."""
    codes = [generate_otp_code() for _ in range(100)]
    assert len(set(codes)) > 90  # Allow some collisions but most should be unique


@pytest.mark.asyncio
async def test_create_otp(async_session: AsyncSession):
    """A new login code is stored for the identifier, with an expiry."""
    otp = await create_otp(
        session=async_session,
        identifier="test@example.com",
        purpose=OTPPurpose.LOGIN,
    )

    assert otp.id is not None
    assert otp.identifier == "test@example.com"
    assert len(otp.code) == 6
    assert otp.expires_at is not None
    assert otp.purpose == OTPPurpose.LOGIN


@pytest.mark.asyncio
async def test_create_otp_invalidates_previous(async_session: AsyncSession):
    """A new code for the same identifier and purpose replaces the previous one."""
    first = await create_otp(
        session=async_session,
        identifier="test@example.com",
        purpose=OTPPurpose.LOGIN,
    )
    second = await create_otp(
        session=async_session,
        identifier="test@example.com",
        purpose=OTPPurpose.LOGIN,
    )

    result = await async_session.execute(
        select(OTPCode).where(OTPCode.identifier == "test@example.com")
    )
    codes = result.scalars().all()
    assert len(codes) == 1
    assert codes[0].id == second.id
    assert first.id != second.id


@pytest.mark.asyncio
async def test_create_otp_spares_the_other_purpose(async_session: AsyncSession):
    """Asking for one code never kills the one being typed for the other flow."""
    login = await create_otp(
        session=async_session,
        identifier="test@example.com",
        purpose=OTPPurpose.LOGIN,
    )
    identity = await create_otp(
        session=async_session,
        identifier="test@example.com",
        purpose=OTPPurpose.IDENTITY,
    )

    result = await async_session.execute(
        select(OTPCode).where(OTPCode.identifier == "test@example.com")
    )
    assert {code.id for code in result.scalars().all()} == {login.id, identity.id}


@pytest.mark.asyncio
async def test_verify_otp_refuses_another_purpose(async_session: AsyncSession):
    """A code stands for what it was minted for, and for nothing else."""
    otp = OTPCodeFactory(
        identifier="test@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    result = await verify_otp(
        session=async_session,
        identifier="test@example.com",
        code="123456",
        purpose=OTPPurpose.LOGIN,
    )

    assert result is None


@pytest.mark.asyncio
async def test_send_otp_email(redis):
    """A code for an e-mail address goes out by e-mail, in English by default."""
    otp = OTPCodeFactory(identifier="test@example.com", code="123456")

    with patch(
        "fanfaron.services.otp.send_otp_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        success, sent_to = await send_otp(otp, redis)

    assert success is True
    assert sent_to == "email"
    mock_email.assert_called_once_with("test@example.com", "123456", "Fanfaron", "en")


@pytest.mark.asyncio
async def test_send_otp_sms(redis):
    """A code for a phone number goes out by SMS, in English by default."""
    otp = OTPCodeFactory(identifier="+33612345678", code="654321")

    with patch(
        "fanfaron.services.otp.send_otp_sms", new_callable=AsyncMock
    ) as mock_sms:
        mock_sms.return_value = True
        success, sent_to = await send_otp(otp, redis)

    assert success is True
    assert sent_to == "phone"
    mock_sms.assert_called_once_with("+33612345678", "654321", redis, "en")


@pytest.mark.asyncio
async def test_send_otp_forwards_locale(redis):
    """The code is sent in the language asked for."""
    otp = OTPCodeFactory(identifier="test@example.com", code="123456")

    with patch(
        "fanfaron.services.otp.send_otp_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        await send_otp(otp, redis, "fr")

    mock_email.assert_called_once_with("test@example.com", "123456", "Fanfaron", "fr")


@pytest.mark.asyncio
async def test_verify_otp_valid(async_session: AsyncSession):
    """A correct code that has not expired is accepted."""
    otp = OTPCodeFactory(
        identifier="test@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    result = await verify_otp(
        session=async_session,
        identifier="test@example.com",
        code="123456",
        purpose=OTPPurpose.LOGIN,
    )

    assert result is not None
    assert result.identifier == "test@example.com"


@pytest.mark.asyncio
async def test_verify_otp_expired(async_session: AsyncSession):
    """An expired code is refused."""
    otp = OTPCodeFactory(
        identifier="test@example.com",
        code="123456",
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    async_session.add(otp)
    await async_session.commit()

    result = await verify_otp(
        session=async_session,
        identifier="test@example.com",
        code="123456",
        purpose=OTPPurpose.LOGIN,
    )

    assert result is None


@pytest.mark.asyncio
async def test_verify_otp_wrong_code(async_session: AsyncSession):
    """A wrong code is refused."""
    otp = OTPCodeFactory(
        identifier="test@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    result = await verify_otp(
        session=async_session,
        identifier="test@example.com",
        code="999999",
        purpose=OTPPurpose.LOGIN,
    )

    assert result is None


@pytest.mark.asyncio
async def test_verify_otp_deletes_after_use(async_session: AsyncSession):
    """A code is deleted once it has been used."""
    otp = OTPCodeFactory(
        identifier="test@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()
    otp_id = otp.id

    await verify_otp(
        session=async_session,
        identifier="test@example.com",
        code="123456",
        purpose=OTPPurpose.LOGIN,
    )

    from sqlmodel import select

    stmt = select(OTPCode).where(OTPCode.id == otp_id)
    result = await async_session.execute(stmt)
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_verify_otp_debug_bypass(async_session: AsyncSession):
    """In debug mode, 000000 is always a valid code."""
    with patch("fanfaron.services.otp.settings", debug=True):
        result = await verify_otp(
            session=async_session,
            identifier="test@example.com",
            code="000000",
            purpose=OTPPurpose.LOGIN,
        )

    assert result is not None
    assert result.identifier == "test@example.com"


@pytest.mark.asyncio
async def test_verify_otp_debug_bypass_not_in_production(async_session: AsyncSession):
    """In production mode, 000000 is not a valid bypass."""
    with patch("fanfaron.services.otp.settings", debug=False):
        result = await verify_otp(
            session=async_session,
            identifier="test@example.com",
            code="000000",
            purpose=OTPPurpose.LOGIN,
        )

    assert result is None
