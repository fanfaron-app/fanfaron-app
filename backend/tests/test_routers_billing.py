"""The board's billing routes and Mollie's webhook, against the fake Mollie."""

from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Invoice,
    InvoiceKind,
    MusicianRole,
    Payment,
    Price,
    Rhythm,
    TermsAcceptance,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import billing, mollie
from fanfaron.services.billing import MANDATE_TEXT_VERSION, SALES_TERMS_VERSION
from fanfaron.services.cover import add_months
from fanfaron.services.mollie import MollieError
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

INVOICEE = {
    "customer_kind": "organization",
    "name": "Brass Band",
    "street": "1 rue de la Paix",
    "postal_code": "75002",
    "city": "Paris",
    "country": "FR",
    "organization_number": "123456789",
}
PERSON = {
    **INVOICEE,
    "customer_kind": "person",
    "given_name": "Alice",
    "family_name": "Martin",
}
TERMS = {"invoicee": INVOICEE, "sales_terms_version": SALES_TERMS_VERSION}
MANDATE = {
    "holder_name": "Brass Band",
    "iban": "NL55INGB0000000000",
    "mandate_text_version": MANDATE_TEXT_VERSION,
}


@pytest.fixture(autouse=True)
async def billing_launched(monkeypatch, async_session) -> None:
    """Billing launched long ago, with its prices."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    for rhythm, amount_cents in ((Rhythm.MONTHLY, 1000), (Rhythm.YEARLY, 10000)):
        async_session.add(
            Price(
                rhythm=rhythm, amount_cents=amount_cents, effective_on=date(2020, 1, 1)
            )
        )

    await async_session.commit()


@pytest.fixture
async def fake_redis():
    """A Redis for the sessions."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client of the app, on the test database."""

    async def override_session():
        yield async_session

    async def override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def sign_in(
    session, fake_redis, client, *, months_old: int = 7, role=MusicianRole.BOARD
) -> SimpleNamespace:
    """A band created some months ago, and a musician of it signed in. Seven
    months old, the band is read-only."""
    now = datetime.now(UTC)
    user = UserFactory(name="Alice")
    fanfare = FanfareFactory(created_at=add_months(now, -months_old))
    session.add_all([user, fanfare])
    await session.commit()
    session.add(
        MusicianFactory(
            user_id=user.id, fanfare_id=fanfare.id, role=role, is_pending=False
        )
    )
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return SimpleNamespace(
        fanfare=fanfare, user=user, url=f"/api/fanfare/{fanfare.slug}/billing"
    )


async def report(mollie_webhooks: list[str]) -> None:
    """Pass the webhook calls the fake made to the app, as Mollie would:
    without a session or fetch metadata."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as mollie:
        while mollie_webhooks:
            response = await mollie.post(
                "/api/billing/webhook", data={"id": mollie_webhooks.pop(0)}
            )
            assert response.status_code == 200, response.text


async def subscribe_by_card(client, band, mollie_fake, mollie_webhooks) -> None:
    """Subscribe monthly by card, and pay on Mollie's page."""
    response = await client.post(
        f"{band.url}/card", json={**TERMS, "rhythm": "monthly"}
    )
    assert response.status_code == 200, response.text
    paid = await mollie_fake.post(
        response.json()["checkout_url"], data={"outcome": "paid"}
    )
    # Outside the paths the Android app opens.
    back = f"{settings.app_url}/billing/return/{band.fanfare.slug}"
    assert paid.headers["location"] == back
    await report(mollie_webhooks)


async def test_a_band_without_subscription(test_client, async_session, fake_redis):
    """The board sees the cover, and no subscription yet."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    response = await test_client.get(band.url)
    assert response.status_code == 200
    body = response.json()
    assert body["cover_state"] == "free"
    assert body["covered_until"] is not None
    assert body["subscription"] is None
    assert body["invoicee"] is None
    assert body["checkout"] is None


async def test_only_the_board_sees_the_billing(test_client, async_session, fake_redis):
    """A member is refused."""
    band = await sign_in(
        async_session, fake_redis, test_client, role=MusicianRole.MEMBER
    )
    response = await test_client.get(band.url)
    assert response.status_code == 403


async def test_the_board_gets_a_quote(test_client, async_session, fake_redis):
    """A read-only band pays its first period today."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.get(f"{band.url}/quote", params={"rhythm": "yearly"})
    assert response.status_code == 200
    body = response.json()
    assert body["amount_cents"] == 10000
    assert body["due_now"] is True
    assert body["next_amount_cents"] is None


