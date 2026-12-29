"""What a band pays: subscribing, the payments Mollie reports, cancelling,
and the daily job that charges the subscriptions.

Every payment row is committed before Mollie is called, then updated with
Mollie's answer. The daily job finds a row whose answer was lost. The webhook,
the daily job and the board may change the same subscription at once: each
change starts by locking its row.

The app charges the subscriptions itself, with the mandate a first payment or
a signed SEPA mandate gave. Mollie's own subscriptions are not used.
"""

import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.backoffice_text import BackofficeError, backoffice_text
from fanfaron.config import settings
from fanfaron.models import (
    BandCover,
    BillingProfile,
    CoverSource,
    CustomerKind,
    EndReason,
    Fanfare,
    Mandate,
    MandateMethod,
    MandateStatus,
    NoticeKind,
    Payment,
    PaymentKind,
    PaymentMethod,
    PaymentStatus,
    Price,
    Rhythm,
    Subscription,
    SubscriptionAmount,
    SubscriptionStatus,
    TermsAcceptance,
    User,
)
from fanfaron.services import billing_amounts, billing_notices, invoicing, mollie
from fanfaron.services.cover import (
    Cover,
    CoverState,
    active_covers,
    add_months,
    anchored_due,
    band_cover,
    cover_from,
    day_start,
    launched,
)
from fanfaron.services.mollie import MollieError, MolliePayment, Sequence
from fanfaron.team_time import PARIS

logger = logging.getLogger(__name__)

SALES_TERMS_VERSION = "2026-12-19"
"""The date of the sales terms on /sales-terms."""
MANDATE_TEXT_VERSION = "2026-12-08"
"""The version of the SEPA mandate text the form shows."""

GRACE = timedelta(days=14)
"""The time a band has to pay after a failed payment."""
WITHDRAWAL = timedelta(days=14)
"""Cancelling within this time after the first payment refunds it."""
LOST_ANSWER = timedelta(minutes=10)
"""A payment row still waiting for Mollie after this time lost its answer."""
UNHEARD = timedelta(days=2)
"""A payment on its way for this long is read again from Mollie, every day:
its webhook may be lost. Mollie stops calling after 26 hours."""
ABANDONED_AFTER = timedelta(hours=24)
"""A subscription still waiting for its card after this time is dropped."""
NOTICE_BEFORE = timedelta(days=7)
"""A payment the board does not expect is told this long before it."""
RENEWAL_NOTICE = timedelta(days=45)
"""A yearly renewal is told this long before it, between the three months and
the one month of L. 215-1."""
LONG_GAP = timedelta(days=183)
"""A payment this long after the previous one is told again, as the card
networks ask."""
PRICE_NOTICE = timedelta(days=30)
"""A new price applies only to periods that start this long after the
subscribers were told."""
AMOUNT_CAP = {Rhythm.MONTHLY: 10_000, Rhythm.YEARLY: 120_000}
"""The most a band may choose to pay for one period, in cents."""

_MONTHS = {Rhythm.MONTHLY: 1, Rhythm.YEARLY: 12}
_FINAL = (
    PaymentStatus.PAID,
    PaymentStatus.FAILED,
    PaymentStatus.CANCELED,
    PaymentStatus.EXPIRED,
)
_ON_ITS_WAY = (
    PaymentStatus.CREATING,
    PaymentStatus.OPEN,
    PaymentStatus.PENDING,
    PaymentStatus.AUTHORIZED,
)


class Refusal(StrEnum):
    """Why the app refuses a billing request."""

    DEMO_BAND = "demo_band"
    NOT_LAUNCHED = "not_launched"
    ALREADY_COVERED = "already_covered"
    """The band has cover with no end: a subscription, or a gift."""
    ALREADY_SUBSCRIBED = "already_subscribed"
    NOT_SUBSCRIBED = "not_subscribed"
    NOTHING_DUE = "nothing_due"
    BAND_BEING_DELETED = "band_being_deleted"
    """The board asked for the band to be deleted."""
    INVALID_IBAN = "invalid_iban"
    PAYMENT_REFUSED = "payment_refused"
    """Mollie refused the payment or the mandate."""
    PAYMENT_UNAVAILABLE = "payment_unavailable"
    """Mollie did not answer."""
    NO_ACCOUNT_TO_REUSE = "no_account_to_reuse"
    """The band has no direct debit mandate left to sign another one on the
    same account."""
    IMMEDIATE_START_REQUIRED = "immediate_start_required"
    """A consumer did not ask for the paid cover to start within the 14
    days of withdrawal (Code de la consommation, L. 221-25)."""
    EMAIL_REQUIRED = "email_required"
    """The person who pays has no e-mail address: Mollie sends the invoices
    there."""
    AMOUNT_TOO_LOW = "amount_too_low"
    """An amount chosen below the price."""
    AMOUNT_TOO_HIGH = "amount_too_high"
    """An amount chosen above the cap."""


class BillingError(Exception):
    """A billing request the app cannot carry out."""

    def __init__(self, refusal: Refusal, detail: str) -> None:
        """Keep the reason, and the English text for the logs."""
        super().__init__(detail)
        self.refusal = refusal
        self.detail = detail


@dataclass(frozen=True)
class Invoicee:
    """The name and address on the band's invoices."""

    customer_kind: CustomerKind
    name: str
    street: str
    postal_code: str
    city: str
    country: str
    organization_number: str | None = None
    given_name: str | None = None
    family_name: str | None = None
    """The person who pays, for a band invoiced as a person."""


@dataclass(frozen=True)
class Consent:
    """What the board member accepted with the sales terms."""

    ip: str
    immediate_start: bool = False
    """A consumer asked for the paid cover to start within the withdrawal
    period."""


@dataclass(frozen=True)
class Plan:
    """What the board sees before it subscribes."""

    rhythm: Rhythm
    amount_cents: int
    first_due_on: date
    due_now: bool
    """A read-only band pays its first period at once."""
    starts_at: datetime
    """When the paid cover starts: the end of the cover the band has, or now."""
    next_amount_cents: int | None = None
    """A new price already announced, which the subscription will follow."""
    next_price_on: date | None = None
    """The first day a period can start at the new price."""


async def _get[T](
    session: AsyncSession, model: type[T], row_id: UUID | None
) -> T | None:
    """The row with that id, or None when there is no id."""
    if row_id is None:
        return None

    return await session.get(model, row_id)


def paris_today(now: datetime) -> date:
    """The day in France."""
    return now.astimezone(PARIS).date()


def webhook_url() -> str:
    """Where Mollie reports a change to a payment."""
    return f"{settings.app_url}/api/billing/webhook"


async def _prices(session: AsyncSession, rhythm: Rhythm) -> list[Price]:
    """The prices of the rhythm, newest first. Refused when there are none."""
    result = await session.execute(
        select(Price)
        .where(Price.rhythm == rhythm)
        .order_by(col(Price.effective_on).desc())
    )
    prices = list(result.scalars().all())
    if not prices:
        raise BillingError(Refusal.NOT_LAUNCHED, "No price is set.")

    return prices


def _applies_from(price: Price) -> date | None:
    """The first day a period can start at the price: once in effect, and 30
    days after the subscribers were told. None while they were not."""
    if price.announced_at is None:
        return None

    return max(price.effective_on, paris_today(price.announced_at) + PRICE_NOTICE)


def _price_row(prices: list[Price], day: date) -> Price:
    """The price row of a period that starts on `day`. The first price of the
    rhythm needs no announcement."""
    for price in prices[:-1]:
        start = _applies_from(price)
        if start is not None and start <= day:
            return price

    return prices[-1]


def _price_on(prices: list[Price], day: date) -> int:
    """The price of a period that starts on `day`."""
    return _price_row(prices, day).amount_cents


def _next_price(prices: list[Price], day: date) -> tuple[int, date] | None:
    """The first price after the one of `day` that a period will be charged,
    and the first day a period can start at it."""
    current = _price_on(prices, day)
    starts = sorted(
        {
            start
            for price in prices[:-1]
            if (start := _applies_from(price)) is not None and start > day
        }
    )
    for start in starts:
        amount = _price_on(prices, start)
        if amount != current:
            return amount, start

    return None


class PriceError(BackofficeError):
    """The team asked for a price change that cannot be made. The text says
    why."""


class PriceState(StrEnum):
    """Where a price stands today."""

    PAST = "past"
    CURRENT = "current"
    """The price of a period that starts today."""
    ANNOUNCED = "announced"
    """Told to the subscribers, for later."""
    WAITING = "waiting"
    """Not told to the subscribers yet: it applies to nobody."""


@dataclass(frozen=True)
class PriceRow:
    """A price, and where it stands today."""

    price: Price
    state: PriceState
    applies_from: date | None
    """The first day a period can start at it. None while not announced."""
    removable: bool


async def price_list(
    session: AsyncSession, now: datetime
) -> dict[Rhythm, list[PriceRow]]:
    """Every price of each rhythm, newest first, for the backoffice."""
    today = paris_today(now)
    billed = await _anything_billed(session)
    rows: dict[Rhythm, list[PriceRow]] = {}
    for rhythm in Rhythm:
        try:
            prices = await _prices(session, rhythm)
        except BillingError:
            rows[rhythm] = []
            continue

        current = _price_row(prices, today)
        rows[rhythm] = [
            _price_entry(
                price, current, today, oldest=price is prices[-1], billed=billed
            )
            for price in prices
        ]

    return rows


def _price_entry(
    price: Price, current: Price, today: date, *, oldest: bool, billed: bool
) -> PriceRow:
    """Where a price stands today, and whether the team may remove it."""
    applies_from = None if oldest else _applies_from(price)
    if price is current:
        state = PriceState.CURRENT
    elif (
        price.effective_on < current.effective_on
        or oldest
        or (applies_from is not None and applies_from <= today)
    ):
        # A row older than the price in effect never applies again.
        state = PriceState.PAST
    elif applies_from is not None:
        state = PriceState.ANNOUNCED
    else:
        state = PriceState.WAITING

    removable = price.announced_at is None and not (oldest and billed)
    return PriceRow(price, state, applies_from, removable)


