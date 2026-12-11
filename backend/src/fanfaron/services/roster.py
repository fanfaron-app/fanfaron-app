"""Membership predicates.

Two distinct questions used to share the single `status == ACTIVE` filter:
whether a member may read a band's data, and whether they belong to its
line-up. Guests answer yes to the first and no to the second, so the two must
never be spelled out inline again.
"""

from typing import Any

from sqlmodel import col

from fanfaron.models import Musician, MusicianRole

# Roles that grant access to a band, and roles that make up its line-up. Spelled
# out rather than "everything but the ones excluded" so a future role has to opt
# in deliberately.
BAND_ACCESS_ROLES = (MusicianRole.MEMBER, MusicianRole.BOARD, MusicianRole.GUEST)
ROSTER_ROLES = (MusicianRole.MEMBER, MusicianRole.BOARD)


def band_access_clauses() -> tuple[Any, ...]:
    """SQL conditions matching the members who may read a band's data."""
    return (
        ~col(Musician.is_pending),
        col(Musician.role).in_(BAND_ACCESS_ROLES),
        col(Musician.left_at).is_(None),
    )


def on_roster_clauses() -> tuple[Any, ...]:
    """SQL conditions matching the members who make up a band's line-up."""
    return (
        ~col(Musician.is_pending),
        col(Musician.role).in_(ROSTER_ROLES),
        col(Musician.left_at).is_(None),
    )


def board_clauses() -> tuple[Any, ...]:
    """SQL conditions matching the members who manage a band."""
    return (
        ~col(Musician.is_pending),
        col(Musician.role) == MusicianRole.BOARD,
        col(Musician.left_at).is_(None),
    )


def has_band_access(musician: Musician) -> bool:
    """Whether a member may read their band's data."""
    return (
        not musician.is_pending
        and musician.role in BAND_ACCESS_ROLES
        and musician.left_at is None
    )


def is_on_roster(musician: Musician) -> bool:
    """Whether a member belongs to their band's line-up."""
    return (
        not musician.is_pending
        and musician.role in ROSTER_ROLES
        and musician.left_at is None
    )


def has_left(musician: Musician) -> bool:
    """Whether a member is no longer part of their band, either because they
    left or because they never accepted the invitation."""
    return musician.is_pending or musician.left_at is not None
