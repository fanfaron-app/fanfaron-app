from datetime import UTC, datetime
from uuid import uuid7

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.models import (
    AttendanceStatus,
    EventType,
    InvitationLink,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
    generate_slug,
)
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    OTPCodeFactory,
    PartFactory,
    PieceArrangerFactory,
    PieceAttachmentFactory,
    PieceFactory,
    PupitreFactory,
    UserFactory,
)

# --- Generators ---


def test_generate_slug_format():
    """A slug is the band name in lowercase kebab case, followed by a random suffix."""
    slug = generate_slug("Ma Super Fanfare")
    assert slug.startswith("ma-super-fanfare-")
    assert len(slug) > len("ma-super-fanfare-")


def test_generate_slug_removes_accents():
    """A slug drops the accents and joins the lowercase words with hyphens."""
    slug = generate_slug("Café Crème")
    assert "cafe-creme-" in slug


def test_generate_slug_unique():
    """Slugs for the same name differ from one another."""
    slugs = [generate_slug("Test") for _ in range(100)]
    assert len(set(slugs)) == 100


# --- User ---


@pytest.mark.asyncio
async def test_create_user(async_session: AsyncSession):
    """A user can be saved with a name and an e-mail."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await async_session.refresh(user)

    assert user.id is not None
    assert user.name.startswith("User")
    assert user.email is not None


@pytest.mark.parametrize(
    ("name", "email", "phone", "text"),
    [
        ("John Doe", "john@example.com", None, "John Doe · john@example.com"),
        ("", None, "+33612345678", "+33612345678"),
        ("John Doe", None, None, "John Doe"),
    ],
)
def test_user_str(name, email, phone, text):
    """The name and a contact: a name can be empty or shared."""
    assert str(User(name=name, email=email, phone=phone)) == text


def test_user_str_without_name_nor_contact():
    """The id, when nothing else tells the account apart."""
    user = User(name="")
    assert str(user) == str(user.id)


# --- Fanfare ---


@pytest.mark.asyncio
async def test_create_fanfare(async_session: AsyncSession):
    """A band can be saved with a name and a slug."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    await async_session.refresh(fanfare)

    assert fanfare.id is not None
    assert fanfare.name.startswith("Fanfare")
    assert fanfare.slug is not None


def test_fanfare_str():
    """A band shows as its name."""
    fanfare = FanfareFactory(name="Les Joyeux Lurons")
    assert str(fanfare) == "Les Joyeux Lurons"


# --- Instrument ---


@pytest.mark.asyncio
async def test_create_instrument(async_session: AsyncSession):
    """An instrument can be saved in a band."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id)
    async_session.add(instrument)
    await async_session.commit()
    await async_session.refresh(instrument)

    assert instrument.id is not None
    assert instrument.fanfare_id == fanfare.id


def test_instrument_str():
    """An instrument shows as the label of its kind."""
    # TROMBONE's label is identical in en/fr, so the localized __str__ is
    # deterministic regardless of the system locale.
    instrument = InstrumentFactory(kind="TROMBONE")
    assert str(instrument) == "Trombone"


def test_piece_str():
    """A piece shows as its title."""
    piece = PieceFactory(title="Caravan")
    assert str(piece) == "Caravan"


def test_piece_arranger_str_uses_the_written_name():
    """An arranger with a written name shows as that name."""
    arranger = PieceArrangerFactory(name="Serge Karamasov")
    assert str(arranger) == "Serge Karamasov"


def test_piece_arranger_str_falls_back_to_the_member():
    """An arranger without a written name shows as the musician's id."""
    musician = MusicianFactory()
    arranger = PieceArrangerFactory(musician_id=musician.id)
    assert str(arranger) == str(musician.id)


def test_part_str():
    """A part shows as the name of its uploaded file."""
    part = PartFactory(original_name="Caravan - Trumpet.pdf")
    assert str(part) == "Caravan - Trumpet.pdf"


