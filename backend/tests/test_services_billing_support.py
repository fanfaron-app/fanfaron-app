# The billing fixtures come from the service tests, and pytest finds them by
# their names here.
# ruff: noqa: F811
"""A band that pays more than the price, to support the app."""

from datetime import date, datetime, timedelta

import pytest
from sqlmodel import col, select

from fanfaron.models import (
    BillingNotice,
    NoticeKind,
    Payment,
    PaymentKind,
    PaymentMethod,
    Price,
    Rhythm,
    Subscription,
    SubscriptionAmount,
    SubscriptionStatus,
)
from fanfaron.services import billing, billing_notices, invoicing
from fanfaron.services.billing import BillingError, Due, Refusal
from fanfaron.services.cover import add_months, day_start
from fanfaron.services.mollie import InvoiceLine
from tests.test_services_billing import (  # noqa: F401
    BACK,
    CONSENT,
    IBAN,
    INVOICEE,
    MONTHLY,
    billing_launched,
    free_band,
    make_band,
    now,
    pay,
    payments,
    prices,
    read_only_band,
    report,
    settle,
    subscribe_debit,
)


async def subscribe_more(
    session, band, now: datetime, total_cents: int, rhythm=Rhythm.MONTHLY
) -> Subscription:
    """A subscription by SEPA direct debit, paying more than the price."""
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
        total_cents=total_cents,
    )


def at(day: date, days_before: int) -> datetime:
    """Some days before a day, in the morning."""
    return day_start(day) - timedelta(days=days_before) + timedelta(hours=8)


async def notices(session, kind: NoticeKind) -> list[BillingNotice]:
    """The notices of that kind, oldest first."""
    result = await session.execute(
        select(BillingNotice)
        .where(BillingNotice.kind == kind)
        .order_by(col(BillingNotice.created_at))
    )
    return list(result.scalars().all())


async def choices(session) -> list[SubscriptionAmount]:
    """The amounts chosen, oldest first."""
    result = await session.execute(
        select(SubscriptionAmount).order_by(col(SubscriptionAmount.set_at))
    )
    return list(result.scalars().all())


async def charge_next(session, subscription: Subscription) -> Payment:
    """Run the daily job on the day of the next payment, and return it."""
    await billing.run_billing(session, at(subscription.next_due_on, 0))
    return (await payments(session, subscription.id))[-1]


@pytest.mark.parametrize(
    ("rhythm", "total", "support"),
    [(Rhythm.MONTHLY, 1500, 500), (Rhythm.YEARLY, 15000, 5000)],
)
async def test_a_band_pays_the_amount_chosen_from_its_first_payment(
    async_session, read_only_band, now, mollie_fake, rhythm, total, support
):
    """The first debit takes the total chosen, the support apart. The choice is
    kept with who made it."""
    subscription = await subscribe_more(
        async_session, read_only_band, now, total, rhythm
    )

    (debit,) = await payments(async_session)
    assert debit.amount_cents == total
    assert debit.support_cents == support
    assert subscription.amount_cents == total
    (choice,) = await choices(async_session)
    assert choice.total_cents == total
    assert choice.set_by_user_id == read_only_band.user.id
    assert choice.effective_on == debit.period_start


async def test_a_first_card_payment_pays_the_amount_chosen(
    async_session, read_only_band, now, mollie_fake
):
    """A read-only band pays the total chosen on Mollie's page."""
    await billing.subscribe_by_card(
        async_session,
        read_only_band.fanfare,
        read_only_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
        total_cents=1500,
    )

    (first,) = await payments(async_session)
    assert first.kind is PaymentKind.FIRST
    assert first.amount_cents == 1500
    assert first.support_cents == 500


async def test_the_price_again_overrides_an_earlier_try(
    async_session, free_band, now, mollie_fake, mollie_webhooks
):
    """A board that leaves Mollie's page and subscribes at the price pays the
    price."""
    await billing.subscribe_by_card(
        async_session,
        free_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        BACK,
        now,
        total_cents=1500,
    )
    subscription = await subscribe_debit(
        async_session, free_band, now + timedelta(minutes=1)
    )

    payment = await charge_next(async_session, subscription)
    assert payment.amount_cents == MONTHLY
    assert payment.support_cents == 0


@pytest.mark.parametrize(
    ("rhythm", "total", "refusal"),
    [
        (Rhythm.MONTHLY, 999, Refusal.AMOUNT_TOO_LOW),
        (Rhythm.MONTHLY, 10001, Refusal.AMOUNT_TOO_HIGH),
        (Rhythm.YEARLY, 9999, Refusal.AMOUNT_TOO_LOW),
        (Rhythm.YEARLY, 120001, Refusal.AMOUNT_TOO_HIGH),
    ],
)
async def test_an_amount_chosen_is_at_least_the_price_and_below_the_cap(
    async_session, read_only_band, now, mollie_fake, rhythm, total, refusal
):
    """Less than the price, or more than 100 € a month or 1,200 € a year, is
    refused."""
    with pytest.raises(BillingError) as raised:
        await subscribe_more(async_session, read_only_band, now, total, rhythm)

    assert raised.value.refusal is refusal


