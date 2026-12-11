"""A band's subscription, for its board, the webhook Mollie calls, and the
prices anyone can read."""

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Form, status
from fastapi.responses import RedirectResponse
from pydantic import ConfigDict, Field, field_validator, model_validator

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    CustomerKind,
    Fanfare,
    Invoice,
    InvoiceKind,
    Mandate,
    MandateMethod,
    PaymentKind,
    PaymentStatus,
    Rhythm,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    ClientIP,
    CurrentUser,
    DbSession,
    RequestModel,
    allowed_when_read_only,
    defer_follow_ups,
    require_board,
)
from fanfaron.schemas import DocModel
from fanfaron.services import billing, invoicing
from fanfaron.services.billing import (
    AMOUNT_CAP,
    GRACE,
    MANDATE_TEXT_VERSION,
    SALES_TERMS_VERSION,
    BillingError,
    Consent,
    Invoicee,
    Overview,
    Refusal,
)
from fanfaron.services.cover import FREE_MONTHS, CoverState, launched
from fanfaron.services.mollie import MollieError
from fanfaron.services.storage import private_files

router = APIRouter(
    prefix="/api/fanfare/{slug}/billing",
    tags=["billing"],
    dependencies=[Depends(require_board), Depends(defer_follow_ups)],
)
webhook_router = APIRouter(
    prefix="/api/billing", tags=["billing"], dependencies=[Depends(defer_follow_ups)]
)
prices_router = APIRouter(prefix="/api/billing", tags=["billing"])

_REFUSALS: dict[Refusal, tuple[int, ErrorCode]] = {
    Refusal.DEMO_BAND: (status.HTTP_403_FORBIDDEN, ErrorCode.DEMO_BAND_NOT_BILLED),
    Refusal.BAND_BEING_DELETED: (
        status.HTTP_409_CONFLICT,
        ErrorCode.BAND_SCHEDULED_FOR_DELETION,
    ),
    Refusal.NOT_LAUNCHED: (status.HTTP_409_CONFLICT, ErrorCode.BILLING_NOT_OPEN),
    Refusal.ALREADY_COVERED: (status.HTTP_409_CONFLICT, ErrorCode.ALREADY_COVERED),
    Refusal.ALREADY_SUBSCRIBED: (
        status.HTTP_409_CONFLICT,
        ErrorCode.ALREADY_SUBSCRIBED,
    ),
    Refusal.NOT_SUBSCRIBED: (status.HTTP_409_CONFLICT, ErrorCode.NOT_SUBSCRIBED),
    Refusal.NOTHING_DUE: (status.HTTP_409_CONFLICT, ErrorCode.NOTHING_DUE),
    Refusal.INVALID_IBAN: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.INVALID_IBAN,
    ),
    Refusal.PAYMENT_REFUSED: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.PAYMENT_REFUSED,
    ),
    Refusal.PAYMENT_UNAVAILABLE: (
        status.HTTP_503_SERVICE_UNAVAILABLE,
        ErrorCode.PAYMENT_UNAVAILABLE,
    ),
    Refusal.NO_ACCOUNT_TO_REUSE: (
        status.HTTP_409_CONFLICT,
        ErrorCode.NO_ACCOUNT_TO_REUSE,
    ),
    Refusal.IMMEDIATE_START_REQUIRED: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.IMMEDIATE_START_REQUIRED,
    ),
    Refusal.EMAIL_REQUIRED: (status.HTTP_409_CONFLICT, ErrorCode.EMAIL_REQUIRED),
    Refusal.AMOUNT_TOO_LOW: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.AMOUNT_TOO_LOW,
    ),
    Refusal.AMOUNT_TOO_HIGH: (
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.AMOUNT_TOO_HIGH,
    ),
}

_DESCRIPTIONS: dict[int | str, dict[str, Any]] = {
    401: {"description": "Not authenticated"},
    403: {"description": "Not a board member, or a demo band"},
    409: {"description": "Not possible in the band's billing state"},
}


@contextmanager
def _refusals() -> Iterator[None]:
    """Turn the service's refusals into API errors with a stable code."""
    try:
        yield
    except BillingError as error:
        status_code, code = _REFUSALS[error.refusal]
        raise ApiError(
            status_code=status_code, code=code, detail=error.detail
        ) from error


def _back_url(fanfare: Fanfare) -> str:
    """The page Mollie sends the board member back to. It is outside the
    paths the Android app opens, so the browser where the payment started
    shows it."""
    return f"{settings.app_url}/billing/return/{fanfare.slug}"


