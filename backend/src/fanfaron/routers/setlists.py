from collections.abc import Iterable
from datetime import UTC, datetime
from typing import NamedTuple
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import Field, model_validator
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Event,
    EventSetlist,
    HeldTopic,
    Musician,
    Piece,
    Setlist,
    SetlistItem,
)
from fanfaron.models.base import EventType
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    DbSession,
    RequestModel,
    require_event_editor,
    require_feature,
)
from fanfaron.schemas import DocModel
from fanfaron.services.held_notifications import hold
from fanfaron.tasks import schedule_held

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["setlists"],
    dependencies=[Depends(require_feature("setlists"))],
)


class SetlistNameRequest(RequestModel):
    """Name of a setlist (create, rename or duplicate)."""

    name: str = Field(min_length=1, max_length=200)
    """Bounded here because the table model does not check its own column: a
    longer name reached PostgreSQL and failed there."""


class SetlistUpdateRequest(RequestModel):
    """Changes to a setlist. A field left out stays as it is."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Bounded here for the same reason as `SetlistNameRequest.name`."""
    is_active: bool | None = None
    """Whether the band still plays it."""

    @model_validator(mode="after")
    def _changes_something(self) -> "SetlistUpdateRequest":
        """Refuse a body that changes nothing, as the name alone used to."""
        if self.name is None and self.is_active is None:
            raise ValueError("Send a name or is_active")
        return self


class SetlistItemAddRequest(RequestModel):
    """The piece to append to a setlist."""

    piece_id: UUID


class SetlistReorderRequest(RequestModel):
    """Ordered list of setlist item IDs."""

    item_ids: list[UUID]


class SetlistAttachRequest(RequestModel):
    """The setlist to attach to an event."""

    setlist_id: UUID


class EventSetlistReorderRequest(RequestModel):
    """Ordered list of setlist IDs attached to an event."""

    setlist_ids: list[UUID]


class SetlistItemResponse(DocModel):
    """A tune in a setlist, at the place the setlist puts it."""

    id: UUID
    piece_id: UUID
    title: str
    composer: str | None
    duration_seconds: int | None
    """How long the tune lasts, in seconds. Null when nobody has said."""

    position: int
    """Renumbered from zero on the way out: stored positions keep the gaps a
    removal leaves, and the same tune may appear in a setlist more than once."""


class SetlistEventResponse(DocModel):
    """An event a setlist is attached to."""

    id: UUID
    name: str | None
    """The event's own name. Null when it has none: the client then calls it by
    its type, in the reader's language."""

    event_type: EventType | None


class SetlistResponse(DocModel):
    """A setlist, as `_serialize_setlist` sends it."""

    id: UUID
    name: str
    share_code: str
    """The code of its short link."""
    is_active: bool
    tune_count: int
    duration_seconds: int
    """The durations of its tunes added up, a tune listed twice counting
    twice. A tune with no duration adds nothing: see `untimed_count`."""

    untimed_count: int
    """How many of its tunes have no duration."""

    event_count: int
    created_at: datetime
    updated_at: datetime


class SetlistDetailResponse(SetlistResponse):
    """One setlist, with its tunes in order and the events using it."""

    items: list[SetlistItemResponse]
    events: list[SetlistEventResponse]


class SetlistTiming(NamedTuple):
    """How long a setlist lasts, and how many of its tunes are left out."""

    duration_seconds: int
    untimed_count: int


def setlist_timing(items: Iterable[SetlistItem]) -> SetlistTiming:
    """Add up the durations of a setlist's tunes, counting those with none."""
    durations = [item.piece.duration_seconds for item in items]
    return SetlistTiming(
        duration_seconds=sum(d for d in durations if d is not None),
        untimed_count=durations.count(None),
    )


def _require_board(musician: Musician) -> None:
    """Raise 403 unless the musician is a board member."""
    if not musician.is_board:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members only",
        )


def _setlist_query() -> SelectOfScalar[Setlist]:
    """Load a setlist with its ordered tunes and the events it is attached to.

    populate_existing refreshes collections after a mutation within the same
    session, where selectinload alone would keep the stale loaded state.
    """
    return (
        select(Setlist)
        .options(
            selectinload(Setlist.items).selectinload(SetlistItem.piece),
            selectinload(Setlist.event_links).selectinload(EventSetlist.event),
        )
        .execution_options(populate_existing=True)
    )


def _serialize_setlist(setlist: Setlist) -> SetlistResponse:
    """Serialize a setlist with its tune and event counts."""
    timing = setlist_timing(setlist.items)
    return SetlistResponse(
        id=setlist.id,
        name=setlist.name,
        share_code=setlist.share_code,
        is_active=setlist.is_active,
        tune_count=len(setlist.items),
        duration_seconds=timing.duration_seconds,
        untimed_count=timing.untimed_count,
        event_count=len(setlist.event_links),
        created_at=setlist.created_at,
        updated_at=setlist.updated_at,
    )


