from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import EventType, MusicianRole
from fanfaron.models.event_type import event_type_label
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    async def override_session():
        yield async_session

    async def override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


def _path(url: str) -> str:
    """Reduce an absolute feed URL to what the test client can request."""
    return urlparse(url).path


async def _member(session: AsyncSession, fanfare, **kwargs):
    """Add a user and their membership of a band."""
    user = UserFactory()
    session.add(user)
    await session.commit()

    musician = MusicianFactory(
        user_id=user.id, fanfare_id=fanfare.id, is_pending=False, **kwargs
    )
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


@pytest.mark.asyncio
async def test_user_feed_returns_ics(
    test_client: AsyncClient, async_session: AsyncSession
):
    """User feed returns valid ICS content."""
    fanfare, event = await _band_with_event(async_session, name="Test Gig")
    user, musician = await _member(async_session, fanfare)

    att = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status="PRESENT"
    )
    async_session.add(att)
    await async_session.commit()

    response = await test_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "BEGIN:VCALENDAR" in response.text
    assert "Test Gig" in response.text


@pytest.mark.asyncio
async def test_user_confirmed_feed_keeps_the_confirmed_events_i_attend(
    test_client: AsyncClient, async_session: AsyncSession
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

    response = await test_client.get(
        f"/api/calendar/user/{user.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 200
    assert "Summer Gig" in response.text
    for name in others:
        assert name not in response.text


@pytest.mark.asyncio
async def test_user_feed_unknown_token_returns_404(test_client: AsyncClient):
    """A token that matches no user serves nothing."""
    response = await test_client.get("/api/calendar/user/nope.ics")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_user_feed_drops_a_band_on_its_way_out(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A band being deleted stops sending dates to a personal subscription."""
    doomed, doomed_event = await _band_with_event(async_session, name="Doomed Gig")
    alive, alive_event = await _band_with_event(async_session, name="Alive Gig")
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    for fanfare, event in ((doomed, doomed_event), (alive, alive_event)):
        musician = MusicianFactory(
            user_id=user.id, fanfare_id=fanfare.id, is_pending=False
        )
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

    response = await test_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "Alive Gig" in response.text
    assert "Doomed Gig" not in response.text


@pytest.mark.asyncio
async def test_fanfare_feed_of_a_band_on_its_way_out_returns_404(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The band feed goes quiet too, not only the personal one."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_calendar_content_type(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Calendar endpoints return text/calendar content type."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    response = await test_client.get(f"/api/calendar/user/{user.calendar_token}.ics")

    assert response.status_code == 200
    assert "text/calendar" in response.headers["content-type"]


# ---------------------------------------------------------------------------
# Band feeds
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fanfare_feed_returns_ics(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A member's band feed returns the band's events."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 200
    assert "BEGIN:VCALENDAR" in response.text
    assert "Band Event" in response.text


@pytest.mark.asyncio
async def test_fanfare_feed_speaks_the_member_language(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A band feed names events in the language of the member it belongs to."""
    fanfare, _event = await _band_with_event(
        async_session, name=None, event_type=EventType.REHEARSAL
    )
    user, musician = await _member(async_session, fanfare)
    user.locale = "fr"
    await async_session.commit()

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert "SUMMARY:Répétition" in response.text


@pytest.mark.asyncio
async def test_fanfare_confirmed_feed_filters(
    test_client: AsyncClient, async_session: AsyncSession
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

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 200
    assert "Confirmed Gig" in response.text
    assert "Pending Gig" not in response.text


@pytest.mark.asyncio
async def test_fanfare_feed_unknown_token_returns_404(test_client: AsyncClient):
    """A token that matches no membership serves nothing."""
    response = await test_client.get("/api/calendar/fanfare/nope.ics")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_fanfare_feed_stops_serving_a_member_who_left(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The whole point: leaving the band kills the feed the member subscribed to."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    url = f"/api/calendar/fanfare/{musician.calendar_token}.ics"

    assert (await test_client.get(url)).status_code == 200

    musician.left_at = datetime.now(UTC)
    async_session.add(musician)
    await async_session.commit()

    assert (await test_client.get(url)).status_code == 404


@pytest.mark.asyncio
async def test_fanfare_confirmed_feed_stops_serving_a_member_who_left(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The confirmed-only feed is revoked with the membership too."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare)
    musician.left_at = datetime.now(UTC)
    async_session.add(musician)
    await async_session.commit()

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}/confirmed.ics"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_fanfare_feed_refuses_a_pending_member(
    test_client: AsyncClient, async_session: AsyncSession
):
    """An invitation not yet accepted grants no feed."""
    fanfare, _event = await _band_with_event(async_session)
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, is_pending=True)
    async_session.add(musician)
    await async_session.commit()

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_fanfare_feed_serves_a_guest(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Guests are off the line-up but read the band's data, feed included."""
    fanfare, _event = await _band_with_event(async_session)
    _user, musician = await _member(async_session, fanfare, role=MusicianRole.GUEST)

    response = await test_client.get(
        f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    )

    assert response.status_code == 200
    assert "Band Event" in response.text


# ---------------------------------------------------------------------------
# Regenerating a feed URL
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_regenerate_user_feed_kills_the_previous_url(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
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

    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    response = await test_client.post("/api/calendar/user/regenerate")

    assert response.status_code == 200
    new_url = _path(response.json()["calendar_url"])
    new_confirmed_url = _path(response.json()["calendar_confirmed_url"])
    assert old_token not in new_url
    assert (await test_client.get(old_url)).status_code == 404
    assert (await test_client.get(old_confirmed_url)).status_code == 404
    assert (await test_client.get(new_url)).status_code == 200
    assert (await test_client.get(new_confirmed_url)).status_code == 200


@pytest.mark.asyncio
async def test_regenerate_fanfare_feed_leaves_the_other_members_alone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Per-member tokens mean one re-roll does not unsubscribe the whole band."""
    fanfare, _event = await _band_with_event(async_session)
    user, musician = await _member(async_session, fanfare)
    _other_user, other = await _member(async_session, fanfare)

    old_url = f"/api/calendar/fanfare/{musician.calendar_token}.ics"
    other_url = f"/api/calendar/fanfare/{other.calendar_token}.ics"

    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/calendar/regenerate"
    )

    assert response.status_code == 200
    body = response.json()
    assert (await test_client.get(old_url)).status_code == 404
    assert (await test_client.get(_path(body["calendar_url"]))).status_code == 200
    confirmed = _path(body["calendar_confirmed_url"])
    assert (await test_client.get(confirmed)).status_code == 200
    assert (await test_client.get(other_url)).status_code == 200


@pytest.mark.asyncio
async def test_regenerate_requires_authentication(test_client: AsyncClient):
    """Both regenerate endpoints are behind the session cookie."""
    assert (await test_client.post("/api/calendar/user/regenerate")).status_code == 401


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


@pytest.mark.asyncio
async def test_public_feed_holds_the_confirmed_public_events_with_their_place(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A confirmed public event goes out with its name, dates and place."""
    fanfare, _event = await _band_with_event(
        async_session,
        name="Street Parade",
        location="Place du Marché",
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = await _public_feed(test_client, fanfare)

    assert "Street Parade" in feed
    assert "Place du Marché" in feed
    assert "DTSTART" in feed


@pytest.mark.asyncio
async def test_public_feed_leaves_out_private_and_unconfirmed_events(
    test_client: AsyncClient, async_session: AsyncSession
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

    feed = await _public_feed(test_client, fanfare)

    assert "Saturday Rehearsal" not in feed
    assert "Maybe Parade" not in feed


@pytest.mark.asyncio
async def test_public_feed_keeps_the_notes_and_the_type_for_the_band(
    test_client: AsyncClient, async_session: AsyncSession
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

    feed = await _public_feed(test_client, fanfare)

    assert "Town Hall Gala" in feed
    assert "06 39 98 12 34" not in feed
    # The whole note: a bare "800" can turn up in the random UID of an event.
    assert "Fee: 800" not in feed
    assert "DESCRIPTION" not in feed


@pytest.mark.asyncio
async def test_public_feed_names_an_unnamed_event_after_the_band(
    test_client: AsyncClient, async_session: AsyncSession
):
    """An unnamed contract shows the band's name, never its type."""
    fanfare, _event = await _band_with_event(
        async_session,
        name=None,
        event_type=EventType.CONTRACT,
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = await _public_feed(test_client, fanfare)

    assert f"SUMMARY:{fanfare.name}" in feed
    assert event_type_label(EventType.CONTRACT, "en") not in feed


@pytest.mark.asyncio
async def test_a_website_reads_the_public_feed_from_its_own_pages(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A calendar widget on the band's website may read the feed."""
    fanfare, _event = await _band_with_event(async_session)

    response = await test_client.get(
        f"/api/calendar/public/{fanfare.public_calendar_token}.ics",
        headers={"Origin": "https://band.example.org"},
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"


@pytest.mark.asyncio
async def test_public_feed_of_an_unknown_or_leaving_band_returns_404(
    test_client: AsyncClient, async_session: AsyncSession
):
    """An unknown token and a band on its way out answer the same 404."""
    fanfare, _event = await _band_with_event(async_session)
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    gone = await test_client.get(
        f"/api/calendar/public/{fanfare.public_calendar_token}.ics"
    )
    unknown = await test_client.get("/api/calendar/public/nope.ics")

    assert gone.status_code == 404
    assert unknown.status_code == 404
