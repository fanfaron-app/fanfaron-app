from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel, func, select

from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ActivityType,
    AnnouncementAttachment,
    AttendanceNotice,
    AttendanceStatus,
    BandCover,
    BandExport,
    BillingNotice,
    BillingProfile,
    ClientVersion,
    CoverReminder,
    CoverSource,
    CustomerKind,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventSetlist,
    ExpenseCategory,
    Fanfare,
    HeldTopic,
    InvitationLink,
    InvitationOutcome,
    Invoice,
    InvoiceKind,
    Mandate,
    MandateMethod,
    NoticeKind,
    PartInstrumentLink,
    Payment,
    PaymentKind,
    PaymentMethod,
    ReminderKind,
    Rhythm,
    Setlist,
    SetlistItem,
    Subscription,
    SubscriptionAmount,
    TermsAcceptance,
    User,
)
from fanfaron.services.deletion import (
    deletion_due_at,
    due_fanfares,
    purge_due_fanfares,
    purge_fanfare,
)
from fanfaron.services.held_notifications import hold
from fanfaron.services.logos import card_image_name, old_card_logo_name
from fanfaron.services.storage import private_files, public_files
from fanfaron.services.thumbnails import thumbnail_name
from tests.factories import (
    AnnouncementFactory,
    AnnouncementReadReceiptFactory,
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseAttachmentFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    NotificationPreferenceFactory,
    OTPCodeFactory,
    PartFactory,
    PieceArrangerFactory,
    PieceAttachmentFactory,
    PieceFactory,
    PupitreFactory,
    PushSubscriptionFactory,
    UserFactory,
)

# Tables that belong to an account rather than to a band: purging a band must
# not touch a single row of them.
# The tables no band owns: the accounts' own, and the nightly totals.
FREE_OF_BANDS = {
    "user",
    "otp_code",
    "pushsubscription",
    "client_version",
    "daily_usage",
    "price",
}
# Accounting records and proof of the contract, kept ten years: the purge only
# cuts their link to the band.
KEPT_WITHOUT_THE_BAND = {
    "terms_acceptance",
    "mandate",
    "subscription",
    "payment",
    "invoice",
}
# Rows that follow a subscription, with no link of their own to the band.
KEPT_WITH_THE_SUBSCRIPTION = {"billing_notice", "subscription_amount"}


@dataclass
class Band:
    """A fully populated band, with the objects its rows point at."""

    fanfare: Fanfare
    public_names: list[str] = field(default_factory=list)
    private_names: list[str] = field(default_factory=list)


