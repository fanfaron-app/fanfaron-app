"""The billing pages of the backoffice: subscriptions, payments, prices."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from markupsafe import Markup
from sqlmodel import select

from fanfaron.admin import (
    BillingProfileAdmin,
    InvoiceAdmin,
    MandateAdmin,
    PaymentAdmin,
    SubscriptionAdmin,
    SubscriptionAmountAdmin,
)
from fanfaron.config import settings
from fanfaron.main import app
from fanfaron.models import (
    BillingProfile,
    CustomerKind,
    Invoice,
    Mandate,
    MandateMethod,
    Payment,
    PaymentKind,
    PaymentMethod,
    PaymentStatus,
    Price,
    Rhythm,
    Subscription,
    SubscriptionAmount,
    SubscriptionStatus,
)
from fanfaron.services.billing import paris_today
from tests.factories import FanfareFactory, UserFactory

PRICES = "/admin/prices"
DASHBOARD = "https://www.mollie.com/dashboard/org_1"


@pytest.fixture
def now() -> datetime:
    """The time the test starts."""
    return datetime.now(UTC)


@pytest.fixture
def today(now) -> date:
    """The day the test starts, in Paris."""
    return paris_today(now)


@pytest.fixture
async def session_maker(monkeypatch, db_session_maker):
    """Point the backoffice at the test's database and a fake Redis."""
    redis = fakeredis.aioredis.FakeRedis()

    async def fake_get_redis(_request):
        return redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    return db_session_maker


@pytest.fixture
async def client(session_maker):
    """A client posting from the backoffice itself, as the browser would."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        yield ac


async def _add(session_maker, *rows) -> None:
    """Store the rows in the order given."""
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()

        await session.commit()


async def _band_past_due(session_maker, now) -> SimpleNamespace:
    """A band whose monthly debit failed four days ago."""
    today = paris_today(now)
    user = UserFactory(name="Alice")
    fanfare = FanfareFactory(
        name="Brass Band", created_at=datetime(2019, 1, 1, tzinfo=UTC)
    )
    failed_on = today - timedelta(days=4)
    mandate = Mandate(
        fanfare_id=fanfare.id,
        mollie_mandate_id="mdt_1",
        mollie_customer_id="cst_1",
        method=MandateMethod.DIRECT_DEBIT,
        signed_at=now,
        ip="192.0.2.1",
        iban_last4="0000",
    )
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name="Brass Band",
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=failed_on.day,
        next_due_on=failed_on + timedelta(days=30),
        status=SubscriptionStatus.PAST_DUE,
        past_due_on=failed_on,
        mandate_id=mandate.id,
        payer_user_id=user.id,
    )
    payment = Payment(
        fanfare_id=fanfare.id,
        subscription_id=subscription.id,
        mandate_id=mandate.id,
        band_name="Brass Band",
        kind=PaymentKind.RECURRING,
        method=PaymentMethod.DIRECT_DEBIT,
        amount_cents=1000,
        period_start=failed_on,
        period_end=failed_on + timedelta(days=30),
        status=PaymentStatus.FAILED,
        failed_at=now,
    )
    await _add(session_maker, user, fanfare, mandate, subscription, payment)
    return SimpleNamespace(fanfare=fanfare, subscription=subscription)


def test_amounts_read_in_euros(today):
    """The lists show euros, not cents."""
    subscription = Subscription(
        band_name="B",
        rhythm=Rhythm.MONTHLY,
        amount_cents=1050,
        anchor_day=1,
        next_due_on=today,
    )
    format_amount = SubscriptionAdmin.column_formatters[Subscription.amount_cents]
    assert format_amount(subscription, "amount_cents") == "€10.50"


def test_an_amount_chosen_reads_in_euros_or_as_the_price(now, today):
    """An amount the board chose, or the price it went back to."""
    format_amount = SubscriptionAmountAdmin.column_formatters[
        SubscriptionAmount.total_cents
    ]
    chosen = SubscriptionAmount(
        subscription_id=UUID(int=1), total_cents=1500, effective_on=today, set_at=now
    )
    price = SubscriptionAmount(
        subscription_id=UUID(int=1), total_cents=None, effective_on=today, set_at=now
    )
    assert format_amount(chosen, "total_cents") == "€15.00"
    assert format_amount(price, "total_cents") == "The price"
    assert str(chosen) == f"15.00 EUR from {today}"
    assert str(price) == f"the price from {today}"


def test_mollie_ids_link_to_the_dashboard(monkeypatch, now):
    """With the organization's dashboard set, an id opens its page there."""
    payment = Payment(
        band_name="B",
        kind=PaymentKind.FIRST,
        method=PaymentMethod.CARD,
        amount_cents=1000,
        mollie_payment_id="tr_1",
    )
    profile = BillingProfile(
        customer_kind=CustomerKind.PERSON,
        name="A",
        street="S",
        postal_code="P",
        city="C",
        country="FR",
        mollie_customer_id="cst_1",
    )
    mandate = Mandate(
        mollie_mandate_id="mdt_1",
        mollie_customer_id="cst_1",
        method=MandateMethod.CARD,
        signed_at=now,
        ip="::1",
    )
    payment_link = PaymentAdmin.column_formatters[Payment.mollie_payment_id]
    profile_link = BillingProfileAdmin.column_formatters[
        BillingProfile.mollie_customer_id
    ]
    mandate_link = MandateAdmin.column_formatters[Mandate.mollie_customer_id]
    assert payment_link(payment, "mollie_payment_id") == "tr_1"

    monkeypatch.setattr(settings, "mollie_dashboard_url", f"{DASHBOARD}/")
    link = payment_link(payment, "mollie_payment_id")
    assert isinstance(link, Markup)
    assert f'href="{DASHBOARD}/payments/tr_1"' in link
    assert f"{DASHBOARD}/customers/cst_1" in profile_link(profile, "mollie_customer_id")
    assert f"{DASHBOARD}/customers/cst_1" in mandate_link(mandate, "mollie_customer_id")
    payment.mollie_payment_id = None
    assert payment_link(payment, "mollie_payment_id") is None


