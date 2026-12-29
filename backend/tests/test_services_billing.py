"""Subscriptions, payments and the daily billing job, against the fake Mollie."""

import dataclasses
import logging
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import fakeredis.aioredis
import pytest
from sqlalchemy import delete
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.models import (
    BandCover,
    BillingNotice,
    BillingProfile,
    CoverSource,
    CustomerKind,
    EndReason,
    Invoice,
    Mandate,
    MandateMethod,
    MandateStatus,
    Payment,
    PaymentKind,
    PaymentStatus,
    Price,
    Rhythm,
    Subscription,
    SubscriptionStatus,
    TermsAcceptance,
)
from fanfaron.services import billing, mollie
from fanfaron.services.account import close_account
from fanfaron.services.billing import BillingError, Consent, Invoicee, Refusal
from fanfaron.services.cover import (
    Cover,
    CoverError,
    CoverState,
    add_months,
    anchored_due,
    band_cover,
    day_start,
    offer_months,
    offer_without_end,
)
from fanfaron.services.mollie import MollieError
from fanfaron.team_time import PARIS
from tests.factories import FanfareFactory, UserFactory

INVOICEE = Invoicee(
    customer_kind=CustomerKind.ORGANIZATION,
    name="Brass Band",
    street="1 rue de la Paix",
    postal_code="75002",
    city="Paris",
    country="FR",
)
CONSENT = Consent(ip="192.0.2.1")
BACK = "https://app.test/back"
IBAN = "NL55INGB0000000000"
MONTHLY = 1000
YEARLY = 10000


@pytest.fixture(autouse=True)
def billing_launched(monkeypatch: pytest.MonkeyPatch) -> None:
    """Billing launched long ago: a band's free months follow from its age."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))


@pytest.fixture(autouse=True)
async def prices(async_session) -> None:
    """The prices billing launched with."""
    for rhythm, amount_cents in ((Rhythm.MONTHLY, MONTHLY), (Rhythm.YEARLY, YEARLY)):
        async_session.add(
            Price(
                rhythm=rhythm, amount_cents=amount_cents, effective_on=date(2020, 1, 1)
            )
        )

    await async_session.commit()


@pytest.fixture
def now() -> datetime:
    """The time the service is told it is: the real time, since the fake
    Mollie and the database stamp their rows with it."""
    return datetime.now(UTC)


async def make_band(session, months_old: int, now: datetime) -> SimpleNamespace:
    """A band created some months ago, and the board member who pays."""
    user = UserFactory(locale="fr")
    fanfare = FanfareFactory(name="Brass Band", created_at=add_months(now, -months_old))
    session.add_all([user, fanfare])
    await session.commit()
    return SimpleNamespace(user=user, fanfare=fanfare)


@pytest.fixture
async def free_band(async_session, now):
    """A band one month into its six free months."""
    return await make_band(async_session, 1, now)


@pytest.fixture
async def read_only_band(async_session, now):
    """A band past its free months, with no cover."""
    return await make_band(async_session, 7, now)


async def pay(mollie_fake, url: str, outcome: str = "paid") -> None:
    """Answer on Mollie's page, as the board member."""
    await mollie_fake.post(url, data={"outcome": outcome})


async def settle(mollie_fake, payment: Payment, outcome: str) -> None:
    """Settle a payment later, as the bank."""
    await mollie_fake.post(
        f"/payments/{payment.mollie_payment_id}", data={"outcome": outcome}
    )


async def report(session, mollie_webhooks: list[str], now: datetime) -> None:
    """Pass the webhook calls the fake made to the service."""
    while mollie_webhooks:
        await billing.handle_webhook(session, mollie_webhooks.pop(0), now)


async def payments(session, subscription_id=None) -> list[Payment]:
    """The payment rows, oldest first."""
    query = select(Payment).order_by(col(Payment.created_at))
    if subscription_id is not None:
        query = query.where(Payment.subscription_id == subscription_id)

    return list((await session.execute(query)).scalars().all())


async def all_rows(session, model) -> list:
    """Every row of a table."""
    return list((await session.execute(select(model))).scalars().all())


def refunds(mollie_app) -> list[tuple[str, str]]:
    """The refunds Mollie made: the payment and the amount, in euros."""
    return [
        (refund["paymentId"], refund["amount"]["value"])
        for refund in mollie_app.state.fake.data["refunds"].values()
    ]


async def subscription_cover(session, subscription: Subscription) -> BandCover:
    """The cover the subscription gives."""
    result = await session.execute(
        select(BandCover).where(BandCover.subscription_id == subscription.id)
    )
    return result.scalars().one()


async def subscribe_card(
    session, band, now, mollie_fake, mollie_webhooks
) -> Subscription:
    """A monthly subscription by card, with the card checked."""
    url = await billing.subscribe_by_card(
        session, band.fanfare, band.user, Rhythm.MONTHLY, INVOICEE, CONSENT, BACK, now
    )
    await pay(mollie_fake, url)
    await report(session, mollie_webhooks, now)
    subscription = await billing.open_subscription(session, band.fanfare.id)
    assert subscription is not None
    return subscription


async def end_as_orphan(session, subscription: Subscription, now: datetime) -> None:
    """End the subscription as when its band is deleted from the backoffice."""
    subscription.fanfare_id = None
    await session.commit()
    await billing.run_billing(session, now)
    assert subscription.status is SubscriptionStatus.ENDED


async def subscribe_debit(session, band, now, rhythm=Rhythm.MONTHLY) -> Subscription:
    """A subscription by SEPA direct debit."""
    return await billing.subscribe_by_direct_debit(
        session,
        band.fanfare,
        band.user,
        rhythm,
        INVOICEE,
        CONSENT,
        "Brass Band",
        IBAN,
        now,
    )


async def test_a_band_in_its_free_months_pays_when_they_end(
    async_session, free_band, now
):
    """The first payment falls on the day the free months end."""
    plan = await billing.quote(async_session, free_band.fanfare, Rhythm.YEARLY, now)
    free_end = add_months(free_band.fanfare.created_at, 6)
    assert plan.first_due_on == billing.paris_today(free_end)
    assert plan.starts_at == free_end
    assert plan.amount_cents == YEARLY
    assert not plan.due_now


async def test_a_read_only_band_pays_at_once(async_session, read_only_band, now):
    """A read-only band's first payment is due today."""
    plan = await billing.quote(
        async_session, read_only_band.fanfare, Rhythm.MONTHLY, now
    )
    assert plan.due_now
    assert plan.first_due_on == billing.paris_today(now)
    assert plan.amount_cents == MONTHLY


async def test_a_new_price_applies_once_announced_30_days_before(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Every subscription follows the new price, from the first period that
    starts 30 days after it was announced. A price not announced yet waits."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    today = billing.paris_today(now)
    async_session.add_all(
        [
            Price(
                rhythm=Rhythm.MONTHLY,
                amount_cents=1200,
                effective_on=today,
                announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
            ),
            Price(
                rhythm=Rhythm.MONTHLY,
                amount_cents=1500,
                effective_on=today + timedelta(days=1),
            ),
        ]
    )
    await async_session.commit()

    await billing.run_billing(
        async_session, day_start(subscription.next_due_on) + timedelta(hours=8)
    )
    first, second = await payments(async_session)
    assert first.amount_cents == MONTHLY
    assert second.amount_cents == 1200
    assert subscription.amount_cents == 1200


async def test_the_board_sees_a_price_announced_for_later(
    async_session, free_band, read_only_band, now
):
    """A band subscribing between the announcement and the new price sees
    both. A band whose first payment comes later pays the new price."""
    today = billing.paris_today(now)
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=today,
            announced_at=now,
        )
    )
    await async_session.commit()

    plan = await billing.quote(
        async_session, read_only_band.fanfare, Rhythm.MONTHLY, now
    )
    assert plan.amount_cents == MONTHLY
    assert plan.next_amount_cents == 1200
    assert plan.next_price_on == billing.paris_today(now) + billing.PRICE_NOTICE

    plan = await billing.quote(async_session, free_band.fanfare, Rhythm.MONTHLY, now)
    assert plan.amount_cents == 1200
    assert plan.next_amount_cents is None


async def test_the_same_price_announced_again_is_no_change(
    async_session, read_only_band, now
):
    """Nothing new to show the board."""
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=MONTHLY,
            effective_on=billing.paris_today(now),
            announced_at=now,
        )
    )
    await async_session.commit()
    plan = await billing.quote(
        async_session, read_only_band.fanfare, Rhythm.MONTHLY, now
    )
    assert plan.next_amount_cents is None