async def _populate(session: AsyncSession, user: User, name: str) -> Band:
    """Create a band with one row in every table that hangs off one.

    The test below asserts that each of those tables held two rows before the
    purge, so a table added to the schema and forgotten here fails loudly rather
    than quietly going unchecked.
    """
    fanfare = FanfareFactory(name=name, logo=f"{name}-logo.png")
    session.add(fanfare)
    await session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    instrument = InstrumentFactory(fanfare_id=fanfare.id)
    group = EventGroup(fanfare_id=fanfare.id, name=f"{name} festival")
    session.add(group)
    await session.commit()
    event = EventFactory(fanfare_id=fanfare.id, group_id=group.id)
    piece = PieceFactory(fanfare_id=fanfare.id)
    setlist = Setlist(name=f"{name} setlist", fanfare_id=fanfare.id)
    session.add_all([musician, instrument, event, piece, setlist])
    await session.commit()

    category = ExpenseCategory(fanfare_id=fanfare.id, name=f"{name} travel")
    session.add(category)
    await session.commit()

    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        category_id=category.id,
    )
    part = PartFactory(piece_id=piece.id)
    session.add_all([announcement, expense, part])
    await session.commit()

    session.add_all(
        [
            NotificationPreferenceFactory(musician_id=musician.id),
            PupitreFactory(fanfare_id=fanfare.id, instrument_id=instrument.id),
            AttendanceFactory(
                event_id=event.id,
                musician_id=musician.id,
                alternate_instrument_id=instrument.id,
            ),
            EventOrganizerFactory(event_id=event.id, musician_id=musician.id),
            EventGroupOrganizer(group_id=group.id, musician_id=musician.id),
            EventGroupAttachment(
                group_id=group.id,
                filename=f"{name}-road-book.pdf",
                original_name="road-book.pdf",
                content_type="application/pdf",
            ),
            AttendanceNotice(
                event_id=event.id,
                musician_id=musician.id,
                status_before=AttendanceStatus.NOT_ANSWERED,
                change_id=uuid4(),
            ),
            EventAttachment(
                event_id=event.id,
                filename=f"{name}-event.pdf",
                original_name="programme.pdf",
                content_type="application/pdf",
            ),
            ExpenseAttachmentFactory(
                expense_id=expense.id, filename=f"{name}-receipt.jpg"
            ),
            AnnouncementAttachment(
                announcement_id=announcement.id,
                filename=f"{name}-announcement.pdf",
                original_name="poster.pdf",
                content_type="application/pdf",
            ),
            AnnouncementReadReceiptFactory(
                announcement_id=announcement.id, musician_id=musician.id
            ),
            PieceArrangerFactory(piece_id=piece.id, musician_id=musician.id),
            PieceAttachmentFactory(piece_id=piece.id, filename=f"{name}-score.mscz"),
            PartInstrumentLink(part_id=part.id, instrument_id=instrument.id),
            SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=0),
            EventSetlist(event_id=event.id, setlist_id=setlist.id, position=0),
            InvitationFactory(
                fanfare_id=fanfare.id,
                user_id=user.id,
                resolved_at=datetime.now(UTC),
                outcome=InvitationOutcome.DECLINED,
            ),
            InvitationLink(
                fanfare_id=fanfare.id,
                token=f"{name}-token",
                created_by=user.id,
                expires_at=datetime.now(UTC) + timedelta(days=7),
            ),
            BandCover(
                fanfare_id=fanfare.id,
                source=CoverSource.GIFT,
                starts_at=datetime.now(UTC),
            ),
            CoverReminder(
                fanfare_id=fanfare.id,
                cover_end=datetime.now(UTC),
                kind=ReminderKind.MONTH_LEFT,
            ),
            BandExport(
                fanfare_id=fanfare.id,
                requested_by_user_id=user.id,
                filename=f"{name}-export.zip",
            ),
            Activity(
                fanfare_id=fanfare.id,
                actor_id=user.id,
                type=ActivityType.EVENT_CREATED,
                payload={"actor_name": "Someone"},
            ),
        ]
    )
    await session.commit()
    # A cancelled event nobody was told of keeps its creation.
    await hold(session, HeldTopic.EVENT_CREATED, event.id, user.id, "CANCELLED")
    await session.commit()

    terms = TermsAcceptance(
        fanfare_id=fanfare.id, user_id=user.id, terms_version="2026-12-03", ip="::1"
    )
    mandate = Mandate(
        fanfare_id=fanfare.id,
        mollie_mandate_id=f"mdt_{name}",
        mollie_customer_id=f"cst_{name}",
        method=MandateMethod.CARD,
        signed_at=datetime.now(UTC),
        ip="::1",
    )
    session.add_all([terms, mandate])
    await session.commit()
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name=name,
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=5,
        next_due_on=date(2027, 1, 5),
        mandate_id=mandate.id,
        payer_user_id=user.id,
        terms_acceptance_id=terms.id,
    )
    session.add(subscription)
    await session.commit()
    session.add_all(
        [
            BillingProfile(
                fanfare_id=fanfare.id,
                customer_kind=CustomerKind.ORGANIZATION,
                name=name,
                street="1 rue de la Paix",
                postal_code="75002",
                city="Paris",
                country="FR",
            ),
            Payment(
                fanfare_id=fanfare.id,
                band_name=name,
                subscription_id=subscription.id,
                mandate_id=mandate.id,
                kind=PaymentKind.RECURRING,
                method=PaymentMethod.CARD,
                amount_cents=1000,
                period_start=date(2027, 1, 5),
            ),
            Invoice(
                kind=InvoiceKind.INVOICE,
                fanfare_id=fanfare.id,
                band_name=name,
                amount_cents=1000,
                number=f"I-{name}",
            ),
            BillingNotice(
                subscription_id=subscription.id,
                kind=NoticeKind.SUBSCRIBED,
                about="",
            ),
            SubscriptionAmount(
                subscription_id=subscription.id,
                total_cents=1500,
                effective_on=date(2027, 1, 5),
                set_at=datetime.now(UTC),
                set_by_user_id=user.id,
            ),
        ]
    )
    await session.commit()

    # Everything a band uploads is private; the logo and the pictures of its
    # link cards are the only public objects it owns. Thumbnails go with the private ones because only a PDF ever gets
    # one, and a logo is an image.
    band = Band(
        fanfare=fanfare,
        public_names=[
            fanfare.logo,
            card_image_name(fanfare.logo),
            old_card_logo_name(fanfare.logo),
        ],
        private_names=[
            f"{name}-event.pdf",
            f"{name}-road-book.pdf",
            f"{name}-announcement.pdf",
            f"{name}-score.mscz",
            part.filename,
            f"{name}-receipt.jpg",
            f"{name}-export.zip",
        ],
    )
    for stored in band.public_names:
        public_files.sync.save(b"stored bytes", stored)

    for stored in band.private_names:
        private_files.sync.save(b"stored bytes", stored)
        private_files.sync.save(b"thumbnail bytes", thumbnail_name(stored))

    return band


