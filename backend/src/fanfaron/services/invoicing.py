"""The invoices and credit notes of the payments, issued by Mollie Invoicing.

Every payment received gets an invoice, made out to the band's billing
profile. Mollie sends it by e-mail to the person who pays. When a payment is
refunded or disputed afterwards, the app cancels its invoice, and Mollie
issues a credit note. The app keeps a copy of every document for ten years,
twice as long as Mollie.

The invoices are in French: the law asks it for invoices to consumers and end
users (loi n° 94-665, art. 2, and its circulaire of 19 March 1996). The e-mail
Mollie sends with them is in the language of the person who pays.
"""

import logging
from contextlib import aclosing
from datetime import date, datetime, timedelta
from uuid import UUID

from sqlalchemy import case
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, or_, select

from fanfaron.config import settings
from fanfaron.i18n import Msg
from fanfaron.models import (
    BandCover,
    BillingProfile,
    CustomerKind,
    Fanfare,
    Invoice,
    InvoiceKind,
    Payment,
    PaymentStatus,
    Subscription,
    User,
)
from fanfaron.services import mollie
from fanfaron.services.email import Mail
from fanfaron.services.mollie import InvoiceLine, InvoiceRecipient, MollieInvoice
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.storage import private_files
from fanfaron.team_time import PARIS

logger = logging.getLogger(__name__)

VAT_MENTION = "TVA non applicable, article L. 233-3 du CIBS"
"""The VAT exemption every invoice and credit note must carry."""
_LINE_MENTION = "TVA non applicable, art. L. 233-3 du CIBS"
"""The same, short enough for a line of 100 characters. The credit note
copies the lines, not the memo: the line is how it gets the mention."""
NONE = UUID(int=0)
"""An id no row has, to look up an optional link in one call."""
LOST_ANSWER = timedelta(minutes=10)
"""An invoice row still waiting for Mollie after this time lost its answer."""
CATCH_UP = timedelta(days=30)
"""The daily job issues the invoices missing for the payments of this period."""


def _paris_day(moment: datetime) -> date:
    """The day in Paris at that moment."""
    return moment.astimezone(PARIS).date()


async def _period(session: AsyncSession, payment: Payment) -> tuple[date, date] | None:
    """The first and the last day the payment covers. A year paid by bank
    transfer has its period on its band cover."""
    if payment.period_start is not None and payment.period_end is not None:
        return payment.period_start, payment.period_end - timedelta(days=1)

    result = await session.execute(
        select(BandCover).where(BandCover.payment_id == payment.id)
    )
    cover = result.scalars().first()
    if cover is None or cover.ends_at is None:
        return None

    return _paris_day(cover.starts_at), _paris_day(cover.ends_at) - timedelta(days=1)


def _line(period: tuple[date, date] | None) -> str:
    """The invoice's line for the subscription, with the VAT mention."""
    if period is None:
        return f"Abonnement Fanfaron. {_LINE_MENTION}"

    first, last = period
    return (
        f"Abonnement Fanfaron du {first:%d/%m/%Y} au {last:%d/%m/%Y}. {_LINE_MENTION}"
    )


_SUPPORT_LINE = f"Soutien, en plus du prix de l'abonnement. {_LINE_MENTION}"
"""The line of the part paid above the price."""


def _lines(payment: Payment, period: tuple[date, date] | None) -> list[InvoiceLine]:
    """The subscription, then the support apart, when the band paid more than
    the price."""
    price = InvoiceLine(_line(period), payment.amount_cents - payment.support_cents)
    if not payment.support_cents:
        return [price]

    return [price, InvoiceLine(_SUPPORT_LINE, payment.support_cents)]


_SUBJECT = Msg("Invoice for the Fanfaron subscription of {band}")
_BODY = Msg(
    "Hello,\n\n"
    "Here is the invoice for the Fanfaron subscription of {band}.\n\n"
    "You find every invoice in the band settings, under Subscription. You can "
    "also cancel the subscription there:\n"
    "{link}\n\n"
    "Fanfaron"
)
_BODY_YEAR = Msg(
    "Hello,\n\n"
    "Here is the invoice for the year of Fanfaron that {band} paid.\n\n"
    "You find every invoice in the band settings, under Subscription:\n"
    "{link}\n\n"
    "Fanfaron"
)