async def test_no_quote_before_billing_opens(
    test_client, async_session, fake_redis, monkeypatch
):
    """The refusal comes with its code."""
    band = await sign_in(async_session, fake_redis, test_client)
    monkeypatch.setattr(settings, "billing_launch_date", None)
    response = await test_client.get(f"{band.url}/quote", params={"rhythm": "monthly"})
    assert response.status_code == 409
    assert response.json()["code"] == "billing_not_open"


async def test_a_read_only_band_subscribes_by_card(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks
):
    """The first period is paid on Mollie's page; the webhook opens the band."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)

    body = (await test_client.get(band.url)).json()
    # The card it saved pays from now on: the checkout has no more to say.
    assert body["checkout"] is None
    assert body["cover_state"] == "covered"
    subscription = body["subscription"]
    assert subscription["status"] == "active"
    assert subscription["method"] == "card"
    assert subscription["payer_name"] == "Alice"
    assert subscription["cancel_refunds"] is True
    assert subscription["cancel_ends_now"] is True
    assert subscription["cover_state_if_cancelled"] == "read_only"
    assert subscription["covered_until_if_cancelled"] is None
    assert body["invoicee"]["name"] == "Brass Band"

    again = await test_client.post(
        f"{band.url}/card", json={**TERMS, "rhythm": "monthly"}
    )
    assert again.status_code == 409
    assert again.json()["code"] == "already_subscribed"


async def test_a_band_subscribes_by_direct_debit(
    test_client, async_session, fake_redis, mollie_fake
):
    """The mandate is signed in the app: the subscription holds at once."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    response = await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
    )
    assert response.status_code == 200, response.text
    subscription = response.json()["subscription"]
    assert subscription["status"] == "active"
    assert subscription["method"] == "direct_debit"
    assert subscription["last4"] == "0000"


