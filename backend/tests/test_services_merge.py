from datetime import UTC, datetime, timedelta

import pytest
from sqlmodel import select

from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    BandExport,
    Diet,
    EventGroup,
    EventGroupOrganizer,
    EventOrganizer,
    Expense,
    ExpenseStatus,
    GarmentCut,
    GarmentSize,
    InvitationKind,
    InvitationLink,
    InvitationOutcome,
    Mandate,
    MandateMethod,
    Musician,
    MusicianRole,
    NotificationPreference,
    Payment,
    PaymentKind,
    PaymentMethod,
    PieceArranger,
    Rhythm,
    Subscription,
    TermsAcceptance,
    User,
)
from fanfaron.services.merge import merge_users
from fanfaron.services.session import create_session, get_session_user_id
from tests.factories import (
    AnnouncementFactory,
    AnnouncementReadReceiptFactory,
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    NotificationPreferenceFactory,
    PieceArrangerFactory,
    PieceFactory,
    UserFactory,
)
from tests.helpers import person_columns

# What merging two accounts does with each column that points at the absorbed
# user, or at their musician in a band both accounts play in. In another band
# the musician itself moves to the kept account, with all it holds.
MERGING = {
    "musician.user_id": "handed over: merged with the kept one in a shared band",
    "fanfare.demo_owner_id": "handed over, or deleted if the kept account has one",
    "invitation.user_id": "handed over: the running one wins in a shared band",
    "invitation.invited_by_id": "handed over",
    "invitationlink.created_by": "handed over",
    "activity.actor_id": "handed over",
    "activity.visible_to_user_id": "handed over",
    "band_export.requested_by_user_id": "handed over",
    "subscription.payer_user_id": "handed over",
    "mandate.signed_by_user_id": "handed over",
    "terms_acceptance.user_id": "handed over",
    "payment.initiated_by_user_id": "handed over",
    "subscription_amount.set_by_user_id": "handed over",
    "attendance.musician_id": "handed over: the kept musician's answer wins",
    "event_organizer.musician_id": "handed over",
    "event_group_organizer.musician_id": "handed over",
    "piece_arranger.musician_id": "handed over",
    "announcement_read_receipt.musician_id": "handed over",
    "announcement.author_id": "handed over",
    "expense.musician_id": "handed over",
    "activity.musician_id": "handed over",
    "invitation.musician_id": "handed over",
    "pushsubscription.user_id": (
        "dropped: the absorbed account is signed out, and its devices register"
        " again for the kept account at the next sign-in"
    ),
    "client_version.user_id": "dropped: deleted with the absorbed account",
    "attendance_notice.musician_id": (
        "dropped: the check that sends it looks for the absorbed musician"
    ),
    "notificationpreference.musician_id": (
        "handed over when the kept musician has none"
    ),
}


def test_merge_handles_every_link_to_a_person():
    """A new column that points at a user or a musician fails here until the
    merge hands it over, or says why it is dropped."""
    assert MERGING.keys() == person_columns()
    for column, what in MERGING.items():
        assert what.startswith(("handed over", "dropped: ")), column


async def test_merge_basic_different_fanfares(async_session, fake_redis):
    """Musicians from different fanfares are reassigned to initiator."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare_a = FanfareFactory(name="Band A")
    fanfare_b = FanfareFactory(name="Band B")
    async_session.add_all([initiator, absorbed, fanfare_a, fanfare_b])
    await async_session.commit()

    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare_a.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare_b.id)
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    # Absorbed user is deleted
    result = await async_session.execute(select(User).where(User.id == absorbed.id))
    assert result.scalar_one_or_none() is None

    # Initiator has musicians in both fanfares
    result = await async_session.execute(
        select(Musician).where(Musician.user_id == initiator.id)
    )
    musicians = result.scalars().all()
    fanfare_ids = {m.fanfare_id for m in musicians}
    assert fanfare_ids == {fanfare_a.id, fanfare_b.id}


async def test_merge_name_initiator_priority(async_session, fake_redis):
    """Initiator's name is kept when both have one."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert initiator.name == "Alice"


