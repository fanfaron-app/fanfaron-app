from datetime import UTC, datetime
from uuid import uuid7

from fanfaron.models import Musician, MusicianRole
from fanfaron.services.roster import has_band_access


def _member(*, role=MusicianRole.MEMBER, is_pending=False, left=False):
    """Build a transient musician for predicate tests."""
    return Musician(
        user_id=uuid7(),
        fanfare_id=uuid7(),
        role=role,
        is_pending=is_pending,
        left_at=datetime.now(UTC) if left else None,
    )


def test_has_band_access_member():
    """A member on the line-up may read the band."""
    assert has_band_access(_member())


def test_has_band_access_board():
    """The board reads the band like any member."""
    assert has_band_access(_member(role=MusicianRole.BOARD))


def test_has_band_access_guest():
    """A guest is off the line-up but keeps full read access."""
    assert has_band_access(_member(role=MusicianRole.GUEST))


def test_has_band_access_pending_invitation():
    """An unaccepted invitation grants nothing."""
    assert not has_band_access(_member(is_pending=True))


def test_has_band_access_left_member():
    """Leaving revokes access whatever the role says."""
    assert not has_band_access(_member(left=True))
    assert not has_band_access(_member(role=MusicianRole.GUEST, left=True))


def test_is_board_follows_the_role():
    """The derived flag can never disagree with the role."""
    assert _member(role=MusicianRole.BOARD).is_board
    assert not _member(role=MusicianRole.MEMBER).is_board
    assert not _member(role=MusicianRole.GUEST).is_board


def test_is_guest_follows_the_role():
    """Same for the off-line-up flag."""
    assert _member(role=MusicianRole.GUEST).is_guest
    assert not _member(role=MusicianRole.MEMBER).is_guest
