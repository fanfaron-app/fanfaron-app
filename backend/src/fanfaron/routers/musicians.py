import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import Field, model_validator
from sqlalchemy import and_, exists, func, or_
from sqlalchemy.orm import aliased, selectinload
from sqlmodel import col, delete, select

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import negotiate_locale
from fanfaron.models import (
    Diet,
    Fanfare,
    GarmentCut,
    GarmentSize,
    HeldTopic,
    Instrument,
    Invitation,
    InvitationKind,
    InvitationLink,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
    feature_available,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    IdentifiedUser,
    RedisConn,
    RequestModel,
    SuccessResponse,
    allowed_when_read_only,
    refuse_in_demo,
    refuse_new_members_if_read_only,
    require_board,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import (
    record_board_declined,
    record_member_joined,
    record_member_left,
)
from fanfaron.services.billing import pays_for
from fanfaron.services.departure import drop_upcoming_answers, recheck_line_ups
from fanfaron.services.held_notifications import BY_BOARD, BY_SELF, hold
from fanfaron.services.identifier import NormalizedIdentifier
from fanfaron.services.invitations import (
    EXPIRED_SHOWN,
    BoardInvitationResponse,
    Channel,
    answer_invitation,
    band_has_board,
    board_invitation_response,
    change_offered_role,
    expire_invitations,
    invite,
    invite_to_board,
    join_band,
    pending_invitation,
    withdraw_board_invitation,
)
from fanfaron.services.playability import events_on_main_instrument
from fanfaron.services.roster import (
    board_clauses,
    has_band_access,
    on_roster_clauses,
)
from fanfaron.services.storage import logo_url
from fanfaron.services.visibility import (
    display_name,
    inviter_name,
    visible_identity,
    visible_logistics,
    visible_name,
)
from fanfaron.tasks import schedule_held, send_musician_left

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["musicians"])


# --- Request / Response models ---


class MusicianUpdateRequest(RequestModel):
    role: MusicianRole | None = None
    """Member, board or guest — the three are exclusive. Board, for someone
    not on it, invites them: they join once they accept. A guest loses the
    invitation they had."""

    primary_instrument_id: UUID | None = None
    """Primary instrument ID."""


class SelfUpdateRequest(RequestModel):
    primary_instrument_id: UUID | None = None
    """Primary instrument ID."""

    # Spelled out as the two roles a musician may give themselves rather than
    # "anything but BOARD", so a future privileged role has to opt in
    # deliberately instead of being self-service by omission.
    role: Literal[MusicianRole.MEMBER, MusicianRole.GUEST] | None = None
    """Own place on the line-up: step off as a guest, or come back onto it.
    The board seat is not among them — only the board hands it out."""

    share_email: bool | None = None
    """Whether to share your email with non-board members of this fanfare."""

    share_phone: bool | None = None
    """Whether to share your phone with non-board members of this fanfare."""


class InviteRequest(RequestModel):
    identifier: NormalizedIdentifier
    """Email address or phone number of the person to invite.

    Normalized like a login identifier: a phone typed as 06… has to become the
    same E.164 the account holds, or the invitation misses the existing account
    and hands the provider a number it cannot dial."""

    role: Literal[MusicianRole.MEMBER, MusicianRole.BOARD] = MusicianRole.MEMBER
    """The role offered. A board seat waits for the person to accept it, so it
    needs `notify` on."""

    notify: bool = True
    """Send the invitation by SMS or mail. Off, nobody is told and a new account
    joins the band at once; an existing account still has to accept. The
    band's invitation quota applies either way, unless the inviter's account may
    invite in bulk."""

    name: str = Field(default="", max_length=200)
    """Name given to the account if this call creates it with `notify` off.
    Required then, so the board does not see a nameless member. Ignored with
    `notify` on: the invitee names themselves."""

    @model_validator(mode="after")
    def _silent_needs_a_name(self) -> "InviteRequest":
        """Refuse a silent invitation without a name."""
        if not self.notify and not self.name.strip():
            raise ValueError("name is required when notify is false")
        return self


class InvitationUpdateRequest(RequestModel):
    role: Literal[MusicianRole.MEMBER, MusicianRole.BOARD]
    """The role offered from now on."""


class AcceptInvitationRequest(RequestModel):
    primary_instrument_id: UUID | None = None
    """Instrument the joining musician plays."""

    role: Literal[MusicianRole.MEMBER, MusicianRole.BOARD] | None = None
    """The role taken: the one offered, or member instead of a board seat. Null
    takes the role offered."""


class MusicianInstrumentResponse(DocModel):
    """The instrument section a member is counted in."""

    id: UUID
    kind: str


