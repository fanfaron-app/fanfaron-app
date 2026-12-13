"""Token-based invitation links: public link info and redemption."""

from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, status
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Fanfare,
    Instrument,
    InvitationLink,
    Musician,
    MusicianRole,
)
from fanfaron.routers.dependencies import (
    DbSession,
    IdentifiedUser,
    RequestModel,
    refuse_new_members_if_read_only,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import record_member_joined
from fanfaron.services.invitations import (
    band_has_board,
    join_as_member,
    join_band,
    pending_invitation,
)
from fanfaron.services.roster import has_band_access
from fanfaron.services.storage import logo_url

router = APIRouter(prefix="/api/invitations", tags=["invitations"])


class RedeemRequest(RequestModel):
    primary_instrument_id: UUID | None = None
    """Instrument the joining musician plays."""


class InvitationInstrumentResponse(DocModel):
    """An instrument section someone joining through a link can pick."""

    id: UUID
    kind: str


class InvitationFanfareResponse(DocModel):
    """The band behind a link, held to what a stranger holding the URL may see."""

    name: str
    slug: str
    logo: str | None


class InvitationLinkInfoResponse(DocModel):
    """Public preview of an invitation link."""

    fanfare: InvitationFanfareResponse
    instruments: list[InvitationInstrumentResponse]
    expires_at: datetime
    """When the link stops working."""


class RedeemResponse(DocModel):
    """Where a redeemed link lands the musician."""

    slug: str
    already_member: bool
    """True when following the link changed nothing, because they were in the
    band already. Not an error: a link may be followed twice."""


async def valid_link_or_error(
    token: str, session: DbSession
) -> tuple[InvitationLink, Fanfare]:
    """Resolve a token to its link and fanfare, or raise 404/410.

    A band on its way out turns its links down here rather than at redemption:
    both the preview and the join go through this, and only the second one used
    to check, so a link to a band being deleted still showed its name and its
    instruments to anyone holding the URL.
    """
    link = (
        await session.execute(
            select(InvitationLink).where(InvitationLink.token == token)
        )
    ).scalar_one_or_none()
    if not link:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.INVITATION_NOT_FOUND,
            detail="Invitation link not found",
        )
    if datetime.now(UTC) > link.expires_at:
        raise ApiError(
            status_code=status.HTTP_410_GONE,
            code=ErrorCode.INVITATION_EXPIRED,
            detail="This invitation link has expired",
        )
    fanfare = (
        await session.execute(select(Fanfare).where(Fanfare.id == link.fanfare_id))
    ).scalar_one()
    # A demo band hands out no link: one found here was not made by the app.
    if fanfare.deletion_requested_at or fanfare.is_demo:
        raise ApiError(
            status_code=status.HTTP_410_GONE,
            code=ErrorCode.BAND_UNAVAILABLE,
            detail="This band is no longer available",
        )
    return link, fanfare


async def _fanfare_instruments(
    fanfare_id: UUID, session: DbSession
) -> list[InvitationInstrumentResponse]:
    """Serialize a fanfare's instruments (id + kind) in display order."""
    instruments = (
        (
            await session.execute(
                select(Instrument)
                .where(
                    Instrument.fanfare_id == fanfare_id,
                    col(Instrument.on_line_up).is_(True),
                )
                .order_by(col(Instrument.position))
            )
        )
        .scalars()
        .all()
    )
    return [InvitationInstrumentResponse(id=i.id, kind=i.kind) for i in instruments]


@router.get(
    "/link/{token}",
    summary="Get invitation link info",
    responses={
        403: {"description": "The band does not take new members for now"},
        404: {"description": "Link not found"},
        410: {"description": "Link expired or band unavailable"},
    },
)
async def get_link_info(token: str, session: DbSession) -> InvitationLinkInfoResponse:
    """Public preview of the band behind an invitation link, with its instruments."""
    link, fanfare = await valid_link_or_error(token, session)
    await refuse_new_members_if_read_only(session, fanfare)
    return InvitationLinkInfoResponse(
        fanfare=InvitationFanfareResponse(
            name=fanfare.name,
            slug=fanfare.slug,
            logo=logo_url(fanfare.logo),
        ),
        instruments=await _fanfare_instruments(fanfare.id, session),
        expires_at=link.expires_at,
    )


@router.post(
    "/link/{token}/redeem",
    summary="Redeem an invitation link",
    responses={
        400: {"description": "Invalid instrument"},
        401: {"description": "Not authenticated"},
        403: {"description": "The band does not take new members for now"},
        404: {"description": "Link not found"},
        409: {"description": "Left the band; a board has to invite them back"},
        410: {"description": "Link expired or band unavailable"},
    },
)
async def redeem_link(
    token: str,
    user: IdentifiedUser,
    session: DbSession,
    body: RedeemRequest | None = None,
) -> RedeemResponse:
    """Join the band behind a valid link as an active member (idempotent)."""
    _link, fanfare = await valid_link_or_error(token, session)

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

    musician = (
        await session.execute(
            select(Musician).where(
                Musician.user_id == user.id,
                Musician.fanfare_id == fanfare.id,
            )
        )
    ).scalar_one_or_none()

    # Guests already belong to the band, so following the link again is a no-op
    # rather than a silent promotion back onto the line-up.
    if musician is not None and has_band_access(musician):
        return RedeemResponse(slug=fanfare.slug, already_member=True)
    await refuse_new_members_if_read_only(session, fanfare)

    # Someone the band invited in person joins the way the invitation says: the
    # band already decided, a former member included. A seat on the board
    # needs a yes the link does not ask for: they join as a member, and the
    # board's invitation waits for their answer. A band with nobody on its
    # board yet gets its seat taken, or it would have nobody to run it.
    invitation = await pending_invitation(session, fanfare.id, user.id)
    if invitation is not None:
        if invitation.role == MusicianRole.BOARD and await band_has_board(
            session, fanfare.id
        ):
            musician = await join_as_member(session, invitation, instrument_id)
        else:
            musician = await join_band(session, invitation, instrument_id)
    else:
        # A link brings new people in; it does not undo a departure. Coming
        # back has to be the band's decision, or a board that took somebody
        # off the roster would find them back on it with a URL that is still
        # doing the rounds.
        if musician is not None:
            raise ApiError(
                status_code=status.HTTP_409_CONFLICT,
                code=ErrorCode.REJOIN_REFUSED,
                detail="Ask the band to invite you back",
            )
        musician = Musician(
            user_id=user.id,
            fanfare_id=fanfare.id,
            role=MusicianRole.MEMBER,
            primary_instrument_id=instrument_id,
        )
        session.add(musician)
        await session.flush()

    record_member_joined(
        session,
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        actor_id=user.id,
    )
    await session.commit()

    return RedeemResponse(slug=fanfare.slug, already_member=False)