@pytest.mark.parametrize(
    ("rows", "current", "upcoming"),
    [
        # A price announced late, behind a newer one already in effect.
        ([(1200, -1, -40), (1300, -3, -2)], 1200, None),
        # Two prices from the same day: the newer one is charged.
        ([(800, 10, -40), (650, 5, -20)], MONTHLY, (800, 10)),
        # The same price first, then a new one.
        ([(MONTHLY, 5, -40), (900, 10, -40)], MONTHLY, (900, 10)),
    ],
    ids=["shadowed", "same day", "same price first"],
)
async def test_the_board_sees_the_next_price_charged(
    async_session, read_only_band, now, rows, current, upcoming
):
    """The quote shows the price the next periods will be charged. Each row
    is a price, the day it takes effect and the day it was announced, in
    days from today."""
    today = billing.paris_today(now)
    for amount_cents, effective, announced in rows:
        async_session.add(
            Price(
                rhythm=Rhythm.MONTHLY,
                amount_cents=amount_cents,
                effective_on=today + timedelta(days=effective),
                announced_at=now + timedelta(days=announced),
            )
        )

    await async_session.commit()
    plan = await billing.quote(
        async_session, read_only_band.fanfare, Rhythm.MONTHLY, now
    )
    assert plan.amount_cents == current
    if upcoming is None:
        assert plan.next_amount_cents is None
    else:
        assert plan.next_amount_cents == upcoming[0]
        assert plan.next_price_on == today + timedelta(days=upcoming[1])


async def test_the_amount_due_is_the_amount_taken_back(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A period charged back after the next one went out at a new price is
    paid at its own price."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (first,) = await payments(async_session)
    await settle(mollie_fake, first, "paid")
    await report(async_session, mollie_webhooks, now)
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=billing.paris_today(now),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()
    later = day_start(subscription.next_due_on) + timedelta(hours=8)
    await billing.run_billing(async_session, later)
    await settle(mollie_fake, first, "chargeback")
    await report(async_session, mollie_webhooks, later)
    assert subscription.status is SubscriptionStatus.PAST_DUE

    await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, later
    )
    *_, second, due = await payments(async_session)
    assert second.amount_cents == 1200
    assert due.kind is PaymentKind.AMOUNT_DUE
    assert due.amount_cents == MONTHLY
    assert due.period_start == first.period_start


async def test_the_amount_due_is_the_last_payment_that_failed(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A first debit failed and was paid, then a period at a new price was
    taken back: the band owes the later one."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (first,) = await payments(async_session)
    await settle(mollie_fake, first, "failed")
    await report(async_session, mollie_webhooks, now)
    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.ACTIVE
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=billing.paris_today(now),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()
    later = day_start(subscription.next_due_on) + timedelta(hours=8)
    await billing.run_billing(async_session, later)
    second = (await payments(async_session))[-1]
    assert second.amount_cents == 1200
    await settle(mollie_fake, second, "chargeback")
    await report(async_session, mollie_webhooks, later)
    assert subscription.status is SubscriptionStatus.PAST_DUE

    await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, later
    )

    due = (await payments(async_session))[-1]
    assert due.kind is PaymentKind.AMOUNT_DUE
    assert due.amount_cents == 1200
    assert due.period_start == second.period_start


async def test_a_band_being_deleted_takes_no_payment(
    async_session, read_only_band, now
):
    """Neither a subscription nor a year by transfer."""
    read_only_band.fanfare.deletion_requested_at = now
    for call in (
        billing.quote(async_session, read_only_band.fanfare, Rhythm.MONTHLY, now),
        billing.pay_year_by_transfer(
            async_session,
            read_only_band.fanfare,
            read_only_band.user,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        ),
    ):
        with pytest.raises(BillingError) as refused:
            await call

        assert refused.value.refusal is Refusal.BAND_BEING_DELETED


async def test_the_board_sees_whether_cancelling_ends_now(
    async_session, free_band, read_only_band, now, mollie_fake, mollie_webhooks
):
    """With nothing paid or a refund, now; with a period on its way, at its
    end. The board also sees until when the band would stay open."""
    await subscribe_debit(async_session, free_band, now)
    view = await billing.overview(async_session, free_band.fanfare, now)
    assert view.cancel_ends_now
    free_end = add_months(free_band.fanfare.created_at, 6)
    assert view.cover_if_cancelled == Cover(CoverState.FREE, free_end)

    subscription = await subscribe_debit(async_session, read_only_band, now)
    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert not view.cancel_refunds
    assert not view.cancel_ends_now
    assert view.cover_if_cancelled == Cover(
        CoverState.COVERED, day_start(subscription.next_due_on)
    )

    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await report(async_session, mollie_webhooks, now)
    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert view.cancel_refunds
    assert view.cancel_ends_now
    assert view.cover_if_cancelled == Cover(CoverState.READ_ONLY, None)