def invoice_mail(
    band_name: str, slug: str | None, locale: str, *, subscribed: bool = True
) -> Mail:
    """The e-mail Mollie sends with the invoice, text only. A year paid by
    transfer has no subscription to cancel."""
    link = (
        f"{settings.app_url}/fanfare/{slug}/settings/subscription"
        if slug
        else settings.app_url
    )
    return Mail(
        _SUBJECT.render(locale, band=band_name),
        (_BODY if subscribed else _BODY_YEAR).render(locale, band=band_name, link=link),
    )


def _recipient(profile: BillingProfile, email: str | None) -> InvoiceRecipient | None:
    """Who the invoice is made out to, sent to `email`. None when something
    Mollie asks for is missing: an address, a number for an organization,
    both names for a person."""
    complete = (
        profile.given_name and profile.family_name
        if profile.customer_kind is CustomerKind.PERSON
        else profile.organization_number
    )
    if email is None or not complete:
        return None

    return InvoiceRecipient(
        kind=profile.customer_kind,
        name=profile.name,
        given_name=profile.given_name,
        family_name=profile.family_name,
        organization_number=profile.organization_number,
        email=email,
        street=profile.street,
        postal_code=profile.postal_code,
        city=profile.city,
        country=profile.country,
    )


def _invoiceable(payment: Payment) -> bool:
    """Whether the payment brought money that stays: a card checked with 0 €
    does not, nor a payment refunded or disputed."""
    return (
        payment.status is PaymentStatus.PAID
        and payment.amount_cents > 0
        and payment.mollie_payment_id is not None
        and payment.refunded_at is None
        and payment.charged_back_at is None
    )


async def _invoice_of(session: AsyncSession, payment_id: UUID) -> Invoice | None:
    """The invoice of a payment, if the app asked for one."""
    result = await session.execute(
        select(Invoice).where(
            Invoice.payment_id == payment_id, Invoice.kind == InvoiceKind.INVOICE
        )
    )
    return result.scalars().first()


def _copy(invoice: Invoice, remote: MollieInvoice) -> None:
    """Copy what Mollie says of the document onto its row."""
    invoice.mollie_invoice_id = remote.id
    invoice.number = remote.number
    invoice.issued_at = remote.issued_at
    invoice.amount_cents = remote.amount_cents


async def follow(session: AsyncSession, payment_id: UUID, now: datetime) -> None:
    """Bring the invoice of a payment in line with the payment: issue it once
    the payment went through, cancel it once the payment is refunded or
    disputed.

    Called after the payment's change is committed, in a session of its own:
    a failure leaves the caller's session and rows as they are. It is logged
    and left to the daily job, since the payment itself is recorded.
    """
    async with AsyncSession(bind=session.bind, expire_on_commit=False) as own:
        try:
            await _follow(own, payment_id, now)
        except Exception:
            await own.rollback()
            logger.exception(f"Invoicing: failed for the payment {payment_id}")


async def _follow(session: AsyncSession, payment_id: UUID, now: datetime) -> None:
    """Issue or cancel the invoice of the payment, as it needs."""
    payment = await session.get(Payment, payment_id)
    if payment is None:
        return

    invoice = await _invoice_of(session, payment.id)
    if payment.refunded_at is not None or payment.charged_back_at is not None:
        if (
            invoice is not None
            and invoice.mollie_invoice_id is not None
            and invoice.cancelled_at is None
        ):
            await mollie.cancel_invoice(invoice.mollie_invoice_id)
            invoice.cancelled_at = now
            await session.commit()
            # The board sees the credit note Mollie just issued at once.
            await _archive_new(session)

        return

    if not _invoiceable(payment):
        return

    if invoice is None:
        invoice = await _claim(session, payment)
        if invoice is None:
            return
    elif (
        invoice.mollie_invoice_id is not None or invoice.created_at > now - LOST_ANSWER
    ):
        # Issued, or being issued by another request.
        return

    await _issue(session, payment, invoice)


