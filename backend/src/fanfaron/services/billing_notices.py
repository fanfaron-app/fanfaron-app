"""The billing e-mails to the board: a subscription confirmed, a payment to
come, a renewal, a failed payment, a cancellation, a new price, a new amount
chosen.

A notice is written in the same transaction as the change it tells of, then
sent right after the commit, or after the response during a request. The daily job sends again a notice that no mail
server took. A notice is written once: a webhook that comes twice, or a job
that runs twice, sends nothing more.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.formatting import Amount, Day
from fanfaron.i18n import Bound, Msg, Param
from fanfaron.models import (
    BillingNotice,
    EndReason,
    Fanfare,
    Mandate,
    MandateMethod,
    Musician,
    NoticeKind,
    Rhythm,
    Subscription,
    User,
)
from fanfaron.services import billing_amounts, follow_ups
from fanfaron.services.email import Mail, localize_texts, render_html, send_email
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.roster import board_clauses
from fanfaron.services.sms import send_sms
from fanfaron.team_time import PARIS

logger = logging.getLogger(__name__)

_WRITTEN = "billing_notices"
"""Where a session keeps the notices it wrote, for `follow` to send them."""


@dataclass(frozen=True)
class Notice:
    """What a billing e-mail says, read once from the database."""

    kind: NoticeKind
    band: str
    slug: str | None
    rhythm: Rhythm
    due_on: date | None
    amount_cents: int | None
    written_on: date
    """The day the notice was written, in France."""
    method: MandateMethod | None = None
    last4: str | None = None
    reference: str | None = None
    """The mandate's reference, for a direct debit."""
    band_deleted: bool = False
    """A cancellation because the board asked for the band to be deleted."""
    chosen_cents: int | None = None
    """For a new price, the amount the board chose for each period, if any."""


