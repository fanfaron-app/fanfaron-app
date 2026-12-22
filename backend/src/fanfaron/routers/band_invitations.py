import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from pydantic import Field, model_validator
from sqlalchemy import and_, or_
from sqlalchemy.orm import selectinload
from sqlmodel import col, delete, select

from fanfaron.config import settings
from fanfaron.database import get_or_404
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import negotiate_locale
from fanfaron.models import (
    Fanfare,
    HeldTopic,
    Instrument,
    Invitation,
    InvitationKind,
    InvitationLink,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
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
from fanfaron.routers.musician_schemas import (
    MusicianInstrumentResponse,
    MusicianResponse,
    serialize_invitation,
    serialize_musician,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import (
    record_board_declined,
    record_member_joined,
)
from fanfaron.services.held_notifications import BY_SELF, hold
from fanfaron.services.identifier import NormalizedIdentifier
from fanfaron.services.instruments import check_line_up_instrument
from fanfaron.services.invitations import (
    Channel,
    answer_invitation,
    band_has_board,
    change_offered_role,
    expire_invitations,
    invite,
    join_band,
    pending_invitation,
)
from fanfaron.services.storage import logo_url
from fanfaron.tasks import schedule_held

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["musicians"])


# --- Request / Response models ---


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
    return serialize_musician(musician, viewer_is_board=True, viewer_user_id=user.id)


# --- Endpoints ---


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
        serialized = serialize_invitation(sent.invitation)
    else:
        assert sent.member is not None  # invite() returns one or the other
        await session.refresh(
            sent.member, attribute_names=["user", "primary_instrument"]
        )
        serialized = serialize_musician(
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
    await check_line_up_instrument(session, fanfare.id, instrument_id)

    musician = await join_band(session, invitation, instrument_id, role)
    record_member_joined(
        session,
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        actor_id=user.id,
    )
    await session.commit()
    await session.refresh(musician, attribute_names=["user", "primary_instrument"])

    return serialize_musician(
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
    invitation = await get_or_404(
        session,
        select(Invitation)
        .where(
            Invitation.id == invitation_id,
            Invitation.fanfare_id == fanfare.id,
            Invitation.kind == InvitationKind.BAND,
        )
        .options(selectinload(Invitation.invited_by)),
        "Invitation",
    )
    await change_offered_role(session, invitation, body.role, user)
    await session.commit()
    return serialize_invitation(invitation)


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
        await get_or_404(
            session,
            select(Musician.id).where(
                Musician.id == musician_id, Musician.fanfare_id == fanfare.id
            ),
            "Musician",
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