async def test_merge_name_from_absorbed(async_session, fake_redis):
    """Absorbed user's name is used when initiator has none."""
    initiator = UserFactory(name="", email="noname@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert initiator.name == "Bob"


async def test_merge_avatar_initiator_priority(async_session, fake_redis):
    """Initiator's avatar is kept when both have one."""
    initiator = UserFactory(
        name="Alice", email="alice@example.com", phone=None, avatar="alice.jpg"
    )
    absorbed = UserFactory(
        name="Bob", email=None, phone="+33600000001", avatar="bob.jpg"
    )
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert initiator.avatar == "alice.jpg"


async def test_merge_avatar_from_absorbed(async_session, fake_redis):
    """Absorbed user's avatar is used when initiator has none."""
    initiator = UserFactory(
        name="Alice", email="alice@example.com", phone=None, avatar=None
    )
    absorbed = UserFactory(
        name="Bob", email=None, phone="+33600000001", avatar="bob.jpg"
    )
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert initiator.avatar == "bob.jpg"


async def test_merge_keeps_each_logistics_answer_that_exists(async_session, fake_redis):
    """One body, one diet and one language across both accounts: an answer given on either
    side survives the merge, and the initiator's own answer wins a tie."""
    initiator = UserFactory(
        name="Alice",
        email="alice@example.com",
        phone=None,
        garment_size=GarmentSize.S,
    )
    absorbed = UserFactory(
        name="Bob",
        email=None,
        phone="+33600000001",
        garment_cut=GarmentCut.UNISEX,
        garment_size=GarmentSize.XXL,
        diet=Diet.VEGAN,
        locale="en",
    )
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert initiator.garment_size == GarmentSize.S
    assert initiator.garment_cut == GarmentCut.UNISEX
    assert initiator.diet == Diet.VEGAN
    assert initiator.locale == "en"


@pytest.mark.parametrize("right", ["can_create_bands", "can_bulk_invite"])
async def test_merge_keeps_operator_rights_from_either_account(
    async_session, fake_redis, right
):
    """A right ticked on the absorbed account survives the merge."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(
        name="Bob", email=None, phone="+33600000001", **{right: True}
    )
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()
    await async_session.refresh(initiator)

    assert getattr(initiator, right) is True


async def test_merge_same_fanfare_consolidation(async_session, fake_redis):
    """Same fanfare: musicians are consolidated with the best role."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()

    m_init = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=initiator.id,
        fanfare_id=fanfare.id,
    )
    m_abs = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=absorbed.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    result = await async_session.execute(
        select(Musician).where(Musician.user_id == initiator.id)
    )
    musicians = result.scalars().all()
    assert len(musicians) == 1

    m = musicians[0]
    assert m.role == MusicianRole.BOARD
    assert m.is_board is True


async def _shared_band_settings(async_session, fake_redis, *, kept_has_settings):
    """Merge two accounts that play in one band, the absorbed musician having
    turned the expense notifications off. Returns the kept musician's settings."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.flush()
    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    async_session.add_all([m_init, m_abs])
    await async_session.flush()
    async_session.add(
        NotificationPreferenceFactory(musician_id=m_abs.id, expenses=False)
    )
    if kept_has_settings:
        async_session.add(
            NotificationPreferenceFactory(musician_id=m_init.id, announcements=False)
        )
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    return (await async_session.execute(select(NotificationPreference))).scalars().all()


async def test_merge_keeps_a_notification_turned_off_on_the_absorbed_account(
    async_session, fake_redis
):
    """In a shared band, a kept musician who never changed their settings takes
    the absorbed musician's, so a notification turned off stays off."""
    [settings] = await _shared_band_settings(
        async_session, fake_redis, kept_has_settings=False
    )

    musician = await async_session.get(Musician, settings.musician_id)
    assert (await async_session.get(User, musician.user_id)).name == "Alice"
    assert settings.expenses is False
    assert settings.announcements is True


async def test_merge_keeps_the_kept_musician_notification_settings(
    async_session, fake_redis
):
    """In a shared band, the kept musician's own settings win over the absorbed
    musician's."""
    [settings] = await _shared_band_settings(
        async_session, fake_redis, kept_has_settings=True
    )

    assert settings.announcements is False
    assert settings.expenses is True


