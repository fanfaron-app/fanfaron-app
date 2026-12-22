"""Fanfare management router."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Form, UploadFile, status
from pydantic import Field
from sqlmodel import select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Fanfare,
    Instrument,
    InstrumentKind,
    Musician,
    MusicianRole,
    generate_slug,
)
from fanfaron.models.instrument import SCORE_ONLY_KINDS
from fanfaron.routers.dependencies import (
    DbSession,
    IdentifiedUser,
    RequestModel,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import record_fanfare_created
from fanfaron.services.bands import add_band, may_create_bands
from fanfaron.services.cover import band_blocking_creation
from fanfaron.services.logos import check_logo, store_logo
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.storage import public_files

router = APIRouter(prefix="/api/fanfares", tags=["fanfares"])


class CreateFanfareForm(RequestModel):
    """What a client sends to create a band, logo included.

    One multipart body, so the band and its logo succeed or fail together: a
    logo refused after the band existed left the user with a half-made band.
    """

    name: str
    """Name of the fanfare."""

    tagline: str | None = None
    """Optional short catchphrase for the fanfare."""

    announcements_enabled: bool = True
    """Whether the announcements section is enabled."""

    events_enabled: bool = True
    """Whether the events section is enabled."""

    partitions_enabled: bool = True
    """Whether the partitions section is enabled."""

    setlists_enabled: bool = True
    """Whether the setlists section is enabled."""

    expenses_enabled: bool = True
    """Whether the expenses section is enabled."""

    playability_enabled: bool = True
    """Whether playability is computed for events."""

    instruments: list[InstrumentKind] = Field(default_factory=list)
    """Instrument sections to activate, in order. A band needs at least one
    that somebody plays. Multipart cannot tell an empty list from a missing
    field: the default set is what the client preselects."""

    primary_instrument: InstrumentKind | None = None
    """The instrument the creator plays, one of `instruments`. Optional for
    older clients, which leave the creator without an instrument."""

    logo: UploadFile | None = None
    """Optional logo, checked and stored like a later upload from the settings."""


class FanfareCreatedResponse(DocModel):
    """The band that was just created, as the client needs to route to it."""

    id: UUID
    name: str
    slug: str
    """Derived from the name, and what every band-scoped route addresses it
    by."""

    tagline: str | None


@router.post(
    "",
    summary="Create a new fanfare",
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {
            "description": "Invalid logo, no instrument to play, or a creator instrument the band does not have"
        },
        401: {"description": "Not authenticated"},
        403: {
            "description": "Band creation is closed to this account, or it is already on the board of a band without cover"
        },
        422: {"description": "Invalid request body"},
    },
)
async def create_fanfare(
    body: Annotated[CreateFanfareForm, Form(media_type="multipart/form-data")],
    user: IdentifiedUser,
    session: DbSession,
) -> FanfareCreatedResponse:
    """Create a fanfare with its instruments, its logo and the creator on the board."""
    now = datetime.now(UTC)
    if not may_create_bands(user, now):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.BAND_CREATION_CLOSED,
            detail="Band creation is closed",
        )

    blocking = await band_blocking_creation(session, user, now)
    if blocking is not None:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.BAND_CREATION_LIMIT,
            detail="Already on the board of a band without cover",
            params={"band": blocking.name},
        )

    name = body.name.strip()
    if not name:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=ErrorCode.NAME_REQUIRED,
            detail="Name cannot be empty",
        )

    # Nobody plays the conductor: it never makes a line-up.
    kinds = [k for k in dict.fromkeys(body.instruments) if k not in SCORE_ONLY_KINDS]
    if not kinds:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INSTRUMENT_REQUIRED,
            detail="A band needs at least one instrument",
        )

    if body.primary_instrument is not None and body.primary_instrument not in kinds:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_INSTRUMENT,
            detail="The creator's instrument is not one of the band's",
        )

    # Checked before anything is written, so a refused logo leaves no band.
    logo = await check_logo(body.logo) if body.logo is not None else None

    tagline = body.tagline.strip() if body.tagline else None
    fanfare = await add_band(
        session,
        Fanfare(
            name=name,
            slug=generate_slug(name),
            tagline=tagline or None,
            announcements_enabled=body.announcements_enabled,
            events_enabled=body.events_enabled,
            partitions_enabled=body.partitions_enabled,
            setlists_enabled=body.setlists_enabled,
            expenses_enabled=body.expenses_enabled,
            playability_enabled=body.playability_enabled,
            shows_getting_started=True,
        ),
        kinds,
        recipient_locale(user),
    )

    primary_instrument_id = None
    if body.primary_instrument is not None:
        primary_instrument_id = (
            await session.execute(
                select(Instrument.id).where(
                    Instrument.fanfare_id == fanfare.id,
                    Instrument.kind == body.primary_instrument.value,
                )
            )
        ).scalar_one()

    musician = Musician(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD,
        primary_instrument_id=primary_instrument_id,
    )
    session.add(musician)

    record_fanfare_created(
        session,
        fanfare_id=fanfare.id,
        actor_id=user.id,
    )

    # Stored last and removed if the commit fails, so a failed creation leaves
    # no file behind.
    if logo is not None:
        await store_logo(fanfare, logo)

    try:
        await session.commit()
    except Exception:
        if fanfare.logo:
            await public_files.delete(fanfare.logo)

        raise

    await session.refresh(fanfare)

    return FanfareCreatedResponse(
        id=fanfare.id,
        name=fanfare.name,
        slug=fanfare.slug,
        tagline=fanfare.tagline,
    )