def _check_version(sent: str, current: str, what: str) -> None:
    """Refuse a text the board member did not see: an app kept in cache may
    show an older version."""
    if sent != current:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.TERMS_OUTDATED,
            detail=f"The {what} shown are not the current ones",
        )


async def _subscription(session: DbSession, fanfare: Fanfare) -> Subscription:
    """The band's open subscription, locked, or a refusal."""
    subscription = await billing.open_subscription(session, fanfare.id)
    if subscription is None:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.NOT_SUBSCRIBED,
            detail="The band has no subscription",
        )

    return subscription


class InvoiceeBody(RequestModel):
    """The name and address on the band's invoices.

    A band invoiced as an organization gives its name and its SIREN or RNA
    number. A band invoiced as a person gives the first and the family name
    of the person who pays.
    """

    model_config = ConfigDict(str_strip_whitespace=True)

    customer_kind: CustomerKind
    name: str | None = Field(default=None, max_length=200)
    """The band's name, for an organization. Ignored for a person."""
    given_name: str | None = Field(default=None, max_length=100)
    family_name: str | None = Field(default=None, max_length=100)
    """For a person: two characters at least, not only digits, as Mollie
    asks."""
    street: str = Field(min_length=1, max_length=200)
    postal_code: str = Field(min_length=1, max_length=20)
    city: str = Field(min_length=1, max_length=100)
    country: str = Field(pattern=r"^[A-Z]{2}$")
    """ISO 3166-1 alpha-2 code, such as "FR"."""
    organization_number: str | None = Field(default=None, max_length=20)
    """SIREN or RNA number, for an organization."""

    @field_validator("name", "given_name", "family_name", "organization_number")
    @classmethod
    def _none_when_empty(cls, value: str | None) -> str | None:
        """Store nothing rather than an empty text."""
        return value or None

    @model_validator(mode="after")
    def _complete(self) -> Self:
        """Require what Mollie needs on the invoice for this kind of
        customer."""
        if self.customer_kind is CustomerKind.PERSON:
            # Mollie refuses a name shorter than two characters, or digits.
            for name in (self.given_name, self.family_name):
                if name is None or len(name) < 2 or name.isdigit():
                    raise ValueError("A person needs a first and a family name")
        elif self.name is None or self.organization_number is None:
            raise ValueError("An organization needs a name and a number")

        return self

    def invoicee(self) -> Invoicee:
        """The service's view of it. A person's name is both names."""
        person = self.customer_kind is CustomerKind.PERSON
        return Invoicee(
            customer_kind=self.customer_kind,
            name=f"{self.given_name} {self.family_name}" if person else str(self.name),
            street=self.street,
            postal_code=self.postal_code,
            city=self.city,
            country=self.country,
            organization_number=None if person else self.organization_number,
            given_name=self.given_name if person else None,
            family_name=self.family_name if person else None,
        )


class TermsBody(RequestModel):
    """What the board member accepted."""

    invoicee: InvoiceeBody
    sales_terms_version: str = Field(max_length=20)
    """The version of the sales terms the app showed."""
    immediate_start: bool = False
    """A consumer asks for the paid cover to start within the 14 days of
    withdrawal. Required then, ignored for an organization."""

    def consent(self, ip: str) -> Consent:
        """The consent, once the version is the current one."""
        _check_version(self.sales_terms_version, SALES_TERMS_VERSION, "sales terms")
        return Consent(
            ip=ip,
            immediate_start=self.immediate_start
            and self.invoicee.customer_kind is CustomerKind.PERSON,
        )


class MandateBody(RequestModel):
    """A SEPA direct debit mandate signed in the app."""

    holder_name: str | None = Field(default=None, min_length=1, max_length=200)
    """Required, but on the same account."""
    iban: str | None = Field(default=None, min_length=1, max_length=50)
    """Required, but on the same account."""
    same_account: bool = False
    """Sign on the account of the band's last direct debit mandate."""
    mandate_text_version: str = Field(max_length=20)
    """The version of the mandate text the app showed."""

    @model_validator(mode="after")
    def _one_account(self) -> Self:
        """One account to debit: typed, or the last one."""
        typed = self.holder_name is not None or self.iban is not None
        if self.same_account and typed:
            raise ValueError("Give the holder and the IBAN, or the same account")

        if not self.same_account and (self.holder_name is None or self.iban is None):
            raise ValueError("Give the holder and the IBAN, or the same account")

        return self

    def check(self) -> None:
        """Refuse a mandate text that is not the current one."""
        _check_version(self.mandate_text_version, MANDATE_TEXT_VERSION, "mandate terms")

    async def account(
        self, session: DbSession, fanfare: Fanfare, user: User
    ) -> tuple[str, str]:
        """The holder and the IBAN to debit."""
        if not self.same_account:
            assert self.holder_name is not None and self.iban is not None
            return self.holder_name, self.iban

        with _refusals():
            return await billing.same_account(
                session, fanfare.id, user.id, datetime.now(UTC)
            )