async def test_the_board_does_not_wait_for_the_mails(
    test_client, async_session, fake_redis, mollie_fake, monkeypatch
):
    """The confirmation e-mail leaves after the response."""
    events: list[str] = []

    async def recording_app(scope, receive, send):
        """The app, noting when the response has left."""

        async def recording_send(message):
            """Pass the message on, and note the end of the response."""
            await send(message)
            if message["type"] == "http.response.body" and not message.get("more_body"):
                events.append("response")

        await app(scope, receive, recording_send)

    async def mail(*args, **kwargs) -> bool:
        """Note the e-mail."""
        events.append("mail")
        return True

    monkeypatch.setattr("fanfaron.services.billing_notices.send_email", mail)
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    async with AsyncClient(
        transport=ASGITransport(app=recording_app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
        cookies=test_client.cookies,
    ) as client:
        response = await client.post(
            f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
        )

    assert response.status_code == 200, response.text
    assert events == ["response", "mail"]


async def test_an_invalid_iban_is_refused(
    test_client, async_session, fake_redis, mollie_fake
):
    """Mollie refuses it, on the field."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    response = await test_client.post(
        f"{band.url}/direct-debit",
        json={**TERMS, **MANDATE, "iban": "NL55INGB0000000001", "rhythm": "monthly"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "invalid_iban"


@pytest.mark.parametrize(
    "body",
    [
        {**TERMS, **MANDATE, "sales_terms_version": "2020-01-01", "rhythm": "monthly"},
        {**TERMS, **MANDATE, "mandate_text_version": "2020-01-01", "rhythm": "monthly"},
    ],
    ids=["sales terms", "mandate"],
)
async def test_an_old_text_is_refused(
    test_client, async_session, fake_redis, mollie_fake, body
):
    """An app kept in cache may show older terms: nothing is signed."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(f"{band.url}/direct-debit", json=body)
    assert response.status_code == 409
    assert response.json()["code"] == "terms_outdated"


@pytest.mark.parametrize(
    ("invoicee", "immediate_start"),
    [(PERSON, True), (INVOICEE, False)],
)
async def test_only_a_consumer_starts_within_the_withdrawal_period(
    test_client, async_session, fake_redis, mollie_fake, invoicee, immediate_start
):
    """An organization has no right of withdrawal to give up."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/card",
        json={
            **TERMS,
            "invoicee": invoicee,
            "immediate_start": True,
            "rhythm": "monthly",
        },
    )
    assert response.status_code == 200, response.text
    terms = (await async_session.execute(select(TermsAcceptance))).scalars().one()
    assert terms.immediate_start is immediate_start


@pytest.mark.parametrize(
    ("path", "extra"), [("card", {"rhythm": "yearly"}), ("transfer-year", {})]
)
async def test_a_consumer_asks_for_the_paid_cover_to_start_now(
    test_client, async_session, fake_redis, mollie_fake, path, extra
):
    """A read-only band starts at once: paying in their own name, the board
    member must ask for it."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/{path}",
        json={
            **TERMS,
            **extra,
            "invoicee": PERSON,
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "immediate_start_required"


async def test_a_consumer_starting_later_has_nothing_to_ask(
    test_client, async_session, fake_redis, mollie_fake
):
    """The free months last beyond the 14 days of withdrawal."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    response = await test_client.post(
        f"{band.url}/card",
        json={
            **TERMS,
            "invoicee": PERSON,
            "rhythm": "monthly",
        },
    )
    assert response.status_code == 200, response.text


async def test_the_board_subscribes_again_on_the_same_account(
    test_client, async_session, fake_redis, mollie_fake
):
    """The app only sees the last digits; Mollie gives the IBAN back."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    same = {"same_account": True, "mandate_text_version": MANDATE_TEXT_VERSION}
    refused = await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **same, "rhythm": "monthly"}
    )
    assert refused.status_code == 409
    assert refused.json()["code"] == "no_account_to_reuse"

    await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
    )
    await test_client.post(f"{band.url}/cancel")
    body = (await test_client.get(band.url)).json()
    assert body["last_account"] == {"holder_name": "Brass Band", "iban_last4": "0000"}

    response = await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **same, "rhythm": "monthly"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["subscription"]["last4"] == "0000"


async def test_the_board_switches_to_the_same_account(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks
):
    """From a card back to the account debited before."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)
    same = {"same_account": True, "mandate_text_version": MANDATE_TEXT_VERSION}
    refused = await test_client.post(f"{band.url}/change-to-direct-debit", json=same)
    assert refused.json()["code"] == "no_account_to_reuse"

    await test_client.post(f"{band.url}/change-to-direct-debit", json=MANDATE)
    await test_client.post(f"{band.url}/change-card")
    response = await test_client.post(f"{band.url}/change-to-direct-debit", json=same)
    assert response.status_code == 200, response.text
    assert response.json()["subscription"]["method"] == "direct_debit"


@pytest.mark.parametrize(
    "account",
    [{}, {**MANDATE, "same_account": True}],
    ids=["none", "both"],
)
async def test_one_account_is_needed(test_client, async_session, fake_redis, account):
    """Typed, or the same as before, not both."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/change-to-direct-debit",
        json={**account, "mandate_text_version": MANDATE_TEXT_VERSION},
    )
    assert response.status_code == 422


async def test_cancelling_with_nothing_paid_ends_at_once(
    test_client, async_session, fake_redis, mollie_fake
):
    """Then nothing is left to cancel, resume or pay."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
    )
    cancelled = await test_client.post(f"{band.url}/cancel")
    assert cancelled.status_code == 200
    assert cancelled.json()["subscription"] is None

    for path in ("cancel", "resume", "change-card", "pay-amount-due"):
        response = await test_client.post(f"{band.url}/{path}")
        assert response.status_code == 409, path
        assert response.json()["code"] == "not_subscribed"


async def test_a_cancellation_is_taken_back(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks, monkeypatch
):
    """Past the 14 days, the period paid is kept until the board resumes."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)
    monkeypatch.setattr(billing, "WITHDRAWAL", timedelta(0))

    cancelled = (await test_client.post(f"{band.url}/cancel")).json()
    assert cancelled["subscription"]["cancelled_at"] is not None
    resumed = (await test_client.post(f"{band.url}/resume")).json()
    assert resumed["subscription"]["cancelled_at"] is None


