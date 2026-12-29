# The billing fixtures come from the service tests, and pytest finds them by
# their names here.
# ruff: noqa: F811
"""The billing e-mails to the board and the person who pays."""

import logging
from datetime import date, datetime, timedelta
from uuid import UUID

import fakeredis.aioredis
import pytest
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.models import (
    BillingNotice,
    Mandate,
    MandateMethod,
    MusicianRole,
    NoticeKind,
    Price,
    Rhythm,
    Subscription,
)
from fanfaron.services import billing, billing_notices, mollie
from fanfaron.services.account import close_account
from fanfaron.services.billing import PriceError
from fanfaron.services.billing_notices import Notice, notice_mail
from fanfaron.services.cover import add_months, anchored_due, day_start, offer_months
from tests.factories import MusicianFactory, UserFactory
from tests.test_services_billing import (  # noqa: F401
    CONSENT,
    INVOICEE,
    billing_launched,
    free_band,
    make_band,
    now,
    payments,
    prices,
    read_only_band,
    report,
    settle,
    subscribe_card,
    subscribe_debit,
)


async def notices(session, kind: NoticeKind | None = None) -> list[BillingNotice]:
    """The notices written, oldest first."""
    query = select(BillingNotice).order_by(col(BillingNotice.created_at))
    if kind is not None:
        query = query.where(BillingNotice.kind == kind)

    return list((await session.execute(query)).scalars().all())


async def board_member(session, band, **user) -> None:
    """Put an account on the band's board."""
    member = UserFactory(**user)
    session.add(member)
    await session.commit()
    session.add(
        MusicianFactory(
            user_id=member.id,
            fanfare_id=band.fanfare.id,
            role=MusicianRole.BOARD,
        )
    )
    await session.commit()
    return member


async def paid_debit(session, band, now, mollie_fake, mollie_webhooks, rhythm):
    """A read-only band subscribed by direct debit, its first debit paid."""
    subscription = await subscribe_debit(session, band, now, rhythm)
    (debit,) = await payments(session)
    await settle(mollie_fake, debit, "paid")
    await report(session, mollie_webhooks, now)
    return subscription


def at(day: date, days_before: int) -> datetime:
    """Some days before a day, in the morning."""
    return day_start(day) - timedelta(days=days_before) + timedelta(hours=8)


async def test_subscribing_confirms_the_next_payment(
    async_session, free_band, now, billing_mails, mollie_fake
):
    """The person who pays gets the date, the amount and the way to pay, in
    their language."""
    subscription = await subscribe_debit(async_session, free_band, now)

    (mail,) = billing_mails
    assert mail.to == free_band.user.email
    assert mail.subject == "L’abonnement de Brass Band est confirmé"
    assert "10,00 €" in mail.text
    assert "Prélèvement SEPA" in mail.text
    assert "/billing/manage/" in mail.text
    (notice,) = await notices(async_session)
    assert notice.due_on == subscription.next_due_on
    assert notice.sent_at is not None


async def test_the_board_and_the_payer_each_get_it_once(
    async_session, free_band, now, billing_mails, mollie_fake
):
    """The board gets every billing e-mail, the payer once even on the board.
    The board of another band gets nothing."""
    member = await board_member(async_session, free_band)
    other_band = await make_band(async_session, 1, now)
    await board_member(async_session, other_band)
    await board_member(async_session, free_band, email=None, phone="+33612345678")
    async_session.add(
        MusicianFactory(
            user_id=free_band.user.id,
            fanfare_id=free_band.fanfare.id,
            role=MusicianRole.BOARD,
        )
    )
    await async_session.commit()

    await subscribe_debit(async_session, free_band, now)

    assert sorted(mail.to for mail in billing_mails) == sorted(
        [free_band.user.email, member.email]
    )


