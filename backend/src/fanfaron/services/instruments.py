"""Checks on the instruments a band plays."""

from uuid import UUID

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Instrument


async def check_line_up_instrument(
    session: AsyncSession, fanfare_id: UUID, instrument_id: UUID | None
) -> None:
    """Refuse an instrument that is not on the band's line-up. No instrument
    passes."""
    if instrument_id is None:
        return

    found = await session.scalar(
        select(Instrument.id).where(
            Instrument.id == instrument_id,
            Instrument.fanfare_id == fanfare_id,
            col(Instrument.on_line_up).is_(True),
        )
    )
    if found is None:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_INSTRUMENT,
            detail="Invalid instrument",
        )