async def _counts(session: AsyncSession) -> dict[str, int]:
    """Row count per table of the whole schema."""
    counts = {}
    for table in SQLModel.metadata.sorted_tables:
        result = await session.execute(select(func.count()).select_from(table))
        counts[table.name] = result.scalar_one()

    return counts


async def test_purge_fanfare_empties_every_table_it_owns(async_session, storage_dir):
    """A purged band leaves no row behind, and the other band keeps all of its.

    Counting the whole schema rather than the tables the purge knows about is
    the point: a table wired to a band later on shows up here as a row that
    outlived its band.
    """
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    async_session.add_all(
        [
            PushSubscriptionFactory(user_id=user.id),
            OTPCodeFactory(),
            ClientVersion(user_id=user.id, platform="web", build="1795123281441"),
        ],
    )
    await async_session.commit()

    doomed = await _populate(async_session, user, "doomed")
    survivor = await _populate(async_session, user, "survivor")
    before = await _counts(async_session)

    await purge_fanfare(async_session, doomed.fanfare)

    after = await _counts(async_session)
    for name, count in after.items():
        if name in FREE_OF_BANDS:
            assert count == before[name], f"{name} lost rows it does not own"
            continue

        if name in KEPT_WITH_THE_SUBSCRIPTION:
            assert count == before[name] == 2, f"{name} lost rows it keeps"
            continue

        if name in KEPT_WITHOUT_THE_BAND:
            table = SQLModel.metadata.tables[name]
            orphans = await async_session.execute(
                select(func.count())
                .select_from(table)
                .where(table.c.fanfare_id.is_(None))
            )
            assert count == before[name] == 2, f"{name} lost rows it keeps"
            assert orphans.scalar_one() == 1, f"{name} kept its link to the band"
            continue

        assert before[name] == 2, f"{name} was not populated for both bands"
        assert count == 1, f"{name} kept {count} rows of the purged band"

    remaining = (await async_session.execute(select(Fanfare))).scalars().all()
    assert [f.id for f in remaining] == [survivor.fanfare.id]


