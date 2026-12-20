"""A stand-in for Mollie, for development and tests.

It answers the calls services/mollie.py makes and calls the webhooks as
Mollie does. Its pages play the customer: pay, refuse, cancel, settle a
direct debit or dispute a payment. It refuses live API keys.

In debug mode, the backend serves it at /fake-mollie when MOLLIE_API_URL
points there. It then keeps its data in backend/fake-mollie.json, so a reload
of the backend does not lose the payments the database refers to.
"""

import hashlib
import json
import logging
import os
import secrets
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from html import escape
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx2
from fastapi import BackgroundTasks, Depends, FastAPI, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from fanfaron.config import settings

logger = logging.getLogger(__name__)

FAKE_MOLLIE_PATH = "/fake-mollie"
_STORE = Path(__file__).resolve().parents[2] / "fake-mollie.json"
_HAL = "application/hal+json"

type Resource = dict[str, Any]

# What the customer can do on the payment page, by payment method.
_CHECKOUT_OUTCOMES = {
    "creditcard": ("paid", "failed", "canceled", "expired"),
    "banktransfer": ("paid", "expired"),
}
# What the developer can do to a payment from the list page.
_LATER_OUTCOMES = {"pending": ("paid", "failed"), "paid": ("chargeback",)}


class _Refusal(Exception):
    """An error answer, in Mollie's format."""

    def __init__(self, status: int, detail: str, field: str | None = None) -> None:
        """Keep the HTTP status, the reason and the field refused."""
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.field = field


def _now() -> str:
    """The current time, as Mollie writes it."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def _link(href: str, kind: str = _HAL) -> Resource:
    """A HAL link."""
    return {"href": href, "type": kind}


def _new_id(prefix: str) -> str:
    """An id in Mollie's style, such as "tr_5b1f0c9e2a"."""
    return f"{prefix}_{secrets.token_hex(5)}"


def _iban_is_valid(iban: str) -> bool:
    """Whether an IBAN passes the ISO 13616 checksum."""
    text = iban.replace(" ", "").upper()
    if len(text) < 15 or not text.isalnum():
        return False

    digits = "".join(str(int(char, 36)) for char in text[4:] + text[:4])
    return int(digits) % 97 == 1


def _amount_value(body: Resource) -> Decimal:
    """The amount of a request, refused when it is not euros."""
    amount = body.get("amount")
    if not isinstance(amount, dict) or amount.get("currency") != "EUR":
        raise _Refusal(422, "The amount must be in EUR", "amount")

    try:
        value = Decimal(str(amount.get("value")))
    except InvalidOperation:
        raise _Refusal(422, "The amount is invalid", "amount.value") from None

    if value < 0:
        raise _Refusal(422, "The amount is invalid", "amount.value")

    return value


class FakeMollie:
    """The fake's data: customers, mandates, payments, refunds, sales
    invoices."""

    def __init__(
        self, store: Path | None, webhooks: httpx2.AsyncBaseTransport | None
    ) -> None:
        """Load the data from `store`, if given and present."""
        self.store = store
        self.webhooks = webhooks
        self.data: dict[str, dict[str, Resource]] = {
            "customers": {},
            "mandates": {},
            "payments": {},
            "refunds": {},
            "sales_invoices": {},
            "idempotency": {},
        }
        if store is None or not store.exists():
            return

        try:
            self.data.update(json.loads(store.read_text()))
        except ValueError:
            logger.warning("Fake Mollie starts empty: %s is not valid JSON", store)

    def save(self) -> None:
        """Write the data to the store, if any, all at once."""
        if self.store is None:
            return

        draft = self.store.with_suffix(".tmp")
        draft.write_text(json.dumps(self.data, indent=1))
        os.replace(draft, self.store)

    def find(self, kind: str, resource_id: str) -> Resource:
        """A resource by id, or a 404."""
        resource = self.data[kind].get(resource_id)
        if resource is None:
            raise _Refusal(404, f"No {kind[:-1]} exists with token {resource_id}.")

        return resource

    def customer_mandate(self, customer_id: str, mandate_id: str) -> Resource:
        """A mandate of the customer, or a 404."""
        mandate = self.find("mandates", mandate_id)
        if mandate["customerId"] != customer_id:
            raise _Refusal(404, f"No mandate exists with token {mandate_id}.")

        return mandate

    async def call_webhook(self, payment_id: str) -> None:
        """Tell the app a payment changed, as Mollie does."""
        url = self.data["payments"][payment_id].get("webhookUrl")
        if not url:
            return

        try:
            async with httpx2.AsyncClient(transport=self.webhooks) as client:
                await client.post(url, data={"id": payment_id}, timeout=10)
        except httpx2.HTTPError:
            logger.warning("Fake Mollie could not reach the webhook %s", url)


