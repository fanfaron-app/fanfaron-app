from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from ipaddress import ip_address, ip_network
from typing import Annotated, Any, NamedTuple, Self
from uuid import UUID

from fastapi import BackgroundTasks, Cookie, Depends, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from pydantic import ConfigDict, ValidationError
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Event,
    EventGroupOrganizer,
    EventOrganizer,
    Fanfare,
    Musician,
    User,
    feature_available,
)
from fanfaron.schemas import DocModel
from fanfaron.services.client_version import (
    UNKNOWN_CLIENT,
    client_from_headers,
    record_client_version,
)
from fanfaron.services.cover import is_read_only
from fanfaron.services.demo import note_opened
from fanfaron.services.follow_ups import defer, run_deferred
from fanfaron.services.roster import has_band_access, is_on_roster
from fanfaron.services.session import SESSION_COOKIE, get_session_user_id


class SuccessResponse(DocModel):
    """A bare acknowledgement, for a route whose answer is that it worked.

    Nothing reads the flag: the callers go by the status code, and a failure
    here is an exception carrying its own status rather than `success: false`.
    Declared anyway because it is what these routes already send, and a body
    they emit is part of the contract whether or not anyone looks at it.
    """

    success: bool


class RequestModel(DocModel):
    """Base model for anything a client sends us.

    Refuses unknown fields rather than dropping them. A body is the one place
    where silence is worse than an error: a client that misspells a field would
    otherwise get a 200 and watch nothing happen, which reads as a server bug
    from the outside and shows up nowhere on this side.
    """

    model_config = ConfigDict(use_attribute_docstrings=True, extra="forbid")

    def with_empty_values(self, empty: frozenset[str]) -> Self:
        """This form as the client sent it, empty values included.

        FastAPI reads an empty form value as a missing one. Some routes give
        "empty" a meaning of its own, "clear this field", and installed clients
        send it that way. They pass the fields sent empty here.
        """
        names = empty & self.__class__.model_fields.keys()
        if not names:
            return self

        data: dict[str, Any] = {
            name: getattr(self, name) for name in self.model_fields_set
        } | dict.fromkeys(names, "")
        try:
            return self.model_validate(data)
        except ValidationError as error:
            raise RequestValidationError(
                [{**e, "loc": ("body", *e["loc"])} for e in error.errors()]
            ) from error


async def empty_form_fields(request: Request) -> frozenset[str]:
    """The form fields the client sent empty. The form is already parsed."""
    form = await request.form()
    return frozenset(key for key, value in form.multi_items() if value == "")


EmptyFormFields = Annotated[frozenset[str], Depends(empty_form_fields)]


async def get_redis(request: Request) -> Redis:
    """The Redis client the app opened at startup."""
    redis: Redis = request.state.redis
    return redis