def _serialize_setlist_detail(setlist: Setlist) -> SetlistDetailResponse:
    """Serialize a setlist with its ordered tunes and the events using it.

    The shared fields are written out again rather than unpacked from the
    summary: a `**model_dump()` would satisfy mypy without checking anything,
    which is the one mistake these annotations exist to catch.
    """
    timing = setlist_timing(setlist.items)
    return SetlistDetailResponse(
        id=setlist.id,
        name=setlist.name,
        share_code=setlist.share_code,
        is_active=setlist.is_active,
        tune_count=len(setlist.items),
        duration_seconds=timing.duration_seconds,
        untimed_count=timing.untimed_count,
        event_count=len(setlist.event_links),
        created_at=setlist.created_at,
        updated_at=setlist.updated_at,
        items=[
            SetlistItemResponse(
                id=item.id,
                piece_id=item.piece_id,
                title=item.piece.title,
                composer=item.piece.composer,
                duration_seconds=item.piece.duration_seconds,
                position=index,
            )
            for index, item in enumerate(
                sorted(setlist.items, key=lambda i: i.position)
            )
        ],
        events=[
            SetlistEventResponse(
                id=link.event.id,
                name=link.event.name,
                event_type=(
                    EventType(link.event.event_type) if link.event.event_type else None
                ),
            )
            for link in sorted(setlist.event_links, key=lambda link: link.position)
        ],
    )


async def _get_setlist_or_404(
    session: AsyncSession, fanfare_id: UUID, setlist_id: UUID
) -> Setlist:
    """Load a setlist of this fanfare or raise 404."""
    result = await session.execute(_setlist_query().where(Setlist.id == setlist_id))
    setlist = result.scalar_one_or_none()
    if not setlist or setlist.fanfare_id != fanfare_id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Setlist not found",
        )
    return setlist


@router.get("/setlists", summary="List setlists")
async def list_setlists(
    fanfare: BandFanfare,
    session: DbSession,
) -> list[SetlistResponse]:
    """List the band's setlists with tune and event counts."""
    result = await session.execute(
        _setlist_query()
        .where(Setlist.fanfare_id == fanfare.id)
        .order_by(func.lower(col(Setlist.name)), col(Setlist.id))
    )
    return [_serialize_setlist(s) for s in result.scalars().all()]


@router.get("/setlists/{setlist_id}", summary="Get setlist detail")
async def get_setlist(
    setlist_id: UUID,
    fanfare: BandFanfare,
    session: DbSession,
) -> SetlistDetailResponse:
    """Get a setlist with its ordered tunes and the events using it."""
    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    return _serialize_setlist_detail(setlist)