async def test_a_higher_amount_set_early_applies_to_the_next_payment(
    async_session, free_band, now, mollie_fake, billing_mails
):
    """Chosen 10 days before the payment, the new amount is told in time. The
    board gets one e-mail."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    billing_mails.clear()

    await billing.set_amount(
        async_session, subscription, free_band.user, 1500, at(due, 10)
    )

    (notice,) = await notices(async_session, NoticeKind.NEW_AMOUNT)
    assert notice.due_on == due
    assert notice.amount_cents == 1500
    (mail,) = billing_mails
    assert mail.subject == "Nouveau montant pour l’abonnement de Brass Band"
    assert "15,00 € par mois" in mail.text
    assert "revenir au prix" in mail.text
    payment = await charge_next(async_session, subscription)
    assert payment.amount_cents == 1500
    assert payment.support_cents == 500


async def test_a_higher_amount_set_late_waits_for_the_payment_after(
    async_session, free_band, now, mollie_fake
):
    """3 days before a payment, it keeps its amount: the next one pays more."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on

    await billing.set_amount(
        async_session, subscription, free_band.user, 1500, at(due, 3)
    )

    first = await charge_next(async_session, subscription)
    assert first.amount_cents == MONTHLY
    (notice,) = await notices(async_session, NoticeKind.NEW_AMOUNT)
    assert notice.due_on == subscription.next_due_on
    second = await charge_next(async_session, subscription)
    assert second.amount_cents == 1500


async def test_going_back_to_the_price_applies_to_the_next_payment(
    async_session, now, mollie_fake
):
    """3 days before a payment, it pays the price. The e-mail of the change is
    its notice: no other one comes."""
    band = await make_band(async_session, 0, now)
    band.fanfare.created_at = add_months(now, -6) + timedelta(days=3)
    await async_session.commit()
    subscription = await subscribe_more(async_session, band, now, 1500)

    await billing.set_amount(async_session, subscription, band.user, None, now)
    await billing.run_billing(async_session, now)

    assert await notices(async_session, NoticeKind.NEXT_PAYMENT) == []
    payment = await charge_next(async_session, subscription)
    assert payment.amount_cents == MONTHLY
    assert payment.support_cents == 0


async def test_a_later_choice_overrides_one_still_to_come(
    async_session, free_band, now, mollie_fake
):
    """A higher amount waiting for a later payment, then the price again: the
    board pays the price."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    await billing.set_amount(
        async_session, subscription, free_band.user, 1500, at(due, 3)
    )
    view = await billing.overview(async_session, free_band.fanfare, at(due, 3))
    assert view.later is not None
    assert view.later[0] == Due(1500, 500)
    assert view.chosen_cents == 1500

    await billing.set_amount(
        async_session, subscription, free_band.user, None, at(due, 2)
    )

    told = await notices(async_session, NoticeKind.NEW_AMOUNT)
    assert (due, MONTHLY) in [(n.due_on, n.amount_cents) for n in told]
    view = await billing.overview(async_session, free_band.fanfare, at(due, 2))
    assert view.next_due == Due(MONTHLY, 0)
    assert view.later is None
    assert view.chosen_cents is None
    await charge_next(async_session, subscription)
    second = await charge_next(async_session, subscription)
    assert second.amount_cents == MONTHLY


async def test_the_same_amount_again_changes_nothing(
    async_session, free_band, now, mollie_fake
):
    """No new row, and no e-mail."""
    subscription = await subscribe_more(async_session, free_band, now, 1500)

    await billing.set_amount(
        async_session, subscription, free_band.user, 1500, now + timedelta(minutes=1)
    )

    assert len(await choices(async_session)) == 1
    assert await notices(async_session, NoticeKind.NEW_AMOUNT) == []


async def test_only_a_subscription_that_holds_takes_a_new_amount(
    async_session, free_band, now, mollie_fake
):
    """A cancelled subscription charges nothing more."""
    subscription = await subscribe_debit(async_session, free_band, now)
    await billing.cancel(async_session, subscription, now)

    with pytest.raises(BillingError) as raised:
        await billing.set_amount(async_session, subscription, free_band.user, 1500, now)

    assert raised.value.refusal is Refusal.NOT_SUBSCRIBED


@pytest.mark.parametrize(
    ("total", "refusal"),
    [(MONTHLY - 1, Refusal.AMOUNT_TOO_LOW), (10001, Refusal.AMOUNT_TOO_HIGH)],
)
async def test_a_new_amount_has_the_same_bounds(
    async_session, free_band, now, mollie_fake, total, refusal
):
    """More than the price, and 100 € a month at most."""
    subscription = await subscribe_debit(async_session, free_band, now)

    with pytest.raises(BillingError) as raised:
        await billing.set_amount(
            async_session, subscription, free_band.user, total, now
        )

    assert raised.value.refusal is refusal


@pytest.mark.parametrize(("price", "amount"), [(1200, 1500), (2000, 2000)])
async def test_a_new_price_keeps_the_amount_chosen_below_it(
    async_session, read_only_band, now, mollie_fake, price, amount
):
    """The band pays what it chose, and at least the new price."""
    subscription = await subscribe_more(async_session, read_only_band, now, 1500)
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=price,
            effective_on=billing.paris_today(now),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()

    payment = await charge_next(async_session, subscription)

    assert payment.amount_cents == amount
    assert payment.support_cents == amount - price


@pytest.mark.parametrize(
    ("chosen", "text"),
    [
        (1500, "Vous avez choisi de payer 15,00 € par mois : cela ne change pas."),
        (1100, "C’est plus que les 11,00 € par mois que vous avez choisi"),
        (1200, "Vous avez choisi de payer 12,00 € par mois : cela ne change pas."),
    ],
)
async def test_the_new_price_e_mail_tells_what_becomes_of_the_amount_chosen(
    async_session, read_only_band, now, mollie_fake, billing_mails, chosen, text
):
    """The amount chosen stays, or the new price replaces it."""
    await subscribe_more(async_session, read_only_band, now, chosen)
    price = Price(
        rhythm=Rhythm.MONTHLY,
        amount_cents=1200,
        effective_on=billing.paris_today(now) + timedelta(days=40),
    )
    async_session.add(price)
    await async_session.commit()
    billing_mails.clear()

    await billing.announce_price(async_session, price.id, now)
    await async_session.commit()
    await billing_notices.follow(async_session, now)

    (mail,) = billing_mails
    assert text in mail.text


async def test_the_amount_due_keeps_its_support(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A failed debit is paid again with the same split."""
    subscription = await subscribe_more(async_session, read_only_band, now, 1500)
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    assert subscription.status is SubscriptionStatus.PAST_DUE

    url = await billing.pay_amount_due(
        async_session, subscription, read_only_band.user, BACK, now
    )
    await pay(mollie_fake, url)

    *_, due = await payments(async_session)
    assert due.kind is PaymentKind.AMOUNT_DUE
    assert due.amount_cents == 1500
    assert due.support_cents == 500


