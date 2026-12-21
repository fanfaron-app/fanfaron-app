from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, UploadFile, status
from pydantic import Field
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Fanfare,
    HeldTopic,
    Instrument,
    feature_available,
    feature_flags,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    RequestModel,
    allowed_when_read_only,
    defer_follow_ups,
    require_board,
)
from fanfaron.routers.instruments import InstrumentRefResponse
from fanfaron.schemas import DocModel
from fanfaron.services import billing_notices
from fanfaron.services.billing import (
    end_for_band_deletion,
    resume_for_band_restored,
)
from fanfaron.services.calendar import (
    build_fanfare_calendar_url,
    build_fanfare_confirmed_calendar_url,
    build_public_calendar_url,
)
from fanfaron.services.deletion import deletion_due_at
from fanfaron.services.held_notifications import hold
from fanfaron.services.logos import check_logo, delete_logo_files, store_logo
from fanfaron.services.playability import resync_baselines
from fanfaron.services.storage import logo_url
from fanfaron.tasks import schedule_held

# Band-level endpoints (info, settings, logo, deletion) stay reachable even when
# the events section is disabled.
router = APIRouter(prefix="/api/fanfare/{slug}", tags=["fanfare"])


# --- Request / Response models ---


class FeatureFlagsResponse(DocModel):
    """The band's toggles, one field per entry of `FEATURE_TOGGLES`.

    Written out field by field even though `feature_flags()` builds the dict
    from that tuple: adding a toggle there and not here fails on the first call
    instead of quietly dropping a flag the settings page needs.
    """

    announcements_enabled: bool
    events_enabled: bool
    partitions_enabled: bool
    setlists_enabled: bool
    expenses_enabled: bool
    playability_enabled: bool
    """A behaviour inside the events section rather than a section of its own."""


class FanfareDetailResponse(FeatureFlagsResponse):
    """The band as its own pages read it, toggles included."""

    id: UUID
    name: str
    slug: str
    tagline: str | None
    logo: str | None
    deletion_scheduled_for: datetime | None
    """When the band goes away, or null while nobody has asked. The date rather
    than the request time and the grace period: whoever carries the deletion out
    owns when it happens."""

    max_attachment_size: int
    calendar_url: str
    calendar_confirmed_url: str
    """Same calendar, confirmed events only."""

    public_calendar_url: str
    """The band's public calendar, for its website: its confirmed public
    events, with their name, dates and place only. The same for every member."""


class MusicianMembershipResponse(DocModel):
    """The reader's own membership in this band."""

    id: UUID
    is_board: bool
    is_pending: bool
    """Always false: someone invited reads nothing of the band until they
    accept. Kept for the apps already installed."""
    role: str
    primary_instrument_id: UUID | None
    share_email: bool
    share_phone: bool


class FanfareSettingsResponse(FeatureFlagsResponse):
    """The band identity as the settings page leaves it."""

    id: UUID
    name: str
    slug: str
    tagline: str | None
    logo: str | None


class FanfareLogoResponse(DocModel):
    """Where the freshly stored logo can be read from."""

    logo: str | None


class DeletionCancelledResponse(DocModel):
    """The scheduled deletion was called off."""

    status: str


class DeletionScheduledResponse(DocModel):
    """When the band is due to go away."""

    deletion_scheduled_for: datetime | None


class FanfareInfoResponse(DocModel):
    """Everything a client needs on entering a band: the band, the reader's own
    membership, and the instrument sections to choose from."""

    fanfare: FanfareDetailResponse
    musician: MusicianMembershipResponse
    instruments: list[InstrumentRefResponse]
    """The line-up: the instruments the band plays."""

    other_instruments: list[InstrumentRefResponse] = []
    """Instruments the band does not play but keeps sheet music for, such as
    the conductor's score. They carry parts, nothing else."""


