from datetime import UTC, datetime
from typing import Annotated, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import Field
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.database import get_session
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import negotiate_locale
from fanfaron.models import (
    Diet,
    Fanfare,
    GarmentCut,
    GarmentSize,
    Invitation,
    InvitationKind,
    Musician,
    MusicianRole,
    OTPPurpose,
    User,
    feature_flags,
)
from fanfaron.routers.band import (
    FeatureFlagsResponse,
)
from fanfaron.routers.dependencies import (
    ClientIP,
    CurrentUser,
    DbSession,
    RequestModel,
    SuccessResponse,
    client_ip,
    extract_session_id,
    get_redis,
)
from fanfaron.schemas import DocModel
from fanfaron.services.bands import may_create_bands
from fanfaron.services.calendar import (
    build_user_calendar_url,
    build_user_confirmed_calendar_url,
)
from fanfaron.services.cover import (
    CoverState,
    band_blocking_creation,
    cover_from,
    covers_by_band,
)
from fanfaron.services.getting_started import getting_started_until
from fanfaron.services.identifier import NormalizedIdentifier
from fanfaron.services.invitations import (
    BoardInvitationResponse,
    board_invitation_response,
)
from fanfaron.services.otp import (
    create_otp,
    has_pending_otp,
    send_otp,
    verify_otp,
)
from fanfaron.services.rate_limit import (
    SendCheck,
    check_otp_send,
    check_otp_verify,
    raise_if_phone_unusable,
    record_otp_send,
    record_otp_verify_failure,
    reset_otp_limits,
)
from fanfaron.services.session import (
    clear_session_cookie,
    create_session,
    delete_session,
    refresh_session,
    set_session_cookie,
)
from fanfaron.services.storage import avatar_url, logo_url
from fanfaron.services.visibility import (
    inviter_name,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


# --- Request / Response models ---


class LoginRequest(RequestModel):
    identifier: NormalizedIdentifier
    """Email address or phone number."""


class LoginResponse(DocModel):
    sent_to: str
    """Delivery method: 'email' or 'phone'."""

    retry_after: int
    """Seconds to wait before another code can be requested."""


class LoginVerifyRequest(RequestModel):
    identifier: NormalizedIdentifier
    """Email address or phone number."""

    code: str = Field(min_length=6, max_length=6)
    """6-digit OTP code."""


class LoginVerifyResponse(DocModel):
    user_exists: bool
    """Whether the user already existed."""

    has_fanfares: bool
    """Whether the user belongs to any fanfare."""

    session_id: str
    """Session token for native mobile authentication."""


class BandRefResponse(DocModel):
    """A band named in another answer."""

    name: str
    slug: str


class MeUserResponse(DocModel):
    """The account itself, as its owner reads it."""

    id: UUID
    name: str
    email: str | None
    phone: str | None
    avatar: str | None
    calendar_url: str
    """Every band's events in one feed, keyed by a token of the account's own."""

    calendar_confirmed_url: str
    """The same feed with the confirmed events only."""

    garment_cut: GarmentCut | None
    garment_size: GarmentSize | None
    diet: Diet | None
    """What the band orders and cooks for them, or null where they did not say."""

    locale: str | None
    """Language the app is read in, or null until the app reports it."""

    timezone: str | None
    """Time zone the app is read in, or null until the app reports it."""

    can_create_bands: bool
    """Whether the account may found a band: anyone while creation is open,
    otherwise only the accounts the operator allowed."""

    band_creation_blocked_by: BandRefResponse | None
    """The band that keeps the account from founding another one: a band whose
    board it sits on, in its free months or read-only. Null when none does."""


class CoverResponse(DocModel):
    """What the band's members may do with it right now."""

    state: CoverState
    """`free` in its free months, `covered` with cover or before billing is
    launched, `read_only` when nobody may change it."""
    until: datetime | None
    """When the free months and the cover run out. Null when they have no end,
    and for a read-only band."""


class MeMembershipResponse(FeatureFlagsResponse):
    """One band the account belongs to, with the reader's standing in it.

    Carries the band's toggles because the shell decides which sections to draw
    before it has asked the band for anything.
    """

    id: UUID
    name: str
    slug: str
    tagline: str | None
    logo: str | None
    musician_id: UUID
    """The membership, or the invitation while `is_pending`."""
    role: str
    """The role held, or offered while `is_pending`."""
    is_board: bool
    is_pending: bool
    """Invited, not joined yet."""
    primary_instrument_id: UUID | None
    created_at: datetime
    """When the band was created."""
    cover: CoverResponse
    is_demo: bool = False
    """A demo band, full of made-up content: the account's own, to try the app.
    It shows in the all-bands views, but not in the personal calendar feed."""
    is_second_demo: bool = False
    """The second band of the account's demo band, which goes with it. It
    comes after the demo band in the list."""
    getting_started_until: datetime | None = None
    """Until when the band's board sees the getting started card. Null for a
    band that shows none."""
    invited_by_name: str | None = None
    """While `is_pending`, the name of the person who sent the invitation. Null
    when it came from the Fanfaron team, or the account is gone or nameless."""
    invitation_expires_at: datetime | None = None
    """While `is_pending`, when the invitation lapses."""
    board_seat_needed: bool = False
    """While `is_pending` for a board seat: the band has nobody on its board
    yet, so the seat cannot be turned down for a member's place."""
    board_invitation: BoardInvitationResponse | None = None
    """For a member, the invitation onto the board they have not answered
    yet."""


class MeResponse(DocModel):
    """Who the reader is and which bands they belong to: the first call the app
    makes, and what the whole shell is drawn from."""

    user: MeUserResponse
    fanfares: list[MeMembershipResponse]


# --- Endpoints ---


def _raise_send_blocked(check: SendCheck) -> NoReturn:
    """Translate a blocked send decision into the matching HTTP error."""
    raise_if_phone_unusable(check.reason)
    if check.reason == "global_cap":
        raise ApiError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=ErrorCode.SMS_UNAVAILABLE,
            detail="SMS temporarily unavailable",
            headers={"Retry-After": str(check.retry_after)},
        )

    if check.reason == "sms_disabled":
        # Kill-switch, not transient: no Retry-After.
        raise ApiError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=ErrorCode.SMS_UNAVAILABLE,
            detail="SMS temporarily unavailable",
        )

    raise ApiError(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        code=ErrorCode.TOO_MANY_REQUESTS,
        detail="Too many requests",
        headers={"Retry-After": str(check.retry_after)},
    )


