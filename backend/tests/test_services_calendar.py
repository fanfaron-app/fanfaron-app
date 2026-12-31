from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.models import EventType
from fanfaron.models.base import new_calendar_token
from fanfaron.services.calendar import (
    build_fanfare_calendar,
    build_fanfare_calendar_url,
    build_fanfare_confirmed_calendar_url,
    build_single_event_calendar,
    build_user_calendar,
    build_user_calendar_url,
)
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)


def test_new_calendar_token_is_unguessable_and_unique():
    """Two tokens never coincide and carry enough entropy to resist guessing."""
    first = new_calendar_token()
    second = new_calendar_token()
    assert first != second
    assert len(first) >= 40


def test_feed_urls_carry_the_token_and_nothing_else():
    """The three URLs identify a feed by its token alone, with no row id."""
    token = "tok3n"
    assert build_user_calendar_url(token).endswith(f"/api/calendar/user/{token}.ics")
    assert build_fanfare_calendar_url(token).endswith(
        f"/api/calendar/fanfare/{token}.ics"
    )
    assert build_fanfare_confirmed_calendar_url(token).endswith(
        f"/api/calendar/fanfare/{token}/confirmed.ics"
    )


async def test_build_user_calendar_includes_present_events(
    async_session: AsyncSession,
):
    """Events where the user is PRESENT are included."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Gig",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    att = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status="PRESENT"
    )
    async_session.add(att)
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "BEGIN:VEVENT" in ical_str
    assert "Gig" in ical_str


async def test_build_user_calendar_excludes_absent_events(
    async_session: AsyncSession,
):
    """Events where the user is ABSENT are excluded."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Skipped Gig",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    att = AttendanceFactory(event_id=event.id, musician_id=musician.id, status="ABSENT")
    async_session.add(att)
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "BEGIN:VEVENT" not in ical_str


async def test_build_user_calendar_empty_when_no_present(
    async_session: AsyncSession,
):
    """Calendar is empty when user has no PRESENT attendances."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "BEGIN:VEVENT" not in ical_str


async def test_build_user_calendar_multi_fanfare(async_session: AsyncSession):
    """Events from multiple fanfares are included."""
    user = UserFactory()
    fanfare1 = FanfareFactory()
    fanfare2 = FanfareFactory()
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    m1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    m2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([m1, m2])
    await async_session.commit()

    e1 = EventFactory(
        fanfare_id=fanfare1.id,
        name="Gig A",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    e2 = EventFactory(
        fanfare_id=fanfare2.id,
        name="Gig B",
        start_date=datetime.now(UTC) + timedelta(days=2),
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    a1 = AttendanceFactory(event_id=e1.id, musician_id=m1.id, status="PRESENT")
    a2 = AttendanceFactory(event_id=e2.id, musician_id=m2.id, status="PRESENT")
    async_session.add_all([a1, a2])
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "Gig A" in ical_str
    assert "Gig B" in ical_str


async def test_build_user_calendar_musicians_but_no_events(
    async_session: AsyncSession,
):
    """Calendar is empty when user has musicians but no events in fanfares."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "BEGIN:VEVENT" not in ical_str
    assert "X-WR-CALNAME:" in ical_str


