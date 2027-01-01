"""Every push notification the app sends.

A notification is sent through its kind: the kind gives its title and the
category that mutes it. The backoffice lists the kinds, with what triggers
each one and who receives it.
"""

from dataclasses import dataclass
from enum import StrEnum

from fanfaron.backoffice_text import backoffice_text
from fanfaron.i18n import Msg


class NotificationCategory(StrEnum):
    """The toggle that mutes a notification, in the band settings."""

    EVENTS = "events"
    ANNOUNCEMENTS = "announcements"
    EXPENSES = "expenses"
    MANAGEMENT = "management"
    PIECES = "pieces"
    # Personal notifications addressed to a single member (role, status or
    # attendance changes). This category deliberately has no matching column on
    # NotificationPreference, so the getattr(pref, category, True) gate always
    # returns True: these are transactional and can never be muted.
    PERSONAL = "personal"


@dataclass(frozen=True)
class NotificationKind:
    """One notification the app sends.

    The label, the trigger, the recipients and the delay are for the
    backoffice, which translates them.
    """

    name: str
    label: str
    title: Msg
    category: NotificationCategory
    trigger: str
    recipients: str
    delay: str | None = None


_ROSTER = backoffice_text("Members and board of the band, not the guests")
_BOARD = backoffice_text("Board of the band")
_DEBOUNCED = backoffice_text(
    "30 seconds after the last change, and only if the change still stands"
)
_HELD_NEW = backoffice_text("30 seconds after it is created, unless deleted by then")
_HELD_INVITATION = backoffice_text(
    "30 seconds after it is sent, unless withdrawn by then"
)

