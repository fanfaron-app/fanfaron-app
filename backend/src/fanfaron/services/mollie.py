"""The app's only access to Mollie.

No type of the Mollie SDK leaves this module. Amounts are in cents here, and
in euros, as strings, at Mollie. Every call opens its own connection: the API
and the workers run calls in different event loops.

The SDK still needs httpx 1 (see backend/UPSTREAM.md), the rest of the backend
uses httpx2.

The sales invoices go through plain HTTP calls: the SDK drops their `type`,
which tells a credit note from an invoice, and cannot fetch their PDF.
"""

import hashlib
import json
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum, StrEnum
from typing import Any, Protocol
from uuid import UUID

import httpx
from mollie import ClientSDK, Security, models
from mollie.types.basemodel import Unset
from mollie.utils import BackoffStrategy, RetryConfig

from fanfaron.config import settings
from fanfaron.models.billing import (
    CustomerKind,
    InvoiceKind,
    MandateMethod,
    PaymentMethod,
    PaymentStatus,
)

_TIMEOUT_MS = 10_000

# The SDK's default, written out. A 429, a 5xx or a connection error is tried
# again for up to 7.5 s. The first wait is 0.5 s, then each wait doubles, up to
# 5 s, plus up to 1 s at random. Tests shorten it.
_RETRIES = RetryConfig("backoff", BackoffStrategy(500, 5000, 2, 7500), True)

# Tests set it to reach the fake Mollie without a server.
_transport: httpx.AsyncBaseTransport | None = None

# Mollie's page in the language of the person who pays.
_LOCALES = {
    "de": models.Locale2.DE_DE,
    "en": models.Locale2.EN_US,
    "es": models.Locale2.ES_ES,
    "fr": models.Locale2.FR_FR,
    "it": models.Locale2.IT_IT,
    "nl": models.Locale2.NL_NL,
    "pt-PT": models.Locale2.PT_PT,
}

_METHODS = {
    PaymentMethod.CARD: models.MethodEnum.CREDITCARD,
    PaymentMethod.DIRECT_DEBIT: models.MethodEnum.DIRECTDEBIT,
    PaymentMethod.BANK_TRANSFER: models.MethodEnum.BANKTRANSFER,
}
_PAYMENT_METHODS = {mollie.value: ours for ours, mollie in _METHODS.items()}
_MANDATE_METHODS = {
    "creditcard": MandateMethod.CARD,
    "directdebit": MandateMethod.DIRECT_DEBIT,
}
# PaymentStatus.CREATING is ours: Mollie never sends it.
_PAYMENT_STATUSES = {
    status.value: status
    for status in PaymentStatus
    if status is not PaymentStatus.CREATING
}


class MollieError(Exception):
    """Mollie refused a call, or could not be reached."""

    def __init__(
        self, detail: str, *, status: int | None = None, field: str | None = None
    ) -> None:
        """Keep Mollie's reason, its HTTP status and the field it blames."""
        super().__init__(detail)
        self.detail = detail
        self.status = status
        """None when Mollie did not answer."""
        self.field = field
        """The request field Mollie refused, such as "consumerAccount"."""


class Sequence(StrEnum):
    """Where a payment stands in a series of payments."""

    ONEOFF = "oneoff"
    """A single payment, such as a year paid by bank transfer."""
    FIRST = "first"
    """Paid on Mollie's page. Gives a mandate for the next ones."""
    RECURRING = "recurring"
    """Charged with a mandate, without the customer."""


class MandateState(StrEnum):
    """Whether Mollie can charge a mandate."""

    VALID = "valid"
    PENDING = "pending"
    """The first payment has not gone through yet."""
    INVALID = "invalid"


@dataclass(frozen=True)
class MolliePayment:
    """A payment as Mollie sees it."""

    id: str
    status: PaymentStatus
    method: PaymentMethod | None
    """None for a way to pay the app does not offer."""
    amount_cents: int
    mandate_id: str | None
    checkout_url: str | None
    """Mollie's page, while the customer has something to do there."""
    charged_back_cents: int
    refunded_cents: int
    paid_at: datetime | None
    failed_at: datetime | None
    failure_reason: str | None
    metadata: dict[str, str]