async def test_merge_hands_over_the_invitations(async_session, fake_redis):
    """The absorbed account's invitations follow the person. One waits per band,
    the kept account's; one into a band the person is in no longer applies."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    inviter = UserFactory()
    both, joined, only_absorbed = FanfareFactory(), FanfareFactory(), FanfareFactory()
    async_session.add_all([initiator, absorbed, inviter, both, joined, only_absorbed])
    await async_session.commit()
    kept = InvitationFactory(user_id=initiator.id, fanfare_id=both.id)
    duplicate = InvitationFactory(user_id=absorbed.id, fanfare_id=both.id)
    moot = InvitationFactory(user_id=absorbed.id, fanfare_id=joined.id)
    moved = InvitationFactory(
        user_id=absorbed.id, fanfare_id=only_absorbed.id, invited_by_id=inviter.id
    )
    async_session.add_all(
        [
            kept,
            duplicate,
            moot,
            moved,
            MusicianFactory(user_id=initiator.id, fanfare_id=joined.id),
        ]
    )
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    for invitation in (kept, duplicate, moot, moved):
        await async_session.refresh(invitation)
        assert invitation.user_id == initiator.id

    assert kept.is_pending
    assert duplicate.outcome == InvitationOutcome.WITHDRAWN
    assert moot.outcome == InvitationOutcome.WITHDRAWN
    assert moved.is_pending
    assert moved.invited_by_id == inviter.id


async def test_merge_keeps_the_invitation_onto_the_board(async_session, fake_redis):
    """An invitation onto the board stays while the person is a plain member.
    It goes when they already sit on that board."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000002")
    plain, seated = FanfareFactory(), FanfareFactory()
    async_session.add_all([initiator, absorbed, plain, seated])
    await async_session.commit()
    in_plain = MusicianFactory(user_id=absorbed.id, fanfare_id=plain.id)
    in_seated = MusicianFactory(user_id=absorbed.id, fanfare_id=seated.id)
    async_session.add_all(
        [
            in_plain,
            in_seated,
            MusicianFactory(
                user_id=initiator.id, fanfare_id=seated.id, role=MusicianRole.BOARD
            ),
        ]
    )
    await async_session.commit()
    kept, moot = (
        InvitationFactory(
            kind=InvitationKind.BOARD,
            user_id=absorbed.id,
            fanfare_id=band.id,
            musician_id=musician.id,
            role=MusicianRole.BOARD,
        )
        for band, musician in ((plain, in_plain), (seated, in_seated))
    )
    async_session.add_all([kept, moot])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    await async_session.refresh(kept)
    await async_session.refresh(moot)
    assert kept.is_pending
    assert kept.user_id == initiator.id
    assert moot.outcome == InvitationOutcome.WITHDRAWN


async def test_merge_keeps_the_running_invitation_over_a_lapsed_one(
    async_session, fake_redis
):
    """The kept account's invitation goes first, unless it lapsed."""
    initiator = UserFactory(email="alice@example.com", phone=None)
    absorbed = UserFactory(email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    lapsed = InvitationFactory(
        user_id=initiator.id,
        fanfare_id=fanfare.id,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    running = InvitationFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    async_session.add_all([lapsed, running])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    await async_session.refresh(lapsed)
    await async_session.refresh(running)
    assert lapsed.outcome == InvitationOutcome.EXPIRED
    assert running.is_pending
    assert running.user_id == initiator.id


async def test_merge_hands_over_the_invitations_an_account_sent(
    async_session, fake_redis
):
    """Invitations sent by the merged account now show the kept one as sender."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    invitee = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, invitee, fanfare])
    await async_session.commit()
    sent = InvitationFactory(
        user_id=invitee.id, fanfare_id=fanfare.id, invited_by_id=absorbed.id
    )
    async_session.add(sent)
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    await async_session.refresh(sent)
    assert sent.invited_by_id == initiator.id


async def test_merge_keeps_the_invitation_of_a_former_member(async_session, fake_redis):
    """The invitation points at the membership kept, not at the one merged away."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    now = datetime.now(UTC)
    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id, left_at=now)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id, left_at=now)
    async_session.add_all([m_init, m_abs])
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=absorbed.id, fanfare_id=fanfare.id, musician_id=m_abs.id
    )
    async_session.add(invitation)
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    await async_session.refresh(invitation)
    assert invitation.musician_id == m_init.id
    assert invitation.user_id == initiator.id
    assert invitation.is_pending