async def test_the_band_cover_page_shows_the_subscription(client, session_maker, now):
    """The amount due, the way to pay and who pays, with a link to the row."""
    band = await _band_past_due(session_maker, now)
    await _add(
        session_maker,
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)),
    )
    page = await client.get(
        "/admin/band-cover", params={"fanfare_id": str(band.fanfare.id)}
    )
    assert page.status_code == 200
    assert f"/admin/subscription/details/{band.subscription.id}" in page.text
    assert "Amount due" in page.text
    assert "direct_debit 0000" in page.text
    assert "Alice" in page.text


async def test_the_band_cover_page_says_when_there_is_no_subscription(
    client, session_maker
):
    """A band that never subscribed."""
    fanfare = FanfareFactory(name="Brass Band")
    await _add(session_maker, fanfare)
    page = await client.get("/admin/band-cover", params={"fanfare_id": str(fanfare.id)})
    assert "No subscription." in page.text


async def test_the_home_lists_failed_and_stuck_payments(client, session_maker, now):
    """A failed debit, and a payment Mollie never answered for a day."""
    band = await _band_past_due(session_maker, now)
    stuck = Payment(
        fanfare_id=band.fanfare.id,
        band_name="Brass Band",
        kind=PaymentKind.TRANSFER_YEAR,
        method=PaymentMethod.BANK_TRANSFER,
        amount_cents=12000,
        created_at=now - timedelta(days=2),
    )
    recent = Payment(
        fanfare_id=band.fanfare.id,
        band_name="Brass Band",
        kind=PaymentKind.TRANSFER_YEAR,
        method=PaymentMethod.BANK_TRANSFER,
        amount_cents=13000,
    )
    await _add(session_maker, stuck, recent)
    page = await client.get("/admin/")
    assert "Subscriptions with a failed payment" in page.text
    assert f"/admin/subscription/details/{band.subscription.id}" in page.text
    assert "Payments with no answer from Mollie" in page.text
    assert f"/admin/payment/details/{stuck.id}" in page.text
    assert f"/admin/payment/details/{recent.id}" not in page.text


async def _post(client: AsyncClient, **form: str):
    """Send the prices form with a fresh token."""
    page = await client.get(PRICES)
    token = page.text.split('name="token" value="')[1].split('"')[0]
    return await client.post(PRICES, data={"token": token, **form})


async def _prices(session_maker) -> list[Price]:
    """Every price, oldest first."""
    async with session_maker() as session:
        result = await session.execute(select(Price).order_by(Price.effective_on))
        return list(result.scalars().all())


