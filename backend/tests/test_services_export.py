from datetime import UTC, date, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.models import (
    Activity,
    ActivityType,
    AnnouncementAttachment,
    AttendanceStatus,
    BandExport,
    BandExportStatus,
    Diet,
    EventGroup,
    EventGroupOrganizer,
    ExpenseStatus,
    GarmentCut,
    GarmentSize,
    InvitationLink,
    InvitationOutcome,
    Mandate,
    MandateMethod,
    MusicianRole,
    Payment,
    PaymentKind,
    PaymentMethod,
    PaymentStatus,
    Rhythm,
    Subscription,
    SubscriptionAmount,
    TermsAcceptance,
)
from fanfaron.services.export import EXPORT_VERSION, build_export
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
    PieceArrangerFactory,
    PieceFactory,
    PushSubscriptionFactory,
    UserFactory,
)
from tests.helpers import person_columns

# Where the personal export puts the rows of each column that points at a user
# or a musician. A path is a key of the export, and "bands" is each band in it.
EXPORTED = {
    "musician.user_id": "bands.membership",
    "notificationpreference.musician_id": "bands.notification_preferences",
    "attendance.musician_id": "bands.attendances",
    "event_organizer.musician_id": "bands.organized_events",
    "event_group_organizer.musician_id": "bands.organized_groups",
    "expense.musician_id": "bands.expenses",
    "announcement.author_id": "bands.announcements",
    "announcement_read_receipt.musician_id": "bands.announcements_read",
    "piece_arranger.musician_id": "bands.sheet_music_arranged",
    "invitationlink.created_by": "bands.invitations_created",
    "activity.actor_id": "bands.activity",
    "invitation.user_id": "invitations_received",
    "pushsubscription.user_id": "account.devices",
    "client_version.user_id": "account.app_versions",
    "terms_acceptance.user_id": "billing.terms_accepted",
    "mandate.signed_by_user_id": "billing.mandates_signed",
    "payment.initiated_by_user_id": "billing.payments_made",
    "subscription.payer_user_id": "billing.subscriptions_paid",
    "subscription_amount.set_by_user_id": "billing.subscription_amounts_set",
    "band_export.requested_by_user_id": "billing.band_exports_requested",
}
# The columns the export leaves out, and why.
NOT_EXPORTED = {
    "fanfare.demo_owner_id": "the demo band holds sample data, not the user's",
    "activity.musician_id": "what someone did about the membership",
    "activity.visible_to_user_id": "what someone else did, shown to the user",
    "invitation.musician_id": "the membership an invitation is about: in it",
    "invitation.invited_by_id": "invitations sent to other people",
    "attendance_notice.musician_id": "a notice waiting to be sent, then deleted",
}


async def _band_with_member(session: AsyncSession, user, **musician_kwargs):
    """Create a band and put the user in it, returning both."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.flush()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        **musician_kwargs,
    )
    session.add(musician)
    await session.flush()
    return fanfare, musician


async def test_export_covers_the_account_and_its_devices(async_session: AsyncSession):
    """The export holds the account details, its preferences and its devices."""
    user = UserFactory(
        name="Zoé Trompette",
        phone="+33600000001",
        garment_cut=GarmentCut.FITTED,
        garment_size=GarmentSize.M,
        diet=Diet.VEGETARIAN,
        locale="fr",
    )
    async_session.add(user)
    await async_session.flush()
    async_session.add(PushSubscriptionFactory(user_id=user.id))
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["export_version"] == EXPORT_VERSION
    assert result["application"] == "Fanfaron"
    assert result["notes"]
    assert result["account"]["name"] == "Zoé Trompette"
    assert result["account"]["email"] == user.email
    assert result["account"]["phone"] == "+33600000001"
    assert len(result["account"]["devices"]) == 1
    assert result["account"]["devices"][0]["transport"] == "FCM"
    assert result["account"]["garment_cut"] == "FITTED"
    assert result["account"]["garment_size"] == "M"
    assert result["account"]["diet"] == "VEGETARIAN"
    assert result["account"]["locale"] == "fr"


async def test_export_says_nothing_of_answers_never_given(async_session: AsyncSession):
    """The keys are always there, so a reader can tell "not said" from "the
    export does not cover it"."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["account"]["garment_cut"] is None
    assert result["account"]["garment_size"] is None
    assert result["account"]["diet"] is None
    assert result["account"]["locale"] is None