def test_the_invoice_shows_the_support_on_a_line_of_its_own():
    """The price, then the support. A payment at the price has one line."""
    period = (date(2027, 1, 1), date(2027, 1, 31))
    paid_more = Payment(
        band_name="Brass Band",
        kind=PaymentKind.RECURRING,
        method=PaymentMethod.DIRECT_DEBIT,
        amount_cents=1500,
        support_cents=500,
    )
    at_the_price = Payment(
        band_name="Brass Band",
        kind=PaymentKind.RECURRING,
        method=PaymentMethod.DIRECT_DEBIT,
        amount_cents=1000,
    )

    price, support = invoicing._lines(paid_more, period)
    assert price == InvoiceLine(invoicing._line(period), 1000)
    assert support.amount_cents == 500
    assert support.description.startswith("Soutien")
    assert len(support.description) <= 100
    assert invoicing._lines(at_the_price, period) == [
        InvoiceLine(invoicing._line(period), 1000)
    ]


async def test_going_back_to_a_price_already_paid_tells_nothing(
    async_session, read_only_band, now, mollie_fake
):
    """The price passed the amount chosen: the choice goes, with no e-mail,
    since the payments do not change."""
    subscription = await subscribe_more(async_session, read_only_band, now, 1500)
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=2000,
            effective_on=billing.paris_today(now),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()

    await billing.set_amount(
        async_session,
        subscription,
        read_only_band.user,
        None,
        now + timedelta(minutes=1),
    )

    assert [choice.total_cents for choice in await choices(async_session)] == [
        1500,
        None,
    ]
    assert await notices(async_session, NoticeKind.NEW_AMOUNT) == []


async def test_a_year_by_transfer_pays_the_amount_chosen(
    async_session, free_band, now, mollie_fake
):
    """The year costs the total chosen, the support apart."""
    await billing.pay_year_by_transfer(
        async_session,
        free_band.fanfare,
        free_band.user,
        INVOICEE,
        CONSENT,
        BACK,
        now,
        total_cents=15000,
    )

    (payment,) = await payments(async_session)
    assert payment.kind is PaymentKind.TRANSFER_YEAR
    assert payment.amount_cents == 15000
    assert payment.support_cents == 5000


async def test_a_year_by_transfer_has_the_same_bounds(
    async_session, free_band, now, mollie_fake
):
    """More than the yearly price, and 1,200 € at most."""
    with pytest.raises(BillingError) as raised:
        await billing.pay_year_by_transfer(
            async_session,
            free_band.fanfare,
            free_band.user,
            INVOICEE,
            CONSENT,
            BACK,
            now,
            total_cents=120001,
        )

    assert raised.value.refusal is Refusal.AMOUNT_TOO_HIGH
    assert await payments(async_session) == []


async def test_the_price_itself_is_paying_the_price(
    async_session, read_only_band, now, mollie_fake
):
    """A box ticked with the price left in the field pays the price."""
    await subscribe_more(async_session, read_only_band, now, MONTHLY)

    (debit,) = await payments(async_session)
    assert debit.amount_cents == MONTHLY
    assert debit.support_cents == 0
    (choice,) = await choices(async_session)
    assert choice.total_cents is None