async def test_purge_fanfare_deletes_the_files_it_owns(
    async_session, storage_dir, private_storage_dir
):
    """Rows and objects go together, thumbnails included.

    Each name is looked for in the store that owns it rather than in one shared
    directory: a purge that reached into the wrong bucket — or a file written to
    the wrong one — used to read exactly like a correct pass.
    """
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    doomed = await _populate(async_session, user, "doomed")
    survivor = await _populate(async_session, user, "survivor")

    await purge_fanfare(async_session, doomed.fanfare)

    for stored in doomed.public_names:
        assert not (storage_dir / stored).exists()

    for stored in doomed.private_names:
        assert not (private_storage_dir / stored).exists()
        assert not (private_storage_dir / thumbnail_name(stored)).exists()

    for stored in survivor.public_names:
        assert (storage_dir / stored).exists()

    for stored in survivor.private_names:
        assert (private_storage_dir / stored).exists()
        assert (private_storage_dir / thumbnail_name(stored)).exists()


async def test_purge_fanfare_without_a_logo(async_session, storage_dir):
    """A band that never uploaded a logo purges like any other."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    fanfare = FanfareFactory(name="Bare", logo=None)
    async_session.add(fanfare)
    await async_session.commit()

    await purge_fanfare(async_session, fanfare)

    assert (await _counts(async_session))["fanfare"] == 0


async def test_due_fanfares_waits_for_the_grace_period(async_session):
    """Only the bands whose grace period has run out come back."""
    now = datetime.now(UTC)
    grace = timedelta(days=settings.fanfare_deletion_grace_days)
    never_asked = FanfareFactory(name="Alive")
    just_asked = FanfareFactory(name="Waiting", deletion_requested_at=now)
    almost = FanfareFactory(
        name="Almost", deletion_requested_at=now - grace + timedelta(hours=1)
    )
    overdue = FanfareFactory(
        name="Overdue", deletion_requested_at=now - grace - timedelta(hours=1)
    )
    async_session.add_all([never_asked, just_asked, almost, overdue])
    await async_session.commit()

    due = await due_fanfares(async_session, now)

    assert [f.name for f in due] == ["Overdue"]


async def test_a_deletion_cancelled_since_the_band_was_listed_keeps_it(
    async_session, monkeypatch
):
    """A band whose board cancelled the deletion after the job listed it is kept."""
    fanfare = FanfareFactory(name="Saved", deletion_requested_at=None)
    async_session.add(fanfare)
    await async_session.commit()

    async def listed_before_the_cancel(_session, _now):
        """The band, as listed a moment before its board cancelled the deletion."""
        return [fanfare]

    monkeypatch.setattr(
        "fanfaron.services.deletion.due_fanfares", listed_before_the_cancel
    )

    assert await purge_due_fanfares(async_session) == []
    assert await async_session.get(Fanfare, fanfare.id) is not None


def test_deletion_due_at_is_the_request_plus_the_grace_period():
    """The date shown to the band is the one the job acts on."""
    requested = datetime(2027, 3, 1, 12, 0, tzinfo=UTC)
    fanfare = FanfareFactory(deletion_requested_at=requested)

    assert deletion_due_at(fanfare) == requested + timedelta(
        days=settings.fanfare_deletion_grace_days
    )
    assert deletion_due_at(FanfareFactory(deletion_requested_at=None)) is None


async def test_purge_fanfare_deletes_its_export_archives(
    async_session, private_storage_dir
):
    """An archive still kept goes with its band."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    key = private_files.sync.save(b"zip", "band-exports/x/archive.zip")
    async_session.add(BandExport(fanfare_id=fanfare.id, filename=key))
    async_session.add(BandExport(fanfare_id=fanfare.id))
    await async_session.commit()

    await purge_fanfare(async_session, fanfare)

    assert not (private_storage_dir / key).exists()
    assert (await async_session.execute(select(BandExport))).first() is None