async def test_build_user_calendar_no_musicians(async_session: AsyncSession):
    """Calendar is empty when user has no active musicians."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    ical_str = cal.to_ical().decode()

    assert "BEGIN:VEVENT" not in ical_str
    assert "X-WR-CALNAME:" in ical_str


async def test_build_fanfare_calendar_all_events(async_session: AsyncSession):
    """All events of the fanfare are included."""
    fanfare = FanfareFactory(name="Test Band")
    async_session.add(fanfare)
    await async_session.commit()

    e1 = EventFactory(
        fanfare_id=fanfare.id,
        name="Event 1",
        start_date=datetime.now(UTC) + timedelta(days=1),
        confirmation_status="CONFIRMED",
    )
    e2 = EventFactory(
        fanfare_id=fanfare.id,
        name="Event 2",
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="PENDING",
    )
    async_session.add_all([e1, e2])
    await async_session.commit()

    cal = await build_fanfare_calendar(async_session, fanfare, "en")
    ical_str = cal.to_ical().decode()

    assert "Event 1" in ical_str
    assert "Event 2" in ical_str
    assert "Test Band" in ical_str


async def test_build_fanfare_calendar_lists_the_events_of_a_band_with_events_off(
    async_session: AsyncSession,
):
    """The band's own archive builds its calendar with the events, whatever the
    toggle says. Only the feed passes `events=False`."""
    fanfare = FanfareFactory(name="Quiet Band", events_enabled=False)
    async_session.add(fanfare)
    await async_session.commit()
    async_session.add(
        EventFactory(
            fanfare_id=fanfare.id,
            name="Archived Gig",
            start_date=datetime.now(UTC) + timedelta(days=1),
        )
    )
    await async_session.commit()

    listed = (await build_fanfare_calendar(async_session, fanfare, "en")).to_ical()
    empty = (
        await build_fanfare_calendar(async_session, fanfare, "en", events=False)
    ).to_ical()

    assert b"Archived Gig" in listed
    assert b"BEGIN:VEVENT" not in empty
    assert b"Quiet Band" in empty


async def test_build_fanfare_calendar_confirmed_only(
    async_session: AsyncSession,
):
    """Only confirmed events are included when confirmed_only=True."""
    fanfare = FanfareFactory(name="Test Band")
    async_session.add(fanfare)
    await async_session.commit()

    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed Gig",
        start_date=datetime.now(UTC) + timedelta(days=1),
        confirmation_status="CONFIRMED",
    )
    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending Gig",
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="PENDING",
    )
    async_session.add_all([confirmed, pending])
    await async_session.commit()

    cal = await build_fanfare_calendar(
        async_session, fanfare, "en", confirmed_only=True
    )
    ical_str = cal.to_ical().decode()

    assert "Confirmed Gig" in ical_str
    assert "Pending Gig" not in ical_str
    assert f"X-WR-CALNAME:{fanfare.name} (confirmed)" in ical_str


async def test_build_fanfare_calendar_names_the_confirmed_feed_in_the_language(
    async_session: AsyncSession,
):
    """The confirmed band feed says so in the member's language."""
    fanfare = FanfareFactory(name="Turbo")
    async_session.add(fanfare)
    await async_session.commit()

    cal = await build_fanfare_calendar(
        async_session, fanfare, "fr", confirmed_only=True
    )

    assert "X-WR-CALNAME:Turbo (confirmés)" in cal.to_ical().decode()


async def test_build_fanfare_calendar_includes_all_statuses(
    async_session: AsyncSession,
):
    """Events with all confirmation statuses are included in unfiltered feed."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed",
        start_date=datetime.now(UTC) + timedelta(days=1),
        confirmation_status="CONFIRMED",
        event_type=EventType.FESTIVAL,
        location="Paris",
        gps_lat=48.8566,
        gps_lon=2.3522,
    )
    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending",
        start_date=datetime.now(UTC) + timedelta(days=2),
        end_date=datetime.now(UTC) + timedelta(days=2, hours=3),
        confirmation_status="PENDING",
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        name="Cancelled",
        start_date=datetime.now(UTC) + timedelta(days=3),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([confirmed, pending, cancelled])
    await async_session.commit()

    cal = await build_fanfare_calendar(async_session, fanfare, "en")
    ical_str = cal.to_ical().decode()

    assert "Confirmed" in ical_str
    assert "Pending" in ical_str
    assert "Cancelled" in ical_str
    assert "CONFIRMED" in ical_str
    assert "TENTATIVE" in ical_str
    assert "CANCELLED" in ical_str
    assert "Festival" in ical_str
    assert "Paris" in ical_str
    assert "48.8566" in ical_str
    assert "DTEND" in ical_str


async def test_build_fanfare_calendar_unknown_status(
    async_session: AsyncSession,
):
    """Event with unknown confirmation status has no STATUS property."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Unknown Status",
        start_date=datetime.now(UTC) + timedelta(days=1),
        confirmation_status="SOMETHING_ELSE",
    )
    async_session.add(event)
    await async_session.commit()

    cal = await build_fanfare_calendar(async_session, fanfare, "en")
    ical_str = cal.to_ical().decode()

    assert "Unknown Status" in ical_str
    assert "TENTATIVE" not in ical_str
    assert "STATUS:CONFIRMED" not in ical_str


