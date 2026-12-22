"""The export of a whole band, which its board asks for and downloads."""

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, status

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import BandExport, BandExportStatus
from fanfaron.routers.dependencies import (
    BandFanfare,
    CurrentUser,
    DbSession,
    allowed_when_read_only,
    require_board,
)
from fanfaron.schemas import DocModel
from fanfaron.services.band_export import (
    TooSoon,
    given_up,
    latest_export,
    request_export,
)
from fanfaron.services.storage import private_files
from fanfaron.tasks import queue_band_export

router = APIRouter(prefix="/api/fanfare/{slug}/export", tags=["fanfares"])


class BandExportResponse(DocModel):
    """The band's last export."""

    status: BandExportStatus
    created_at: datetime
    ready_at: datetime | None
    expires_at: datetime | None
    """When the archive is deleted."""
    size: int | None
    """The archive's size in bytes, once ready."""
    url: str | None
    """Where to download the archive, while it is ready. The address works for
    a few hours: read it again to download later."""


def _response(export: BandExport, now: datetime) -> BandExportResponse:
    """What the board sees of an export. One its worker gave up on shows as
    failed, so that the board asks again; one past its days, as expired."""
    status = export.status
    if given_up(export, now):
        status = BandExportStatus.FAILED
    # Past its days, the archive waits for the nightly purge: it is no longer
    # offered.
    elif (
        status is BandExportStatus.READY
        and export.expires_at is not None
        and export.expires_at <= now
    ):
        status = BandExportStatus.EXPIRED

    ready = status is BandExportStatus.READY and export.filename is not None
    return BandExportResponse(
        status=status,
        created_at=export.created_at,
        ready_at=export.ready_at,
        expires_at=export.expires_at,
        size=export.size,
        url=private_files.url(export.filename) if ready and export.filename else None,
    )


@router.get(
    "",
    summary="Get the band's last export",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def get_band_export(
    fanfare: BandFanfare, session: DbSession
) -> BandExportResponse | None:
    """The last export, or null when the band was never exported."""
    export = await latest_export(session, fanfare.id)
    return _response(export, datetime.now(UTC)) if export else None


@router.post(
    "",
    summary="Export the band",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        429: {"description": "The band was already exported today"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def export_band(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BandExportResponse:
    """Start preparing an archive of everything the band holds. Who asked for
    it is told when it is ready. A read-only band can be exported."""
    now = datetime.now(UTC)
    try:
        export = await request_export(session, fanfare, user, now)
    except TooSoon as refusal:
        raise ApiError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=ErrorCode.TOO_MANY_EXPORTS,
            detail="The band was already exported today",
            headers={"Retry-After": str(refusal.retry_after)},
        ) from refusal

    await session.commit()
    if not queue_band_export(export.id):
        export.status = BandExportStatus.FAILED
        await session.commit()

    return _response(export, now)