async def _claim(session: AsyncSession, payment: Payment) -> Invoice | None:
    """The invoice row of the payment, committed before Mollie is asked. None
    when another request wrote it first."""
    invoice = Invoice(
        kind=InvoiceKind.INVOICE,
        fanfare_id=payment.fanfare_id,
        band_name=payment.band_name,
        payment_id=payment.id,
        amount_cents=payment.amount_cents,
    )
    session.add(invoice)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return None

    return invoice


async def _issue(session: AsyncSession, payment: Payment, invoice: Invoice) -> None:
    """Ask Mollie for the invoice of the payment."""
    assert payment.mollie_payment_id is not None  # an invoiceable payment
    result = await session.execute(
        select(BillingProfile).where(BillingProfile.fanfare_id == payment.fanfare_id)
    )
    profile = result.scalars().first()
    payer = await _payer(session, payment)
    email = payer.email if payer and payer.email else None
    recipient = _recipient(profile, email or profile.email) if profile else None
    if profile is None or recipient is None:
        logger.error(f"Invoicing: no complete billing profile for {payment.id}")
        return

    fanfare = await session.get(Fanfare, payment.fanfare_id)
    mail = invoice_mail(
        payment.band_name,
        fanfare.slug if fanfare else None,
        recipient_locale(payer) if payer else settings.default_user_locale,
        subscribed=payment.subscription_id is not None,
    )
    remote = await mollie.create_invoice(
        payment_id=payment.id,
        mollie_payment_id=payment.mollie_payment_id,
        band_id=profile.fanfare_id,
        recipient=recipient,
        lines=_lines(payment, await _period(session, payment)),
        memo=VAT_MENTION,
        email_subject=mail.subject,
        email_body=mail.text,
    )
    # The PDF comes a few seconds later: the daily job, or the first board
    # member to open it, keeps it.
    _copy(invoice, remote)
    await session.commit()


async def _payer(session: AsyncSession, payment: Payment) -> User | None:
    """Whoever pays now: the subscription's payer, or the board member who
    paid a year by transfer. The invoice goes to their address, in their
    language. The profile keeps the last address known, for when they no
    longer have one."""
    subscription = await session.get(Subscription, payment.subscription_id or NONE)
    user_id = (
        subscription.payer_user_id if subscription else payment.initiated_by_user_id
    )
    return await session.get(User, user_id or NONE)


async def store_pdf(session: AsyncSession, invoice: Invoice) -> bool:
    """Keep a copy of the document's PDF. False while Mollie is still making
    it."""
    assert invoice.mollie_invoice_id is not None  # Mollie issued it
    content = await mollie.invoice_pdf(invoice.mollie_invoice_id)
    if content is None:
        return False

    invoice.pdf_key = private_files.save(
        content, f"invoice-{invoice.mollie_invoice_id}.pdf"
    )
    await session.commit()
    return True


async def run_invoicing(session: AsyncSession, now: datetime) -> None:
    """The daily part of invoicing: copy what Mollie issued, issue or cancel
    what a lost answer left behind, and keep every PDF. Each step runs even
    when the one before failed."""
    try:
        await _archive_new(session)
    except Exception:
        await session.rollback()
        logger.exception("Invoicing: could not read Mollie's documents")

    for payment_id in await _behind(session, now):
        try:
            await _follow(session, payment_id, now)
        except Exception:
            await session.rollback()
            logger.exception(f"Invoicing: failed for the payment {payment_id}")

    result = await session.execute(
        select(Invoice.id).where(
            col(Invoice.mollie_invoice_id).is_not(None), col(Invoice.pdf_key).is_(None)
        )
    )
    for invoice_id in result.scalars().all():
        try:
            # Read again: a rollback for the one before unloads the rows.
            invoice = await session.get(Invoice, invoice_id)
            assert invoice is not None  # it was there a moment ago
            await store_pdf(session, invoice)
        except Exception:
            await session.rollback()
            logger.exception(f"Invoicing: no PDF for the invoice {invoice_id}")


async def _archive_new(session: AsyncSession) -> None:
    """Record the documents Mollie issued since the last run. Mollie lists
    the newest first: a page with nothing new ends the reading."""
    async with aclosing(mollie.invoice_pages()) as pages:
        async for page in pages:
            if not await _archive_page(session, page):
                return


