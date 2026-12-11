"""What a band pays through Mollie: who is billed, the contract, the means of
payment, the subscription and each payment.

Payments, subscriptions and accepted terms outlive the band for ten years, as
accounting records and proof of the contract: their link to the band is set to
NULL when it is deleted. Payments and subscriptions keep the band's name.
"""

from datetime import UTC, date, datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Optional
from uuid import UUID, uuid7

from sqlalchemy import JSON, Column, Index, UniqueConstraint, text
from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_minute

if TYPE_CHECKING:
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.user import User


class CustomerKind(StrEnum):
    """Who the invoices are made out to."""

    ORGANIZATION = "organization"
    """The band, as a legal person."""
    PERSON = "person"
    """The person who pays, for a band with no legal status."""


class BillingProfile(TimestampMixin, table=True):
    """The name and address on a band's invoices, and its Mollie customer.

    The board can change them. Deleted with the band.
    """

    __tablename__ = "billing_profile"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", unique=True, ondelete="CASCADE")
    mollie_customer_id: str | None = Field(default=None, unique=True)
    """None until the first call to Mollie."""
    customer_kind: CustomerKind
    name: str
    street: str
    postal_code: str
    city: str
    country: str
    """ISO 3166-1 alpha-2 code, such as "FR"."""
    organization_number: str | None = Field(default=None)
    """SIREN or RNA number. Required for a band invoiced as an organization."""
    given_name: str | None = Field(default=None)
    family_name: str | None = Field(default=None)
    """The person who pays, for a band invoiced as a person. `name` then holds
    both."""
    email: str | None = Field(default=None)
    """Where Mollie sends the invoices: the address of the person who pays.
    None only for a band that subscribed before it was asked."""

    fanfare: "Fanfare" = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.name}, {self.city}"


class TermsAcceptance(SQLModel, table=True):
    """A board member accepted the sales terms, for a subscription or a year
    paid by bank transfer. Kept as proof of the contract."""

    __tablename__ = "terms_acceptance"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID | None = Field(
        default=None, foreign_key="fanfare.id", index=True, ondelete="SET NULL"
    )
    user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )
    terms_version: str
    """The date of the sales terms accepted, such as "2026-12-03"."""
    immediate_start: bool = False
    """A consumer asked for the paid cover to start within the withdrawal
    period (Code de la consommation, L. 221-25)."""
    ip: str
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    fanfare: Optional["Fanfare"] = Relationship()
    user: Optional["User"] = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.terms_version} {paris_minute(self.created_at)}"


class MandateMethod(StrEnum):
    """What Mollie charges with a mandate."""

    CARD = "card"
    DIRECT_DEBIT = "direct_debit"


class MandateStatus(StrEnum):
    """Whether a mandate can still be charged."""

    VALID = "valid"
    REVOKED = "revoked"


class Mandate(TimestampMixin, table=True):
    """A card or a SEPA direct debit mandate that Mollie can charge.

    For a direct debit, the row is the proof of the mandate. It is kept while
    the mandate is used, then 13 months, the time during which a debit can be
    disputed.
    """

    __tablename__ = "mandate"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID | None = Field(
        default=None, foreign_key="fanfare.id", index=True, ondelete="SET NULL"
    )
    mollie_mandate_id: str = Field(unique=True)
    mollie_customer_id: str
    method: MandateMethod
    status: MandateStatus = MandateStatus.VALID
    signed_by_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )
    signed_at: datetime = Field(sa_type=TZDateTime)
    ip: str
    revoked_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    last_used_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """The last payment charged with it. A direct debit mandate unused for 36
    months lapses."""
    reference: str | None = Field(default=None, unique=True)
    """Direct debit only. Mollie does not check that it is unique."""
    holder_name: str | None = Field(default=None)
    """Direct debit only."""
    iban_last4: str | None = Field(default=None)
    """Direct debit only. Mollie keeps the full IBAN."""
    mandate_text_version: str | None = Field(default=None)
    """Direct debit only: the version of the mandate text accepted."""
    card_last4: str | None = Field(default=None)
    """Card only."""
    card_expires_on: date | None = Field(default=None)
    """Card only."""

    fanfare: Optional["Fanfare"] = Relationship()
    signed_by: Optional["User"] = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it: the method and the last digits."""
        return f"{self.method} {self.card_last4 or self.iban_last4 or '-'}"


class Rhythm(StrEnum):
    """How often a subscription is charged."""

    MONTHLY = "monthly"
    YEARLY = "yearly"


class Price(TimestampMixin, table=True):
    """The price of one period, from a given day. Every subscription follows
    it: a new price applies to the periods that start once it is in effect.

    A new price must be announced to the subscribers 30 days before it
    applies to them. The first price of a rhythm needs no announcement.
    """

    __tablename__ = "price"
    __table_args__ = (
        UniqueConstraint("rhythm", "effective_on", name="uq_price_rhythm_day"),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    rhythm: Rhythm
    amount_cents: int
    effective_on: date
    """The first day, in France, a period can start at this price."""
    announced_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When the subscribers were told. None until they are."""

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return (
            f"{self.rhythm} {self.amount_cents / 100:.2f} EUR from {self.effective_on}"
        )