class CardSubscriptionBody(TermsBody):
    """A subscription by card."""

    rhythm: Rhythm
    total_cents: int | None = Field(default=None, gt=0)
    """The amount of each period, more than the price to support the app. None
    or the price itself for the price."""


class DirectDebitSubscriptionBody(TermsBody, MandateBody):
    """A subscription by SEPA direct debit."""

    rhythm: Rhythm
    total_cents: int | None = Field(default=None, gt=0)
    """The amount of each period, more than the price to support the app. None
    or the price itself for the price."""


class TransferYearBody(TermsBody):
    """A year paid by bank transfer."""

    total_cents: int | None = Field(default=None, gt=0)
    """The amount of the year, more than the price to support the app. None
    or the price itself for the price."""


class AmountBody(RequestModel):
    """The amount the band pays for each period."""

    total_cents: int | None = Field(gt=0)
    """More than the price, to support the app. None or the price itself for
    the price."""


class CheckoutResponse(DocModel):
    """A page on Mollie to open."""

    checkout_url: str


class PricesResponse(DocModel):
    """The prices of a subscription, for the pricing page."""

    monthly_cents: int | None
    """The price of a month. None while none is set."""
    yearly_cents: int | None
    """The price of a year. None while none is set."""
    free_months: int
    """The months each new band gets for free."""
    opens_on: date | None
    """The day payments open, while it is still to come. None once they are
    open, or while no day is set."""


class QuoteResponse(DocModel):
    """What the band would pay, and from when."""

    rhythm: Rhythm
    amount_cents: int
    first_due_on: date
    """The day of the first payment, in France."""
    due_now: bool
    """A read-only band pays its first period at once."""
    starts_at: datetime
    """When the paid cover starts."""
    next_amount_cents: int | None
    """A new price already announced, which the subscription will follow."""
    next_price_on: date | None
    """The first day a period can start at the new price."""
    max_amount_cents: int
    """The most the band may choose to pay for one period."""


class SubscriptionInfo(DocModel):
    """The band's subscription that has not ended."""

    status: SubscriptionStatus
    """`pending` while the card is being checked."""
    rhythm: Rhythm
    amount_cents: int
    """The amount of the current period, the support included."""
    next_due_on: date
    """The day of the next payment, in France. When cancelled, the first day
    without paid cover."""
    cancelled_at: datetime | None
    method: MandateMethod | None
    """None while no means of payment is set up."""
    last4: str | None
    """The last digits of the card or of the IBAN."""
    payer_name: str | None
    """The board member who set up the means of payment."""
    amount_due_cents: int | None
    """What a subscription past due owes."""
    pay_by: date | None
    """The last day to pay it, in France, before the band becomes read-only."""
    cancel_refunds: bool
    """Whether cancelling now refunds the first payment."""
    cancel_ends_now: bool
    """Whether cancelling now ends the subscription at once: with nothing
    paid, past due, or with the first payment refunded."""
    cover_state_if_cancelled: CoverState
    """The band's state if the board cancelled now."""
    covered_until_if_cancelled: datetime | None
    """Until when the band stays open if the board cancelled now. None when
    it becomes read-only, or keeps a cover with no end."""
    next_payment_cents: int | None = None
    """What the next payment pays, the support included."""
    next_support_cents: int = 0
    """The part of the next payment above the price."""
    chosen_cents: int | None = None
    """The amount of each period the board chose last, None for the price."""
    later_amount_cents: int | None = None
    """What a later payment pays, when the board chose an amount that waits
    for it."""
    later_on: date | None = None
    """The day of that payment."""
    max_amount_cents: int = 0
    """The most the band may choose to pay for one period."""


class CheckoutInfo(DocModel):
    """The last payment the board started on Mollie's page, to tell what came
    of it on the way back."""

    kind: PaymentKind
    status: PaymentStatus
    amount_cents: int
    created_at: datetime


