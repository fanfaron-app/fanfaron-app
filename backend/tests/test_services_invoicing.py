"""The invoices and credit notes of the payments, against the fake Mollie."""

import logging
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from uuid import UUID

import pytest
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.models import (
    BandCover,
    BillingProfile,
    CoverSource,
    CustomerKind,
    Invoice,
    InvoiceKind,
    Payment,
    PaymentKind,
    PaymentMethod,
    PaymentStatus,
    Price,
    Rhythm,
)
from fanfaron.services import billing, invoicing, mollie
from fanfaron.services.billing import Consent, Invoicee
from fanfaron.services.cover import add_months
from fanfaron.services.mollie import MollieError
from fanfaron.services.storage import private_files
from tests.factories import FanfareFactory, UserFactory

ORGANIZATION = Invoicee(
    customer_kind=CustomerKind.ORGANIZATION,
    name="Brass Band",
    street="1 rue de la Paix",
    postal_code="75002",
    city="Paris",
    country="FR",
    organization_number="123456789",
)
PERSON = Invoicee(
    customer_kind=CustomerKind.PERSON,
    name="Alice Martin",
    street="1 rue de la Paix",
    postal_code="75002",
    city="Paris",
    country="FR",
    given_name="Alice",
    family_name="Martin",
)
CONSENT = Consent(ip="192.0.2.1", immediate_start=True)
NOBODY = UUID(int=0)
"""An id no row has."""
BACK = "https://app.test/back"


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
def now() -> datetime:
    """The real time: the fake Mollie and the database stamp rows with it."""
    return datetime.now(UTC)


async def make_band(session, now: datetime, months_old: int = 7) -> SimpleNamespace:
    """A band, read-only after seven months, and its board member."""
    user = UserFactory(locale="fr", email="alice@brass.test")
    fanfare = FanfareFactory(name="Brass Band", created_at=add_months(now, -months_old))
    session.add_all([user, fanfare])
    await session.commit()
    return SimpleNamespace(user=user, fanfare=fanfare)


async def report(session, mollie_webhooks: list[str], now: datetime) -> None:
    """Pass the webhook calls the fake made to the service."""
    while mollie_webhooks:
        await billing.handle_webhook(session, mollie_webhooks.pop(0), now)


async def paid_by_card(
    session, now, mollie_fake, mollie_webhooks, invoicee=ORGANIZATION, months_old=7
) -> SimpleNamespace:
    """A read-only band that subscribed by card and paid its first month."""
    band = await make_band(session, now, months_old)
    url = await billing.subscribe_by_card(
        session,
        band.fanfare,
        band.user,
        Rhythm.MONTHLY,
        invoicee,
        CONSENT,
        BACK,
        now,
    )
    await mollie_fake.post(url, data={"outcome": "paid"})
    await report(session, mollie_webhooks, now)
    return band


async def invoices(session) -> list[Invoice]:
    """Every invoice row, oldest first."""
    result = await session.execute(select(Invoice).order_by(col(Invoice.created_at)))
    return list(result.scalars().all())


async def first_payment(session) -> Payment:
    """The one payment of the test."""
    return (await session.execute(select(Payment))).scalars().one()


def sent(mollie_app, invoice: Invoice) -> dict:
    """The invoice as the fake Mollie received it."""
    return mollie_app.state.fake.data["sales_invoices"][invoice.mollie_invoice_id]