async def test_the_board_changes_the_way_to_pay(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks
):
    """A new card on Mollie's page, or a mandate signed in the app."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)

    card = await test_client.post(f"{band.url}/change-card")
    assert card.status_code == 200
    assert card.json()["checkout_url"]

    debit = await test_client.post(f"{band.url}/change-to-direct-debit", json=MANDATE)
    assert debit.status_code == 200, debit.text
    assert debit.json()["subscription"]["method"] == "direct_debit"


async def test_the_board_pays_the_amount_due(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks
):
    """A failed debit shows the amount due and the last day to pay it."""
    band = await sign_in(async_session, fake_redis, test_client)
    nothing = await test_client.post(f"{band.url}/pay-amount-due")
    assert nothing.json()["code"] == "not_subscribed"

    await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
    )
    nothing = await test_client.post(f"{band.url}/pay-amount-due")
    assert nothing.status_code == 409
    assert nothing.json()["code"] == "nothing_due"

    debit = (await async_session.execute(select(Payment))).scalars().one()
    await mollie_fake.post(
        f"/payments/{debit.mollie_payment_id}", data={"outcome": "failed"}
    )
    await report(mollie_webhooks)

    subscription = (await test_client.get(band.url)).json()["subscription"]
    assert subscription["status"] == "past_due"
    assert subscription["amount_due_cents"] == 1000
    today = billing.paris_today(datetime.now(UTC))
    assert subscription["pay_by"] == str(today + timedelta(days=13))

    response = await test_client.post(f"{band.url}/pay-amount-due")
    assert response.status_code == 200
    assert response.json()["checkout_url"]


async def test_the_board_pays_a_year_by_transfer(
    test_client, async_session, fake_redis, mollie_fake
):
    """Mollie's page gives the bank details."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(f"{band.url}/transfer-year", json=TERMS)
    assert response.status_code == 200, response.text
    assert response.json()["checkout_url"]


async def test_a_demo_band_is_never_billed(test_client, async_session, fake_redis):
    """The refusal comes with its code."""
    band = await sign_in(async_session, fake_redis, test_client)
    band.fanfare.demo_owner_id = band.user.id
    await async_session.commit()
    response = await test_client.get(f"{band.url}/quote", params={"rhythm": "monthly"})
    assert response.status_code == 403
    assert response.json()["code"] == "demo_band_not_billed"


async def test_a_band_being_deleted_takes_no_payment(
    test_client, async_session, fake_redis
):
    """The board cancels the deletion first."""
    band = await sign_in(async_session, fake_redis, test_client)
    band.fanfare.deletion_requested_at = datetime.now(UTC)
    await async_session.commit()
    response = await test_client.post(f"{band.url}/transfer-year", json=TERMS)
    assert response.status_code == 409
    assert response.json()["code"] == "band_scheduled_for_deletion"


async def test_the_name_and_address_are_cleaned_up(
    test_client, async_session, fake_redis, mollie_fake
):
    """Spaces around a field are dropped."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/transfer-year",
        json={
            **TERMS,
            "invoicee": {
                **INVOICEE,
                "name": " Brass Band ",
                "organization_number": " 123456789 ",
            },
        },
    )
    assert response.status_code == 200, response.text
    invoicee = (await test_client.get(band.url)).json()["invoicee"]
    assert invoicee["name"] == "Brass Band"
    assert invoicee["organization_number"] == "123456789"


@pytest.mark.parametrize(
    "invoicee",
    [
        {**INVOICEE, "name": "   "},
        {**INVOICEE, "organization_number": ""},
        {**PERSON, "given_name": None},
        {**PERSON, "family_name": "M"},
        {**PERSON, "family_name": "1234"},
    ],
)
async def test_the_invoices_need_what_mollie_asks(
    test_client, async_session, fake_redis, mollie_fake, invoicee
):
    """An organization gives its name and number, a person both names, as
    Mollie needs them on the invoice."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/transfer-year", json={**TERMS, "invoicee": invoicee}
    )
    assert response.status_code == 422


