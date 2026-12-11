from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import (
    ActivityResponse,
    list_activity,
    mark_seen,
    serialize_feed,
)

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["activity"])


class ActivityFeedResponse(DocModel):
    """One page of an activity feed."""

    items: list[ActivityResponse]
    next_cursor: str | None
    """The cursor to ask for the page after this one, or null at the end."""


@router.get(
    "/activity",
    summary="Activity feed for one fanfare",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Fanfare not found"},
    },
)
async def list_fanfare_activity(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> ActivityFeedResponse:
    """Return the activity feed scoped to a single fanfare."""
    cursor_uuid = None
    if cursor:
        try:
            cursor_uuid = UUID(cursor)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor"
            ) from exc

    items, next_cursor = await list_activity(
        session,
        all_fanfare_ids=[fanfare.id],
        board_fanfare_ids=[fanfare.id] if musician.is_board else [],
        user_id=user.id,
        cursor=cursor_uuid,
        limit=limit,
    )
    serialized = await serialize_feed(
        session,
        items,
        reader_musician_ids=[musician.id],
        board_fanfare_ids=[fanfare.id] if musician.is_board else [],
        seen_by_fanfare={fanfare.id: musician.last_activity_seen_at},
    )

    if cursor is None:
        mark_seen(musician)
        session.add(musician)
        await session.commit()

    return ActivityFeedResponse(
        items=serialized,
        next_cursor=str(next_cursor) if next_cursor else None,
    )