class SubscriptionStatus(StrEnum):
    """Where a subscription stands."""

    PENDING = "pending"
    """Waiting for the card to be checked or for the first payment."""
    ACTIVE = "active"
    PAST_DUE = "past_due"
    """A payment failed: the band has 14 days to pay it."""
    ENDED = "ended"


class EndReason(StrEnum):
    """Why a subscription ended."""

    CANCELLED = "cancelled"
    """Cancelled, at the end of the period paid."""
    REFUNDED = "refunded"
    """Cancelled within 14 days after the first payment, which was refunded."""
    LAPSED = "lapsed"
    """Not paid within 14 days after a failed payment."""
    PAYER_DELETED = "payer_deleted"
    """The person who pays closed their account."""
    BAND_DELETED = "band_deleted"
    """The board asked for the band to be deleted, or it was."""
    ABANDONED = "abandoned"
    """The card or the first payment never went through."""


class Subscription(TimestampMixin, table=True):
    """A band's subscription, charged by the app's own daily job.

    While it holds, a band cover with no end keeps the band open. A band has at
    most one subscription that has not ended.
    """

    __tablename__ = "subscription"
    __table_args__ = (
        Index(
            "uq_subscription_open_per_band",
            "fanfare_id",
            unique=True,
            postgresql_where=text("status != 'ENDED'"),
            sqlite_where=text("status != 'ENDED'"),
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID | None = Field(
        default=None, foreign_key="fanfare.id", index=True, ondelete="SET NULL"
    )
    band_name: str
    """The band's name when it subscribed, readable after the band is gone."""
    rhythm: Rhythm
    amount_cents: int
    """The amount of the current period, the support included. Set when
    subscribing, then at each payment."""
    anchor_day: int
    """The day of the month the payments fall on. A month without it uses its
    last day."""
    next_due_on: date
    """The day of the next payment, in France."""
    status: SubscriptionStatus = SubscriptionStatus.PENDING
    past_due_on: date | None = Field(default=None)
    """The due day of the payment that failed, while past due."""
    cancelled_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    ended_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    end_reason: EndReason | None = Field(default=None)
    mandate_id: UUID | None = Field(
        default=None, foreign_key="mandate.id", index=True, ondelete="SET NULL"
    )
    payer_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )
    """The board member who set up the current means of payment."""
    terms_acceptance_id: UUID | None = Field(
        default=None, foreign_key="terms_acceptance.id", ondelete="SET NULL"
    )

    fanfare: Optional["Fanfare"] = Relationship()
    payer: Optional["User"] = Relationship()
    mandate: Optional["Mandate"] = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.band_name} {self.rhythm} {self.status}"


