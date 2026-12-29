"""The fake Mollie's own rules and pages. The calls the app makes are tested
through the facade, in test_services_mollie.py."""

from pathlib import Path

import httpx2
import pytest
from fastapi import FastAPI, Request

from fanfaron import fake_mollie
from fanfaron.config import settings

KEY = {"authorization": "Bearer test_key"}
EUROS = {"currency": "EUR", "value": "10.00"}


def client_for(app: FastAPI) -> httpx2.AsyncClient:
    """A client for the fake's API and pages."""
    return httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://fake", headers=KEY
    )


@pytest.fixture
def fake() -> httpx2.AsyncClient:
    """A client for a fresh fake that reaches no webhook."""
    return client_for(fake_mollie.create_app())


async def new_customer(fake: httpx2.AsyncClient) -> str:
    """A customer's id."""
    response = await fake.post("/v2/customers", json={"name": "Brass Band"})
    return str(response.json()["id"])


async def new_payment(fake: httpx2.AsyncClient, **body: object) -> dict[str, object]:
    """A payment, as the fake answers its creation."""
    response = await fake.post(
        "/v2/payments", json={"amount": EUROS, "description": "Test"} | body
    )
    assert response.status_code == 201, response.text
    payment: dict[str, object] = response.json()
    return payment


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"amount": {"currency": "USD", "value": "10.00"}}, "amount"),
        ({"amount": {"currency": "EUR", "value": "ten"}}, "amount.value"),
        ({"amount": {"currency": "EUR", "value": "-1.00"}}, "amount.value"),
        ({"amount": {"currency": "EUR", "value": "0.00"}}, "amount"),
        ({"amount": EUROS, "sequenceType": "recurring"}, "mandateId"),
        ({"amount": EUROS, "sequenceType": "first"}, "customerId"),
    ],
)
async def test_a_payment_mollie_would_refuse_is_refused(
    fake: httpx2.AsyncClient, body: dict[str, object], field: str
) -> None:
    """The fake refuses what Mollie refuses, on the same field."""
    response = await fake.post("/v2/payments", json={"description": "Test"} | body)
    assert response.status_code == 422
    assert response.json()["field"] == field


async def test_an_unknown_customer_is_not_found(fake: httpx2.AsyncClient) -> None:
    """A payment for a customer that does not exist is refused."""
    response = await fake.post(
        "/v2/payments",
        json={"amount": EUROS, "description": "T", "customerId": "cst_x"},
    )
    assert response.status_code == 404
    assert "field" not in response.json()


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"method": "creditcard", "consumerName": "A"}, "method"),
        ({"method": "directdebit"}, "consumerName"),
        (
            {"method": "directdebit", "consumerName": "A", "consumerAccount": "NL55"},
            "consumerAccount",
        ),
        (
            {
                "method": "directdebit",
                "consumerName": "A",
                "consumerAccount": "NL55-INGB-0000-0000-00",
            },
            "consumerAccount",
        ),
    ],
)
async def test_a_mandate_mollie_would_refuse_is_refused(
    fake: httpx2.AsyncClient, body: dict[str, object], field: str
) -> None:
    """Only a direct debit mandate with a holder and a valid IBAN is made."""
    customer_id = await new_customer(fake)
    response = await fake.post(f"/v2/customers/{customer_id}/mandates", json=body)
    assert response.status_code == 422
    assert response.json()["field"] == field


async def test_a_mandate_belongs_to_its_customer(fake: httpx2.AsyncClient) -> None:
    """Another customer's mandate is not found."""
    owner = await new_customer(fake)
    mandate = await fake.post(
        f"/v2/customers/{owner}/mandates",
        json={
            "method": "directdebit",
            "consumerName": "A",
            "consumerAccount": "NL55 INGB 0000 0000 00",
        },
    )
    other = await new_customer(fake)
    response = await fake.get(f"/v2/customers/{other}/mandates/{mandate.json()['id']}")
    assert response.status_code == 404


async def test_the_pages_say_what_cannot_be_done(fake: httpx2.AsyncClient) -> None:
    """A payment no longer open has nothing left to pay, and the list page
    offers nothing more for a disputed payment."""
    payment = await new_payment(fake, method="banktransfer")
    checkout = f"/checkout/{payment['id']}"
    refused = await fake.post(checkout, data={"outcome": "failed"})
    assert refused.status_code == 422

    paid = await fake.post(checkout, data={"outcome": "paid"})
    assert "The payment is paid." in paid.text
    assert "This payment is paid." in (await fake.get(checkout)).text
    assert (await fake.post(checkout, data={"outcome": "paid"})).status_code == 422

    later = f"/payments/{payment['id']}"
    assert (await fake.post(later, data={"outcome": "failed"})).status_code == 422
    await fake.post(later, data={"outcome": "chargeback"})
    assert (await fake.post(later, data={"outcome": "chargeback"})).status_code == 422
    dashboard = await fake.get("/")
    assert "banktransfer, chargeback" in dashboard.text
    assert "<button" not in dashboard.text