async def _anything_billed(session: AsyncSession) -> bool:
    """Whether a band ever subscribed or paid."""
    subscription = await session.execute(select(Subscription.id).limit(1))
    payment = await session.execute(select(Payment.id).limit(1))
    return subscription.first() is not None or payment.first() is not None


async def schedule_price(
    session: AsyncSession,
    rhythm: Rhythm,
    amount_cents: int,
    effective_on: date,
    now: datetime,
) -> Price:
    """Add a price. A new price takes effect 30 days from today at the
    earliest, and applies once announced. The first price of a rhythm is free
    of both. The caller commits."""
    if amount_cents <= 0:
        raise PriceError(backoffice_text("The price must be above 0."))

    result = await session.execute(select(Price).where(Price.rhythm == rhythm))
    existing = list(result.scalars().all())
    if existing and effective_on < paris_today(now) + PRICE_NOTICE:
        raise PriceError(
            backoffice_text(
                "A new price takes effect %(days)s days from today at the earliest."
            ),
            days=str(PRICE_NOTICE.days),
        )

    # The earliest row is the one that applies without notice: a new price
    # dated before it would take its place at once.
    if existing and effective_on <= min(price.effective_on for price in existing):
        raise PriceError(
            backoffice_text("A new price starts after the first price of its rhythm.")
        )

    if any(price.effective_on == effective_on for price in existing):
        raise PriceError(backoffice_text("A price already starts on that day."))

    price = Price(rhythm=rhythm, amount_cents=amount_cents, effective_on=effective_on)
    session.add(price)
    await session.flush()
    return price


async def remove_price(session: AsyncSession, price_id: UUID, now: datetime) -> None:
    """Remove a price nobody was told of. The first price of a rhythm stays
    once a band subscribed or paid. The caller commits."""
    rows = await price_list(session, now)
    for row in (row for entries in rows.values() for row in entries):
        if row.price.id != price_id:
            continue

        if not row.removable:
            raise PriceError(
                backoffice_text("This price stays: bands were told of it, or paid it.")
            )

        await session.delete(row.price)
        return

    raise PriceError(backoffice_text("This price is not there."))


async def announce_price(session: AsyncSession, price_id: UUID, now: datetime) -> int:
    """Tell every subscription of its rhythm of a new price. It applies to the
    periods that start 30 days from now at the earliest. Returns how many
    subscriptions were told. The caller commits, then sends the notices."""
    rows = await price_list(session, now)
    row = next(
        (
            row
            for entries in rows.values()
            for row in entries
            if row.price.id == price_id
        ),
        None,
    )
    if row is None:
        raise PriceError(backoffice_text("This price is not there."))

    if row.state is not PriceState.WAITING:
        raise PriceError(
            backoffice_text(
                "Only a price waiting for its announcement can be announced."
            )
        )

    price = row.price
    price.announced_at = now
    result = await session.execute(
        select(Subscription.id).where(
            Subscription.rhythm == price.rhythm,
            col(Subscription.status).in_(
                (SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE)
            ),
            col(Subscription.fanfare_id).is_not(None),
            col(Subscription.cancelled_at).is_(None),
        )
    )
    subscription_ids = list(result.scalars().all())
    for subscription_id in subscription_ids:
        subscription = await _lock(session, subscription_id)
        assert subscription is not None  # it was there a moment ago
        await _tell_new_price(session, subscription, price)

    return len(subscription_ids)


async def monthly_price(session: AsyncSession, now: datetime) -> int | None:
    """The monthly price of a period that starts today, None while none is
    set."""
    try:
        return await _price(session, Rhythm.MONTHLY, paris_today(now))
    except BillingError:
        return None


async def listed_price(
    session: AsyncSession, rhythm: Rhythm, now: datetime
) -> int | None:
    """The price on the pricing page: that of a period that starts today. Before
    the launch, that of a period that starts on the launch day. None while the
    rhythm has no price, or while no launch is set: nobody pays then."""
    launch = settings.billing_launch_date
    if launch is None:
        return None

    day = paris_today(now) if launched(now) else launch
    try:
        return await _price(session, rhythm, day)
    except BillingError:
        return None


async def _price(session: AsyncSession, rhythm: Rhythm, day: date) -> int:
    """The price of a period that starts on `day`, in cents."""
    return _price_on(await _prices(session, rhythm), day)


@dataclass(frozen=True)
class Due:
    """What a period of a subscription pays."""

    amount_cents: int
    support_cents: int
    """The part above the price."""


async def _due(session: AsyncSession, subscription: Subscription, day: date) -> Due:
    """What the period of the subscription that starts on `day` pays: the
    amount the board chose, and at least the price."""
    price = await _price(session, subscription.rhythm, day)
    choice = await billing_amounts.choice_on(session, subscription.id, day)
    amount = billing_amounts.amount_of(price, choice)
    return Due(amount, amount - price)


def _chosen_total(
    total_cents: int | None, price_cents: int, rhythm: Rhythm
) -> int | None:
    """The amount chosen, None for the price itself. Refuse one below the
    price, or above the cap."""
    if total_cents is None or total_cents == price_cents:
        return None

    if total_cents < price_cents:
        raise BillingError(
            Refusal.AMOUNT_TOO_LOW, "The amount cannot be less than the price."
        )

    if total_cents > AMOUNT_CAP[rhythm]:
        raise BillingError(Refusal.AMOUNT_TOO_HIGH, "The amount is above the cap.")

    return total_cents


def _period_end(subscription: Subscription, start: date) -> date:
    """The day after the period that starts on `start`."""
    return anchored_due(start, subscription.anchor_day, _MONTHS[subscription.rhythm])


def _description(band_name: str) -> str:
    """The text on the bank statement."""
    return f"Fanfaron · {band_name}"


def _require_immediate_start(
    invoicee: Invoicee, consent: Consent, starts_at: datetime, now: datetime
) -> None:
    """Refuse to start the paid cover of a consumer within the 14 days of
    withdrawal, unless they asked for it (Code de la consommation,
    L. 221-25)."""
    if (
        invoicee.customer_kind is not CustomerKind.PERSON
        or consent.immediate_start
        or starts_at - now >= WITHDRAWAL
    ):
        return

    raise BillingError(
        Refusal.IMMEDIATE_START_REQUIRED,
        "A consumer must ask for the paid cover to start now.",
    )


def _refuse_if_being_deleted(fanfare: Fanfare) -> None:
    """Take no payment for a band about to be deleted. The board cancels the
    deletion first."""
    if fanfare.deletion_requested_at is not None:
        raise BillingError(
            Refusal.BAND_BEING_DELETED, "The band is about to be deleted."
        )


async def quote(
    session: AsyncSession, fanfare: Fanfare, rhythm: Rhythm, now: datetime
) -> Plan:
    """What the band would pay, and from when. The paid cover starts when the
    cover the band has ends: a read-only band pays at once."""
    if fanfare.is_demo:
        raise BillingError(Refusal.DEMO_BAND, "A demo band is never billed.")

    if not launched(now):
        raise BillingError(Refusal.NOT_LAUNCHED, "Billing is not launched yet.")

    _refuse_if_being_deleted(fanfare)
    cover = await band_cover(session, fanfare, now)
    if cover.state is CoverState.READ_ONLY:
        starts_at = now
    elif cover.until is None:
        raise BillingError(Refusal.ALREADY_COVERED, "The band has cover with no end.")
    else:
        starts_at = cover.until

    prices = await _prices(session, rhythm)
    first_due_on = paris_today(starts_at)
    upcoming = _next_price(prices, first_due_on)
    return Plan(
        rhythm,
        _price_on(prices, first_due_on),
        first_due_on,
        cover.state is CoverState.READ_ONLY,
        starts_at,
        next_amount_cents=upcoming[0] if upcoming else None,
        next_price_on=upcoming[1] if upcoming else None,
    )


