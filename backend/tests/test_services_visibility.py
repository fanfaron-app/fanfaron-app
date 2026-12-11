from datetime import UTC, datetime
from uuid import uuid7

from fanfaron.models import Diet, GarmentCut, GarmentSize, Musician, User
from fanfaron.services.visibility import (
    display_name,
    visible_avatar,
    visible_diet,
    visible_identity,
    visible_logistics,
    visible_name,
)


def _member(
    *,
    share_email=True,
    share_phone=True,
    with_user=True,
    left_at=None,
    is_pending=False,
    avatar="avatar.png",
    diet=Diet.VEGAN,
):
    """Build a transient musician with an attached user for helper tests."""
    user_id = uuid7()
    member = Musician(
        user_id=user_id,
        fanfare_id=uuid7(),
        share_email=share_email,
        share_phone=share_phone,
        left_at=left_at,
        is_pending=is_pending,
    )
    member.user = (
        User(
            id=user_id,
            name="A",
            email="a@example.com",
            phone="+33600000001",
            avatar=avatar,
            garment_cut=GarmentCut.FITTED,
            garment_size=GarmentSize.L,
            diet=diet,
        )
        if with_user
        else None
    )
    return member


def test_visible_identity_board_sees_everything():
    """A board viewer sees contact details even when the member hides them."""
    member = _member(share_email=False, share_phone=False)
    email, phone, avatar = visible_identity(
        member, viewer_is_board=True, viewer_user_id=uuid7()
    )
    assert email == "a@example.com"
    assert phone == "+33600000001"
    assert avatar is not None


def test_visible_identity_self_sees_everything():
    """A member always sees their own contact details."""
    member = _member(share_email=False, share_phone=False)
    email, phone, _ = visible_identity(
        member, viewer_is_board=False, viewer_user_id=member.user_id
    )
    assert email == "a@example.com"
    assert phone == "+33600000001"


def test_visible_identity_non_board_shows_shared_email_only():
    """A non-board viewer sees only the fields the member shares (email)."""
    member = _member(share_email=True, share_phone=False)
    email, phone, avatar = visible_identity(
        member, viewer_is_board=False, viewer_user_id=uuid7()
    )
    assert email == "a@example.com"
    assert phone is None
    assert avatar is not None


def test_visible_identity_non_board_shows_shared_phone_only():
    """A non-board viewer sees only the fields the member shares (phone)."""
    member = _member(share_email=False, share_phone=True)
    email, phone, _ = visible_identity(
        member, viewer_is_board=False, viewer_user_id=uuid7()
    )
    assert email is None
    assert phone == "+33600000001"


def test_visible_identity_missing_user():
    """A member without a loaded user yields nothing at all."""
    member = _member(with_user=False)
    assert visible_identity(member, viewer_is_board=True, viewer_user_id=uuid7()) == (
        None,
        None,
        None,
    )


def test_visible_identity_member_who_left_shows_nothing_to_the_board():
    """Leaving takes the contact details away from everyone, board included.

    Sharing was consent to being reachable while in the band, and the board is
    precisely the viewer that bypasses the sharing flags.
    """
    member = _member(left_at=datetime.now(UTC))
    assert visible_identity(member, viewer_is_board=True, viewer_user_id=uuid7()) == (
        None,
        None,
        None,
    )


def test_visible_identity_pending_member_shows_nothing():
    """Somebody who never accepted has consented to nothing."""
    member = _member(is_pending=True)
    assert visible_identity(member, viewer_is_board=True, viewer_user_id=uuid7()) == (
        None,
        None,
        None,
    )


def test_visible_avatar_follows_membership():
    """The avatar is served while the membership lasts, and not after."""
    assert visible_avatar(_member()) is not None
    assert visible_avatar(_member(left_at=datetime.now(UTC))) is None
    assert visible_avatar(_member(is_pending=True)) is None
    assert visible_avatar(_member(with_user=False)) is None
    assert visible_avatar(_member(avatar=None)) is None
    assert visible_avatar(None) is None


def test_visible_logistics_board_reads_the_order_form():
    """The board orders the clothes, so it reads the sizes."""
    assert visible_logistics(
        _member(), viewer_is_board=True, viewer_user_id=uuid7()
    ) == (GarmentCut.FITTED, GarmentSize.L, Diet.VEGAN)


def test_visible_logistics_self():
    """A member always reads back what they entered."""
    member = _member()
    assert visible_logistics(
        member, viewer_is_board=False, viewer_user_id=member.user_id
    ) == (GarmentCut.FITTED, GarmentSize.L, Diet.VEGAN)


def test_visible_logistics_plain_member_reads_nothing():
    """Another member of the same band is not the one placing the order."""
    assert visible_logistics(
        _member(), viewer_is_board=False, viewer_user_id=uuid7()
    ) == (None, None, None)


def test_visible_logistics_stops_with_the_membership():
    """Somebody who left, or never accepted, is not being clothed or fed."""
    for member in (_member(left_at=datetime.now(UTC)), _member(is_pending=True)):
        assert visible_logistics(
            member, viewer_is_board=True, viewer_user_id=uuid7()
        ) == (None, None, None)


def test_visible_logistics_missing_user():
    """A member without a loaded user yields nothing at all."""
    assert visible_logistics(
        _member(with_user=False), viewer_is_board=True, viewer_user_id=uuid7()
    ) == (None, None, None)


def test_visible_diet_is_read_by_whoever_runs_the_event():
    """The gate is organizing the event, not holding the board seat: an
    organizer is the one who tells the caterer how many meals to make."""
    assert visible_diet(_member(), viewer_may_organize=True) == Diet.VEGAN
    assert visible_diet(_member(), viewer_may_organize=False) is None


def test_visible_diet_stops_with_the_membership():
    """The answer stays on the event; the diet does not."""
    assert (
        visible_diet(_member(left_at=datetime.now(UTC)), viewer_may_organize=True)
        is None
    )
    assert visible_diet(_member(is_pending=True), viewer_may_organize=True) is None


def test_visible_diet_of_nobody():
    """An attendance whose musician or account is gone answers nothing."""
    assert visible_diet(None, viewer_may_organize=True) is None
    assert visible_diet(_member(with_user=False), viewer_may_organize=True) is None


def test_visible_diet_of_somebody_who_did_not_say():
    """An empty value is how a member declines, and it reads as one."""
    assert visible_diet(_member(diet=None), viewer_may_organize=True) is None


def test_display_name_never_falls_back_to_a_contact_detail():
    """An account with no name shows nothing rather than its e-mail or phone."""
    user = User(id=uuid7(), name="", email="a@example.com", phone="+33600000001")
    assert display_name(user) == ""
    assert display_name(None) == ""
    user.name = "A"
    assert display_name(user) == "A"


def test_visible_name_reads_an_active_member():
    assert visible_name(_member()) == "A"


def test_visible_name_says_nothing_of_a_pending_invitee():
    """The oracle: the name on the account behind an invited address."""
    assert visible_name(_member(is_pending=True)) == ""


def test_visible_name_keeps_the_name_of_a_member_who_left():
    """Only `is_pending` filters. An event still has to say who organized it."""
    assert visible_name(_member(left_at=datetime.now(UTC))) == "A"


def test_visible_name_of_nobody():
    assert visible_name(None) == ""