async def test_a_first_payment_taken_back_is_not_refunded(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The bank already gave the money back."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await report(async_session, mollie_webhooks, now)
    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert view.cancel_refunds

    await settle(mollie_fake, debit, "chargeback")
    await report(async_session, mollie_webhooks, now)
    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert not view.cancel_refunds
    assert view.amount_due_cents == MONTHLY
    await billing.cancel(async_session, subscription, now)
    assert subscription.end_reason is EndReason.CANCELLED
    assert debit.refunded_at is None


async def test_no_price_no_subscription(async_session, read_only_band, now):
    """Billing needs its prices."""
    await async_session.execute(delete(Price))
    await async_session.commit()
    with pytest.raises(BillingError) as refused:
        await billing.quote(async_session, read_only_band.fanfare, Rhythm.MONTHLY, now)

    assert refused.value.refusal is Refusal.NOT_LAUNCHED


async def test_a_demo_band_is_never_billed(async_session, free_band, now):
    """No subscription for a band full of made-up content."""
    free_band.fanfare.demo_owner_id = free_band.user.id
    for call in (
        billing.quote(async_session, free_band.fanfare, Rhythm.MONTHLY, now),
        billing.pay_year_by_transfer(
            async_session,
            free_band.fanfare,
            free_band.user,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        ),
    ):
        with pytest.raises(BillingError) as refused:
            await call

        assert refused.value.refusal is Refusal.DEMO_BAND


async def test_nothing_is_billed_before_the_launch(
    async_session, free_band, now, monkeypatch
):
    """Before the launch, every band is covered for free."""
    monkeypatch.setattr(settings, "billing_launch_date", None)
    for call in (
        billing.quote(async_session, free_band.fanfare, Rhythm.MONTHLY, now),
        billing.pay_year_by_transfer(
            async_session,
            free_band.fanfare,
            free_band.user,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        ),
    ):
        with pytest.raises(BillingError) as refused:
            await call

        assert refused.value.refusal is Refusal.NOT_LAUNCHED

    await billing.run_billing(async_session, now)


async def test_a_band_covered_with_no_end_cannot_subscribe(
    async_session, free_band, now
):
    """A band the team covers for good has nothing to pay."""
    await offer_without_end(async_session, free_band.fanfare, None, now)
    with pytest.raises(BillingError) as refused:
        await billing.quote(async_session, free_band.fanfare, Rhythm.MONTHLY, now)

    assert refused.value.refusal is Refusal.ALREADY_COVERED


async def test_a_card_checked_starts_the_subscription_when_the_free_months_end(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """The card is checked with 0 €, and the paid cover follows the free
    months without a gap."""
    url = await billing.subscribe_by_card(
        async_session,
        free_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    subscription = await billing.open_subscription(async_session, free_band.fanfare.id)
    assert subscription is not None
    assert subscription.status is SubscriptionStatus.PENDING
    (check,) = await payments(async_session)
    assert check.kind is PaymentKind.VERIFICATION
    assert check.amount_cents == 0
    assert check.status is PaymentStatus.OPEN
    terms = await async_session.get(TermsAcceptance, subscription.terms_acceptance_id)
    assert terms.terms_version == billing.SALES_TERMS_VERSION

    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    assert subscription.status is SubscriptionStatus.ACTIVE
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    assert mandate.method is MandateMethod.CARD
    assert mandate.card_last4 == "4242"
    assert mandate.ip == CONSENT.ip
    free_end = add_months(free_band.fanfare.created_at, 6)
    assert (await subscription_cover(async_session, subscription)).starts_at == free_end
    assert subscription.next_due_on == billing.paris_today(free_end)
    cover = await band_cover(async_session, free_band.fanfare, now)
    assert cover.state is CoverState.FREE
    assert cover.until is None


async def test_a_read_only_band_opens_once_its_card_payment_succeeds(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The first period is paid on Mollie's page, and the band opens."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    (first,) = await payments(async_session)
    assert first.kind is PaymentKind.FIRST
    assert first.amount_cents == MONTHLY
    assert first.status is PaymentStatus.PAID
    assert subscription.next_due_on == first.period_end
    cover = await band_cover(async_session, read_only_band.fanfare, now)
    assert cover.state is CoverState.COVERED


async def test_a_first_card_payment_reported_again_changes_nothing(
    async_session, read_only_band, now, mollie_fake, mollie_app, mollie_webhooks
):
    """Mollie sends the webhook of a paid first payment again: it is not
    refunded as paid twice, and the band keeps one cover and one invoice."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    (first,) = await payments(async_session)
    due = subscription.next_due_on
    notices = await all_rows(async_session, BillingNotice)
    assert len(await all_rows(async_session, Invoice)) == 1

    later = now + timedelta(hours=1)
    await billing.handle_webhook(async_session, first.mollie_payment_id, later)

    assert first.refunded_at is None
    assert refunds(mollie_app) == []
    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.next_due_on == due
    assert len(await all_rows(async_session, BandCover)) == 1
    assert len(await all_rows(async_session, Invoice)) == 1
    assert len(await all_rows(async_session, BillingNotice)) == len(notices)


async def test_a_refused_card_leaves_room_for_another_try(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The board can try again, with the same subscription."""
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url, "failed")
    await report(async_session, mollie_webhooks, now)
    first = await billing.open_subscription(async_session, read_only_band.fanfare.id)
    assert first.status is SubscriptionStatus.PENDING

    again = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    assert again.id == first.id
    assert again.status is SubscriptionStatus.ACTIVE
    assert [p.status for p in await payments(async_session)] == [
        PaymentStatus.FAILED,
        PaymentStatus.PAID,
    ]


async def test_a_band_subscribes_once(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A band with a subscription that holds cannot subscribe again."""
    await subscribe_card(async_session, free_band, now, mollie_fake, mollie_webhooks)
    with pytest.raises(BillingError) as refused:
        await subscribe_debit(async_session, free_band, now)

    assert refused.value.refusal is Refusal.ALREADY_SUBSCRIBED


async def test_a_first_payment_paid_twice_is_refunded(
    async_session, read_only_band, now, mollie_fake, mollie_app, mollie_webhooks
):
    """Two pages paid in two tabs: the second payment goes back in full."""
    first_url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    second_url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, first_url)
    await pay(mollie_fake, second_url)
    await report(async_session, mollie_webhooks, now)

    first, second = await payments(async_session)
    assert first.refunded_at is None
    assert second.refunded_at == now
    assert refunds(mollie_app) == [(second.mollie_payment_id, "10.00")]


async def test_mollie_refusing_a_payment_marks_it_failed(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """The row says why, and the board sees the refusal."""

    async def refuse(**_kwargs):
        """Refuse as Mollie would."""
        raise MollieError("The amount is too high", status=422, field="amount")

    monkeypatch.setattr(mollie, "create_payment", refuse)
    with pytest.raises(BillingError) as refused:
        await billing.subscribe_by_card(
            async_session,
            read_only_band.fanfare,
            read_only_band.user,
            Rhythm.MONTHLY,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        )

    assert refused.value.refusal is Refusal.PAYMENT_REFUSED
    (payment,) = await payments(async_session)
    assert payment.status is PaymentStatus.FAILED
    assert payment.failure_reason == "The amount is too high"


async def test_the_board_back_from_mollie_does_not_wait_for_the_webhook(
    async_session, read_only_band, now, mollie_fake
):
    """The payment is read again from Mollie: the band opens at once."""
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url)
    (first,) = await payments(async_session)
    assert first.status is PaymentStatus.OPEN

    await billing.check_checkout(async_session, read_only_band.fanfare, now)
    assert first.status is PaymentStatus.PAID
    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert view.subscription is not None
    assert view.subscription.status is SubscriptionStatus.ACTIVE


async def test_nothing_to_check_without_a_payment_on_its_way(
    async_session, read_only_band, now, monkeypatch
):
    """Mollie is not asked."""

    async def unexpected(*_args):
        """Fail the test if Mollie is asked."""
        raise AssertionError("Mollie was asked")

    monkeypatch.setattr(mollie, "get_payment", unexpected)
    await billing.check_checkout(async_session, read_only_band.fanfare, now)


async def test_mollie_out_of_reach_leaves_the_checkout_waiting(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """The board can ask again."""
    await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )

    async def silent(*_args):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "get_payment", silent)
    with pytest.raises(BillingError) as refused:
        await billing.check_checkout(async_session, read_only_band.fanfare, now)

    assert refused.value.refusal is Refusal.PAYMENT_UNAVAILABLE
    (first,) = await payments(async_session)
    assert first.status is PaymentStatus.OPEN


async def test_a_mandate_out_of_reach_leaves_the_checkout_waiting(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """Mollie answers for the payment, not for its card: the board can ask
    again."""
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url)

    async def silent(*_args):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "get_mandate", silent)
    with pytest.raises(BillingError) as refused:
        await billing.check_checkout(async_session, read_only_band.fanfare, now)

    assert refused.value.refusal is Refusal.PAYMENT_UNAVAILABLE


async def test_a_transfer_is_not_read_again(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """It takes days: its webhook tells."""
    await billing.pay_year_by_transfer(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )

    async def unexpected(*_args):
        """Fail the test if Mollie is asked."""
        raise AssertionError("Mollie was asked")

    monkeypatch.setattr(mollie, "get_payment", unexpected)
    await billing.check_checkout(async_session, read_only_band.fanfare, now)


async def test_a_card_refused_before_a_debit_says_nothing(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The band went on with a direct debit: the refused card is old news."""
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url, "failed")
    await report(async_session, mollie_webhooks, now)
    await subscribe_debit(async_session, read_only_band, now + timedelta(minutes=1))

    view = await billing.overview(async_session, read_only_band.fanfare, now)
    assert view.checkout is None


async def test_cancelling_again_changes_nothing_after_a_chargeback(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Cancelled, then behind: the board sees that cancelling again would
    not end it now."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await report(async_session, mollie_webhooks, now)
    later = now + timedelta(days=20)
    await billing.cancel(async_session, subscription, later)
    await settle(mollie_fake, debit, "chargeback")
    await report(async_session, mollie_webhooks, later)
    assert subscription.status is SubscriptionStatus.PAST_DUE

    view = await billing.overview(async_session, read_only_band.fanfare, later)
    assert not view.cancel_ends_now


async def test_the_band_signs_again_on_its_last_account(
    async_session, free_band, now, mollie_fake
):
    """The IBAN comes from Mollie; a mandate revoked over 13 months ago is
    not offered any more."""
    band, user = free_band.fanfare.id, free_band.user.id
    with pytest.raises(BillingError) as refused:
        await billing.same_account(async_session, band, user, now)

    assert refused.value.refusal is Refusal.NO_ACCOUNT_TO_REUSE

    subscription = await subscribe_debit(async_session, free_band, now)
    assert await billing.same_account(async_session, band, user, now) == (
        "Brass Band",
        IBAN,
    )

    await billing.cancel(async_session, subscription, now)
    later = add_months(now, 13) + timedelta(days=1)
    assert await billing.last_account(async_session, band, user, later) is None


async def test_only_its_signer_uses_an_account_again(
    async_session, free_band, now, mollie_fake
):
    """Another board member cannot sign a mandate on someone else's
    account."""
    await subscribe_debit(async_session, free_band, now)
    other = UserFactory()
    async_session.add(other)
    await async_session.commit()

    found = await billing.last_account(
        async_session, free_band.fanfare.id, other.id, now
    )
    assert found is None


@pytest.mark.parametrize(
    ("answer", "refusal"),
    [
        (MollieError("Mollie did not answer"), Refusal.PAYMENT_UNAVAILABLE),
        (MollieError("Bad Gateway", status=502), Refusal.PAYMENT_UNAVAILABLE),
        (MollieError("Too many requests", status=429), Refusal.PAYMENT_UNAVAILABLE),
        (MollieError("Forbidden", status=403), Refusal.PAYMENT_REFUSED),
        (MollieError("Gone", status=410), Refusal.NO_ACCOUNT_TO_REUSE),
        (None, Refusal.NO_ACCOUNT_TO_REUSE),
    ],
    ids=[
        "out of reach",
        "mollie down",
        "too busy",
        "refused",
        "mandate gone",
        "no account",
    ],
)
async def test_the_last_account_can_be_out_of_reach(
    async_session, free_band, now, mollie_fake, monkeypatch, answer, refusal
):
    """Mollie does not answer, or has no IBAN for the mandate."""
    await subscribe_debit(async_session, free_band, now)

    async def account(*_args):
        """Answer as Mollie would."""
        if isinstance(answer, Exception):
            raise answer

        return answer

    monkeypatch.setattr(mollie, "mandate_account", account)
    with pytest.raises(BillingError) as refused:
        await billing.same_account(
            async_session, free_band.fanfare.id, free_band.user.id, now
        )

    assert refused.value.refusal is refusal


async def test_mollie_out_of_reach_leaves_the_row_waiting(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """Nothing is marked failed: Mollie may have created the payment."""

    async def silent(**_kwargs):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_customer", silent)
    with pytest.raises(BillingError) as refused:
        await billing.subscribe_by_card(
            async_session,
            read_only_band.fanfare,
            read_only_band.user,
            Rhythm.MONTHLY,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        )

    assert refused.value.refusal is Refusal.PAYMENT_UNAVAILABLE


async def test_a_signed_mandate_opens_a_read_only_band_at_once(
    async_session, read_only_band, now, mollie_fake
):
    """The first debit leaves at once, and the band does not wait for it."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    assert subscription.status is SubscriptionStatus.ACTIVE
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    assert mandate.method is MandateMethod.DIRECT_DEBIT
    assert mandate.holder_name == "Brass Band"
    assert mandate.iban_last4 == "0000"
    assert mandate.reference.startswith("FANFARON-")
    assert mandate.mandate_text_version == billing.MANDATE_TEXT_VERSION
    assert mandate.ip == CONSENT.ip
    (debit,) = await payments(async_session)
    assert debit.kind is PaymentKind.RECURRING
    assert debit.status is PaymentStatus.PENDING
    assert subscription.next_due_on == debit.period_end
    cover = await band_cover(async_session, read_only_band.fanfare, now)
    assert cover.state is CoverState.COVERED


async def test_an_invalid_iban_is_refused(async_session, free_band, now, mollie_fake):
    """The form shows the refusal on the IBAN field."""
    with pytest.raises(BillingError) as refused:
        await billing.subscribe_by_direct_debit(
            async_session,
            free_band.fanfare,
            free_band.user,
            Rhythm.MONTHLY,
            INVOICEE,
            CONSENT,
            "A",
            "NL00INGB0000000000",
            now,
        )

    assert refused.value.refusal is Refusal.INVALID_IBAN


async def test_a_mandate_refused_for_another_reason(
    async_session, free_band, now, mollie_fake, monkeypatch
):
    """A refusal on another field is a plain refusal."""

    async def refuse(**_kwargs):
        """Refuse as Mollie would."""
        raise MollieError("Bad name", status=422, field="consumerName")

    monkeypatch.setattr(mollie, "create_direct_debit_mandate", refuse)
    with pytest.raises(BillingError) as refused:
        await subscribe_debit(async_session, free_band, now)

    assert refused.value.refusal is Refusal.PAYMENT_REFUSED


async def test_the_daily_job_charges_a_due_direct_debit(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A due period is charged once, and the next due day moves on."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    later = day_start(due) + timedelta(hours=8)
    await billing.run_billing(async_session, later)
    await billing.run_billing(async_session, later)

    (debit,) = await payments(async_session)
    assert debit.period_start == due
    assert debit.status is PaymentStatus.PENDING
    assert (
        subscription.next_due_on
        == add_months(datetime.combine(due, datetime.min.time()), 1).date()
    )


async def test_a_failed_debit_leaves_14_days_then_ends(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """After a failed debit the cover lasts 14 days, then the subscription
    ends and its mandate is revoked."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)

    assert subscription.status is SubscriptionStatus.PAST_DUE
    assert subscription.past_due_on == due
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at == day_start(due) + billing.GRACE

    await billing.run_billing(async_session, day_start(due) + timedelta(days=13))
    assert subscription.status is SubscriptionStatus.PAST_DUE
    await billing.run_billing(
        async_session, day_start(due) + timedelta(days=14, hours=8)
    )
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.LAPSED
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    assert mandate.status is MandateStatus.REVOKED


async def test_a_card_is_charged_at_once(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A recurring card payment is paid on the spot."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    second = (await payments(async_session))[-1]
    assert second.kind is PaymentKind.RECURRING
    assert second.status is PaymentStatus.PAID
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    assert mandate.last_used_at is not None


async def test_a_debit_mollie_refuses_is_a_failure(
    async_session, free_band, now, mollie_fake
):
    """A mandate revoked at Mollie behind the app's back gives a failed
    payment, not a silent skip."""
    subscription = await subscribe_debit(async_session, free_band, now)
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    await mollie.revoke_mandate(mandate.mollie_customer_id, mandate.mollie_mandate_id)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    (debit,) = await payments(async_session)
    assert debit.status is PaymentStatus.FAILED
    assert subscription.status is SubscriptionStatus.PAST_DUE


@pytest.mark.parametrize("status", [429, 500, 503])
async def test_a_debit_mollie_cannot_take_waits_for_the_next_run(
    async_session, free_band, now, mollie_fake, monkeypatch, status
):
    """A Mollie outage on the due day is no refusal: the band does not fall
    behind and the board is not told the payment failed."""
    subscription = await subscribe_debit(async_session, free_band, now)

    async def unavailable(**_kwargs):
        """Answer as Mollie does when it cannot take the call."""
        raise MollieError("Service unavailable", status=status)

    monkeypatch.setattr(mollie, "create_payment", unavailable)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    (debit,) = await payments(async_session)
    assert debit.status is PaymentStatus.CREATING
    assert subscription.status is SubscriptionStatus.ACTIVE


async def test_a_lost_answer_is_found_the_next_day(
    async_session, free_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """Mollie created the payment, but its answer was lost: the job finds it."""
    subscription = await subscribe_debit(async_session, free_band, now)
    create = mollie.create_payment

    async def lose(**kwargs):
        """Create the payment, then lose the answer."""
        await create(**kwargs)
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", lose)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    (debit,) = await payments(async_session)
    assert debit.status is PaymentStatus.CREATING

    monkeypatch.setattr(mollie, "create_payment", create)
    await billing.run_billing(async_session, datetime.now(UTC) + timedelta(hours=1))
    assert debit.status is PaymentStatus.PENDING
    assert debit.mollie_payment_id is not None
    assert len(await payments(async_session)) == 1


async def test_a_payment_mollie_never_received_is_charged_again(
    async_session, free_band, now, mollie_fake, monkeypatch
):
    """The period goes back to the subscription and is charged again."""
    subscription = await subscribe_debit(async_session, free_band, now)
    create = mollie.create_payment

    async def silent(**_kwargs):
        """Fail as a network would, before Mollie got the call."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", silent)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    monkeypatch.setattr(mollie, "create_payment", create)
    later = max(
        day_start(due) + timedelta(hours=9), datetime.now(UTC) + timedelta(hours=1)
    )
    await billing.run_billing(async_session, later)

    lost, again = await payments(async_session)
    assert lost.status is PaymentStatus.FAILED
    assert lost.failure_reason == "Mollie never received it"
    assert again.period_start == due
    assert again.status is PaymentStatus.PENDING


async def test_a_lost_row_waits_while_mollie_is_out_of_reach(
    async_session, free_band, now, mollie_fake, monkeypatch
):
    """The job tries again the next day rather than guess."""
    subscription = await subscribe_debit(async_session, free_band, now)

    async def silent(*_args, **_kwargs):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", silent)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    monkeypatch.setattr(mollie, "find_payment", silent)
    await billing.run_billing(async_session, datetime.now(UTC) + timedelta(hours=1))
    (debit,) = await payments(async_session)
    assert debit.status is PaymentStatus.CREATING


async def test_a_disputed_payment_counts_as_a_failure(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A chargeback leaves 14 days to pay, and the mandate is gone."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await settle(mollie_fake, debit, "chargeback")
    await report(async_session, mollie_webhooks, now)

    assert debit.charged_back_at == now
    assert debit.status is PaymentStatus.PAID
    assert subscription.status is SubscriptionStatus.PAST_DUE
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    assert mandate.status is MandateStatus.REVOKED


async def test_a_chargeback_reported_again_keeps_the_14_days(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A later webhook for the same chargeback does not restart the 14 days
    to pay, and tells the board nothing new."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await settle(mollie_fake, debit, "chargeback")
    await report(async_session, mollie_webhooks, now)
    past_due_on = subscription.past_due_on
    ends_at = (await subscription_cover(async_session, subscription)).ends_at
    notices = await all_rows(async_session, BillingNotice)

    later = now + timedelta(days=3)
    await billing.handle_webhook(async_session, debit.mollie_payment_id, later)

    assert debit.charged_back_at == now
    assert subscription.past_due_on == past_due_on
    assert (await subscription_cover(async_session, subscription)).ends_at == ends_at
    assert len(await all_rows(async_session, BillingNotice)) == len(notices)


async def test_the_board_pays_the_amount_due_with_a_new_card(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The amount due is paid by card, and the card charges the next
    payments."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    old_mandate_id = subscription.mandate_id
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)

    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.past_due_on is None
    assert (await subscription_cover(async_session, subscription)).ends_at is None
    new = await async_session.get(Mandate, subscription.mandate_id)
    assert new.method is MandateMethod.CARD
    old = await async_session.get(Mandate, old_mandate_id)
    assert old.status is MandateStatus.REVOKED


async def test_nothing_due_nothing_to_pay(async_session, free_band, now, mollie_fake):
    """The amount due page needs a failed payment."""
    subscription = await subscribe_debit(async_session, free_band, now)
    with pytest.raises(BillingError) as refused:
        await billing.pay_amount_due(
            async_session, subscription, free_band.user, BACK, now
        )

    assert refused.value.refusal is Refusal.NOTHING_DUE


async def test_an_amount_due_paid_after_the_end_is_refunded(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Paid too late, once the subscription ended: the money goes back."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await billing.run_billing(async_session, now + billing.GRACE + timedelta(days=1))
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    late = (await payments(async_session))[-1]
    assert late.kind is PaymentKind.AMOUNT_DUE
    assert late.refunded_at == now


async def test_a_new_card_replaces_the_mandate(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """The board changes the way to pay without cancelling."""
    subscription = await subscribe_debit(async_session, free_band, now)
    old_mandate_id = subscription.mandate_id
    other = UserFactory()
    async_session.add(other)
    await async_session.commit()

    url = await billing.change_card(async_session, subscription, other, BACK, now)
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    assert subscription.mandate_id != old_mandate_id
    assert subscription.payer_user_id == other.id
    old = await async_session.get(Mandate, old_mandate_id)
    assert old.status is MandateStatus.REVOKED
    profile = (await async_session.execute(select(BillingProfile))).scalars().one()
    assert profile.email == other.email


async def test_a_payer_without_an_address_leaves_the_invoices_where_they_go(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A board member who dropped their address after entering the card: the
    invoices still go to the address the band has."""
    subscription = await subscribe_debit(async_session, free_band, now)
    other = UserFactory()
    async_session.add(other)
    await async_session.commit()

    url = await billing.change_card(async_session, subscription, other, BACK, now)
    other.email = None
    await async_session.commit()
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    assert subscription.payer_user_id == other.id
    profile = (await async_session.execute(select(BillingProfile))).scalars().one()
    assert profile.email == free_band.user.email


async def test_the_person_who_pays_needs_an_e_mail_address(
    async_session, read_only_band, now, mollie_fake
):
    """Mollie sends the invoices by e-mail: nobody pays without an address."""
    read_only_band.user.email = None
    await async_session.commit()
    with pytest.raises(BillingError) as refused:
        await subscribe_debit(async_session, read_only_band, now)

    assert refused.value.refusal is Refusal.EMAIL_REQUIRED
    with pytest.raises(BillingError) as refused:
        await billing.pay_year_by_transfer(
            async_session,
            read_only_band.fanfare,
            read_only_band.user,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        )

    assert refused.value.refusal is Refusal.EMAIL_REQUIRED


async def test_a_payment_whose_webhook_got_lost_is_read_again(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Mollie stops calling a webhook that does not answer. Two days on, the
    daily job reads the payment again."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    [debit] = await payments(async_session, subscription.id)
    await settle(mollie_fake, debit, "paid")
    mollie_webhooks.clear()

    await billing.run_billing(async_session, now + timedelta(days=1))
    assert debit.status is PaymentStatus.PENDING

    await billing.run_billing(async_session, now + timedelta(days=3))
    assert debit.status is PaymentStatus.PAID


async def test_invoicing_failing_leaves_the_rest_of_the_job_done(
    async_session, now, monkeypatch, caplog
):
    """The invoices are the job's last step: their failure is logged."""

    async def broken(_session, _now):
        """Fail as Mollie out of reach would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(billing.invoicing, "run_invoicing", broken)
    with caplog.at_level(logging.ERROR):
        await billing.run_billing(async_session, now)

    assert "invoicing failed" in caplog.text


async def test_a_card_checked_before_the_current_mandate_is_ignored(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A page left open, paid after the board signed a mandate, changes
    nothing."""
    subscription = await subscribe_card(
        async_session, free_band, now, mollie_fake, mollie_webhooks
    )
    url = await billing.change_card(
        async_session, subscription, free_band.user, BACK, now
    )
    mandate = await billing.change_to_direct_debit(
        async_session, subscription, free_band.user, "Brass Band", IBAN, CONSENT.ip, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    assert subscription.mandate_id == mandate.id


async def test_a_way_to_pay_changes_only_while_the_subscription_holds(
    async_session, free_band, now, mollie_fake
):
    """A cancelled subscription keeps the way it pays."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await billing.cancel(async_session, subscription, now)
    with pytest.raises(BillingError) as refused:
        await billing.change_card(
            async_session, subscription, free_band.user, BACK, now
        )

    assert refused.value.refusal is Refusal.NOT_SUBSCRIBED


async def test_a_year_by_transfer_follows_the_cover(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """The year starts when the free months end."""
    url = await billing.pay_year_by_transfer(
        async_session, free_band.fanfare, free_band.user, INVOICEE, CONSENT, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)

    (cover,) = (await async_session.execute(select(BandCover))).scalars().all()
    free_end = add_months(free_band.fanfare.created_at, 6)
    assert cover.source is CoverSource.TRANSFER
    assert cover.starts_at == free_end
    assert cover.ends_at == add_months(free_end, 12)


async def test_a_year_by_transfer_reported_again_covers_one_year(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """Mollie sends the webhook of a paid transfer again: the band still has
    one year of cover and one invoice."""
    url = await billing.pay_year_by_transfer(
        async_session, free_band.fanfare, free_band.user, INVOICEE, CONSENT, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    (payment,) = await payments(async_session)

    later = now + timedelta(hours=1)
    await billing.handle_webhook(async_session, payment.mollie_payment_id, later)

    (cover,) = await all_rows(async_session, BandCover)
    free_end = add_months(free_band.fanfare.created_at, 6)
    assert cover.ends_at == add_months(free_end, 12)
    assert len(await all_rows(async_session, Invoice)) == 1


async def test_a_year_by_transfer_costs_the_price_of_its_first_day(
    async_session, free_band, now, mollie_fake
):
    """The price quoted for the year, not the price of the day it is paid."""
    async_session.add(
        Price(
            rhythm=Rhythm.YEARLY,
            amount_cents=12000,
            effective_on=billing.paris_today(now) + timedelta(days=1),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()
    plan = await billing.quote(async_session, free_band.fanfare, Rhythm.YEARLY, now)

    await billing.pay_year_by_transfer(
        async_session, free_band.fanfare, free_band.user, INVOICEE, CONSENT, BACK, now
    )
    (payment,) = await payments(async_session)
    assert payment.amount_cents == plan.amount_cents == 12000


async def test_a_year_by_transfer_opens_a_read_only_band(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A read-only band is covered from the day the money comes."""
    url = await billing.pay_year_by_transfer(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    (cover,) = (await async_session.execute(select(BandCover))).scalars().all()
    assert cover.starts_at == now


async def test_a_year_by_transfer_pushes_a_subscription_back(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A subscription pays its next payment a year later."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    url = await billing.pay_year_by_transfer(
        async_session, free_band.fanfare, free_band.user, INVOICEE, CONSENT, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    assert subscription.next_due_on == anchored_due(due, subscription.anchor_day, 12)


async def test_cancelling_within_14_days_refunds_the_first_payment(
    async_session, read_only_band, now, mollie_fake, mollie_app, mollie_webhooks
):
    """The first payment goes back in full (Code de la consommation
    L. 221-28), the subscription ends now, and the band is read-only again."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    await billing.cancel(async_session, subscription, now)

    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.REFUNDED
    (first,) = await payments(async_session)
    assert first.refunded_at == now
    assert refunds(mollie_app) == [(first.mollie_payment_id, "10.00")]
    later = now + timedelta(seconds=1)
    assert (await band_cover(async_session, read_only_band.fanfare, later)).state is (
        CoverState.READ_ONLY
    )


async def test_a_refund_mollie_refuses_keeps_the_subscription(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """The board sees the refusal and can try again."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )

    async def refuse(*_args, **_kwargs):
        """Refuse as Mollie would."""
        raise MollieError("No", status=422)

    monkeypatch.setattr(mollie, "refund_payment", refuse)
    with pytest.raises(BillingError):
        await billing.cancel(async_session, subscription, now)

    assert subscription.status is SubscriptionStatus.ACTIVE


async def test_cancelling_later_keeps_the_period_paid(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The cover lasts to the next due day, then the job ends the
    subscription."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    await billing.cancel(async_session, subscription, later)
    await billing.cancel(async_session, subscription, later)

    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.cancelled_at == later
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at == day_start(subscription.next_due_on)

    await billing.run_billing(
        async_session, day_start(subscription.next_due_on) + timedelta(hours=8)
    )
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.CANCELLED
    assert len(await payments(async_session)) == 1


@pytest.mark.parametrize("past_due", [False, True])
async def test_cancelling_with_nothing_paid_or_past_due_ends_now(
    async_session,
    free_band,
    read_only_band,
    now,
    mollie_fake,
    mollie_webhooks,
    past_due,
):
    """Nothing to keep: the subscription ends at once."""
    if past_due:
        subscription = await subscribe_debit(async_session, read_only_band, now)
        (debit,) = await payments(async_session)
        await settle(mollie_fake, debit, "failed")
        await report(async_session, mollie_webhooks, now)
    else:
        subscription = await subscribe_debit(async_session, free_band, now)

    await billing.cancel(async_session, subscription, now)
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.CANCELLED
    with pytest.raises(BillingError) as refused:
        await billing.cancel(async_session, subscription, now)

    assert refused.value.refusal is Refusal.NOT_SUBSCRIBED


async def test_a_pending_subscription_is_dropped_after_a_day(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A card never entered: the subscription ends, unless a page is still
    open."""
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    subscription = await billing.open_subscription(
        async_session, read_only_band.fanfare.id
    )
    later = now + billing.ABANDONED_AFTER + timedelta(hours=1)
    await billing.run_billing(async_session, later)
    assert subscription.status is SubscriptionStatus.PENDING

    await pay(mollie_fake, url, "expired")
    await report(async_session, mollie_webhooks, now)
    await billing.run_billing(async_session, later)
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.ABANDONED


async def test_deleting_the_band_ends_its_subscription(
    async_session, free_band, now, mollie_fake
):
    """No band, nothing to pay."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await billing.end_for_band_deletion(async_session, free_band.fanfare, now)
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.BAND_DELETED
    await billing.end_for_band_deletion(async_session, free_band.fanfare, now)


async def test_deleting_the_band_keeps_the_period_paid(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The board may cancel the deletion: no payment comes after, but the
    period paid stays covered."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    await billing.end_for_band_deletion(async_session, read_only_band.fanfare, later)
    await billing.end_for_band_deletion(async_session, read_only_band.fanfare, now)

    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.cancelled_at == later
    assert subscription.end_reason is EndReason.BAND_DELETED
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at == day_start(subscription.next_due_on)


async def test_cancelling_a_band_being_deleted_still_refunds_within_14_days(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The deletion request does not take the refund away."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    await billing.end_for_band_deletion(async_session, read_only_band.fanfare, now)
    await billing.cancel(async_session, subscription, now)

    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.REFUNDED
    (first,) = await payments(async_session)
    assert first.refunded_at == now


async def test_a_cancelled_subscription_can_be_resumed(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Before the period paid ends, the payments go on as before."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    await billing.cancel(async_session, subscription, later)
    await billing.resume(async_session, subscription, later)
    await billing.resume(async_session, subscription, later)

    assert subscription.cancelled_at is None
    assert subscription.end_reason is None
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at is None

    await billing.run_billing(
        async_session, day_start(subscription.next_due_on) + timedelta(hours=8)
    )
    assert subscription.status is SubscriptionStatus.ACTIVE
    assert len(await payments(async_session)) == 2


@pytest.mark.parametrize("hours", [1, -1])
async def test_resuming_after_a_cover_that_ends_off_midnight(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, hours
):
    """A cover can end an hour off midnight, once summer time has changed
    since it started. The next payment is still the day it ends."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    due = subscription.next_due_on
    after = anchored_due(due, subscription.anchor_day, 1)
    await billing.cancel(async_session, subscription, later)
    async_session.add(
        BandCover(
            fanfare_id=read_only_band.fanfare.id,
            source=CoverSource.GIFT,
            starts_at=day_start(due),
            ends_at=day_start(after) + timedelta(hours=hours),
        )
    )
    await async_session.commit()

    await billing.resume(async_session, subscription, later)
    assert subscription.next_due_on == after


async def test_a_band_being_deleted_resumes_once_the_deletion_is_cancelled(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Resuming waits for the board to take the deletion back."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    fanfare = read_only_band.fanfare
    fanfare.deletion_requested_at = later
    await billing.end_for_band_deletion(async_session, fanfare, later)
    with pytest.raises(BillingError) as refused:
        await billing.resume(async_session, subscription, later)

    assert refused.value.refusal is Refusal.BAND_BEING_DELETED

    fanfare.deletion_requested_at = None
    await billing.resume(async_session, subscription, later)
    assert subscription.cancelled_at is None


@pytest.mark.parametrize("case", ["ended", "period over", "payer gone", "band gone"])
async def test_a_subscription_resumes_only_while_it_holds(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, case
):
    """Too late once it ended or its period is over. Not either once the
    person who paid closed their account, or the band was deleted."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    if case == "ended":
        await billing.cancel(async_session, subscription, now)
    elif case == "period over":
        await billing.cancel(async_session, subscription, later)
        later = day_start(subscription.next_due_on) + timedelta(hours=1)
    elif case == "payer gone":
        await billing.end_for_payer_deletion(async_session, read_only_band.user, later)
    else:
        await billing.cancel(async_session, subscription, later)
        subscription.fanfare_id = None
        await async_session.commit()

    with pytest.raises(BillingError) as refused:
        await billing.resume(async_session, subscription, later)

    assert refused.value.refusal is Refusal.NOT_SUBSCRIBED


async def test_cancelling_the_deletion_resumes_the_subscription(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The band goes back to how it was before the deletion request."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    fanfare = read_only_band.fanfare
    fanfare.deletion_requested_at = later
    await billing.end_for_band_deletion(async_session, fanfare, later)
    fanfare.deletion_requested_at = None
    await billing.resume_for_band_restored(async_session, fanfare, later)

    assert subscription.cancelled_at is None
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at is None


@pytest.mark.parametrize(
    "case", ["no subscription", "cancelled before", "cancelled after", "too late"]
)
async def test_cancelling_the_deletion_resumes_only_what_it_cancelled(
    async_session,
    free_band,
    read_only_band,
    now,
    mollie_fake,
    mollie_webhooks,
    caplog,
    case,
):
    """A cancellation the board made itself stays, and so does one whose
    period is over."""
    if case == "no subscription":
        await billing.resume_for_band_restored(async_session, free_band.fanfare, now)
        return

    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    fanfare = read_only_band.fanfare
    if case == "cancelled before":
        await billing.cancel(async_session, subscription, later)

    await billing.end_for_band_deletion(async_session, fanfare, later)
    if case == "cancelled after":
        await billing.cancel(async_session, subscription, later)
        assert subscription.end_reason is EndReason.CANCELLED

    if case == "too late":
        later = day_start(subscription.next_due_on) + timedelta(hours=1)

    await billing.resume_for_band_restored(async_session, fanfare, later)
    assert subscription.cancelled_at is not None
    assert ("not resumed" in caplog.text) is (case == "too late")


async def test_a_period_being_paid_is_kept_when_cancelling(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A first debit still on its way counts as paid: the subscription holds
    to the end of its period."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    await billing.cancel(async_session, subscription, now)
    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.cancelled_at == now


async def test_a_period_paid_after_the_end_is_refunded(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The band is gone: the debit that arrives later goes back."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    await end_as_orphan(async_session, subscription, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "paid")
    await report(async_session, mollie_webhooks, now)
    assert debit.status is PaymentStatus.PAID
    assert debit.refunded_at == now


async def test_catching_up_keeps_a_cancellation(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The amount due paid, the subscription still ends with its period."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    await billing.cancel(async_session, subscription, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.PAST_DUE

    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.ACTIVE
    cover = await subscription_cover(async_session, subscription)
    assert cover.ends_at == day_start(subscription.next_due_on)


async def test_resuming_comes_after_a_year_paid_by_transfer(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The year paid while cancelled is not charged again."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    due = subscription.next_due_on
    await billing.cancel(async_session, subscription, later)
    url = await billing.pay_year_by_transfer(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        INVOICEE,
        CONSENT,
        BACK,
        later,
    )
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, later)

    await billing.resume(async_session, subscription, later)
    assert subscription.next_due_on == anchored_due(due, subscription.anchor_day, 12)
    assert (await subscription_cover(async_session, subscription)).ends_at is None


async def test_cover_with_no_end_leaves_nothing_to_resume(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The team offered cover with no end while the subscription was
    cancelled."""
    subscription = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    later = now + billing.WITHDRAWAL + timedelta(days=1)
    await billing.cancel(async_session, subscription, later)
    await offer_without_end(async_session, read_only_band.fanfare, None, later)
    with pytest.raises(BillingError) as refused:
        await billing.resume(async_session, subscription, later)

    assert refused.value.refusal is Refusal.ALREADY_COVERED


async def test_the_payer_closing_their_account_ends_the_subscription(
    async_session, free_band, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A subscription that holds ends with the period paid. One still waiting
    for its card ends now."""
    holding = await subscribe_debit(async_session, free_band, now)
    await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    waiting = await billing.open_subscription(async_session, read_only_band.fanfare.id)

    await billing.end_for_payer_deletion(async_session, free_band.user, now)
    assert holding.status is SubscriptionStatus.ACTIVE
    assert holding.cancelled_at == now
    assert holding.end_reason is EndReason.PAYER_DELETED
    assert waiting.status is SubscriptionStatus.ENDED

    await billing.run_billing(
        async_session, day_start(holding.next_due_on) + timedelta(hours=8)
    )
    assert holding.status is SubscriptionStatus.ENDED
    assert holding.end_reason is EndReason.PAYER_DELETED


async def test_offered_months_push_the_next_payment_back(
    async_session, free_band, now, mollie_fake
):
    """The team's gift moves the next debit, and stays in the history."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    gift = await offer_months(async_session, free_band.fanfare, 2, "Thanks", now)
    assert gift.source is CoverSource.GIFT
    assert gift.starts_at == day_start(due)
    assert subscription.next_due_on == gift.ends_at.astimezone(PARIS).date()
    assert (subscription.next_due_on.month - due.month) % 12 == 2


async def test_offered_months_need_billing_launched(
    async_session, free_band, now, monkeypatch
):
    """Before the launch every band is covered: there is nothing to offer."""
    monkeypatch.setattr(settings, "billing_launch_date", None)
    with pytest.raises(CoverError):
        await offer_months(async_session, free_band.fanfare, 2, None, now)


async def test_a_webhook_for_another_payment_is_left_alone(
    async_session, mollie_fake, now
):
    """Mollie's 404, or a payment that is not the app's, changes nothing."""
    await billing.handle_webhook(async_session, "tr_unknown", now)
    customer = await mollie.create_customer(name="X", email=None, band_id=UUID(int=1))
    await mollie.create_payment(
        payment_id=UUID(int=2),
        sequence=mollie.Sequence.FIRST,
        amount_cents=0,
        description="Not ours",
        customer_id=customer,
        webhook_url=billing.webhook_url(),
        method=mollie.PaymentMethod.CARD,
    )
    other = await mollie.find_payment(customer, UUID(int=2))
    await billing.handle_webhook(async_session, other.id, now)
    assert await payments(async_session) == []


async def test_a_webhook_mollie_cannot_answer_is_retried(
    async_session, monkeypatch, now
):
    """The error reaches Mollie, which calls the webhook again later."""

    async def silent(*_args):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "get_payment", silent)
    with pytest.raises(MollieError):
        await billing.handle_webhook(async_session, "tr_1", now)


def reshape(monkeypatch: pytest.MonkeyPatch, **changes: object) -> None:
    """Make Mollie report its payments with some fields changed."""
    get_payment = mollie.get_payment

    async def changed(mollie_payment_id: str) -> mollie.MolliePayment:
        """The payment as Mollie has it, with the changes."""
        return dataclasses.replace(await get_payment(mollie_payment_id), **changes)

    monkeypatch.setattr(mollie, "get_payment", changed)


async def test_a_mandate_mollie_cannot_revoke_is_left_to_the_team(
    async_session, free_band, now, mollie_fake, monkeypatch, caplog
):
    """The subscription still ends: the app no longer uses the mandate."""
    subscription = await subscribe_debit(async_session, free_band, now)

    async def silent(*_args):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "revoke_mandate", silent)
    await billing.cancel(async_session, subscription, now)
    assert subscription.status is SubscriptionStatus.ENDED
    assert "Could not revoke the Mollie mandate" in caplog.text


async def test_a_card_mollie_already_knows_keeps_its_mandate(
    async_session, free_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """Mollie may give back the mandate the subscription already uses."""
    subscription = await subscribe_card(
        async_session, free_band, now, mollie_fake, mollie_webhooks
    )
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    url = await billing.change_card(
        async_session, subscription, free_band.user, BACK, now
    )
    await pay(mollie_fake, url)
    reshape(monkeypatch, mandate_id=mandate.mollie_mandate_id)
    await report(async_session, mollie_webhooks, now)
    assert subscription.mandate_id == mandate.id
    assert mandate.status is MandateStatus.VALID


async def test_a_card_paid_without_a_mandate_is_logged(
    async_session, free_band, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """The subscription keeps waiting: the team looks into it."""
    url = await billing.subscribe_by_card(
        async_session,
        free_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    await pay(mollie_fake, url)
    reshape(monkeypatch, mandate_id=None)
    await report(async_session, mollie_webhooks, now)
    subscription = await billing.open_subscription(async_session, free_band.fanfare.id)
    assert subscription.status is SubscriptionStatus.PENDING
    assert "was paid without giving a mandate" in caplog.text


async def test_a_card_checked_after_the_end_changes_nothing(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A 0 € check owes nothing back."""
    url = await billing.subscribe_by_card(
        async_session,
        free_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    subscription = await billing.open_subscription(async_session, free_band.fanfare.id)
    await billing.cancel(async_session, subscription, now)
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    (check,) = await payments(async_session)
    assert check.status is PaymentStatus.PAID
    assert check.refunded_at is None
    assert subscription.mandate_id is None


async def test_a_refund_that_fails_is_left_to_the_team(
    async_session,
    read_only_band,
    now,
    mollie_fake,
    mollie_webhooks,
    monkeypatch,
    caplog,
):
    """The extra payment stays to refund by hand."""
    first_url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )
    second_url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
    )

    async def refuse(*_args, **_kwargs):
        """Refuse as Mollie would."""
        raise MollieError("No", status=422)

    monkeypatch.setattr(mollie, "refund_payment", refuse)
    await pay(mollie_fake, first_url)
    await pay(mollie_fake, second_url)
    await report(async_session, mollie_webhooks, now)
    second = (await payments(async_session))[-1]
    assert second.refunded_at is None
    assert "Could not refund the extra payment" in caplog.text


async def test_a_debit_failing_after_the_end_changes_nothing(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The band was deleted: a late failure leaves it ended."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    await end_as_orphan(async_session, subscription, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.BAND_DELETED


async def test_an_amount_due_paid_without_a_mandate_keeps_the_old_one(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """The subscription holds again, charged as before."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    old_mandate_id = subscription.mandate_id
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await pay(mollie_fake, url)
    reshape(monkeypatch, mandate_id=None)
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.ACTIVE
    assert subscription.mandate_id == old_mandate_id


async def test_a_year_paid_for_a_deleted_band_covers_nothing(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """The band is gone: there is nothing left to cover."""
    url = await billing.pay_year_by_transfer(
        async_session, free_band.fanfare, free_band.user, INVOICEE, CONSENT, BACK, now
    )
    (transfer,) = await payments(async_session)
    transfer.fanfare_id = None
    await async_session.commit()
    await pay(mollie_fake, url)
    await report(async_session, mollie_webhooks, now)
    assert (await async_session.execute(select(BandCover))).scalars().all() == []


async def test_a_webhook_before_the_answer_finds_the_row(
    async_session, free_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """Mollie reports a payment whose creation answer was lost: the row's id
    in the metadata finds it."""
    subscription = await subscribe_debit(async_session, free_band, now)
    create = mollie.create_payment

    async def lose(**kwargs):
        """Create the payment, then lose the answer."""
        await create(**kwargs)
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", lose)
    await billing.run_billing(
        async_session, day_start(subscription.next_due_on) + timedelta(hours=8)
    )
    (debit,) = await payments(async_session)
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    remote = await mollie.find_payment(mandate.mollie_customer_id, debit.id)
    await mollie_fake.post(f"/payments/{remote.id}", data={"outcome": "paid"})
    await report(async_session, mollie_webhooks, now)
    assert debit.mollie_payment_id == remote.id
    assert debit.status is PaymentStatus.PAID


async def test_a_webhook_with_metadata_not_ours_is_left_alone(
    async_session, free_band, now, mollie_fake, monkeypatch
):
    """Metadata the app did not write points to no row."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await billing.run_billing(
        async_session, day_start(subscription.next_due_on) + timedelta(hours=8)
    )
    (debit,) = await payments(async_session)
    reshape(monkeypatch, id="tr_other", metadata={"payment": "not a row"})
    await billing.handle_webhook(async_session, debit.mollie_payment_id, now)
    assert debit.status is PaymentStatus.PENDING


async def test_a_subscription_not_due_is_not_charged(
    async_session, free_band, now, mollie_fake
):
    """The job checks again under the lock before charging."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await billing._charge_period(async_session, subscription.id, now)
    assert await payments(async_session) == []


async def test_a_lost_row_of_a_deleted_band_is_marked_failed(
    async_session, read_only_band, now, mollie_fake, monkeypatch
):
    """Without the band's customer, there is nothing to look for."""

    async def silent(**_kwargs):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", silent)
    with pytest.raises(BillingError):
        await billing.subscribe_by_card(
            async_session,
            read_only_band.fanfare,
            read_only_band.user,
            Rhythm.MONTHLY,
            INVOICEE,
            CONSENT,
            BACK,
            now,
        )

    (check,) = await payments(async_session)
    check.fanfare_id = None
    await async_session.commit()
    await billing.run_billing(async_session, datetime.now(UTC) + timedelta(hours=1))
    assert check.status is PaymentStatus.FAILED


async def test_closing_the_payers_account_ends_the_subscription_with_its_period(
    async_session, free_band, now, mollie_fake
):
    """Closing the account schedules the end: the period paid is kept. No
    invoice goes to the address of the account any more."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await close_account(async_session, fakeredis.aioredis.FakeRedis(), free_band.user)
    assert subscription.cancelled_at is not None
    assert subscription.end_reason is EndReason.PAYER_DELETED
    profile = (await async_session.execute(select(BillingProfile))).scalars().one()
    assert profile.email is None


async def test_a_payment_mollie_cannot_answer_for_is_read_again_later(
    async_session, read_only_band, now, mollie_fake, monkeypatch, caplog
):
    """Mollie out of reach: the payment stays on its way, read again the next
    day."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    [debit] = await payments(async_session, subscription.id)

    async def down(_payment_id):
        """Fail as a server error would."""
        raise MollieError("Server error", status=500)

    monkeypatch.setattr(mollie, "get_payment", down)
    with caplog.at_level(logging.ERROR):
        await billing.run_billing(async_session, now + timedelta(days=3))

    assert "_read_again failed" in caplog.text
    await async_session.refresh(debit)
    assert debit.status is PaymentStatus.PENDING


async def test_a_payment_mollie_no_longer_knows_is_given_up(
    async_session, read_only_band, now, mollie_fake, mollie_app
):
    """After a change of API key, Mollie answers 404: the payment is given up
    rather than read again every day."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    [debit] = await payments(async_session, subscription.id)
    del mollie_app.state.fake.data["payments"][debit.mollie_payment_id]

    await billing.run_billing(async_session, now + timedelta(days=3))
    assert debit.status is PaymentStatus.EXPIRED
    assert debit.failure_reason == "Unknown to Mollie"


async def test_an_amount_due_paid_twice_is_refunded(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Two pages for the same amount due: the second payment goes back."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    urls = [
        await billing.pay_amount_due(
            async_session, subscription, read_only_band.user, BACK, now
        )
        for _ in range(2)
    ]
    for url in urls:
        await pay(mollie_fake, url)

    await report(async_session, mollie_webhooks, now)
    first, second = (await payments(async_session))[-2:]
    assert first.refunded_at is None
    assert second.refunded_at == now


async def test_a_band_subscribes_again_on_the_day_its_cancelled_one_ends(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Between midnight and the daily job, the band is read-only and may
    subscribe again."""
    first = await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    await billing.cancel(
        async_session, first, now + billing.WITHDRAWAL + timedelta(days=1)
    )
    due_day = day_start(first.next_due_on) + timedelta(hours=1)
    url = await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        due_day,
    )
    assert url
    assert first.status is SubscriptionStatus.ENDED
    assert first.end_reason is EndReason.CANCELLED
    second = await billing.open_subscription(async_session, read_only_band.fanfare.id)
    assert second.id != first.id


async def test_a_period_that_cannot_be_given_back_is_logged(
    async_session, free_band, now, mollie_fake, monkeypatch, caplog
):
    """Offered months moved the next payment after a lost charge: the team
    charges the lost period by hand."""
    subscription = await subscribe_debit(async_session, free_band, now)
    create = mollie.create_payment

    async def silent(**_kwargs):
        """Fail as a network would, before Mollie got the call."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_payment", silent)
    due = subscription.next_due_on
    await billing.run_billing(async_session, day_start(due) + timedelta(hours=8))
    await offer_months(async_session, free_band.fanfare, 1, None, now)
    await async_session.commit()
    monkeypatch.setattr(mollie, "create_payment", create)
    monkeypatch.setattr(billing, "_charge_period", _no_charge)
    later = max(
        day_start(due) + timedelta(hours=9), datetime.now(UTC) + timedelta(hours=1)
    )
    await billing.run_billing(async_session, later)

    assert "was never charged: charge it by hand" in caplog.text


async def _no_charge(*_args) -> None:
    """Charge nothing: the test looks at the lost period only."""


async def test_a_band_deleted_elsewhere_stops_paying(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A band deleted from the backoffice: the job ends its subscription,
    even one that is also past due."""
    subscription = await subscribe_debit(async_session, read_only_band, now)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    subscription.fanfare_id = None
    await async_session.commit()

    await billing.run_billing(async_session, now + billing.GRACE + timedelta(days=1))
    assert subscription.status is SubscriptionStatus.ENDED
    assert subscription.end_reason is EndReason.BAND_DELETED


async def test_an_outdated_answer_does_not_undo_a_payment(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """An answer saying the payment is still pending, arriving after the one
    saying it is paid, changes nothing."""
    await subscribe_card(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks
    )
    (first,) = await payments(async_session)
    reshape(monkeypatch, status=PaymentStatus.PENDING)
    await billing.handle_webhook(async_session, first.mollie_payment_id, now)
    assert first.status is PaymentStatus.PAID