class FanfareSettingsRequest(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Fanfare name."""

    tagline: str | None = None
    """Fanfare tagline."""

    announcements_enabled: bool | None = None
    """Whether the announcements section is enabled for this band."""

    events_enabled: bool | None = None
    """Whether the events section is enabled for this band."""

    partitions_enabled: bool | None = None
    """Whether the sheet music section is enabled for this band."""

    setlists_enabled: bool | None = None
    """Whether setlists are enabled (requires partitions)."""

    expenses_enabled: bool | None = None
    """Whether the expenses section is enabled (requires events)."""

    playability_enabled: bool | None = None
    """Whether playability is computed for events (requires events)."""


# --- Helpers ---


def _logo_url(fanfare: Fanfare) -> str | None:
    """Build the public URL for a fanfare logo."""
    return logo_url(fanfare.logo)


def _deletion_scheduled_for(fanfare: Fanfare) -> datetime | None:
    """The date the band goes away, or None while nobody has asked for it.

    The client is given the date rather than the request time and the grace
    period: whoever carries out the deletion owns when it happens.
    """
    return deletion_due_at(fanfare)


# --- Fanfare info ---


@router.get(
    "",
    summary="Get fanfare info",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Fanfare not found"},
    },
)
async def get_fanfare_info(
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> FanfareInfoResponse:
    """Get fanfare details, musician info, instruments, and event types."""
    inst_result = await session.execute(
        select(Instrument)
        .where(Instrument.fanfare_id == fanfare.id)
        .order_by(col(Instrument.position))
    )
    instruments = inst_result.scalars().all()

    return FanfareInfoResponse(
        fanfare=FanfareDetailResponse(
            id=fanfare.id,
            name=fanfare.name,
            slug=fanfare.slug,
            tagline=fanfare.tagline,
            logo=_logo_url(fanfare),
            deletion_scheduled_for=_deletion_scheduled_for(fanfare),
            max_attachment_size=settings.max_attachment_size,
            calendar_url=build_fanfare_calendar_url(musician.calendar_token),
            calendar_confirmed_url=build_fanfare_confirmed_calendar_url(
                musician.calendar_token
            ),
            public_calendar_url=build_public_calendar_url(
                fanfare.public_calendar_token
            ),
            **feature_flags(fanfare),
        ),
        musician=MusicianMembershipResponse(
            id=musician.id,
            is_board=musician.is_board,
            is_pending=False,
            role=musician.role.value,
            primary_instrument_id=musician.primary_instrument_id,
            share_email=musician.share_email,
            share_phone=musician.share_phone,
        ),
        instruments=[
            InstrumentRefResponse(id=i.id, kind=i.kind)
            for i in instruments
            if i.on_line_up
        ],
        other_instruments=[
            InstrumentRefResponse(id=i.id, kind=i.kind)
            for i in instruments
            if not i.on_line_up
        ],
    )


# --- Fanfare settings ---


@router.patch(
    "/settings",
    summary="Update fanfare settings",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def update_fanfare_settings(
    body: FanfareSettingsRequest,
    fanfare: BandFanfare,
    session: DbSession,
) -> FanfareSettingsResponse:
    """Update fanfare name and tagline (board members only)."""
    was_playable = feature_available(fanfare, "playability")

    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(fanfare, field, value)

    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    await session.refresh(fanfare)

    if not was_playable and feature_available(fanfare, "playability"):
        await resync_baselines(session, fanfare.id)

    return FanfareSettingsResponse(
        id=fanfare.id,
        name=fanfare.name,
        slug=fanfare.slug,
        tagline=fanfare.tagline,
        logo=_logo_url(fanfare),
        **feature_flags(fanfare),
    )


@router.post(
    "/logo",
    summary="Upload fanfare logo",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        400: {"description": "Invalid file"},
    },
    dependencies=[Depends(require_board)],
)
async def upload_logo(
    file: UploadFile,
    fanfare: BandFanfare,
    session: DbSession,
) -> FanfareLogoResponse:
    """Upload or replace the fanfare logo (board members only)."""
    previous = await store_logo(fanfare, await check_logo(file))
    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    await delete_logo_files(previous)

    return FanfareLogoResponse(logo=_logo_url(fanfare))


@router.delete(
    "/logo",
    summary="Delete fanfare logo",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_logo(
    fanfare: BandFanfare,
    session: DbSession,
) -> None:
    """Delete the fanfare logo (board members only)."""
    previous = fanfare.logo
    fanfare.logo = None
    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    await delete_logo_files(previous)


# --- Fanfare deletion ---


@router.post(
    "/request-deletion",
    summary="Request fanfare deletion",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        409: {"description": "Deletion already requested"},
    },
    dependencies=[Depends(require_board), Depends(defer_follow_ups)],
)
@allowed_when_read_only
async def request_deletion(
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> DeletionScheduledResponse:
    """Schedule the fanfare for deletion once its grace period is over."""
    if fanfare.deletion_requested_at:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.DELETION_ALREADY_REQUESTED,
            detail="Deletion already requested",
        )

    now = datetime.now(UTC)
    fanfare.deletion_requested_at = now
    fanfare.updated_at = now
    session.add(fanfare)
    # No payment after this. The period paid stays covered, in case the
    # board cancels the deletion.
    await end_for_band_deletion(session, fanfare, now)
    held = await hold(
        session, HeldTopic.BAND_DELETION, fanfare.id, user.id, before=False
    )
    await session.commit()
    await session.refresh(fanfare)

    await schedule_held(HeldTopic.BAND_DELETION, fanfare.id, held)
    await billing_notices.follow(session, now)

    return DeletionScheduledResponse(
        deletion_scheduled_for=_deletion_scheduled_for(fanfare)
    )


@router.post(
    "/cancel-deletion",
    summary="Cancel fanfare deletion",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        409: {"description": "No deletion pending"},
    },
    dependencies=[Depends(require_board), Depends(defer_follow_ups)],
)
@allowed_when_read_only
async def cancel_deletion(
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> DeletionCancelledResponse:
    """Cancel a pending fanfare deletion."""
    if not fanfare.deletion_requested_at:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.NO_DELETION_PENDING,
            detail="No deletion pending",
        )

    now = datetime.now(UTC)
    fanfare.deletion_requested_at = None
    fanfare.updated_at = now
    session.add(fanfare)
    await session.flush()
    # The payments stopped with the deletion request: they go on again.
    await resume_for_band_restored(session, fanfare, now)
    held = await hold(
        session, HeldTopic.BAND_DELETION, fanfare.id, user.id, before=True
    )
    await session.commit()

    await schedule_held(HeldTopic.BAND_DELETION, fanfare.id, held)

    return DeletionCancelledResponse(status="deletion cancelled")