class SubscriptionAmount(SQLModel, table=True):
    """An amount a board member chose to pay for each period, more than the
    price to support the app, or the price again. Kept as the proof of their
    consent.

    A period pays the latest choice in effect on its first day, and at least
    the price. A later choice overrides an earlier one, even one that has not
    taken effect yet.
    """

    __tablename__ = "subscription_amount"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    subscription_id: UUID = Field(
        foreign_key="subscription.id", index=True, ondelete="CASCADE"
    )
    total_cents: int | None = Field(default=None)
    """The amount of each period, the price included. None for the price."""
    effective_on: date
    """The first payment it applies to."""
    set_at: datetime = Field(sa_type=TZDateTime)
    set_by_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )

    subscription: Optional["Subscription"] = Relationship()
    set_by: Optional["User"] = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        amount = (
            "the price"
            if self.total_cents is None
            else f"{self.total_cents / 100:.2f} EUR"
        )
        return f"{amount} from {self.effective_on}"


class PaymentKind(StrEnum):
    """What a payment is for."""

    VERIFICATION = "verification"
    """A card checked with 0 €, which gives a mandate."""
    FIRST = "first"
    """The first payment of a read-only band, which also gives a mandate."""
    RECURRING = "recurring"
    """A period of a subscription, charged by the daily job."""
    AMOUNT_DUE = "amount_due"
    """A failed payment, paid again by the board."""
    TRANSFER_YEAR = "transfer_year"
    """One year paid by bank transfer."""


class PaymentMethod(StrEnum):
    """How a payment is made."""

    CARD = "card"
    DIRECT_DEBIT = "direct_debit"
    BANK_TRANSFER = "bank_transfer"


class PaymentStatus(StrEnum):
    """A payment's status, as Mollie gives it, plus the row written before the
    call to Mollie."""

    CREATING = "creating"
    """Written, but Mollie has not answered yet."""
    OPEN = "open"
    PENDING = "pending"
    AUTHORIZED = "authorized"
    PAID = "paid"
    FAILED = "failed"
    CANCELED = "canceled"
    EXPIRED = "expired"


# A payment that may still go through or went through.
_LIVE = "status NOT IN ('FAILED', 'CANCELED', 'EXPIRED')"


class Payment(TimestampMixin, table=True):
    """A payment made through Mollie, kept ten years as an accounting record.

    The daily job charges a period of a subscription at most once: a second
    live row for the same period is refused, whatever happens between the app
    and Mollie. A failed, cancelled or expired row leaves room for another try.
    A payment the board makes on Mollie's page has no such guard: the board may
    try again while an earlier page is still open. A second one paid is
    refunded.
    """

    __tablename__ = "payment"
    __table_args__ = (
        Index(
            "uq_payment_subscription_period",
            "subscription_id",
            "period_start",
            unique=True,
            postgresql_where=text(f"kind = 'RECURRING' AND {_LIVE}"),
            sqlite_where=text(f"kind = 'RECURRING' AND {_LIVE}"),
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID | None = Field(
        default=None, foreign_key="fanfare.id", index=True, ondelete="SET NULL"
    )
    subscription_id: UUID | None = Field(
        default=None, foreign_key="subscription.id", index=True, ondelete="SET NULL"
    )
    mandate_id: UUID | None = Field(
        default=None, foreign_key="mandate.id", index=True, ondelete="SET NULL"
    )
    band_name: str
    """The band's name when it paid, readable after the band is gone."""
    mollie_payment_id: str | None = Field(default=None, unique=True)
    """None until Mollie answers. The row's id goes in Mollie's metadata, to
    find the payment again after a timeout."""
    kind: PaymentKind
    method: PaymentMethod
    amount_cents: int
    support_cents: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    """The part of the amount paid above the price, to support the app."""
    period_start: date | None = Field(default=None)
    period_end: date | None = Field(default=None)
    """The period the payment covers. None for a card check."""
    status: PaymentStatus = PaymentStatus.CREATING
    failure_reason: str | None = Field(default=None)
    paid_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    failed_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    charged_back_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    refunded_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    initiated_by_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )
    """None when the daily job made the payment."""
    terms_acceptance_id: UUID | None = Field(
        default=None, foreign_key="terms_acceptance.id", ondelete="SET NULL"
    )
    """For a year paid by bank transfer, which has no subscription."""

    fanfare: Optional["Fanfare"] = Relationship()
    subscription: Optional["Subscription"] = Relationship()

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.kind} {self.amount_cents / 100:.2f} EUR {self.status}"