def create_app(
    store: Path | None = None, webhooks: httpx2.AsyncBaseTransport | None = None
) -> FastAPI:
    """The fake Mollie, as an ASGI app."""
    fake = FakeMollie(store, webhooks)
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.fake = fake

    @app.exception_handler(_Refusal)
    async def refuse(_request: Request, refusal: Exception) -> Response:
        """Answer an error as Mollie does."""
        assert isinstance(refusal, _Refusal)
        body: Resource = {
            "status": refusal.status,
            "title": "Error",
            "detail": refusal.detail,
            "_links": {"documentation": _link("https://docs.mollie.com", "text/html")},
        }
        if refusal.field:
            body["field"] = refusal.field

        return JSONResponse(body, status_code=refusal.status, media_type=_HAL)

    def authorized(request: Request) -> None:
        """Accept a test API key only."""
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not key.startswith("test_"):
            raise _Refusal(401, "The fake Mollie takes test API keys only.")

    def base(request: Request) -> str:
        """The fake's own URL, without a trailing slash. Mounted in the
        backend, it is under the mount's path, which `base_url` leaves out."""
        root = request.scope.get("root_path", "")
        return f"{request.url.scheme}://{request.url.netloc}{root}".rstrip("/")

    async def created(
        request: Request, kind: str, build: Any, status_code: int = 201
    ) -> Response:
        """Create a resource once per idempotency key. As at Mollie, a key
        sent again with another body is refused."""
        key = request.headers.get("idempotency-key")
        digest = hashlib.sha256(await request.body()).hexdigest()
        seen = fake.data["idempotency"].get(key) if key else None
        if seen is not None and seen["body"] != digest:
            raise _Refusal(400, "The idempotency key was used with other parameters")

        if seen is not None:
            resource = fake.data[kind][seen["id"]]
            return JSONResponse(resource, status_code=status_code, media_type=_HAL)

        resource = build(await request.json())
        fake.data[kind][resource["id"]] = resource
        if key:
            fake.data["idempotency"][key] = {"id": resource["id"], "body": digest}

        fake.save()
        return JSONResponse(resource, status_code=status_code, media_type=_HAL)

    def payment_links(request: Request, payment: Resource) -> None:
        """Set the payment's links, the checkout page while it is open."""
        root = base(request)
        links = {
            "self": _link(f"{root}/v2/payments/{payment['id']}"),
            "dashboard": _link(f"{root}/", "text/html"),
        }
        if payment["status"] == "open":
            links["checkout"] = _link(f"{root}/checkout/{payment['id']}", "text/html")

        payment["_links"] = links

    def card_mandate(customer_id: str) -> Resource:
        """A card mandate, given by a first payment paid on the checkout page."""
        mandate: Resource = {
            "resource": "mandate",
            "id": _new_id("mdt"),
            "mode": "test",
            "method": "creditcard",
            "details": {
                "cardHolder": "Test Holder",
                "cardNumber": "4242",
                "cardExpiryDate": f"{date.today().year + 3}-12-31",
            },
            "signatureDate": date.today().isoformat(),
            "mandateReference": None,
            "status": "valid",
            "customerId": customer_id,
            "createdAt": _now(),
        }
        fake.data["mandates"][mandate["id"]] = mandate
        return mandate

    def settle(request: Request, payment: Resource, outcome: str) -> None:
        """Move a payment to `outcome`, as the customer or the bank would."""
        moment = _now()
        if outcome == "chargeback":
            payment["amountChargedBack"] = payment["amount"]
            mandate = fake.data["mandates"].get(payment.get("mandateId") or "")
            if mandate is not None:
                mandate["status"] = "invalid"
        elif outcome == "paid":
            payment["status"] = "paid"
            payment["paidAt"] = moment
            if payment["sequenceType"] == "first" and not payment.get("mandateId"):
                payment["mandateId"] = card_mandate(payment["customerId"])["id"]
        else:
            payment["status"] = outcome
            payment[f"{outcome}At"] = moment
            if outcome == "failed":
                payment["details"] = (
                    {"bankReasonCode": "AM04", "bankReason": "Insufficient funds"}
                    if payment.get("method") == "directdebit"
                    else {"failureReason": "insufficient_funds"}
                )

        payment_links(request, payment)
        fake.save()

    @app.post("/v2/customers", dependencies=[Depends(authorized)])
    async def create_customer(request: Request) -> Response:
        """Create a customer."""

        def build(body: Resource) -> Resource:
            """The customer."""
            customer_id = _new_id("cst")
            return {
                "resource": "customer",
                "id": customer_id,
                "mode": "test",
                "name": body.get("name"),
                "email": body.get("email"),
                "locale": body.get("locale"),
                "metadata": body.get("metadata"),
                "createdAt": _now(),
                "_links": {
                    "self": _link(f"{base(request)}/v2/customers/{customer_id}"),
                    "dashboard": _link(f"{base(request)}/", "text/html"),
                    "documentation": _link("https://docs.mollie.com", "text/html"),
                },
            }

        return await created(request, "customers", build)

    @app.post("/v2/payments", dependencies=[Depends(authorized)])
    async def create_payment(request: Request, background: BackgroundTasks) -> Response:
        """Create a payment. A recurring one is charged at once."""

        def build(body: Resource) -> Resource:
            """The payment, charged at once when it is recurring."""
            value = _amount_value(body)
            sequence = body.get("sequenceType", "oneoff")
            customer_id = body.get("customerId")
            if customer_id is not None:
                fake.find("customers", customer_id)

            payment: Resource = {
                "resource": "payment",
                "id": _new_id("tr"),
                "mode": "test",
                "description": body.get("description", ""),
                "amount": body["amount"],
                "sequenceType": sequence,
                "profileId": "pfl_fake",
                "status": "open",
                "createdAt": _now(),
                "method": body.get("method"),
                "customerId": customer_id,
                "mandateId": None,
                "redirectUrl": body.get("redirectUrl"),
                "webhookUrl": body.get("webhookUrl"),
                "metadata": body.get("metadata"),
                "locale": body.get("locale"),
            }
            if value == 0 and not (
                sequence == "first" and body.get("method") == "creditcard"
            ):
                raise _Refusal(422, "The amount is lower than the minimum", "amount")

            if sequence == "recurring":
                if customer_id is None or not body.get("mandateId"):
                    raise _Refusal(422, "A mandate is required", "mandateId")

                mandate = fake.customer_mandate(customer_id, body["mandateId"])
                if mandate["status"] != "valid":
                    raise _Refusal(422, "The mandate is not valid", "mandateId")

                payment["mandateId"] = mandate["id"]
                payment["method"] = mandate["method"]
                # A card is charged at once, a direct debit takes days.
                if mandate["method"] == "creditcard":
                    payment["status"] = "paid"
                    payment["paidAt"] = _now()
                else:
                    payment["status"] = "pending"

                background.add_task(fake.call_webhook, payment["id"])
            elif sequence == "first" and customer_id is None:
                raise _Refusal(422, "A customer is required", "customerId")
            elif sequence == "first" and body.get("method") != "creditcard":
                # Mollie has other ways to get a mandate. The app uses the card.
                raise _Refusal(422, "The fake makes card mandates only", "method")

            payment_links(request, payment)
            return payment

        return await created(request, "payments", build)

    @app.get("/v2/payments/{payment_id}", dependencies=[Depends(authorized)])
    async def get_payment(payment_id: str) -> Response:
        """A payment."""
        return JSONResponse(fake.find("payments", payment_id), media_type=_HAL)

    @app.get("/v2/customers/{customer_id}/payments", dependencies=[Depends(authorized)])
    async def list_payments(request: Request, customer_id: str) -> Response:
        """The customer's payments, newest first."""
        fake.find("customers", customer_id)
        limit = int(request.query_params.get("limit", "50"))
        payments = [
            payment
            for payment in reversed(fake.data["payments"].values())
            if payment.get("customerId") == customer_id
        ][:limit]
        body = {
            "count": len(payments),
            "_embedded": {"payments": payments},
            "_links": {
                "self": _link(str(request.url)),
                "previous": None,
                "next": None,
                "documentation": _link("https://docs.mollie.com", "text/html"),
            },
        }
        return JSONResponse(body, media_type=_HAL)

    @app.post(
        "/v2/customers/{customer_id}/mandates", dependencies=[Depends(authorized)]
    )
    async def create_mandate(request: Request, customer_id: str) -> Response:
        """Create a SEPA direct debit mandate."""
        fake.find("customers", customer_id)

        def build(body: Resource) -> Resource:
            """The mandate, once its IBAN is checked."""
            if body.get("method") != "directdebit":
                raise _Refusal(422, "Only direct debit mandates", "method")

            if not body.get("consumerName"):
                raise _Refusal(422, "The account holder is required", "consumerName")

            if not _iban_is_valid(str(body.get("consumerAccount", ""))):
                raise _Refusal(422, "The bank account is invalid", "consumerAccount")

            mandate_id = _new_id("mdt")
            root = base(request)
            return {
                "resource": "mandate",
                "id": mandate_id,
                "mode": "test",
                "method": "directdebit",
                "details": {
                    "consumerName": body["consumerName"],
                    "consumerAccount": body["consumerAccount"].replace(" ", ""),
                    "consumerBic": None,
                },
                "signatureDate": body.get("signatureDate"),
                "mandateReference": body.get("mandateReference"),
                "status": "valid",
                "customerId": customer_id,
                "createdAt": _now(),
                "_links": {
                    "self": _link(
                        f"{root}/v2/customers/{customer_id}/mandates/{mandate_id}"
                    ),
                    "customer": _link(f"{root}/v2/customers/{customer_id}"),
                    "documentation": _link("https://docs.mollie.com", "text/html"),
                },
            }

        return await created(request, "mandates", build)

    def mandate_body(request: Request, mandate: Resource) -> Resource:
        """A mandate with its links."""
        root = base(request)
        customer = f"{root}/v2/customers/{mandate['customerId']}"
        return mandate | {
            "_links": {
                "self": _link(f"{customer}/mandates/{mandate['id']}"),
                "customer": _link(customer),
                "documentation": _link("https://docs.mollie.com", "text/html"),
            }
        }

    @app.get(
        "/v2/customers/{customer_id}/mandates/{mandate_id}",
        dependencies=[Depends(authorized)],
    )
    async def get_mandate(
        request: Request, customer_id: str, mandate_id: str
    ) -> Response:
        """A mandate."""
        mandate = fake.customer_mandate(customer_id, mandate_id)
        return JSONResponse(mandate_body(request, mandate), media_type=_HAL)

    @app.delete(
        "/v2/customers/{customer_id}/mandates/{mandate_id}",
        dependencies=[Depends(authorized)],
    )
    async def revoke_mandate(customer_id: str, mandate_id: str) -> Response:
        """Revoke a mandate."""
        fake.customer_mandate(customer_id, mandate_id)["status"] = "invalid"
        fake.save()
        return Response(status_code=204)

    @app.post("/v2/payments/{payment_id}/refunds", dependencies=[Depends(authorized)])
    async def create_refund(request: Request, payment_id: str) -> Response:
        """Refund a paid payment, in full or in part."""
        payment = fake.find("payments", payment_id)

        def build(body: Resource) -> Resource:
            """The refund, counted on the payment."""
            value = _amount_value(body)
            refunded = Decimal(payment.get("amountRefunded", {}).get("value", "0"))
            if payment.get("amountChargedBack"):
                raise _Refusal(422, "The payment was charged back", "amount")

            if payment["status"] != "paid" or value + refunded > Decimal(
                payment["amount"]["value"]
            ):
                raise _Refusal(
                    422, "The amount is higher than what can be refunded", "amount"
                )

            payment["amountRefunded"] = {
                "currency": "EUR",
                "value": f"{value + refunded:.2f}",
            }
            refund_id = _new_id("re")
            root = base(request)
            return {
                "resource": "refund",
                "id": refund_id,
                "mode": "test",
                "description": body.get("description"),
                "amount": body["amount"],
                "metadata": None,
                "paymentId": payment_id,
                "status": "pending",
                "createdAt": _now(),
                "_links": {
                    "self": _link(
                        f"{root}/v2/payments/{payment_id}/refunds/{refund_id}"
                    ),
                    "payment": _link(f"{root}/v2/payments/{payment_id}"),
                    "documentation": _link("https://docs.mollie.com", "text/html"),
                },
            }

        return await created(request, "refunds", build)

    def invoice_number(kind: str) -> str:
        """The next number of an invoice ("I-00001") or a credit note
        ("C-00001"), each in its own series."""
        count = sum(
            1
            for invoice in fake.data["sales_invoices"].values()
            if invoice["type"] == kind and invoice.get("invoiceNumber")
        )
        return f"{'C' if kind == 'credit_note' else 'I'}-{count + 1:05d}"

    def invoice_links(request: Request, invoice: Resource) -> None:
        """Set the invoice's links."""
        root = f"{base(request)}/v2/sales-invoices/{invoice['id']}"
        invoice["_links"] = {
            "self": _link(root),
            "pdfLink": _link(f"{root}/pdf", "application/pdf"),
            "documentation": _link("https://docs.mollie.com", "text/html"),
        }

    def check_recipient(recipient: Any) -> None:
        """Refuse a recipient Mollie would refuse."""
        if not isinstance(recipient, dict) or not recipient.get("email"):
            raise _Refusal(422, "The recipient email is required", "recipient.email")

        if recipient.get("type") == "consumer":
            for name in ("givenName", "familyName"):
                if len(str(recipient.get(name) or "")) < 2:
                    raise _Refusal(
                        422,
                        f"Field 'recipient.{name}' must be provided",
                        f"recipient.{name}",
                    )
        elif not recipient.get("organizationNumber") and not recipient.get("vatNumber"):
            raise _Refusal(
                422,
                "Either organizationNumber or vatNumber has to be provided",
                "recipient.organizationNumber",
            )

    @app.post("/v2/sales-invoices", dependencies=[Depends(authorized)])
    async def create_sales_invoice(request: Request) -> Response:
        """Issue an invoice. The fake knows the paid status only: the app
        marks every invoice paid by its payment."""

        def build(body: Resource) -> Resource:
            """The invoice, numbered."""
            check_recipient(body.get("recipient"))
            details = body.get("paymentDetails") or {}
            if body.get("status") != "paid" or not details.get("sourceReference"):
                raise _Refusal(422, "The fake issues paid invoices only", "status")

            lines = body.get("lines") or []
            if not lines or any(len(line["description"]) > 100 for line in lines):
                raise _Refusal(422, "The lines are invalid", "lines")

            total = sum(
                Decimal(line["unitPrice"]["value"]) * line["quantity"] for line in lines
            )
            moment = _now()
            invoice: Resource = {
                "resource": "sales-invoice",
                "id": _new_id("invoice"),
                "mode": "test",
                "type": "invoice",
                "invoiceNumber": invoice_number("invoice"),
                "status": "paid",
                "recipientIdentifier": body.get("recipientIdentifier"),
                "recipient": body["recipient"],
                "lines": lines,
                "memo": body.get("memo"),
                "metadata": body.get("metadata"),
                "paymentDetails": [details | {"paidAt": moment}],
                "emailDetails": body.get("emailDetails"),
                "totalAmount": {"currency": "EUR", "value": f"{total:.2f}"},
                "amountDue": {"currency": "EUR", "value": "0.00"},
                "createdAt": moment,
                "issuedAt": moment,
                "paidAt": moment,
            }
            invoice_links(request, invoice)
            return invoice

        return await created(request, "sales_invoices", build)

    @app.get("/v2/sales-invoices", dependencies=[Depends(authorized)])
    async def list_sales_invoices(request: Request) -> Response:
        """The invoices and credit notes, newest first, a page at a time."""
        limit = int(request.query_params.get("limit", "50"))
        invoices = list(reversed(fake.data["sales_invoices"].values()))
        ids = [invoice["id"] for invoice in invoices]
        start = request.query_params.get("from")
        first = ids.index(start) if start in ids else 0
        page_items = invoices[first : first + limit]
        rest = invoices[first + limit :]
        root = f"{base(request)}/v2/sales-invoices"
        body = {
            "count": len(page_items),
            "_embedded": {"invoices": page_items},
            "_links": {
                "self": _link(str(request.url)),
                "previous": None,
                "next": (
                    _link(f"{root}?from={rest[0]['id']}&limit={limit}")
                    if rest
                    else None
                ),
                "documentation": _link("https://docs.mollie.com", "text/html"),
            },
        }
        return JSONResponse(body, media_type=_HAL)

    @app.get("/v2/sales-invoices/{invoice_id}", dependencies=[Depends(authorized)])
    async def get_sales_invoice(invoice_id: str) -> Response:
        """An invoice or a credit note."""
        return JSONResponse(fake.find("sales_invoices", invoice_id), media_type=_HAL)

    @app.patch("/v2/sales-invoices/{invoice_id}", dependencies=[Depends(authorized)])
    async def update_sales_invoice(request: Request, invoice_id: str) -> Response:
        """Mark a paid invoice unpaid, or cancel an unpaid one. Cancelling
        issues a credit note, as Mollie does."""
        invoice = fake.find("sales_invoices", invoice_id)
        status = (await request.json()).get("status")
        if status == "payment-reversed" and invoice["status"] == "paid":
            invoice["status"] = "payment-reversed"
        elif status == "cancelled" and invoice["status"] in (
            "issued",
            "payment-reversed",
        ):
            invoice["status"] = "cancelled"
            credit: Resource = {
                key: invoice[key]
                for key in ("recipientIdentifier", "recipient", "lines", "totalAmount")
            } | {
                "resource": "sales-invoice",
                "id": _new_id("invoice"),
                "mode": "test",
                "type": "credit_note",
                "invoiceNumber": invoice_number("credit_note"),
                "status": "issued",
                "metadata": None,
                "createdAt": _now(),
                "issuedAt": _now(),
            }
            invoice_links(request, credit)
            fake.data["sales_invoices"][credit["id"]] = credit
        else:
            raise _Refusal(
                422, f"Cannot move a {invoice['status']} invoice to {status}", "status"
            )

        fake.save()
        return JSONResponse(invoice, media_type=_HAL)

    @app.get("/v2/sales-invoices/{invoice_id}/pdf", dependencies=[Depends(authorized)])
    async def sales_invoice_pdf(invoice_id: str) -> Response:
        """The document's PDF. An invoice marked `pdfPending` has none yet, as
        at Mollie in the seconds after it is issued."""
        invoice = fake.find("sales_invoices", invoice_id)
        if invoice.get("pdfPending"):
            raise _Refusal(404, f"No entity exists with token {invoice_id}")

        return Response(
            f"%PDF-1.4\n% {invoice['invoiceNumber']}\n%%EOF\n".encode(),
            media_type="application/pdf",
        )

    def page(title: str, body: str) -> HTMLResponse:
        """A plain page of the fake."""
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8>"
            '<meta name=viewport content="width=device-width">'
            f"<title>{escape(title)}</title>"
            "<style>body{font:16px system-ui;max-width:40rem;margin:2rem auto;"
            "padding:0 1rem}button{margin:0 .5rem .5rem 0;padding:.5rem 1rem}"
            "td{padding:.25rem .5rem;vertical-align:top}</style>"
            f"<h1>{escape(title)}</h1>{body}"
        )

    def buttons(action: str, outcomes: tuple[str, ...]) -> str:
        """A form with one button per outcome."""
        return (
            f'<form method=post action="{escape(action)}">'
            + "".join(
                f'<button name=outcome value="{outcome}">{outcome}</button>'
                for outcome in outcomes
            )
            + "</form>"
        )

    @app.get("/checkout/{payment_id}")
    async def checkout(request: Request, payment_id: str) -> Response:
        """The page where the customer pays."""
        payment = fake.find("payments", payment_id)
        if payment["status"] != "open":
            return page(
                "Fake Mollie", f"<p>This payment is {escape(payment['status'])}.</p>"
            )

        method = payment.get("method") or "creditcard"
        outcomes = _CHECKOUT_OUTCOMES.get(method, _CHECKOUT_OUTCOMES["creditcard"])
        amount = payment["amount"]["value"]
        return page(
            "Fake Mollie",
            f"<p>{escape(payment['description'])}</p>"
            f"<p><strong>{escape(amount)} EUR</strong> by {escape(method)}</p>"
            + buttons(f"{base(request)}/checkout/{payment_id}", outcomes),
        )

    @app.post("/checkout/{payment_id}")
    async def pay(
        request: Request,
        payment_id: str,
        background: BackgroundTasks,
        outcome: Annotated[str, Form()],
    ) -> Response:
        """The customer's answer on the payment page."""
        payment = fake.find("payments", payment_id)
        method = payment.get("method") or "creditcard"
        if payment["status"] != "open" or outcome not in _CHECKOUT_OUTCOMES.get(
            method, _CHECKOUT_OUTCOMES["creditcard"]
        ):
            raise _Refusal(422, f"Cannot {outcome} this payment")

        payment["method"] = method
        settle(request, payment, outcome)
        background.add_task(fake.call_webhook, payment_id)
        redirect = payment.get("redirectUrl")
        if not redirect:
            return page("Fake Mollie", f"<p>The payment is {escape(outcome)}.</p>")

        return RedirectResponse(redirect, status_code=303)

    @app.get("/")
    async def dashboard(request: Request) -> Response:
        """The payments, newest first, with what can still happen to them."""
        rows = []
        for payment in reversed(fake.data["payments"].values()):
            state = (
                "chargeback" if payment.get("amountChargedBack") else payment["status"]
            )
            outcomes = () if state == "chargeback" else _LATER_OUTCOMES.get(state, ())
            rows.append(
                f"<tr><td>{escape(payment['id'])}<br>{escape(payment['createdAt'])}</td>"
                f"<td>{escape(payment['description'])}<br>"
                f"{escape(payment['amount']['value'])} EUR, "
                f"{escape(str(payment.get('method')))}, {escape(state)}</td>"
                f"<td>{buttons(f'{base(request)}/payments/{payment["id"]}', outcomes)}"
                "</td></tr>"
            )

        return page("Fake Mollie payments", f"<table>{''.join(rows)}</table>")

    @app.post("/payments/{payment_id}")
    async def happen(
        request: Request,
        payment_id: str,
        background: BackgroundTasks,
        outcome: Annotated[str, Form()],
    ) -> Response:
        """Settle a direct debit, or dispute a paid payment."""
        payment = fake.find("payments", payment_id)
        if payment.get("amountChargedBack") or outcome not in _LATER_OUTCOMES.get(
            payment["status"], ()
        ):
            raise _Refusal(422, f"Cannot {outcome} this payment")

        settle(request, payment, outcome)
        background.add_task(fake.call_webhook, payment_id)
        return RedirectResponse(f"{base(request)}/", status_code=303)

    return app


def mount(app: FastAPI) -> bool:
    """Serve the fake at /fake-mollie, in debug mode, when MOLLIE_API_URL
    points there. True when it does."""
    path = urlsplit(settings.mollie_api_url).path.rstrip("/")
    if not settings.debug or path != FAKE_MOLLIE_PATH:
        return False

    # The webhooks go to this backend, whatever host APP_URL names: a
    # development setup without APP_URL would call production.
    webhooks = httpx2.ASGITransport(app=app)
    store = settings.fake_mollie_store or _STORE
    app.mount(FAKE_MOLLIE_PATH, create_app(store=store, webhooks=webhooks))
    return True