EVENT_CREATED = NotificationKind(
    name="event_created",
    label=backoffice_text("New event"),
    title=Msg("New event"),
    category=NotificationCategory.EVENTS,
    trigger=backoffice_text("Someone creates an event."),
    recipients=_ROSTER,
    delay=_HELD_NEW,
)
EVENT_CANCELLED = NotificationKind(
    name="event_cancelled",
    label=backoffice_text("Event cancelled"),
    title=Msg("Event cancelled"),
    category=NotificationCategory.EVENTS,
    trigger=backoffice_text("Someone cancels an event."),
    recipients=backoffice_text("Musicians who answered present, and the board"),
    delay=_DEBOUNCED,
)
EVENT_CONFIRMED = NotificationKind(
    name="event_confirmed",
    label=backoffice_text("Event confirmed"),
    title=Msg("Event confirmed"),
    category=NotificationCategory.EVENTS,
    trigger=backoffice_text("Someone confirms an event that was to be confirmed."),
    recipients=backoffice_text("Musicians who answered present or maybe"),
    delay=_DEBOUNCED,
)
EVENT_DELETED = NotificationKind(
    name="event_deleted",
    label=backoffice_text("Event deleted"),
    title=Msg("Event deleted"),
    category=NotificationCategory.EVENTS,
    trigger=backoffice_text("Someone deletes an event."),
    recipients=backoffice_text("Musicians who answered present, and the board"),
    delay=_DEBOUNCED,
)
EVENT_RESTORED = NotificationKind(
    name="event_restored",
    label=backoffice_text("Event restored"),
    title=Msg("Event restored"),
    category=NotificationCategory.EVENTS,
    trigger=backoffice_text("A board member restores a deleted event."),
    recipients=backoffice_text("Musicians who answered present, and the board"),
    delay=_DEBOUNCED,
)
ANNOUNCEMENT_CREATED = NotificationKind(
    name="announcement_created",
    label=backoffice_text("New announcement"),
    title=Msg("New announcement"),
    category=NotificationCategory.ANNOUNCEMENTS,
    trigger=backoffice_text("Someone posts an announcement."),
    recipients=_ROSTER,
    delay=_HELD_NEW,
)
DELETION_REQUESTED = NotificationKind(
    name="deletion_requested",
    label=backoffice_text("Band deletion requested"),
    title=Msg("Deletion requested"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text("A board member asks to delete the band."),
    recipients=_ROSTER,
    delay=_DEBOUNCED,
)
DELETION_CANCELLED = NotificationKind(
    name="deletion_cancelled",
    label=backoffice_text("Band deletion cancelled"),
    title=Msg("Deletion cancelled"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text("A board member cancels the deletion of the band."),
    recipients=_ROSTER,
    delay=_DEBOUNCED,
)
ATTENDANCE_SET = NotificationKind(
    name="attendance_set",
    label=backoffice_text("Answer set by the board"),
    title=Msg("Attendance updated"),
    category=NotificationCategory.PERSONAL,
    trigger=backoffice_text("A board member changes a musician's answer to an event."),
    recipients=backoffice_text("That musician"),
    delay=_DEBOUNCED,
)
ROLE_CHANGED = NotificationKind(
    name="role_changed",
    label=backoffice_text("Role changed"),
    title=Msg("Role changed"),
    category=NotificationCategory.PERSONAL,
    trigger=backoffice_text(
        "The board makes a musician a guest, a member or a board member."
    ),
    recipients=backoffice_text("That musician"),
    delay=_DEBOUNCED,
)
BOARD_INVITATION = NotificationKind(
    name="board_invitation",
    label=backoffice_text("Invitation to the board"),
    title=Msg("Board invitation"),
    category=NotificationCategory.PERSONAL,
    trigger=backoffice_text("A board member invites a member onto the board."),
    recipients=backoffice_text("That member"),
    delay=_HELD_INVITATION,
)
EXPENSE_SUBMITTED = NotificationKind(
    name="expense_submitted",
    label=backoffice_text("New expense claim"),
    title=Msg("New expense claim"),
    category=NotificationCategory.EXPENSES,
    trigger=backoffice_text("A musician submits an expense claim."),
    recipients=_BOARD,
    delay=_HELD_NEW,
)
EXPENSES_SETTLED = NotificationKind(
    name="expenses_settled",
    label=backoffice_text("Expenses settled"),
    title=Msg("Expenses settled"),
    category=NotificationCategory.EXPENSES,
    trigger=backoffice_text("The board settles one or more claims of a musician."),
    recipients=backoffice_text("That musician"),
)
LINE_UP_CHANGE = NotificationKind(
    name="line_up_change",
    label=backoffice_text("Line-up change"),
    title=Msg("Line-up change"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text(
        "A musician becomes a guest or a member again, or accepts to join the board."
    ),
    recipients=_BOARD,
    delay=_DEBOUNCED,
)
MUSICIAN_LEFT = NotificationKind(
    name="musician_left",
    label=backoffice_text("Musician left"),
    title=Msg("Musician left"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text("A musician leaves the band, or the board removes them."),
    recipients=_BOARD,
)
COVER_ENDING = NotificationKind(
    name="cover_ending",
    label=backoffice_text("Read-only in 7 days"),
    title=Msg("Read-only soon"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text(
        "The band becomes read-only in 7 days, with the reminder sent by mail or SMS."
    ),
    recipients=_BOARD,
)
COVER_READ_ONLY = NotificationKind(
    name="cover_read_only",
    label=backoffice_text("Now read-only"),
    title=Msg("Now read-only"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text(
        "The band has become read-only, with the notice sent by mail or SMS."
    ),
    recipients=_BOARD,
)
BAND_EXPORT_READY = NotificationKind(
    name="band_export_ready",
    label=backoffice_text("Band export ready"),
    title=Msg("Export ready"),
    category=NotificationCategory.MANAGEMENT,
    trigger=backoffice_text("The export a board member asked for is ready."),
    recipients=backoffice_text("The board member who asked for it"),
)

PIECE_CREATED = NotificationKind(
    name="piece_created",
    label=backoffice_text("New piece"),
    title=Msg("New piece"),
    category=NotificationCategory.PIECES,
    trigger=backoffice_text("Someone adds a piece to the library."),
    recipients=_ROSTER,
    delay=_HELD_NEW,
)
SETLIST_CREATED = NotificationKind(
    name="setlist_created",
    label=backoffice_text("New setlist"),
    title=Msg("New setlist"),
    category=NotificationCategory.PIECES,
    trigger=backoffice_text("A board member creates or copies a setlist."),
    recipients=_ROSTER,
    delay=_HELD_NEW,
)
PIECE_ARCHIVED = NotificationKind(
    name="piece_archived",
    label=backoffice_text("Piece archived"),
    title=Msg("Piece archived"),
    category=NotificationCategory.PIECES,
    trigger=backoffice_text("A board member or an arranger archives a piece."),
    recipients=_ROSTER,
    delay=_DEBOUNCED,
)
PIECE_RESTORED = NotificationKind(
    name="piece_restored",
    label=backoffice_text("Piece back in the library"),
    title=Msg("Piece back in the library"),
    category=NotificationCategory.PIECES,
    trigger=backoffice_text(
        "A board member or an arranger brings a piece back from the archives."
    ),
    recipients=_ROSTER,
    delay=_DEBOUNCED,
)

KINDS: dict[str, NotificationKind] = {
    kind.name: kind
    for kind in list(globals().values())
    if isinstance(kind, NotificationKind)
}
"""Every kind, by name, in the order of this module."""