class MusicianResponse(DocModel):
    """A member of the band, as `_serialize_musician` sends it.

    The contact fields are what this reader is allowed to see rather than what
    the account holds, which is why they are all optional.
    """

    id: UUID
    user_name: str
    """Empty for a pending invitee whose invitation carried no identifier."""

    email: str | None
    phone: str | None
    avatar: str | None
    garment_cut: GarmentCut | None
    """Null unless this reader may see it — the board, or the member themselves."""

    garment_size: GarmentSize | None
    diet: Diet | None
    primary_instrument: MusicianInstrumentResponse | None
    role: str
    is_board: bool
    is_pending: bool
    """Invited but not yet joined. Everything about the account stays out of the
    response while this is true."""

    has_left: bool
    created_at: datetime
    invitation_expires_at: datetime | None
    """For an invitation, when it lapses, or lapsed. Null for a member."""

    is_expired: bool
    """An invitation nobody answered in time. The board still sees it for a
    while, to invite the same person again."""

    invited_by_name: str | None
    """For an invitation, who sent it. Null for a member, or when the team
    sent it, or the account is gone."""

    board_invitation: BoardInvitationResponse | None = None
    """The board's invitation this member has not answered yet. Shown to the
    board only, and to the member in `/me`."""


class InvitedMusicianResponse(MusicianResponse):
    """The member just invited, and how they were told."""

    sent_by: Channel | None
    """`sms` for a phone number the SMS reached, `email` otherwise. A phone
    number can get `email` when the SMS was refused and the account had an
    address to fall back on. None when the invitation was made without
    notifying anyone."""


class InvitationPreviewResponse(DocModel):
    """The band a pending invitee is being asked to join.

    Flat, unlike the link preview in `invitations`: that one answers a stranger
    holding a URL, this one answers someone the band already named.
    """

    name: str
    slug: str
    logo: str | None
    instruments: list[MusicianInstrumentResponse]


class InvitationLinkResponse(DocModel):
    token: str
    """Opaque token to embed in the shareable /join/{token} URL."""

    expires_at: datetime
    """When the link stops working."""


# --- Helpers ---


def _serialize_musician(
    musician: Musician,
    *,
    viewer_is_board: bool,
    viewer_user_id: UUID,
    board_invitation: Invitation | None = None,
) -> MusicianResponse:
    """Serialize a musician with user and instrument info. Contact fields are
    filtered for non-board viewers per the member's sharing flags. The board
    also gets the invitation onto the board the member has not answered."""

    def _without_account(*, user_name: str, has_left: bool) -> MusicianResponse:
        """The row with everything about the account left out."""
        return MusicianResponse(
            id=musician.id,
            user_name=user_name,
            email=None,
            phone=None,
            avatar=None,
            garment_cut=None,
            garment_size=None,
            diet=None,
            primary_instrument=None,
            role=musician.role.value,
            is_board=musician.is_board,
            is_pending=False,
            has_left=has_left,
            created_at=musician.created_at,
            invitation_expires_at=None,
            is_expired=False,
            invited_by_name=None,
        )

    user_name = visible_name(musician)

    if musician.left_at is not None:
        return _without_account(user_name=user_name, has_left=True)

    instrument = None
    if musician.primary_instrument:
        instrument = MusicianInstrumentResponse(
            id=musician.primary_instrument.id,
            kind=musician.primary_instrument.kind,
        )
    email, phone, avatar = visible_identity(
        musician, viewer_is_board=viewer_is_board, viewer_user_id=viewer_user_id
    )
    garment_cut, garment_size, diet = visible_logistics(
        musician, viewer_is_board=viewer_is_board, viewer_user_id=viewer_user_id
    )

    return MusicianResponse(
        id=musician.id,
        user_name=user_name,
        email=email,
        phone=phone,
        avatar=avatar,
        garment_cut=garment_cut,
        garment_size=garment_size,
        diet=diet,
        primary_instrument=instrument,
        role=musician.role.value,
        is_board=musician.is_board,
        is_pending=False,
        has_left=False,
        created_at=musician.created_at,
        invitation_expires_at=None,
        is_expired=False,
        invited_by_name=None,
        board_invitation=(
            board_invitation_response(board_invitation) if viewer_is_board else None
        ),
    )