async def test_a_payment_received_gets_its_invoice(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """The invoice is issued at once, made out to the band and sent to the
    person who pays. The daily job keeps its PDF, made a few seconds later."""
    band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)

    [invoice] = await invoices(async_session)
    payment = await first_payment(async_session)
    assert invoice.kind is InvoiceKind.INVOICE
    assert invoice.payment_id == payment.id
    assert invoice.number == "I-00001"
    assert invoice.amount_cents == 1000
    assert invoice.band_name == "Brass Band"
    assert invoice.pdf_key is None
    await invoicing.run_invoicing(async_session, now)
    await async_session.refresh(invoice)
    assert invoice.pdf_key is not None
    with private_files.sync.open(invoice.pdf_key) as pdf:
        assert pdf.read().startswith(b"%PDF")

    body = sent(mollie_app, invoice)
    assert body["recipientIdentifier"] == str(band.fanfare.id)
    assert body["recipient"]["email"] == "alice@brass.test"
    assert body["recipient"]["organizationNumber"] == "123456789"
    assert body["memo"] == invoicing.VAT_MENTION
    first = billing.paris_today(now)
    last = add_months(now, 1).astimezone(invoicing.PARIS).date() - timedelta(days=1)
    assert body["lines"][0]["description"] == (
        f"Abonnement Fanfaron du {first:%d/%m/%Y} au {last:%d/%m/%Y}. "
        "TVA non applicable, art. L. 233-3 du CIBS"
    )
    page = f"{settings.app_url}/billing/manage/{band.fanfare.slug}"
    assert page in body["emailDetails"]["body"]
    assert await invoicing.band_documents(async_session, band.fanfare.id) == [invoice]
    assert str(invoice) == "I-00001, Brass Band"
    invoice.number = None
    assert str(invoice) == "Invoice being issued, Brass Band"


async def test_a_card_checked_with_0_gets_no_invoice(
    async_session, now, mollie_fake, mollie_webhooks
):
    """A band in its free months checks its card with 0 €: nothing to
    invoice."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks, months_old=1)
    assert await invoices(async_session) == []


async def test_a_person_is_invoiced_by_both_names(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """A band with no legal status is invoiced to the person who pays."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks, PERSON)

    [invoice] = await invoices(async_session)
    recipient = sent(mollie_app, invoice)["recipient"]
    assert (recipient["type"], recipient["givenName"], recipient["familyName"]) == (
        "consumer",
        "Alice",
        "Martin",
    )


async def test_a_refund_cancels_the_invoice_with_a_credit_note(
    async_session, now, mollie_fake, mollie_webhooks
):
    """Cancelled within 14 days, the first payment is refunded and its invoice
    cancelled. The credit note Mollie issues is listed at once, first for the
    band; the daily job keeps its PDF."""
    band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    subscription = await billing.open_subscription(async_session, band.fanfare.id)
    assert subscription is not None
    await billing.cancel(async_session, subscription, now)

    invoice, credit = await invoices(async_session)
    assert invoice.cancelled_at == now
    assert credit.pdf_key is None
    await invoicing.run_invoicing(async_session, now + timedelta(seconds=1))
    await async_session.refresh(credit)
    assert credit.kind is InvoiceKind.CREDIT_NOTE
    assert credit.number == "C-00001"
    assert credit.fanfare_id == band.fanfare.id
    assert credit.payment_id is None
    assert credit.pdf_key is not None
    documents = await invoicing.band_documents(async_session, band.fanfare.id)
    assert [document.number for document in documents] == ["C-00001", "I-00001"]