def test_piece_attachment_str():
    """A piece attachment shows as the name of its uploaded file."""
    attachment = PieceAttachmentFactory(original_name="Caravan - Conductor.mscz")
    assert str(attachment) == "Caravan - Conductor.mscz"


# --- Musician ---


@pytest.mark.asyncio
async def test_create_musician(async_session: AsyncSession):
    """A musician saved as a plain member is not on the board."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()
    await async_session.refresh(musician)

    assert musician.id is not None
    assert musician.user_id == user.id
    assert musician.fanfare_id == fanfare.id
    assert musician.role == MusicianRole.MEMBER
    assert musician.is_board is False


@pytest.mark.asyncio
async def test_musician_with_instrument(async_session: AsyncSession):
    """A musician can have a main instrument."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    async_session.add(musician)
    await async_session.commit()
    await async_session.refresh(musician)

    assert musician.primary_instrument_id == instrument.id


@pytest.mark.asyncio
async def test_musician_board_member(async_session: AsyncSession):
    """A musician with the board role is on the board."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD,
    )
    async_session.add(musician)
    await async_session.commit()
    await async_session.refresh(musician)

    assert musician.is_board is True


@pytest.mark.asyncio
async def test_one_membership_per_account_and_band(async_session: AsyncSession):
    """A former member who comes back gets their old membership back, never a
    second one."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            user_id=user.id, fanfare_id=fanfare.id, left_at=datetime.now(UTC)
        )
    )
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    with pytest.raises(IntegrityError):
        await async_session.commit()


def test_invitation_str():
    """The role offered and the id, when the person and the band are not loaded."""
    invitation = InvitationFactory(role=MusicianRole.BOARD)
    assert str(invitation) == f"{MusicianRole.BOARD} {invitation.id}"


def test_invitation_is_pending_until_answered():
    """An invitation is pending until it gets an answer."""
    invitation = InvitationFactory()
    assert invitation.is_pending
    invitation.resolved_at = datetime.now(UTC)
    invitation.outcome = InvitationOutcome.DECLINED
    assert not invitation.is_pending


@pytest.mark.asyncio
async def test_one_invitation_waits_per_person_and_band(async_session: AsyncSession):
    """Answered invitations pile up; only one may wait at a time."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(
        InvitationFactory(
            user_id=user.id,
            fanfare_id=fanfare.id,
            resolved_at=datetime.now(UTC),
            outcome=InvitationOutcome.DECLINED,
        )
    )
    async_session.add(InvitationFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    async_session.add(InvitationFactory(user_id=user.id, fanfare_id=fanfare.id))
    with pytest.raises(IntegrityError):
        await async_session.commit()


def test_musician_str():
    """The role and the id: the name belongs to the account."""
    musician = MusicianFactory(role=MusicianRole.MEMBER)
    assert str(musician) == f"{MusicianRole.MEMBER} {musician.id}"


# --- Pupitre ---


@pytest.mark.asyncio
async def test_create_pupitre(async_session: AsyncSession):
    """A section can be saved with the minimum number of players it needs."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id)
    async_session.add(instrument)
    await async_session.commit()

    pupitre = PupitreFactory(
        fanfare_id=fanfare.id,
        instrument_id=instrument.id,
        minimum_required=2,
    )
    async_session.add(pupitre)
    await async_session.commit()
    await async_session.refresh(pupitre)

    assert pupitre.id is not None
    assert pupitre.minimum_required == 2


def test_pupitre_str():
    """How many of which instrument the band needs."""
    pupitre = PupitreFactory(minimum_required=2)
    assert str(pupitre) == f"2 × {pupitre.instrument_id}"


def test_invitation_link_str():
    """The dates of the link, never its token."""
    link = InvitationLink(
        fanfare_id=uuid7(),
        token="abc123",
        created_by=uuid7(),
        created_at=datetime(2026, 12, 3, tzinfo=UTC),
        expires_at=datetime(2026, 12, 10, tzinfo=UTC),
    )
    assert str(link) == "2026-12-03 - 2026-12-10"