def _serialize_invitation(
    invitation: Invitation, *, expired: bool = False
) -> MusicianResponse:
    """Serialize an invitation the way the board's list has always shown one:
    as a musician who has not joined yet, under the invitation's id. An expired
    one is no longer pending.

    Nobody has agreed to anything yet, so the invitee's account stays out of
    this: all the board gets back is the identifier it typed in. `user` is never
    read, which keeps the answer independent of whether an account was found:
    the difference was an enumeration oracle.
    """
    return MusicianResponse(
        id=invitation.id,
        user_name=invitation.identifier or "",
        email=None,
        phone=None,
        avatar=None,
        garment_cut=None,
        garment_size=None,
        diet=None,
        primary_instrument=None,
        role=invitation.role.value,
        is_board=invitation.role == MusicianRole.BOARD,
        is_pending=not expired,
        has_left=False,
        created_at=invitation.created_at,
        invitation_expires_at=invitation.expires_at,
        is_expired=expired,
        invited_by_name=inviter_name(invitation.invited_by),
    )


async def _pending_invitations(
    session: DbSession, fanfare_id: UUID
) -> list[Invitation]:
    """The band's invitations into it waiting for an answer, the oldest first.
    The members invited onto the board are already on the roster."""
    result = await session.execute(
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BAND,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
        )
        .options(selectinload(Invitation.invited_by))
        .order_by(col(Invitation.created_at))
    )
    return list(result.scalars().all())


async def _board_invitations(
    session: DbSession, fanfare_id: UUID, musician_id: UUID | None = None
) -> dict[UUID, Invitation]:
    """The invitations onto the board waiting for an answer, by member. Only
    the given member's, when one is given."""
    stmt = (
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BOARD,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
        )
        .options(selectinload(Invitation.invited_by))
    )
    if musician_id is not None:
        stmt = stmt.where(Invitation.musician_id == musician_id)
    result = await session.execute(stmt)
    return {
        i.musician_id: i for i in result.scalars().all() if i.musician_id is not None
    }


async def _expired_invitations(
    session: DbSession, fanfare_id: UUID
) -> list[Invitation]:
    """The band's invitations that lapsed lately, the oldest first. One whose
    person, or identifier, was invited again since, or whose person is in the
    band now, is left out."""
    now = datetime.now(UTC)
    later = aliased(Invitation)
    result = await session.execute(
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BAND,
            or_(
                col(Invitation.outcome) == InvitationOutcome.EXPIRED,
                col(Invitation.resolved_at).is_(None),
            ),
            col(Invitation.expires_at) <= now,
            col(Invitation.expires_at) > now - EXPIRED_SHOWN,
            col(Invitation.identifier).is_not(None),
            ~exists().where(
                col(later.fanfare_id) == col(Invitation.fanfare_id),
                or_(
                    col(later.user_id) == col(Invitation.user_id),
                    col(later.identifier) == col(Invitation.identifier),
                ),
                col(later.created_at) > col(Invitation.created_at),
            ),
            ~exists().where(
                col(Musician.fanfare_id) == col(Invitation.fanfare_id),
                col(Musician.user_id) == col(Invitation.user_id),
                col(Musician.left_at).is_(None),
            ),
        )
        .options(selectinload(Invitation.invited_by))
        .order_by(col(Invitation.created_at))
    )
    return list(result.scalars().all())


async def _band_by_slug(session: DbSession, slug: str) -> Fanfare:
    """The band at this slug, or a 404."""
    fanfare = (
        await session.execute(select(Fanfare).where(Fanfare.slug == slug))
    ).scalar_one_or_none()
    if not fanfare:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Fanfare not found",
        )
    return fanfare


async def _own_invitation(
    session: DbSession, fanfare: Fanfare, user: User
) -> Invitation:
    """The reader's invitation into this band still waiting, or a 404."""
    invitation = await pending_invitation(session, fanfare.id, user.id)
    if not invitation:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No pending invitation found",
        )
    return invitation


async def _guard_line_up_change(
    session: DbSession,
    fanfare_id: UUID,
    musician: Musician,
    new_role: MusicianRole,
) -> None:
    """Refuse a role change that would leave the band without a line-up or
    without a board. Shared by the self-service and the board routes: the two
    used to guard on their own and drifted, which let the sole board member
    step down through the self-service one."""
    if new_role == musician.role:
        return

    roster = list(
        (
            await session.execute(
                select(Musician).where(
                    Musician.fanfare_id == fanfare_id,
                    *on_roster_clauses(),
                )
            )
        )
        .scalars()
        .all()
    )

    if new_role == MusicianRole.GUEST and len(roster) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_MUSICIAN_GUEST,
            detail="Cannot become a guest as the last musician",
        )

    # Any move out of BOARD gives up the seat — handing it over or stepping off
    # the line-up — so one guard covers them all.
    if musician.is_board and len([m for m in roster if m.is_board]) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_BOARD_MEMBER,
            detail="Cannot remove the last board member",
        )

    if new_role != MusicianRole.BOARD:
        await _guard_payer(session, fanfare_id, musician)


