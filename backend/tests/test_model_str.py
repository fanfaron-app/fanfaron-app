from datetime import UTC, date, datetime
from uuid import UUID, uuid7

import pytest
from sqlmodel import SQLModel

from fanfaron.models import (
    Activity,
    ActivityType,
    Announcement,
    AnnouncementReadReceipt,
    BandExport,
    BandExportStatus,
    BillingNotice,
    BillingProfile,
    ClientVersion,
    CustomerKind,
    DailyUsage,
    Event,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventSetlist,
    Mandate,
    MandateMethod,
    NoticeKind,
    NotificationPreference,
    PartInstrumentLink,
    Payment,
    PaymentKind,
    PaymentMethod,
    PaymentStatus,
    Price,
    PushSubscription,
    PushTransport,
    Rhythm,
    SetlistItem,
    Subscription,
    SubscriptionStatus,
    TermsAcceptance,
)

MOMENT = datetime(2026, 12, 3, 14, 5, tzinfo=UTC)
ID = UUID("01a27a40-0000-7000-8000-000000000001")


def _table_models() -> list[type[SQLModel]]:
    """Every model stored in a table."""
    models = []
    pending = [SQLModel]
    while pending:
        for model in pending.pop().__subclasses__():
            pending.append(model)
            # A model with two stored parents is reached twice.
            if hasattr(model, "__table__") and model not in models:
                models.append(model)

    return models


@pytest.mark.parametrize("model", _table_models(), ids=lambda model: model.__name__)
def test_every_table_model_has_a_label(model):
    """A row shows its own data in the backoffice, not every field it holds."""
    assert model.__str__ is not SQLModel.__str__


@pytest.mark.parametrize(
    ("row", "text"),
    [
        (
            BillingNotice(
                subscription_id=ID,
                kind=NoticeKind.RENEWAL,
                about="2027-07-01",
                due_on=date(2027, 7, 1),
            ),
            "renewal 2027-07-01",
        ),
        (
            Activity(
                fanfare_id=ID,
                type=ActivityType.EVENT_CREATED,
                payload={},
                created_at=MOMENT,
            ),
            "EVENT_CREATED 2026-12-03 15:05",
        ),
        (
            AnnouncementReadReceipt(
                announcement_id=ID,
                musician_id=ID,
                read_at=datetime(2026, 12, 3, 23, 30, tzinfo=UTC),
            ),
            "2026-12-04 00:30",
        ),
        (
            BandExport(fanfare_id=ID, status=BandExportStatus.READY, created_at=MOMENT),
            "ready 2026-12-03 15:05",
        ),
        (
            ClientVersion(user_id=ID, platform="android", build="2026.12.1"),
            "android 2026.12.1",
        ),
        (EventGroup(fanfare_id=ID, name="Dunkirk carnival"), "Dunkirk carnival"),
        (
            EventGroupAttachment(
                group_id=ID,
                filename="f.pdf",
                original_name="Road book.pdf",
                content_type="application/pdf",
            ),
            "Road book.pdf",
        ),
        (EventGroupOrganizer(group_id=ID, musician_id=ID), str(ID)),
        (
            DailyUsage(day=date(2026, 12, 3), active_1d=1, active_7d=2, active_30d=3),
            "2026-12-03",
        ),
        (
            NotificationPreference(
                musician_id=ID,
                events=True,
                announcements=False,
                expenses=True,
                management=False,
                pieces=True,
            ),
            "events, expenses, pieces",
        ),
        (
            NotificationPreference(
                musician_id=ID,
                events=False,
                announcements=False,
                expenses=False,
                management=False,
                pieces=False,
            ),
            "-",
        ),
        (PartInstrumentLink(part_id=uuid7(), instrument_id=ID), str(ID)),
        (
            PushSubscription(
                id=ID, user_id=uuid7(), transport=PushTransport.FCM, token="secret"
            ),
            f"FCM {ID}",
        ),
        (SetlistItem(setlist_id=uuid7(), piece_id=ID), str(ID)),
        (EventSetlist(event_id=uuid7(), setlist_id=ID), str(ID)),
        (Event(fanfare_id=ID, start_date=MOMENT), "2026-12-03"),
        (
            Announcement(fanfare_id=ID, author_id=ID, content="Rehearsal moved " * 10),
            "Rehearsal moved Rehearsal moved Rehearsal moved Rehearsal mo",
        ),
        (Announcement(id=ID, fanfare_id=ID, author_id=ID, content="  "), str(ID)),
        (
            BillingProfile(
                fanfare_id=ID,
                customer_kind=CustomerKind.ORGANIZATION,
                name="Brass Band",
                street="1 rue de la Paix",
                postal_code="75002",
                city="Paris",
                country="FR",
            ),
            "Brass Band, Paris",
        ),
        (
            TermsAcceptance(terms_version="2026-12-03", ip="::1", created_at=MOMENT),
            "2026-12-03 2026-12-03 15:05",
        ),
        (
            Mandate(
                mollie_mandate_id="mdt_1",
                mollie_customer_id="cst_1",
                method=MandateMethod.CARD,
                signed_at=MOMENT,
                ip="::1",
                card_last4="4242",
            ),
            "card 4242",
        ),
        (
            Mandate(
                mollie_mandate_id="mdt_2",
                mollie_customer_id="cst_1",
                method=MandateMethod.DIRECT_DEBIT,
                signed_at=MOMENT,
                ip="::1",
            ),
            "direct_debit -",
        ),
        (
            Subscription(
                band_name="Brass Band",
                rhythm=Rhythm.MONTHLY,
                amount_cents=1000,
                anchor_day=5,
                next_due_on=date(2027, 1, 5),
                status=SubscriptionStatus.ACTIVE,
            ),
            "Brass Band monthly active",
        ),
        (
            Payment(
                band_name="Brass Band",
                kind=PaymentKind.RECURRING,
                method=PaymentMethod.CARD,
                amount_cents=1000,
                status=PaymentStatus.PAID,
            ),
            "recurring 10.00 EUR paid",
        ),
        (
            Price(
                rhythm=Rhythm.YEARLY,
                amount_cents=10000,
                effective_on=date(2027, 1, 1),
            ),
            "yearly 100.00 EUR from 2027-01-01",
        ),
    ],
    ids=lambda value: type(value).__name__ if isinstance(value, SQLModel) else None,
)
def test_a_row_shows_its_own_data(row, text):
    """Each row reads well on its own, without loading another table."""
    assert str(row) == text