@dataclass(frozen=True)
class MollieMandate:
    """A card or a SEPA direct debit mandate, as Mollie sees it."""

    id: str
    method: MandateMethod
    state: MandateState
    reference: str | None
    holder_name: str | None
    iban_last4: str | None
    card_last4: str | None
    card_expires_on: date | None


def _given[T](value: T | Unset | None) -> T | None:
    """None for a field Mollie left out or set to null."""
    return None if value is None or isinstance(value, Unset) else value


def _text(value: object) -> str:
    """The string behind one of the SDK's enums, known to it or not."""
    return str(value.value) if isinstance(value, Enum) else str(value)


def _key(prefix: str, *parts: object) -> str:
    """An idempotency key for a request with these values.

    Mollie answers 400 to a key sent again with other values. A key made from
    the values lets a corrected request through, and replays the same one.
    """
    digest = hashlib.sha256("\n".join(map(str, parts)).encode()).hexdigest()
    return f"{prefix}-{digest[:32]}"


def _amount(cents: int) -> models.Amount:
    """An amount in euros, as Mollie writes it: "10.00"."""
    if cents < 0:
        raise ValueError(f"A negative amount: {cents} cents")

    return models.Amount(currency="EUR", value=f"{cents // 100}.{cents % 100:02d}")


def _cents(value: str) -> int:
    """Cents from an amount as Mollie writes it."""
    return int(Decimal(value) * 100)


class _Amount(Protocol):
    """An amount in one of the SDK's many amount classes."""

    value: str


def _total(amount: _Amount | Unset | None) -> int:
    """Cents from an amount Mollie may leave out."""
    given = _given(amount)
    return _cents(given.value) if given else 0


def _moment(value: str | Unset | None) -> datetime | None:
    """A date and time Mollie gives in ISO 8601."""
    text = _given(value)
    return datetime.fromisoformat(text) if text else None


def _refusal(error: models.ClientError) -> MollieError:
    """Mollie's reason and the field it blames, from an error response."""
    try:
        body: Any = json.loads(error.body)
    except ValueError:
        body = None

    if not isinstance(body, dict):
        return MollieError(error.message, status=error.status_code)

    field = body.get("field")
    return MollieError(
        str(body.get("detail") or error.message),
        status=error.status_code,
        field=field if isinstance(field, str) else None,
    )


@asynccontextmanager
async def _mollie() -> AsyncGenerator[ClientSDK]:
    """A Mollie client for one call. Mollie's refusals and network failures
    become MollieError."""
    async with httpx.AsyncClient(transport=_transport) as http:
        sdk = ClientSDK(
            security=Security(api_key=settings.mollie_api_key),
            server_url=settings.mollie_api_url,
            async_client=http,
            timeout_ms=_TIMEOUT_MS,
            retry_config=_RETRIES,
        )
        try:
            yield sdk
        except models.ClientError as error:
            raise _refusal(error) from error
        except (models.NoResponseError, httpx.HTTPError) as error:
            raise MollieError(f"Mollie did not answer: {error!r}") from error


def _failure_reason(details: models.PaymentDetails | Unset | None) -> str | None:
    """Why a payment failed: the bank's words for a direct debit, Mollie's code
    for a card."""
    given = _given(details)
    if given is None:
        return None

    bank_reason = _given(given.bank_reason)
    if bank_reason:
        return bank_reason

    failure = _given(given.failure_reason)
    return _text(failure) if failure else None


def _payment(
    payment: models.PaymentResponse
    | models.PaymentResponseEmbedded
    | models.ListPaymentResponse,
) -> MolliePayment:
    """Our view of a payment Mollie sent."""
    status = _PAYMENT_STATUSES.get(_text(payment.status))
    if status is None:
        raise MollieError(f"Unknown payment status: {_text(payment.status)}")

    method = _given(payment.method)
    checkout = _given(payment.links.checkout)
    metadata = _given(payment.metadata)
    return MolliePayment(
        id=payment.id,
        status=status,
        method=_PAYMENT_METHODS.get(_text(method)) if method else None,
        amount_cents=_cents(payment.amount.value),
        mandate_id=_given(payment.mandate_id),
        checkout_url=checkout.href if checkout else None,
        charged_back_cents=_total(payment.amount_charged_back),
        refunded_cents=_total(payment.amount_refunded),
        paid_at=_moment(payment.paid_at),
        failed_at=_moment(payment.failed_at),
        failure_reason=_failure_reason(payment.details),
        metadata=(
            {str(key): str(value) for key, value in metadata.items()}
            if isinstance(metadata, dict)
            else {}
        ),
    )