async def test_merge_same_fanfare_keeps_initiator_instrument(async_session, fake_redis):
    """Initiator's primary instrument is kept on consolidation."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()

    trumpet = InstrumentFactory(kind="TRUMPET", fanfare_id=fanfare.id)
    trombone = InstrumentFactory(kind="TROMBONE", fanfare_id=fanfare.id)
    async_session.add_all([trumpet, trombone])
    await async_session.commit()

    m_init = MusicianFactory(
        user_id=initiator.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trumpet.id,
    )
    m_abs = MusicianFactory(
        user_id=absorbed.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trombone.id,
    )
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    result = await async_session.execute(
        select(Musician).where(Musician.user_id == initiator.id)
    )
    m = result.scalars().one()
    assert m.primary_instrument_id == trumpet.id


async def test_merge_attendances_migration_and_dedup(async_session, fake_redis):
    """Attendances are migrated; duplicates on same event keep initiator's."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()

    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    event_shared = EventFactory(fanfare_id=fanfare.id, name="Shared Event")
    event_bob_only = EventFactory(fanfare_id=fanfare.id, name="Bob Only Event")
    async_session.add_all([event_shared, event_bob_only])
    await async_session.commit()

    att_alice = AttendanceFactory(event_id=event_shared.id, musician_id=m_init.id)
    att_bob_shared = AttendanceFactory(event_id=event_shared.id, musician_id=m_abs.id)
    att_bob_only = AttendanceFactory(event_id=event_bob_only.id, musician_id=m_abs.id)
    async_session.add_all([att_alice, att_bob_shared, att_bob_only])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    result = await async_session.execute(
        select(Attendance).where(Attendance.musician_id == m_init.id)
    )
    attendances = result.scalars().all()
    event_ids = {a.event_id for a in attendances}
    assert event_ids == {event_shared.id, event_bob_only.id}

    # The shared event attendance is Alice's original
    shared_att = [a for a in attendances if a.event_id == event_shared.id][0]
    assert shared_att.id == att_alice.id


async def test_merge_announcements_migrated(async_session, fake_redis):
    """Announcements from absorbed musician are migrated to initiator's musician."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()

    m_init = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=initiator.id,
        fanfare_id=fanfare.id,
    )
    m_abs = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=absorbed.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    ann = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=m_abs.id, title="Bob's Post"
    )
    async_session.add(ann)
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    result = await async_session.execute(
        select(Announcement).where(Announcement.id == ann.id)
    )
    updated_ann = result.scalars().one()
    assert updated_ann.author_id == m_init.id


async def test_merge_event_organizers_migration_and_dedup(async_session, fake_redis):
    """Event organizers are migrated; duplicates on same event are removed."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()

    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    async_session.add_all([m_init, m_abs])
    await async_session.commit()

    event_shared = EventFactory(fanfare_id=fanfare.id, name="Concert")
    event_bob_only = EventFactory(fanfare_id=fanfare.id, name="Rehearsal")
    async_session.add_all([event_shared, event_bob_only])
    await async_session.commit()

    ec_alice = EventOrganizerFactory(event_id=event_shared.id, musician_id=m_init.id)
    ec_bob_shared = EventOrganizerFactory(
        event_id=event_shared.id, musician_id=m_abs.id
    )
    ec_bob_only = EventOrganizerFactory(
        event_id=event_bob_only.id, musician_id=m_abs.id
    )
    async_session.add_all([ec_alice, ec_bob_shared, ec_bob_only])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.musician_id == m_init.id)
    )
    organizers = result.scalars().all()
    event_ids = {ec.event_id for ec in organizers}
    assert event_ids == {event_shared.id, event_bob_only.id}


async def test_merge_keeps_the_groups_the_absorbed_musician_organizes(
    async_session, fake_redis
):
    """The kept musician organizes every group either of the two organized."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    shared = EventGroup(fanfare_id=fanfare.id, name="Carnival")
    bob_only = EventGroup(fanfare_id=fanfare.id, name="Tour")
    async_session.add_all([m_init, m_abs, shared, bob_only])
    await async_session.commit()
    async_session.add_all(
        [
            EventGroupOrganizer(group_id=shared.id, musician_id=m_init.id),
            EventGroupOrganizer(group_id=shared.id, musician_id=m_abs.id),
            EventGroupOrganizer(group_id=bob_only.id, musician_id=m_abs.id),
        ]
    )
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    rows = (
        (
            await async_session.execute(
                select(EventGroupOrganizer).where(
                    EventGroupOrganizer.musician_id == m_init.id
                )
            )
        )
        .scalars()
        .all()
    )
    assert sorted(row.group_id for row in rows) == sorted([shared.id, bob_only.id])


async def test_merge_invalidates_absorbed_sessions(async_session, fake_redis):
    """Absorbed user's sessions are invalidated after merge."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    async_session.add_all([initiator, absorbed])
    await async_session.commit()

    # Create sessions for absorbed user
    sid1 = await create_session(fake_redis, absorbed.id)
    sid2 = await create_session(fake_redis, absorbed.id)

    # Verify sessions exist
    assert await get_session_user_id(fake_redis, sid1) == absorbed.id
    assert await get_session_user_id(fake_redis, sid2) == absorbed.id

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    # Sessions should be invalidated
    assert await get_session_user_id(fake_redis, sid1) is None
    assert await get_session_user_id(fake_redis, sid2) is None