async def test_the_list_page_offers_to_settle_a_direct_debit(
    fake: httpx2.AsyncClient,
) -> None:
    """A pending direct debit can be paid or failed from the list page."""
    customer_id = await new_customer(fake)
    mandate = await fake.post(
        f"/v2/customers/{customer_id}/mandates",
        json={
            "method": "directdebit",
            "consumerName": "A",
            "consumerAccount": "NL55INGB0000000000",
        },
    )
    await new_payment(
        fake,
        sequenceType="recurring",
        customerId=customer_id,
        mandateId=mandate.json()["id"],
    )
    dashboard = await fake.get("/")
    assert "directdebit, pending" in dashboard.text
    assert 'value="paid"' in dashboard.text
    assert 'value="failed"' in dashboard.text


async def test_a_payment_without_a_webhook_calls_none() -> None:
    """Nothing is sent when the app gave no webhook."""
    calls: list[httpx2.Request] = []

    def record(request: httpx2.Request) -> httpx2.Response:
        """Keep the webhook call."""
        calls.append(request)
        return httpx2.Response(200)

    fake = client_for(fake_mollie.create_app(webhooks=httpx2.MockTransport(record)))
    payment = await new_payment(
        fake, method="creditcard", customerId=await new_customer(fake)
    )
    response = await fake.post(
        f"/checkout/{payment['id']}", data={"outcome": "canceled"}
    )
    assert response.status_code == 200
    paid = await fake.get(f"/v2/payments/{payment['id']}")
    assert paid.json()["status"] == "canceled"
    assert calls == []


async def test_a_webhook_out_of_reach_is_logged(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A webhook that does not answer leaves the payment as it is."""

    def down(request: httpx2.Request) -> httpx2.Response:
        """Fail as a network would."""
        raise httpx2.ConnectError("down", request=request)

    fake = client_for(fake_mollie.create_app(webhooks=httpx2.MockTransport(down)))
    payment = await new_payment(
        fake, method="creditcard", webhookUrl="https://app.test/hook"
    )
    await fake.post(f"/checkout/{payment['id']}", data={"outcome": "expired"})
    assert "could not reach the webhook https://app.test/hook" in caplog.text
    status = (await fake.get(f"/v2/payments/{payment['id']}")).json()["status"]
    assert status == "expired"


async def test_the_data_survives_a_restart(tmp_path: Path) -> None:
    """With a store, a new fake finds the payments of the previous one."""
    store = tmp_path / "fake-mollie.json"
    payment = await new_payment(client_for(fake_mollie.create_app(store=store)))
    again = client_for(fake_mollie.create_app(store=store))
    assert (await again.get(f"/v2/payments/{payment['id']}")).status_code == 200


@pytest.mark.parametrize(
    ("debug", "url", "mounted"),
    [
        (True, "http://localhost:8000/fake-mollie/", True),
        (False, "http://localhost:8000/fake-mollie", False),
        (True, "https://api.mollie.com", False),
    ],
)
def test_the_fake_is_served_in_debug_mode_only(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    debug: bool,
    url: str,
    mounted: bool,
) -> None:
    """The backend serves the fake when debugging against it, never else."""
    monkeypatch.setattr(settings, "debug", debug)
    monkeypatch.setattr(settings, "mollie_api_url", url)
    monkeypatch.setattr(fake_mollie, "_STORE", tmp_path / "fake-mollie.json")
    app = FastAPI()
    assert fake_mollie.mount(app) is mounted
    assert (
        any(getattr(route, "path", "") == "/fake-mollie" for route in app.routes)
        is mounted
    )


async def test_a_first_payment_is_by_card(fake: httpx2.AsyncClient) -> None:
    """The fake makes card mandates only, as the app asks for no other."""
    response = await fake.post(
        "/v2/payments",
        json={
            "amount": EUROS,
            "description": "T",
            "sequenceType": "first",
            "method": "banktransfer",
            "customerId": await new_customer(fake),
        },
    )
    assert response.status_code == 422
    assert response.json()["field"] == "method"


async def test_a_key_sent_again_with_other_values_is_refused(
    fake: httpx2.AsyncClient,
) -> None:
    """As Mollie, the fake answers 400 to a key reused for another body."""
    headers = {"idempotency-key": "k1"}
    await fake.post("/v2/customers", json={"name": "A"}, headers=headers)
    response = await fake.post("/v2/customers", json={"name": "B"}, headers=headers)
    assert response.status_code == 400


async def test_a_charged_back_payment_is_not_refunded(fake: httpx2.AsyncClient) -> None:
    """The money already went back through the bank."""
    payment = await new_payment(fake, method="banktransfer")
    await fake.post(f"/checkout/{payment['id']}", data={"outcome": "paid"})
    await fake.post(f"/payments/{payment['id']}", data={"outcome": "chargeback"})
    response = await fake.post(
        f"/v2/payments/{payment['id']}/refunds", json={"amount": EUROS}
    )
    assert response.status_code == 422


async def test_a_broken_store_starts_the_fake_empty(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A store cut short by a crash does not stop the backend."""
    store = tmp_path / "fake-mollie.json"
    store.write_text('{"payments": {')
    fake = client_for(fake_mollie.create_app(store=store))
    assert "is not valid JSON" in caplog.text
    assert (await fake.get("/")).status_code == 200


async def test_the_links_of_a_mounted_fake_lead_to_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Served under /fake-mollie, its pages are there too."""
    monkeypatch.setattr(settings, "debug", True)
    monkeypatch.setattr(settings, "mollie_api_url", "http://localhost/fake-mollie")
    monkeypatch.setattr(fake_mollie, "_STORE", tmp_path / "fake-mollie.json")
    app = FastAPI()
    fake_mollie.mount(app)
    client = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://back", headers=KEY
    )
    response = await client.post(
        "/fake-mollie/v2/payments",
        json={"amount": EUROS, "description": "T", "method": "banktransfer"},
    )
    checkout = response.json()["_links"]["checkout"]["href"]
    assert checkout.startswith("http://back/fake-mollie/checkout/")


async def test_a_mounted_fake_calls_the_webhook_of_its_own_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Whatever host the webhook names, such as production's."""
    monkeypatch.setattr(settings, "debug", True)
    monkeypatch.setattr(settings, "mollie_api_url", "http://localhost/fake-mollie")
    monkeypatch.setattr(fake_mollie, "_STORE", tmp_path / "fake-mollie.json")
    app = FastAPI()
    heard: list[str] = []

    @app.post("/api/billing/webhook")
    async def webhook(request: Request) -> None:
        """Note the payment reported."""
        heard.append((await request.form())["id"])

    fake_mollie.mount(app)
    client = httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url="http://back", headers=KEY
    )
    response = await client.post(
        "/fake-mollie/v2/payments",
        json={
            "amount": EUROS,
            "description": "T",
            "method": "creditcard",
            "webhookUrl": "https://fanfaron.app/api/billing/webhook",
        },
    )
    payment = response.json()
    await client.post(
        f"/fake-mollie/checkout/{payment['id']}", data={"outcome": "paid"}
    )
    assert heard == [payment["id"]]