def _mandate(mandate: models.MandateResponse) -> MollieMandate:
    """Our view of a mandate Mollie sent."""
    method = _MANDATE_METHODS.get(_text(mandate.method))
    if method is None:
        raise MollieError(f"Unknown mandate method: {_text(mandate.method)}")

    try:
        state = MandateState(_text(mandate.status))
    except ValueError:
        raise MollieError(f"Unknown mandate status: {_text(mandate.status)}") from None

    details = mandate.details
    iban = _given(details.consumer_account)
    expiry = _given(details.card_expiry_date)
    return MollieMandate(
        id=mandate.id,
        method=method,
        state=state,
        reference=_given(mandate.mandate_reference),
        holder_name=_given(details.consumer_name),
        iban_last4=iban[-4:] if iban else None,
        card_last4=_given(details.card_number),
        card_expires_on=date.fromisoformat(expiry) if expiry else None,
    )


async def create_customer(*, name: str, email: str | None, band_id: UUID) -> str:
    """Create the Mollie customer of a band, and return its id."""
    async with _mollie() as mollie:
        customer = await mollie.customers.create_async(
            idempotency_key=_key("customer", band_id, name, email),
            entity_customer=models.EntityCustomer(
                name=name, email=email, metadata={"band": str(band_id)}
            ),
        )

    return customer.id


async def create_payment(
    *,
    payment_id: UUID,
    sequence: Sequence,
    amount_cents: int,
    description: str,
    customer_id: str,
    webhook_url: str,
    method: PaymentMethod,
    mandate_id: str | None = None,
    redirect_url: str | None = None,
    locale: str | None = None,
) -> MolliePayment:
    """Create a payment for the row `payment_id` of our payment table.

    The row's id is the idempotency key, and goes in the metadata to find the
    payment again when Mollie's answer is lost.
    """
    request = models.PaymentRequest(
        description=description,
        amount=_amount(amount_cents),
        sequence_type=models.SequenceType(sequence.value),
        customer_id=customer_id,
        webhook_url=webhook_url,
        metadata={"payment": str(payment_id)},
        method=_METHODS[method],
    )
    if mandate_id is not None:
        request.mandate_id = mandate_id

    if redirect_url is not None:
        request.redirect_url = redirect_url

    if locale in _LOCALES:
        request.locale = _LOCALES[locale]

    async with _mollie() as mollie:
        payment = await mollie.payments.create_async(
            idempotency_key=str(payment_id), payment_request=request
        )

    return _payment(payment)


async def get_payment(mollie_payment_id: str) -> MolliePayment:
    """A payment, as Mollie has it now."""
    async with _mollie() as mollie:
        payment = await mollie.payments.get_async(payment_id=mollie_payment_id)

    return _payment(payment)


async def find_payment(customer_id: str, payment_id: UUID) -> MolliePayment | None:
    """The payment created for our row `payment_id`, among the customer's
    latest, when Mollie's answer to its creation was lost."""
    async with _mollie() as mollie:
        page = await mollie.customers.list_payments_async(
            customer_id=customer_id, limit=250
        )

    # The SDK types the page as optional, but only a next page can be None.
    payments = page.result.embedded.payments if page else None
    for payment in payments or []:
        metadata = _given(payment.metadata)
        if isinstance(metadata, dict) and metadata.get("payment") == str(payment_id):
            return _payment(payment)

    return None


async def create_direct_debit_mandate(
    *,
    customer_id: str,
    holder_name: str,
    iban: str,
    signed_on: date,
    reference: str,
) -> MollieMandate:
    """Record a SEPA direct debit mandate signed in the app.

    Mollie checks the IBAN: a MollieError with the field "consumerAccount"
    means it refused it.
    """
    async with _mollie() as mollie:
        mandate = await mollie.mandates.create_async(
            customer_id=customer_id,
            idempotency_key=_key(
                "mandate", customer_id, holder_name, iban, signed_on, reference
            ),
            mandate_request=models.MandateRequest(
                method=models.MandateMethod.DIRECTDEBIT,
                consumer_name=holder_name,
                consumer_account=iban,
                signature_date=signed_on.isoformat(),
                mandate_reference=reference,
            ),
        )

    return _mandate(mandate)


