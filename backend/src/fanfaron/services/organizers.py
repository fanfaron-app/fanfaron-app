"""Organizers of an event or of a group of events."""

from uuid import UUID

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Musician
from fanfaron.services.roster import on_roster_clauses


async def check_organizer_ids(
    organizer_ids: list[UUID], fanfare_id: UUID, session: AsyncSession
) -> None:
    """Validate that all organizer_ids are on the fanfare's line-up. Organizing
    is a standing responsibility, so guests are not eligible."""
    if not organizer_ids:
        return

    result = await session.execute(
        select(Musician.id).where(
            col(Musician.id).in_(organizer_ids),
            Musician.fanfare_id == fanfare_id,
            *on_roster_clauses(),
        )
    )
    found_ids = set(result.scalars().all())
    missing = set(organizer_ids) - found_ids
    if missing:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_ORGANIZERS,
            detail="Invalid organizer IDs: must be active musicians",
        )
