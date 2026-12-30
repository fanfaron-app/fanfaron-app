from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.models import EventType, MusicianRole
from fanfaron.models.event_type import event_type_label
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)


def _path(url: str) -> str:
    """Reduce an absolute feed URL to what the test client can request."""
    return urlparse(url).path


async def _member(session: AsyncSession, fanfare, **kwargs):
    """Add a user and their membership of a band."""
    user = UserFactory()
    session.add(user)
    await session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, **kwargs)
    session.add(musician)
    await session.commit()
    return user, musician


async def _band_with_event(session: AsyncSession, name="Band Event", **event_kwargs):
    """Add a band holding one upcoming event."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name=name,
        start_date=datetime.now(UTC) + timedelta(days=1),
        **event_kwargs,
    )
    session.add(event)
    await session.commit()
    return fanfare, event


# ---------------------------------------------------------------------------
# Personal feed
# ---------------------------------------------------------------------------


async def test_user_feed_returns_ics(
    api_client: AsyncClient, async_session: AsyncSession
):
    """User feed returns valid ICS content."""
    fanfare, event = await _band_with_event(async_session, name="Test Gig")
    user, musician = await _member(async_session, fanfare)

    att = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status="PRESENT"
    )
    async_session.add(att)
    await async_session.commit()

    response = await api_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "BEGIN:VCALENDAR" in response.text
    assert "Test Gig" in response.text


async def test_user_confirmed_feed_keeps_the_confirmed_events_i_attend(
    api_client: AsyncClient, async_session: AsyncSession
):
    """Only the confirmed events the user answered present to: not one still
    unconfirmed or cancelled, and not one they are absent from."""
    fanfare, confirmed = await _band_with_event(
        async_session, name="Summer Gig", confirmation_status="CONFIRMED"
    )
    user, musician = await _member(async_session, fanfare)
    others = {
        "Maybe Gig": ("PENDING", "PRESENT"),
        "Cancelled Gig": ("CANCELLED", "PRESENT"),
        "Skipped Gig": ("CONFIRMED", "ABSENT"),
    }
    events = [(confirmed, "PRESENT")]
    for name, (confirmation, answer) in others.items():
        event = EventFactory(
            fanfare_id=fanfare.id, name=name, confirmation_status=confirmation
        )
        async_session.add(event)
        events.append((event, answer))

    await async_session.commit()
    for event, answer in events:
        async_session.add(
            AttendanceFactory(event_id=event.id, musician_id=musician.id, status=answer)
        )

    await async_session.commit()

    response = await api_client.get(
        f"/api/calendar/user/{user.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 200
    assert "Summer Gig" in response.text
    for name in others:
        assert name not in response.text


async def test_user_feed_unknown_token_returns_404(api_client: AsyncClient):
    """A token that matches no user serves nothing."""
    response = await api_client.get("/api/calendar/user/nope.ics")

    assert response.status_code == 404


async def test_user_feed_drops_a_band_on_its_way_out(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A band being deleted stops sending dates to a personal subscription."""
    doomed, doomed_event = await _band_with_event(async_session, name="Doomed Gig")
    alive, alive_event = await _band_with_event(async_session, name="Alive Gig")
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    for fanfare, event in ((doomed, doomed_event), (alive, alive_event)):
        musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
        async_session.add(musician)
        await async_session.commit()
        async_session.add(
            AttendanceFactory(
                event_id=event.id, musician_id=musician.id, status="PRESENT"
            )
        )

    doomed.deletion_requested_at = datetime.now(UTC)
    async_session.add(doomed)
    await async_session.commit()

    response = await api_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "Alive Gig" in response.text
    assert "Doomed Gig" not in response.text


