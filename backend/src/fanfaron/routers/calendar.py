from fastapi import APIRouter, HTTPException, status
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import Fanfare, Musician, User
from fanfaron.models.base import new_calendar_token
from fanfaron.routers.dependencies import (
    BandMusician,
    CurrentUser,
    DbSession,
    allowed_when_read_only,
)
from fanfaron.schemas import DocModel
from fanfaron.services.calendar import (
    build_fanfare_calendar,
    build_fanfare_calendar_url,
    build_fanfare_confirmed_calendar_url,
    build_public_calendar,
    build_user_calendar,
    build_user_calendar_url,
    build_user_confirmed_calendar_url,
)
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.roster import has_band_access

router = APIRouter(prefix="/api/calendar", tags=["calendar"])


class UserCalendarUrlResponse(DocModel):
    """The account's own feeds, every band together: the events it answered
    present to, and the confirmed ones among them."""

    calendar_url: str
    calendar_confirmed_url: str


class FanfareCalendarUrlsResponse(DocModel):
    """One band's feeds: everything, and confirmed events only."""

    calendar_url: str
    calendar_confirmed_url: str


ICS_MEDIA_TYPE = "text/calendar; charset=utf-8"


async def _user_for_token(token: str, session: AsyncSession) -> User:
    """Resolve the user a personal feed token belongs to."""
    result = await session.execute(select(User).where(User.calendar_token == token))
    user = result.scalar_one_or_none()
    if not user or user.suspended_at:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    return user


async def _fanfare_for_token(token: str, session: AsyncSession) -> tuple[Fanfare, str]:
    """Resolve the band a feed token grants access to, if it still does, and the
    language of the member it belongs to.

    A membership that has lapsed, a suspended account, or a band on its way
    out, answers the same 404 as an unknown token: the holder of a feed URL
    learns only that it no longer serves a calendar, which is all a calendar
    client needs in order to drop the subscription. A band being deleted stops answering everywhere else already;
    a feed URL is not the place it keeps talking.
    """
    result = await session.execute(
        select(Musician).where(Musician.calendar_token == token)
    )
    musician = result.scalar_one_or_none()
    if not musician or not has_band_access(musician):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    fanfare_result = await session.execute(
        select(Fanfare).where(Fanfare.id == musician.fanfare_id)
    )
    fanfare = fanfare_result.scalar_one()
    if fanfare.deletion_requested_at:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    owner = (
        await session.execute(select(User).where(User.id == musician.user_id))
    ).scalar_one()
    if owner.suspended_at:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    return fanfare, recipient_locale(owner)


@router.get("/user/{token}.ics", summary="Personal calendar feed")
async def user_calendar_feed(token: str, session: DbSession) -> Response:
    """ICS feed of events where the user responded Present."""
    user = await _user_for_token(token, session)
    cal = await build_user_calendar(session, user)
    return Response(content=cal.to_ical(), media_type=ICS_MEDIA_TYPE)


@router.get("/user/{token}/confirmed.ics", summary="Personal confirmed calendar feed")
async def user_confirmed_calendar_feed(token: str, session: DbSession) -> Response:
    """ICS feed of confirmed events where the user responded Present."""
    user = await _user_for_token(token, session)
    cal = await build_user_calendar(session, user, confirmed_only=True)
    return Response(content=cal.to_ical(), media_type=ICS_MEDIA_TYPE)


@router.get("/fanfare/{token}.ics", summary="Fanfare calendar feed")
async def fanfare_calendar_feed(token: str, session: DbSession) -> Response:
    """ICS feed of all events for the band the token's member belongs to."""
    fanfare, locale = await _fanfare_for_token(token, session)
    cal = await build_fanfare_calendar(
        session, fanfare, locale, events=fanfare.events_enabled
    )
    return Response(content=cal.to_ical(), media_type=ICS_MEDIA_TYPE)


@router.get(
    "/fanfare/{token}/confirmed.ics",
    summary="Fanfare confirmed calendar feed",
)
async def fanfare_confirmed_calendar_feed(token: str, session: DbSession) -> Response:
    """ICS feed of confirmed events for the band the token's member belongs to."""
    fanfare, locale = await _fanfare_for_token(token, session)
    cal = await build_fanfare_calendar(
        session, fanfare, locale, confirmed_only=True, events=fanfare.events_enabled
    )
    return Response(content=cal.to_ical(), media_type=ICS_MEDIA_TYPE)


@router.get("/public/{token}.ics", summary="Public calendar of a band")
async def public_calendar_feed(token: str, session: DbSession) -> Response:
    """ICS feed of a band's confirmed public events, for its website: their
    name, dates and place only. A band on its way out answers 404, as an
    unknown token does.

    Any website may read it from its own pages, so a calendar widget in the
    browser works too. The feed is meant to be published and the request
    carries no cookie, so allowing every origin gives nothing away.
    """
    fanfare = (
        await session.execute(
            select(Fanfare).where(Fanfare.public_calendar_token == token)
        )
    ).scalar_one_or_none()
    if not fanfare or fanfare.deletion_requested_at:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    cal = await build_public_calendar(session, fanfare)
    return Response(
        content=cal.to_ical(),
        media_type=ICS_MEDIA_TYPE,
        headers={"Access-Control-Allow-Origin": "*"},
    )


@router.post("/user/regenerate", summary="Regenerate the personal feed URL")
async def regenerate_user_feed(
    user: CurrentUser, session: DbSession
) -> UserCalendarUrlResponse:
    """Mint a new personal feed token, killing every URL handed out so far."""
    user.calendar_token = new_calendar_token()
    session.add(user)
    await session.commit()
    return UserCalendarUrlResponse(
        calendar_url=build_user_calendar_url(user.calendar_token),
        calendar_confirmed_url=build_user_confirmed_calendar_url(user.calendar_token),
    )


# The band feed is re-rolled from the band's own settings, so the endpoint lives
# under the fanfare prefix like every other per-band setting — and out of the way
# of the feed routes above, where the same path position holds a token.
fanfare_calendar_router = APIRouter(prefix="/api/fanfare/{slug}", tags=["calendar"])


@fanfare_calendar_router.post(
    "/calendar/regenerate",
    summary="Regenerate the band feed URLs",
)
@allowed_when_read_only
async def regenerate_fanfare_feed(
    musician: BandMusician, session: DbSession
) -> FanfareCalendarUrlsResponse:
    """Mint a new band feed token for the calling member only.

    One member re-rolling their own token leaves everyone else's subscriptions
    alone — which is the whole point of the tokens being per member.
    """
    musician.calendar_token = new_calendar_token()
    session.add(musician)
    await session.commit()
    return FanfareCalendarUrlsResponse(
        calendar_url=build_fanfare_calendar_url(musician.calendar_token),
        calendar_confirmed_url=build_fanfare_confirmed_calendar_url(
            musician.calendar_token
        ),
    )
