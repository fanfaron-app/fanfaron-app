"""Members of a band and the invitations into it, as the band's list shows them."""

from datetime import datetime
from uuid import UUID

from fanfaron.models import (
    Diet,
    GarmentCut,
    GarmentSize,
    Invitation,
    Musician,
    MusicianRole,
)
from fanfaron.schemas import DocModel
from fanfaron.services.invitations import (
    BoardInvitationResponse,
    board_invitation_response,
)
from fanfaron.services.visibility import (
    inviter_name,
    visible_identity,
    visible_logistics,
    visible_name,
)


class MusicianInstrumentResponse(DocModel):
    """The instrument section a member is counted in."""

    id: UUID
    kind: str


class MusicianResponse(DocModel):
    """A member of the band, as `serialize_musician` sends it.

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


def serialize_musician(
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


def serialize_invitation(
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