RECIPIENT = {
    "type": "business",
    "organizationName": "Brass Band",
    "organizationNumber": "123456789",
    "email": "board@brass.test",
    "streetAndNumber": "1 rue de la Paix",
    "postalCode": "75002",
    "city": "Paris",
    "country": "FR",
    "locale": "fr_FR",
}
INVOICE = {
    "status": "paid",
    "recipientIdentifier": "band",
    "recipient": RECIPIENT,
    "lines": [
        {
            "description": "Abonnement",
            "quantity": 1,
            "vatRate": "0.00",
            "unitPrice": EUROS,
        }
    ],
    "paymentDetails": {"source": "payment", "sourceReference": "tr_1"},
}


@pytest.mark.parametrize(
    ("change", "field"),
    [
        ({"recipient": {**RECIPIENT, "email": ""}}, "recipient.email"),
        ({"recipient": "nobody"}, "recipient.email"),
        (
            {"recipient": {**RECIPIENT, "type": "consumer", "givenName": "Alice"}},
            "recipient.familyName",
        ),
        (
            {"recipient": {**RECIPIENT, "organizationNumber": None}},
            "recipient.organizationNumber",
        ),
        ({"status": "issued"}, "status"),
        ({"paymentDetails": {"source": "manual"}}, "status"),
        ({"lines": []}, "lines"),
        ({"lines": [{**INVOICE["lines"][0], "description": "x" * 101}]}, "lines"),  # type: ignore[index]
    ],
)
async def test_an_invoice_mollie_would_refuse_is_refused(
    fake: httpx2.AsyncClient, change: dict[str, object], field: str
) -> None:
    """The fake refuses what Mollie refuses, on the same field."""
    response = await fake.post("/v2/sales-invoices", json=INVOICE | change)
    assert response.status_code == 422
    assert response.json()["field"] == field


async def test_an_invoice_moves_only_as_mollie_allows(
    fake: httpx2.AsyncClient,
) -> None:
    """A paid invoice is not cancelled straight away, and a cancelled one no
    longer moves. An unknown document is not found."""
    invoice = (await fake.post("/v2/sales-invoices", json=INVOICE)).json()
    path = f"/v2/sales-invoices/{invoice['id']}"
    assert (await fake.patch(path, json={"status": "cancelled"})).status_code == 422
    assert (await fake.patch(path, json={"status": "payment-reversed"})).is_success
    assert (await fake.patch(path, json={"status": "cancelled"})).is_success
    assert (await fake.patch(path, json={"status": "paid"})).status_code == 422
    assert (await fake.get(path)).json()["status"] == "cancelled"
    assert (await fake.get("/v2/sales-invoices/invoice_x")).status_code == 404
