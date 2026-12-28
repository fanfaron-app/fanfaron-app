"""The Mollie facade, against the mollie_fake Mollie, and against Mollie answers the
mollie_fake never gives."""

from datetime import date
from uuid import UUID, uuid7

import httpx
import httpx2
import pytest

from fanfaron.config import settings
from fanfaron.models.billing import (
    CustomerKind,
    InvoiceKind,
    MandateMethod,
    PaymentMethod,
    PaymentStatus,
)
from fanfaron.services import mollie
from fanfaron.services.mollie import (
    InvoiceRecipient,
    MandateState,
    MollieError,
    Sequence,
)

VALID_IBAN = "NL55INGB0000000000"
WEBHOOK = "https://app.test/api/billing/webhook"


def response(status: int, body: object) -> httpx.Response:
    """`body` as Mollie sends it: JSON, or a page from something else when it
    is a string."""
    if isinstance(body, str):
        return httpx.Response(status, text=body)

    return httpx.Response(
        status, json=body, headers={"content-type": "application/hal+json"}
    )


def answer(
    monkeypatch: pytest.MonkeyPatch, *responses: httpx.Response
) -> list[httpx.Request]:
    """Make the calls to Mollie get these responses in order, then the last one
    again. Return the requests Mollie got."""
    seen: list[httpx.Request] = []

    def reply(request: httpx.Request) -> httpx.Response:
        """The next response."""
        seen.append(request)
        return responses[min(len(seen), len(responses)) - 1]

    monkeypatch.setattr(mollie, "_transport", httpx.MockTransport(reply))
    monkeypatch.setattr(settings, "mollie_api_key", "test_key")
    return seen


async def customer() -> str:
    """A new customer at the mollie_fake."""
    return await mollie.create_customer(
        name="Brass Band", email="a@b.test", band_id=uuid7()
    )


async def first_card_payment(
    customer_id: str, amount_cents: int = 0
) -> mollie.MolliePayment:
    """A first card payment, waiting on the payment page."""
    return await mollie.create_payment(
        payment_id=uuid7(),
        sequence=Sequence.FIRST,
        amount_cents=amount_cents,
        description="Card check",
        customer_id=customer_id,
        webhook_url=WEBHOOK,
        method=PaymentMethod.CARD,
        redirect_url="https://app.test/back",
        locale="fr",
    )


async def direct_debit_mandate(customer_id: str) -> mollie.MollieMandate:
    """A SEPA mandate at the mollie_fake."""
    return await mollie.create_direct_debit_mandate(
        customer_id=customer_id,
        holder_name="Brass Band",
        iban=VALID_IBAN,
        signed_on=date(2027, 5, 10),
        reference=f"FANFARON-{uuid7().hex[:8]}",
    )


async def recurring(
    customer_id: str,
    mandate_id: str,
    method: PaymentMethod = PaymentMethod.DIRECT_DEBIT,
) -> mollie.MolliePayment:
    """A recurring payment of 10 €."""
    return await mollie.create_payment(
        payment_id=uuid7(),
        sequence=Sequence.RECURRING,
        amount_cents=1000,
        description="Fanfaron July 2027",
        customer_id=customer_id,
        webhook_url=WEBHOOK,
        method=method,
        mandate_id=mandate_id,
    )