async def _guard_payer(
    session: DbSession, fanfare_id: UUID, musician: Musician
) -> None:
    """Refuse to take the person who pays the subscription off the board:
    another board member takes over the payment first."""
    if musician.user_id is None or not musician.is_board:
        return

    if await pays_for(session, fanfare_id, musician.user_id):
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PAYER_ON_BOARD,
            detail="The person who pays stays on the board",
        )


async def _join_board(
    session: DbSession,
    invitation: Invitation,
    user: User,
    body: AcceptInvitationRequest | None,
) -> MusicianResponse:
    """Seat a member who accepts the board's invitation. The instrument they
    play stays as it is. The board hears of it once the change settles, as of
    any role change the member makes."""
    if body and body.role and body.role != MusicianRole.BOARD:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.ROLE_NOT_OFFERED,
            detail="That role was not offered",
        )
    assert invitation.musician_id is not None  # an invitation onto the board
    member = await session.get(Musician, invitation.musician_id)
    assert member is not None  # the membership goes with its invitations
    # Leaving withdraws it. One left behind must not bring the person back into
    # the band: that is the board's call, through an invitation into it.
    if member.left_at is not None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No pending invitation found",
        )
    old_role = member.role
    musician = await join_band(session, invitation)
    held_role = await hold(
        session,
        HeldTopic.MEMBER_ROLE,
        musician.id,
        user.id,
        before=old_role,
        detail=BY_SELF,
    )
    await session.commit()
    await session.refresh(musician, attribute_names=["user", "primary_instrument"])
    await schedule_held(HeldTopic.MEMBER_ROLE, musician.id, held_role)
    return _serialize_musician(musician, viewer_is_board=True, viewer_user_id=user.id)


# --- Endpoints ---


@router.post(
    "/leave",
    summary="Leave the band",
    responses={
        400: {"description": "Cannot leave"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not an active musician"},
    },
)
@allowed_when_read_only
async def leave_band(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> SuccessResponse:
    """Leave the band. Sets left_at and removes board status."""
    active_filter = (Musician.fanfare_id == fanfare.id, *on_roster_clauses())

    if musician.is_board:
        board_result = await session.execute(
            select(Musician).where(
                Musician.fanfare_id == fanfare.id,
                *board_clauses(),
            )
        )
        if len(board_result.scalars().all()) <= 1:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.LAST_BOARD_MEMBER_LEAVE,
                detail="Cannot leave as the last board member",
            )

    await _guard_payer(session, fanfare.id, musician)
    member_result = await session.execute(select(Musician).where(*active_filter))
    if len(member_result.scalars().all()) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_MUSICIAN_LEAVE,
            detail="Cannot leave as the last musician",
        )

    musician.left_at = datetime.now(UTC)
    musician.role = MusicianRole.MEMBER
    session.add(musician)
    await withdraw_board_invitation(session, musician)
    dropped = await drop_upcoming_answers(session, [musician.id], musician.left_at)
    record_member_left(
        session,
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        actor_id=user.id,
    )
    await session.commit()
    if feature_available(fanfare, "playability"):
        recheck_line_ups(dropped)

    await send_musician_left(fanfare.id, display_name(user), user.id)

    return SuccessResponse(success=True)


