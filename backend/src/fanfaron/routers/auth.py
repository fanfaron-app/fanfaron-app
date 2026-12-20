from base64 import b64decode, b64encode
from datetime import UTC, datetime
from typing import Annotated, Any, NoReturn
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import Field
from redis.asyncio import Redis
from sqlalchemy import and_, case, func, or_, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.database import get_session
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import negotiate_locale
from fanfaron.models import (
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    ConfirmationStatus,
    Diet,
    Event,
    Expense,
    ExpenseStatus,
    Fanfare,
    GarmentCut,
    GarmentSize,
    Invitation,
    InvitationKind,
    Musician,
    MusicianRole,
    OTPPurpose,
    Piece,
    Setlist,
    User,
    feature_available,
    feature_flags,
)
from fanfaron.models.base import EventType
from fanfaron.routers.activity import ActivityFeedResponse
from fanfaron.routers.announcements import AnnouncementSummaryResponse
from fanfaron.routers.dependencies import (
    ClientIP,
    CurrentUser,
    DbSession,
    IdentifiedUser,
    RequestModel,
    SuccessResponse,
    client_ip,
    extract_session_id,
    get_redis,
)
from fanfaron.routers.events import (
    THROUGH_DESCRIPTION,
    ConflictResponse,
    EventFilter,
    EventRowResponse,
    FeatureFlagsResponse,
    _encode_event_cursor,
    _parse_event_types,
    _parse_statuses,
    alternate_kind,
    answer_status,
    group_ref,
    in_period,
    reaching_index_limit,
    reaching_limit,
    whole_groups,
    whole_groups_index_limit,
)
from fanfaron.routers.expenses import (
    ExpenseByEventResponse,
    ExpenseByMusicianResponse,
    ExpenseResponse,
    _decode_expense_cursor,
    _encode_expense_cursor,
    _expense_query,
    _parse_expense_statuses,
    _serialize_expense,
    by_event_fields,
    by_event_query,
)
from fanfaron.routers.pieces import (
    PieceSummaryResponse,
    _decode_piece_cursor,
    _encode_piece_cursor,
    _piece_query,
)
from fanfaron.routers.setlists import (
    SetlistResponse,
    _setlist_query,
    setlist_timing,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import (
    count_unseen,
    list_activity,
    mark_seen,
    serialize_feed,
)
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
from fanfaron.services.event_dates import (
    conflict_type,
    imminent_clause,
    past_list_clause,
    upcoming_clause,
    upcoming_list_clause,
)
from fanfaron.services.event_groups import groups_of
from fanfaron.services.expense_sums import (
    pending_count,
    pending_due,
    pending_total,
    with_category,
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
from fanfaron.services.roster import band_access_clauses, has_left, on_roster_clauses
from fanfaron.services.search import title_matches
from fanfaron.services.session import (
    clear_session_cookie,
    create_session,
    delete_session,
    refresh_session,
    set_session_cookie,
)
from fanfaron.services.storage import avatar_url, logo_url
from fanfaron.services.visibility import (
    display_name,
    inviter_name,
    visible_avatar,
    visible_identity,
    visible_name,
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


class FanfareContextResponse(DocModel):
    """Which band a row belongs to.

    Every aggregated row carries this: the route no longer names a band, so a
    reader cannot tell where a row comes from without it.
    """

    fanfare_name: str
    fanfare_slug: str
    fanfare_logo: str | None


class AggregatedConflictResponse(ConflictResponse):
    """A clash as the aggregated view reports it. The same fields as a band's
    list, under a name of its own in the API schema."""


class MyEventResponse(EventRowResponse, FanfareContextResponse):
    """An event, from the reader's whole-life view: a row, its band, and what
    clashes with it in the reader's other bands."""

    conflicts: list[AggregatedConflictResponse]


class MyEventListResponse(DocModel):
    """One page of events across every band the reader plays in."""

    items: list[MyEventResponse]
    next_cursor: str | None


class MyAnnouncementResponse(AnnouncementSummaryResponse, FanfareContextResponse):
    """An announcement, from the aggregated view."""


class MyPieceResponse(PieceSummaryResponse, FanfareContextResponse):
    """A tune, from the aggregated library."""


class MyPieceListResponse(DocModel):
    """One page of the aggregated library."""

    items: list[MyPieceResponse]
    next_cursor: str | None


class MyExpenseByMusicianResponse(ExpenseByMusicianResponse, FanfareContextResponse):
    """What one member is owed, in one named band."""


class MyExpenseByEventResponse(ExpenseByEventResponse, FanfareContextResponse):
    """What one event cost, in one named band."""


class MyExpenseByMusicianListResponse(DocModel):
    """The per-person reimbursement view across the bands the reader chairs."""

    items: list[MyExpenseByMusicianResponse]
    next_offset: int | None


class MyExpenseByEventListResponse(DocModel):
    """The per-event reimbursement view across the bands the reader chairs."""

    items: list[MyExpenseByEventResponse]
    next_offset: int | None


class BadgeCountsResponse(DocModel):
    """What is waiting for the reader in one band."""

    unanswered_events: int
    unread_announcements: int
    pending_expenses: int
    """Board only: nobody else acts on a claim, so it is zero for a member."""

    unseen_activity: int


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
    responses={400: {"description": "Invalid or expired code"}},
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


def _encode_dashboard_cursor(index: int) -> str:
    """Encode a dashboard pagination cursor."""
    return b64encode(str(index).encode()).decode()


def _decode_dashboard_cursor(cursor: str) -> int:
    """Decode a dashboard pagination cursor."""
    try:
        return int(b64decode(cursor).decode())
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(status_code=400, detail="Invalid cursor") from e


async def _ended_page(
    session: DbSession,
    fanfare_ids: list[UUID],
    statuses: list[str],
    types: list[str],
    cursor: str | None,
    limit: int,
    through: str | None,
) -> tuple[list[Event], str | None]:
    """A page of the events over in the bands, the latest first, and the
    cursor of the next page. A first page reaches the event `through`."""
    stmt = select(Event).where(
        col(Event.fanfare_id).in_(fanfare_ids),
        col(Event.confirmation_status).in_(statuses),
    )
    if types:
        stmt = stmt.where(col(Event.event_type).in_(types))
    now = datetime.now(UTC)
    stmt = in_period(stmt, EventFilter.ENDED, now, cursor, whole_groups=True)
    if not cursor:
        limit = await reaching_limit(
            session, stmt, EventFilter.ENDED, now, through, limit
        )
    rows = list((await session.execute(stmt.limit(limit + 1))).scalars().all())
    rows, limit = await whole_groups(session, stmt, EventFilter.ENDED, now, rows, limit)
    page = rows[:limit]
    if len(rows) <= limit:
        return page, None
    return page, _encode_event_cursor(page[-1].start_date, page[-1].id)


def _period_query(
    fanfare_ids: list[UUID], filter: EventFilter, now: datetime
) -> SelectOfScalar[Event]:
    """Every event of the bands in the period of a list that is not over yet."""
    stmt = select(Event).where(col(Event.fanfare_id).in_(fanfare_ids))
    # The id breaks ties, as in a band's list: two events at the same time keep
    # one order, so the pages and the swipe through them never swap them.
    if filter == EventFilter.PAST:
        return stmt.where(past_list_clause(now)).order_by(
            col(Event.start_date).desc(), col(Event.id).desc()
        )
    if filter == EventFilter.IMMINENT:
        return stmt.where(imminent_clause(now)).order_by(
            col(Event.start_date).asc(), col(Event.id).asc()
        )
    return stmt.where(upcoming_list_clause(now, whole_groups=True)).order_by(
        col(Event.start_date).asc(), col(Event.id).asc()
    )


def _cross_band_clashes(
    events: list[Event], active_events: list[Event]
) -> dict[UUID, list[tuple[Event, str]]]:
    """The clashes of each active event with the active events of other bands."""
    active_ids = {e.id for e in active_events}
    clashes: dict[UUID, list[tuple[Event, str]]] = {}
    for event in events:
        if event.id not in active_ids:
            continue
        found: list[tuple[Event, str]] = [
            (other, clash)
            for other in active_events
            if other.fanfare_id != event.fanfare_id
            and (clash := conflict_type(event, other)) is not None
        ]
        if found:
            clashes[event.id] = found
    return clashes


@router.get(
    "/events",
    summary="List upcoming events across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_events(
    user: IdentifiedUser,
    session: DbSession,
    filter: EventFilter = EventFilter.UPCOMING,
    status: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    through: Annotated[str | None, Query(description=THROUGH_DESCRIPTION)] = None,
) -> MyEventListResponse:
    """List events across the bands the user is on the line-up of.

    Conflicts are detected on the full non-cancelled upcoming set so filtering
    the displayed statuses/types never hides a real clash; past events are not
    conflict-checked.
    """
    # Validate cursor early so invalid cursors always fail. The ended events
    # page by their dates instead, which `in_period` reads.
    ended = filter == EventFilter.ENDED
    start = _decode_dashboard_cursor(cursor) if cursor and not ended else 0

    statuses = _parse_statuses(status)
    types = _parse_event_types(event_type)
    is_past = filter == EventFilter.PAST

    # 1. Get the line-ups the user belongs to, with their fanfares
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()

    # Exclude fanfares pending deletion or with the events section disabled.
    musicians = [
        m
        for m in musicians
        if _in_aggregate(m) and feature_available(m.fanfare, "events")
    ]
    if not musicians:
        return MyEventListResponse(items=[], next_cursor=None)

    fanfare_ids = [m.fanfare_id for m in musicians]
    musician_ids = [m.id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    clashes: dict[UUID, list[tuple[Event, str]]] = {}
    if ended:
        # An event over clashes with nothing: the page comes straight from the
        # database, filtered there.
        page_events, next_cursor = await _ended_page(
            session, fanfare_ids, statuses, types, cursor, limit, through
        )
    else:
        # 2. Load every event in the period (all statuses) so cancelled ones can be
        #    displayed on demand while conflict detection still sees the full set.
        now = datetime.now(UTC)
        stmt = _period_query(fanfare_ids, filter, now)
        period_events = list((await session.execute(stmt)).scalars().all())

        if not period_events:
            return MyEventListResponse(items=[], next_cursor=None)

        # 3. Cross-fanfare conflicts, for the events not over: in the past list,
        #    the ones going on, which the upcoming list shows too. They clash with
        #    any event not over, so the past list reads those apart.
        if is_past:
            not_over = list(
                (
                    await session.execute(
                        select(Event).where(
                            col(Event.fanfare_id).in_(fanfare_ids),
                            upcoming_list_clause(now),
                        )
                    )
                )
                .scalars()
                .all()
            )
        else:
            not_over = period_events
        # The upcoming list holds the events over of a group going on: they
        # clash with nothing.
        active_events = [
            e
            for e in not_over
            if e.confirmation_status != ConfirmationStatus.CANCELLED
            and (filter != EventFilter.UPCOMING or not e.has_ended())
        ]
        clashes = _cross_band_clashes(period_events, active_events)

        # 4. Filter the displayed set by status and type, then paginate by offset.
        display_events = [
            e
            for e in period_events
            if e.confirmation_status in statuses
            and (not types or e.event_type in types)
        ]
        if start == 0:
            limit = reaching_index_limit(display_events, through, limit)
        limit = whole_groups_index_limit(display_events, start, limit)
        page_events = display_events[start : start + limit]

        next_cursor = None
        if start + limit < len(display_events):
            next_cursor = _encode_dashboard_cursor(start + limit)

    # 5. Attendances for the page's events and for the events they clash with.
    page_ids = [e.id for e in page_events]
    answered_ids = set(page_ids) | {
        other.id for e in page_events for other, _ in clashes.get(e.id, [])
    }
    my_answers: dict[UUID, Attendance] = {}
    if page_ids:
        att_result = await session.execute(
            select(Attendance)
            .where(
                col(Attendance.event_id).in_(answered_ids),
                col(Attendance.musician_id).in_(musician_ids),
            )
            .options(selectinload(Attendance.alternate_instrument))
        )
        my_answers = {att.event_id: att for att in att_result.scalars().all()}
    primary_by_fanfare = {m.fanfare_id: m.primary_instrument_id for m in musicians}
    clashing = [other for e in page_events for other, _ in clashes.get(e.id, [])]
    groups = await groups_of(session, [*page_events, *clashing])

    def conflicts_of(event: Event) -> list[AggregatedConflictResponse]:
        """The clashes of a page event, as the response shows them."""
        return [
            AggregatedConflictResponse(
                type=clash,
                event_name=other.name,
                event_type=EventType(other.event_type) if other.event_type else None,
                event_group_name=groups[other.group_id].name
                if other.group_id in groups
                else None,
                event_id=other.id,
                fanfare_name=fanfare_by_id[other.fanfare_id].name,
                fanfare_slug=fanfare_by_id[other.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[other.fanfare_id].logo),
                confirmation_status=ConfirmationStatus(other.confirmation_status),
                start_date=other.start_date,
                end_date=other.end_date,
                all_day=other.all_day,
                my_status=answer_status(my_answers.get(other.id)),
            )
            for other, clash in clashes.get(event.id, [])
        ]

    return MyEventListResponse(
        items=[
            MyEventResponse(
                id=e.id,
                name=e.name,
                start_date=e.start_date,
                end_date=e.end_date,
                all_day=e.all_day,
                ends_at=e.ends_at(),
                location=e.location,
                gps_lat=e.gps_lat,
                gps_lon=e.gps_lon,
                event_type=EventType(e.event_type) if e.event_type else None,
                confirmation_status=ConfirmationStatus(e.confirmation_status),
                my_status=answer_status(my_answers.get(e.id)),
                my_alternate_instrument_kind=alternate_kind(
                    my_answers.get(e.id), primary_by_fanfare[e.fanfare_id]
                ),
                fanfare_name=fanfare_by_id[e.fanfare_id].name,
                fanfare_slug=fanfare_by_id[e.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[e.fanfare_id].logo),
                group=group_ref(e, groups),
                conflicts=conflicts_of(e),
            )
            for e in page_events
        ],
        next_cursor=next_cursor,
    )


@router.get(
    "/announcements",
    summary="List recent announcements across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_announcements(
    user: IdentifiedUser,
    session: DbSession,
) -> list[MyAnnouncementResponse]:
    """List recent announcements across the bands the user is on the line-up of."""
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()

    musicians = [
        m
        for m in musicians
        if _in_aggregate(m) and feature_available(m.fanfare, "announcements")
    ]
    if not musicians:
        return []

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    board_fanfare_ids = {m.fanfare_id for m in musicians if m.is_board}

    result = await session.execute(
        select(Announcement)
        .where(col(Announcement.fanfare_id).in_(fanfare_ids))
        .order_by(col(Announcement.created_at).desc())
        .options(
            selectinload(Announcement.author).selectinload(Musician.user),
        )
    )
    announcements = result.scalars().all()

    items: list[MyAnnouncementResponse] = []
    for a in announcements:
        author = a.author
        name = visible_name(author)
        fanfare = fanfare_by_id[a.fanfare_id]
        author_email, author_phone, avatar = (
            visible_identity(
                author,
                viewer_is_board=a.fanfare_id in board_fanfare_ids,
                viewer_user_id=user.id,
            )
            if author is not None
            else (None, None, None)
        )
        items.append(
            MyAnnouncementResponse(
                id=a.id,
                title=a.title,
                content=a.content,
                author_name=name,
                author_avatar=avatar,
                author_email=author_email,
                author_phone=author_phone,
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
                created_at=a.created_at,
            )
        )

    return items


def _in_aggregate(musician: Musician) -> bool:
    """Whether a band shows in the all-bands views: one not on its way out. The
    demo band shows too, so that a musician of one band sees what these views
    do."""
    return not musician.fanfare.deletion_requested_at


async def _active_memberships(
    user: User, session: AsyncSession, section: str | None = None
) -> list[Musician]:
    """Line-up memberships whose fanfare isn't pending deletion.

    Feeds the aggregated scope, which only aggregates the bands the user plays
    in — a guest reads their band one at a time. When a section is given, bands
    that disabled it are dropped too.
    """
    result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = result.scalars().all()
    return [
        m
        for m in musicians
        if _in_aggregate(m)
        and (section is None or feature_available(m.fanfare, section))
    ]


@router.get(
    "/pieces",
    summary="List sheet music across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_pieces(
    user: IdentifiedUser,
    session: DbSession,
    search: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> MyPieceListResponse:
    """List pieces across the bands the user is on the line-up of, alphabetically.

    `active` filters on whether the bands still play them, as for one band.
    """
    musicians = await _active_memberships(user, session, "partitions")
    if not musicians:
        return MyPieceListResponse(items=[], next_cursor=None)

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    conditions: list[Any] = [col(Piece.fanfare_id).in_(fanfare_ids)]
    if search:
        # The same search as a band's list.
        conditions.append(title_matches(search))
    if active is not None:
        conditions.append(Piece.is_active == active)

    stmt = (
        _piece_query()
        .where(*conditions)
        .order_by(func.lower(col(Piece.title)).asc(), col(Piece.id).asc())
    )
    if cursor:
        cursor_title, cursor_id = _decode_piece_cursor(cursor)
        piece_tuple = tuple_(func.lower(col(Piece.title)), col(Piece.id))
        cursor_tuple = (cursor_title.lower(), cursor_id)
        stmt = stmt.where(piece_tuple > cursor_tuple)
    stmt = stmt.limit(limit + 1)

    all_pieces = list((await session.execute(stmt)).scalars().all())
    has_more = len(all_pieces) > limit
    pieces = all_pieces[:limit]

    next_cursor = None
    if has_more and pieces:
        last = pieces[-1]
        next_cursor = _encode_piece_cursor(last.title, last.id)

    return MyPieceListResponse(
        items=[
            MyPieceResponse(
                id=p.id,
                title=p.title,
                composer=p.composer,
                part_count=len(p.parts),
                is_active=p.is_active,
                fanfare_name=fanfare_by_id[p.fanfare_id].name,
                fanfare_slug=fanfare_by_id[p.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[p.fanfare_id].logo),
            )
            for p in pieces
        ],
        next_cursor=next_cursor,
    )


class MySetlistResponse(SetlistResponse):
    """A setlist seen from the aggregated scope, where the band is not implied.

    Its fanfare is named on the row itself: the aggregated list mixes bands, so
    a reader cannot read it off the route the way a band-scoped list allows.
    """

    fanfare_name: str
    fanfare_slug: str


@router.get(
    "/setlists",
    summary="List setlists across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_setlists(
    user: IdentifiedUser,
    session: DbSession,
) -> list[MySetlistResponse]:
    """List setlists across the user's active fanfares, alphabetically."""
    musicians = await _active_memberships(user, session, "setlists")
    if not musicians:
        return []

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    result = await session.execute(
        _setlist_query()
        .where(col(Setlist.fanfare_id).in_(fanfare_ids))
        .order_by(func.lower(col(Setlist.name)), col(Setlist.id))
    )
    setlists = []
    for s in result.scalars().all():
        timing = setlist_timing(s.items)
        setlists.append(
            MySetlistResponse(
                id=s.id,
                name=s.name,
                share_code=s.share_code,
                is_active=s.is_active,
                tune_count=len(s.items),
                duration_seconds=timing.duration_seconds,
                untimed_count=timing.untimed_count,
                event_count=len(s.event_links),
                created_at=s.created_at,
                updated_at=s.updated_at,
                fanfare_name=fanfare_by_id[s.fanfare_id].name,
                fanfare_slug=fanfare_by_id[s.fanfare_id].slug,
            )
        )
    return setlists


class MyExpenseResponse(ExpenseResponse):
    """A claim seen from the aggregated scope, which band and all."""

    fanfare_name: str
    fanfare_slug: str
    fanfare_logo: str | None


class MyExpenseListResponse(DocModel):
    """One page of claims across every band the reader belongs to."""

    items: list[MyExpenseResponse]
    next_cursor: str | None


@router.get(
    "/expenses",
    summary="List expenses across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses(
    user: IdentifiedUser,
    session: DbSession,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> MyExpenseListResponse:
    """List expenses across the user's fanfares.

    Board members see every claim in their fanfares; regular members see only
    their own.
    """
    musicians = await _active_memberships(user, session, "expenses")
    if not musicians:
        return MyExpenseListResponse(items=[], next_cursor=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    member_musician_ids = [m.id for m in musicians if not m.is_board]

    conditions: list[Any] = [
        or_(
            col(Expense.fanfare_id).in_(board_fanfare_ids),
            col(Expense.musician_id).in_(member_musician_ids),
        )
    ]
    statuses = _parse_expense_statuses(status_filter)
    if statuses:
        conditions.append(col(Expense.status).in_(statuses))

    stmt = (
        _expense_query(event_from_join=True)
        .outerjoin(Event, col(Expense.event_id) == col(Event.id))
        .where(*conditions)
        .order_by(col(Expense.created_at).desc(), col(Expense.id).desc())
    )
    if cursor:
        cursor_date, cursor_id = _decode_expense_cursor(cursor)
        expense_tuple = tuple_(col(Expense.created_at), col(Expense.id))
        cursor_tuple = (cursor_date, cursor_id)
        stmt = stmt.where(expense_tuple < cursor_tuple)
    stmt = stmt.limit(limit + 1)

    all_expenses = list((await session.execute(stmt)).scalars().all())
    has_more = len(all_expenses) > limit
    expenses = all_expenses[:limit]

    next_cursor = None
    if has_more and expenses:
        last = expenses[-1]
        next_cursor = _encode_expense_cursor(last.created_at, last.id)

    items = []
    for e in expenses:
        fanfare = fanfare_by_id[e.fanfare_id]
        # See the note in `expenses.get_expense`: the inherited fields come from
        # an ExpenseResponse built one line up, so unpacking them cannot drop one.
        items.append(
            MyExpenseResponse(
                **_serialize_expense(e).model_dump(),
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
            )
        )
    return MyExpenseListResponse(items=items, next_cursor=next_cursor)


@router.get(
    "/expenses/by-musician",
    summary="Reimbursement summary by musician across board fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses_by_musician(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MyExpenseByMusicianListResponse:
    """Musician directory with pending totals, aggregated over board fanfares."""
    musicians = await _active_memberships(user, session, "expenses")
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    if not board_fanfare_ids:
        return MyExpenseByMusicianListResponse(items=[], next_offset=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    # In a band where I am a plain member, the directory lists my own row and
    # nobody else's. Without it, my claims there are reachable nowhere in this
    # view, whose master shows the directories only.
    own_member_ids = [m.id for m in musicians if not m.is_board]

    in_board_band = col(Musician.fanfare_id).in_(board_fanfare_ids)

    # Start from Musician with a LEFT JOIN so the whole current roster shows,
    # including members with nothing to reimburse (rendered "up to date"),
    # mirroring the single-band view — the HAVING that keeps an unsettled
    # departure listed included. My own row elsewhere only shows once I have
    # claimed something there: an "up to date" row per band says nothing.
    # The list shows what the board would reimburse, so it sorts on it.
    due = pending_due()
    waiting = pending_count()
    stmt = (
        with_category(
            select(Musician, waiting, pending_total(), due)
            .select_from(Musician)
            .join(User, col(Musician.user_id) == col(User.id))
            .outerjoin(Expense, col(Expense.musician_id) == col(Musician.id))
        )
        .where(
            or_(in_board_band, col(Musician.id).in_(own_member_ids)),
        )
        .options(contains_eager(Musician.user))
        .group_by(col(Musician.id), col(User.id))
        .having(
            or_(
                and_(
                    in_board_band,
                    or_(col(Musician.left_at).is_(None), waiting > 0),
                ),
                and_(
                    col(Musician.id).in_(own_member_ids),
                    func.count(col(Expense.id)) > 0,
                ),
            )
        )
        .order_by(
            # The rows the board can act on first; my own rows elsewhere, which
            # only open my claims read only, come after them.
            case((in_board_band, 0), else_=1),
            due.desc(),
            col(User.name),
            col(Musician.id),
        )
        .offset(offset)
        .limit(limit + 1)
    )

    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    return MyExpenseByMusicianListResponse(
        items=[
            MyExpenseByMusicianResponse(
                musician_id=musician.id,
                musician_name=display_name(musician.user),
                musician_avatar=visible_avatar(musician),
                has_left=has_left(musician),
                pending_count=int(pcount or 0),
                pending_total=int(ptotal or 0),
                pending_due=int(pdue or 0),
                fanfare_name=fanfare_by_id[musician.fanfare_id].name,
                fanfare_slug=fanfare_by_id[musician.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[musician.fanfare_id].logo),
            )
            for musician, pcount, ptotal, pdue in rows
        ],
        next_offset=offset + limit if has_more else None,
    )


@router.get(
    "/expenses/by-event",
    summary="Reimbursement summary by event across board fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses_by_event(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    include_no_event: Annotated[
        bool,
        Query(
            description="Add a row per band for the claims with no event. Older "
            "clients leave it out: they cannot open that row."
        ),
    ] = False,
) -> MyExpenseByEventListResponse:
    """Event directory with total reimbursement cost over board fanfares."""
    musicians = await _active_memberships(user, session, "expenses")
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    if not board_fanfare_ids:
        return MyExpenseByEventListResponse(items=[], next_offset=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    stmt = by_event_query(board_fanfare_ids, include_no_event).offset(offset)
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    has_more = len(rows) > limit

    items = []
    for row in rows[:limit]:
        fanfare = fanfare_by_id[row[1]]
        items.append(
            MyExpenseByEventResponse(
                **by_event_fields(row),
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
            )
        )
    return MyExpenseByEventListResponse(
        items=items, next_offset=offset + limit if has_more else None
    )


@router.get(
    "/activity",
    summary="Activity feed across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_activity(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> ActivityFeedResponse:
    """Return the aggregated activity feed for the bands the user is on the line-up of."""
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = [m for m in musician_result.scalars().all() if _in_aggregate(m)]
    if not musicians:
        return ActivityFeedResponse(items=[], next_cursor=None)

    cursor_uuid = None
    if cursor:
        try:
            cursor_uuid = UUID(cursor)
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor"
            ) from exc

    all_ids = [m.fanfare_id for m in musicians]
    board_ids = [m.fanfare_id for m in musicians if m.is_board]
    seen_by_fanfare = {m.fanfare_id: m.last_activity_seen_at for m in musicians}

    items, next_cursor = await list_activity(
        session,
        all_fanfare_ids=all_ids,
        board_fanfare_ids=board_ids,
        user_id=user.id,
        cursor=cursor_uuid,
        limit=limit,
    )
    serialized = await serialize_feed(
        session,
        items,
        reader_musician_ids=[m.id for m in musicians],
        board_fanfare_ids=board_ids,
        seen_by_fanfare=seen_by_fanfare,
    )

    if cursor is None:
        for m in musicians:
            mark_seen(m)
            session.add(m)
        await session.commit()

    return ActivityFeedResponse(
        items=serialized,
        next_cursor=str(next_cursor) if next_cursor else None,
    )


@router.get(
    "/badge-counts",
    summary="Get badge counts for all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def get_badge_counts(
    user: IdentifiedUser,
    session: DbSession,
) -> dict[str, BadgeCountsResponse]:
    """Return unread announcement, unanswered event and pending expense counts per fanfare.

    Counts every band the user may read, guests included: the app reads this
    per band to badge its nav, so dropping guest bands here would blank their
    badges while browsing them. Leaving them out of the aggregated total is the
    caller's job.
    """
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *band_access_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()
    musicians = [m for m in musicians if not m.fanfare.deletion_requested_at]

    if not musicians:
        return {}

    now = datetime.now(UTC)
    result: dict[str, BadgeCountsResponse] = {}

    for m in musicians:
        slug = m.fanfare.slug

        # Unanswered events: future, non-cancelled, no attendance record
        unanswered = 0
        if feature_available(m.fanfare, "events"):
            event_result = await session.execute(
                select(Event.id).where(
                    Event.fanfare_id == m.fanfare_id,
                    upcoming_clause(now),
                    Event.confirmation_status != "CANCELLED",
                )
            )
            event_ids = [row[0] for row in event_result.all()]
            if event_ids:
                att_result = await session.execute(
                    select(Attendance.event_id).where(
                        col(Attendance.event_id).in_(event_ids),
                        Attendance.musician_id == m.id,
                    )
                )
                answered_event_ids = {row[0] for row in att_result.all()}
                unanswered = len(event_ids) - len(answered_event_ids)

        # Unread announcements: no read receipt
        unread = 0
        if feature_available(m.fanfare, "announcements"):
            ann_result = await session.execute(
                select(Announcement.id).where(
                    Announcement.fanfare_id == m.fanfare_id,
                )
            )
            announcement_ids = [row[0] for row in ann_result.all()]
            if announcement_ids:
                read_result = await session.execute(
                    select(AnnouncementReadReceipt.announcement_id).where(
                        col(AnnouncementReadReceipt.announcement_id).in_(
                            announcement_ids
                        ),
                        AnnouncementReadReceipt.musician_id == m.id,
                    )
                )
                read_ids = {row[0] for row in read_result.all()}
                unread = len(announcement_ids) - len(read_ids)

        # Pending expenses to process: only the board acts on these.
        pending_expenses = 0
        if m.is_board and feature_available(m.fanfare, "expenses"):
            exp_result = await session.execute(
                select(func.count(col(Expense.id))).where(
                    col(Expense.fanfare_id) == m.fanfare_id,
                    col(Expense.status) == ExpenseStatus.PENDING,
                )
            )
            pending_expenses = exp_result.scalar_one()

        unseen_activity = await count_unseen(
            session,
            fanfare_id=m.fanfare_id,
            user_id=user.id,
            is_board=m.is_board,
            since=m.last_activity_seen_at,
        )

        result[slug] = BadgeCountsResponse(
            unanswered_events=unanswered,
            unread_announcements=unread,
            pending_expenses=pending_expenses,
            unseen_activity=unseen_activity,
        )

    return result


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