async def _same_band(async_session):
    """Two accounts of one person, each a member of the same band."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    m_init = MusicianFactory(user_id=initiator.id, fanfare_id=fanfare.id)
    m_abs = MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id)
    async_session.add_all([m_init, m_abs])
    await async_session.commit()
    return initiator, absorbed, fanfare, m_init, m_abs


async def test_merge_keeps_the_claims(async_session, fake_redis):
    """The claims of the absorbed musician go to the one kept, settled or
    not: the band still owes them, or has paid them."""
    initiator, absorbed, fanfare, m_init, m_abs = await _same_band(async_session)
    pending = ExpenseFactory(fanfare_id=fanfare.id, event_id=None, musician_id=m_abs.id)
    settled = ExpenseFactory(
        fanfare_id=fanfare.id,
        event_id=None,
        musician_id=m_abs.id,
        status=ExpenseStatus.REIMBURSED,
        reimbursed_amount=500,
    )
    async_session.add_all([pending, settled])
    await async_session.commit()
    ids = {pending.id, settled.id}

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    claims = (
        (await async_session.execute(select(Expense).where(Expense.id.in_(ids))))
        .scalars()
        .all()
    )
    assert {c.musician_id for c in claims} == {m_init.id}
    assert len(claims) == 2


async def test_merge_keeps_the_arranger_credits(async_session, fake_redis):
    """A credit moves to the musician kept, once per piece."""
    initiator, absorbed, fanfare, m_init, m_abs = await _same_band(async_session)
    both = PieceFactory(fanfare_id=fanfare.id, title="Both")
    own = PieceFactory(fanfare_id=fanfare.id, title="Own")
    async_session.add_all([both, own])
    await async_session.commit()
    async_session.add_all(
        [
            PieceArrangerFactory(piece_id=both.id, musician_id=m_init.id),
            PieceArrangerFactory(piece_id=both.id, musician_id=m_abs.id),
            PieceArrangerFactory(piece_id=own.id, musician_id=m_abs.id),
        ]
    )
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    credits = (await async_session.execute(select(PieceArranger))).scalars().all()
    assert sorted((c.piece_id, c.musician_id) for c in credits) == sorted(
        [(both.id, m_init.id), (own.id, m_init.id)]
    )


async def test_merge_keeps_what_was_read(async_session, fake_redis):
    """An announcement read on either account stays read, once."""
    initiator, absorbed, fanfare, m_init, m_abs = await _same_band(async_session)
    both = AnnouncementFactory(fanfare_id=fanfare.id, author_id=m_init.id)
    own = AnnouncementFactory(fanfare_id=fanfare.id, author_id=m_init.id)
    async_session.add_all([both, own])
    await async_session.commit()
    async_session.add_all(
        [
            AnnouncementReadReceiptFactory(
                announcement_id=both.id, musician_id=m_init.id
            ),
            AnnouncementReadReceiptFactory(
                announcement_id=both.id, musician_id=m_abs.id
            ),
            AnnouncementReadReceiptFactory(
                announcement_id=own.id, musician_id=m_abs.id
            ),
        ]
    )
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    receipts = (
        (await async_session.execute(select(AnnouncementReadReceipt))).scalars().all()
    )
    assert sorted((r.announcement_id, r.musician_id) for r in receipts) == sorted(
        [(both.id, m_init.id), (own.id, m_init.id)]
    )


async def test_merge_keeps_the_activity_of_the_musician(async_session, fake_redis):
    """What the feed says of the absorbed musician is kept, of the one kept,
    once per kind: one person does not join a band twice."""
    initiator, absorbed, fanfare, m_init, m_abs = await _same_band(async_session)
    rows = [
        Activity(
            fanfare_id=fanfare.id,
            type=activity_type,
            musician_id=musician_id,
            payload={},
        )
        for activity_type, musician_id in (
            (ActivityType.MEMBER_JOINED, m_init.id),
            (ActivityType.MEMBER_JOINED, m_abs.id),
            (ActivityType.MEMBER_LEFT, m_abs.id),
        )
    ]
    async_session.add_all(rows)
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    kept = (
        (
            await async_session.execute(
                select(Activity).where(Activity.fanfare_id == fanfare.id)
            )
        )
        .scalars()
        .all()
    )
    assert sorted((a.type, a.musician_id) for a in kept) == sorted(
        [
            (ActivityType.MEMBER_JOINED, m_init.id),
            (ActivityType.MEMBER_LEFT, m_init.id),
        ]
    )


async def test_merge_keeps_what_the_absorbed_user_did_and_was_shown(
    async_session, fake_redis
):
    """In any merge, the activity the absorbed user did or alone could read,
    and the invitation links they created, go to the account kept."""
    initiator = UserFactory(name="Alice", email="alice@example.com", phone=None)
    absorbed = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=absorbed.id, fanfare_id=fanfare.id))
    published = Activity(
        fanfare_id=fanfare.id,
        type=ActivityType.ANNOUNCEMENT_PUBLISHED,
        actor_id=absorbed.id,
        payload={},
    )
    settled = Activity(
        fanfare_id=fanfare.id,
        type=ActivityType.EXPENSE_REIMBURSED,
        payload={},
        visibility=ActivityVisibility.USER,
        visible_to_user_id=absorbed.id,
    )
    link = InvitationLink(
        fanfare_id=fanfare.id,
        token="shared-outside",
        created_by=absorbed.id,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add_all([published, settled, link])
    await async_session.commit()
    published_id, settled_id, link_id = published.id, settled.id, link.id
    initiator_id = initiator.id

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    async_session.expire_all()
    activities = {
        a.id: a
        for a in (
            await async_session.execute(
                select(Activity).where(Activity.id.in_({published_id, settled_id}))
            )
        )
        .scalars()
        .all()
    }
    assert activities[published_id].actor_id == initiator_id
    assert activities[settled_id].visible_to_user_id == initiator_id
    kept_link = (
        await async_session.execute(
            select(InvitationLink).where(InvitationLink.id == link_id)
        )
    ).scalar_one()
    assert kept_link.created_by == initiator_id


async def test_merge_hands_over_what_the_absorbed_account_pays(
    async_session, fake_redis
):
    """The account kept can cancel the subscription, and the proof of what the
    other one signed names it."""
    initiator = UserFactory()
    absorbed = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    terms = TermsAcceptance(
        fanfare_id=fanfare.id, user_id=absorbed.id, terms_version="2026-12-03", ip="x"
    )
    mandate = Mandate(
        fanfare_id=fanfare.id,
        mollie_mandate_id="mdt_1",
        mollie_customer_id="cst_1",
        method=MandateMethod.CARD,
        signed_by_user_id=absorbed.id,
        signed_at=datetime.now(UTC),
        ip="x",
    )
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=1,
        next_due_on=datetime.now(UTC).date(),
        payer_user_id=absorbed.id,
    )
    payment = Payment(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        kind=PaymentKind.VERIFICATION,
        method=PaymentMethod.CARD,
        amount_cents=0,
        initiated_by_user_id=absorbed.id,
    )
    async_session.add_all([terms, mandate, subscription, payment])
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    for row in (terms, mandate, subscription, payment):
        await async_session.refresh(row)

    assert terms.user_id == initiator.id
    assert mandate.signed_by_user_id == initiator.id
    assert subscription.payer_user_id == initiator.id
    assert payment.initiated_by_user_id == initiator.id


async def test_merge_hands_over_the_exports_asked_for(async_session, fake_redis):
    """The account kept is told of an export the other one asked for."""
    initiator = UserFactory()
    absorbed = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([initiator, absorbed, fanfare])
    await async_session.commit()
    export = BandExport(fanfare_id=fanfare.id, requested_by_user_id=absorbed.id)
    async_session.add(export)
    await async_session.commit()

    await merge_users(async_session, fake_redis, initiator, absorbed)
    await async_session.commit()

    await async_session.refresh(export)
    assert export.requested_by_user_id == initiator.id


async def test_the_absorbed_avatar_goes_after_the_commit(
    async_session, fake_redis, storage_dir
):
    """The avatar of the account merged away is left for the caller to delete
    once the merge is saved."""
    initiator = UserFactory(email="alice@example.com", phone=None, avatar="alice.jpg")
    absorbed = UserFactory(email=None, phone="+33600000001", avatar="bob.jpg")
    async_session.add_all([initiator, absorbed])
    await async_session.commit()
    (storage_dir / "bob.jpg").write_bytes(b"img")

    dropped = await merge_users(async_session, fake_redis, initiator, absorbed)

    assert (storage_dir / "bob.jpg").exists()
    await async_session.commit()
    await dropped.delete()
    assert not (storage_dir / "bob.jpg").exists()