async def test_a_person_is_invoiced_by_both_names(
    test_client, async_session, fake_redis, mollie_fake
):
    """The name on the invoice is the first and the family name. A number
    given by mistake is not kept."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/transfer-year",
        json={**TERMS, "immediate_start": True, "invoicee": PERSON},
    )
    assert response.status_code == 200, response.text
    invoicee = (await test_client.get(band.url)).json()["invoicee"]
    assert invoicee["name"] == "Alice Martin"
    assert (invoicee["given_name"], invoicee["family_name"]) == ("Alice", "Martin")
    assert invoicee["organization_number"] is None


async def test_the_webhook_ignores_an_unknown_payment(test_client, mollie_fake):
    """Mollie does not know it: nothing to do, and nothing to call again."""
    response = await test_client.post("/api/billing/webhook", data={"id": "tr_x"})
    assert response.status_code == 200


async def test_the_webhook_takes_only_a_payment_id(test_client, mollie_fake):
    """Anything else never reaches Mollie's API."""
    response = await test_client.post(
        "/api/billing/webhook", data={"id": "../customers"}
    )
    assert response.status_code == 422


async def test_the_board_back_from_mollie_reads_the_payment_again(
    test_client, async_session, fake_redis, mollie_fake
):
    """The answer shows before the webhook comes."""
    band = await sign_in(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"{band.url}/card", json={**TERMS, "rhythm": "monthly"}
    )
    checkout = response.json()["checkout_url"]
    await mollie_fake.post(checkout, data={"outcome": "failed"})

    response = await test_client.post(f"{band.url}/check-checkout")
    assert response.status_code == 200, response.text
    assert response.json()["checkout"]["kind"] == "first"
    assert response.json()["checkout"]["status"] == "failed"
    assert response.json()["subscription"]["status"] == "pending"


async def test_the_webhook_asks_mollie_to_call_again(test_client, monkeypatch):
    """Mollie did not answer: a 503 makes it call later."""

    async def down(*_args):
        """Fail as Mollie out of reach would."""
        raise MollieError("down")

    monkeypatch.setattr(billing, "handle_webhook", down)
    response = await test_client.post("/api/billing/webhook", data={"id": "tr_x"})
    assert response.status_code == 503
    assert response.json()["code"] == "payment_unavailable"


async def test_the_board_reads_the_invoices(
    test_client, async_session, fake_redis, mollie_fake, mollie_webhooks
):
    """The board lists the band's invoices and opens each one's PDF."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)

    listed = (await test_client.get(f"{band.url}/invoices")).json()
    assert [(d["kind"], d["number"], d["amount_cents"]) for d in listed] == [
        ("invoice", "I-00001", 1000)
    ]
    # Fetched from Mollie the first time, kept for the next ones.
    for _ in range(2):
        link = await test_client.get(f"{band.url}/invoices/{listed[0]['id']}/pdf")
        assert link.status_code == 307, link.text
        assert link.headers["location"].endswith(".pdf")


async def test_a_pdf_not_kept_yet_is_fetched_from_mollie(
    test_client,
    async_session,
    fake_redis,
    mollie_fake,
    mollie_webhooks,
    mollie_app,
    monkeypatch,
):
    """Opened a few seconds after the payment, the PDF may not be made yet:
    the board is asked to try again. Once made, it is kept and opened."""
    band = await sign_in(async_session, fake_redis, test_client)
    await subscribe_by_card(test_client, band, mollie_fake, mollie_webhooks)
    invoice = (await async_session.execute(select(Invoice))).scalars().one()
    invoice.pdf_key = None
    await async_session.commit()
    url = f"{band.url}/invoices/{invoice.id}/pdf"
    stored = mollie_app.state.fake.data["sales_invoices"][invoice.mollie_invoice_id]

    stored["pdfPending"] = True
    pending = await test_client.get(url)
    assert pending.status_code == 503
    assert pending.json()["code"] == "payment_unavailable"

    async def down(_invoice_id):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    real_pdf = mollie.invoice_pdf
    monkeypatch.setattr(mollie, "invoice_pdf", down)
    assert (await test_client.get(url)).status_code == 503

    monkeypatch.setattr(mollie, "invoice_pdf", real_pdf)
    del stored["pdfPending"]
    assert (await test_client.get(url)).status_code == 307
    assert invoice.pdf_key is not None


async def test_another_bands_invoice_is_not_found(
    test_client, async_session, fake_redis, mollie_fake
):
    """A board reads its own band's documents only."""
    band = await sign_in(async_session, fake_redis, test_client)
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    invoice = Invoice(
        kind=InvoiceKind.INVOICE,
        fanfare_id=other.id,
        band_name="Other",
        amount_cents=1000,
        number="I-00001",
    )
    being_issued = Invoice(
        kind=InvoiceKind.INVOICE,
        fanfare_id=band.fanfare.id,
        band_name="B",
        amount_cents=1,
    )
    async_session.add_all([invoice, being_issued])
    await async_session.commit()

    for document in (invoice, being_issued):
        response = await test_client.get(f"{band.url}/invoices/{document.id}/pdf")
        assert response.status_code == 404
        assert response.json()["code"] == "not_found"