def extract_session_id(
    request: Request,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> str | None:
    """Extract session ID from Authorization Bearer header or cookie."""
    auth_header = request.headers.get("authorization", "")
    if auth_header.startswith("Bearer "):
        return auth_header[7:]

    return session_id


def _is_trusted_proxy(ip: str) -> bool:
    """True if ip matches a configured trusted proxy, given either as an exact
    address or a CIDR network (e.g. the rootless podman subnet behind nginx)."""
    try:
        addr = ip_address(ip)
    except ValueError:
        return False

    for entry in settings.trusted_proxies:
        try:
            if addr in ip_network(entry, strict=False):
                return True
        except ValueError:
            continue

    return False


def client_ip(request: Request) -> str:
    """Best-effort client IP for rate limiting.

    Granian has no uvicorn-style --proxy-headers, so behind nginx we honour the
    proxy-set X-Real-IP header, but only when the direct peer is a configured
    trusted proxy (otherwise the header would be client-spoofable).
    """
    direct = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(direct):
        return request.headers.get("x-real-ip", direct)

    return direct


ClientIP = Annotated[str, Depends(client_ip)]
DbSession = Annotated[AsyncSession, Depends(get_session)]
RedisConn = Annotated[Redis, Depends(get_redis)]
SessionId = Annotated[str | None, Depends(extract_session_id)]


async def defer_follow_ups(session: DbSession, background: BackgroundTasks) -> None:
    """Send the billing e-mails after the response. The person does not wait
    for the mail server."""
    defer(session)
    background.add_task(run_deferred, session)


async def get_current_user(
    request: Request,
    session: DbSession,
    redis: RedisConn,
    session_id: SessionId,
) -> User:
    """Resolve the authenticated user from session cookie or Bearer token, and
    remember which version of the app they run."""
    if not session_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    user_id = await get_session_user_id(redis, session_id)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid session",
        )

    result = await session.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    # Suspending deletes the account's sessions. This catches one created
    # while the suspension was being saved.
    if user.suspended_at:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account suspended",
        )

    # The web app's first session check leaves without its version headers,
    # so that the browser can answer it with the copy it preloaded
    # (static/boot.js). It is the only no-cors request the app sends. The
    # next request records the version.
    if request.headers.get("sec-fetch-mode") != "no-cors":
        client = client_from_headers(request.headers) or UNKNOWN_CLIENT
        await record_client_version(session, redis, user.id, client)

    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_identity(user: User) -> None:
    """Raise 403 unless the account has been through the identity step.

    Everything a band shows of somebody is read off their profile, so an
    account with no name would be published as its e-mail address or its phone
    number instead. The web client already sends such an account to `/welcome`;
    the rule lives here as well, or it only holds for clients that choose to
    follow it.
    """
    if not user.name.strip():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Set your name first",
        )


async def get_identified_user(user: CurrentUser) -> User:
    """The authenticated user, refused until they have set a name."""
    require_identity(user)
    return user


IdentifiedUser = Annotated[User, Depends(get_identified_user)]


# Reading never changes a band, so these go through whatever its cover.
_READING_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_ALLOWED_WHEN_READ_ONLY = "_allowed_when_read_only"


def allowed_when_read_only[Handler](handler: Handler) -> Handler:
    """Let a route that writes go through while its band is read-only.

    For what each musician keeps the hand on, and for what lets people leave
    or erase data: leaving, removing a member, one's own settings, deleting the
    band. Changing a member's role is let through too: the last board member
    can only leave once somebody else is on the board. Every other write is refused, including the routes added later, so
    forgetting this decorator refuses too much rather than too little. Put it
    under the route decorator, so it marks the handler before the route is
    registered.
    """
    setattr(handler, _ALLOWED_WHEN_READ_ONLY, True)
    return handler


def _may_write_read_only(request: Request) -> bool:
    """Whether the route being called was marked `allowed_when_read_only`."""
    endpoint = request.scope.get("endpoint")
    return bool(getattr(endpoint, _ALLOWED_WHEN_READ_ONLY, False))


async def refuse_new_members_if_read_only(
    session: AsyncSession, fanfare: Fanfare
) -> None:
    """Raise 403 when the band is read-only: nobody joins it for now.

    For the ways in that do not go through `fanfare_member`: an invitation
    link, and a personal invitation being accepted. The links are only frozen,
    so they work again once the band has cover.
    """
    if await is_read_only(session, fanfare, datetime.now(UTC)):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.BAND_NOT_ACCEPTING_MEMBERS,
            detail="This band does not take new members for now",
        )


def refuse_in_demo(fanfare: Fanfare) -> None:
    """Raise 403 in a demo band: its musicians are made up, so nobody real is
    invited into it."""
    if fanfare.is_demo:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.DEMO_BAND,
            detail="A demo band takes no new members",
        )


class Membership(NamedTuple):
    """A band and the caller's standing in it."""

    fanfare: Fanfare
    musician: Musician


