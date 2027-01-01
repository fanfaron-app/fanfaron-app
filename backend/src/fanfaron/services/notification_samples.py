"""Every push notification the app sends, filled with made-up values.

The backoffice shows them. Each text is built from the same templates as the
notification itself.
"""

from datetime import UTC, datetime

from fanfaron.formatting import Amount
from fanfaron.i18n import Verbatim
from fanfaron.models import MusicianRole
from fanfaron.services.band_export import EXPORT_READY_PUSH
from fanfaron.services.cover_reminders import end_day
from fanfaron.services.event_mentions import EventMention
from fanfaron.services.notifications import (
    _ATTENDANCE_UPDATED_BODY,
    _BOARD_INVITATION_BODY,
    _COVER_ENDING_BODY,
    _COVER_READ_ONLY_BODY,
    _DELETION_CANCELLED_BODY,
    _DELETION_REQUESTED_BODY,
    _EXPENSE_SUBMITTED_BODY,
    _EXPENSES_SETTLED_BODY,
    _MUSICIAN_LEFT_BODY,
    _ROLE_MESSAGES,
    _SELF_ROLE_MESSAGES,
    Body,
    _about_event,
    _with_note,
)

BAND = "Example Brass Band"
MEMBER = "Alice Martin"
EVENT = EventMention(
    label=Verbatim("Spring Concert"),
    start=datetime(2027, 4, 17, 18, 30, tzinfo=UTC),
    all_day=False,
)
READ_ONLY_ON = end_day(datetime(2027, 7, 1, tzinfo=UTC))

SAMPLES: dict[str, Body] = {
    "event_created": EVENT.render,
    "event_cancelled": EVENT.render,
    "event_confirmed": EVENT.render,
    "event_deleted": EVENT.render,
    "event_restored": EVENT.render,
    "announcement_created": Verbatim("Rehearsal moves to the town hall on Saturday"),
    "deletion_requested": _DELETION_REQUESTED_BODY.bind(fanfare=BAND),
    "deletion_cancelled": _DELETION_CANCELLED_BODY.bind(fanfare=BAND),
    "attendance_set": _about_event(_ATTENDANCE_UPDATED_BODY, EVENT),
    "role_changed": _ROLE_MESSAGES[MusicianRole.BOARD].bind(fanfare=BAND),
    "board_invitation": _BOARD_INVITATION_BODY.bind(name=MEMBER),
    "expense_submitted": _EXPENSE_SUBMITTED_BODY.bind(
        description="Train tickets", amount=Amount(4250)
    ),
    "expenses_settled": _with_note(
        _EXPENSES_SETTLED_BODY.bind(count=1, total=Amount(4250)),
        "Paid by transfer",
    ),
    "line_up_change": _SELF_ROLE_MESSAGES[MusicianRole.GUEST].bind(name=MEMBER),
    "musician_left": _MUSICIAN_LEFT_BODY.bind(name=MEMBER),
    "cover_ending": _COVER_ENDING_BODY.bind(fanfare=BAND, date=READ_ONLY_ON),
    "cover_read_only": _COVER_READ_ONLY_BODY.bind(fanfare=BAND),
    "band_export_ready": EXPORT_READY_PUSH.bind(band=BAND),
    "piece_created": Verbatim("Zombie"),
    "setlist_created": Verbatim("Spring Concert"),
    "piece_archived": Verbatim("Zombie"),
    "piece_restored": Verbatim("Zombie"),
}
"""The text of each notification, by the name of its kind."""