async def test_nobody_pays_without_an_e_mail_address(
    test_client, async_session, fake_redis, mollie_fake
):
    """The invoices go by e-mail: the app asks for an address first."""
    band = await sign_in(async_session, fake_redis, test_client)
    band.user.email = None
    band.user.phone = "+33600000000"
    await async_session.commit()

    response = await test_client.post(
        f"{band.url}/card", json={**TERMS, "rhythm": "monthly"}
    )
    assert response.status_code == 409
    assert response.json()["code"] == "email_required"


async def test_the_board_pays_more_than_the_price(
    test_client, async_session, fake_redis, mollie_fake
):
    """The total chosen when subscribing is what the next payment takes, the
    support apart."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    quote = await test_client.get(f"{band.url}/quote", params={"rhythm": "monthly"})
    assert quote.json()["max_amount_cents"] == 10000

    response = await test_client.post(
        f"{band.url}/direct-debit",
        json={**TERMS, **MANDATE, "rhythm": "monthly", "total_cents": 1500},
    )

    subscription = response.json()["subscription"]
    assert subscription["next_payment_cents"] == 1500
    assert subscription["next_support_cents"] == 500
    assert subscription["chosen_cents"] == 1500
    assert subscription["later_amount_cents"] is None
    assert subscription["max_amount_cents"] == 10000


async def test_the_board_changes_the_amount(
    test_client, async_session, fake_redis, mollie_fake
):
    """A higher amount, then the price again. An amount below the price is
    refused."""
    band = await sign_in(async_session, fake_redis, test_client, months_old=1)
    await test_client.post(
        f"{band.url}/direct-debit", json={**TERMS, **MANDATE, "rhythm": "monthly"}
    )

    raised = await test_client.post(f"{band.url}/amount", json={"total_cents": 1500})
    assert raised.status_code == 200, raised.text
    assert raised.json()["subscription"]["chosen_cents"] == 1500
    back = await test_client.post(f"{band.url}/amount", json={"total_cents": None})
    assert back.json()["subscription"]["chosen_cents"] is None
    refused = await test_client.post(f"{band.url}/amount", json={"total_cents": 999})
    assert refused.status_code == 422
    assert refused.json()["code"] == "amount_too_low"


async def test_a_band_without_subscription_has_no_amount_to_change(
    test_client, async_session, fake_redis
):
    """The amount belongs to a subscription."""
    band = await sign_in(async_session, fake_redis, test_client)

    response = await test_client.post(f"{band.url}/amount", json={"total_cents": 1500})

    assert response.status_code == 409
    assert response.json()["code"] == "not_subscribed"


async def test_the_board_pays_more_for_a_year_by_transfer(
    test_client, async_session, fake_redis, mollie_fake
):
    """The year costs the total chosen."""
    band = await sign_in(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"{band.url}/transfer-year", json={**TERMS, "total_cents": 15000}
    )

    assert response.status_code == 200, response.text
    payment = (await async_session.execute(select(Payment))).scalars().one()
    assert payment.amount_cents == 15000
    assert payment.support_cents == 5000