async def test_a_failed_debit_tells_the_board_once(
    async_session, free_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """A failure is told once, by text message to a board member with no
    address, with the day the band becomes read-only."""
    await board_member(async_session, free_band, email=None, phone="+33612345678")
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on
    await billing.run_billing(async_session, at(due, 0))
    (debit,) = await payments(async_session)
    await settle(mollie_fake, debit, "failed")
    await report(async_session, mollie_webhooks, now)
    await billing.handle_webhook(async_session, debit.mollie_payment_id, now)

    (failed,) = await notices(async_session, NoticeKind.PAYMENT_FAILED)
    assert failed.due_on == due + billing.GRACE
    assert failed.amount_cents == 1000
    texts = [mail for mail in billing_mails if mail.subject is None]
    assert len(texts) == 1
    assert texts[0].to == "+33612345678"
    assert "Fanfaron" in texts[0].text


async def test_a_debit_mollie_refuses_tells_the_board(
    async_session, free_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """A debit refused at once is a failure too, told by the job."""
    subscription = await subscribe_debit(async_session, free_band, now)
    mandate = await async_session.get(Mandate, subscription.mandate_id)
    await mollie.revoke_mandate(mandate.mollie_customer_id, mandate.mollie_mandate_id)
    await billing.run_billing(async_session, at(subscription.next_due_on, 0))

    (failed,) = await notices(async_session, NoticeKind.PAYMENT_FAILED)
    assert failed.sent_at is not None


async def test_a_first_payment_after_the_free_months_is_told_7_days_before(
    async_session, free_band, now, billing_mails, mollie_fake
):
    """The confirmation came months before: the board is told again, once."""
    subscription = await subscribe_debit(async_session, free_band, now)
    due = subscription.next_due_on

    await billing.run_billing(async_session, at(due, 20))
    assert await notices(async_session, NoticeKind.NEXT_PAYMENT) == []

    await billing.run_billing(async_session, at(due, 7))
    await billing.run_billing(async_session, at(due, 6))
    (notice,) = await notices(async_session, NoticeKind.NEXT_PAYMENT)
    assert notice.due_on == due
    assert billing_mails[-1].subject.startswith("Prochain paiement pour Brass Band")


async def test_a_confirmation_a_few_days_before_is_the_notice(
    async_session, now, billing_mails, mollie_fake
):
    """Subscribing a few days before the first payment needs no other
    notice."""
    created = add_months(now, -6) + timedelta(days=3)
    band = await make_band(async_session, 0, now)
    band.fanfare.created_at = created
    await async_session.commit()
    await subscribe_debit(async_session, band, now)

    await billing.run_billing(async_session, now)

    assert await notices(async_session, NoticeKind.NEXT_PAYMENT) == []


async def test_a_monthly_payment_as_expected_is_not_told(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The same amount, a month after the last one: no notice."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )

    await billing.run_billing(async_session, at(subscription.next_due_on, 5))

    assert await notices(async_session, NoticeKind.NEXT_PAYMENT) == []


async def test_a_payment_at_a_new_amount_is_told_7_days_before(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A month after the last payment, but at a new price: the board is told
    7 days before."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    async_session.add(
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=billing.paris_today(now),
            announced_at=now - billing.PRICE_NOTICE - timedelta(days=1),
        )
    )
    await async_session.commit()

    await billing.run_billing(async_session, at(subscription.next_due_on, 7))

    (notice,) = await notices(async_session, NoticeKind.NEXT_PAYMENT)
    assert notice.due_on == subscription.next_due_on
    assert notice.amount_cents == 1200


async def test_offered_months_move_the_payment_and_it_is_told(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Months offered move the next payment: the board is told 7 days before
    it."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    await offer_months(async_session, read_only_band.fanfare, 2, None, now)
    await async_session.commit()

    await billing.run_billing(async_session, at(subscription.next_due_on, 7))

    (notice,) = await notices(async_session, NoticeKind.NEXT_PAYMENT)
    assert notice.due_on == subscription.next_due_on


async def test_a_yearly_renewal_is_told_45_then_7_days_before(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """45 days before with the last day to stop it, then 7 days before."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.YEARLY
    )
    due = subscription.next_due_on

    await billing.run_billing(async_session, at(due, 46))
    assert await notices(async_session, NoticeKind.RENEWAL) == []
    await billing.run_billing(async_session, at(due, 45))
    await billing.run_billing(async_session, at(due, 30))
    (renewal,) = await notices(async_session, NoticeKind.RENEWAL)
    assert renewal.due_on == due
    assert "Dernier jour pour arrêter la reconduction" in billing_mails[-1].text

    await billing.run_billing(async_session, at(due, 7))
    (notice,) = await notices(async_session, NoticeKind.NEXT_PAYMENT)
    assert notice.due_on == due


async def test_cancelling_tells_the_day_the_band_becomes_read_only(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """A cancellation is told with the end of the period paid."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    later = now + timedelta(days=20)

    await billing.cancel(async_session, subscription, later)

    (notice,) = await notices(async_session, NoticeKind.CANCELLED)
    assert notice.due_on == subscription.next_due_on
    assert billing_mails[-1].subject == "L’abonnement de Brass Band est résilié"


async def test_closing_the_payers_account_tells_the_board(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """The person who pays leaves: the board is told the subscription ends."""
    member = await board_member(async_session, read_only_band)
    await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )

    await close_account(
        async_session, fakeredis.aioredis.FakeRedis(), read_only_band.user
    )

    assert len(await notices(async_session, NoticeKind.CANCELLED)) == 1
    assert billing_mails[-1].to == member.email


async def test_changing_the_way_to_pay_is_told(
    async_session, free_band, now, mollie_fake, mollie_webhooks, billing_mails
):
    """A new mandate comes with its own notice of the next payment."""
    subscription = await subscribe_card(
        async_session, free_band, now, mollie_fake, mollie_webhooks
    )

    await billing.change_to_direct_debit(
        async_session,
        subscription,
        free_band.user,
        "Brass Band",
        "NL55INGB0000000000",
        "192.0.2.1",
        now,
    )

    (notice,) = await notices(async_session, NoticeKind.MEANS_CHANGED)
    assert notice.due_on == subscription.next_due_on
    assert billing_mails[-1].subject == "Nouveau moyen de paiement pour Brass Band"


async def later_price(session, now, amount_cents=1200, days=40) -> Price:
    """A monthly price added for some days from now, not announced."""
    price = Price(
        rhythm=Rhythm.MONTHLY,
        amount_cents=amount_cents,
        effective_on=billing.paris_today(now) + timedelta(days=days),
    )
    session.add(price)
    await session.commit()
    return price


async def test_a_new_price_is_announced_to_every_subscription(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Each subscription of the rhythm is told the payment the price starts
    with."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    price = await later_price(async_session, now)

    told = await billing.announce_price(async_session, price.id, now)
    await async_session.commit()

    assert told == 1
    (notice,) = await notices(async_session, NoticeKind.NEW_PRICE)
    assert notice.amount_cents == 1200
    assert notice.due_on >= price.effective_on
    # The next payment comes before the price: it starts with the one after.
    assert notice.due_on == anchored_due(
        subscription.next_due_on, subscription.anchor_day, 1
    )
    with pytest.raises(PriceError, match="waiting"):
        await billing.announce_price(async_session, price.id, now)

    with pytest.raises(PriceError, match="not there"):
        await billing.announce_price(async_session, UUID(int=1), now)


async def test_a_price_months_ahead_is_told_with_its_first_payment(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """Several payments come before the new price: the board is told the
    first payment at the new price."""
    await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    price = await later_price(async_session, now, days=100)

    await billing.announce_price(async_session, price.id, now)
    await async_session.commit()

    (notice,) = await notices(async_session, NoticeKind.NEW_PRICE)
    assert price.effective_on <= notice.due_on < price.effective_on + timedelta(31)


async def test_a_cancelled_subscription_is_not_told_of_a_new_price(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A subscription that ends with its period never pays the new price."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    later = now + timedelta(days=20)
    await billing.cancel(async_session, subscription, later)
    price = await later_price(async_session, later)

    told = await billing.announce_price(async_session, price.id, later)
    await async_session.commit()

    assert told == 0
    assert await notices(async_session, NoticeKind.NEW_PRICE) == []


async def test_subscribing_after_an_announcement_tells_the_new_price(
    async_session, read_only_band, now, mollie_fake
):
    """A band that subscribes once a price is announced is told it too. A
    first payment after the price applies just has the new amount."""
    price = await later_price(async_session, now)
    await billing.announce_price(async_session, price.id, now)
    await async_session.commit()

    await subscribe_debit(async_session, read_only_band, now)

    (notice,) = await notices(async_session, NoticeKind.NEW_PRICE)
    assert notice.about == str(price.id)


async def test_a_notice_nobody_got_is_sent_again_for_a_few_days(
    async_session, free_band, now, monkeypatch, mollie_fake
):
    """A mail server down: the next calls send it again, until its day has
    passed."""
    tries = []

    async def refuse(to, subject, body, html=None):
        """Refuse the mail."""
        tries.append(to)
        return False

    monkeypatch.setattr("fanfaron.services.billing_notices.send_email", refuse)
    await subscribe_debit(async_session, free_band, now)
    (notice,) = await notices(async_session)
    assert notice.sent_at is None

    await billing_notices.deliver(async_session, now)
    assert len(tries) == 2
    await billing_notices.deliver(
        async_session, day_start(notice.due_on) + timedelta(days=2)
    )
    assert len(tries) == 2


async def test_a_notice_that_fails_leaves_the_others(
    async_session, free_band, now, monkeypatch, caplog, mollie_fake
):
    """An error on one notice is logged, and the next ones still go."""
    await subscribe_debit(async_session, free_band, now)

    async def broken(session, row):
        """Fail."""
        raise RuntimeError("down")

    monkeypatch.setattr("fanfaron.services.billing_notices._send", broken)
    (notice,) = await notices(async_session)
    notice.sent_at = None
    await async_session.commit()
    with caplog.at_level(logging.ERROR):
        await billing_notices.deliver(async_session, now)

    assert "Billing notice" in caplog.text


async def test_a_notice_already_sent_is_not_sent_again(
    async_session, free_band, now, billing_mails, mollie_fake
):
    """A call that finds the notice sent by another one sends nothing."""
    await subscribe_debit(async_session, free_band, now)
    (notice,) = await notices(async_session)

    await billing_notices._deliver_one(async_session, notice.id, now)
    await billing_notices._deliver_one(async_session, UUID(int=1), now)

    assert len(billing_mails) == 1


async def test_a_deleted_band_tells_only_the_payer(async_session, now, billing_mails):
    """Without a band, the notice goes to the person who pays, and links to
    the app."""
    payer = UserFactory(locale="en")
    async_session.add(payer)
    await async_session.commit()
    subscription = Subscription(
        band_name="Gone Band",
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=5,
        next_due_on=date(2027, 1, 5),
        payer_user_id=payer.id,
    )
    async_session.add(subscription)
    await async_session.commit()
    await billing_notices.record(
        async_session,
        subscription,
        NoticeKind.CANCELLED,
        "now",
        due_on=billing.paris_today(now),
    )
    await billing_notices.record(
        async_session, subscription, NoticeKind.CANCELLED, "now"
    )
    await async_session.commit()

    await billing_notices.deliver(async_session, now)

    (mail,) = billing_mails
    assert mail.to == payer.email
    assert "Gone Band is read-only from today" in mail.text
    assert f"{settings.app_url}\n" in mail.text


def notice(**values) -> Notice:
    """A notice of the example band, with the values given."""
    defaults = {
        "kind": NoticeKind.NEXT_PAYMENT,
        "band": "Brass Band",
        "slug": "brass-band",
        "rhythm": Rhythm.MONTHLY,
        "due_on": date(2027, 7, 1),
        "amount_cents": 1000,
        "written_on": date(2027, 6, 24),
    }
    return Notice(**(defaults | values))


def test_a_notice_without_a_way_to_pay_leaves_it_out():
    """No mandate: no line for the way to pay."""
    mail = notice_mail(notice(), "en")
    assert "Way to pay" not in mail.text


def test_a_card_and_a_debit_without_their_digits():
    """Digits not known are left blank, and a debit without its reference
    leaves the reference out."""
    card = notice_mail(notice(method=MandateMethod.CARD), "en")
    debit = notice_mail(notice(method=MandateMethod.DIRECT_DEBIT), "en")
    assert "Card ending in ····" in card.text
    assert "account ending in ····" in debit.text
    assert "Mandate reference" not in debit.text


def test_a_notice_without_a_day_has_no_table():
    """Nothing to put in the table."""
    mail = notice_mail(
        notice(kind=NoticeKind.SUBSCRIBED, due_on=None, amount_cents=None), "en"
    )
    assert "Amount" not in mail.text


async def test_a_recipient_the_server_refused_gets_it_on_the_next_try(
    async_session, free_band, now, monkeypatch, mollie_fake
):
    """The others are not sent it twice, and it counts as sent once all got
    it."""
    member = await board_member(async_session, free_band)
    sent = []
    refused = {free_band.user.email}

    async def flaky(to, subject, body, html=None):
        """Refuse the payer's address the first time."""
        if to in refused:
            refused.discard(to)
            return False

        sent.append(to)
        return True

    monkeypatch.setattr("fanfaron.services.billing_notices.send_email", flaky)
    await subscribe_debit(async_session, free_band, now)
    (notice,) = await notices(async_session)
    assert notice.sent_at is None
    assert notice.reached == [str(member.id)]

    await billing_notices.deliver(async_session, now)

    assert sorted(sent) == sorted([member.email, free_band.user.email])
    await async_session.refresh(notice)
    assert notice.sent_at is not None


async def test_a_change_sends_only_what_it_wrote(
    async_session, free_band, now, monkeypatch, mollie_fake, billing_mails
):
    """A notice left over for the daily job is not sent by the next change."""
    await subscribe_debit(async_session, free_band, now)
    (notice,) = await notices(async_session)
    notice.sent_at = None
    notice.reached = []
    await async_session.commit()
    billing_mails.clear()

    await billing_notices.follow(async_session, now)

    assert billing_mails == []


async def test_cancelling_during_the_free_months_keeps_their_end(
    async_session, free_band, now, mollie_fake, billing_mails
):
    """Nothing paid yet: the subscription ends now, but the band stays open
    until its free months end."""
    subscription = await subscribe_debit(async_session, free_band, now)
    first_due = subscription.next_due_on

    await billing.cancel(async_session, subscription, now)

    (notice,) = await notices(async_session, NoticeKind.CANCELLED)
    assert notice.due_on == first_due
    assert "reste ouverte, et passe en lecture seule" in billing_mails[-1].text


async def test_a_payer_leaving_after_a_cancellation_tells_nothing_new(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The board was already told: one cancellation e-mail."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    await billing.cancel(async_session, subscription, now)

    await close_account(
        async_session, fakeredis.aioredis.FakeRedis(), read_only_band.user
    )

    assert len(await notices(async_session, NoticeKind.CANCELLED)) == 1


async def test_resuming_tells_the_next_payment_again(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """The board was told nothing more would be charged: it is told when the
    payments start again."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    later = now + timedelta(days=20)
    await billing.cancel(async_session, subscription, later)

    await billing.resume(async_session, subscription, later)

    confirmations = await notices(async_session, NoticeKind.SUBSCRIBED)
    assert len(confirmations) == 2
    assert confirmations[-1].about.startswith("resumed ")


async def test_a_new_mandate_on_a_cancelled_subscription_tells_no_payment(
    async_session, read_only_band, now, mollie_fake, mollie_webhooks
):
    """A card that pays what is due on a cancelled subscription becomes its
    mandate, with no payment to come to tell of."""
    subscription = await paid_debit(
        async_session, read_only_band, now, mollie_fake, mollie_webhooks, Rhythm.MONTHLY
    )
    subscription.cancelled_at = now
    card = Mandate(
        fanfare_id=read_only_band.fanfare.id,
        mollie_mandate_id="mdt_card",
        mollie_customer_id="cst_test",
        method=MandateMethod.CARD,
        signed_at=now,
        ip="192.0.2.1",
    )
    async_session.add(card)
    await async_session.flush()

    await billing._swap_mandate(async_session, subscription, card, None, now)

    assert await notices(async_session, NoticeKind.MEANS_CHANGED) == []


async def test_an_abandoned_checkout_does_not_hold_the_board_member(
    async_session, free_band, now, mollie_fake
):
    """Only a subscription that holds keeps its payer on the board."""
    await billing.subscribe_by_card(
        async_session,
        free_band.fanfare,
        free_band.user,
        Rhythm.MONTHLY,
        INVOICEE,
        CONSENT,
        "https://app.test/back",
        now,
    )

    assert not await billing.pays_for(
        async_session, free_band.fanfare.id, free_band.user.id
    )


def test_a_band_being_deleted_is_told_so():
    """The cancellation of a band to be deleted does not invite to subscribe
    again."""
    mail = notice_mail(notice(kind=NoticeKind.CANCELLED, band_deleted=True), "en")
    assert "asked for Brass Band to be deleted" in mail.text
    assert "subscribe again" not in mail.text