async def test_export_never_leaks_a_device_token(async_session: AsyncSession):
    """The export never shows the push token of a device."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    subscription = PushSubscriptionFactory(user_id=user.id)
    async_session.add(subscription)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert subscription.token not in str(result)


async def test_export_lists_the_membership_of_each_band(async_session: AsyncSession):
    """Each band lists the user's role, main instrument and phone sharing."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()

    fanfare, musician = await _band_with_member(async_session, user)
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.flush()
    musician.primary_instrument_id = instrument.id
    musician.role = MusicianRole.BOARD
    musician.share_phone = True
    async_session.add(musician)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert len(result["bands"]) == 1
    band = result["bands"][0]
    assert band["band"] == {"name": fanfare.name, "slug": fanfare.slug}
    assert band["membership"]["role"] == "BOARD"
    assert band["membership"]["primary_instrument"] == "TRUMPET"
    assert band["membership"]["shares_phone"] is True
    assert band["membership"]["left_at"] is None
    assert result["invitations_received"] == []


async def test_export_lists_the_invitations_received(async_session: AsyncSession):
    """Waiting or answered, each invitation says where it went and how it ended."""
    user = UserFactory(email="ana@example.com")
    fanfare = FanfareFactory(name="Brass")
    other = FanfareFactory(name="Wind")
    async_session.add_all([user, fanfare, other])
    await async_session.flush()
    answered_at = datetime.now(UTC)
    async_session.add_all(
        [
            InvitationFactory(
                user_id=user.id,
                fanfare_id=fanfare.id,
                role=MusicianRole.BOARD,
                identifier="ana@example.com",
            ),
            InvitationFactory(
                user_id=user.id,
                fanfare_id=other.id,
                resolved_at=answered_at,
                outcome=InvitationOutcome.DECLINED,
                created_at=answered_at - timedelta(days=1),
            ),
        ]
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    declined, waiting = result["invitations_received"]
    assert waiting["band"] == {"name": "Brass", "slug": fanfare.slug}
    assert waiting["kind"] == "BAND"
    assert waiting["role"] == "BOARD"
    assert waiting["sent_to"] == "ana@example.com"
    assert (waiting["answered_at"], waiting["outcome"]) == (None, None)
    assert declined["band"]["name"] == "Wind"
    assert declined["outcome"] == "DECLINED"
    assert declined["answered_at"] == answered_at.isoformat()
    assert result["bands"] == []


async def test_export_keeps_the_bands_the_user_has_left(async_session: AsyncSession):
    """A band the user has left stays in the export, with the date they left."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    left_at = datetime.now(UTC) - timedelta(days=30)
    await _band_with_member(async_session, user, left_at=left_at)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["bands"][0]["membership"]["left_at"] == left_at.isoformat()


async def test_export_reports_notification_preferences_when_stored(
    async_session: AsyncSession,
):
    """Notification preferences the user has set appear in full for the band."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    _, musician = await _band_with_member(async_session, user)
    async_session.add(
        NotificationPreferenceFactory(musician_id=musician.id, expenses=False)
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    preferences = result["bands"][0]["notification_preferences"]
    assert preferences == {
        "events": True,
        "announcements": True,
        "expenses": False,
        "management": True,
        "pieces": True,
    }


async def test_export_leaves_untouched_notification_preferences_empty(
    async_session: AsyncSession,
):
    """A band where the user never set notification preferences shows none."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    await _band_with_member(async_session, user)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["bands"][0]["notification_preferences"] is None


async def test_export_details_every_answer_to_an_event(async_session: AsyncSession):
    """Each answer shows its event, status, comment and the instrument played."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)

    start = datetime.now(UTC) + timedelta(days=7)
    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Bastille Day parade",
        start_date=start,
        location="Bordeaux",
        event_type="FESTIVAL",
    )
    async_session.add(event)
    await async_session.flush()
    alternate = InstrumentFactory(fanfare_id=fanfare.id, kind="SOUSAPHONE")
    async_session.add(alternate)
    await async_session.flush()
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=musician.id,
            status=AttendanceStatus.MAYBE,
            comment="Depends on my train",
            alternate_instrument_id=alternate.id,
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    answer = result["bands"][0]["attendances"][0]
    assert answer["event"]["name"] == "Bastille Day parade"
    assert answer["event"]["type"] == "FESTIVAL"
    assert answer["event"]["location"] == "Bordeaux"
    assert answer["event"]["start_date"] == start.isoformat()
    assert answer["answer"] == "MAYBE"
    assert answer["comment"] == "Depends on my train"
    assert answer["alternate_instrument"] == "SOUSAPHONE"


async def test_export_names_the_events_the_user_organizes(async_session: AsyncSession):
    """The export lists the events the user organizes."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)
    event = EventFactory(fanfare_id=fanfare.id, name="Winter concert")
    async_session.add(event)
    await async_session.flush()
    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["bands"][0]["organized_events"][0]["name"] == "Winter concert"


async def test_export_names_the_groups_the_user_organizes(async_session: AsyncSession):
    """The export lists the event groups the user organizes."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)
    group = EventGroup(fanfare_id=fanfare.id, name="Carnival")
    async_session.add(group)
    await async_session.flush()
    async_session.add(EventFactory(fanfare_id=fanfare.id, group_id=group.id))
    async_session.add(EventGroupOrganizer(group_id=group.id, musician_id=musician.id))
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["bands"][0]["organized_groups"] == [{"name": "Carnival"}]


async def test_export_details_expenses_and_names_their_receipts(
    async_session: AsyncSession,
):
    """An expense claim shows its amount, status, board note and receipt names."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.flush()
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        comment="Train ticket",
        amount=4250,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=0,
        board_note="Out of budget",
    )
    async_session.add(expense)
    await async_session.flush()
    async_session.add(
        ExpenseAttachmentFactory(expense_id=expense.id, original_name="ticket.pdf")
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    claim = result["bands"][0]["expenses"][0]
    assert claim["comment"] == "Train ticket"
    assert "description" not in claim
    assert claim["amount_cents"] == 4250
    assert claim["status"] == "REIMBURSED"
    assert claim["board_note"] == "Out of budget"
    assert "refusal_reason" not in claim
    assert claim["receipts"] == ["ticket.pdf"]


async def test_export_includes_announcements_written_and_read(
    async_session: AsyncSession,
):
    """The export holds the announcements the user wrote and those they read."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)

    written = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Rehearsal moved",
        content="We start at 8pm.",
    )
    read = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=musician.id, title="Costumes"
    )
    async_session.add_all([written, read])
    await async_session.flush()
    async_session.add(
        AnnouncementAttachment(
            announcement_id=written.id,
            filename="stored-plan.pdf",
            original_name="plan.pdf",
            content_type="application/pdf",
        )
    )
    async_session.add(
        AnnouncementReadReceiptFactory(announcement_id=read.id, musician_id=musician.id)
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    band = result["bands"][0]
    authored = next(
        item for item in band["announcements"] if item["title"] == "Rehearsal moved"
    )
    assert authored["content"] == "We start at 8pm."
    assert authored["attachments"] == ["plan.pdf"]
    assert band["announcements_read"][0]["title"] == "Costumes"
    assert band["announcements_read"][0]["read_at"]


async def test_export_lists_the_sheet_music_the_user_arranged(
    async_session: AsyncSession,
):
    """The export lists only the pieces the user arranged."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)
    async_session.add(
        PieceFactory(
            fanfare_id=fanfare.id,
            title="Petite fleur",
            composer="Sidney Bechet",
            arrangers=[PieceArrangerFactory(musician_id=musician.id)],
        )
    )
    # Credited to somebody else, so the export is shown to leave it out.
    async_session.add(
        PieceFactory(
            fanfare_id=fanfare.id,
            title="Caravan",
            arrangers=[PieceArrangerFactory(name="Serge Karamasov")],
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    arranged = result["bands"][0]["sheet_music_arranged"]
    assert [p["title"] for p in arranged] == ["Petite fleur"]
    assert arranged[0]["composer"] == "Sidney Bechet"


async def test_export_records_invitations_by_date_without_their_token(
    async_session: AsyncSession,
):
    """Invitation links the user created show their expiry date but not their token."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, _ = await _band_with_member(async_session, user)
    expires_at = datetime.now(UTC) + timedelta(days=7)
    async_session.add(
        InvitationLink(
            fanfare_id=fanfare.id,
            token="secret-invite-token",
            created_by=user.id,
            expires_at=expires_at,
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    invitation = result["bands"][0]["invitations_created"][0]
    assert invitation["expires_at"] == expires_at.isoformat()
    assert "secret-invite-token" not in str(result)


async def test_export_summarizes_the_users_own_activity(async_session: AsyncSession):
    """The user's feed entries show their type but not the band content in them."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, _ = await _band_with_member(async_session, user)
    async_session.add(
        Activity(
            fanfare_id=fanfare.id,
            actor_id=user.id,
            type=ActivityType.PIECE_ADDED,
            payload={"title": "Caravan"},
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    activity = result["bands"][0]["activity"]
    assert activity[0]["type"] == "PIECE_ADDED"
    # The payload is denormalized band context, not the user's own data.
    assert "Caravan" not in str(result)


async def test_export_holds_nothing_about_other_members(async_session: AsyncSession):
    """The export holds no answer, announcement, name or phone of other members."""
    other = UserFactory(name="Someone Else", phone="+33600000009")
    user = UserFactory()
    async_session.add_all([other, user])
    await async_session.flush()

    fanfare, musician = await _band_with_member(async_session, user)
    other_musician = MusicianFactory(user_id=other.id, fanfare_id=fanfare.id)
    async_session.add(other_musician)
    await async_session.flush()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.flush()
    async_session.add_all(
        [
            AttendanceFactory(event_id=event.id, musician_id=musician.id),
            AttendanceFactory(event_id=event.id, musician_id=other_musician.id),
            AnnouncementFactory(fanfare_id=fanfare.id, author_id=other_musician.id),
        ]
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    band = result["bands"][0]
    assert len(band["attendances"]) == 1
    assert band["announcements"] == []
    assert "Someone Else" not in str(result)
    assert "+33600000009" not in str(result)


async def test_export_of_a_user_without_a_band_stays_valid(
    async_session: AsyncSession,
):
    """A user with no band and no device gets an export with empty lists."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["bands"] == []
    assert result["account"]["devices"] == []


async def test_export_gives_the_day_of_a_claim_with_no_event(
    async_session: AsyncSession,
):
    """An expense claim with no event gives the day of the spending."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    fanfare, musician = await _band_with_member(async_session, user)
    async_session.add(
        ExpenseFactory(
            fanfare_id=fanfare.id, musician_id=musician.id, spent_on=date(2099, 3, 4)
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    claim = result["bands"][0]["expenses"][0]
    assert claim["event"] is None
    assert claim["spent_on"] == "2099-03-04"


async def test_every_link_to_a_person_is_exported_or_says_why(
    async_session: AsyncSession,
):
    """A new column that points at a user or a musician fails here until it is
    exported, or listed with the reason it is not."""
    assert not EXPORTED.keys() & NOT_EXPORTED.keys()
    assert EXPORTED.keys() | NOT_EXPORTED.keys() == person_columns()
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    await _band_with_member(async_session, user)

    data = await build_export(async_session, user)

    for path in EXPORTED.values():
        node = data
        for key in path.split("."):
            node = node[0] if isinstance(node, list) else node
            assert key in node, path
            node = node[key]


async def test_export_lists_the_billing_records_of_the_user(
    async_session: AsyncSession,
):
    """Terms accepted, mandates signed, payments, subscriptions, amounts and band
    exports of the user are in the export, without the Mollie ids."""
    user = UserFactory()
    other = UserFactory()
    async_session.add_all([user, other])
    await async_session.flush()
    fanfare, _ = await _band_with_member(async_session, user, role=MusicianRole.BOARD)
    signed = datetime(2027, 1, 4, 9, 30, tzinfo=UTC)
    async_session.add_all(
        [
            TermsAcceptance(
                fanfare_id=fanfare.id,
                user_id=user.id,
                terms_version="2026-12-03",
                immediate_start=True,
                ip="203.0.113.7",
            ),
            TermsAcceptance(
                fanfare_id=fanfare.id,
                user_id=other.id,
                terms_version="2026-12-03",
                ip="198.51.100.1",
            ),
            # The band was deleted since: the row stays, without its band.
            Mandate(
                mollie_mandate_id="mdt_old",
                mollie_customer_id="cst_old",
                method=MandateMethod.CARD,
                signed_by_user_id=user.id,
                signed_at=signed - timedelta(days=30),
                ip="203.0.113.7",
                card_last4="4242",
                card_expires_on=date(2029, 8, 31),
            ),
            Mandate(
                fanfare_id=fanfare.id,
                mollie_mandate_id="mdt_1",
                mollie_customer_id="cst_1",
                method=MandateMethod.DIRECT_DEBIT,
                signed_by_user_id=user.id,
                signed_at=signed,
                ip="203.0.113.7",
                reference="FNF-ABC123",
                holder_name="Bob Martin",
                iban_last4="1234",
                mandate_text_version="2026-12-03",
            ),
        ]
    )
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        rhythm=Rhythm.MONTHLY,
        amount_cents=1200,
        anchor_day=4,
        next_due_on=date(2027, 2, 4),
        payer_user_id=user.id,
    )
    async_session.add(subscription)
    await async_session.flush()
    async_session.add_all(
        [
            SubscriptionAmount(
                subscription_id=subscription.id,
                total_cents=1500,
                effective_on=date(2027, 2, 4),
                set_at=signed,
                set_by_user_id=user.id,
            ),
            Payment(
                fanfare_id=fanfare.id,
                subscription_id=subscription.id,
                band_name=fanfare.name,
                mollie_payment_id="tr_1",
                kind=PaymentKind.RECURRING,
                method=PaymentMethod.DIRECT_DEBIT,
                amount_cents=1200,
                period_start=date(2027, 1, 4),
                period_end=date(2027, 2, 3),
                status=PaymentStatus.PAID,
                paid_at=signed,
                initiated_by_user_id=user.id,
            ),
            BandExport(
                fanfare_id=fanfare.id,
                requested_by_user_id=user.id,
                status=BandExportStatus.READY,
            ),
        ]
    )
    await async_session.commit()

    billing = (await build_export(async_session, user))["billing"]

    [terms] = billing["terms_accepted"]
    assert terms.pop("accepted_at")
    assert terms == {
        "band": fanfare.name,
        "terms_version": "2026-12-03",
        "immediate_start": True,
        "ip": "203.0.113.7",
    }
    card, debit = billing["mandates_signed"]
    assert card["band"] is None
    assert card["card_last4"] == "4242"
    assert card["card_expires_on"] == "2029-08-31"
    assert debit == {
        "band": fanfare.name,
        "method": "direct_debit",
        "status": "valid",
        "reference": "FNF-ABC123",
        "iban_last4": "1234",
        "card_last4": None,
        "card_expires_on": None,
        "mandate_text_version": "2026-12-03",
        "ip": "203.0.113.7",
        "signed_at": signed.isoformat(),
        "revoked_at": None,
    }
    [payment] = billing["payments_made"]
    assert payment["band"] == fanfare.name
    assert payment["status"] == "paid"
    assert payment["amount_cents"] == 1200
    assert payment["period_start"] == "2027-01-04"
    assert payment["paid_at"] == signed.isoformat()
    [paid] = billing["subscriptions_paid"]
    assert paid["band"] == fanfare.name
    assert paid["rhythm"] == "monthly"
    assert paid["next_due_on"] == "2027-02-04"
    assert billing["subscription_amounts_set"] == [
        {
            "band": fanfare.name,
            "total_cents": 1500,
            "effective_on": "2027-02-04",
            "set_at": signed.isoformat(),
        }
    ]
    [band_export] = billing["band_exports_requested"]
    assert band_export["band"] == fanfare.name
    assert band_export["status"] == "ready"
    assert "mdt_1" not in str(billing)
    assert "cst_1" not in str(billing)
    assert "tr_1" not in str(billing)
    assert "Bob Martin" not in str(billing)