class InvoiceKind(StrEnum):
    """A document Mollie Invoicing issued."""

    INVOICE = "invoice"
    CREDIT_NOTE = "credit_note"
    """Cancels an invoice. Mollie issues it when the app cancels the invoice."""


class Invoice(TimestampMixin, table=True):
    """An invoice or a credit note issued by Mollie, kept ten years.

    The app writes an invoice's row before it asks Mollie for the invoice: a
    payment gets one invoice at most. The daily job adds the documents Mollie
    issued on its own, such as the credit notes, and stores every PDF.
    """

    __tablename__ = "invoice"
    __table_args__ = (
        Index(
            "uq_invoice_payment",
            "payment_id",
            unique=True,
            postgresql_where=text("kind = 'INVOICE'"),
            sqlite_where=text("kind = 'INVOICE'"),
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    kind: InvoiceKind
    fanfare_id: UUID | None = Field(
        default=None, foreign_key="fanfare.id", index=True, ondelete="SET NULL"
    )
    band_name: str
    """The band's name when the document was issued."""
    payment_id: UUID | None = Field(
        default=None, foreign_key="payment.id", ondelete="SET NULL"
    )
    """The payment an invoice is for. None for a credit note."""
    mollie_invoice_id: str | None = Field(default=None, unique=True)
    """None until Mollie answers."""
    number: str | None = Field(default=None)
    issued_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    amount_cents: int
    pdf_key: str | None = Field(default=None)
    """The PDF in the private files. None until Mollie has it ready."""
    cancelled_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When the app cancelled the invoice, which gave a credit note."""

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.number or 'Invoice being issued'}, {self.band_name}"


class NoticeKind(StrEnum):
    """A billing e-mail to the board and the person who pays."""

    SUBSCRIBED = "subscribed"
    """The subscription holds: the next payment, its amount and the way to
    pay. For a direct debit, the pre-notification of the first one."""
    MEANS_CHANGED = "means_changed"
    """The board changed the way to pay: the next payment, the new way."""
    NEXT_PAYMENT = "next_payment"
    """7 days before a payment that comes on another day or for another amount
    than the previous one, or more than six months after it."""
    RENEWAL = "renewal"
    """45 days before a yearly subscription renews (Code de la consommation,
    L. 215-1)."""
    PAYMENT_FAILED = "payment_failed"
    """A payment failed or was disputed: 14 days to pay."""
    CANCELLED = "cancelled"
    """The subscription was cancelled, or ended at once."""
    NEW_PRICE = "new_price"
    """A new price, at least 30 days before it applies."""
    NEW_AMOUNT = "new_amount"
    """The board chose another amount: the first payment at it."""


class BillingNotice(TimestampMixin, table=True):
    """A billing e-mail, written with the change it tells of, then sent.

    The row keeps a webhook that comes twice from sending twice, and lets the
    daily job send again what a mail server down failed to send.
    """

    __tablename__ = "billing_notice"
    __table_args__ = (
        UniqueConstraint(
            "subscription_id", "kind", "about", name="uq_billing_notice_about"
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    # No index of its own: the unique constraint starts with it.
    subscription_id: UUID = Field(foreign_key="subscription.id", ondelete="CASCADE")
    kind: NoticeKind
    about: str
    """What makes the notice unique for its kind: a due day, a price, a
    mandate, the moment of a cancellation."""
    due_on: date | None = Field(default=None)
    """The day the notice is about: a payment, the end of the cover."""
    amount_cents: int | None = Field(default=None)
    reached: list[str] = Field(
        default_factory=list, sa_column=Column(JSON, nullable=False)
    )
    """The accounts that got it, so a new try skips them."""
    sent_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When every account it goes to got it."""

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.kind} {self.due_on or ''}".strip()
