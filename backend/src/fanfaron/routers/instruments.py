from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Attendance,
    Fanfare,
    Instrument,
    InstrumentKind,
    Musician,
    PartInstrumentLink,
    Pupitre,
    feature_available,
)
from fanfaron.models.instrument import SCORE_ONLY_KINDS
from fanfaron.routers.dependencies import (
    BandFanfare,
    DbSession,
    RequestModel,
    require_board,
)
from fanfaron.schemas import DocModel
from fanfaron.services.playability import absorb_line_up_change, line_up_states
from fanfaron.services.roster import on_roster_clauses

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["instruments"])


# --- Request / Response models ---


class InstrumentCreateRequest(RequestModel):
    kind: InstrumentKind
    """Instrument kind to activate for the fanfare."""

    minimum_required: int | None = None
    """Minimum musicians required (creates a pupitre if >= 1)."""


class InstrumentUpdateRequest(RequestModel):
    minimum_required: int | None = None
    """Minimum musicians required (manages pupitre lifecycle)."""


class InstrumentReorderRequest(RequestModel):
    """Ordered list of instrument IDs."""

    instrument_ids: list[UUID]


class InstrumentRefResponse(DocModel):
    """An instrument section, by what the catalog calls it."""

    id: UUID
    kind: str


class InstrumentPupitreResponse(InstrumentRefResponse):
    """An instrument with what its desk asks for."""

    minimum_required: int | None
    """Null when the band keeps no desk for it, and for every instrument of a
    band with playability turned off: there is then nothing to be short of."""


class InstrumentResponse(InstrumentPupitreResponse):
    """An instrument with its desk minimum and how many play it."""

    musician_count: int
    """The line-up only, so guests never inflate the number a minimum is
    compared against."""


# --- Helpers ---


def _require_playability(fanfare: Fanfare) -> None:
    """Reject a pupitre write when the band turned playability off."""
    if not feature_available(fanfare, "playability"):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.SECTION_DISABLED,
            detail="Playability is disabled for this band",
        )


# --- Endpoints ---