_SUBJECT = {
    NoticeKind.SUBSCRIBED: Msg("The subscription of {band} is confirmed"),
    NoticeKind.MEANS_CHANGED: Msg("New way to pay for {band}"),
    NoticeKind.NEXT_PAYMENT: Msg("Next payment for {band}: {amount} on {date}"),
    NoticeKind.RENEWAL: Msg("The subscription of {band} renews on {date}"),
    NoticeKind.PAYMENT_FAILED: Msg("The payment for {band} failed"),
    NoticeKind.CANCELLED: Msg("The subscription of {band} is cancelled"),
    NoticeKind.NEW_PRICE: Msg("New price for the subscription of {band}"),
    NoticeKind.NEW_AMOUNT: Msg("New amount for the subscription of {band}"),
}
# The title of an e-mail is its subject: the first paragraph only adds to it,
# and mail clients show it after the subject in the inbox.
_INTRO = {
    NoticeKind.SUBSCRIBED: Msg("Thank you. Here is the next payment."),
    NoticeKind.MEANS_CHANGED: Msg(
        "The dates and the amount stay the same. Here is the next payment."
    ),
    NoticeKind.NEXT_PAYMENT: Msg("Here are its details, a week ahead."),
    NoticeKind.RENEWAL: Msg(
        "It renews for one more year, unless you cancel it before."
    ),
    NoticeKind.PAYMENT_FAILED: Msg("The payment of {amount} did not go through."),
    NoticeKind.CANCELLED: Msg("Nothing more will be charged."),
    NoticeKind.NEW_PRICE: Msg(
        "From the payment of {date}, the subscription costs {price}."
    ),
    NoticeKind.NEW_AMOUNT: Msg("From the payment of {date}, {band} pays {price}."),
}
_SAME_DAY = {
    Rhythm.MONTHLY: Msg("The next payments come on the same day each month."),
    Rhythm.YEARLY: Msg("The next payments come on the same day each year."),
}
_ANY_CHANGE = Msg(
    "Any change of date or amount is told at least 7 days before the payment. "
    "You can cancel at any time in the subscription settings."
)
_CANCEL_BEFORE = Msg(
    "To stop it, cancel the subscription before that day: nothing more is "
    "charged, and {band} becomes read-only on {date}."
)
_LAST_DAY = Msg("Last day to stop the renewal: {date}")
_RENEWAL_CANCEL = Msg(
    "Cancelling takes a few clicks in the subscription settings: nothing more "
    "is charged, and {band} becomes read-only on {date}."
)
_PAY_BEFORE = Msg(
    "Pay the amount due before {date}, by card or another way, in the "
    "subscription settings. Otherwise {band} becomes read-only on that day."
)
_OPEN_UNTIL = Msg(
    "{band} stays open, and becomes read-only on {date}. You can subscribe "
    "again at any time."
)
_BEING_DELETED = Msg(
    "The board asked for {band} to be deleted: its subscription is cancelled, "
    "and nothing more will be charged."
)
_READ_ONLY_NOW = Msg(
    "{band} is read-only from today. You can subscribe again at any time."
)
_REFUNDED = Msg(
    "It was cancelled within 14 days after its first payment: the {amount} "
    "paid are refunded, the way they were paid."
)
_CHANGE_AMOUNT = Msg(
    "You can change it, or go back to the price, at any time in the "
    "subscription settings."
)
_KEEPS_CHOICE = Msg("You chose to pay {total}: that does not change.")
_PRICE_ABOVE_CHOICE = Msg(
    "It is more than the {total} you chose to pay: you will pay the new price."
)
_REFUSE_PRICE = Msg(
    "If you do not agree, cancel the subscription before {date}: {band} stays "
    "open to the end of the period paid, and nothing more is charged."
)
_FACT = {
    "next": Msg("Next payment"),
    "date": Msg("Date"),
    "amount": Msg("Amount"),
    "rhythm": Msg("Rhythm"),
    "method": Msg("Way to pay"),
    "reference": Msg("Mandate reference"),
}
# TRANSLATORS: a line of the table, in the text version of an e-mail.
_FACT_LINE = Msg("{label}: {value}")
_RHYTHM = {Rhythm.MONTHLY: Msg("Monthly"), Rhythm.YEARLY: Msg("Yearly")}
_PER_PERIOD = {
    Rhythm.MONTHLY: Msg("{amount} a month"),
    Rhythm.YEARLY: Msg("{amount} a year"),
}
_CARD = Msg("Card ending in {digits}")
_DIRECT_DEBIT = Msg("SEPA direct debit, account ending in {digits}")
# The same texts as the cover reminders, already translated.
_TEXT = {
    "greeting": Msg("Hello,"),
    "button": Msg("Manage the subscription of {band}"),
    "action": Msg("To manage the subscription: {url}"),
    "link": Msg("Or open this link:"),
    "footer": Msg("You get this email because you sit on the board of {band} on"),
}
# TRANSLATORS: a text message, in the GSM 7-bit alphabet where possible.
_SMS_FAILED = Msg(
    "Fanfaron: the payment for {band} failed. Pay it before {date}, or the "
    "band becomes read-only: {url}"
)


async def record(
    session: AsyncSession,
    subscription: Subscription,
    kind: NoticeKind,
    about: str,
    *,
    due_on: date | None = None,
    amount_cents: int | None = None,
) -> None:
    """Write a notice, to send once the change is committed. A notice already
    written for the same thing is left as it is.

    The caller holds the subscription's lock, so two writers never race.
    """
    existing = await session.execute(
        select(BillingNotice.id).where(
            BillingNotice.subscription_id == subscription.id,
            BillingNotice.kind == kind,
            BillingNotice.about == about,
        )
    )
    if existing.first() is not None:
        return

    notice = BillingNotice(
        subscription_id=subscription.id,
        kind=kind,
        about=about,
        due_on=due_on,
        amount_cents=amount_cents,
    )
    session.add(notice)
    await session.flush()
    session.info.setdefault(_WRITTEN, []).append(notice.id)