async def test_user_feed_drops_a_band_that_turned_its_events_off(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A band that turned its events off stops sending dates to a personal
    subscription. The other bands still send theirs."""
    off, off_event = await _band_with_event(async_session, name="Hidden Gig")
    on, on_event = await _band_with_event(async_session, name="Shown Gig")
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    for fanfare, event in ((off, off_event), (on, on_event)):
        musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
        async_session.add(musician)
        await async_session.commit()
        async_session.add(
            AttendanceFactory(
                event_id=event.id, musician_id=musician.id, status="PRESENT"
            )
        )

    off.events_enabled = False
    async_session.add(off)
    await async_session.commit()

    response = await api_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "Shown Gig" in response.text
    assert "Hidden Gig" not in response.text


async def test_fanfare_feed_is_empty_while_the_events_are_off(
    api_client: AsyncClient, async_session: AsyncSession
):
    """The band feed keeps answering, with no event, while the band has its
    events off. Turning them back on brings the dates back."""
    fanfare, _event = await _band_with_event(
        async_session, name="Paused Gig", confirmation_status="CONFIRMED"
    )
    _user, musician = await _member(async_session, fanfare)
    url = f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    fanfare.events_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    off = await api_client.get(url)
    confirmed_off = await api_client.get(url.replace(".ics", "/confirmed.ics"))
    fanfare.events_enabled = True
    async_session.add(fanfare)
    await async_session.commit()
    on = await api_client.get(url)
    confirmed_on = await api_client.get(url.replace(".ics", "/confirmed.ics"))

    assert off.status_code == 200
    assert "BEGIN:VCALENDAR" in off.text
    assert "BEGIN:VEVENT" not in off.text
    assert confirmed_off.status_code == 200
    assert "BEGIN:VEVENT" not in confirmed_off.text
    assert "Paused Gig" in on.text
    assert "Paused Gig" in confirmed_on.text


async def test_fanfare_feed_of_a_band_on_its_way_out_returns_404(
    api_client: AsyncClient, async_session: AsyncSession
):
    """The band feed goes quiet too, not only the personal one."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 404


async def test_calendar_content_type(
    api_client: AsyncClient, async_session: AsyncSession
):
    """Calendar endpoints return text/calendar content type."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    response = await api_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "text/calendar" in response.headers["content-type"]


# ---------------------------------------------------------------------------
# Band feeds
# ---------------------------------------------------------------------------


async def test_fanfare_feed_returns_ics(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A member's band feed returns the band's events."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 200
    assert "BEGIN:VCALENDAR" in response.text
    assert "Band Event" in response.text


async def test_fanfare_feed_speaks_the_member_language(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A band feed names events in the language of the member it belongs to."""
    fanfare, _event = await _band_with_event(
        async_session, name=None, event_type=EventType.REHEARSAL
    )
    user, musician = await _member(async_session, fanfare)
    user.locale = "fr"
    await async_session.commit()

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert "SUMMARY:Répétition" in response.text


async def test_fanfare_confirmed_feed_filters(
    api_client: AsyncClient, async_session: AsyncSession
):
    """Confirmed feed only includes confirmed events."""
    fanfare, _confirmed = await _band_with_event(
        async_session, name="Confirmed Gig", confirmation_status="CONFIRMED"
    )
    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending Gig",
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="PENDING",
    )
    async_session.add(pending)
    await async_session.commit()

    _user, musician = await _member(async_session, fanfare)

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 200
    assert "Confirmed Gig" in response.text
    assert "Pending Gig" not in response.text


async def test_fanfare_feed_unknown_token_returns_404(api_client: AsyncClient):
    """A token that matches no membership serves nothing."""
    response = await api_client.get("/api/calendar/fanfare/nope.ics")

    assert response.status_code == 404


async def test_fanfare_feed_stops_serving_a_member_who_left(
    api_client: AsyncClient, async_session: AsyncSession
):
    """The whole point: leaving the band kills the feed the member subscribed to."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    url = f"/api/calendar/fanfare/{musician.calendar_token}.ics"

    assert (await api_client.get(url)).status_code == 200

    musician.left_at = datetime.now(UTC)
    async_session.add(musician)
    await async_session.commit()

    assert (await api_client.get(url)).status_code == 404


async def test_fanfare_confirmed_feed_stops_serving_a_member_who_left(
    api_client: AsyncClient, async_session: AsyncSession
):
    """The confirmed-only feed is revoked with the membership too."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    musician.left_at = datetime.now(UTC)
    async_session.add(musician)
    await async_session.commit()

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 404


async def test_fanfare_feed_serves_a_guest(
    api_client: AsyncClient, async_session: AsyncSession
):
    """Guests are off the line-up but read the band's data, feed included."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare, role=MusicianRole.GUEST)

    response = await api_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 200
    assert "Band Event" in response.text


# ---------------------------------------------------------------------------
# Regenerating a feed URL
# ---------------------------------------------------------------------------


async def test_regenerate_user_feed_kills_the_previous_url(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Re-rolling the personal token invalidates the URL already handed out."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    # Captured now: the endpoint mutates this very instance, so reading the
    # attribute after the call would hand back the new token.
    old_token = user.calendar_token
    old_url = f"/api/calendar/user/{old_token}.ics"
    old_confirmed_url = f"/api/calendar/user/{old_token}/confirmed.ics"

    api_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    response = await api_client.post("/api/calendar/user/regenerate")

    assert response.status_code == 200
    new_url = _path(response.json()["calendar_url"])
    new_confirmed_url = _path(response.json()["calendar_confirmed_url"])
    assert old_token not in new_url
    assert (await api_client.get(old_url)).status_code == 404
    assert (await api_client.get(old_confirmed_url)).status_code == 404
    assert (await api_client.get(new_url)).status_code == 200
    assert (await api_client.get(new_confirmed_url)).status_code == 200


async def test_regenerate_fanfare_feed_leaves_the_other_members_alone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Per-member tokens mean one re-roll does not unsubscribe the whole band."""
    fanfare, _event = await _band_with_event(async_session)
    user, musician = await _member(async_session, fanfare)
    _other_user, other = await _member(async_session, fanfare)

    old_url = f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    other_url = f"/api/calendar/fanfare/{other.calendar_token}.ics"

    api_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    response = await api_client.post(f"/api/fanfare/{fanfare.slug}/calendar/regenerate")

    assert response.status_code == 200
    body = response.json()
    assert (await api_client.get(old_url)).status_code == 404
    assert (await api_client.get(_path(body["calendar_url"]))).status_code == 200
    confirmed = _path(body["calendar_confirmed_url"])
    assert (await api_client.get(confirmed)).status_code == 200
    assert (await api_client.get(other_url)).status_code == 200