async def test_the_backoffice_speaks_the_language_of_the_browser(client):
    """A French browser gets the backoffice in French: sqladmin's texts and
    ours. Others get English."""
    page = await client.get(PRICES, headers={"Accept-Language": "fr-FR,fr;q=0.9"})
    assert '<html lang="fr">' in page.text
    assert "Ajouter un prix" in page.text

    page = await client.get(PRICES, headers={"Accept-Language": "en-US"})
    assert '<html lang="en">' in page.text
    assert "Add a price" in page.text


async def test_a_launch_without_every_price_is_flagged(client):
    """A launch day with a rhythm left without a price shows a warning."""
    warning = "but a rhythm has no price"
    assert "Billing started on" in (await client.get(PRICES)).text

    await _post(
        client, action="add", rhythm="monthly", amount="10", effective_on="2020-01-01"
    )
    assert warning in (await client.get(PRICES)).text

    await _post(
        client, action="add", rhythm="yearly", amount="100", effective_on="2020-01-01"
    )
    assert warning not in (await client.get(PRICES)).text


async def test_a_launch_to_come_without_every_price_is_flagged(client, monkeypatch):
    """A launch day still to come is flagged in the future tense."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2999, 1, 1))
    assert "Billing starts on" in (await client.get(PRICES)).text


async def test_no_warning_before_a_launch_day_is_set(client, monkeypatch):
    """Without a launch day, missing prices block nothing yet."""
    monkeypatch.setattr(settings, "billing_launch_date", None)
    assert "but a rhythm has no price" not in (await client.get(PRICES)).text


async def test_the_team_sets_the_first_prices(client, session_maker):
    """The first price of a rhythm applies at once."""
    page = await client.get(PRICES)
    assert "No price yet" in page.text

    response = await _post(
        client, action="add", rhythm="monthly", amount="10", effective_on="2020-01-01"
    )
    assert "Price added: €10.00" in response.text
    assert "In effect" in response.text
    [price] = await _prices(session_maker)
    assert price.amount_cents == 1000


async def test_a_later_price_waits_for_its_announcement(client, session_maker, today):
    """It takes effect 30 days from today at the earliest, and can be removed
    until the subscribers are told."""
    await _add(
        session_maker,
        Price(rhythm=Rhythm.YEARLY, amount_cents=10000, effective_on=date(2020, 1, 1)),
    )
    too_soon = await _post(
        client,
        action="add",
        rhythm="yearly",
        amount="120",
        effective_on=str(today + timedelta(days=10)),
    )
    assert "30 days from today at the earliest" in too_soon.text
    assert 'value="120"' in too_soon.text

    added = await _post(
        client,
        action="add",
        rhythm="yearly",
        amount="120,50",
        effective_on=str(today + timedelta(days=40)),
    )
    assert "Not announced" in added.text
    later = (await _prices(session_maker))[-1]
    assert later.amount_cents == 12050

    removed = await _post(client, action="remove", price_id=str(later.id))
    assert "Price removed." in removed.text
    assert len(await _prices(session_maker)) == 1


async def test_a_price_bands_paid_stays(client, session_maker, now, today):
    """The first price stays once a band subscribed, and so does an announced
    one."""
    band = await _band_past_due(session_maker, now)
    first = Price(
        rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)
    )
    told = Price(
        rhythm=Rhythm.MONTHLY,
        amount_cents=1200,
        effective_on=today + timedelta(days=40),
        announced_at=now,
    )
    await _add(session_maker, first, told)
    assert band.subscription is not None
    page = await client.get(PRICES)
    assert "Announced" in page.text
    for price in (first, told):
        response = await _post(client, action="remove", price_id=str(price.id))
        assert "This price stays" in response.text

    assert len(await _prices(session_maker)) == 2


@pytest.mark.parametrize(
    ("form", "error"),
    [
        (
            {
                "action": "add",
                "rhythm": "weekly",
                "amount": "1",
                "effective_on": "2020-01-01",
            },
            "Choose monthly or yearly.",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "ten",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "1e3",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "1e999999",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "1234567",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "-5",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "10.005",
                "effective_on": "2020-01-01",
            },
            "Type the price in euros",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "0",
                "effective_on": "2020-01-01",
            },
            "The price must be above 0.",
        ),
        (
            {
                "action": "add",
                "rhythm": "monthly",
                "amount": "10",
                "effective_on": "soon",
            },
            "Choose a day.",
        ),
        ({"action": "remove", "price_id": "x"}, "Choose a price."),
        (
            {"action": "remove", "price_id": "01a23fd7-7fc3-7017-9208-d086bea31a64"},
            "This price is not there.",
        ),
        ({"action": "other"}, "Unknown action."),
    ],
)
async def test_the_prices_form_says_what_is_wrong(client, session_maker, form, error):
    """Nothing is changed."""
    response = await _post(client, **form)
    assert error in response.text
    assert await _prices(session_maker) == []


async def test_the_same_day_twice_is_refused(client, session_maker, today):
    """Two prices of a rhythm cannot start on the same day."""
    day = today + timedelta(days=40)
    await _add(
        session_maker,
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)),
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1200, effective_on=day),
    )
    response = await _post(
        client, action="add", rhythm="monthly", amount="13", effective_on=str(day)
    )
    assert "A price already starts on that day." in response.text


async def test_a_superseded_price_is_past(client, session_maker):
    """The first price, once a newer one applies, and an older one too."""
    await _add(
        session_maker,
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)),
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1100,
            effective_on=date(2021, 1, 1),
            announced_at=datetime(2020, 11, 1, tzinfo=UTC),
        ),
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=date(2022, 1, 1),
            announced_at=datetime(2021, 11, 1, tzinfo=UTC),
        ),
    )
    page = await client.get(PRICES)
    assert page.text.count(">Past<") == 2
    assert page.text.count(">In effect<") == 1


async def test_a_new_price_starts_after_the_first_one(client, session_maker, today):
    """Dated before the first price, it would apply at once, untold."""
    await _add(
        session_maker,
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=500,
            effective_on=today + timedelta(days=60),
        ),
    )
    response = await _post(
        client,
        action="add",
        rhythm="monthly",
        amount="9",
        effective_on=str(today + timedelta(days=40)),
    )
    assert "A new price starts after the first price of its rhythm." in response.text
    assert len(await _prices(session_maker)) == 1


async def test_a_price_older_than_the_one_in_effect_is_past(
    client, session_maker, now, today
):
    """Announced too late, it never applies: a newer price already does."""
    await _add(
        session_maker,
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)),
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1100,
            effective_on=today - timedelta(days=30),
            announced_at=now - timedelta(days=5),
        ),
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=today - timedelta(days=20),
            announced_at=now - timedelta(days=60),
        ),
    )
    page = await client.get(PRICES)
    assert ">Announced<" not in page.text
    assert page.text.count(">Past<") == 2


def test_an_invoice_links_to_the_pdf_the_app_keeps():
    """The PDF opens from the backoffice once the app has it."""
    formatter = InvoiceAdmin.column_formatters[Invoice.pdf_key]
    kept = SimpleNamespace(pdf_key="invoice-invoice_1.pdf")
    link = formatter(kept, "pdf_key")
    assert isinstance(link, Markup)
    assert "invoice-invoice_1.pdf" in link
    assert formatter(SimpleNamespace(pdf_key=None), "pdf_key") is None


async def test_the_team_announces_a_waiting_price(client, session_maker, today):
    """Announcing a price tells the subscribers and fixes it in place."""
    await _add(
        session_maker,
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1000, effective_on=date(2020, 1, 1)),
        Price(
            rhythm=Rhythm.MONTHLY,
            amount_cents=1200,
            effective_on=today + timedelta(days=40),
        ),
    )
    later = (await _prices(session_maker))[-1]
    page = await client.get(PRICES)
    assert "Announce" in page.text

    response = await _post(client, action="announce", price_id=str(later.id))

    assert "Price announced to 0 subscriptions." in response.text
    assert "Announced" in response.text
    [_first, announced] = await _prices(session_maker)
    assert announced.announced_at is not None


async def test_a_refusal_shows_in_the_backoffice_language(client):
    """A refusal from the billing service is translated as the rest of the
    page."""
    page = await client.get(PRICES, headers={"Accept-Language": "fr"})
    token = page.text.split('name="token" value="')[1].split('"')[0]

    response = await client.post(
        PRICES,
        data={"token": token, "action": "remove", "price_id": str(UUID(int=1))},
        headers={"Accept-Language": "fr"},
    )

    assert "Ce prix n’existe pas." in response.text