async def told_lately(
    session: AsyncSession,
    subscription: Subscription,
    due_on: date,
    amount_cents: int,
    since: datetime,
) -> bool:
    """Whether the board was told of this payment since then: a confirmation
    written a few days before the payment is its notice."""
    result = await session.execute(
        select(BillingNotice.id).where(
            BillingNotice.subscription_id == subscription.id,
            BillingNotice.due_on == due_on,
            BillingNotice.amount_cents == amount_cents,
            col(BillingNotice.kind).in_(
                (
                    NoticeKind.SUBSCRIBED,
                    NoticeKind.MEANS_CHANGED,
                    NoticeKind.NEXT_PAYMENT,
                    NoticeKind.NEW_AMOUNT,
                )
            ),
            col(BillingNotice.created_at) >= since,
        )
    )
    return result.first() is not None


def subscription_url(slug: str | None) -> str:
    """Where the board manages the band's subscription. The app's home for a
    band deleted since.

    The link opens in the browser, where the board can pay. The Android app
    opens the links under /fanfare/, and it says nothing of payment.
    """
    if slug is None:
        return settings.app_url

    return f"{settings.app_url}/billing/manage/{slug}"


def _method(notice: Notice) -> Bound | None:
    """The way to pay, as the e-mail names it."""
    if notice.method is MandateMethod.CARD:
        return _CARD.bind(digits=notice.last4 or "····")

    if notice.method is MandateMethod.DIRECT_DEBIT:
        return _DIRECT_DEBIT.bind(digits=notice.last4 or "····")

    return None


def _facts(notice: Notice, locale: str) -> list[tuple[str, str]]:
    """The table of the e-mail: what is paid, when, and how."""
    if notice.due_on is None or notice.amount_cents is None:
        return []

    day = Day(notice.due_on, weekday=False, year=True).render(locale)
    amount = Amount(notice.amount_cents).render(locale)
    # The first paragraph already says all of it.
    if notice.kind in _WITHOUT_TABLE:
        return []

    first = "next" if notice.kind in _CONFIRMATIONS else "date"
    facts = [
        (_FACT[first].render(locale), day),
        (_FACT["amount"].render(locale), amount),
    ]
    if notice.kind is NoticeKind.SUBSCRIBED:
        facts.append(
            (_FACT["rhythm"].render(locale), _RHYTHM[notice.rhythm].render(locale))
        )

    method = _method(notice)
    if method is not None:
        facts.append((_FACT["method"].render(locale), method.render(locale)))

    if notice.method is MandateMethod.DIRECT_DEBIT and notice.reference:
        facts.append((_FACT["reference"].render(locale), notice.reference))

    return facts


_CONFIRMATIONS = (NoticeKind.SUBSCRIBED, NoticeKind.MEANS_CHANGED)
_WITHOUT_TABLE = (NoticeKind.NEW_PRICE, NoticeKind.PAYMENT_FAILED, NoticeKind.CANCELLED)