async def get_mandate(customer_id: str, mandate_id: str) -> MollieMandate:
    """A mandate, as Mollie has it now."""
    async with _mollie() as mollie:
        mandate = await mollie.mandates.get_async(
            customer_id=customer_id, mandate_id=mandate_id
        )

    return _mandate(mandate)


async def mandate_account(customer_id: str, mandate_id: str) -> str | None:
    """The full IBAN of a direct debit mandate, to sign another one on the
    same account. It never leaves the server."""
    async with _mollie() as mollie:
        mandate = await mollie.mandates.get_async(
            customer_id=customer_id, mandate_id=mandate_id
        )

    return _given(mandate.details.consumer_account)


async def revoke_mandate(customer_id: str, mandate_id: str) -> None:
    """Stop Mollie from charging a mandate."""
    async with _mollie() as mollie:
        await mollie.mandates.revoke_async(
            customer_id=customer_id, mandate_id=mandate_id
        )


async def refund_payment(
    mollie_payment_id: str, *, amount_cents: int, description: str
) -> str:
    """Refund a payment, and return the refund's id.

    The app refunds a payment once, in full. Asking again within an hour
    returns the same refund.
    """
    async with _mollie() as mollie:
        refund = await mollie.refunds.create_async(
            payment_id=mollie_payment_id,
            idempotency_key=_key("refund", mollie_payment_id, amount_cents),
            refund_request=models.RefundRequest(
                amount=_amount(amount_cents), description=description
            ),
        )

    return refund.id


@dataclass(frozen=True)
class InvoiceRecipient:
    """Who an invoice is made out to, and where Mollie sends it."""

    kind: CustomerKind
    name: str
    """The band's name, for an organization."""
    given_name: str | None
    family_name: str | None
    """The person who pays, for a person."""
    organization_number: str | None
    email: str
    street: str
    postal_code: str
    city: str
    country: str


@dataclass(frozen=True)
class InvoiceLine:
    """A line of an invoice, at no VAT."""

    description: str
    """100 characters at most."""
    amount_cents: int


@dataclass(frozen=True)
class MollieInvoice:
    """An invoice or a credit note, as Mollie has it."""

    id: str
    kind: InvoiceKind
    number: str | None
    """None for a draft."""
    status: str
    issued_at: datetime | None
    amount_cents: int
    band_id: str | None
    """The recipient's identifier: the app sends the band's id."""
    recipient_name: str
    payment_id: str | None
    """Our payment row, for an invoice the app asked for."""


_INVOICE_KINDS = {
    "invoice": InvoiceKind.INVOICE,
    "credit_note": InvoiceKind.CREDIT_NOTE,
}


def _recipient(recipient: InvoiceRecipient) -> dict[str, Any]:
    """The recipient as Mollie takes it: a business needs its number, a
    consumer both names."""
    body: dict[str, Any] = {
        "email": recipient.email,
        "streetAndNumber": recipient.street,
        "postalCode": recipient.postal_code,
        "city": recipient.city,
        "country": recipient.country,
        "locale": "fr_FR",
    }
    if recipient.kind is CustomerKind.PERSON:
        return body | {
            "type": "consumer",
            "givenName": recipient.given_name,
            "familyName": recipient.family_name,
        }

    return body | {
        "type": "business",
        "organizationName": recipient.name,
        "organizationNumber": recipient.organization_number,
    }


def _invoice(body: dict[str, Any]) -> MollieInvoice:
    """Our view of an invoice Mollie sent."""
    recipient = body.get("recipient") or {}
    names = (recipient.get("givenName"), recipient.get("familyName"))
    metadata = body.get("metadata")
    return MollieInvoice(
        id=body["id"],
        kind=_INVOICE_KINDS.get(body.get("type", ""), InvoiceKind.INVOICE),
        number=body.get("invoiceNumber"),
        status=body["status"],
        issued_at=_moment(body.get("issuedAt")),
        amount_cents=_cents(body["totalAmount"]["value"]),
        band_id=body.get("recipientIdentifier"),
        recipient_name=recipient.get("organizationName")
        or " ".join(name for name in names if name),
        payment_id=(
            str(metadata["payment"])
            if isinstance(metadata, dict) and "payment" in metadata
            else None
        ),
    )