@router.get(
    "/musicians",
    summary="List musicians",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_musicians(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
    expired: bool = False,
) -> list[MusicianResponse]:
    """List musicians. Board sees all, the pending invitations last; members see
    the line-up plus the guests, who have to be reachable — calling one in is
    done outside the app.

    With `expired`, the board gets only the invitations that lapsed lately,
    and anyone else an empty list. An app that does not know these rows would
    take them for members, so they never come with the roster."""
    if expired:
        if not musician.is_board:
            return []
        lapsed = await _expired_invitations(session, fanfare.id)
        return [_serialize_invitation(i, expired=True) for i in lapsed]
    stmt = (
        select(Musician)
        .join(User, col(Musician.user_id) == col(User.id))
        .where(Musician.fanfare_id == fanfare.id)
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
        .order_by(func.unaccent(User.name))
    )
    result = await session.execute(stmt)
    musicians = result.scalars().all()

    if musician.is_board:
        invitations = await _pending_invitations(session, fanfare.id)
        to_board = await _board_invitations(session, fanfare.id)
        return [
            _serialize_musician(
                m,
                viewer_is_board=True,
                viewer_user_id=user.id,
                board_invitation=to_board.get(m.id),
            )
            for m in musicians
        ] + [_serialize_invitation(i) for i in invitations]

    return [
        _serialize_musician(m, viewer_is_board=False, viewer_user_id=user.id)
        for m in musicians
        if has_band_access(m)
    ]


@router.post(
    "/musicians/invite",
    summary="Invite a musician",
    responses={
        400: {
            "description": "Already a musician, unreachable identifier, a phone"
            " number that cannot receive the sign-in SMS, or a board seat"
            " offered without notifying the person"
        },
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        429: {"description": "Too many invitations"},
    },
    dependencies=[Depends(require_board)],
)
async def invite_musician(
    body: InviteRequest,
    request: Request,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
    redis: RedisConn,
) -> InvitedMusicianResponse:
    """Invite a musician by email or phone. Creates user if needed."""
    sent = await invite(
        session,
        redis,
        fanfare,
        body.identifier,
        body.role,
        invited_by=user,
        locale=negotiate_locale(request.headers.get("accept-language")),
        notify=body.notify,
        name=body.name.strip(),
        unlimited=user.can_bulk_invite,
    )

    # An invitation is serialized from its own columns, so nothing touches the
    # invitee's account. A member who joined at once is shown in full, and that
    # account is one this call created.
    if sent.invitation is not None:
        await session.refresh(sent.invitation, attribute_names=["invited_by"])
        serialized = _serialize_invitation(sent.invitation)
    else:
        assert sent.member is not None  # invite() returns one or the other
        await session.refresh(
            sent.member, attribute_names=["user", "primary_instrument"]
        )
        serialized = _serialize_musician(
            sent.member, viewer_is_board=True, viewer_user_id=user.id
        )
    # dict() keeps the nested models as they are, where model_dump would turn
    # them into dicts only for them to be validated again.
    return InvitedMusicianResponse(**dict(serialized), sent_by=sent.sent_by)


@router.post(
    "/invitations/link",
    summary="Create a shareable invitation link",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def create_invitation_link(
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> InvitationLinkResponse:
    """Return the band's current invitation link, creating one when none is valid."""
    refuse_in_demo(fanfare)
    now = datetime.now(UTC)
    existing = (
        (
            await session.execute(
                select(InvitationLink)
                .where(
                    InvitationLink.fanfare_id == fanfare.id,
                    col(InvitationLink.expires_at) > now,
                )
                .order_by(col(InvitationLink.expires_at).desc())
            )
        )
        .scalars()
        .first()
    )
    if existing:
        return InvitationLinkResponse(
            token=existing.token, expires_at=existing.expires_at
        )

    link = InvitationLink(
        fanfare_id=fanfare.id,
        token=secrets.token_urlsafe(16),
        created_by=user.id,
        expires_at=now + timedelta(days=settings.invitation_link_ttl_days),
    )
    session.add(link)
    await session.commit()
    await session.refresh(link)

    return InvitationLinkResponse(token=link.token, expires_at=link.expires_at)


# Declared before `DELETE /invitations/{musician_id}`: routes match in order, so
# the other one would claim "link" as a musician id and answer 422.
@router.delete(
    "/invitations/link",
    summary="Revoke the band's invitation link",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def revoke_invitation_link(
    fanfare: BandFanfare,
    session: DbSession,
) -> SuccessResponse:
    """Drop the band's invitation links, so a URL that got out stops working.

    A link is a credential anyone holding it can spend, and it used to have no
    way off except waiting out its week: minting returns the live one rather than
    a fresh one, so there was nothing a board could do about a URL posted in the
    wrong group. Deleting the row rather than flagging it keeps the token out of
    the table it is looked up in.
    """
    await session.execute(
        delete(InvitationLink).where(col(InvitationLink.fanfare_id) == fanfare.id)
    )
    await session.commit()
    return SuccessResponse(success=True)


@router.get(
    "/invitation",
    summary="Get a pending invitation's band info",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No pending invitation"},
    },
)
async def get_invitation(
    slug: str,
    user: CurrentUser,
    session: DbSession,
) -> InvitationPreviewResponse:
    """Band preview and instruments for the current user's pending invitation."""
    fanfare = await _band_by_slug(session, slug)
    await _own_invitation(session, fanfare, user)

    instruments = (
        (
            await session.execute(
                select(Instrument)
                .where(
                    Instrument.fanfare_id == fanfare.id,
                    col(Instrument.on_line_up).is_(True),
                )
                .order_by(col(Instrument.position))
            )
        )
        .scalars()
        .all()
    )

    return InvitationPreviewResponse(
        name=fanfare.name,
        slug=fanfare.slug,
        logo=logo_url(fanfare.logo),
        instruments=[
            MusicianInstrumentResponse(id=i.id, kind=i.kind) for i in instruments
        ],
    )


@router.post(
    "/invitations/accept",
    summary="Accept invitation",
    responses={
        400: {
            "description": "Invalid instrument, a role not offered, or a board"
            " seat turned down in a band with no board"
        },
        401: {"description": "Not authenticated"},
        403: {"description": "The band does not take new members for now"},
        404: {"description": "No pending invitation"},
    },
)
async def accept_invitation(
    slug: str,
    user: IdentifiedUser,
    session: DbSession,
    body: AcceptInvitationRequest | None = None,
) -> MusicianResponse:
    """Accept a pending invitation, optionally recording the instrument played.
    Someone offered a board seat may join as a member instead, unless the band
    has nobody on its board yet. A member invited onto the board joins it."""
    fanfare = await _band_by_slug(session, slug)
    invitation = await _own_invitation(session, fanfare, user)
    if invitation.kind == InvitationKind.BOARD:
        return await _join_board(session, invitation, user, body)
    await refuse_new_members_if_read_only(session, fanfare)

    role = body.role if body and body.role else invitation.role
    # Member in place of a board seat, else the role offered.
    if role != invitation.role and not (
        role == MusicianRole.MEMBER and invitation.role == MusicianRole.BOARD
    ):
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.ROLE_NOT_OFFERED,
            detail="That role was not offered",
        )
    # A band with nobody on its board, such as one the team founded, would be
    # left without anyone to run it.
    if role != invitation.role and not await band_has_board(session, fanfare.id):
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.BOARD_SEAT_NEEDED,
            detail="The band has no board yet: take the seat",
        )

    instrument_id = body.primary_instrument_id if body else None
    if instrument_id:
        instrument = (
            await session.execute(
                select(Instrument).where(
                    Instrument.id == instrument_id,
                    Instrument.fanfare_id == fanfare.id,
                    col(Instrument.on_line_up).is_(True),
                )
            )
        ).scalar_one_or_none()
        if not instrument:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.INVALID_INSTRUMENT,
                detail="Invalid instrument",
            )

    musician = await join_band(session, invitation, instrument_id, role)
    record_member_joined(
        session,
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        actor_id=user.id,
    )
    await session.commit()
    await session.refresh(musician, attribute_names=["user", "primary_instrument"])

    return _serialize_musician(
        musician, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.post(
    "/invitations/decline",
    summary="Decline invitation",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No pending invitation"},
    },
)
async def decline_invitation(
    slug: str,
    user: CurrentUser,
    session: DbSession,
) -> SuccessResponse:
    """Decline a pending invitation. A former member stays one, and a member
    invited onto the board stays a member: the board sees they declined."""
    fanfare = await _band_by_slug(session, slug)
    invitation = await _own_invitation(session, fanfare, user)
    await answer_invitation(session, invitation, InvitationOutcome.DECLINED)
    if invitation.kind == InvitationKind.BOARD:
        assert invitation.musician_id is not None  # an invitation onto the board
        record_board_declined(
            session,
            fanfare_id=fanfare.id,
            musician_id=invitation.musician_id,
            actor_id=user.id,
        )
    await session.commit()

    return SuccessResponse(success=True)