def test_build_single_event_calendar():
    """Build an ICS calendar with a single event."""
    fanfare = FanfareFactory()
    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Solo Event",
        start_date=datetime.now(UTC) + timedelta(days=3),
        location="Town Square",
        gps_lat=48.8566,
        gps_lon=2.3522,
        event_type=EventType.FESTIVAL,
    )

    cal = build_single_event_calendar(event, "en")
    ical_str = cal.to_ical().decode()

    assert "VCALENDAR" in ical_str
    assert "Solo Event" in ical_str
    assert "Town Square" in ical_str
    assert "GEO" in ical_str
    # Festival has the same label in every locale, so the ICS is deterministic.
    assert "Festival" in ical_str


def test_build_single_event_calendar_all_day():
    """An all-day event has DATE values, and its end is the day after its last."""
    event = EventFactory(
        fanfare_id=FanfareFactory().id,
        name="Residency",
        start_date=datetime(2026, 12, 11, tzinfo=UTC),
        end_date=datetime(2026, 12, 13, tzinfo=UTC),
        all_day=True,
    )

    ical_str = build_single_event_calendar(event, "en").to_ical().decode()

    assert "DTSTART;VALUE=DATE:20261211" in ical_str
    assert "DTEND;VALUE=DATE:20261214" in ical_str


def test_build_single_event_calendar_all_day_single_day():
    """A single all-day event lasts until the next day."""
    event = EventFactory(
        fanfare_id=FanfareFactory().id,
        start_date=datetime(2026, 12, 5, tzinfo=UTC),
        all_day=True,
    )

    ical_str = build_single_event_calendar(event, "en").to_ical().decode()

    assert "DTSTART;VALUE=DATE:20261205" in ical_str
    assert "DTEND;VALUE=DATE:20261206" in ical_str


def test_build_single_event_calendar_leaves_out_an_end_at_the_start():
    """An event saved with its end at its start has no end in the calendar."""
    start = datetime(2026, 12, 5, 20, tzinfo=UTC)
    event = EventFactory(
        fanfare_id=FanfareFactory().id, start_date=start, end_date=start
    )

    ical_str = build_single_event_calendar(event, "en").to_ical().decode()

    assert "DTSTART" in ical_str
    assert "DTEND" not in ical_str


def test_build_single_event_calendar_speaks_the_given_language():
    """An event with no name is called by its type, in the language asked for."""
    fanfare = FanfareFactory()
    event = EventFactory(
        fanfare_id=fanfare.id,
        name=None,
        start_date=datetime.now(UTC) + timedelta(days=3),
        event_type=EventType.REHEARSAL,
    )

    ical_str = build_single_event_calendar(event, "fr").to_ical().decode()

    assert "SUMMARY:Répétition" in ical_str


async def test_build_user_calendar_speaks_the_user_language(
    async_session: AsyncSession,
):
    """The personal feed names events in its owner's language."""
    user = UserFactory(locale="fr")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    event = EventFactory(
        fanfare_id=fanfare.id,
        name=None,
        start_date=datetime.now(UTC) + timedelta(days=1),
        event_type=EventType.REHEARSAL,
    )
    async_session.add_all([musician, event])
    await async_session.commit()
    async_session.add(
        AttendanceFactory(event_id=event.id, musician_id=musician.id, status="PRESENT")
    )
    await async_session.commit()

    cal = await build_user_calendar(async_session, user)
    confirmed = await build_user_calendar(async_session, user, confirmed_only=True)

    assert "SUMMARY:Répétition" in cal.to_ical().decode()
    assert "X-WR-CALNAME:Mes événements\r" in cal.to_ical().decode()
    assert "X-WR-CALNAME:Mes événements (confirmés)" in confirmed.to_ical().decode()