@router.get(
    "/instruments",
    summary="List instruments",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_instruments(
    fanfare: BandFanfare,
    session: DbSession,
) -> list[InstrumentResponse]:
    """List the line-up's instruments with minimum_required and musician_count.

    An instrument the band only keeps sheet music for stays out: it has no
    section to set."""
    result = await session.execute(
        select(Instrument)
        .where(
            Instrument.fanfare_id == fanfare.id, col(Instrument.on_line_up).is_(True)
        )
        .order_by(col(Instrument.position))
    )
    instruments = result.scalars().all()

    # Fetch pupitres for this fanfare. A band with playability off gets none, so
    # every minimum_required below reads as null without a second code path.
    pupitres_by_instrument: dict[UUID, int] = {}
    if feature_available(fanfare, "playability"):
        pupitre_result = await session.execute(
            select(Pupitre).where(Pupitre.fanfare_id == fanfare.id)
        )
        pupitres_by_instrument = {
            p.instrument_id: p.minimum_required for p in pupitre_result.scalars().all()
        }

    # Head count per instrument: the line-up only, so guests never inflate the
    # numbers a pupitre's minimum is compared against.
    count_result = await session.execute(
        select(Musician.primary_instrument_id, func.count())
        .where(
            Musician.fanfare_id == fanfare.id,
            *on_roster_clauses(),
            col(Musician.primary_instrument_id).is_not(None),
        )
        .group_by(col(Musician.primary_instrument_id))
    )
    musician_counts: dict[UUID, int] = dict(count_result.all())  # type: ignore[arg-type]

    return [
        InstrumentResponse(
            id=i.id,
            kind=i.kind,
            minimum_required=pupitres_by_instrument.get(i.id),
            musician_count=musician_counts.get(i.id, 0),
        )
        for i in instruments
    ]


@router.post(
    "/instruments",
    summary="Add instrument",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        400: {"description": "Instrument already in the list"},
    },
    dependencies=[Depends(require_board)],
)
async def create_instrument(
    body: InstrumentCreateRequest,
    fanfare: BandFanfare,
    session: DbSession,
) -> InstrumentResponse:
    """Activate a catalog instrument for the fanfare, optionally with a pupitre."""
    if body.kind in SCORE_ONLY_KINDS:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_INSTRUMENT,
            detail="Nobody plays this instrument: it only carries sheet music",
        )
    if body.minimum_required:
        _require_playability(fanfare)
    before = await line_up_states(session, fanfare.id) if body.minimum_required else {}

    # A catalog kind can only be activated once per fanfare
    existing = await session.execute(
        select(Instrument).where(
            Instrument.fanfare_id == fanfare.id,
            Instrument.kind == body.kind.value,
        )
    )
    instrument = existing.scalar_one_or_none()
    if instrument is not None and instrument.on_line_up:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INSTRUMENT_ALREADY_LISTED,
            detail="This instrument is already in the list",
        )

    # Auto-assign position at end of list
    max_pos_result = await session.execute(
        select(func.coalesce(func.max(Instrument.position), -1)).where(
            Instrument.fanfare_id == fanfare.id
        )
    )
    next_position = max_pos_result.scalar_one() + 1

    # An instrument the band already keeps sheet music for joins the line-up
    # with its parts.
    if instrument is None:
        instrument = Instrument(fanfare_id=fanfare.id, kind=body.kind.value)
    instrument.position = next_position
    instrument.on_line_up = True
    session.add(instrument)
    await session.flush()

    minimum_required = None
    if body.minimum_required and body.minimum_required >= 1:
        pupitre = Pupitre(
            fanfare_id=fanfare.id,
            instrument_id=instrument.id,
            minimum_required=body.minimum_required,
        )
        session.add(pupitre)
        minimum_required = body.minimum_required

    await session.commit()
    if minimum_required:
        await absorb_line_up_change(session, fanfare.id, before)
    await session.refresh(instrument)

    return InstrumentResponse(
        id=instrument.id,
        kind=instrument.kind,
        minimum_required=minimum_required,
        musician_count=0,
    )


@router.put(
    "/instruments/reorder",
    summary="Reorder instruments",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        400: {"description": "Invalid instrument list"},
    },
    dependencies=[Depends(require_board)],
)
async def reorder_instruments(
    body: InstrumentReorderRequest,
    fanfare: BandFanfare,
    session: DbSession,
) -> list[InstrumentRefResponse]:
    """Reorder the line-up's instruments from an ordered list of IDs."""
    result = await session.execute(
        select(Instrument).where(
            Instrument.fanfare_id == fanfare.id, col(Instrument.on_line_up).is_(True)
        )
    )
    instruments_by_id = {i.id: i for i in result.scalars().all()}

    if set(body.instrument_ids) != set(instruments_by_id.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="instrument_ids must contain exactly all instrument IDs",
        )

    for position, instrument_id in enumerate(body.instrument_ids):
        instrument = instruments_by_id[instrument_id]
        instrument.position = position
        session.add(instrument)

    await session.commit()

    # Return updated list in new order
    return [
        InstrumentRefResponse(
            id=instruments_by_id[iid].id,
            kind=instruments_by_id[iid].kind,
        )
        for iid in body.instrument_ids
    ]


