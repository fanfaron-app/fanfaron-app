from datetime import UTC, datetime, timedelta
from uuid import uuid7

import factory

from fanfaron.models import (
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    AttendanceStatus,
    Event,
    EventOrganizer,
    Expense,
    ExpenseAttachment,
    ExpenseStatus,
    Fanfare,
    Instrument,
    InstrumentKind,
    Invitation,
    Musician,
    MusicianRole,
    NotificationPreference,
    OTPCode,
    OTPPurpose,
    Part,
    Piece,
    PieceArranger,
    PieceAttachment,
    Pupitre,
    PushSubscription,
    PushTransport,
    User,
    generate_slug,
)


class UserFactory(factory.Factory):
    class Meta:
        model = User

    id = factory.LazyFunction(uuid7)
    name = factory.Sequence(lambda n: f"User {n}")
    email = factory.LazyAttribute(
        lambda obj: f"{obj.name.lower().replace(' ', '.')}@example.com"
    )
    phone = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class FanfareFactory(factory.Factory):
    class Meta:
        model = Fanfare

    id = factory.LazyFunction(uuid7)
    name = factory.Sequence(lambda n: f"Fanfare {n}")
    slug = factory.LazyAttribute(lambda obj: generate_slug(obj.name))
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class InstrumentFactory(factory.Factory):
    class Meta:
        model = Instrument

    id = factory.LazyFunction(uuid7)
    kind = factory.Sequence(
        lambda n: list(InstrumentKind)[n % len(InstrumentKind)].value
    )
    fanfare_id = None
    position = factory.Sequence(lambda n: n)
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class MusicianFactory(factory.Factory):
    class Meta:
        model = Musician

    id = factory.LazyFunction(uuid7)
    user_id = None
    fanfare_id = None
    role = MusicianRole.MEMBER
    primary_instrument_id = None
    left_at = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class InvitationFactory(factory.Factory):
    class Meta:
        model = Invitation

    id = factory.LazyFunction(uuid7)
    fanfare_id = None
    user_id = None
    musician_id = None
    identifier = None
    role = MusicianRole.MEMBER
    invited_by_id = None
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(days=30))
    resolved_at = None
    outcome = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class PupitreFactory(factory.Factory):
    class Meta:
        model = Pupitre

    id = factory.LazyFunction(uuid7)
    minimum_required = 1
    fanfare_id = None
    instrument_id = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class EventFactory(factory.Factory):
    class Meta:
        model = Event

    id = factory.LazyFunction(uuid7)
    name = factory.Sequence(lambda n: f"Event {n}")
    start_date = factory.LazyFunction(lambda: datetime.now(UTC))
    end_date = None
    location = None
    fanfare_id = None
    event_type = None
    confirmation_status = "PENDING"
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class AttendanceFactory(factory.Factory):
    class Meta:
        model = Attendance

    id = factory.LazyFunction(uuid7)
    status = AttendanceStatus.PRESENT
    event_id = None
    musician_id = None
    alternate_instrument_id = None
    comment = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class AnnouncementFactory(factory.Factory):
    class Meta:
        model = Announcement

    id = factory.LazyFunction(uuid7)
    title = factory.Sequence(lambda n: f"Announcement {n}")
    content = factory.Sequence(lambda n: f"Content for announcement {n}")
    fanfare_id = None
    author_id = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class AnnouncementReadReceiptFactory(factory.Factory):
    class Meta:
        model = AnnouncementReadReceipt

    id = factory.LazyFunction(uuid7)
    announcement_id = None
    musician_id = None
    read_at = factory.LazyFunction(lambda: datetime.now(UTC))


class EventOrganizerFactory(factory.Factory):
    class Meta:
        model = EventOrganizer

    id = factory.LazyFunction(uuid7)
    event_id = None
    musician_id = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class OTPCodeFactory(factory.Factory):
    class Meta:
        model = OTPCode

    id = factory.LazyFunction(uuid7)
    identifier = factory.Sequence(lambda n: f"user{n}@example.com")
    code = "123456"
    purpose = OTPPurpose.LOGIN
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC))
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class PushSubscriptionFactory(factory.Factory):
    class Meta:
        model = PushSubscription

    id = factory.LazyFunction(uuid7)
    user_id = None
    transport = PushTransport.FCM
    token = factory.Sequence(lambda n: f"fcm-token-{n}")
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class ExpenseFactory(factory.Factory):
    class Meta:
        model = Expense

    id = factory.LazyFunction(uuid7)
    amount = 5000
    comment = None
    status = ExpenseStatus.PENDING
    reimbursed_amount = None
    fanfare_id = None
    event_id = None
    musician_id = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class ExpenseAttachmentFactory(factory.Factory):
    class Meta:
        model = ExpenseAttachment

    id = factory.LazyFunction(uuid7)
    expense_id = None
    filename = factory.Sequence(lambda n: f"expense-attachment-{n}.jpg")
    original_name = factory.Sequence(lambda n: f"receipt-{n}.jpg")
    content_type = "image/jpeg"
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class PieceFactory(factory.Factory):
    class Meta:
        model = Piece

    id = factory.LazyFunction(uuid7)
    title = factory.Sequence(lambda n: f"Piece {n}")
    composer = None
    fanfare_id = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))
    updated_at = factory.LazyFunction(lambda: datetime.now(UTC))


class PieceArrangerFactory(factory.Factory):
    class Meta:
        model = PieceArranger

    id = factory.LazyFunction(uuid7)
    piece_id = None
    position = 0
    musician_id = None
    name = None


class PartFactory(factory.Factory):
    class Meta:
        model = Part

    id = factory.LazyFunction(uuid7)
    piece_id = None
    filename = factory.Sequence(lambda n: f"piece-part-{n}.pdf")
    original_name = factory.Sequence(lambda n: f"part-{n}.pdf")
    content_type = "application/pdf"
    label = None
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class PieceAttachmentFactory(factory.Factory):
    class Meta:
        model = PieceAttachment

    id = factory.LazyFunction(uuid7)
    piece_id = None
    filename = factory.Sequence(lambda n: f"piece-att-{n}.mscz")
    original_name = factory.Sequence(lambda n: f"conductor-{n}.mscz")
    content_type = "application/octet-stream"
    created_at = factory.LazyFunction(lambda: datetime.now(UTC))


class NotificationPreferenceFactory(factory.Factory):
    class Meta:
        model = NotificationPreference

    id = factory.LazyFunction(uuid7)
    musician_id = None
    events = True
    announcements = True
    expenses = True
    management = True