async def test_regenerate_requires_authentication(api_client: AsyncClient):
    """Both regenerate endpoints are behind the session cookie."""
    assert (await api_client.post("/api/calendar/user/regenerate")).status_code == 401


# ---------------------------------------------------------------------------
# Public calendar
# ---------------------------------------------------------------------------


async def _public_feed(client: AsyncClient, fanfare) -> str:
    """Fetch the band's public calendar and return it."""
    response = await client.get(
        f"/api/calendar/public/{fanfare.public_calendar_token}.ics"
    )
    assert response.status_code == 200
    return response.text


async def test_public_feed_holds_the_confirmed_public_events_with_their_place(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A confirmed public event goes out with its name, dates and place."""
    fanfare, _event = await _band_with_event(
        async_session,
        name="Street Parade",
        location="Place du Marché",
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = await _public_feed(api_client, fanfare)

    assert "Street Parade" in feed
    assert "Place du Marché" in feed
    assert "DTSTART" in feed


async def test_public_feed_leaves_out_private_and_unconfirmed_events(
    api_client: AsyncClient, async_session: AsyncSession
):
    """Neither a private event nor one still to confirm reaches the website."""
    fanfare, _event = await _band_with_event(
        async_session,
        name="Saturday Rehearsal",
        is_public=False,
        confirmation_status="CONFIRMED",
    )
    maybe = EventFactory(
        fanfare_id=fanfare.id,
        name="Maybe Parade",
        start_date=datetime.now(UTC) + timedelta(days=2),
        is_public=True,
        confirmation_status="PENDING",
    )
    async_session.add(maybe)
    await async_session.commit()

    feed = await _public_feed(api_client, fanfare)

    assert "Saturday Rehearsal" not in feed
    assert "Maybe Parade" not in feed


async def test_public_feed_keeps_the_notes_and_the_type_for_the_band(
    api_client: AsyncClient, async_session: AsyncSession
):
    """The notes and the type stay inside the band: a party was a contract."""
    fanfare, _event = await _band_with_event(
        async_session,
        name="Town Hall Gala",
        notes="Meet at 2:15 pm, call 06 39 98 12 34",
        private_notes="Fee: 800",
        event_type=EventType.CONTRACT,
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = await _public_feed(api_client, fanfare)

    assert "Town Hall Gala" in feed
    assert "06 39 98 12 34" not in feed
    # The whole note: a bare "800" can turn up in the random UID of an event.
    assert "Fee: 800" not in feed
    assert "DESCRIPTION" not in feed


async def test_public_feed_names_an_unnamed_event_after_the_band(
    api_client: AsyncClient, async_session: AsyncSession
):
    """An unnamed contract shows the band's name, never its type."""
    fanfare, _event = await _band_with_event(
        async_session,
        name=None,
        event_type=EventType.CONTRACT,
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = await _public_feed(api_client, fanfare)

    assert f"SUMMARY:{fanfare.name}" in feed
    assert event_type_label(EventType.CONTRACT, "en") not in feed


async def test_a_website_reads_the_public_feed_from_its_own_pages(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A calendar widget on the band's website may read the feed."""
    fanfare, _event = await _band_with_event(async_session)

    response = await api_client.get(
        f"/api/calendar/public/{fanfare.public_calendar_token}.ics",
        headers={"Origin": "https://band.example.org"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"


async def test_public_feed_is_empty_while_the_events_are_off(
    api_client: AsyncClient, async_session: AsyncSession
):
    """A website showing the public feed gets an empty calendar, not an error,
    while the band has its events off."""
    fanfare, _event = await _band_with_event(
        async_session,
        name="Street Parade",
        is_public=True,
        confirmation_status="CONFIRMED",
    )
    fanfare.events_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    feed = await _public_feed(api_client, fanfare)

    assert "BEGIN:VCALENDAR" in feed
    assert "Street Parade" not in feed


async def test_public_feed_of_an_unknown_or_leaving_band_returns_404(
    api_client: AsyncClient, async_session: AsyncSession
):
    """An unknown token and a band on its way out answer the same 404."""
    fanfare, _event = await _band_with_event(async_session)
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    gone = await api_client.get(
        f"/api/calendar/public/{fanfare.public_calendar_token}.ics"
    )
    unknown = await api_client.get("/api/calendar/public/nope.ics")

    assert gone.status_code == 404
    assert unknown.status_code == 404