async def test_a_band_gets_one_customer_however_often_it_asks(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """The band's id is the idempotency key of its customer."""
    band_id = uuid7()
    first = await mollie.create_customer(
        name="Brass Band", email="a@b.test", band_id=band_id
    )
    again = await mollie.create_customer(
        name="Brass Band", email="a@b.test", band_id=band_id
    )
    assert first.startswith("cst_")
    assert again == first


async def test_a_card_paid_on_the_page_gives_a_card_mandate(
    mollie_fake: httpx2.AsyncClient, mollie_webhooks: list[str]
) -> None:
    """A first payment waits on Mollie's page, then gives a mandate."""
    customer_id = await customer()
    payment = await first_card_payment(customer_id)
    assert payment.status is PaymentStatus.OPEN
    assert payment.method is PaymentMethod.CARD
    assert payment.amount_cents == 0
    assert payment.checkout_url is not None

    page = await mollie_fake.get(payment.checkout_url)
    assert "0.00 EUR" in page.text
    back = await mollie_fake.post(payment.checkout_url, data={"outcome": "paid"})
    assert back.headers["location"] == "https://app.test/back"
    assert mollie_webhooks == [payment.id]

    paid = await mollie.get_payment(payment.id)
    assert paid.status is PaymentStatus.PAID
    assert paid.paid_at is not None
    assert paid.checkout_url is None
    assert paid.mandate_id is not None
    mandate = await mollie.get_mandate(customer_id, paid.mandate_id)
    assert mandate.method is MandateMethod.CARD
    assert mandate.state is MandateState.VALID
    assert mandate.card_last4 == "4242"
    assert mandate.card_expires_on is not None
    assert mandate.iban_last4 is None


async def test_a_refused_card_says_why(mollie_fake: httpx2.AsyncClient) -> None:
    """A failed card payment gives Mollie's reason."""
    payment = await first_card_payment(await customer(), 1000)
    assert payment.checkout_url is not None
    await mollie_fake.post(payment.checkout_url, data={"outcome": "failed"})
    failed = await mollie.get_payment(payment.id)
    assert failed.status is PaymentStatus.FAILED
    assert failed.failed_at is not None
    assert failed.failure_reason == "insufficient_funds"


async def test_a_card_mandate_is_charged_at_once(
    mollie_fake: httpx2.AsyncClient, mollie_webhooks: list[str]
) -> None:
    """A recurring card payment is paid without the customer."""
    customer_id = await customer()
    first = await first_card_payment(customer_id)
    assert first.checkout_url is not None
    await mollie_fake.post(first.checkout_url, data={"outcome": "paid"})
    mandate_id = (await mollie.get_payment(first.id)).mandate_id
    assert mandate_id is not None

    payment = await recurring(customer_id, mandate_id, PaymentMethod.CARD)
    assert payment.status is PaymentStatus.PAID
    assert payment.method is PaymentMethod.CARD
    assert payment.mandate_id == mandate_id
    assert mollie_webhooks[-1] == payment.id


async def test_a_direct_debit_mandate_keeps_the_last_digits(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """Mollie keeps the IBAN, the app sees its last four digits."""
    mandate = await direct_debit_mandate(await customer())
    assert mandate.method is MandateMethod.DIRECT_DEBIT
    assert mandate.state is MandateState.VALID
    assert mandate.holder_name == "Brass Band"
    assert mandate.iban_last4 == "0000"
    assert mandate.reference is not None
    assert mandate.reference.startswith("FANFARON-")
    assert mandate.card_last4 is None
    assert mandate.card_expires_on is None


async def test_the_full_iban_of_a_mandate_is_read_again(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """To sign another mandate on the same account."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    assert await mollie.mandate_account(customer_id, mandate.id) == VALID_IBAN


async def test_an_invalid_iban_is_refused_on_its_field(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """The error names the field the form shows it on."""
    with pytest.raises(MollieError) as refused:
        await mollie.create_direct_debit_mandate(
            customer_id=await customer(),
            holder_name="Brass Band",
            iban="NL00INGB0000000000",
            signed_on=date(2027, 5, 10),
            reference="FANFARON-1",
        )

    assert refused.value.status == 422
    assert refused.value.field == "consumerAccount"
    assert refused.value.detail == "The bank account is invalid"


async def test_a_corrected_iban_goes_through_with_the_same_reference(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """Mollie refuses a key sent again with other values: the corrected IBAN
    gets its own key."""
    customer_id = await customer()
    signed = {
        "customer_id": customer_id,
        "holder_name": "Brass Band",
        "signed_on": date(2027, 5, 10),
        "reference": "FANFARON-1",
    }
    with pytest.raises(MollieError):
        await mollie.create_direct_debit_mandate(iban="NL00INGB0000000000", **signed)

    mandate = await mollie.create_direct_debit_mandate(iban=VALID_IBAN, **signed)
    assert mandate.reference == "FANFARON-1"
    again = await mollie.create_direct_debit_mandate(iban=VALID_IBAN, **signed)
    assert again.id == mandate.id


async def test_a_negative_amount_never_reaches_mollie(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """A bad subtraction upstream fails instead of charging another amount."""
    with pytest.raises(ValueError, match="-150 cents"):
        await mollie.refund_payment("tr_1", amount_cents=-150, description="Refund")


async def test_a_direct_debit_fails_days_later(
    mollie_fake: httpx2.AsyncClient, mollie_webhooks: list[str]
) -> None:
    """A direct debit is pending until the bank answers."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    payment = await recurring(customer_id, mandate.id)
    assert payment.status is PaymentStatus.PENDING
    assert payment.method is PaymentMethod.DIRECT_DEBIT

    await mollie_fake.post(f"/payments/{payment.id}", data={"outcome": "failed"})
    failed = await mollie.get_payment(payment.id)
    assert failed.status is PaymentStatus.FAILED
    assert failed.failure_reason == "Insufficient funds"
    assert mollie_webhooks[-1] == payment.id


async def test_a_disputed_payment_stays_paid_with_the_amount_charged_back(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """A chargeback leaves the payment paid, and revokes the mandate."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    payment = await recurring(customer_id, mandate.id)
    await mollie_fake.post(f"/payments/{payment.id}", data={"outcome": "paid"})
    await mollie_fake.post(f"/payments/{payment.id}", data={"outcome": "chargeback"})

    disputed = await mollie.get_payment(payment.id)
    assert disputed.status is PaymentStatus.PAID
    assert disputed.charged_back_cents == 1000
    assert (
        await mollie.get_mandate(customer_id, mandate.id)
    ).state is MandateState.INVALID


async def test_a_revoked_mandate_can_no_longer_be_charged(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """Mollie refuses a recurring payment on a revoked mandate."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    await mollie.revoke_mandate(customer_id, mandate.id)
    assert (
        await mollie.get_mandate(customer_id, mandate.id)
    ).state is MandateState.INVALID
    with pytest.raises(MollieError) as refused:
        await recurring(customer_id, mandate.id)

    assert refused.value.field == "mandateId"


async def test_a_payment_is_found_again_by_its_row(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """When Mollie's answer is lost, the row's id finds the payment."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    row_id = uuid7()
    created = await mollie.create_payment(
        payment_id=row_id,
        sequence=Sequence.RECURRING,
        amount_cents=1000,
        description="Fanfaron July 2027",
        customer_id=customer_id,
        webhook_url=WEBHOOK,
        method=PaymentMethod.DIRECT_DEBIT,
        mandate_id=mandate.id,
    )
    await recurring(customer_id, mandate.id)

    found = await mollie.find_payment(customer_id, row_id)
    assert found is not None
    assert found.id == created.id
    assert found.metadata == {"payment": str(row_id)}
    assert await mollie.find_payment(customer_id, uuid7()) is None


async def test_the_same_row_makes_one_payment(mollie_fake: httpx2.AsyncClient) -> None:
    """A second call for the same row returns the first payment."""
    customer_id = await customer()
    mandate = await direct_debit_mandate(customer_id)
    row_id = uuid7()
    payments = [
        await mollie.create_payment(
            payment_id=row_id,
            sequence=Sequence.RECURRING,
            amount_cents=1000,
            description="Fanfaron July 2027",
            customer_id=customer_id,
            webhook_url=WEBHOOK,
            method=PaymentMethod.DIRECT_DEBIT,
            mandate_id=mandate.id,
        )
        for _ in range(2)
    ]
    assert payments[0].id == payments[1].id


async def test_a_refund_is_counted_on_the_payment(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """A refund shows on the payment. Asking twice makes one refund."""
    customer_id = await customer()
    payment = await first_card_payment(customer_id, 1000)
    assert payment.checkout_url is not None
    await mollie_fake.post(payment.checkout_url, data={"outcome": "paid"})

    refund_id = await mollie.refund_payment(
        payment.id, amount_cents=1000, description="Refund within 14 days"
    )
    assert refund_id.startswith("re_")
    assert (await mollie.get_payment(payment.id)).refunded_cents == 1000
    again = await mollie.refund_payment(
        payment.id, amount_cents=1000, description="Refund within 14 days"
    )
    assert again == refund_id


async def test_a_refund_cannot_exceed_the_payment(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """Mollie refuses to refund more than was paid."""
    payment = await first_card_payment(await customer(), 1000)
    assert payment.checkout_url is not None
    await mollie_fake.post(payment.checkout_url, data={"outcome": "paid"})
    with pytest.raises(MollieError) as refused:
        await mollie.refund_payment(
            payment.id, amount_cents=1001, description="Too much"
        )

    assert refused.value.field == "amount"


async def test_a_year_by_bank_transfer_is_paid_when_received(
    mollie_fake: httpx2.AsyncClient,
) -> None:
    """A transfer waits on Mollie's page until the money comes."""
    payment = await mollie.create_payment(
        payment_id=uuid7(),
        sequence=Sequence.ONEOFF,
        amount_cents=10000,
        description="Fanfaron 2027-2028",
        customer_id=await customer(),
        webhook_url=WEBHOOK,
        method=PaymentMethod.BANK_TRANSFER,
        redirect_url="https://app.test/back",
        locale="xx",
    )
    assert payment.method is PaymentMethod.BANK_TRANSFER
    assert payment.checkout_url is not None
    await mollie_fake.post(payment.checkout_url, data={"outcome": "paid"})
    paid = await mollie.get_payment(payment.id)
    assert paid.status is PaymentStatus.PAID
    assert paid.mandate_id is None


async def test_a_live_key_is_refused_by_the_fake(
    mollie_fake: httpx2.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The mollie_fake never takes a live key."""
    monkeypatch.setattr(settings, "mollie_api_key", "live_key")
    with pytest.raises(MollieError) as refused:
        await customer()

    assert refused.value.status == 401


def payment_body(**changes: object) -> dict[str, object]:
    """A payment as Mollie sends it."""
    return {
        "resource": "payment",
        "id": "tr_1",
        "mode": "test",
        "description": "d",
        "amount": {"currency": "EUR", "value": "10.00"},
        "sequenceType": "recurring",
        "profileId": "pfl_1",
        "status": "paid",
        "createdAt": "2027-07-01T10:00:00+00:00",
        "_links": {
            "self": {"href": "x", "type": "application/hal+json"},
            "dashboard": {"href": "y", "type": "text/html"},
        },
    } | changes


async def test_an_unknown_payment_status_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A status the app does not know is not taken for another."""
    answer(monkeypatch, response(200, payment_body(status="frozen")))
    with pytest.raises(MollieError, match="Unknown payment status: frozen"):
        await mollie.get_payment("tr_1")


async def test_an_unknown_method_and_odd_metadata_are_left_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A new payment method reads as none, metadata that is not ours as empty."""
    body = payment_body(method="twint", metadata="text", details={"cardNumber": "1234"})
    answer(monkeypatch, response(200, body))
    payment = await mollie.get_payment("tr_1")
    assert payment.method is None
    assert payment.metadata == {}
    assert payment.failure_reason is None


def mandate_body(**changes: object) -> dict[str, object]:
    """A mandate as Mollie sends it."""
    return {
        "resource": "mandate",
        "id": "mdt_1",
        "mode": "test",
        "method": "directdebit",
        "details": {"consumerName": "A", "consumerAccount": None},
        "signatureDate": None,
        "mandateReference": None,
        "status": "valid",
        "customerId": "cst_1",
        "createdAt": "2027-07-01T10:00:00+00:00",
        "_links": {
            "self": {"href": "x", "type": "application/hal+json"},
            "customer": {"href": "y", "type": "application/hal+json"},
            "documentation": {"href": "z", "type": "text/html"},
        },
    } | changes


@pytest.mark.parametrize(
    ("changes", "error"),
    [
        ({"method": "paypal"}, "Unknown mandate method: paypal"),
        ({"status": "frozen"}, "Unknown mandate status: frozen"),
    ],
)
async def test_an_unknown_mandate_is_an_error(
    monkeypatch: pytest.MonkeyPatch, changes: dict[str, str], error: str
) -> None:
    """A mandate the app does not know is not taken for another."""
    answer(monkeypatch, response(200, mandate_body(**changes)))
    with pytest.raises(MollieError, match=error):
        await mollie.get_mandate("cst_1", "mdt_1")


async def test_a_mandate_without_an_iban_has_no_last_digits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A field Mollie sets to null reads as none."""
    answer(monkeypatch, response(200, mandate_body()))
    assert (await mollie.get_mandate("cst_1", "mdt_1")).iban_last4 is None


@pytest.mark.parametrize("body", ["Bad Gateway", "[1]"])
async def test_an_error_that_is_not_mollies_keeps_its_status(
    monkeypatch: pytest.MonkeyPatch, body: str
) -> None:
    """A proxy's error page has no reason or field to read. The call was tried
    again first."""
    seen = answer(monkeypatch, response(502, body))
    with pytest.raises(MollieError) as refused:
        await mollie.get_payment("tr_1")

    assert refused.value.status == 502
    assert refused.value.field is None
    assert len(seen) > 1


async def test_a_call_mollie_fails_once_is_tried_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A 503, then the payment: the second try gets it."""
    seen = answer(
        monkeypatch, response(503, "Service Unavailable"), response(200, payment_body())
    )

    payment = await mollie.get_payment("tr_1")

    assert payment.id == "tr_1"
    assert len(seen) == 2


async def test_a_refusal_is_not_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """A 422 is Mollie's answer: asking again would get the same one."""
    seen = answer(monkeypatch, response(422, {"detail": "No", "status": 422}))

    with pytest.raises(MollieError):
        await mollie.get_payment("tr_1")

    assert len(seen) == 1


async def test_mollie_out_of_reach_is_an_error_without_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A network failure is a MollieError too, once tried again."""

    seen: list[httpx.Request] = []

    def down(request: httpx.Request) -> httpx.Response:
        """Fail as a network would."""
        seen.append(request)
        raise httpx.ConnectError("down", request=request)

    monkeypatch.setattr(mollie, "_transport", httpx.MockTransport(down))
    with pytest.raises(MollieError) as refused:
        await mollie.get_payment("tr_1")

    assert refused.value.status is None
    assert len(seen) > 1


async def test_an_empty_payment_list_finds_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A customer with no payments has none to find."""
    body = {
        "count": 0,
        "_embedded": {},
        "_links": {
            "self": {"href": "x", "type": "application/hal+json"},
            "previous": None,
            "next": None,
            "documentation": {"href": "z", "type": "text/html"},
        },
    }
    answer(monkeypatch, response(200, body))
    assert await mollie.find_payment("cst_1", UUID(int=1)) is None


BUSINESS = InvoiceRecipient(
    kind=CustomerKind.ORGANIZATION,
    name="Brass Band",
    given_name=None,
    family_name=None,
    organization_number="123456789",
    email="board@brass.test",
    street="1 rue de la Paix",
    postal_code="75002",
    city="Paris",
    country="FR",
)


async def every_document() -> list:
    """Every page of Mollie's documents, in one list."""
    return [document async for page in mollie.invoice_pages() for document in page]


async def issue(recipient: InvoiceRecipient = BUSINESS, payment_id: UUID | None = None):
    """An invoice of 10 € for a payment of the band."""
    return await mollie.create_invoice(
        payment_id=payment_id or uuid7(),
        mollie_payment_id="tr_1",
        band_id=UUID(int=7),
        recipient=recipient,
        lines=[mollie.InvoiceLine("Abonnement Fanfaron", 1000)],
        memo="TVA non applicable",
        email_subject="Facture",
        email_body="Bonjour",
    )


async def test_an_invoice_is_issued_paid_by_its_payment(mollie_fake, mollie_app):
    """Mollie numbers the invoice, made out to the band, marked paid by the
    payment: it charges nothing more."""
    payment_id = uuid7()
    invoice = await issue(payment_id=payment_id)

    assert invoice.kind is InvoiceKind.INVOICE
    assert invoice.number == "I-00001"
    assert invoice.status == "paid"
    assert invoice.amount_cents == 1000
    assert invoice.band_id == str(UUID(int=7))
    assert invoice.recipient_name == "Brass Band"
    assert invoice.payment_id == str(payment_id)
    sent = mollie_app.state.fake.data["sales_invoices"][invoice.id]
    assert sent["recipient"]["type"] == "business"
    assert sent["recipient"]["locale"] == "fr_FR"
    assert sent["paymentDetails"][0]["sourceReference"] == "tr_1"
    assert sent["lines"][0]["vatRate"] == "0.00"
    assert sent["emailDetails"] == {"subject": "Facture", "body": "Bonjour"}


async def test_the_same_payment_asked_twice_gives_one_invoice(mollie_fake):
    """Within an hour, the same request replays the first answer."""
    payment_id = uuid7()
    first = await issue(payment_id=payment_id)
    assert (await issue(payment_id=payment_id)).id == first.id


async def test_a_person_is_invoiced_by_both_names(mollie_fake, mollie_app):
    """A consumer needs a first and a family name."""
    person = InvoiceRecipient(
        **{
            **BUSINESS.__dict__,
            "kind": CustomerKind.PERSON,
            "given_name": "Alice",
            "family_name": "Martin",
        }
    )
    invoice = await issue(person)

    assert invoice.recipient_name == "Alice Martin"
    sent = mollie_app.state.fake.data["sales_invoices"][invoice.id]["recipient"]
    assert sent["type"] == "consumer"
    assert "organizationNumber" not in sent


async def test_a_cancelled_invoice_gives_a_credit_note(mollie_fake):
    """A paid invoice is marked unpaid, then cancelled: Mollie issues a credit
    note in its own series. Cancelling again changes nothing."""
    invoice = await issue()
    await mollie.cancel_invoice(invoice.id)
    await mollie.cancel_invoice(invoice.id)

    documents = await every_document()
    assert [(d.kind, d.number, d.status) for d in documents] == [
        (InvoiceKind.CREDIT_NOTE, "C-00001", "issued"),
        (InvoiceKind.INVOICE, "I-00001", "cancelled"),
    ]
    assert documents[0].band_id == str(UUID(int=7))
    assert documents[0].payment_id is None


async def test_the_list_reads_every_page(mollie_fake, monkeypatch):
    """The documents come a page at a time."""
    for _ in range(3):
        await issue()

    real_get = httpx.AsyncClient.get

    async def small_pages(self, url, **kwargs):
        """Ask for pages of two."""
        return await real_get(self, str(url).replace("limit=250", "limit=2"), **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "get", small_pages)
    numbers = [document.number for document in await every_document()]
    assert numbers == ["I-00003", "I-00002", "I-00001"]


async def test_a_draft_and_an_unknown_type_are_read_as_mollie_gives_them(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A draft has no number: it is left out. A document of an unknown type
    counts as an invoice. Odd metadata names no payment."""
    page = {
        "_embedded": {
            "invoices": [
                {
                    "id": "invoice_1",
                    "status": "draft",
                    "totalAmount": {"value": "1.00"},
                },
                {
                    "id": "invoice_2",
                    "type": "something",
                    "invoiceNumber": "I-9",
                    "status": "paid",
                    "totalAmount": {"value": "1.00"},
                    "metadata": ["odd"],
                },
            ]
        },
        "_links": {"next": None},
    }
    answer(monkeypatch, response(200, page))
    [document] = await every_document()
    assert document.kind is InvoiceKind.INVOICE
    assert document.payment_id is None
    assert document.recipient_name == ""
    assert document.issued_at is None


async def test_a_pdf_comes_once_mollie_made_it(mollie_fake, mollie_app):
    """Mollie answers 404 for a few seconds after the document."""
    invoice = await issue()
    stored = mollie_app.state.fake.data["sales_invoices"][invoice.id]
    stored["pdfPending"] = True
    assert await mollie.invoice_pdf(invoice.id) is None

    del stored["pdfPending"]
    assert (await mollie.invoice_pdf(invoice.id) or b"").startswith(b"%PDF")


@pytest.mark.parametrize(
    ("body", "field"),
    [
        ({"detail": "Refused", "field": "recipient.email"}, "recipient.email"),
        ({"title": "Refused"}, None),
        ("Bad gateway", None),
    ],
)
async def test_an_invoice_refused_says_why(
    monkeypatch: pytest.MonkeyPatch, body: object, field: str | None
) -> None:
    """Mollie's reason and the field it blames, when it gives them."""
    answer(monkeypatch, response(422, body))
    with pytest.raises(MollieError) as refused:
        await issue()

    assert refused.value.status == 422
    assert refused.value.field == field


async def test_invoicing_out_of_reach_is_an_error_without_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A network failure is a MollieError too."""

    def down(request: httpx.Request) -> httpx.Response:
        """Fail as a network would."""
        raise httpx.ConnectError("down", request=request)

    monkeypatch.setattr(mollie, "_transport", httpx.MockTransport(down))
    with pytest.raises(MollieError) as refused:
        await every_document()

    assert refused.value.status is None


async def test_an_unpaid_invoice_is_cancelled_straight_away(mollie_fake, mollie_app):
    """An invoice Mollie already marked unpaid needs no reversal first."""
    invoice = await issue()
    mollie_app.state.fake.data["sales_invoices"][invoice.id]["status"] = "issued"
    await mollie.cancel_invoice(invoice.id)
    assert mollie_app.state.fake.data["sales_invoices"][invoice.id]["status"] == (
        "cancelled"
    )