@router.put(
    "/instruments/{instrument_id}",
    summary="Update instrument",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Instrument not found"},
    },
    dependencies=[Depends(require_board)],
)
async def update_instrument(
    instrument_id: UUID,
    body: InstrumentUpdateRequest,
    fanfare: BandFanfare,
    session: DbSession,
) -> InstrumentPupitreResponse:
    """Update an instrument's minimum_required (pupitre lifecycle)."""
    result = await session.execute(
        select(Instrument).where(
            Instrument.id == instrument_id,
            col(Instrument.on_line_up).is_(True),
            Instrument.fanfare_id == fanfare.id,
        )
    )
    instrument = result.scalar_one_or_none()
    if not instrument:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Instrument not found",
        )

    update_data = body.model_dump(exclude_unset=True)

    # Handle minimum_required / pupitre lifecycle
    before: dict[UUID, bool] = {}
    if "minimum_required" in update_data:
        _require_playability(fanfare)
        before = await line_up_states(session, fanfare.id)
        new_min = update_data["minimum_required"]
        pupitre_result = await session.execute(
            select(Pupitre).where(
                Pupitre.instrument_id == instrument.id,
                Pupitre.fanfare_id == fanfare.id,
            )
        )
        existing_pupitre = pupitre_result.scalar_one_or_none()

        if new_min and new_min >= 1:
            if existing_pupitre:
                existing_pupitre.minimum_required = new_min
            else:
                new_pupitre = Pupitre(
                    fanfare_id=fanfare.id,
                    instrument_id=instrument.id,
                    minimum_required=new_min,
                )
                session.add(new_pupitre)
        else:
            # Remove pupitre if minimum_required is 0 or null
            if existing_pupitre:
                await session.delete(existing_pupitre)

    await session.commit()
    if "minimum_required" in update_data:
        await absorb_line_up_change(session, fanfare.id, before)

    # Fetch updated pupitre state
    pupitre_result = await session.execute(
        select(Pupitre).where(
            Pupitre.instrument_id == instrument.id,
            Pupitre.fanfare_id == fanfare.id,
        )
    )
    pupitre: Pupitre | None = pupitre_result.scalar_one_or_none()

    return InstrumentPupitreResponse(
        id=instrument.id,
        kind=instrument.kind,
        minimum_required=pupitre.minimum_required if pupitre else None,
    )


@router.delete(
    "/instruments/{instrument_id}",
    summary="Delete instrument",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Instrument not found"},
        400: {"description": "The last instrument of the line-up"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_instrument(
    instrument_id: UUID,
    fanfare: BandFanfare,
    session: DbSession,
) -> None:
    """Take an instrument off the line-up, nullifying musicians/attendances.

    An instrument that still has parts stays, off the line-up, so its sheet
    music remains readable. Without parts, it is deleted.

    A band keeps at least one instrument on its line-up: everyone plays."""
    result = await session.execute(
        select(Instrument).where(
            Instrument.id == instrument_id,
            Instrument.fanfare_id == fanfare.id,
        )
    )
    instrument = result.scalar_one_or_none()
    if not instrument:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Instrument not found",
        )
    if instrument.on_line_up:
        line_up = await session.execute(
            select(func.count()).where(
                Instrument.fanfare_id == fanfare.id,
                col(Instrument.on_line_up).is_(True),
            )
        )
        if line_up.scalar_one() <= 1:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.LAST_INSTRUMENT,
                detail="A band keeps at least one instrument",
            )

    playability = feature_available(fanfare, "playability")
    before = await line_up_states(session, fanfare.id) if playability else {}

    # Nullify musicians' primary_instrument_id
    musician_result = await session.execute(
        select(Musician).where(Musician.primary_instrument_id == instrument_id)
    )
    for m in musician_result.scalars().all():
        m.primary_instrument_id = None
        session.add(m)

    # Nullify attendances' alternate_instrument_id
    attendance_result = await session.execute(
        select(Attendance).where(Attendance.alternate_instrument_id == instrument_id)
    )
    for a in attendance_result.scalars().all():
        a.alternate_instrument_id = None
        session.add(a)

    # Delete associated pupitre
    pupitre_result = await session.execute(
        select(Pupitre).where(
            Pupitre.instrument_id == instrument_id,
            Pupitre.fanfare_id == fanfare.id,
        )
    )
    pupitre = pupitre_result.scalar_one_or_none()
    if pupitre:
        await session.delete(pupitre)

    parts = await session.execute(
        select(func.count()).where(
            col(PartInstrumentLink.instrument_id) == instrument_id
        )
    )
    if parts.scalar_one():
        instrument.on_line_up = False
        session.add(instrument)
    else:
        await session.delete(instrument)
    await session.commit()
    if playability:
        await absorb_line_up_change(session, fanfare.id, before)