def _paragraphs(
    notice: Notice, locale: str, values: dict[str, Param]
) -> tuple[list[str], str | None, list[str]]:
    """What the e-mail says before its table, in its box, and after them."""
    intro = [_INTRO[notice.kind].render(locale, **values)]
    kind = notice.kind
    if kind in _CONFIRMATIONS:
        return (
            intro,
            None,
            [
                _SAME_DAY[notice.rhythm].render(locale),
                _ANY_CHANGE.render(locale),
            ],
        )

    if kind is NoticeKind.NEXT_PAYMENT:
        return intro, None, [_CANCEL_BEFORE.render(locale, **values)]

    if kind is NoticeKind.NEW_AMOUNT:
        return intro, None, [_CHANGE_AMOUNT.render(locale)]

    if kind is NoticeKind.RENEWAL:
        assert notice.due_on is not None  # a renewal has its day
        last = Day(notice.due_on - timedelta(days=1), weekday=False, year=True)
        return (
            intro,
            _LAST_DAY.render(locale, date=last),
            [_RENEWAL_CANCEL.render(locale, **values)],
        )

    if kind is NoticeKind.PAYMENT_FAILED:
        return intro + [_PAY_BEFORE.render(locale, **values)], None, []

    if kind is NoticeKind.CANCELLED:
        if notice.band_deleted:
            return [_BEING_DELETED.render(locale, **values)], None, []

        if notice.amount_cents:
            return (
                intro
                + [
                    _REFUNDED.render(locale, **values),
                    _READ_ONLY_NOW.render(locale, **values),
                ],
                None,
                [],
            )

        assert notice.due_on is not None  # a cancellation has its end
        ending = _READ_ONLY_NOW if notice.due_on <= notice.written_on else _OPEN_UNTIL
        return intro + [ending.render(locale, **values)], None, []

    if notice.chosen_cents is not None:
        assert notice.amount_cents is not None  # a new price has its amount
        total = _PER_PERIOD[notice.rhythm].bind(amount=Amount(notice.chosen_cents))
        choice = (
            _KEEPS_CHOICE
            if notice.chosen_cents >= notice.amount_cents
            else _PRICE_ABOVE_CHOICE
        )
        intro.append(choice.render(locale, total=total))

    return intro, None, [_REFUSE_PRICE.render(locale, **values)]


def notice_mail(notice: Notice, locale: str) -> Mail:
    """The e-mail of a notice, in the reader's language."""
    url = subscription_url(notice.slug)
    values: dict[str, Param] = {"band": notice.band, "url": url}
    if notice.due_on is not None:
        values["date"] = Day(notice.due_on, weekday=False, year=True)

    if notice.amount_cents is not None:
        values["amount"] = Amount(notice.amount_cents)
        values["price"] = _PER_PERIOD[notice.rhythm].bind(amount=values["amount"])

    subject = _SUBJECT[notice.kind].render(locale, **values)
    text = localize_texts(_TEXT, locale, **values)
    text["title"] = subject
    before, box, after = _paragraphs(notice, locale, values)
    facts = _facts(notice, locale)
    lines = [text["greeting"], subject, *before]
    if facts:
        lines.append(
            "\n".join(
                _FACT_LINE.render(locale, label=label, value=value)
                for label, value in facts
            )
        )

    if box:
        lines.append(box)

    lines += [*after, text["action"]]
    html = render_html(
        "billing_notice.html",
        locale=locale,
        subject=subject,
        preheader=before[0],
        text=text,
        paragraphs=before,
        facts=facts,
        box=box,
        after=after,
        url=url,
    )
    return Mail(subject, "\n\n".join(lines) + "\n", html)


async def _recipients(session: AsyncSession, subscription: Subscription) -> list[User]:
    """The band's board and the person who pays, each once."""
    users: dict[UUID, User] = {}
    if subscription.fanfare_id is not None:
        result = await session.execute(
            select(User)
            .join(Musician, col(Musician.user_id) == User.id)
            .where(Musician.fanfare_id == subscription.fanfare_id, *board_clauses())
        )
        users = {user.id: user for user in result.scalars()}

    if (
        subscription.payer_user_id is not None
        and subscription.payer_user_id not in users
    ):
        payer = await session.get(User, subscription.payer_user_id)
        # The key is set to NULL when the account row goes.
        assert payer is not None
        users[payer.id] = payer

    return list(users.values())