async def _archive_page(session: AsyncSession, page: list[MollieInvoice]) -> bool:
    """Record a page of documents, and tell whether one was new."""
    new = False
    for remote in page:
        try:
            new = await _archive(session, remote) or new
        except Exception:
            await session.rollback()
            logger.exception(f"Invoicing: could not record {remote.id}")

    return new


async def _archive(session: AsyncSession, remote: MollieInvoice) -> bool:
    """Record a document Mollie issued, once, and tell whether it was new to
    the app. An invoice whose creation got no answer is found by its payment,
    in the metadata."""
    result = await session.execute(
        select(Invoice).where(Invoice.mollie_invoice_id == remote.id)
    )
    known = result.scalars().first()
    if known is not None:
        # Mollie may answer the creation before it numbers the invoice.
        if known.number is None and remote.number is not None:
            _copy(known, remote)
            await session.commit()
            return True

        return False

    payment_id = (
        _uuid(remote.payment_id) if remote.kind is InvoiceKind.INVOICE else None
    )
    waiting = await _invoice_of(session, payment_id) if payment_id else None
    if waiting is not None and waiting.mollie_invoice_id is None:
        _copy(waiting, remote)
        await session.commit()
        return True

    band_id = _uuid(remote.band_id)
    fanfare = await session.get(Fanfare, band_id) if band_id else None
    payment = await session.get(Payment, payment_id) if payment_id else None
    session.add(
        Invoice(
            kind=remote.kind,
            fanfare_id=fanfare.id if fanfare else None,
            band_name=fanfare.name if fanfare else remote.recipient_name,
            # A second invoice of the same payment is kept, unlinked.
            payment_id=payment.id if payment and waiting is None else None,
            mollie_invoice_id=remote.id,
            number=remote.number,
            issued_at=remote.issued_at,
            amount_cents=remote.amount_cents,
        )
    )
    await session.commit()
    return True


def _uuid(text: str | None) -> UUID | None:
    """An id the app sent to Mollie, or None for anything else."""
    try:
        return UUID(text) if text else None
    except ValueError:
        return None


async def _behind(session: AsyncSession, now: datetime) -> list[UUID]:
    """The payments whose invoice is late: a recent payment received with no
    invoice, or whose invoice creation lost its answer, and a payment refunded
    or disputed whose invoice still stands."""
    issued = select(Invoice.payment_id).where(
        Invoice.kind == InvoiceKind.INVOICE,
        or_(
            col(Invoice.mollie_invoice_id).is_not(None),
            col(Invoice.created_at) > now - LOST_ANSWER,
        ),
    )
    missing = select(Payment.id).where(
        Payment.status == PaymentStatus.PAID,
        Payment.amount_cents > 0,
        col(Payment.paid_at) > now - CATCH_UP,
        col(Payment.refunded_at).is_(None),
        col(Payment.charged_back_at).is_(None),
        col(Payment.id).not_in(issued.where(col(Invoice.payment_id).is_not(None))),
    )
    standing = (
        select(Payment.id)
        .join(Invoice, col(Invoice.payment_id) == Payment.id)
        .where(
            Invoice.kind == InvoiceKind.INVOICE,
            col(Invoice.mollie_invoice_id).is_not(None),
            col(Invoice.cancelled_at).is_(None),
            or_(
                col(Payment.refunded_at).is_not(None),
                col(Payment.charged_back_at).is_not(None),
            ),
        )
    )
    ids = []
    for query in (missing, standing):
        ids += list((await session.execute(query)).scalars().all())

    return ids


async def band_documents(session: AsyncSession, fanfare_id: UUID) -> list[Invoice]:
    """The band's invoices and credit notes, newest first."""
    result = await session.execute(
        select(Invoice)
        .where(Invoice.fanfare_id == fanfare_id, col(Invoice.number).is_not(None))
        # Mollie stamps to the second: a credit note may share its invoice's,
        # and comes first. A case, as PostgreSQL sorts its enums by declaration.
        .order_by(
            col(Invoice.issued_at).desc(),
            case((col(Invoice.kind) == InvoiceKind.CREDIT_NOTE, 0), else_=1),
            col(Invoice.number).desc(),
        )
    )
    return list(result.scalars().all())
