"""What a viewer may see of another member.

Everything a serializer shows of somebody else goes through here: the contact
fields, the avatar, the display name, and what the band needs to clothe and feed
them. The rules used to be spelled out at each call site, which is how a member
who had left kept handing out their phone number on five endpoints out of six.
"""

from uuid import UUID

from fanfaron.models import Diet, GarmentCut, GarmentSize, Musician, User
from fanfaron.services.roster import has_left
from fanfaron.services.storage import avatar_url

# What a closed account is called once its personal data is stripped. It lives
# here rather than beside the closing code because every reader of a name goes
# through this module, and a closed account has to read the same everywhere.
ANONYMIZED_NAME = "Deleted user"


def inviter_name(user: User | None) -> str | None:
    """The name of whoever sent an invitation. None when the team sent it, or
    the account is nameless or was closed."""
    if user is None or user.name in ("", ANONYMIZED_NAME):
        return None

    return user.name


def visible_avatar(member: Musician | None) -> str | None:
    """The avatar to show for a member. A portrait is personal data served from
    a public bucket, so it goes away with the membership; unlike the contact
    fields it carries no sharing flag, being visible to the whole band."""
    if member is None or member.user is None or has_left(member):
        return None

    return avatar_url(member.user.avatar)


def visible_identity(
    member: Musician, *, viewer_is_board: bool, viewer_user_id: UUID
) -> tuple[str | None, str | None, str | None]:
    """Return the (email, phone, avatar) a viewer may see for a member, honoring
    the member's per-fanfare sharing flags. Board members and the member
    themselves always see the full details; other members only see the fields
    the member chose to share. Nothing is shown of a member who has left:
    sharing was consent to being reachable while in the band."""
    user = member.user
    if user is None or has_left(member):
        return None, None, None

    avatar = visible_avatar(member)
    if viewer_is_board or member.user_id == viewer_user_id:
        return user.email, user.phone, avatar

    email = user.email if member.share_email else None
    phone = user.phone if member.share_phone else None
    return email, phone, avatar


def visible_logistics(
    member: Musician, *, viewer_is_board: bool, viewer_user_id: UUID
) -> tuple[GarmentCut | None, GarmentSize | None, Diet | None]:
    """Return the (garment cut, garment size, diet) a viewer may see for a
    member. The board orders the clothes and feeds the band, so it reads them;
    everybody else reads nothing, the member themselves excepted. Unlike the
    contact fields there is no per-member flag: leaving the value empty is how
    somebody declines to say, so a value that exists is a value the band may
    use. Nothing is shown of a member who left."""
    user = member.user
    if (
        user is None
        or has_left(member)
        or not (viewer_is_board or member.user_id == viewer_user_id)
    ):
        return None, None, None

    return user.garment_cut, user.garment_size, user.diet


def visible_diet(member: Musician | None, *, viewer_may_organize: bool) -> Diet | None:
    """The diet a viewer may see on an event's attendance row. Gated on running
    the event rather than on the board seat: an organizer is the one who tells
    the caterer, and `can_edit_event` already means "board or this event's
    organizer". A member who has left keeps their answer on the event, but not
    their diet — the meal is over."""
    if member is None or not viewer_may_organize or has_left(member):
        return None

    return member.user.diet if member.user else None


def display_name(user: User | None) -> str:
    """The name to show for an account. Nobody joins a band without setting one
    (`get_identified_user`), so there is nothing to fall back on — falling back
    to the e-mail or the phone number is what used to publish a contact detail
    in a field no sharing flag guards."""
    return user.name if user else ""


def visible_name(member: Musician | None) -> str:
    """The name to show for a member of a band. A member who left keeps their
    name: an event still has to say who organized it.

    Somebody invited who never accepted has no membership, so no name: answering
    with the name on the account behind the address would tell the inviter
    whether it belongs to anyone, an enumeration oracle. Pending invitations are
    read back by their identifier only, in the musician list, where it is the
    value the board typed in itself.
    """
    if member is None:
        return ""

    return display_name(member.user)