async def perform_otp_send(
    redis: Redis,
    session: AsyncSession,
    identifier: str,
    request: Request,
    purpose: OTPPurpose,
) -> tuple[str, int]:
    """Run the full guarded OTP send: rate-limit check, create, record, send.

    Returns (sent_to, cooldown_seconds), and raises the matching HTTPException
    when the send is blocked or delivery fails. Shared by login and profile
    identity changes so both honour the kill-switch, region/mobile filter and
    anti-pumping limits; the purpose is what keeps the two codes apart.
    """
    ip = client_ip(request)
    check = await check_otp_send(redis, identifier, ip)
    if not check.allowed:
        _raise_send_blocked(check)

    otp = await create_otp(session=session, identifier=identifier, purpose=purpose)
    cooldown = await record_otp_send(redis, identifier, ip)

    locale = negotiate_locale(request.headers.get("accept-language"))
    success, sent_to = await send_otp(otp, redis, locale)
    if not success:
        raise ApiError(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code=ErrorCode.OTP_SEND_FAILED,
            detail="Failed to send OTP",
        )

    return sent_to, cooldown


@router.post(
    "/login",
    summary="Request OTP code",
    responses={
        400: {"description": "Phone number not supported"},
        429: {"description": "Too many requests"},
        500: {"description": "Failed to send OTP"},
        503: {"description": "SMS temporarily unavailable"},
    },
)
async def login(
    payload: LoginRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> LoginResponse:
    """Send a one-time password, subject to anti-abuse rate limits."""
    sent_to, cooldown = await perform_otp_send(
        redis, session, payload.identifier, request, OTPPurpose.LOGIN
    )
    return LoginResponse(sent_to=sent_to, retry_after=cooldown)


@router.post(
    "/login/verify",
    summary="Verify OTP code",
    responses={
        400: {"description": "Invalid or expired code"},
        403: {"description": "Account suspended"},
    },
)
async def login_verify(
    payload: LoginVerifyRequest,
    response: Response,
    ip: ClientIP,
    session: Annotated[AsyncSession, Depends(get_session)],
    redis: Annotated[Redis, Depends(get_redis)],
) -> LoginVerifyResponse:
    """Verify the OTP code and create a session. Creates user if new."""
    identifier = payload.identifier

    verify_retry = await check_otp_verify(redis, identifier, ip)
    if verify_retry is not None:
        raise ApiError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=ErrorCode.TOO_MANY_ATTEMPTS,
            detail="Too many attempts",
            headers={"Retry-After": str(verify_retry)},
        )

    otp = await verify_otp(
        session=session,
        identifier=identifier,
        code=payload.code,
        purpose=OTPPurpose.LOGIN,
    )

    if not otp:
        await record_otp_verify_failure(
            redis,
            identifier,
            ip,
            code_pending=await has_pending_otp(session, identifier),
        )
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_CODE,
            detail="Invalid or expired code",
        )

    await reset_otp_limits(redis, identifier)

    is_email = "@" in identifier
    if is_email:
        user_stmt = select(User).where(User.email == identifier)
    else:
        user_stmt = select(User).where(User.phone == identifier)

    user_result = await session.execute(user_stmt)
    user = user_result.scalar_one_or_none()

    if user and user.suspended_at:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.ACCOUNT_SUSPENDED,
            detail="Account suspended",
        )

    user_exists = user is not None
    has_fanfares = False

    if not user:
        user = User(
            name="",
            email=identifier if is_email else None,
            phone=identifier if not is_email else None,
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
    else:
        # A band the account is in, was in, or is invited into.
        musician = await session.execute(
            select(Musician.id).where(Musician.user_id == user.id).limit(1)
        )
        invitation = await session.execute(
            select(Invitation.id)
            .where(
                Invitation.user_id == user.id,
                col(Invitation.resolved_at).is_(None),
                col(Invitation.expires_at) > datetime.now(UTC),
            )
            .limit(1)
        )
        has_fanfares = (
            musician.scalar_one_or_none() is not None
            or invitation.scalar_one_or_none() is not None
        )

    session_id = await create_session(redis, user.id)
    set_session_cookie(response, session_id)

    return LoginVerifyResponse(
        user_exists=user_exists, has_fanfares=has_fanfares, session_id=session_id
    )


@router.get(
    "/me",
    summary="Get current user",
    responses={401: {"description": "Not authenticated"}},
)
async def get_me(
    user: CurrentUser,
    response: Response,
    session: DbSession,
    redis: Annotated[Redis, Depends(get_redis)],
    session_id: Annotated[str | None, Depends(extract_session_id)],
) -> MeResponse:
    """Get the authenticated user's profile and fanfare memberships."""
    assert session_id  # guaranteed by CurrentUser dependency
    await refresh_session(redis, session_id)
    set_session_cookie(response, session_id)

    # One statement: a band deleted meanwhile, such as a demo band started
    # over, drops out of the list rather than failing the request.
    membership_result = await session.execute(
        select(Musician, Fanfare)
        .join(Fanfare, col(Fanfare.id) == col(Musician.fanfare_id))
        .where(
            col(Musician.user_id) == user.id,
            col(Musician.left_at).is_(None),
        )
        # The apps installed before the second demo band take the first demo
        # band of the list as the account's demo.
        .order_by(col(Fanfare.demo_parent_id).is_not(None))
    )
    memberships = membership_result.all()
    # The invitations still waiting show as memberships not joined yet: the app
    # draws the invitation from them.
    now = datetime.now(UTC)
    invitation_result = await session.execute(
        select(Invitation, Fanfare)
        .join(Fanfare, col(Fanfare.id) == col(Invitation.fanfare_id))
        .where(
            col(Invitation.user_id) == user.id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > now,
        )
        .options(selectinload(Invitation.invited_by))
        .order_by(col(Invitation.created_at))
    )
    # A member invited onto the board answers from their membership.
    rows = invitation_result.all()
    to_board = {i.fanfare_id: i for i, _f in rows if i.kind == InvitationKind.BOARD}
    invitations = [(i, f) for i, f in rows if i.kind == InvitationKind.BAND]
    # The bands offering a board seat that have nobody on their board yet.
    seat_bands = [f.id for i, f in invitations if i.role == MusicianRole.BOARD]
    boardless: set[UUID] = set()
    if seat_bands:
        seated = await session.execute(
            select(Musician.fanfare_id).where(
                col(Musician.fanfare_id).in_(seat_bands),
                Musician.role == MusicianRole.BOARD,
                col(Musician.left_at).is_(None),
            )
        )
        boardless = set(seat_bands) - set(seated.scalars())

    covers = await covers_by_band(
        session,
        [fanfare.id for _m, fanfare in memberships]
        + [fanfare.id for _i, fanfare in invitations],
    )

    def standing(
        fanfare: Fanfare,
        *,
        musician_id: UUID,
        role: MusicianRole,
        is_pending: bool,
        primary_instrument_id: UUID | None,
        invitation: Invitation | None = None,
    ) -> MeMembershipResponse:
        """The account's standing in one band. An invitation adds who sent it,
        until when it holds, and whether its board seat is needed. A membership
        adds the invitation onto the board it may have."""
        inviter = invitation.invited_by if invitation else None
        return MeMembershipResponse(
            id=fanfare.id,
            name=fanfare.name,
            slug=fanfare.slug,
            tagline=fanfare.tagline,
            logo=logo_url(fanfare.logo),
            musician_id=musician_id,
            role=role.value,
            is_board=role == MusicianRole.BOARD,
            is_pending=is_pending,
            primary_instrument_id=primary_instrument_id,
            created_at=fanfare.created_at,
            is_demo=fanfare.is_demo,
            is_second_demo=fanfare.demo_parent_id is not None,
            getting_started_until=getting_started_until(fanfare),
            cover=CoverResponse.model_validate(
                cover_from(fanfare, covers[fanfare.id], now), from_attributes=True
            ),
            invited_by_name=inviter_name(inviter),
            invitation_expires_at=invitation.expires_at if invitation else None,
            board_seat_needed=invitation is not None and fanfare.id in boardless,
            board_invitation=(
                None
                if invitation is not None
                else board_invitation_response(to_board.get(fanfare.id))
            ),
            **feature_flags(fanfare),
        )

    fanfares = [
        standing(
            fanfare,
            musician_id=m.id,
            role=m.role,
            is_pending=False,
            primary_instrument_id=m.primary_instrument_id,
        )
        for m, fanfare in memberships
    ] + [
        standing(
            fanfare,
            musician_id=invitation.id,
            role=invitation.role,
            is_pending=True,
            primary_instrument_id=None,
            invitation=invitation,
        )
        for invitation, fanfare in invitations
    ]
    blocking = await band_blocking_creation(session, user, now)

    return MeResponse(
        user=MeUserResponse(
            id=user.id,
            name=user.name,
            email=user.email,
            phone=user.phone,
            avatar=avatar_url(user.avatar),
            calendar_url=build_user_calendar_url(user.calendar_token),
            calendar_confirmed_url=build_user_confirmed_calendar_url(
                user.calendar_token
            ),
            garment_cut=user.garment_cut,
            garment_size=user.garment_size,
            diet=user.diet,
            locale=user.locale,
            timezone=user.timezone,
            can_create_bands=may_create_bands(user, now),
            band_creation_blocked_by=(
                BandRefResponse(name=blocking.name, slug=blocking.slug)
                if blocking
                else None
            ),
        ),
        fanfares=fanfares,
    )


@router.post("/logout", summary="Logout")
async def logout(
    response: Response,
    redis: Annotated[Redis, Depends(get_redis)],
    session_id: Annotated[str | None, Depends(extract_session_id)],
) -> SuccessResponse:
    """Delete the current session and clear the session cookie."""
    if session_id:
        await delete_session(redis, session_id)

    clear_session_cookie(response)
    return SuccessResponse(success=True)
