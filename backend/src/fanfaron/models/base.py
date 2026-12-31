import re
import secrets
import unicodedata
from enum import StrEnum


class MusicianRole(StrEnum):
    """What a member is to their band. The three roles are exclusive.

    MEMBER and BOARD are both on the line-up; BOARD adds the management rights.
    Guests are former or occasional members: they keep full access to the band's
    data but are off the line-up, so the band never notifies them by default and
    events only list them once they have answered.
    """

    MEMBER = "MEMBER"
    BOARD = "BOARD"
    GUEST = "GUEST"


class InvitationKind(StrEnum):
    """What accepting an invitation does."""

    BAND = "BAND"
    """Join the band, with the role offered."""
    BOARD = "BOARD"
    """Join the board, for someone already in the band."""


class InvitationOutcome(StrEnum):
    """How an invitation was answered."""

    ACCEPTED = "ACCEPTED"
    DECLINED = "DECLINED"
    """By the person invited, or by closing their account."""
    WITHDRAWN = "WITHDRAWN"
    """By the band's board, or by the app once it no longer applies: when two
    accounts merge, for a band the person is already in."""
    EXPIRED = "EXPIRED"
    """Nobody answered in time."""


class AttendanceStatus(StrEnum):
    PRESENT = "PRESENT"
    ABSENT = "ABSENT"
    MAYBE = "MAYBE"
    NOT_ANSWERED = "NOT_ANSWERED"


class ConfirmationStatus(StrEnum):
    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"


class EventType(StrEnum):
    CONTRACT = "CONTRACT"
    BUSKING = "BUSKING"
    VOLUNTEER = "VOLUNTEER"
    REHEARSAL = "REHEARSAL"
    RESIDENCY = "RESIDENCY"
    FESTIVAL = "FESTIVAL"
    INTER_FANFARE = "INTER_FANFARE"


class InstrumentKind(StrEnum):
    CLARINET = "CLARINET"
    FLUTE = "FLUTE"
    SAX_SOPRANO = "SAX_SOPRANO"
    SAX_ALTO = "SAX_ALTO"
    SAX_TENOR = "SAX_TENOR"
    SAX_BARITONE = "SAX_BARITONE"
    TRUMPET = "TRUMPET"
    TROMBONE = "TROMBONE"
    BASS_TROMBONE = "BASS_TROMBONE"
    EUPHONIUM = "EUPHONIUM"
    TUBA = "TUBA"
    SOUSAPHONE = "SOUSAPHONE"
    BANJO = "BANJO"
    DOUBLE_BASS = "DOUBLE_BASS"
    ACCORDION = "ACCORDION"
    VOCALS = "VOCALS"
    DRUMS = "DRUMS"
    BASS_DRUM = "BASS_DRUM"
    SNARE_DRUM = "SNARE_DRUM"
    PERCUSSION = "PERCUSSION"
    # Not played: the full score the conductor reads. A band hosts it off its
    # line-up, for the sheet music only.
    CONDUCTOR = "CONDUCTOR"


class GarmentCut(StrEnum):
    """Which cut of band clothing a member wears — a t-shirt, a sweatshirt, or
    whatever the band orders next. Two values, because that is what a supplier's
    order form has: a straight unisex body and a fitted one."""

    UNISEX = "UNISEX"
    FITTED = "FITTED"


class GarmentSize(StrEnum):
    """Sizes are declared in order, smallest first, and read back in that order
    everywhere: an order form sorted alphabetically is unreadable."""

    XS = "XS"
    S = "S"
    M = "M"
    L = "L"
    XL = "XL"
    XXL = "XXL"
    XXXL = "XXXL"


class Diet(StrEnum):
    """What a member eats, for the head count an event's organizers hand the
    caterer. Deliberately three values and no free text: an allergy typed into a
    box cannot be counted, and pretending otherwise is how a band ends up
    serving somebody the wrong meal."""

    OMNIVORE = "OMNIVORE"
    VEGETARIAN = "VEGETARIAN"
    VEGAN = "VEGAN"


class ExpenseStatus(StrEnum):
    PENDING = "PENDING"
    REIMBURSED = "REIMBURSED"
    REFUSED = "REFUSED"


class ActivityType(StrEnum):
    FANFARE_CREATED = "FANFARE_CREATED"
    EVENT_CREATED = "EVENT_CREATED"
    EVENT_CONFIRMED = "EVENT_CONFIRMED"
    EVENT_CANCELLED = "EVENT_CANCELLED"
    # The band became complete, or stopped being so. "Maybe" answers do not
    # make it complete: see `is_complete`.
    EVENT_BECAME_PLAYABLE = "EVENT_BECAME_PLAYABLE"
    EVENT_BECAME_UNPLAYABLE = "EVENT_BECAME_UNPLAYABLE"
    PIECE_ADDED = "PIECE_ADDED"
    ANNOUNCEMENT_PUBLISHED = "ANNOUNCEMENT_PUBLISHED"
    EXPENSE_SUBMITTED = "EXPENSE_SUBMITTED"
    EXPENSE_REIMBURSED = "EXPENSE_REIMBURSED"
    EXPENSE_REFUSED = "EXPENSE_REFUSED"
    MEMBER_JOINED = "MEMBER_JOINED"
    MEMBER_LEFT = "MEMBER_LEFT"
    BOARD_GRANTED = "BOARD_GRANTED"
    BOARD_REVOKED = "BOARD_REVOKED"
    # A musician turned down an invitation to join the board. Seen by the board
    # only.
    BOARD_DECLINED = "BOARD_DECLINED"
    # A confirmed event is over. Recorded by a periodic task, not by a person.
    EVENT_HELD = "EVENT_HELD"


class ActivityVisibility(StrEnum):
    ALL = "ALL"
    BOARD = "BOARD"
    USER = "USER"


class OTPPurpose(StrEnum):
    """What a one-time code may be redeemed for.

    Signing in and claiming an identity are not the same stake — the second
    absorbs whoever already owns that address — so a code issued for one is
    refused by the other. Without the distinction, the code the unauthenticated
    login route mails out would open the identity change just as well.
    """

    LOGIN = "LOGIN"
    IDENTITY = "IDENTITY"


class ActivityTargetType(StrEnum):
    EVENT = "EVENT"
    PIECE = "PIECE"
    ANNOUNCEMENT = "ANNOUNCEMENT"
    EXPENSE = "EXPENSE"
    MUSICIAN = "MUSICIAN"


def generate_slug_base(name: str) -> str:
    """Generate a URL-safe slug base from a name (without unique suffix)."""
    normalized = unicodedata.normalize("NFKD", name)
    ascii_name = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "-", ascii_name.lower()).strip("-")


def generate_slug(name: str) -> str:
    """Generate a unique slug from a name."""
    base = generate_slug_base(name)
    unique_id = secrets.token_hex(4)
    return f"{base}-{unique_id}"


def new_calendar_token() -> str:
    """Mint the secret that stands for a calendar feed URL.

    A calendar client cannot carry a session cookie, so the URL is the whole
    credential and has to be unguessable. Random and stored rather than derived
    from the row's id, because that is what makes it revocable: replacing the
    value in place invalidates a leaked feed without touching anything else.
    """
    return secrets.token_urlsafe(32)