async def _notice(
    session: AsyncSession, row: BillingNotice
) -> tuple[Notice, Subscription]:
    """What the row's e-mail says, with its subscription."""
    subscription = await session.get(Subscription, row.subscription_id)
    assert subscription is not None  # the row goes with it
    fanfare = (
        await session.get(Fanfare, subscription.fanfare_id)
        if subscription.fanfare_id
        else None
    )
    mandate = (
        await session.get(Mandate, subscription.mandate_id)
        if subscription.mandate_id
        else None
    )
    chosen = None
    if row.kind is NoticeKind.NEW_PRICE and row.due_on is not None:
        choice = await billing_amounts.choice_on(session, subscription.id, row.due_on)
        chosen = choice.total_cents if choice is not None else None

    last4 = None
    if mandate is not None:
        last4 = (
            mandate.card_last4
            if mandate.method is MandateMethod.CARD
            else mandate.iban_last4
        )

    notice = Notice(
        kind=row.kind,
        band=fanfare.name if fanfare is not None else subscription.band_name,
        slug=fanfare.slug if fanfare is not None else None,
        rhythm=subscription.rhythm,
        due_on=row.due_on,
        amount_cents=row.amount_cents,
        written_on=row.created_at.astimezone(PARIS).date(),
        method=mandate.method if mandate is not None else None,
        last4=last4,
        reference=mandate.reference if mandate is not None else None,
        band_deleted=row.kind is NoticeKind.CANCELLED
        and subscription.end_reason is EndReason.BAND_DELETED,
        chosen_cents=chosen,
    )
    return notice, subscription


async def _send(session: AsyncSession, row: BillingNotice) -> bool:
    """Send one notice to each recipient it has not reached yet. True when
    none failed."""
    notice, subscription = await _notice(session, row)
    reached = list(row.reached)
    failed = False
    redis: Redis | None = None
    try:
        for user in await _recipients(session, subscription):
            if str(user.id) in reached:
                continue

            locale = recipient_locale(user)
            if user.email:
                mail = notice_mail(notice, locale)
                ok = await send_email(user.email, mail.subject, mail.text, mail.html)
            elif user.phone and notice.kind is NoticeKind.PAYMENT_FAILED:
                assert notice.due_on is not None  # a failure has its deadline
                redis = redis or Redis.from_url(settings.redis_url)
                message = _SMS_FAILED.render(
                    locale,
                    band=notice.band,
                    date=Day(notice.due_on, weekday=False, year=True),
                    url=subscription_url(notice.slug),
                )
                ok = await send_sms(user.phone, message, redis)
            else:
                continue

            if ok:
                reached.append(str(user.id))

            failed |= not ok
    finally:
        if redis is not None:
            await redis.aclose()

        row.reached = reached

    return not failed


async def follow(session: AsyncSession, now: datetime) -> None:
    """Send the notices the change just committed wrote, after the response
    during a request. The ones a mail server down did not send are left to the
    daily job.

    In a session of its own: the caller's session and rows stay as they are.
    """
    written = session.info.pop(_WRITTEN, [])
    if not written:
        return

    bind = session.bind

    async def send() -> None:
        """Send the notices written."""
        async with AsyncSession(bind=bind, expire_on_commit=False) as own:
            await _deliver(own, written, now)

    await follow_ups.run_or_defer(session, send)


async def deliver(session: AsyncSession, now: datetime) -> None:
    """Send the notices not sent yet. One that reached nobody is tried again
    by the next call, until the day it is about has passed."""
    result = await session.execute(
        select(BillingNotice.id).where(
            col(BillingNotice.sent_at).is_(None),
            or_(
                col(BillingNotice.due_on).is_(None),
                col(BillingNotice.due_on) >= now.astimezone(PARIS).date(),
            ),
        )
    )
    await _deliver(session, list(result.scalars().all()), now)


async def _deliver(
    session: AsyncSession, notice_ids: list[UUID], now: datetime
) -> None:
    """Send each notice. One that fails is logged, and the next ones go."""
    for notice_id in notice_ids:
        try:
            await _deliver_one(session, notice_id, now)
        except Exception:
            await session.rollback()
            logger.exception("Billing notice %s failed", notice_id)


async def _deliver_one(session: AsyncSession, notice_id: UUID, now: datetime) -> None:
    """Send one notice, unless another call is sending it or sent it."""
    locked = await session.execute(
        select(BillingNotice)
        .where(col(BillingNotice.id) == notice_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    )
    row = locked.scalars().first()
    if row is None or row.sent_at is not None:
        await session.commit()
        return

    if await _send(session, row):
        row.sent_at = now

    await session.commit()