@router.post(
    "/setlists", status_code=status.HTTP_201_CREATED, summary="Create a setlist"
)
async def create_setlist(
    body: SetlistNameRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Create an empty setlist (board only)."""
    _require_board(musician)

    setlist = Setlist(fanfare_id=fanfare.id, name=body.name)
    session.add(setlist)
    held = await hold(session, HeldTopic.SETLIST_CREATED, setlist.id, musician.user_id)
    await session.commit()
    await schedule_held(HeldTopic.SETLIST_CREATED, setlist.id, held)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist.id)
    return _serialize_setlist_detail(setlist)


@router.patch("/setlists/{setlist_id}", summary="Update a setlist")
async def update_setlist(
    setlist_id: UUID,
    body: SetlistUpdateRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Rename a setlist, or set it aside once the band no longer plays it
    (board only)."""
    _require_board(musician)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    if body.name is not None:
        setlist.name = body.name
    if body.is_active is not None:
        setlist.is_active = body.is_active
    setlist.updated_at = datetime.now(UTC)
    session.add(setlist)
    await session.commit()

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    return _serialize_setlist_detail(setlist)


@router.delete(
    "/setlists/{setlist_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a setlist",
)
async def delete_setlist(
    setlist_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete a setlist without touching its pieces (board only)."""
    _require_board(musician)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    await session.delete(setlist)
    await session.commit()


@router.post(
    "/setlists/{setlist_id}/duplicate",
    status_code=status.HTTP_201_CREATED,
    summary="Duplicate a setlist",
)
async def duplicate_setlist(
    setlist_id: UUID,
    body: SetlistNameRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Copy a setlist under a new name, its tunes in the same order (board only).

    The copy is attached to no event: the events keep the setlist they chose.
    """
    _require_board(musician)

    source = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    copy = Setlist(fanfare_id=fanfare.id, name=body.name)
    session.add(copy)
    session.add_all(
        SetlistItem(setlist_id=copy.id, piece_id=item.piece_id, position=item.position)
        for item in source.items
    )
    held = await hold(session, HeldTopic.SETLIST_CREATED, copy.id, musician.user_id)
    await session.commit()
    await schedule_held(HeldTopic.SETLIST_CREATED, copy.id, held)

    copy = await _get_setlist_or_404(session, fanfare.id, copy.id)
    return _serialize_setlist_detail(copy)


@router.post("/setlists/{setlist_id}/items", summary="Add a tune to a setlist")
async def add_setlist_item(
    setlist_id: UUID,
    body: SetlistItemAddRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Append a tune to a setlist; the same tune may appear more than once."""
    _require_board(musician)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)

    piece_result = await session.execute(select(Piece).where(Piece.id == body.piece_id))
    piece = piece_result.scalar_one_or_none()
    if not piece or piece.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Piece not found",
        )

    max_pos_result = await session.execute(
        select(func.coalesce(func.max(SetlistItem.position), -1)).where(
            SetlistItem.setlist_id == setlist.id
        )
    )
    next_position = max_pos_result.scalar_one() + 1
    session.add(
        SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=next_position)
    )
    await session.commit()

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    return _serialize_setlist_detail(setlist)


@router.patch("/setlists/{setlist_id}/items", summary="Reorder a setlist's tunes")
async def reorder_setlist_items(
    setlist_id: UUID,
    body: SetlistReorderRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Reorder tunes from an ordered list of item IDs (board only)."""
    _require_board(musician)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    items_by_id = {item.id: item for item in setlist.items}

    if set(body.item_ids) != set(items_by_id.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="item_ids must contain exactly all setlist item IDs",
        )

    for position, item_id in enumerate(body.item_ids):
        item = items_by_id[item_id]
        item.position = position
        session.add(item)
    await session.commit()

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    return _serialize_setlist_detail(setlist)


@router.delete(
    "/setlists/{setlist_id}/items/{item_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a tune from a setlist",
)
async def remove_setlist_item(
    setlist_id: UUID,
    item_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Remove one tune occurrence from a setlist (board only)."""
    _require_board(musician)

    setlist = await _get_setlist_or_404(session, fanfare.id, setlist_id)
    item = next((i for i in setlist.items if i.id == item_id), None)
    if item is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Setlist item not found",
        )

    await session.delete(item)
    await session.commit()


async def _get_event_or_404(
    session: AsyncSession, fanfare_id: UUID, event_id: UUID
) -> Event:
    """Load an event of this fanfare or raise 404."""
    result = await session.execute(select(Event).where(Event.id == event_id))
    event = result.scalar_one_or_none()
    if not event or event.fanfare_id != fanfare_id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )
    return event


@router.post(
    "/events/{event_id}/setlists",
    status_code=status.HTTP_201_CREATED,
    summary="Attach a setlist to an event",
)
async def attach_setlist(
    event_id: UUID,
    body: SetlistAttachRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SetlistDetailResponse:
    """Attach a reusable setlist to an event (board members and its
    organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await _get_event_or_404(session, fanfare.id, event_id)
    setlist = await _get_setlist_or_404(session, fanfare.id, body.setlist_id)

    existing = await session.execute(
        select(EventSetlist).where(
            EventSetlist.event_id == event.id,
            EventSetlist.setlist_id == setlist.id,
        )
    )
    if existing.scalar_one_or_none() is not None:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.SETLIST_ALREADY_ATTACHED,
            detail="Setlist already attached to this event",
        )

    max_pos_result = await session.execute(
        select(func.coalesce(func.max(EventSetlist.position), -1)).where(
            EventSetlist.event_id == event.id
        )
    )
    next_position = max_pos_result.scalar_one() + 1
    session.add(
        EventSetlist(event_id=event.id, setlist_id=setlist.id, position=next_position)
    )
    await session.commit()

    setlist = await _get_setlist_or_404(session, fanfare.id, body.setlist_id)
    return _serialize_setlist_detail(setlist)


@router.delete(
    "/events/{event_id}/setlists/{setlist_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Detach a setlist from an event",
)
async def detach_setlist(
    event_id: UUID,
    setlist_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Detach a setlist from an event, keeping it on other events (board
    members and its organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await _get_event_or_404(session, fanfare.id, event_id)

    result = await session.execute(
        select(EventSetlist).where(
            EventSetlist.event_id == event.id,
            EventSetlist.setlist_id == setlist_id,
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Setlist is not attached to this event",
        )

    await session.delete(link)
    await session.commit()


@router.patch(
    "/events/{event_id}/setlists",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reorder an event's setlists",
)
async def reorder_event_setlists(
    event_id: UUID,
    body: EventSetlistReorderRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Reorder the setlists attached to an event (board members and its
    organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await _get_event_or_404(session, fanfare.id, event_id)

    result = await session.execute(
        select(EventSetlist).where(EventSetlist.event_id == event.id)
    )
    links_by_setlist = {link.setlist_id: link for link in result.scalars().all()}

    if set(body.setlist_ids) != set(links_by_setlist.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="setlist_ids must contain exactly all attached setlist IDs",
        )

    for position, setlist_id in enumerate(body.setlist_ids):
        link = links_by_setlist[setlist_id]
        link.position = position
        session.add(link)
    await session.commit()