# --- Event ---


@pytest.mark.asyncio
async def test_create_event(async_session: AsyncSession):
    """An event can be saved in a band."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    await async_session.refresh(event)

    assert event.id is not None
    assert event.fanfare_id == fanfare.id


@pytest.mark.asyncio
async def test_event_with_type(async_session: AsyncSession):
    """An event keeps its type."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id, event_type=EventType.FESTIVAL)
    async_session.add(event)
    await async_session.commit()
    await async_session.refresh(event)

    assert event.event_type == EventType.FESTIVAL


def test_event_str():
    """The name and the day in Paris: many events share a name."""
    event = EventFactory(
        name="Concert de Noël", start_date=datetime(2026, 12, 24, 23, 30, tzinfo=UTC)
    )
    assert str(event) == "Concert de Noël · 2026-12-25"


# --- Attendance ---


@pytest.mark.asyncio
async def test_create_attendance(async_session: AsyncSession):
    """An attendance can be saved for a musician at an event."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)

    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
    )
    async_session.add(attendance)
    await async_session.commit()
    await async_session.refresh(attendance)

    assert attendance.id is not None
    assert attendance.status == AttendanceStatus.PRESENT


@pytest.mark.asyncio
async def test_attendance_statuses(async_session: AsyncSession):
    """An attendance can be saved with each status."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add_all([musician, event])
    await async_session.commit()

    for status in AttendanceStatus:
        attendance = AttendanceFactory(
            event_id=event.id,
            musician_id=musician.id,
            status=status,
        )
        async_session.add(attendance)
        await async_session.commit()
        await async_session.refresh(attendance)
        assert attendance.status == status


def test_attendance_str():
    """The answer."""
    attendance = AttendanceFactory(status=AttendanceStatus.PRESENT)
    assert str(attendance) == AttendanceStatus.PRESENT


# --- OTPCode ---


def test_otp_code_str():
    """The email or the phone, never the code."""
    otp = OTPCodeFactory(identifier="test@example.com")
    assert str(otp) == "test@example.com"


# --- Deletion ---


async def _band_with_an_answer(session: AsyncSession):
    """A band with a member who answered an event, the shape the backoffice met."""
    user = UserFactory()
    fanfare = FanfareFactory()
    session.add_all([user, fanfare])
    await session.commit()
    instrument = InstrumentFactory(fanfare_id=fanfare.id)
    session.add(instrument)
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id, fanfare_id=fanfare.id, primary_instrument_id=instrument.id
    )
    event = EventFactory(fanfare_id=fanfare.id)
    session.add_all([musician, event])
    await session.commit()
    session.add(AttendanceFactory(musician_id=musician.id, event_id=event.id))
    await session.commit()
    return user, fanfare, instrument, musician


@pytest.mark.asyncio
async def test_deleting_a_band_cascades_in_the_database(async_session: AsyncSession):
    """The ORM used to null the children's fanfare_id, which NOT NULL refused."""
    _, fanfare, _, musician = await _band_with_an_answer(async_session)

    await async_session.delete(fanfare)
    await async_session.commit()

    async_session.expunge_all()
    assert await async_session.get(Musician, musician.id) is None


@pytest.mark.asyncio
async def test_deleting_an_account_or_an_instrument_lets_the_database_cascade(
    async_session: AsyncSession,
):
    """Members and accounts have NOT NULL children too; an instrument's members
    keep their row and lose the instrument."""
    user, _, instrument, musician = await _band_with_an_answer(async_session)

    await async_session.delete(instrument)
    await async_session.commit()
    async_session.expunge_all()
    kept = await async_session.get(Musician, musician.id)
    assert kept is not None
    assert kept.primary_instrument_id is None

    await async_session.delete(kept)
    await async_session.delete(await async_session.get(User, user.id))
    await async_session.commit()
    async_session.expunge_all()
    assert await async_session.get(User, user.id) is None