@asynccontextmanager
async def _http() -> AsyncGenerator[httpx.AsyncClient]:
    """A plain client for Mollie's API. Network failures become MollieError."""
    async with httpx.AsyncClient(
        transport=_transport,
        base_url=settings.mollie_api_url,
        headers={"Authorization": f"Bearer {settings.mollie_api_key}"},
        timeout=_TIMEOUT_MS / 1000,
    ) as http:
        try:
            yield http
        except httpx.HTTPError as error:
            raise MollieError(f"Mollie did not answer: {error!r}") from error


def _checked(response: httpx.Response) -> httpx.Response:
    """The response, or Mollie's refusal as a MollieError."""
    if response.is_success:
        return response

    try:
        body: Any = response.json()
    except ValueError:
        body = None

    if not isinstance(body, dict):
        raise MollieError(response.text, status=response.status_code)

    field = body.get("field")
    raise MollieError(
        str(body.get("detail") or response.reason_phrase),
        status=response.status_code,
        field=field if isinstance(field, str) else None,
    )


async def create_invoice(
    *,
    payment_id: UUID,
    mollie_payment_id: str,
    band_id: UUID,
    recipient: InvoiceRecipient,
    lines: list[InvoiceLine],
    memo: str,
    email_subject: str,
    email_body: str,
) -> MollieInvoice:
    """Issue the invoice of a paid payment. Mollie sends it by e-mail.

    The invoice is marked paid by the payment: Mollie charges nothing more.
    Our payment row goes in the metadata, to find the invoice again when
    Mollie's answer is lost.
    """
    body = {
        "status": "paid",
        "recipientIdentifier": str(band_id),
        "recipient": _recipient(recipient),
        "lines": [
            {
                "description": line.description,
                "quantity": 1,
                "vatRate": "0.00",
                "unitPrice": _amount(line.amount_cents).model_dump(),
            }
            for line in lines
        ],
        "memo": memo,
        "metadata": {"payment": str(payment_id)},
        "paymentDetails": {"source": "payment", "sourceReference": mollie_payment_id},
        "emailDetails": {"subject": email_subject, "body": email_body},
    }
    async with _http() as http:
        response = await http.post(
            "/v2/sales-invoices",
            json=body,
            # From the payment only: a retry with a changed address must not
            # issue a second invoice.
            headers={"Idempotency-Key": _key("invoice", payment_id)},
        )

    return _invoice(_checked(response).json())


async def cancel_invoice(mollie_invoice_id: str) -> None:
    """Cancel an invoice. Mollie then issues a credit note, and sends it.

    A paid invoice is marked unpaid first, as Mollie asks. An invoice already
    cancelled is left as it is.
    """
    async with _http() as http:
        path = f"/v2/sales-invoices/{mollie_invoice_id}"
        status = _checked(await http.get(path)).json()["status"]
        if status == "cancelled":
            return

        if status == "paid":
            _checked(await http.patch(path, json={"status": "payment-reversed"}))

        _checked(await http.patch(path, json={"status": "cancelled"}))


async def invoice_pages() -> AsyncGenerator[list[MollieInvoice]]:
    """The invoices and credit notes of the account, newest first, a page at
    a time, drafts left out. The caller stops when it has read enough."""
    url: str | None = "/v2/sales-invoices?limit=250"
    async with _http() as http:
        while url is not None:
            page = _checked(await http.get(url)).json()
            yield [
                invoice
                for invoice in map(_invoice, page["_embedded"]["invoices"])
                if invoice.number is not None
            ]
            following = page["_links"].get("next")
            url = following["href"] if following else None


async def invoice_pdf(mollie_invoice_id: str) -> bytes | None:
    """The PDF of an invoice or a credit note. None while Mollie is still
    making it: it comes a few seconds after the document."""
    async with _http() as http:
        response = await http.get(f"/v2/sales-invoices/{mollie_invoice_id}/pdf")

    if response.status_code == 404:
        return None

    return _checked(response).content