class InvoiceeInfo(DocModel):
    """The name and address on the band's invoices."""

    customer_kind: CustomerKind
    name: str
    street: str
    postal_code: str
    city: str
    country: str
    organization_number: str | None
    given_name: str | None = None
    family_name: str | None = None
    """The person who pays, for a band invoiced as a person."""


class AccountInfo(DocModel):
    """The band's last account debited, to sign another mandate on it."""

    holder_name: str
    iban_last4: str


class BillingResponse(DocModel):
    """The band's billing, as the board sees it."""

    cover_state: CoverState
    covered_until: datetime | None
    """The end of the band's current cover, None when it has no end."""
    subscription: SubscriptionInfo | None
    invoicee: InvoiceeInfo | None
    """The last name and address given, to fill the form again."""
    checkout: CheckoutInfo | None
    last_account: AccountInfo | None = None
    """The account of the band's last direct debit mandate, if it can be
    used again."""


def _billing_response(view: Overview, account: Mandate | None) -> BillingResponse:
    """The response, from the service's view."""
    subscription = view.subscription
    mandate = view.mandate
    info = None
    if subscription is not None:
        after = view.cover_if_cancelled
        assert after is not None  # computed with the subscription
        info = SubscriptionInfo(
            status=subscription.status,
            rhythm=subscription.rhythm,
            amount_cents=subscription.amount_cents,
            next_due_on=subscription.next_due_on,
            cancelled_at=subscription.cancelled_at,
            method=mandate.method if mandate else None,
            last4=(mandate.card_last4 or mandate.iban_last4) if mandate else None,
            payer_name=view.payer.name if view.payer else None,
            amount_due_cents=view.amount_due_cents,
            pay_by=(
                subscription.past_due_on + GRACE - timedelta(days=1)
                if subscription.past_due_on
                else None
            ),
            cancel_refunds=view.cancel_refunds,
            cancel_ends_now=view.cancel_ends_now,
            cover_state_if_cancelled=after.state,
            covered_until_if_cancelled=after.until,
            next_payment_cents=view.next_due.amount_cents if view.next_due else None,
            next_support_cents=view.next_due.support_cents if view.next_due else 0,
            chosen_cents=view.chosen_cents,
            later_amount_cents=view.later[0].amount_cents if view.later else None,
            later_on=view.later[1] if view.later else None,
            max_amount_cents=AMOUNT_CAP[subscription.rhythm],
        )

    profile = view.profile
    return BillingResponse(
        cover_state=view.cover.state,
        covered_until=view.cover.until,
        subscription=info,
        invoicee=(
            InvoiceeInfo.model_validate(profile, from_attributes=True)
            if profile
            else None
        ),
        checkout=(
            CheckoutInfo.model_validate(view.checkout, from_attributes=True)
            if view.checkout
            else None
        ),
        last_account=_account_info(account),
    )


def _account_info(mandate: Mandate | None) -> AccountInfo | None:
    """The last digits and holder of a direct debit mandate."""
    if mandate is None or mandate.holder_name is None or mandate.iban_last4 is None:
        return None

    return AccountInfo(holder_name=mandate.holder_name, iban_last4=mandate.iban_last4)


async def _current(session: DbSession, fanfare: Fanfare, user: User) -> BillingResponse:
    """The band's billing as it stands now, for this board member."""
    now = datetime.now(UTC)
    return _billing_response(
        await billing.overview(session, fanfare, now),
        await billing.last_account(session, fanfare.id, user.id, now),
    )