async def test_a_disputed_payment_has_its_invoice_cancelled(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """The bank took the money back: the invoice is cancelled."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    payment = await first_payment(async_session)
    await mollie_fake.post(
        f"/payments/{payment.mollie_payment_id}", data={"outcome": "chargeback"}
    )
    await report(async_session, mollie_webhooks, now)

    invoice, credit = await invoices(async_session)
    assert credit.kind is InvoiceKind.CREDIT_NOTE
    assert invoice.cancelled_at is not None
    assert sent(mollie_app, invoice)["status"] == "cancelled"


@pytest.mark.parametrize(
    ("invoicee", "field", "value"),
    [
        (ORGANIZATION, "organization_number", "123456789"),
        (PERSON, "family_name", "Martin"),
        (ORGANIZATION, "email", "alice@brass.test"),
    ],
)
async def test_an_incomplete_profile_waits_for_the_daily_job(
    async_session, now, mollie_fake, mollie_webhooks, caplog, invoicee, field, value
):
    """A band that subscribed before the app asked for all Mollie needs has no
    invoice: the team is told. Once the profile is complete, the daily job
    issues it."""
    band = await make_band(async_session, now)
    url = await billing.subscribe_by_card(
        async_session,
        band.fanfare,
        band.user,
        Rhythm.MONTHLY,
        invoicee,
        CONSENT,
        BACK,
        now,
    )
    profile = (await async_session.execute(select(BillingProfile))).scalars().one()
    setattr(profile, field, None)
    if field == "email":
        # Nor does the person who pays have one any more.
        band.user.email = None

    await async_session.commit()
    await mollie_fake.post(url, data={"outcome": "paid"})
    with caplog.at_level(logging.ERROR):
        await report(async_session, mollie_webhooks, now)

    assert "no complete billing profile" in caplog.text
    [invoice] = await invoices(async_session)
    assert invoice.mollie_invoice_id is None

    setattr(profile, field, value)
    await async_session.commit()
    await invoicing.run_invoicing(async_session, now)
    assert invoice.mollie_invoice_id is None  # still being issued, maybe

    later = now + invoicing.LOST_ANSWER + timedelta(minutes=1)
    await invoicing.run_invoicing(async_session, later)
    assert invoice.number == "I-00001"


async def test_mollie_out_of_reach_leaves_the_invoice_to_the_daily_job(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """The payment is recorded all the same; the daily job issues the
    invoice."""
    real_create = mollie.create_invoice

    async def down(**_kwargs):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_invoice", down)
    with caplog.at_level(logging.ERROR):
        band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)

    assert "failed for the payment" in caplog.text
    subscription = await billing.open_subscription(async_session, band.fanfare.id)
    assert subscription is not None
    [invoice] = await invoices(async_session)
    assert invoice.mollie_invoice_id is None

    monkeypatch.setattr(mollie, "create_invoice", real_create)
    later = now + invoicing.LOST_ANSWER + timedelta(minutes=1)
    await invoicing.run_invoicing(async_session, later)
    assert invoice.number == "I-00001"


async def test_an_invoice_whose_answer_got_lost_is_found_again(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """Mollie issued the invoice but its answer got lost: the daily job finds
    it by its payment, rather than issuing a second one."""
    real_create = mollie.create_invoice

    async def lost(**kwargs):
        """Issue the invoice, then lose the answer."""
        await real_create(**kwargs)
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_invoice", lost)
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    monkeypatch.setattr(mollie, "create_invoice", real_create)
    await invoicing.run_invoicing(async_session, now)

    [invoice] = await invoices(async_session)
    assert invoice.number == "I-00001"
    assert invoice.pdf_key is not None


async def test_a_second_request_issues_no_second_invoice(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """The webhook and the board back from Mollie may report the payment at
    once: the first to write the invoice row issues it."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    payment = await first_payment(async_session)

    await invoicing.follow(async_session, payment.id, now)
    [invoice] = await invoices(async_session)
    invoice.mollie_invoice_id = None
    await async_session.commit()
    await invoicing.follow(async_session, payment.id, now)
    assert invoice.mollie_invoice_id is None  # another request is on it

    async def unseen(_session, _payment_id):
        """Miss the row another request wrote a moment ago."""
        return None

    monkeypatch.setattr(invoicing, "_invoice_of", unseen)
    await invoicing.follow(async_session, payment.id, now)
    assert len(await invoices(async_session)) == 1


async def test_a_payment_gone_has_nothing_to_follow(async_session, now):
    """A payment row that no longer exists is left alone."""
    await invoicing.follow(async_session, NOBODY, now)
    assert await invoices(async_session) == []


async def test_the_pdf_is_kept_once_mollie_made_it(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app, monkeypatch, caplog
):
    """Right after the invoice, Mollie has no PDF yet: the daily job keeps it
    later. A failure to fetch it is logged."""
    real_create = mollie.create_invoice

    async def pdf_pending(**kwargs):
        """Issue the invoice, its PDF not made yet."""
        invoice = await real_create(**kwargs)
        mollie_app.state.fake.data["sales_invoices"][invoice.id]["pdfPending"] = True
        return invoice

    monkeypatch.setattr(mollie, "create_invoice", pdf_pending)
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    [invoice] = await invoices(async_session)
    assert invoice.pdf_key is None
    real_pdf = mollie.invoice_pdf

    async def down(_invoice_id):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "invoice_pdf", down)
    with caplog.at_level(logging.ERROR):
        await invoicing.run_invoicing(async_session, now)

    assert "no PDF for" in caplog.text
    monkeypatch.setattr(mollie, "invoice_pdf", real_pdf)
    await invoicing.run_invoicing(async_session, now)
    await async_session.refresh(invoice)
    assert invoice.pdf_key is None  # still being made

    del sent(mollie_app, invoice)["pdfPending"]
    await invoicing.run_invoicing(async_session, now)
    await async_session.refresh(invoice)
    assert invoice.pdf_key is not None