async def fanfare_member(
    slug: str, user: CurrentUser, session: DbSession, request: Request
) -> Membership:
    """Resolve the band named in the path and check the caller may reach it.

    Guests are let through: they are off the line-up but read everything a
    member does.

    A dependency rather than a helper each handler calls, for two reasons.
    Access is the kind of rule that must not be possible to forget — a handler
    that omits it still compiles and still answers, with somebody else's band's
    data. And FastAPI resolves a dependency once per request, so the routers
    that gate a whole section on `require_feature` stop paying for this lookup
    twice.

    It also refuses a write to a read-only band, for the same reason: a route
    cannot forget it.
    """
    require_identity(user)

    result = await session.execute(select(Fanfare).where(Fanfare.slug == slug))
    fanfare = result.scalar_one_or_none()
    if not fanfare:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Fanfare not found",
        )

    musician_result = await session.execute(
        select(Musician).where(
            Musician.user_id == user.id,
            Musician.fanfare_id == fanfare.id,
        )
    )
    musician = musician_result.scalar_one_or_none()
    if not musician or not has_band_access(musician):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not a musician of this fanfare",
        )

    if fanfare.deletion_requested_at and not musician.is_board:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.BAND_SCHEDULED_FOR_DELETION,
            detail="Fanfare is scheduled for deletion",
        )

    if (
        request.method not in _READING_METHODS
        and not _may_write_read_only(request)
        and await is_read_only(session, fanfare, datetime.now(UTC))
    ):
        # The header lets the app notice, whatever the request, that the band
        # it shows as changeable has become read-only, and reload its state.
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.BAND_READ_ONLY,
            detail="This band is read-only",
            headers={"X-Band-Read-Only": "1"},
        )

    # A demo band in use is kept: one nobody opens is deleted after a while.
    if note_opened(fanfare, datetime.now(UTC)):
        await session.commit()

    return Membership(fanfare, musician)


Member = Annotated[Membership, Depends(fanfare_member)]


async def _band_fanfare(member: Member) -> Fanfare:
    """The band named in the path."""
    return member.fanfare


async def _band_musician(member: Member) -> Musician:
    """The caller's membership of the band named in the path."""
    return member.musician


async def require_board(member: Member) -> None:
    """Route dependency that 403s unless the caller sits on the band's board.

    For the routes that gate on the board without otherwise caring who is
    asking; those that do want the row take `BoardMember` instead.
    """
    if not member.musician.is_board:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members only",
        )


async def _board_musician(member: Member) -> Musician:
    """The caller's membership, refused unless they sit on the board."""
    await require_board(member)
    return member.musician


# Three views of one lookup. Declaring the one a handler needs says what it
# requires in its signature, where the reader and the schema both see it,
# instead of in a line of its body that can be left out.
BandFanfare = Annotated[Fanfare, Depends(_band_fanfare)]
BandMusician = Annotated[Musician, Depends(_band_musician)]
BoardMember = Annotated[Musician, Depends(_board_musician)]


async def can_edit_event(
    event_id: UUID,
    musician: Musician,
    session: AsyncSession,
) -> bool:
    """True if the musician may edit the event: board members, one of its
    organizers, or an organizer of its group. An organizer's reach stops at
    those events.

    Being on the line-up is checked here rather than trusted from the
    `EventOrganizer` row: designating an organizer requires it, but the row
    outlives the membership, and demoting somebody to guest is the only way this
    app has of setting them aside."""
    if not is_on_roster(musician):
        return False

    if musician.is_board:
        return True

    result = await session.execute(
        select(EventOrganizer.id)
        .where(
            EventOrganizer.event_id == event_id,
            EventOrganizer.musician_id == musician.id,
        )
        .limit(1)
    )
    if result.scalar_one_or_none() is not None:
        return True

    # An organizer of the event's group edits each of its events.
    result = await session.execute(
        select(EventGroupOrganizer.id)
        .join(Event, col(Event.group_id) == col(EventGroupOrganizer.group_id))
        .where(Event.id == event_id, EventGroupOrganizer.musician_id == musician.id)
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def require_event_editor(
    event_id: UUID,
    musician: Musician,
    session: AsyncSession,
) -> None:
    """Raise 403 unless the musician may edit the event."""
    if not await can_edit_event(event_id, musician, session):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members or event organizers only",
        )


def require_feature(section: str) -> Callable[..., Awaitable[None]]:
    """Router dependency that 403s when a section is disabled for the band."""

    async def guard(member: Member) -> None:
        if not feature_available(member.fanfare, section):
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.SECTION_DISABLED,
                detail=f"The {section} section is disabled for this band",
            )

    return guard