async def _lock(
    session: AsyncSession, subscription_id: UUID | None
) -> Subscription | None:
    """The subscription, locked until the transaction ends."""
    if subscription_id is None:
        return None

    result = await session.execute(
        select(Subscription)
        .where(Subscription.id == subscription_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    return result.scalars().first()


async def open_subscription(
    session: AsyncSession, fanfare_id: UUID
) -> Subscription | None:
    """The band's subscription that has not ended, if any."""
    result = await session.execute(
        select(Subscription.id).where(
            Subscription.fanfare_id == fanfare_id,
            Subscription.status != SubscriptionStatus.ENDED,
        )
    )
    return await _lock(session, result.scalars().first())


async def _profile(
    session: AsyncSession, fanfare_id: UUID | None
) -> BillingProfile | None:
    """The band's billing profile, if any."""
    result = await session.execute(
        select(BillingProfile).where(BillingProfile.fanfare_id == fanfare_id)
    )
    return result.scalars().first()


def _require_email(user: User) -> None:
    """Refuse a person who pays without an e-mail address: Mollie sends the
    invoices there."""
    if user.email is None:
        raise BillingError(
            Refusal.EMAIL_REQUIRED, "The person who pays needs an e-mail address."
        )


async def _save_profile(
    session: AsyncSession, fanfare: Fanfare, invoicee: Invoicee, payer: User
) -> BillingProfile:
    """Write the name and address on the band's invoices, and the address
    they are sent to."""
    profile = await _profile(session, fanfare.id) or BillingProfile(
        fanfare_id=fanfare.id,
        customer_kind=invoicee.customer_kind,
        name=invoicee.name,
        street=invoicee.street,
        postal_code=invoicee.postal_code,
        city=invoicee.city,
        country=invoicee.country,
    )
    profile.customer_kind = invoicee.customer_kind
    profile.name = invoicee.name
    profile.street = invoicee.street
    profile.postal_code = invoicee.postal_code
    profile.city = invoicee.city
    profile.country = invoicee.country
    profile.organization_number = invoicee.organization_number
    profile.given_name = invoicee.given_name
    profile.family_name = invoicee.family_name
    profile.email = payer.email
    session.add(profile)
    await session.flush()
    return profile


async def _customer_id(
    session: AsyncSession, profile: BillingProfile, payer: User
) -> str:
    """The band's Mollie customer, created on its first payment."""
    if profile.mollie_customer_id is not None:
        return profile.mollie_customer_id

    try:
        profile.mollie_customer_id = await mollie.create_customer(
            name=profile.name, email=payer.email, band_id=profile.fanfare_id
        )
    except MollieError as error:
        raise _billing_error(error) from error

    await session.flush()
    return profile.mollie_customer_id


def _refused(error: MollieError) -> bool:
    """Whether Mollie read the call and said no. A 5xx or a 429 says it could
    not answer: like no answer at all, the payment may still exist."""
    return error.status is not None and error.status < 500 and error.status != 429


def _billing_error(error: MollieError) -> BillingError:
    """Mollie's refusal, or its silence, as a billing error."""
    if not _refused(error):
        return BillingError(Refusal.PAYMENT_UNAVAILABLE, error.detail)

    return BillingError(Refusal.PAYMENT_REFUSED, error.detail)


async def _lock_band(session: AsyncSession, fanfare: Fanfare) -> None:
    """Lock the band's row until the transaction ends. Two board members who
    subscribe at once then take turns, rather than both creating a
    subscription and a billing profile."""
    await session.execute(
        select(Fanfare.id).where(Fanfare.id == fanfare.id).with_for_update()
    )


async def _prepare(
    session: AsyncSession,
    fanfare: Fanfare,
    payer: User,
    rhythm: Rhythm,
    invoicee: Invoicee,
    consent: Consent,
    now: datetime,
    total_cents: int | None,
) -> tuple[Plan, Subscription, str]:
    """The plan, the subscription waiting for its means of payment, and the
    band's Mollie customer. A subscription still waiting is taken up again:
    the board may change its mind on Mollie's page. `total_cents` is the
    amount of each period the board chose, None for the price."""
    _require_email(payer)
    await _lock_band(session, fanfare)
    subscription = await open_subscription(session, fanfare.id)
    if (
        subscription is not None
        and subscription.cancelled_at is not None
        and subscription.next_due_on <= paris_today(now)
    ):
        # Its cover ended at midnight; the daily job has not ended it yet.
        await _end(session, subscription, _end_reason(subscription), now)
        await session.flush()
        subscription = None

    if (
        subscription is not None
        and subscription.status is not SubscriptionStatus.PENDING
    ):
        raise BillingError(Refusal.ALREADY_SUBSCRIBED, "The band already subscribed.")

    plan = await quote(session, fanfare, rhythm, now)
    total_cents = _chosen_total(total_cents, plan.amount_cents, rhythm)
    _require_immediate_start(invoicee, consent, plan.starts_at, now)
    profile = await _save_profile(session, fanfare, invoicee, payer)
    customer_id = await _customer_id(session, profile, payer)
    terms = TermsAcceptance(
        fanfare_id=fanfare.id,
        user_id=payer.id,
        terms_version=SALES_TERMS_VERSION,
        immediate_start=consent.immediate_start,
        ip=consent.ip,
    )
    session.add(terms)
    await session.flush()
    subscription = subscription or Subscription(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        rhythm=rhythm,
        amount_cents=plan.amount_cents,
        anchor_day=plan.first_due_on.day,
        next_due_on=plan.first_due_on,
    )
    subscription.rhythm = rhythm
    subscription.amount_cents = total_cents or plan.amount_cents
    subscription.anchor_day = plan.first_due_on.day
    subscription.next_due_on = plan.first_due_on
    subscription.payer_user_id = payer.id
    subscription.terms_acceptance_id = terms.id
    session.add(subscription)
    await session.flush()
    # Even the price: a later row overrides the choice of an earlier try.
    session.add(
        SubscriptionAmount(
            subscription_id=subscription.id,
            total_cents=total_cents,
            effective_on=plan.first_due_on,
            set_at=now,
            set_by_user_id=payer.id,
        )
    )
    await session.flush()
    return plan, subscription, customer_id


def _update(payment: Payment, remote: MolliePayment) -> None:
    """Copy what Mollie says of the payment onto its row, but its status."""
    payment.mollie_payment_id = remote.id
    payment.method = remote.method or payment.method
    payment.paid_at = remote.paid_at or payment.paid_at
    payment.failed_at = remote.failed_at or payment.failed_at
    payment.failure_reason = remote.failure_reason or payment.failure_reason


async def _send(
    session: AsyncSession,
    payment: Payment,
    now: datetime,
    *,
    sequence: Sequence,
    customer_id: str,
    mandate_id: str | None = None,
    back_url: str | None = None,
    locale: str | None = None,
) -> MolliePayment:
    """Create the payment at Mollie, its row committed first.

    Mollie's refusal marks the row failed. When Mollie does not answer, the
    row waits for the daily job to find the payment.
    """
    session.add(payment)
    await session.commit()
    try:
        remote = await mollie.create_payment(
            payment_id=payment.id,
            sequence=sequence,
            amount_cents=payment.amount_cents,
            description=_description(payment.band_name),
            customer_id=customer_id,
            webhook_url=webhook_url(),
            method=payment.method,
            mandate_id=mandate_id,
            redirect_url=back_url,
            locale=locale,
        )
    except MollieError as error:
        if _refused(error):
            payment.status = PaymentStatus.FAILED
            payment.failed_at = now
            payment.failure_reason = error.detail
            await session.commit()

        raise _billing_error(error) from error

    await _apply(session, payment, remote, now)
    await session.commit()
    await _followed(session, payment.id, now)
    return remote


async def subscribe_by_card(
    session: AsyncSession,
    fanfare: Fanfare,
    payer: User,
    rhythm: Rhythm,
    invoicee: Invoicee,
    consent: Consent,
    back_url: str,
    now: datetime,
    *,
    total_cents: int | None = None,
) -> str:
    """Start a subscription by card, and return Mollie's page to enter it.

    The page checks the card with 0 €. A read-only band pays its first period
    there instead.
    """
    plan, subscription, customer_id = await _prepare(
        session, fanfare, payer, rhythm, invoicee, consent, now, total_cents
    )
    payment = Payment(
        fanfare_id=fanfare.id,
        subscription_id=subscription.id,
        band_name=fanfare.name,
        kind=PaymentKind.VERIFICATION,
        method=PaymentMethod.CARD,
        amount_cents=0,
        initiated_by_user_id=payer.id,
    )
    if plan.due_now:
        due = await _due(session, subscription, plan.first_due_on)
        payment.kind = PaymentKind.FIRST
        payment.amount_cents = due.amount_cents
        payment.support_cents = due.support_cents
        payment.period_start = plan.first_due_on
        payment.period_end = _period_end(subscription, plan.first_due_on)

    remote = await _send(
        session,
        payment,
        now,
        sequence=Sequence.FIRST,
        customer_id=customer_id,
        back_url=back_url,
        locale=payer.locale,
    )
    assert remote.checkout_url is not None  # an open first payment has a page
    return remote.checkout_url


async def _sign_direct_debit(
    session: AsyncSession,
    fanfare_id: UUID,
    customer_id: str,
    signer: User,
    holder_name: str,
    iban: str,
    ip: str,
    now: datetime,
) -> Mandate:
    """Record at Mollie a SEPA mandate signed in the app, and keep its proof."""
    reference = f"FANFARON-{secrets.token_hex(5).upper()}"
    try:
        remote = await mollie.create_direct_debit_mandate(
            customer_id=customer_id,
            holder_name=holder_name,
            iban=iban,
            signed_on=paris_today(now),
            reference=reference,
        )
    except MollieError as error:
        if error.field == "consumerAccount":
            raise BillingError(Refusal.INVALID_IBAN, error.detail) from error

        raise _billing_error(error) from error

    mandate = Mandate(
        fanfare_id=fanfare_id,
        mollie_mandate_id=remote.id,
        mollie_customer_id=customer_id,
        method=MandateMethod.DIRECT_DEBIT,
        signed_by_user_id=signer.id,
        signed_at=now,
        ip=ip,
        reference=reference,
        holder_name=holder_name,
        iban_last4=remote.iban_last4,
        mandate_text_version=MANDATE_TEXT_VERSION,
    )
    session.add(mandate)
    await session.flush()
    return mandate


async def last_account(
    session: AsyncSession, fanfare_id: UUID, user_id: UUID, now: datetime
) -> Mandate | None:
    """The last direct debit mandate this user signed for the band, to sign
    another one on the same account: in use, or revoked less than 13 months
    ago. Only its signer may use an account again: a mandate needs the
    debtor's own consent."""
    result = await session.execute(
        select(Mandate)
        .where(
            Mandate.fanfare_id == fanfare_id,
            Mandate.signed_by_user_id == user_id,
            Mandate.method == MandateMethod.DIRECT_DEBIT,
            col(Mandate.revoked_at).is_(None)
            | (col(Mandate.revoked_at) > add_months(now, -13)),
        )
        .order_by(col(Mandate.signed_at).desc())
    )
    return result.scalars().first()


async def same_account(
    session: AsyncSession, fanfare_id: UUID, user_id: UUID, now: datetime
) -> tuple[str, str]:
    """The holder and the full IBAN of the last direct debit mandate this user
    signed for the band. Mollie keeps the IBAN: it never reaches the app."""
    mandate = await last_account(session, fanfare_id, user_id, now)
    if mandate is None:
        raise BillingError(Refusal.NO_ACCOUNT_TO_REUSE, "No account to reuse.")

    try:
        iban = await mollie.mandate_account(
            mandate.mollie_customer_id, mandate.mollie_mandate_id
        )
    except MollieError as error:
        if error.status in (404, 410):
            raise BillingError(
                Refusal.NO_ACCOUNT_TO_REUSE, "Mollie no longer has the mandate."
            ) from error

        raise _billing_error(error) from error

    if iban is None or mandate.holder_name is None:
        raise BillingError(Refusal.NO_ACCOUNT_TO_REUSE, "Mollie has no account.")

    return mandate.holder_name, iban


async def subscribe_by_direct_debit(
    session: AsyncSession,
    fanfare: Fanfare,
    payer: User,
    rhythm: Rhythm,
    invoicee: Invoicee,
    consent: Consent,
    holder_name: str,
    iban: str,
    now: datetime,
    *,
    total_cents: int | None = None,
) -> Subscription:
    """Subscribe with a SEPA mandate signed in the app. The subscription holds
    at once: a read-only band opens again, and its first debit leaves now."""
    plan, subscription, customer_id = await _prepare(
        session, fanfare, payer, rhythm, invoicee, consent, now, total_cents
    )
    mandate = await _sign_direct_debit(
        session, fanfare.id, customer_id, payer, holder_name, iban, consent.ip, now
    )
    await _activate(session, subscription, mandate, plan.starts_at)
    await session.commit()
    if plan.due_now:
        await _charge_period(session, subscription.id, now)

    await billing_notices.follow(session, now)
    return subscription


async def _activate(
    session: AsyncSession,
    subscription: Subscription,
    mandate: Mandate,
    starts_at: datetime,
) -> None:
    """Make the subscription hold, with its cover from `starts_at` on."""
    assert subscription.fanfare_id is not None  # a band subscribing exists
    subscription.status = SubscriptionStatus.ACTIVE
    subscription.mandate_id = mandate.id
    session.add(
        BandCover(
            fanfare_id=subscription.fanfare_id,
            source=CoverSource.SUBSCRIPTION,
            starts_at=starts_at,
            subscription_id=subscription.id,
        )
    )
    await session.flush()
    await _confirm(session, subscription, NoticeKind.SUBSCRIBED, "")


async def _followed(session: AsyncSession, payment_id: UUID, now: datetime) -> None:
    """What follows a payment's change once committed: the board's e-mails,
    and the payment's invoice."""
    await billing_notices.follow(session, now)
    await invoicing.follow(session, payment_id, now)


async def _confirm(
    session: AsyncSession, subscription: Subscription, kind: NoticeKind, about: str
) -> None:
    """Tell the board when the next payment comes, its amount and the way to
    pay, and of a new price already announced."""
    prices = await _prices(session, subscription.rhythm)
    day = subscription.next_due_on
    await billing_notices.record(
        session,
        subscription,
        kind,
        about,
        due_on=day,
        amount_cents=(await _due(session, subscription, day)).amount_cents,
    )
    upcoming = _next_price(prices, day)
    if upcoming is not None:
        await _tell_new_price(session, subscription, _price_row(prices, upcoming[1]))


async def _tell_new_price(
    session: AsyncSession, subscription: Subscription, price: Price
) -> None:
    """Tell the board the payment from which a new price applies."""
    start = _applies_from(price)
    assert start is not None  # only an announced price is told
    day = subscription.next_due_on
    while day < start:
        day = _period_end(subscription, day)

    await billing_notices.record(
        session,
        subscription,
        NoticeKind.NEW_PRICE,
        str(price.id),
        due_on=day,
        amount_cents=price.amount_cents,
    )


async def _tell_cancelled(
    session: AsyncSession,
    subscription: Subscription,
    now: datetime,
    refunded_cents: int | None = None,
) -> None:
    """Tell the board the subscription is cancelled, and when the band
    becomes read-only: once the period paid ends, and any other cover it
    has."""
    fanfare = await _get(session, Fanfare, subscription.fanfare_id)
    cover = await band_cover(session, fanfare, now) if fanfare is not None else None
    held = cover is not None and cover.state is not CoverState.READ_ONLY
    until = cover.until if cover is not None and held else None
    await billing_notices.record(
        session,
        subscription,
        NoticeKind.CANCELLED,
        now.isoformat(),
        due_on=paris_today(until or now),
        amount_cents=refunded_cents,
    )


async def _subscription_cover(
    session: AsyncSession, subscription: Subscription
) -> BandCover | None:
    """The cover a subscription gives."""
    result = await session.execute(
        select(BandCover)
        .where(
            BandCover.subscription_id == subscription.id,
            col(BandCover.revoked_at).is_(None),
        )
        .order_by(col(BandCover.starts_at).desc())
    )
    return result.scalars().first()


async def _cover_of(session: AsyncSession, subscription: Subscription) -> BandCover:
    """The cover of a subscription that holds, or held."""
    cover = await _subscription_cover(session, subscription)
    assert cover is not None  # an active subscription has its cover
    return cover


async def _revoke(
    session: AsyncSession, mandate_id: UUID | None, now: datetime
) -> None:
    """Stop Mollie from charging the mandate. A failure is left to the team:
    the app no longer uses the mandate anyway."""
    mandate = await _get(session, Mandate, mandate_id)
    if mandate is None or mandate.status is MandateStatus.REVOKED:
        return

    mandate.status = MandateStatus.REVOKED
    mandate.revoked_at = now
    try:
        await mollie.revoke_mandate(
            mandate.mollie_customer_id, mandate.mollie_mandate_id
        )
    except MollieError:
        logger.exception(
            "Could not revoke the Mollie mandate %s", mandate.mollie_mandate_id
        )


async def _end(
    session: AsyncSession, subscription: Subscription, reason: EndReason, now: datetime
) -> None:
    """End the subscription now. Its cover stops now, unless it stopped
    earlier, and its mandate is revoked."""
    subscription.status = SubscriptionStatus.ENDED
    subscription.ended_at = now
    subscription.end_reason = reason
    cover = await _subscription_cover(session, subscription)
    if cover is not None and (cover.ends_at is None or now < cover.ends_at):
        cover.ends_at = now

    await _revoke(session, subscription.mandate_id, now)


async def _swap_mandate(
    session: AsyncSession,
    subscription: Subscription,
    mandate: Mandate,
    payer_id: UUID | None,
    now: datetime,
) -> None:
    """Charge the subscription with a new mandate from now on. Whoever set it
    up becomes the person who pays, and gets the invoices."""
    old = subscription.mandate_id
    subscription.mandate_id = mandate.id
    subscription.payer_user_id = payer_id
    payer = await _get(session, User, payer_id)
    profile = await _profile(session, subscription.fanfare_id)
    if payer is not None and payer.email is not None and profile is not None:
        profile.email = payer.email

    if old != mandate.id:
        await _revoke(session, old, now)
        # A cancelled subscription has no next payment to tell of.
        if subscription.cancelled_at is None:
            await _confirm(
                session, subscription, NoticeKind.MEANS_CHANGED, str(mandate.id)
            )


async def _card_mandate(
    session: AsyncSession, payment: Payment, remote: MolliePayment, now: datetime
) -> Mandate | None:
    """The card mandate a first payment gave, recorded once."""
    profile = await _profile(session, payment.fanfare_id)
    if (
        remote.mandate_id is None
        or profile is None
        or profile.mollie_customer_id is None
    ):
        return None

    existing = await session.execute(
        select(Mandate).where(Mandate.mollie_mandate_id == remote.mandate_id)
    )
    mandate = existing.scalars().first()
    if mandate is not None:
        return mandate

    found = await mollie.get_mandate(profile.mollie_customer_id, remote.mandate_id)
    # The address the terms were accepted from, kept as for a SEPA mandate.
    subscription = await _get(session, Subscription, payment.subscription_id)
    terms_id = subscription.terms_acceptance_id if subscription else None
    terms = await _get(session, TermsAcceptance, terms_id)
    mandate = Mandate(
        fanfare_id=payment.fanfare_id,
        mollie_mandate_id=found.id,
        mollie_customer_id=profile.mollie_customer_id,
        method=found.method,
        signed_by_user_id=payment.initiated_by_user_id,
        signed_at=now,
        ip=terms.ip if terms is not None else "",
        card_last4=found.card_last4,
        card_expires_on=found.card_expires_on,
    )
    session.add(mandate)
    await session.flush()
    return mandate


# The reason of a refund, on the band's bank statement.
_TWICE = "Paid twice"
_ENDED = "Subscription ended"


async def _refund_extra(payment: Payment, reason: str, now: datetime) -> None:
    """Refund a payment the band did not owe: paid twice, or too late."""
    if payment.amount_cents == 0 or payment.refunded_at is not None:
        return

    assert payment.mollie_payment_id is not None  # Mollie reported it paid
    try:
        await mollie.refund_payment(
            payment.mollie_payment_id,
            amount_cents=payment.amount_cents,
            description=reason,
        )
    except MollieError:
        logger.exception("Could not refund the extra payment %s", payment.id)
        return

    payment.refunded_at = now


async def _card_paid(
    session: AsyncSession,
    payment: Payment,
    subscription: Subscription | None,
    remote: MolliePayment,
    now: datetime,
) -> None:
    """A card checked, or the first period paid, on Mollie's page."""
    if subscription is None or subscription.status is SubscriptionStatus.ENDED:
        await _refund_extra(payment, _ENDED, now)
        return

    running = subscription.status is not SubscriptionStatus.PENDING
    if running and payment.kind is PaymentKind.FIRST:
        await _refund_extra(payment, _TWICE, now)
        return

    mandate = await _card_mandate(session, payment, remote, now)
    if mandate is None:
        logger.error("Payment %s was paid without giving a mandate", payment.id)
        return

    if running:
        current = await _get(session, Mandate, subscription.mandate_id)
        if current is None or current.created_at <= payment.created_at:
            await _swap_mandate(
                session, subscription, mandate, payment.initiated_by_user_id, now
            )

        return

    if payment.kind is PaymentKind.FIRST:
        assert payment.period_end is not None  # a first payment pays a period
        subscription.next_due_on = payment.period_end
        await _activate(session, subscription, mandate, now)
        return

    assert subscription.fanfare_id is not None  # a pending subscription has a band
    fanfare = await session.get(Fanfare, subscription.fanfare_id)
    assert fanfare is not None
    cover = await band_cover(session, fanfare, now)
    starts_at = (
        now
        if cover.state is CoverState.READ_ONLY or cover.until is None
        else cover.until
    )
    subscription.next_due_on = paris_today(starts_at)
    subscription.anchor_day = subscription.next_due_on.day
    await _activate(session, subscription, mandate, starts_at)


async def _fall_behind(
    session: AsyncSession,
    subscription: Subscription | None,
    due_on: date,
    amount_cents: int,
) -> None:
    """A payment failed: the band has 14 days from `due_on` to pay."""
    if subscription is None or subscription.status is SubscriptionStatus.ENDED:
        return

    subscription.status = SubscriptionStatus.PAST_DUE
    subscription.past_due_on = due_on
    (await _cover_of(session, subscription)).ends_at = day_start(due_on + GRACE)
    await billing_notices.record(
        session,
        subscription,
        NoticeKind.PAYMENT_FAILED,
        due_on.isoformat(),
        due_on=due_on + GRACE,
        amount_cents=amount_cents,
    )


async def _caught_up(
    session: AsyncSession,
    payment: Payment,
    subscription: Subscription | None,
    remote: MolliePayment,
    now: datetime,
) -> None:
    """The board paid the amount due: the subscription holds again, charged
    with the card it paid with."""
    if subscription is None or subscription.status is SubscriptionStatus.ENDED:
        await _refund_extra(payment, _ENDED, now)
        return

    if subscription.status is not SubscriptionStatus.PAST_DUE:
        await _refund_extra(payment, _TWICE, now)
        return

    subscription.status = SubscriptionStatus.ACTIVE
    subscription.past_due_on = None
    (await _cover_of(session, subscription)).ends_at = (
        None
        if subscription.cancelled_at is None
        else day_start(subscription.next_due_on)
    )

    mandate = await _card_mandate(session, payment, remote, now)
    if mandate is not None:
        await _swap_mandate(
            session, subscription, mandate, payment.initiated_by_user_id, now
        )


async def _paying_subscription(
    session: AsyncSession, fanfare_id: UUID
) -> Subscription | None:
    """The subscription that holds with no end, if any."""
    subscription = await open_subscription(session, fanfare_id)
    if (
        subscription is None
        or subscription.status is not SubscriptionStatus.ACTIVE
        or subscription.cancelled_at is not None
    ):
        return None

    return subscription


async def _year_paid(session: AsyncSession, payment: Payment, now: datetime) -> None:
    """A year paid by bank transfer: one more year of cover, from the end of
    the cover the band has. A subscription pays its next payment a year
    later."""
    fanfare = await _get(session, Fanfare, payment.fanfare_id)
    if fanfare is None:
        return

    subscription = await _paying_subscription(session, fanfare.id)
    if subscription is not None:
        starts_at = day_start(subscription.next_due_on)
        subscription.next_due_on = anchored_due(
            subscription.next_due_on, subscription.anchor_day, 12
        )
        ends_at = day_start(subscription.next_due_on)
    else:
        cover = await band_cover(session, fanfare, now)
        held = cover.state is not CoverState.READ_ONLY
        starts_at = cover.until if held and cover.until is not None else now
        ends_at = add_months(starts_at, 12)

    session.add(
        BandCover(
            fanfare_id=fanfare.id,
            source=CoverSource.TRANSFER,
            starts_at=starts_at,
            ends_at=ends_at,
            payment_id=payment.id,
        )
    )


async def _disputed(
    session: AsyncSession,
    subscription: Subscription | None,
    remote: MolliePayment,
    payment: Payment,
    now: datetime,
) -> None:
    """The bank took a payment back. Mollie revokes the mandate it was charged
    with, and the band has 14 days to pay, as after a failed payment."""
    await session.execute(
        update(Mandate)
        .where(
            col(Mandate.mollie_mandate_id) == remote.mandate_id,
            Mandate.status == MandateStatus.VALID,
        )
        .values(status=MandateStatus.REVOKED, revoked_at=now)
    )
    await _fall_behind(session, subscription, paris_today(now), payment.amount_cents)


async def _apply(
    session: AsyncSession, payment: Payment, remote: MolliePayment, now: datetime
) -> None:
    """Act on what Mollie says of a payment, once per change.

    The row is locked and read again first: the webhook may report the same
    change twice at once. An answer older than what the row already knows,
    such as the creation answer arriving after the webhook, changes nothing.
    """
    await session.execute(
        select(Payment)
        .where(col(Payment.id) == payment.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    subscription = await _lock(session, payment.subscription_id)
    disputed = remote.charged_back_cents > 0 and payment.charged_back_at is None
    outdated = payment.status in _FINAL and remote.status not in _FINAL
    changed = remote.status is not payment.status and not outdated
    _update(payment, remote)
    if disputed:
        payment.charged_back_at = now
        await _disputed(session, subscription, remote, payment, now)

    if not changed:
        return

    payment.status = remote.status
    if remote.status is PaymentStatus.PAID:
        await _paid(session, payment, subscription, remote, now)
    elif (
        remote.status is PaymentStatus.FAILED and payment.kind is PaymentKind.RECURRING
    ):
        assert payment.period_start is not None  # a recurring payment pays a period
        await _fall_behind(
            session, subscription, payment.period_start, payment.amount_cents
        )


async def _paid(
    session: AsyncSession,
    payment: Payment,
    subscription: Subscription | None,
    remote: MolliePayment,
    now: datetime,
) -> None:
    """Act on a payment that went through, by what it pays."""
    if payment.kind is PaymentKind.RECURRING:
        if subscription is None or subscription.status is SubscriptionStatus.ENDED:
            await _refund_extra(payment, _ENDED, now)
            return

        await session.execute(
            update(Mandate)
            .where(col(Mandate.id) == payment.mandate_id)
            .values(last_used_at=now)
        )
    elif payment.kind is PaymentKind.AMOUNT_DUE:
        await _caught_up(session, payment, subscription, remote, now)
    elif payment.kind is PaymentKind.TRANSFER_YEAR:
        await _year_paid(session, payment, now)
    else:
        await _card_paid(session, payment, subscription, remote, now)


async def handle_webhook(
    session: AsyncSession, mollie_payment_id: str, now: datetime
) -> None:
    """Read again a payment Mollie says changed, and act on it.

    The webhook is not signed: what Mollie's API says is what counts. A payment
    that is not the app's is left alone.
    """
    try:
        remote = await mollie.get_payment(mollie_payment_id)
    except MollieError as error:
        if error.status == 404:
            return

        raise

    result = await session.execute(
        select(Payment).where(Payment.mollie_payment_id == remote.id)
    )
    payment = result.scalars().first()
    if payment is None:
        payment = await _row_of(session, remote)

    if payment is None:
        return

    await _apply(session, payment, remote, now)
    await session.commit()
    await _followed(session, payment.id, now)


async def check_checkout(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> None:
    """Read again from Mollie the last payment the board started on Mollie's
    page, while it is on its way. Back from Mollie, the board sees the answer
    at once, even before the webhook, or when it got lost. A transfer takes
    days: its webhook tells."""
    payment = await _last_checkout(session, fanfare)
    if (
        payment is None
        or payment.kind is PaymentKind.TRANSFER_YEAR
        or payment.mollie_payment_id is None
        or payment.status not in _ON_ITS_WAY
    ):
        return

    try:
        remote = await mollie.get_payment(payment.mollie_payment_id)
        await _apply(session, payment, remote, now)
    except MollieError as error:
        raise _billing_error(error) from error

    await session.commit()
    await _followed(session, payment.id, now)


async def _row_of(session: AsyncSession, remote: MolliePayment) -> Payment | None:
    """The row a payment was created for, when Mollie's answer was lost."""
    try:
        row_id = UUID(remote.metadata.get("payment", ""))
    except ValueError:
        return None

    payment = await session.get(Payment, row_id)
    if payment is None or payment.mollie_payment_id is not None:
        return None

    return payment


async def change_card(
    session: AsyncSession,
    subscription: Subscription,
    user: User,
    back_url: str,
    now: datetime,
) -> str:
    """Check a new card for a running subscription, and return Mollie's page.
    The card replaces the current means of payment once checked."""
    _require_email(user)
    subscription = await _running(session, subscription)
    profile = await _profile(session, subscription.fanfare_id)
    assert profile is not None and profile.mollie_customer_id is not None
    payment = Payment(
        fanfare_id=subscription.fanfare_id,
        subscription_id=subscription.id,
        band_name=subscription.band_name,
        kind=PaymentKind.VERIFICATION,
        method=PaymentMethod.CARD,
        amount_cents=0,
        initiated_by_user_id=user.id,
    )
    remote = await _send(
        session,
        payment,
        now,
        sequence=Sequence.FIRST,
        customer_id=profile.mollie_customer_id,
        back_url=back_url,
        locale=user.locale,
    )
    assert remote.checkout_url is not None  # an open first payment has a page
    return remote.checkout_url


async def change_to_direct_debit(
    session: AsyncSession,
    subscription: Subscription,
    user: User,
    holder_name: str,
    iban: str,
    ip: str,
    now: datetime,
) -> Mandate:
    """Charge a running subscription with a SEPA mandate signed in the app."""
    _require_email(user)
    subscription = await _running(session, subscription)
    profile = await _profile(session, subscription.fanfare_id)
    assert profile is not None and profile.mollie_customer_id is not None
    assert subscription.fanfare_id is not None  # a running subscription has a band
    mandate = await _sign_direct_debit(
        session,
        subscription.fanfare_id,
        profile.mollie_customer_id,
        user,
        holder_name,
        iban,
        ip,
        now,
    )
    await _swap_mandate(session, subscription, mandate, user.id, now)
    await session.commit()
    await billing_notices.follow(session, now)
    return mandate


async def _running(session: AsyncSession, subscription: Subscription) -> Subscription:
    """The subscription, locked, when it holds and is not cancelled."""
    locked = await _lock(session, subscription.id)
    if (
        locked is None
        or locked.status is not SubscriptionStatus.ACTIVE
        or locked.cancelled_at is not None
    ):
        raise BillingError(Refusal.NOT_SUBSCRIBED, "The subscription does not hold.")

    return locked


async def _owed(session: AsyncSession, subscription: Subscription) -> Payment:
    """The payment that failed or was taken back last: the band owes its
    amount. A later period may have been charged at another price."""
    result = await session.execute(
        select(Payment)
        .where(
            Payment.subscription_id == subscription.id,
            col(Payment.kind).in_(
                [PaymentKind.FIRST, PaymentKind.RECURRING, PaymentKind.AMOUNT_DUE]
            ),
            (Payment.status == PaymentStatus.FAILED)
            | col(Payment.charged_back_at).is_not(None),
        )
        .order_by(func.coalesce(Payment.charged_back_at, Payment.failed_at).desc())
    )
    owed = result.scalars().first()
    # A subscription falls behind only through such a payment.
    assert owed is not None
    return owed


async def pay_amount_due(
    session: AsyncSession,
    subscription: Subscription,
    user: User,
    back_url: str,
    now: datetime,
) -> str:
    """Pay the failed payment by card on Mollie's page, and return the page.
    The card then charges the next payments."""
    _require_email(user)
    locked = await _lock(session, subscription.id)
    if locked is None or locked.status is not SubscriptionStatus.PAST_DUE:
        raise BillingError(Refusal.NOTHING_DUE, "The band owes nothing.")

    owed = await _owed(session, locked)
    profile = await _profile(session, locked.fanfare_id)
    assert profile is not None and profile.mollie_customer_id is not None
    payment = Payment(
        fanfare_id=locked.fanfare_id,
        subscription_id=locked.id,
        band_name=locked.band_name,
        kind=PaymentKind.AMOUNT_DUE,
        method=PaymentMethod.CARD,
        amount_cents=owed.amount_cents,
        support_cents=owed.support_cents,
        period_start=owed.period_start,
        period_end=owed.period_end,
        initiated_by_user_id=user.id,
    )
    remote = await _send(
        session,
        payment,
        now,
        sequence=Sequence.FIRST,
        customer_id=profile.mollie_customer_id,
        back_url=back_url,
        locale=user.locale,
    )
    assert remote.checkout_url is not None  # an open first payment has a page
    return remote.checkout_url


async def _year_start(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> datetime:
    """When a year paid by transfer now would start: at the end of the cover
    the band has, or now for a read-only band. The quote shows its price."""
    subscription = await _paying_subscription(session, fanfare.id)
    if subscription is not None:
        return day_start(subscription.next_due_on)

    cover = await band_cover(session, fanfare, now)
    if cover.state is CoverState.READ_ONLY or cover.until is None:
        return now

    return cover.until


async def pay_year_by_transfer(
    session: AsyncSession,
    fanfare: Fanfare,
    payer: User,
    invoicee: Invoicee,
    consent: Consent,
    back_url: str,
    now: datetime,
    *,
    total_cents: int | None = None,
) -> str:
    """Pay one year by bank transfer, and return Mollie's page with the bank
    details. Nothing renews it. `total_cents` is the amount the board chose,
    more than the price; None or the price itself for the price."""
    if fanfare.is_demo:
        raise BillingError(Refusal.DEMO_BAND, "A demo band is never billed.")

    if not launched(now):
        raise BillingError(Refusal.NOT_LAUNCHED, "Billing is not launched yet.")

    _require_email(payer)
    _refuse_if_being_deleted(fanfare)
    # The band first, then its subscription, as everywhere else.
    await _lock_band(session, fanfare)
    starts_at = await _year_start(session, fanfare, now)
    _require_immediate_start(invoicee, consent, starts_at, now)
    price_cents = await _price(session, Rhythm.YEARLY, paris_today(starts_at))
    total_cents = _chosen_total(total_cents, price_cents, Rhythm.YEARLY)
    profile = await _save_profile(session, fanfare, invoicee, payer)
    customer_id = await _customer_id(session, profile, payer)
    terms = TermsAcceptance(
        fanfare_id=fanfare.id,
        user_id=payer.id,
        terms_version=SALES_TERMS_VERSION,
        immediate_start=consent.immediate_start,
        ip=consent.ip,
    )
    session.add(terms)
    await session.flush()
    payment = Payment(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        kind=PaymentKind.TRANSFER_YEAR,
        method=PaymentMethod.BANK_TRANSFER,
        amount_cents=total_cents or price_cents,
        support_cents=(total_cents or price_cents) - price_cents,
        initiated_by_user_id=payer.id,
        terms_acceptance_id=terms.id,
    )
    remote = await _send(
        session,
        payment,
        now,
        sequence=Sequence.ONEOFF,
        customer_id=customer_id,
        back_url=back_url,
        locale=payer.locale,
    )
    assert remote.checkout_url is not None  # an open transfer has a page
    return remote.checkout_url


async def _first_paid(
    session: AsyncSession, subscription: Subscription
) -> Payment | None:
    """The first payment of the subscription that went through."""
    result = await session.execute(
        select(Payment)
        .where(
            Payment.subscription_id == subscription.id,
            Payment.status == PaymentStatus.PAID,
            col(Payment.kind).in_([PaymentKind.FIRST, PaymentKind.RECURRING]),
        )
        .order_by(col(Payment.paid_at))
    )
    return result.scalars().first()


async def _withdrawal_payment(
    session: AsyncSession, subscription: Subscription, now: datetime
) -> Payment | None:
    """The first payment, while cancelling still refunds it."""
    first = await _first_paid(session, subscription)
    if (
        first is None
        or first.paid_at is None
        or first.charged_back_at is not None
        or first.refunded_at is not None
        or now - first.paid_at > WITHDRAWAL
    ):
        return None

    return first


async def _period_paid(session: AsyncSession, subscription: Subscription) -> bool:
    """Whether the subscription paid a period, or a payment for one is on its
    way."""
    result = await session.execute(
        select(Payment.id)
        .where(
            Payment.subscription_id == subscription.id,
            col(Payment.kind).in_([PaymentKind.FIRST, PaymentKind.RECURRING]),
            col(Payment.status).in_([PaymentStatus.PAID, *_ON_ITS_WAY]),
        )
        .limit(1)
    )
    return result.first() is not None


async def cancel(
    session: AsyncSession, subscription: Subscription, now: datetime
) -> Subscription:
    """Cancel the subscription.

    Within 14 days after its first payment, the payment is refunded and the
    subscription ends now, even when it was already cancelled. Otherwise the
    cover lasts to the end of the period paid. A subscription with nothing
    paid, or past due, ends now.
    """
    locked = await _lock(session, subscription.id)
    if locked is None or locked.status is SubscriptionStatus.ENDED:
        raise BillingError(Refusal.NOT_SUBSCRIBED, "The subscription has ended.")

    first = await _withdrawal_payment(session, locked, now)
    if first is not None:
        assert first.mollie_payment_id is not None  # Mollie reported it paid
        try:
            await mollie.refund_payment(
                first.mollie_payment_id,
                amount_cents=first.amount_cents,
                description="Cancelled within 14 days",
            )
        except MollieError as error:
            raise _billing_error(error) from error

        first.refunded_at = now
        await _end(session, locked, EndReason.REFUNDED, now)
        await _tell_cancelled(session, locked, now, first.amount_cents)
    elif locked.cancelled_at is None:
        await _stop(session, locked, EndReason.CANCELLED, now)
        await _tell_cancelled(session, locked, now)
    elif locked.end_reason is EndReason.BAND_DELETED:
        # Cancelled by the deletion request, now by the board too: cancelling
        # the deletion leaves it cancelled.
        locked.end_reason = EndReason.CANCELLED

    await session.commit()
    await billing_notices.follow(session, now)
    if first is not None:
        await invoicing.follow(session, first.id, now)

    return locked


async def _stop(
    session: AsyncSession, subscription: Subscription, reason: EndReason, now: datetime
) -> None:
    """Charge the subscription no more. Its cover lasts to the end of the
    period paid, or being paid. A subscription with nothing paid, or past due,
    ends now."""
    if subscription.status is not SubscriptionStatus.ACTIVE or not await _period_paid(
        session, subscription
    ):
        await _end(session, subscription, reason, now)
        return

    await _schedule_end(session, subscription, reason, now)


async def _schedule_end(
    session: AsyncSession, subscription: Subscription, reason: EndReason, now: datetime
) -> None:
    """End the subscription when its paid period ends."""
    subscription.cancelled_at = now
    subscription.end_reason = reason
    cover = await _cover_of(session, subscription)
    cover.ends_at = day_start(subscription.next_due_on)


async def resume(
    session: AsyncSession, subscription: Subscription, now: datetime
) -> Subscription:
    """Take back a cancellation before the subscription ends: the payments go
    on as before, after any cover added in the meantime."""
    locked = await _lock(session, subscription.id)
    if (
        locked is None
        or locked.status is not SubscriptionStatus.ACTIVE
        or (locked.cancelled_at is not None and locked.next_due_on <= paris_today(now))
    ):
        raise BillingError(Refusal.NOT_SUBSCRIBED, "The subscription has ended.")

    if locked.cancelled_at is None:
        return locked

    if locked.end_reason is EndReason.PAYER_DELETED:
        raise BillingError(
            Refusal.NOT_SUBSCRIBED, "The person who pays closed their account."
        )

    # Read again: the board may have asked for the deletion while this request
    # waited for the lock.
    fanfare = (
        await session.get(Fanfare, locked.fanfare_id, populate_existing=True)
        if locked.fanfare_id is not None
        else None
    )
    if fanfare is None:
        raise BillingError(Refusal.NOT_SUBSCRIBED, "The band was deleted.")

    if fanfare.deletion_requested_at is not None:
        raise BillingError(
            Refusal.BAND_BEING_DELETED, "The band is about to be deleted."
        )

    # A year paid by transfer or months offered while the subscription was
    # cancelled follow its cover. The payments start again after them.
    until = (await band_cover(session, fanfare, now)).until
    if until is None:
        raise BillingError(Refusal.ALREADY_COVERED, "The band has cover with no end.")

    # Compare days: a cover can end an hour off midnight once summer time
    # changed since it started.
    while locked.next_due_on < paris_today(until):
        locked.next_due_on = anchored_due(locked.next_due_on, locked.anchor_day, 1)

    locked.cancelled_at = None
    locked.end_reason = None
    cover = await _cover_of(session, locked)
    cover.ends_at = None
    # The board was told nothing more would be charged.
    await _confirm(session, locked, NoticeKind.SUBSCRIBED, f"resumed {now.isoformat()}")
    await session.commit()
    await billing_notices.follow(session, now)
    return locked


async def pays_for(session: AsyncSession, fanfare_id: UUID, user_id: UUID) -> bool:
    """Whether the account pays the band's subscription, still to be charged.

    The person who pays stays on the board until another board member takes
    over the payment.
    """
    result = await session.execute(
        select(Subscription.id).where(
            Subscription.fanfare_id == fanfare_id,
            Subscription.payer_user_id == user_id,
            col(Subscription.status).in_(
                (SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE)
            ),
            col(Subscription.cancelled_at).is_(None),
        )
    )
    return result.first() is not None


async def end_for_band_deletion(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> None:
    """The board asked for the band to be deleted: its subscription is
    cancelled. The caller commits."""
    subscription = await open_subscription(session, fanfare.id)
    if subscription is None or subscription.cancelled_at is not None:
        return

    await _stop(session, subscription, EndReason.BAND_DELETED, now)
    await _tell_cancelled(session, subscription, now)


async def resume_for_band_restored(
    session: AsyncSession, fanfare: Fanfare, now: datetime
) -> None:
    """The board cancelled the band's deletion: take back the cancellation the
    deletion made, while the period paid lasts. The caller commits."""
    subscription = await open_subscription(session, fanfare.id)
    if subscription is None or subscription.end_reason is not EndReason.BAND_DELETED:
        return

    try:
        await resume(session, subscription, now)
    except BillingError as error:
        logger.info("Subscription %s not resumed: %s", subscription.id, error.detail)


async def end_for_payer_deletion(
    session: AsyncSession, user: User, now: datetime
) -> None:
    """The person who pays closed their account: their subscriptions end with
    the period paid. The caller commits."""
    result = await session.execute(
        select(Subscription.id).where(
            Subscription.payer_user_id == user.id,
            Subscription.status != SubscriptionStatus.ENDED,
        )
    )
    for subscription_id in result.scalars().all():
        subscription = await _lock(session, subscription_id)
        assert subscription is not None  # it was there a moment ago
        # The board was already told of a cancellation, and a subscription
        # that never held has nothing to stop.
        tell = (
            subscription.cancelled_at is None
            and subscription.status is not SubscriptionStatus.PENDING
        )
        if subscription.status is SubscriptionStatus.ACTIVE:
            await _schedule_end(session, subscription, EndReason.PAYER_DELETED, now)
        else:
            await _end(session, subscription, EndReason.PAYER_DELETED, now)

        if tell:
            await _tell_cancelled(session, subscription, now)

    # No more invoice goes to the address of an account that is gone.
    if user.email is not None:
        await session.execute(
            update(BillingProfile)
            .where(col(BillingProfile.email) == user.email)
            .values(email=None)
        )


async def set_amount(
    session: AsyncSession,
    subscription: Subscription,
    user: User,
    total_cents: int | None,
    now: datetime,
) -> None:
    """Pay another amount for each period, or the price again with None.

    A higher amount waits for the first payment at least 7 days away, so the
    board is told of it in time. A lower one applies to the next payment.
    Each change sends one e-mail.
    """
    locked = await _lock(session, subscription.id)
    if (
        locked is None
        or locked.status not in (SubscriptionStatus.ACTIVE, SubscriptionStatus.PAST_DUE)
        or locked.cancelled_at is not None
    ):
        raise BillingError(Refusal.NOT_SUBSCRIBED, "The band pays no subscription.")

    today = paris_today(now)
    day = locked.next_due_on
    # The price the board sees: that of the next payment.
    price = await _price(session, locked.rhythm, day)
    total_cents = _chosen_total(total_cents, price, locked.rhythm)
    latest = await billing_amounts.latest_choice(session, locked.id)
    if (latest.total_cents if latest else None) == total_cents:
        await session.commit()
        return

    if max(price, total_cents or 0) > (await _due(session, locked, day)).amount_cents:
        while day - today < NOTICE_BEFORE:
            day = _period_end(locked, day)

    # The payments the change may move: its first one, and the first one of
    # an earlier choice still to come, which it overrides.
    days = {day}
    if latest is not None and latest.effective_on > day:
        days.add(latest.effective_on)

    before = [await _due(session, locked, each) for each in sorted(days)]

    session.add(
        SubscriptionAmount(
            subscription_id=locked.id,
            total_cents=total_cents,
            effective_on=day,
            set_at=now,
            set_by_user_id=user.id,
        )
    )
    await session.flush()
    after = await _due(session, locked, day)
    # The price may already be above both amounts: nothing to tell then.
    if [await _due(session, locked, each) for each in sorted(days)] != before:
        await billing_notices.record(
            session,
            locked,
            NoticeKind.NEW_AMOUNT,
            now.isoformat(),
            due_on=day,
            amount_cents=after.amount_cents,
        )

    await session.commit()
    await billing_notices.follow(session, now)


@dataclass(frozen=True)
class Overview:
    """The band's billing, as the board sees it."""

    cover: Cover
    subscription: Subscription | None
    """The subscription that has not ended, if any."""
    mandate: Mandate | None
    payer: User | None
    amount_due_cents: int | None
    """What a subscription past due owes."""
    cancel_refunds: bool
    """Whether cancelling now refunds the first payment."""
    profile: BillingProfile | None
    checkout: Payment | None = None
    """The last payment the board started on Mollie's page."""
    cancel_ends_now: bool = False
    """Whether cancelling now ends the subscription at once, rather than at
    the end of the period paid."""
    cover_if_cancelled: Cover | None = None
    """The band's cover if the board cancelled now."""
    next_due: Due | None = None
    """What the next payment pays."""
    chosen_cents: int | None = None
    """The amount of each period the board chose last, None for the price."""
    later: tuple[Due, date] | None = None
    """What a later payment pays, and its day, when the board chose an amount
    that waits for it."""


async def overview(session: AsyncSession, fanfare: Fanfare, now: datetime) -> Overview:
    """The band's billing, as the board sees it. Locks nothing."""
    cover = await band_cover(session, fanfare, now)
    profile = await _profile(session, fanfare.id)
    checkout = await _last_checkout(session, fanfare)
    result = await session.execute(
        select(Subscription).where(
            Subscription.fanfare_id == fanfare.id,
            Subscription.status != SubscriptionStatus.ENDED,
        )
    )
    subscription = result.scalars().first()
    if subscription is None:
        return Overview(cover, None, None, None, None, False, profile, checkout)

    owed = None
    if subscription.status is SubscriptionStatus.PAST_DUE:
        owed = (await _owed(session, subscription)).amount_cents

    refunds = await _withdrawal_payment(session, subscription, now) is not None
    # Cancelled already, it changes nothing but a refund.
    ends_now = refunds or (
        subscription.cancelled_at is None
        and (
            subscription.status is not SubscriptionStatus.ACTIVE
            or not await _period_paid(session, subscription)
        )
    )
    mandate = await _get(session, Mandate, subscription.mandate_id)
    choice = await billing_amounts.latest_choice(session, subscription.id)
    later = None
    if choice is not None and choice.effective_on > subscription.next_due_on:
        later = (
            await _due(session, subscription, choice.effective_on),
            choice.effective_on,
        )

    if (
        checkout is not None
        and checkout.kind is not PaymentKind.TRANSFER_YEAR
        and mandate is not None
        and checkout.created_at < mandate.created_at
    ):
        # A card left or refused before the way to pay in use: nothing to say.
        checkout = None

    return Overview(
        cover,
        subscription,
        mandate,
        await _get(session, User, subscription.payer_user_id),
        owed,
        refunds,
        profile,
        checkout,
        cancel_ends_now=ends_now,
        cover_if_cancelled=await _cover_if_cancelled(
            session, fanfare, subscription, ends_now, now
        ),
        next_due=await _due(session, subscription, subscription.next_due_on),
        chosen_cents=choice.total_cents if choice is not None else None,
        later=later,
    )


async def _cover_if_cancelled(
    session: AsyncSession,
    fanfare: Fanfare,
    subscription: Subscription,
    ends_now: bool,
    now: datetime,
) -> Cover:
    """The band's cover if the board cancelled now. The subscription's cover
    stops now, or when the period paid ends; the free months and the other
    covers stay."""
    stop = now if ends_now else day_start(subscription.next_due_on)
    covers = [
        BandCover(
            fanfare_id=cover.fanfare_id,
            source=cover.source,
            starts_at=cover.starts_at,
            ends_at=min(cover.ends_at or stop, stop),
            revoked_at=cover.revoked_at,
        )
        if cover.subscription_id == subscription.id
        else cover
        for cover in await active_covers(session, fanfare)
    ]
    return cover_from(fanfare, covers, now)


async def _last_checkout(session: AsyncSession, fanfare: Fanfare) -> Payment | None:
    """The last payment the board started on Mollie's page, if any."""
    result = await session.execute(
        select(Payment)
        .where(
            Payment.fanfare_id == fanfare.id,
            col(Payment.kind).in_(
                [
                    PaymentKind.VERIFICATION,
                    PaymentKind.FIRST,
                    PaymentKind.AMOUNT_DUE,
                    PaymentKind.TRANSFER_YEAR,
                ]
            ),
        )
        .order_by(col(Payment.created_at).desc())
        .limit(1)
    )
    return result.scalars().first()


async def _charge_period(
    session: AsyncSession, subscription_id: UUID, now: datetime
) -> None:
    """Charge the subscription's next period with its mandate."""
    subscription = await _lock(session, subscription_id)
    mandate_id = subscription.mandate_id if subscription else None
    mandate = await _get(session, Mandate, mandate_id)
    # Checked again under the lock: the webhook or the board may have changed
    # the subscription since the job listed it.
    if (
        subscription is None
        or mandate is None
        or mandate.status is not MandateStatus.VALID
        or subscription.status is not SubscriptionStatus.ACTIVE
        or subscription.cancelled_at is not None
        or subscription.next_due_on > paris_today(now)
    ):
        await session.commit()
        return

    start = subscription.next_due_on
    end = _period_end(subscription, start)
    due = await _due(session, subscription, start)
    subscription.amount_cents = due.amount_cents
    payment = Payment(
        fanfare_id=subscription.fanfare_id,
        subscription_id=subscription.id,
        mandate_id=mandate.id,
        band_name=subscription.band_name,
        kind=PaymentKind.RECURRING,
        method=(
            PaymentMethod.CARD
            if mandate.method is MandateMethod.CARD
            else PaymentMethod.DIRECT_DEBIT
        ),
        amount_cents=due.amount_cents,
        support_cents=due.support_cents,
        period_start=start,
        period_end=end,
    )
    subscription.next_due_on = end
    amount_cents = payment.amount_cents
    try:
        await _send(
            session,
            payment,
            now,
            sequence=Sequence.RECURRING,
            customer_id=mandate.mollie_customer_id,
            mandate_id=mandate.mollie_mandate_id,
        )
    except BillingError as error:
        if error.refusal is Refusal.PAYMENT_REFUSED:
            await _fall_behind(
                session,
                await _lock(session, subscription_id),
                start,
                amount_cents,
            )
            await session.commit()

        logger.warning(
            "Could not charge subscription %s: %s", subscription_id, error.detail
        )


async def _lost_ids(session: AsyncSession, now: datetime) -> list[UUID]:
    """The payments whose creation got no answer from Mollie."""
    result = await session.execute(
        select(Payment.id).where(
            Payment.status == PaymentStatus.CREATING,
            col(Payment.created_at) < now - LOST_ANSWER,
        )
    )
    return list(result.scalars().all())


async def _reconcile(session: AsyncSession, payment_id: UUID, now: datetime) -> None:
    """Look for a payment whose creation got no answer from Mollie. One Mollie
    never received is marked failed, and its period charged again."""
    payment = await session.get(Payment, payment_id)
    assert payment is not None  # it was there a moment ago
    profile = await _profile(session, payment.fanfare_id)
    remote = None
    if profile is not None and profile.mollie_customer_id is not None:
        remote = await mollie.find_payment(profile.mollie_customer_id, payment.id)

    if remote is not None:
        await _apply(session, payment, remote, now)
    else:
        await _never_received(session, payment, now)

    await session.commit()
    await _followed(session, payment.id, now)


async def _unheard_ids(session: AsyncSession, now: datetime) -> list[UUID]:
    """The payments on their way for a while, whose end Mollie may have told
    to a webhook that got lost."""
    result = await session.execute(
        select(Payment.id).where(
            col(Payment.status).in_(_ON_ITS_WAY),
            col(Payment.mollie_payment_id).is_not(None),
            col(Payment.created_at) < now - UNHEARD,
        )
    )
    return list(result.scalars().all())


async def _read_again(session: AsyncSession, payment_id: UUID, now: datetime) -> None:
    """Read a payment on its way again from Mollie, and act on what changed."""
    payment = await session.get(Payment, payment_id)
    assert payment is not None  # it was there a moment ago
    assert payment.mollie_payment_id is not None  # chosen for it
    try:
        remote = await mollie.get_payment(payment.mollie_payment_id)
    except MollieError as error:
        if error.status != 404:
            raise

        # Mollie no longer knows it, as after a change of API key: it will
        # never go through, and is not read again.
        payment.status = PaymentStatus.EXPIRED
        payment.failed_at = now
        payment.failure_reason = "Unknown to Mollie"
        await session.commit()
        return

    await _apply(session, payment, remote, now)
    await session.commit()
    await _followed(session, payment.id, now)


async def _never_received(
    session: AsyncSession, payment: Payment, now: datetime
) -> None:
    """Mollie never received the payment: mark it failed, and give its period
    back to the subscription, to charge it again."""
    payment.status = PaymentStatus.FAILED
    payment.failed_at = now
    payment.failure_reason = "Mollie never received it"
    subscription = await _lock(session, payment.subscription_id)
    if subscription is None or payment.kind is not PaymentKind.RECURRING:
        return

    assert payment.period_start is not None  # a recurring payment pays a period
    if subscription.next_due_on == payment.period_end:
        subscription.next_due_on = payment.period_start
    else:
        # Offered months or a paid year moved the next payment in between.
        logger.error(
            "Period %s of subscription %s was never charged: charge it by hand",
            payment.period_start,
            subscription.id,
        )


async def _due_ids(session: AsyncSession, today: date) -> list[UUID]:
    """The subscriptions whose next period is due."""
    result = await session.execute(
        select(Subscription.id)
        .join(Mandate, col(Mandate.id) == Subscription.mandate_id)
        .where(
            Subscription.status == SubscriptionStatus.ACTIVE,
            col(Subscription.fanfare_id).is_not(None),
            col(Subscription.cancelled_at).is_(None),
            col(Subscription.next_due_on) <= today,
            Mandate.status == MandateStatus.VALID,
        )
    )
    return list(result.scalars().all())


async def _ending_ids(session: AsyncSession, now: datetime) -> list[UUID]:
    """The subscriptions that end today: past due for 14 days, cancelled at
    the end of their period, never given a means of payment, or whose band was
    deleted, from the backoffice for one."""
    today = paris_today(now)
    orphaned = select(Subscription.id).where(
        Subscription.status != SubscriptionStatus.ENDED,
        col(Subscription.fanfare_id).is_(None),
    )
    lapsed = select(Subscription.id).where(
        Subscription.status == SubscriptionStatus.PAST_DUE,
        col(Subscription.past_due_on) <= today - GRACE,
    )
    cancelled = select(Subscription.id).where(
        Subscription.status == SubscriptionStatus.ACTIVE,
        col(Subscription.cancelled_at).is_not(None),
        col(Subscription.next_due_on) <= today,
    )
    waiting = select(Payment.subscription_id).where(
        col(Payment.status).in_(_ON_ITS_WAY), col(Payment.subscription_id).is_not(None)
    )
    abandoned = select(Subscription.id).where(
        Subscription.status == SubscriptionStatus.PENDING,
        col(Subscription.updated_at) < now - ABANDONED_AFTER,
        col(Subscription.id).not_in(waiting),
    )
    ids = []
    for query in (orphaned, lapsed, cancelled, abandoned):
        ids += list((await session.execute(query)).scalars().all())

    return ids


async def _end_due(session: AsyncSession, subscription_id: UUID, now: datetime) -> None:
    """End a subscription whose time has come. It may come up twice in a run:
    a deleted band's subscription can also be past due."""
    subscription = await _lock(session, subscription_id)
    assert subscription is not None  # it was there a moment ago
    if subscription.status is not SubscriptionStatus.ENDED:
        await _end(session, subscription, _end_reason(subscription), now)

    await session.commit()


def _end_reason(subscription: Subscription) -> EndReason:
    """Why a subscription whose time has come ends."""
    if subscription.fanfare_id is None:
        return EndReason.BAND_DELETED

    if subscription.status is SubscriptionStatus.PAST_DUE:
        return EndReason.LAPSED

    if subscription.status is SubscriptionStatus.PENDING:
        return EndReason.ABANDONED

    return subscription.end_reason or EndReason.CANCELLED


async def run_billing(session: AsyncSession, now: datetime) -> None:
    """The daily job: find the lost answers and the payments not heard of,
    charge the periods due, end the subscriptions whose time has come, and
    catch up on the invoices."""
    if not launched(now):
        return

    await _each(session, await _lost_ids(session, now), _reconcile, now)
    await _each(session, await _unheard_ids(session, now), _read_again, now)
    await _each(session, await _due_ids(session, paris_today(now)), _charge_period, now)
    await _each(session, await _ending_ids(session, now), _end_due, now)
    await _each(session, await _noticeable_ids(session, now), _plan_notices, now)
    try:
        await invoicing.run_invoicing(session, now)
    except Exception:
        await session.rollback()
        logger.exception("Billing job: invoicing failed")

    await billing_notices.deliver(session, now)


async def _noticeable_ids(session: AsyncSession, now: datetime) -> list[UUID]:
    """The subscriptions whose next payment may need a notice soon."""
    result = await session.execute(
        select(Subscription.id).where(
            Subscription.status == SubscriptionStatus.ACTIVE,
            col(Subscription.fanfare_id).is_not(None),
            col(Subscription.cancelled_at).is_(None),
            col(Subscription.next_due_on) >= paris_today(now),
            col(Subscription.next_due_on) <= paris_today(now) + RENEWAL_NOTICE,
        )
    )
    return list(result.scalars().all())


async def _last_paid(
    session: AsyncSession, subscription: Subscription
) -> Payment | None:
    """The last period of the subscription that was paid."""
    result = await session.execute(
        select(Payment)
        .where(
            Payment.subscription_id == subscription.id,
            Payment.status == PaymentStatus.PAID,
            col(Payment.period_end).is_not(None),
        )
        .order_by(col(Payment.period_end).desc())
        .limit(1)
    )
    return result.scalars().first()


async def _plan_notices(
    session: AsyncSession, subscription_id: UUID, now: datetime
) -> None:
    """Write the notices the next payment needs: 45 days before a yearly
    renewal, 7 days before a payment the board does not expect."""
    subscription = await _lock(session, subscription_id)
    assert subscription is not None  # it was there a moment ago
    day = subscription.next_due_on
    amount = (await _due(session, subscription, day)).amount_cents
    last = await _last_paid(session, subscription)
    left = day - paris_today(now)
    if left > NOTICE_BEFORE:
        if subscription.rhythm is Rhythm.YEARLY and last is not None:
            await billing_notices.record(
                session,
                subscription,
                NoticeKind.RENEWAL,
                day.isoformat(),
                due_on=day,
                amount_cents=amount,
            )

        await session.commit()
        return

    unexpected = (
        last is None
        or last.period_end != day
        or last.amount_cents != amount
        or day - (last.period_start or day) > LONG_GAP
    )
    if unexpected and not await billing_notices.told_lately(
        session, subscription, day, amount, now - NOTICE_BEFORE
    ):
        await billing_notices.record(
            session,
            subscription,
            NoticeKind.NEXT_PAYMENT,
            day.isoformat(),
            due_on=day,
            amount_cents=amount,
        )

    await session.commit()


async def _each(
    session: AsyncSession,
    ids: list[UUID],
    step: Callable[[AsyncSession, UUID, datetime], Awaitable[None]],
    now: datetime,
) -> None:
    """Run a step of the job on each row. A row that fails is left for the
    next run, and the others go on."""
    for row_id in ids:
        try:
            await step(session, row_id, now)
        except Exception:
            await session.rollback()
            logger.exception("Billing job: %s failed for %s", step.__name__, row_id)
