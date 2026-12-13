"""Every mail the app sends, filled with made-up values.

The backoffice shows them, and sends one to an address as a test.
"""

from collections.abc import Callable
from datetime import date, datetime
from uuid import UUID

from fanfaron.models import MandateMethod, NoticeKind, ReminderKind, Rhythm
from fanfaron.services.band_export import export_ready_mail
from fanfaron.services.billing_notices import Notice, notice_mail
from fanfaron.services.cover_reminders import Due, reminder_mail
from fanfaron.services.email import Mail, login_code_mail
from fanfaron.services.invitations import invitation_mail
from fanfaron.services.invoicing import invoice_mail
from fanfaron.team_time import PARIS

BAND = "Example Brass Band"
SLUG = "example-brass-band"
CODE = "123456"
COVER_END = datetime(2027, 7, 1, tzinfo=PARIS)
READ_ONLY_SINCE = datetime(2026, 7, 1, tzinfo=PARIS)


def _reminder(kind: ReminderKind) -> Callable[[str], Mail]:
    """The cover reminder of that kind, for the example band."""
    end = READ_ONLY_SINCE if kind is ReminderKind.READ_ONLY else COVER_END
    due = Due(UUID(int=0), BAND, SLUG, end, kind, price_cents=1000)
    return lambda locale: reminder_mail(due, locale)


WRITTEN_ON = date(2027, 6, 24)
DUE_ON = date(2027, 7, 1)


def _notice(
    kind: NoticeKind,
    *,
    rhythm: Rhythm = Rhythm.MONTHLY,
    method: MandateMethod = MandateMethod.DIRECT_DEBIT,
    due_on: date = DUE_ON,
    amount_cents: int | None = 1000,
    chosen_cents: int | None = None,
) -> Callable[[str], Mail]:
    """A billing notice of that kind, for the example band."""
    notice = Notice(
        kind=kind,
        band=BAND,
        slug=SLUG,
        rhythm=rhythm,
        due_on=due_on,
        amount_cents=amount_cents,
        written_on=WRITTEN_ON,
        method=method,
        last4="4321",
        reference="FANFARON-7Q2K9X",
        chosen_cents=chosen_cents,
    )
    return lambda locale: notice_mail(notice, locale)


SAMPLES: dict[str, Callable[[str], Mail]] = {
    "login_code": lambda locale: login_code_mail(CODE, "Fanfaron", locale),
    "invitation": lambda locale: invitation_mail(
        BAND, locale, board=False, valid_until=WRITTEN_ON
    ),
    "board_invitation": lambda locale: invitation_mail(
        BAND, locale, board=True, valid_until=WRITTEN_ON
    ),
    "cover_month_left": _reminder(ReminderKind.MONTH_LEFT),
    "cover_week_left": _reminder(ReminderKind.WEEK_LEFT),
    "cover_read_only": _reminder(ReminderKind.READ_ONLY),
    "subscribed": _notice(NoticeKind.SUBSCRIBED),
    "means_changed": _notice(NoticeKind.MEANS_CHANGED, method=MandateMethod.CARD),
    "next_payment": _notice(NoticeKind.NEXT_PAYMENT, amount_cents=1200),
    "renewal": _notice(NoticeKind.RENEWAL, rhythm=Rhythm.YEARLY, amount_cents=10000),
    "payment_failed": _notice(NoticeKind.PAYMENT_FAILED),
    "cancelled": _notice(NoticeKind.CANCELLED, amount_cents=None),
    "refunded": _notice(NoticeKind.CANCELLED, due_on=WRITTEN_ON),
    "new_price": _notice(NoticeKind.NEW_PRICE, amount_cents=1200),
    "new_price_below_choice": _notice(
        NoticeKind.NEW_PRICE, amount_cents=1200, chosen_cents=1500
    ),
    "new_amount": _notice(NoticeKind.NEW_AMOUNT, amount_cents=1500),
    "invoice": lambda locale: invoice_mail(BAND, SLUG, locale),
    "invoice_year": lambda locale: invoice_mail(BAND, SLUG, locale, subscribed=False),
    "band_export": lambda locale: export_ready_mail(BAND, SLUG, DUE_ON, locale),
}
"""Each mail, by name, built in a language."""
