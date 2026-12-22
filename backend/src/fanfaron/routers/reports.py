from datetime import date
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Response, status

from fanfaron.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES
from fanfaron.models.fanfare import feature_available
from fanfaron.routers.dependencies import BandFanfare, DbSession, require_board
from fanfaron.services.report import MEDIA_TYPE, file_name, period_bounds, report

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["reports"])


@router.get(
    "/report",
    summary="Report the events and expenses of a period",
    response_class=Response,
    responses={
        200: {
            "content": {MEDIA_TYPE: {}},
            "description": "The report as a spreadsheet to download",
        },
        400: {"description": "Invalid period or time zone"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def export_report(
    fanfare: BandFanfare,
    session: DbSession,
    start: date,
    end: date,
    tz: str = "UTC",
    lang: str = DEFAULT_LOCALE,
) -> Response:
    """The events of the period, and its expenses when the band uses them.

    `tz` is the reader's time zone: it sets where each day starts, and the
    dates written in the file.
    """
    if end < start:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The period ends first"
        )

    try:
        zone = ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown time zone"
        ) from exc

    locale = lang if lang in SUPPORTED_LOCALES else DEFAULT_LOCALE

    try:
        since, until = period_bounds(start, end, zone)
    except OverflowError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Period out of range"
        ) from exc

    content = await report(
        session,
        fanfare.id,
        fanfare.slug,
        since,
        until,
        locale,
        zone,
        with_expenses=feature_available(fanfare, "expenses"),
    )
    name = file_name(fanfare.slug, start, end)
    return Response(
        content=content,
        media_type=MEDIA_TYPE,
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