async def test_a_refund_whose_cancel_failed_is_cancelled_later(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """Mollie did not answer when the payment was refunded: the daily job
    cancels the invoice."""
    band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    real_cancel = mollie.cancel_invoice

    async def down(_invoice_id):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "cancel_invoice", down)
    subscription = await billing.open_subscription(async_session, band.fanfare.id)
    assert subscription is not None
    await billing.cancel(async_session, subscription, now)
    [invoice] = await invoices(async_session)
    assert invoice.cancelled_at is None

    monkeypatch.setattr(mollie, "cancel_invoice", real_cancel)
    await invoicing.run_invoicing(async_session, now)
    assert invoice.cancelled_at == now


async def test_the_daily_job_keeps_every_document_mollie_issued(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """A document Mollie issued without the app is kept too: for another
    band, for a band the app does not know, or a second invoice of a payment.
    A document already kept is kept once."""
    band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    payment = await first_payment(async_session)
    other = FanfareFactory(name="Other Band")
    async_session.add(other)
    await async_session.commit()
    recipient = invoicing._recipient(
        (await async_session.execute(select(BillingProfile))).scalars().one(),
        "alice@brass.test",
    )
    assert recipient is not None

    async def issue(band_id, payment_id):
        """An invoice issued at Mollie, by hand."""
        return await mollie.create_invoice(
            payment_id=payment_id,
            mollie_payment_id="tr_other",
            band_id=band_id,
            recipient=recipient,
            lines=[mollie.InvoiceLine("By hand", 500)],
            memo=invoicing.VAT_MENTION,
            email_subject="Facture",
            email_body="Bonjour",
        )

    await issue(other.id, NOBODY)
    # A second invoice of the payment, made by hand in Mollie's dashboard.
    stored = mollie_app.state.fake.data["sales_invoices"]
    original = next(iter(stored.values()))
    stored["invoice_again"] = original | {
        "id": "invoice_again",
        "invoiceNumber": "I-00003",
        "recipientIdentifier": str(NOBODY),
    }
    await invoicing.run_invoicing(async_session, now)
    await invoicing.run_invoicing(async_session, now)

    first, for_other, second = sorted(
        await invoices(async_session), key=lambda invoice: str(invoice.number)
    )
    assert first.payment_id == payment.id
    assert (for_other.fanfare_id, for_other.band_name) == (other.id, "Other Band")
    assert for_other.payment_id is None
    assert (second.fanfare_id, second.band_name) == (None, "Brass Band")
    assert second.payment_id is None
    documents = await invoicing.band_documents(async_session, band.fanfare.id)
    assert [document.number for document in documents] == ["I-00001"]


async def test_an_odd_identifier_belongs_to_no_band(async_session):
    """A recipient identifier the app did not send names no band."""
    assert invoicing._uuid("not-a-uuid") is None
    assert invoicing._uuid(None) is None


async def test_a_document_that_cannot_be_kept_is_logged(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """One document failing does not stop the others."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)

    async def broken(_session, _remote):
        """Fail to record."""
        raise RuntimeError("broken")

    monkeypatch.setattr(invoicing, "_archive", broken)
    with caplog.at_level(logging.ERROR):
        await invoicing.run_invoicing(async_session, now)

    assert "could not record" in caplog.text


async def test_a_year_by_transfer_is_invoiced_for_its_year(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """A year paid by bank transfer has its period on its cover."""
    band = await make_band(async_session, now)
    url = await billing.pay_year_by_transfer(
        async_session, band.fanfare, band.user, ORGANIZATION, CONSENT, BACK, now
    )
    await mollie_fake.post(url, data={"outcome": "paid"})
    await report(async_session, mollie_webhooks, now)

    [invoice] = await invoices(async_session)
    cover = (
        (
            await async_session.execute(
                select(BandCover).where(BandCover.source == CoverSource.TRANSFER)
            )
        )
        .scalars()
        .one()
    )
    assert cover.ends_at is not None
    first = cover.starts_at.astimezone(invoicing.PARIS).date()
    last = cover.ends_at.astimezone(invoicing.PARIS).date() - timedelta(days=1)
    assert sent(mollie_app, invoice)["lines"][0]["description"].startswith(
        f"Abonnement Fanfaron du {first:%d/%m/%Y} au {last:%d/%m/%Y}."
    )
    # No subscription to cancel.
    assert "résilier" not in sent(mollie_app, invoice)["emailDetails"]["body"]


async def test_a_payment_with_no_period_says_so(async_session, now):
    """A payment with no period and no cover gets a line without dates."""
    band = await make_band(async_session, now)
    payment = Payment(
        fanfare_id=band.fanfare.id,
        band_name="Brass Band",
        kind=PaymentKind.TRANSFER_YEAR,
        method=PaymentMethod.BANK_TRANSFER,
        amount_cents=10000,
        status=PaymentStatus.PAID,
    )
    async_session.add(payment)
    await async_session.commit()
    period = await invoicing._period(async_session, payment)
    assert period is None
    assert invoicing._line(period) == (
        "Abonnement Fanfaron. TVA non applicable, art. L. 233-3 du CIBS"
    )


def test_the_e_mail_of_a_band_gone_leads_to_the_app():
    """A band deleted since: the link leads to the app."""
    mail = invoicing.invoice_mail("Brass Band", None, "en")
    assert f"{settings.app_url}\n" in mail.text


@pytest.mark.parametrize(
    ("address", "expected"),
    [("treasurer@brass.test", "treasurer@brass.test"), (None, "alice@brass.test")],
)
async def test_the_invoice_goes_to_whoever_pays_now(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app, address, expected
):
    """The person who pays changed their address since they subscribed: the
    invoice goes to the new one. Without one, it goes to the last known."""
    band = await make_band(async_session, now)
    url = await billing.subscribe_by_card(
        async_session,
        band.fanfare,
        band.user,
        Rhythm.MONTHLY,
        ORGANIZATION,
        CONSENT,
        BACK,
        now,
    )
    band.user.email = address
    await async_session.commit()
    await mollie_fake.post(url, data={"outcome": "paid"})
    await report(async_session, mollie_webhooks, now)

    [invoice] = await invoices(async_session)
    assert sent(mollie_app, invoice)["recipient"]["email"] == expected


async def test_a_year_by_transfer_goes_to_the_board_member_who_paid(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """A year by transfer has no subscription: its invoice goes to the board
    member who paid it."""
    band = await make_band(async_session, now)
    url = await billing.pay_year_by_transfer(
        async_session, band.fanfare, band.user, ORGANIZATION, CONSENT, BACK, now
    )
    band.user.email = "treasurer@brass.test"
    await async_session.commit()
    await mollie_fake.post(url, data={"outcome": "paid"})
    await report(async_session, mollie_webhooks, now)

    [invoice] = await invoices(async_session)
    assert sent(mollie_app, invoice)["recipient"]["email"] == "treasurer@brass.test"


async def test_an_invoice_numbered_later_is_completed_by_the_daily_job(
    async_session, now, mollie_fake, mollie_webhooks
):
    """Mollie may answer before it numbers the invoice: the daily job copies
    the number once Mollie has it."""
    band = await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    [invoice] = await invoices(async_session)
    invoice.number = None
    invoice.issued_at = None
    await async_session.commit()
    assert await invoicing.band_documents(async_session, band.fanfare.id) == []

    await invoicing.run_invoicing(async_session, now)
    assert invoice.number == "I-00001"
    assert invoice.issued_at is not None


async def test_a_storage_failure_is_left_to_the_next_day(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """A PDF that cannot be stored is logged, and stored the next day."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    real_save = private_files.save

    def broken(_content, _name):
        """Fail as a storage out of reach would."""
        raise OSError("storage down")

    monkeypatch.setattr(private_files, "save", broken)
    with caplog.at_level(logging.ERROR):
        await invoicing.run_invoicing(async_session, now)

    assert "no PDF for the invoice" in caplog.text
    monkeypatch.setattr(private_files, "save", real_save)
    await invoicing.run_invoicing(async_session, now)
    [invoice] = await invoices(async_session)
    await async_session.refresh(invoice)
    assert invoice.pdf_key is not None


async def test_mollie_out_of_reach_skips_only_the_reading(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """Mollie's list out of reach: the missing invoices are issued all the
    same."""
    real_create = mollie.create_invoice

    async def down(**_kwargs):
        """Fail as a network would."""
        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "create_invoice", down)
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    monkeypatch.setattr(mollie, "create_invoice", real_create)

    async def no_pages():
        """Fail before the first page."""
        for page in ():
            yield page

        raise MollieError("Mollie did not answer")

    monkeypatch.setattr(mollie, "invoice_pages", no_pages)
    with caplog.at_level(logging.ERROR):
        later = now + invoicing.LOST_ANSWER + timedelta(minutes=1)
        await invoicing.run_invoicing(async_session, later)

    assert "could not read Mollie's documents" in caplog.text
    [invoice] = await invoices(async_session)
    await async_session.refresh(invoice)
    assert invoice.number == "I-00001"


async def test_the_reading_stops_at_a_page_with_nothing_new(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch
):
    """Mollie lists the newest first: once a page brings nothing new, the
    older pages are not read."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
    await invoicing.run_invoicing(async_session, now)
    read = []

    async def pages():
        """A known page, then one the job must not reach."""
        yield [await _known(async_session)]
        read.append("older")
        yield []

    monkeypatch.setattr(mollie, "invoice_pages", pages)
    await invoicing.run_invoicing(async_session, now)
    assert read == []


async def _known(session):
    """The document the app already recorded, as Mollie lists it."""
    [invoice] = await invoices(session)
    return mollie.MollieInvoice(
        id=str(invoice.mollie_invoice_id),
        kind=InvoiceKind.INVOICE,
        number=invoice.number,
        status="paid",
        issued_at=invoice.issued_at,
        amount_cents=invoice.amount_cents,
        band_id=None,
        recipient_name="Brass Band",
        payment_id=None,
    )


async def test_a_payment_the_daily_job_cannot_invoice_is_logged(
    async_session, now, mollie_fake, mollie_webhooks, monkeypatch, caplog
):
    """One payment failing does not stop the others."""

    async def broken(_session, _payment_id, _now):
        """Fail to invoice."""
        raise RuntimeError("broken")

    monkeypatch.setattr(invoicing, "_follow", broken)
    with caplog.at_level(logging.ERROR):
        await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)
        caplog.clear()
        await invoicing.run_invoicing(async_session, now)

    assert "failed for the payment" in caplog.text


async def test_the_e_mail_is_in_the_language_of_the_person_who_pays(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app
):
    """The invoice stays in French; the e-mail with it reads in the payer's
    language."""
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)

    [invoice] = await invoices(async_session)
    email = sent(mollie_app, invoice)["emailDetails"]
    assert email["subject"] == "Facture de l’abonnement Fanfaron de Brass Band"
    assert email["body"].startswith("Bonjour,")


async def test_without_a_payer_the_e_mail_reads_in_the_default_language(
    async_session, now, mollie_fake, mollie_webhooks, mollie_app, monkeypatch
):
    """The person who paid left: the invoice goes to the last address known,
    with an e-mail in the app's default language."""

    async def nobody(_session, _payment):
        """No payer any more."""
        return None

    monkeypatch.setattr(invoicing, "_payer", nobody)
    await paid_by_card(async_session, now, mollie_fake, mollie_webhooks)

    [invoice] = await invoices(async_session)
    body = sent(mollie_app, invoice)
    assert body["recipient"]["email"] == "alice@brass.test"
    subject = invoicing._SUBJECT.render(settings.default_user_locale, band="Brass Band")
    assert body["emailDetails"]["subject"] == subject