@router.get("", summary="Get the band's billing", responses=_DESCRIPTIONS)
async def get_billing(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BillingResponse:
    """The band's cover, its subscription and the name and address on its
    invoices."""
    return await _current(session, fanfare, user)


@router.get("/quote", summary="Quote a subscription", responses=_DESCRIPTIONS)
async def get_quote(
    fanfare: BandFanfare, session: DbSession, rhythm: Rhythm
) -> QuoteResponse:
    """What the band would pay, and from when, before the board subscribes."""
    with _refusals():
        plan = await billing.quote(session, fanfare, rhythm, datetime.now(UTC))

    return QuoteResponse(
        rhythm=plan.rhythm,
        amount_cents=plan.amount_cents,
        first_due_on=plan.first_due_on,
        due_now=plan.due_now,
        starts_at=plan.starts_at,
        next_amount_cents=plan.next_amount_cents,
        next_price_on=plan.next_price_on,
        max_amount_cents=AMOUNT_CAP[plan.rhythm],
    )


@router.post("/card", summary="Subscribe by card", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def subscribe_by_card(
    body: CardSubscriptionBody,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
    ip: ClientIP,
) -> CheckoutResponse:
    """Start a subscription by card. The board member enters the card on
    Mollie's page, checked with 0 €, or paying the first period at once for a
    read-only band."""
    consent = body.consent(ip)
    with _refusals():
        url = await billing.subscribe_by_card(
            session,
            fanfare,
            user,
            body.rhythm,
            body.invoicee.invoicee(),
            consent,
            _back_url(fanfare),
            datetime.now(UTC),
            total_cents=body.total_cents,
        )

    return CheckoutResponse(checkout_url=url)


@router.post(
    "/direct-debit", summary="Subscribe by direct debit", responses=_DESCRIPTIONS
)
@allowed_when_read_only
async def subscribe_by_direct_debit(
    body: DirectDebitSubscriptionBody,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
    ip: ClientIP,
) -> BillingResponse:
    """Start a subscription by SEPA direct debit, with the mandate signed in
    the app. It holds at once."""
    consent = body.consent(ip)
    body.check()
    holder_name, iban = await body.account(session, fanfare, user)
    with _refusals():
        await billing.subscribe_by_direct_debit(
            session,
            fanfare,
            user,
            body.rhythm,
            body.invoicee.invoicee(),
            consent,
            holder_name,
            iban,
            datetime.now(UTC),
            total_cents=body.total_cents,
        )

    return await _current(session, fanfare, user)


@router.post(
    "/check-checkout",
    summary="Read the last payment on Mollie again",
    responses=_DESCRIPTIONS,
)
@allowed_when_read_only
async def check_checkout(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BillingResponse:
    """Ask Mollie what came of the last payment started on its page. The board
    comes back from Mollie before the webhook, which may also get lost."""
    with _refusals():
        await billing.check_checkout(session, fanfare, datetime.now(UTC))

    return await _current(session, fanfare, user)


@router.post("/cancel", summary="Cancel the subscription", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def cancel(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BillingResponse:
    """Cancel. Within 14 days after the first payment, it is refunded and the
    paid cover ends now. Otherwise the cover lasts to the end of the period
    paid."""
    subscription = await _subscription(session, fanfare)
    with _refusals():
        await billing.cancel(session, subscription, datetime.now(UTC))

    return await _current(session, fanfare, user)


@router.post("/resume", summary="Take a cancellation back", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def resume(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BillingResponse:
    """Take a cancellation back before the period paid ends: the payments go
    on as before."""
    subscription = await _subscription(session, fanfare)
    with _refusals():
        await billing.resume(session, subscription, datetime.now(UTC))

    return await _current(session, fanfare, user)


@router.post("/amount", summary="Choose the amount to pay", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def set_amount(
    body: AmountBody, fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> BillingResponse:
    """Pay more than the price for each period, or the price again. A higher
    amount starts with the first payment at least 7 days away, a lower one
    with the next payment."""
    subscription = await _subscription(session, fanfare)
    with _refusals():
        await billing.set_amount(
            session, subscription, user, body.total_cents, datetime.now(UTC)
        )

    return await _current(session, fanfare, user)


@router.post("/change-card", summary="Pay with another card", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def change_card(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> CheckoutResponse:
    """Enter another card on Mollie's page. It charges the next payments."""
    subscription = await _subscription(session, fanfare)
    with _refusals():
        url = await billing.change_card(
            session, subscription, user, _back_url(fanfare), datetime.now(UTC)
        )

    return CheckoutResponse(checkout_url=url)


@router.post(
    "/change-to-direct-debit",
    summary="Pay by direct debit instead",
    responses=_DESCRIPTIONS,
)
@allowed_when_read_only
async def change_to_direct_debit(
    body: MandateBody,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
    ip: ClientIP,
) -> BillingResponse:
    """Sign a SEPA direct debit mandate in the app. It charges the next
    payments."""
    body.check()
    subscription = await _subscription(session, fanfare)
    holder_name, iban = await body.account(session, fanfare, user)
    with _refusals():
        await billing.change_to_direct_debit(
            session,
            subscription,
            user,
            holder_name,
            iban,
            ip,
            datetime.now(UTC),
        )

    return await _current(session, fanfare, user)


@router.post("/pay-amount-due", summary="Pay the amount due", responses=_DESCRIPTIONS)
@allowed_when_read_only
async def pay_amount_due(
    fanfare: BandFanfare, user: CurrentUser, session: DbSession
) -> CheckoutResponse:
    """Pay the failed payment by card on Mollie's page. The card then charges
    the next payments."""
    subscription = await _subscription(session, fanfare)
    with _refusals():
        url = await billing.pay_amount_due(
            session, subscription, user, _back_url(fanfare), datetime.now(UTC)
        )

    return CheckoutResponse(checkout_url=url)


@router.post(
    "/transfer-year", summary="Pay one year by bank transfer", responses=_DESCRIPTIONS
)
@allowed_when_read_only
async def pay_year_by_transfer(
    body: TransferYearBody,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
    ip: ClientIP,
) -> CheckoutResponse:
    """Pay one year by bank transfer, not renewed. Mollie's page gives the
    bank details."""
    consent = body.consent(ip)
    with _refusals():
        url = await billing.pay_year_by_transfer(
            session,
            fanfare,
            user,
            body.invoicee.invoicee(),
            consent,
            _back_url(fanfare),
            datetime.now(UTC),
            total_cents=body.total_cents,
        )

    return CheckoutResponse(checkout_url=url)


class InvoiceDocument(DocModel):
    """An invoice or a credit note of the band."""

    id: UUID
    kind: InvoiceKind
    number: str
    issued_at: datetime | None
    amount_cents: int


@router.get("/invoices", summary="List the band's invoices", responses=_DESCRIPTIONS)
async def list_invoices(
    fanfare: BandFanfare, session: DbSession
) -> list[InvoiceDocument]:
    """The band's invoices and credit notes, newest first."""
    return [
        InvoiceDocument.model_validate(document, from_attributes=True)
        for document in await invoicing.band_documents(session, fanfare.id)
    ]


@router.get(
    "/invoices/{invoice_id}/pdf",
    summary="Open an invoice",
    responses=_DESCRIPTIONS
    | {
        307: {"description": "The PDF, through a link valid for a short while"},
        404: {"description": "No such document for the band"},
        503: {"description": "Mollie has not made the PDF yet, or did not answer"},
    },
    response_class=RedirectResponse,
    status_code=status.HTTP_307_TEMPORARY_REDIRECT,
)
async def invoice_pdf(
    invoice_id: UUID, fanfare: BandFanfare, session: DbSession
) -> RedirectResponse:
    """Open the PDF of an invoice or a credit note: a link the browser follows
    with the board member's session. A PDF the app has not kept yet is fetched
    from Mollie first."""
    invoice = await session.get(Invoice, invoice_id)
    if invoice is None or invoice.fanfare_id != fanfare.id or invoice.number is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No such invoice",
        )

    if invoice.pdf_key is None:
        try:
            ready = await invoicing.store_pdf(session, invoice)
        except MollieError:
            ready = False

        if not ready:
            raise ApiError(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                code=ErrorCode.PAYMENT_UNAVAILABLE,
                detail="The PDF is not ready yet",
            )

    assert invoice.pdf_key is not None  # kept above
    return RedirectResponse(private_files.url(invoice.pdf_key))


@webhook_router.post(
    "/webhook",
    summary="Hear from Mollie that a payment changed",
    responses={503: {"description": "Mollie did not answer: it calls again"}},
)
async def mollie_webhook(
    payment_id: Annotated[str, Form(alias="id", pattern=r"^tr_[A-Za-z0-9]{1,60}$")],
    session: DbSession,
) -> None:
    """Mollie sends only the payment's id: the app reads the payment again
    from Mollie's API. Any other answer than 200 makes Mollie call again
    later."""
    try:
        await billing.handle_webhook(session, payment_id, datetime.now(UTC))
    except MollieError as error:
        raise ApiError(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code=ErrorCode.PAYMENT_UNAVAILABLE,
            detail="Mollie did not answer",
        ) from error


@prices_router.get("/prices", summary="Get the subscription prices")
async def get_prices(session: DbSession) -> PricesResponse:
    """The prices of a subscription for a band that starts paying today. Before
    the launch, those of the launch day. No account needed."""
    now = datetime.now(UTC)
    return PricesResponse(
        monthly_cents=await billing.listed_price(session, Rhythm.MONTHLY, now),
        yearly_cents=await billing.listed_price(session, Rhythm.YEARLY, now),
        free_months=FREE_MONTHS,
        opens_on=None if launched(now) else settings.billing_launch_date,
    )