@router.patch(
    "/invitations/{invitation_id}",
    summary="Change the role a pending invitation offers",
    responses={
        400: {"description": "The invitation was answered or lapsed"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Invitation not found"},
    },
    dependencies=[Depends(require_board)],
)
async def update_invitation(
    invitation_id: UUID,
    body: InvitationUpdateRequest,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> MusicianResponse:
    """Offer a board seat instead of a member's place, or the other way round.
    Board only. Nobody is told: the person sees the new role on the invitation.
    """
    invitation = (
        await session.execute(
            select(Invitation)
            .where(
                Invitation.id == invitation_id,
                Invitation.fanfare_id == fanfare.id,
                Invitation.kind == InvitationKind.BAND,
            )
            .options(selectinload(Invitation.invited_by))
        )
    ).scalar_one_or_none()
    if invitation is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Invitation not found",
        )
    await change_offered_role(session, invitation, body.role, user)
    await session.commit()
    return _serialize_invitation(invitation)


@router.delete(
    "/invitations/{musician_id}",
    summary="Cancel a pending invitation",
    responses={
        400: {"description": "Musician is not pending"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Musician not found"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def cancel_invitation(
    musician_id: UUID,
    fanfare: BandFanfare,
    session: DbSession,
) -> SuccessResponse:
    """Withdraw a pending invitation. Board only. A former member stays one,
    and a member invited onto the board stays a member.

    The id is the invitation's. An app that loaded the list before invitations
    had a table of their own may send a former member's id instead: it stands
    for the invitation that brings them back.
    """
    # One that lapsed is no longer pending, even before the sweep closes it.
    await expire_invitations(session, fanfare_id=fanfare.id)
    invitation = (
        await session.execute(
            select(Invitation).where(
                or_(
                    Invitation.id == musician_id,
                    and_(
                        Invitation.musician_id == musician_id,
                        Invitation.kind == InvitationKind.BAND,
                        col(Invitation.resolved_at).is_(None),
                    ),
                ),
                Invitation.fanfare_id == fanfare.id,
            )
        )
    ).scalar_one_or_none()
    if not invitation:
        # A member's id: the route has always told a member from an invitation.
        member = (
            await session.execute(
                select(Musician.id).where(
                    Musician.id == musician_id, Musician.fanfare_id == fanfare.id
                )
            )
        ).scalar_one_or_none()
        if member is None:
            raise ApiError(
                status_code=status.HTTP_404_NOT_FOUND,
                code=ErrorCode.NOT_FOUND,
                detail="Musician not found",
            )
    if not invitation or not invitation.is_pending:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.NOT_PENDING_INVITATION,
            detail="Musician is not a pending invitation",
        )

    await answer_invitation(session, invitation, InvitationOutcome.WITHDRAWN)
    await session.commit()

    return SuccessResponse(success=True)


async def _recheck_instrument_change(
    session: DbSession,
    fanfare: Fanfare,
    musician: Musician,
    old_instrument: UUID | None,
) -> None:
    """Check again the line-ups a new main instrument changed, as after an
    answer, so a desk that falls short or fills up is announced."""
    if musician.primary_instrument_id == old_instrument:
        return
    if not feature_available(fanfare, "playability"):
        return
    recheck_line_ups(await events_on_main_instrument(session, musician.id))


@router.patch(
    "/musicians/me",
    summary="Update own instrument",
    responses={
        400: {"description": "Invalid instrument"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not an active musician"},
    },
)
@allowed_when_read_only
async def update_own_musician(
    body: SelfUpdateRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> MusicianResponse:
    """Update the authenticated member's instrument in a fanfare."""
    update_data = body.model_dump(exclude_unset=True)

    if "primary_instrument_id" in update_data:
        instrument_id = update_data["primary_instrument_id"]
        if instrument_id is not None:
            inst_result = await session.execute(
                select(Instrument).where(
                    Instrument.id == instrument_id,
                    Instrument.fanfare_id == fanfare.id,
                    col(Instrument.on_line_up).is_(True),
                )
            )
            if not inst_result.scalar_one_or_none():
                raise ApiError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code=ErrorCode.INVALID_INSTRUMENT,
                    detail="Invalid instrument",
                )

    # Changing one's own place on the line-up leaves the same holes as leaving
    # the band, so it takes the same guards.
    old_role = musician.role
    await _guard_line_up_change(
        session, fanfare.id, musician, update_data.get("role", old_role)
    )

    old_instrument = musician.primary_instrument_id
    for field, value in update_data.items():
        setattr(musician, field, value)
    if musician.role == MusicianRole.GUEST:
        await withdraw_board_invitation(session, musician)

    # The board owns the line-up, so it hears about a member stepping off it —
    # and about them coming back, or its picture would stay stale. It hears
    # once the edits settle, and only if the role changed by then.
    held_role = None
    if musician.role != old_role:
        held_role = await hold(
            session,
            HeldTopic.MEMBER_ROLE,
            musician.id,
            user.id,
            before=old_role,
            detail=BY_SELF,
        )
    session.add(musician)
    await session.commit()
    await _recheck_instrument_change(session, fanfare, musician, old_instrument)
    await session.refresh(musician, attribute_names=["user", "primary_instrument"])
    if held_role is not None:
        await schedule_held(HeldTopic.MEMBER_ROLE, musician.id, held_role)

    return _serialize_musician(
        musician, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.delete(
    "/musicians/{musician_id}",
    summary="Remove a musician from the band (board only)",
    responses={
        400: {"description": "Invalid target"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Musician not found"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def remove_musician(
    musician_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> SuccessResponse:
    """Take a musician off the band. Board only.

    There was no way to do this: `left_at` was only ever written by someone
    about themselves, and the best a board could manage was `role: GUEST` —
    a guest still reads everything the band has. Sets `left_at` rather than
    deleting the row, the person's answers and reimbursements pointing at it.
    """
    result = await session.execute(
        select(Musician).where(
            Musician.id == musician_id,
            Musician.fanfare_id == fanfare.id,
        )
    )
    target = result.scalar_one_or_none()
    if not target:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Musician not found",
        )

    if target.left_at is not None:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.MUSICIAN_ALREADY_LEFT,
            detail="Musician has already left",
        )
    # This refusal is also what keeps the band from losing its board and from
    # emptying: the caller is a board member and stays one, so removing anybody
    # else leaves at least them. Counting the board or the roster on top, the way
    # `leave` has to, would be dead code here — and counting the roster would
    # refuse to remove a guest from a band whose line-up is down to the caller,
    # a guest not being part of it.
    if target.user_id == user.id:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.USE_LEAVE_INSTEAD,
            detail="Use leave to step off the band yourself",
        )

    await _guard_payer(session, fanfare.id, target)
    target.left_at = datetime.now(UTC)
    target.role = MusicianRole.MEMBER
    session.add(target)
    await withdraw_board_invitation(session, target)
    dropped = await drop_upcoming_answers(session, [target.id], target.left_at)
    record_member_left(
        session,
        fanfare_id=fanfare.id,
        musician_id=target.id,
        actor_id=user.id,
    )
    await session.commit()
    if feature_available(fanfare, "playability"):
        recheck_line_ups(dropped)

    await session.refresh(target, attribute_names=["user"])
    await send_musician_left(fanfare.id, visible_name(target), user.id)

    return SuccessResponse(success=True)


@router.patch(
    "/musicians/{musician_id}",
    summary="Update a musician",
    responses={
        400: {"description": "Invalid update"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Musician not found"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def update_musician(
    musician_id: UUID,
    body: MusicianUpdateRequest,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> MusicianResponse:
    """Update a musician's role or instrument.

    Board, for a musician not on it, invites them onto it instead: their role
    stays until they accept, and the answer shows the invitation. In a demo
    band, whose musicians are made up, the seat is given at once. A musician
    who becomes a guest loses the invitation they had.
    """
    result = await session.execute(
        select(Musician)
        .where(Musician.id == musician_id, Musician.fanfare_id == fanfare.id)
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
    )
    target = result.scalar_one_or_none()
    if not target:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Musician not found",
        )

    update_data = body.model_dump(exclude_unset=True)
    old_role = target.role

    invite_onto_board = (
        update_data.get("role") == MusicianRole.BOARD
        and not target.is_board
        and not fanfare.is_demo
    )
    if invite_onto_board:
        if target.left_at is not None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.MUSICIAN_ALREADY_LEFT,
                detail="Musician has already left",
            )
        del update_data["role"]

    await _guard_line_up_change(
        session, fanfare.id, target, update_data.get("role", old_role)
    )

    if "primary_instrument_id" in update_data:
        instrument_id = update_data["primary_instrument_id"]
        if instrument_id is not None:
            inst_result = await session.execute(
                select(Instrument).where(
                    Instrument.id == instrument_id,
                    Instrument.fanfare_id == fanfare.id,
                    col(Instrument.on_line_up).is_(True),
                )
            )
            if not inst_result.scalar_one_or_none():
                raise ApiError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code=ErrorCode.INVALID_INSTRUMENT,
                    detail="Invalid instrument",
                )

    old_instrument = target.primary_instrument_id
    for field, value in update_data.items():
        setattr(target, field, value)

    held_invitation = None
    if invite_onto_board:
        invitation, invited = await invite_to_board(session, target, user)
        if invited:
            held_invitation = (
                invitation.id,
                await hold(session, HeldTopic.BOARD_INVITATION, invitation.id, user.id),
            )
    elif target.role == MusicianRole.GUEST:
        await withdraw_board_invitation(session, target)

    # One field, one notification: a single move covers what used to be
    # promotion, demotion and status change. It goes out once the edits
    # settle, and only if the role changed by then: a wrong pick put right at
    # once reaches nobody, and leaves nothing in the feed.
    held_role = None
    if target.role != old_role:
        held_role = await hold(
            session,
            HeldTopic.MEMBER_ROLE,
            target.id,
            user.id,
            before=old_role,
            detail=BY_BOARD,
        )
    session.add(target)
    await session.commit()
    await _recheck_instrument_change(session, fanfare, target, old_instrument)
    await session.refresh(target, attribute_names=["user", "primary_instrument"])
    if held_role is not None:
        await schedule_held(HeldTopic.MEMBER_ROLE, target.id, held_role)
    if held_invitation is not None:
        await schedule_held(HeldTopic.BOARD_INVITATION, *held_invitation)

    to_board = await _board_invitations(session, fanfare.id, target.id)
    return _serialize_musician(
        target,
        viewer_is_board=True,
        viewer_user_id=user.id,
        board_invitation=to_board.get(target.id),
    )
