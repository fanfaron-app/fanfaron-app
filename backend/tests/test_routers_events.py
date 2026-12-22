from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    AttendanceStatus,
    BandCover,
    CoverSource,
    Diet,
    EndReason,
    Event,
    EventAttachment,
    EventOrganizer,
    EventType,
    MusicianRole,
    PendingNotification,
    Rhythm,
    Subscription,
    SubscriptionStatus,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import filetype
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests import files
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseAttachmentFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    PupitreFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """Yield an HTTP client that uses the test session and the fake Redis."""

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


async def _setup_member(
    session: AsyncSession, fake_redis, client: AsyncClient, *, is_board=False
):
    """Create a fanfare with an active non-pending musician and authenticate."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare, user, musician


# --- Fanfare info ---


@pytest.mark.asyncio
async def test_get_fanfare_info(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member gets the band, their board role and the band's instruments."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfare"]["name"] == fanfare.name
    assert data["musician"]["is_board"] is True
    assert len(data["instruments"]) == 1
    assert data["instruments"][0]["kind"] == "TRUMPET"


@pytest.mark.asyncio
async def test_get_fanfare_info_not_authenticated(test_client: AsyncClient):
    """Band info without a session returns 401."""
    response = await test_client.get("/api/fanfare/nonexistent")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_fanfare_info_refused_without_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Everything a band shows of somebody is read off their profile, so an
    account with no name has nothing to be shown as. The web client already
    sends it to /welcome; the API refuses on its own."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    user.name = ""
    async_session.add(user)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_get_fanfare_info_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Band info for an unknown band returns 404."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/fanfare/nonexistent")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_fanfare_info_pending_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user with only a pending invitation cannot read the band info."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()

    musician = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert response.status_code == 403


# --- Fanfare info: tagline and logo ---


@pytest.mark.asyncio
async def test_get_fanfare_info_includes_tagline_and_logo(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Band info includes the tagline and the logo URL."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    fanfare.tagline = "Best band ever"
    fanfare.logo = "logo-test.png"
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfare"]["tagline"] == "Best band ever"
    assert data["fanfare"]["logo"] == "/uploads/logo-test.png"


@pytest.mark.asyncio
async def test_get_fanfare_info_null_tagline_and_logo(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with no tagline and no logo returns null for both."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfare"]["tagline"] is None
    assert data["fanfare"]["logo"] is None


# --- Fanfare settings ---


@pytest.mark.asyncio
async def test_update_settings(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can change the band's name and tagline, and the slug stays the same."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"name": "New Name", "tagline": "Cool tagline"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "New Name"
    assert data["tagline"] == "Cool tagline"
    assert data["slug"] == fanfare.slug  # slug unchanged


@pytest.mark.asyncio
async def test_update_settings_partial(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A settings update changes only the fields it sends."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"tagline": "Just a tagline"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["tagline"] == "Just a tagline"
    assert data["name"] == fanfare.name  # unchanged


@pytest.mark.asyncio
async def test_update_settings_clear_tagline(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sending a null tagline clears it."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.tagline = "Old tagline"
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"tagline": None},
    )

    assert response.status_code == 200
    assert response.json()["tagline"] is None


@pytest.mark.asyncio
async def test_update_settings_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot change the band settings."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"name": "Nope"},
    )

    assert response.status_code == 403


# --- Feature toggles ---


@pytest.mark.asyncio
async def test_fanfare_info_includes_feature_flags(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Band info lists the band's sections, all turned on by default."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    info = response.json()["fanfare"]
    for key in (
        "announcements_enabled",
        "events_enabled",
        "partitions_enabled",
        "setlists_enabled",
        "expenses_enabled",
    ):
        assert info[key] is True


@pytest.mark.asyncio
async def test_update_settings_toggles_features(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can turn sections off, and the others stay on."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"events_enabled": False, "expenses_enabled": False},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["events_enabled"] is False
    assert data["expenses_enabled"] is False
    assert data["announcements_enabled"] is True


@pytest.mark.asyncio
async def test_disabled_section_returns_403(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A turned-off section returns 403, but band info and settings stay reachable."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.events_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    # The gated events section rejects requests...
    blocked = await test_client.get(f"/api/fanfare/{fanfare.slug}/events")
    assert blocked.status_code == 403

    # ...but band-level endpoints stay reachable so the board can re-enable it.
    info = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert info.status_code == 200
    assert info.json()["fanfare"]["events_enabled"] is False

    reenable = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"events_enabled": True},
    )
    assert reenable.status_code == 200


@pytest.mark.asyncio
async def test_disabled_pure_router_section_returns_403(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Turned-off announcements return 403."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.announcements_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    blocked = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements")
    assert blocked.status_code == 403


# --- Logo upload/delete ---


@pytest.mark.asyncio
async def test_upload_logo(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """The board can upload a logo, and its file is saved to storage."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    # 1x1 red PNG
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
        b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00"
        b"\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00"
        b"\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/logo",
        files={"file": ("logo.png", png_bytes, "image/png")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["logo"].startswith("/uploads/logo-")
    assert data["logo"].endswith(".png")

    # File exists on disk
    filename = data["logo"].replace("/uploads/", "")
    assert (storage_dir / filename).exists()


@pytest.mark.asyncio
async def test_upload_logo_replaces_old(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """A new logo deletes the old one and its link card pictures."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    # Set old logo
    old_file = storage_dir / "old-logo.png"
    old_file.write_bytes(b"old")
    # The picture of its link cards, and the small copy they showed before.
    old_cards = [storage_dir / "old-logo-card.jpg", storage_dir / "old-logo-card.png"]
    for old_card in old_cards:
        old_card.write_bytes(b"old card")

    fanfare.logo = "old-logo.png"
    async_session.add(fanfare)
    await async_session.commit()

    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
        b"\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde\x00"
        b"\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00"
        b"\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/logo",
        files={"file": ("new.png", png_bytes, "image/png")},
    )

    assert response.status_code == 200
    assert not old_file.exists()  # old file deleted
    assert not any(card.exists() for card in old_cards)  # and its link card pictures


@pytest.mark.asyncio
async def test_upload_logo_invalid_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A logo that is not JPEG, PNG or WebP is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/logo",
        files={"file": ("doc.pdf", b"not an image", "application/pdf")},
    )

    assert response.status_code == 400
    assert "JPEG, PNG, or WebP" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_logo_too_large(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A logo larger than 2 MB is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    big_content = b"x" * (2 * 1024 * 1024 + 1)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/logo",
        files={"file": ("big.png", big_content, "image/png")},
    )

    assert response.status_code == 400
    assert "2 MB" in response.json()["detail"]


@pytest.mark.asyncio
async def test_upload_logo_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot upload a logo."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/logo",
        files={"file": ("logo.png", b"img", "image/png")},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_logo(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Deleting the logo clears it and deletes its file and link card pictures."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    logo_file = storage_dir / "logo.png"
    logo_file.write_bytes(b"img")
    card_files = [storage_dir / "logo-card.jpg", storage_dir / "logo-card.png"]
    for card_file in card_files:
        card_file.write_bytes(b"card")

    fanfare.logo = "logo.png"
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/logo")

    assert response.status_code == 204
    assert not logo_file.exists()
    assert not any(card_file.exists() for card_file in card_files)

    await async_session.refresh(fanfare)
    assert fanfare.logo is None


@pytest.mark.asyncio
async def test_delete_logo_when_none(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting the logo of a band that has none still succeeds."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/logo")

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_delete_logo_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot delete the logo."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/logo")

    assert response.status_code == 403


# --- Events CRUD ---


@pytest.mark.asyncio
async def test_create_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can create an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Summer Concert",
            "start_date": "2025-07-15T20:00:00",
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Summer Concert"
    assert data["id"] is not None


@pytest.mark.asyncio
async def test_create_event_with_event_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event can be created with a type."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Typed Event",
            "start_date": "2025-07-15T20:00:00",
            "event_type": "FESTIVAL",
        },
    )

    assert response.status_code == 201
    assert response.json()["event_type"] == "FESTIVAL"


@pytest.mark.asyncio
async def test_create_event_with_private_notes(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event can be created with private notes, and they are saved."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Private Event",
            "start_date": "2025-07-15T20:00:00",
            "private_notes": "Venue contact: 06 12 34 56 78",
        },
    )

    assert response.status_code == 201
    event = (
        await async_session.execute(
            select(Event).where(Event.id == UUID(response.json()["id"]))
        )
    ).scalar_one()
    assert event.private_notes == "Venue contact: 06 12 34 56 78"


@pytest.mark.asyncio
async def test_create_event_invalid_event_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unknown event type is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Bad Event",
            "start_date": "2025-07-15T20:00:00",
            "event_type": "NOT_A_TYPE",
        },
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_create_event_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot create an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Unauthorized",
            "start_date": "2025-07-15T20:00:00",
        },
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Board members only"


@pytest.mark.asyncio
async def test_list_events_upcoming(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The upcoming filter returns only future events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = EventFactory(
        fanfare_id=fanfare.id,
        name="Future Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    past = EventFactory(
        fanfare_id=fanfare.id,
        name="Past Event",
        start_date=datetime.now(UTC) - timedelta(days=7),
    )
    async_session.add_all([future, past])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 1
    assert data[0]["name"] == "Future Event"


@pytest.mark.asyncio
async def test_list_events_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The past filter returns only past events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = EventFactory(
        fanfare_id=fanfare.id,
        name="Future Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    past = EventFactory(
        fanfare_id=fanfare.id,
        name="Past Event",
        start_date=datetime.now(UTC) - timedelta(days=7),
    )
    async_session.add_all([future, past])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events?filter=past")

    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 1
    assert data[0]["name"] == "Past Event"


@pytest.mark.asyncio
async def test_list_events_imminent(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Imminent: the events going on and the ones starting within two days."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                name="Ongoing",
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            EventFactory(
                fanfare_id=fanfare.id,
                name="Tomorrow",
                start_date=now + timedelta(days=1),
            ),
            EventFactory(
                fanfare_id=fanfare.id,
                name="Later",
                start_date=now + timedelta(days=5),
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=imminent"
    )

    assert response.status_code == 200
    items = response.json()["items"]
    assert [e["name"] for e in items] == ["Ongoing", "Tomorrow"]
    # A timed event without an end is taken to last a day.
    assert datetime.fromisoformat(items[1]["ends_at"]) - datetime.fromisoformat(
        items[1]["start_date"]
    ) == timedelta(days=1)


@pytest.mark.asyncio
async def test_list_events_all(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The all filter returns both past and future events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    future = EventFactory(
        fanfare_id=fanfare.id,
        name="Future",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    past = EventFactory(
        fanfare_id=fanfare.id,
        name="Past",
        start_date=datetime.now(UTC) - timedelta(days=7),
    )
    async_session.add_all([future, past])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events?filter=all")

    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 2


@pytest.mark.asyncio
async def test_list_events_with_my_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The list shows my answer to each event, with no other instrument by default."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event With Status",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    data = response.json()["items"]
    assert data[0]["my_status"] == "PRESENT"
    assert data[0]["my_alternate_instrument_kind"] is None


@pytest.mark.asyncio
async def test_list_events_shows_the_instrument_of_my_answer_when_not_my_main_one(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A row names the instrument I answered with, unless it is my main one.
    It does so even when I do not come: the client decides what to show."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    drum = InstrumentFactory(fanfare_id=fanfare.id, kind="BASS_DRUM")
    async_session.add_all([trumpet, drum])
    await async_session.commit()
    musician.primary_instrument_id = trumpet.id
    soon = datetime.now(UTC) + timedelta(days=7)
    on_drum = EventFactory(fanfare_id=fanfare.id, name="On drum", start_date=soon)
    on_trumpet = EventFactory(
        fanfare_id=fanfare.id, name="On trumpet", start_date=soon + timedelta(days=1)
    )
    absent = EventFactory(
        fanfare_id=fanfare.id, name="Absent", start_date=soon + timedelta(days=2)
    )
    async_session.add_all([musician, on_drum, on_trumpet, absent])
    await async_session.commit()
    async_session.add_all(
        [
            AttendanceFactory(
                event_id=on_drum.id,
                musician_id=musician.id,
                alternate_instrument_id=drum.id,
            ),
            AttendanceFactory(
                event_id=on_trumpet.id,
                musician_id=musician.id,
                alternate_instrument_id=trumpet.id,
            ),
            AttendanceFactory(
                event_id=absent.id,
                musician_id=musician.id,
                status=AttendanceStatus.ABSENT,
                alternate_instrument_id=drum.id,
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events")

    assert response.status_code == 200
    kinds = {
        e["name"]: e["my_alternate_instrument_kind"] for e in response.json()["items"]
    }
    assert kinds == {"On drum": "BASS_DRUM", "On trumpet": None, "Absent": "BASS_DRUM"}


@pytest.mark.asyncio
async def test_list_events_without_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event I have not answered shows no answer in the list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="No Response",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    data = response.json()["items"]
    assert data[0]["my_status"] is None


@pytest.mark.asyncio
async def test_list_events_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pagination returns pages with next_cursor."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    events = [
        EventFactory(
            fanfare_id=fanfare.id,
            name=f"Event {i}",
            start_date=datetime.now(UTC) + timedelta(days=i + 1),
        )
        for i in range(25)
    ]
    async_session.add_all(events)
    await async_session.commit()

    # First page
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&limit=20"
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 20
    assert body["next_cursor"] is not None

    # Second page
    response2 = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&limit=20&cursor={body['next_cursor']}"
    )
    assert response2.status_code == 200
    body2 = response2.json()
    assert len(body2["items"]) == 5
    assert body2["next_cursor"] is None

    # No duplicates between pages
    page1_ids = {e["id"] for e in body["items"]}
    page2_ids = {e["id"] for e in body2["items"]}
    assert page1_ids.isdisjoint(page2_ids)


@pytest.mark.asyncio
async def test_list_events_pagination_custom_limit(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Custom limit works."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    events = [
        EventFactory(
            fanfare_id=fanfare.id,
            name=f"Event {i}",
            start_date=datetime.now(UTC) + timedelta(days=i + 1),
        )
        for i in range(10)
    ]
    async_session.add_all(events)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&limit=5"
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 5
    assert body["next_cursor"] is not None


@pytest.mark.asyncio
async def test_list_events_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Invalid cursor returns 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?cursor=invalid"
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_list_events_pagination_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pagination works for past events (descending order)."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    events = [
        EventFactory(
            fanfare_id=fanfare.id,
            name=f"Past {i}",
            start_date=datetime.now(UTC) - timedelta(days=i + 1),
        )
        for i in range(5)
    ]
    async_session.add_all(events)
    await async_session.commit()

    # First page
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=past&limit=3"
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 3
    assert body["next_cursor"] is not None

    # Second page
    response2 = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=past&limit=3&cursor={body['next_cursor']}"
    )
    assert response2.status_code == 200
    body2 = response2.json()
    assert len(body2["items"]) == 2
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_get_event_detail(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event details include the event fields and each answer with its musician."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Detail Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        location="City Hall",
        event_type=EventType.FESTIVAL,
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["event"]["name"] == "Detail Event"
    assert data["event"]["location"] == "City Hall"
    assert data["event"]["event_type"] == "FESTIVAL"
    assert len(data["attendances"]) == 1
    assert data["attendances"][0]["status"] == "PRESENT"
    assert data["attendances"][0]["musician_name"] == user.name


@pytest.mark.asyncio
async def test_get_event_private_notes_hidden_from_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board sees no private notes and cannot edit the event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
        private_notes="Venue contact: 06 12 34 56 78",
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["event"]["private_notes"] is None
    assert data["can_edit"] is False


@pytest.mark.asyncio
async def test_get_event_private_notes_visible_to_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board sees the private notes and can edit the event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
        private_notes="Venue contact: 06 12 34 56 78",
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["event"]["private_notes"] == "Venue contact: 06 12 34 56 78"
    assert data["can_edit"] is True


@pytest.mark.asyncio
async def test_get_event_private_notes_visible_to_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Organizing an event grants the note even off the board."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
        private_notes="Venue contact: 06 12 34 56 78",
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["event"]["private_notes"] == "Venue contact: 06 12 34 56 78"
    assert data["can_edit"] is True


async def _event_with_a_vegan_bandmate(session, fanfare):
    """An upcoming event and one other member of the band who eats vegan."""
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    eater = UserFactory(name="Vegan Bandmate", diet=Diet.VEGAN)
    session.add_all([event, eater])
    await session.commit()
    session.add(MusicianFactory(user_id=eater.id, fanfare_id=fanfare.id))
    await session.commit()
    return event


@pytest.mark.asyncio
async def test_event_diets_are_read_by_an_organizer_off_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The organizer is the one who calls the caterer, board seat or not."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = await _event_with_a_vegan_bandmate(async_session, fanfare)
    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    row = next(
        a
        for a in response.json()["attendances"]
        if a["musician_name"] == "Vegan Bandmate"
    )
    assert row["diet"] == "VEGAN"


@pytest.mark.asyncio
async def test_event_diets_are_read_by_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board runs every event of its band, so it reads every meal."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _event_with_a_vegan_bandmate(async_session, fanfare)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    row = next(
        a
        for a in response.json()["attendances"]
        if a["musician_name"] == "Vegan Bandmate"
    )
    assert row["diet"] == "VEGAN"


@pytest.mark.asyncio
async def test_event_diets_are_hidden_from_a_plain_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Everybody reads this page. What the others eat is not part of it."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = await _event_with_a_vegan_bandmate(async_session, fanfare)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    data = response.json()
    assert data["can_edit"] is False
    assert all(a["diet"] is None for a in data["attendances"])


@pytest.mark.asyncio
async def test_organizer_of_another_event_sees_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An organizer's reach stops at the events they organize."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    mine = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    other = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=8),
        private_notes="Not for you",
    )
    async_session.add_all([mine, other])
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=mine.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{other.id}")

    assert response.status_code == 200
    assert response.json()["event"]["private_notes"] is None

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{other.id}",
        json={"name": "Nope"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_get_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unknown event returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    from uuid import uuid4

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{uuid4()}")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can change an event's name and location."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Original Name",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Updated Name", "location": "New Place"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Updated Name"
    assert data["location"] == "New Place"


@pytest.mark.asyncio
async def test_update_event_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot edit an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Nope"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_update_event_by_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An organizer outside the board can edit the event, private notes included."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Original Name",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Updated Name", "private_notes": "Load in at 18:00"},
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Updated Name"

    await async_session.refresh(event)
    assert event.private_notes == "Load in at 18:00"


@pytest.mark.asyncio
async def test_update_event_by_an_organizer_set_aside_as_a_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Demoting somebody to guest is the only way this app has of setting them
    aside, and the EventOrganizer row outlives the membership. Being on the
    line-up is therefore checked when the permission is read, not trusted from
    the row."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    musician.role = MusicianRole.GUEST
    async_session.add(musician)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Updated Name"},
    )

    assert response.status_code == 403
    await async_session.refresh(event)
    assert event.name != "Updated Name"


@pytest.mark.asyncio
async def test_update_event_organizer_cannot_change_organizers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Naming organizers stays with the board: otherwise the permission would
    spread on its own."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"organizer_ids": []},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_update_event_private_notes(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sending null private notes clears them."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
        private_notes="Old note",
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"private_notes": None},
    )

    assert response.status_code == 200
    await async_session.refresh(event)
    assert event.private_notes is None


@pytest.mark.asyncio
async def test_update_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing an unknown event returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    from uuid import uuid4

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}",
        json={"name": "Nope"},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can delete an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="To Delete",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )

    assert response.status_code == 204

    result = await async_session.execute(select(Event).where(Event.id == event.id))
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_delete_event_keeps_its_expenses(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
):
    """The claims of a deleted event stay, with their receipts, so the money
    paid back stays in the accounts. They lose the event and keep its day, in
    the default time zone: 22:30 UTC is already the next day in Paris."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime(2099, 6, 1, 22, 30, tzinfo=UTC)
    )
    async_session.add(event)
    await async_session.commit()
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()
    receipt = ExpenseAttachmentFactory(expense_id=expense.id, filename="receipt.pdf")
    async_session.add(receipt)
    await async_session.commit()
    (private_storage_dir / "receipt.pdf").write_bytes(b"%PDF-1.4")

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )

    assert response.status_code == 204
    await async_session.refresh(expense)
    assert expense.event_id is None
    assert expense.spent_on == date(2099, 6, 2)
    assert (private_storage_dir / "receipt.pdf").exists()


@pytest.mark.asyncio
async def test_delete_event_cascades_attendances(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an event also deletes its answers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Cascade Test",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )
    assert response.status_code == 204

    result = await async_session.execute(
        select(Attendance).where(Attendance.event_id == event.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_delete_event_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot delete an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an unknown event returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    from uuid import uuid4

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/events/{uuid4()}")

    assert response.status_code == 404


# --- ICS Export ---


@pytest.mark.asyncio
async def test_export_event_ics(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event exports as an inline iCalendar file with its name and location."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Export Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        location="City Hall",
        event_type=EventType.FESTIVAL,
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/export.ics"
    )

    assert response.status_code == 200
    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    assert "content-disposition" not in response.headers
    body = response.text
    assert "VCALENDAR" in body
    assert "Export Event" in body
    assert "City Hall" in body


@pytest.mark.asyncio
async def test_export_event_ics_speaks_the_reader_language(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An exported event with no name is called by its type, in the reader's
    language."""
    fanfare, user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    user.locale = "fr"
    event = EventFactory(
        fanfare_id=fanfare.id,
        name=None,
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.REHEARSAL,
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/export.ics"
    )

    assert "SUMMARY:Répétition" in response.text


@pytest.mark.asyncio
async def test_export_event_ics_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Exporting an unknown event returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    from uuid import uuid4

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/export.ics"
    )

    assert response.status_code == 404


# --- Attendance ---


@pytest.mark.asyncio
async def test_set_attendance_create(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can answer an event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "PRESENT"
    assert data["musician_id"] == str(musician.id)


@pytest.mark.asyncio
async def test_set_attendance_not_answered_deletes(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member who takes back their answer has no answer left, as when the
    board clears it: the event counts as unanswered again."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()
    attendance = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status=AttendanceStatus.PRESENT
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "musician_id": str(musician.id),
        "status": "NOT_ANSWERED",
    }
    result = await async_session.execute(
        select(Attendance).where(
            Attendance.event_id == event.id, Attendance.musician_id == musician.id
        )
    )
    assert result.scalar_one_or_none() is None
    badges = await test_client.get("/api/auth/badge-counts")
    assert badges.json()[fanfare.slug]["unanswered_events"] == 1


@pytest.mark.asyncio
async def test_set_attendance_not_answered_without_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Taking back an answer never given stores nothing."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    result = await async_session.execute(
        select(Attendance).where(Attendance.event_id == event.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_set_attendance_update(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can change their answer, and the same record is updated."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "ABSENT"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ABSENT"
    assert data["id"] == str(attendance.id)


@pytest.mark.asyncio
async def test_set_attendance_with_alternate_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member can answer with another instrument than their main one."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(instrument)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "alternate_instrument_id": str(instrument.id)},
    )

    assert response.status_code == 200
    assert response.json()["alternate_instrument_id"] == str(instrument.id)


@pytest.mark.asyncio
async def test_set_attendance_invalid_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Answering with an instrument the band does not have is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    from uuid import uuid4

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "alternate_instrument_id": str(uuid4())},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid instrument"


@pytest.mark.asyncio
async def test_set_attendance_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Answering an unknown event returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    from uuid import uuid4

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attendance",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 404


# --- Board Attendance ---


@pytest.mark.asyncio
async def test_board_set_attendance_create(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can create attendance for another musician."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "PRESENT"
    assert data["musician_id"] == str(target_musician.id)


@pytest.mark.asyncio
@pytest.mark.parametrize(("days", "expected"), [(7, 404), (-7, 200)])
async def test_board_answers_for_a_member_who_left_only_in_the_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, days, expected
):
    """Leaving takes a member's answers to the events to come, and the board
    cannot put one back; the past, which says who was there, stays open."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()
    gone = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC) - timedelta(days=30),
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=days)
    )
    async_session.add_all([gone, event])
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{gone.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == expected


@pytest.mark.asyncio
async def test_board_set_attendance_update(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can update existing attendance for another musician."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=target_musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "ABSENT"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ABSENT"
    assert data["id"] == str(attendance.id)


@pytest.mark.asyncio
async def test_board_set_attendance_with_alternate_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can set alternate instrument for another musician."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(instrument)
    await async_session.commit()

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "PRESENT", "alternate_instrument_id": str(instrument.id)},
    )

    assert response.status_code == 200
    assert response.json()["alternate_instrument_id"] == str(instrument.id)


@pytest.mark.asyncio
async def test_board_set_attendance_invalid_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Invalid alternate instrument returns 400."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    from uuid import uuid4

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "PRESENT", "alternate_instrument_id": str(uuid4())},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid instrument"


@pytest.mark.asyncio
async def test_board_set_attendance_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot set attendance for another musician."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_board_set_attendance_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member gets 404 for non-existent event."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    from uuid import uuid4

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attendance/{target_musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Event not found"


@pytest.mark.asyncio
async def test_board_set_attendance_musician_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member gets 404 for non-existent musician."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    from uuid import uuid4

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{uuid4()}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Musician not found"


@pytest.mark.asyncio
async def test_board_set_attendance_musician_other_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member gets 404 for musician from another fanfare."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    other_fanfare = FanfareFactory()
    other_user = UserFactory()
    async_session.add_all([other_fanfare, other_user])
    await async_session.commit()

    other_musician = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=other_fanfare.id,
    )
    async_session.add(other_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{other_musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Musician not found"


@pytest.mark.asyncio
async def test_board_set_attendance_not_answered_deletes(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting NOT_ANSWERED deletes the existing attendance record."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=target_musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "NOT_ANSWERED"

    # Verify record was deleted
    result = await async_session.execute(
        select(Attendance).where(Attendance.id == attendance.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_board_set_attendance_not_answered_no_record(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting NOT_ANSWERED when no record exists is a no-op."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "NOT_ANSWERED"


# --- Event detail includes non-respondents ---


@pytest.mark.asyncio
async def test_event_detail_includes_non_respondents(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail includes all active musicians, even those who haven't responded."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    other_user = UserFactory(name="Other Person")
    async_session.add(other_user)
    await async_session.commit()

    other_musician = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(other_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Only the first musician responds
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=musician.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert len(data["attendances"]) == 2
    statuses = {a["musician_id"]: a["status"] for a in data["attendances"]}
    assert statuses[str(musician.id)] == "PRESENT"
    assert statuses[str(other_musician.id)] == "NOT_ANSWERED"


@pytest.mark.asyncio
async def test_event_detail_excludes_pending_musicians(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail excludes pending musicians from attendances list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pending_user = UserFactory()
    async_session.add(pending_user)
    await async_session.commit()

    InvitationFactory(
        user_id=pending_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(pending_user)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    # Only the active musician, not the pending one
    assert len(data["attendances"]) == 1
    assert data["attendances"][0]["musician_id"] == str(musician.id)


# --- Avatar in event detail ---


@pytest.mark.asyncio
async def test_event_detail_includes_avatar(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail attendances include avatar URL."""
    user = UserFactory(avatar="avatar-user1.png")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert len(data["attendances"]) == 1
    assert data["attendances"][0]["avatar"] == "/uploads/avatar-user1.png"


@pytest.mark.asyncio
async def test_event_detail_avatar_null_when_missing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail attendances have null avatar when user has no avatar."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert len(data["attendances"]) == 1
    assert data["attendances"][0]["avatar"] is None


# --- Auth edge cases ---


@pytest.mark.asyncio
async def test_not_a_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Authenticated user who is not a member of the fanfare gets 403."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events")
    assert response.status_code == 403


# --- Playability ---


async def _add_musician_with_instrument(
    session: AsyncSession,
    fanfare,
    instrument,
):
    """Create a user + musician linked to an instrument."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    session.add(musician)
    await session.commit()
    return musician


@pytest.mark.asyncio
async def test_playability_playable(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """All pupitres meet minimum_required → playable."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add_all([trumpet, tuba])
    await async_session.commit()

    async_session.add_all(
        [
            PupitreFactory(
                fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=2
            ),
            PupitreFactory(
                fanfare_id=fanfare.id, instrument_id=tuba.id, minimum_required=1
            ),
        ]
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Playable Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # 2 trumpet players PRESENT, 1 tuba PRESENT
    m1 = await _add_musician_with_instrument(async_session, fanfare, trumpet)
    m2 = await _add_musician_with_instrument(async_session, fanfare, trumpet)
    m3 = await _add_musician_with_instrument(async_session, fanfare, tuba)
    async_session.add_all(
        [
            AttendanceFactory(
                event_id=event.id, musician_id=m1.id, status=AttendanceStatus.PRESENT
            ),
            AttendanceFactory(
                event_id=event.id, musician_id=m2.id, status=AttendanceStatus.PRESENT
            ),
            AttendanceFactory(
                event_id=event.id, musician_id=m3.id, status=AttendanceStatus.PRESENT
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"]["status"] == "playable"
    assert len(data["playability"]["pupitres"]) == 2
    for p in data["playability"]["pupitres"]:
        assert p["status"] == "playable"


@pytest.mark.asyncio
async def test_playability_uncertain(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Present < minimum but present + maybe >= minimum → uncertain."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(tuba)
    await async_session.commit()

    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=tuba.id, minimum_required=2
        ),
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Uncertain Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    m1 = await _add_musician_with_instrument(async_session, fanfare, tuba)
    m2 = await _add_musician_with_instrument(async_session, fanfare, tuba)
    async_session.add_all(
        [
            AttendanceFactory(
                event_id=event.id, musician_id=m1.id, status=AttendanceStatus.PRESENT
            ),
            AttendanceFactory(
                event_id=event.id, musician_id=m2.id, status=AttendanceStatus.MAYBE
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"]["status"] == "uncertain"
    p = data["playability"]["pupitres"][0]
    assert p["present_count"] == 1
    assert p["maybe_count"] == 1
    assert p["status"] == "uncertain"


@pytest.mark.asyncio
async def test_playability_not_playable(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Present + maybe < minimum → not_playable."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()

    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=3
        ),
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Not Playable Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    m1 = await _add_musician_with_instrument(async_session, fanfare, trumpet)
    async_session.add(
        AttendanceFactory(
            event_id=event.id, musician_id=m1.id, status=AttendanceStatus.PRESENT
        ),
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"]["status"] == "not_playable"
    assert data["playability"]["pupitres"][0]["status"] == "not_playable"


@pytest.mark.asyncio
async def test_playability_no_pupitres(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """No pupitres configured → playability is null."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="No Pupitres Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"] is None


@pytest.mark.asyncio
async def test_invalid_session(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cookie with session_id not in Redis returns 401 Invalid session."""
    test_client.cookies.set(SESSION_COOKIE, "nonexistent-session-id")

    response = await test_client.get("/api/fanfare/anything/events")

    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid session"


@pytest.mark.asyncio
async def test_user_not_found_in_db(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Session points to a user_id that no longer exists in DB."""
    from uuid import uuid4

    ghost_user_id = uuid4()
    session_id = await create_session(fake_redis, ghost_user_id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/fanfare/anything/events")

    assert response.status_code == 401
    assert response.json()["detail"] == "User not found"


@pytest.mark.asyncio
async def test_list_events_empty(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Listing events on a fanfare with no events returns an empty list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_playability_musician_without_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician with no primary_instrument and no alternate is ignored in playability."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()

    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=1
        ),
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Musician without any instrument attends as PRESENT
    no_instrument_user = UserFactory()
    async_session.add(no_instrument_user)
    await async_session.commit()
    no_instrument_musician = MusicianFactory(
        user_id=no_instrument_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=None,
    )
    async_session.add(no_instrument_musician)
    await async_session.commit()

    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=no_instrument_musician.id,
            status=AttendanceStatus.PRESENT,
        ),
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"]["pupitres"][0]["present_count"] == 0


@pytest.mark.asyncio
async def test_playability_absent_not_counted(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """ABSENT attendance for a matching instrument is not counted."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()

    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=1
        ),
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    m1 = await _add_musician_with_instrument(async_session, fanfare, trumpet)
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=m1.id,
            status=AttendanceStatus.ABSENT,
        ),
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    p = data["playability"]["pupitres"][0]
    assert p["present_count"] == 0
    assert p["maybe_count"] == 0
    assert p["status"] == "not_playable"


@pytest.mark.asyncio
async def test_playability_alternate_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Alternate instrument overrides primary for playability calculation."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add_all([trumpet, tuba])
    await async_session.commit()

    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=tuba.id, minimum_required=1
        ),
    )
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Alternate Instrument Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Musician is a trumpet player but plays tuba for this event
    m1 = await _add_musician_with_instrument(async_session, fanfare, trumpet)
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=m1.id,
            status=AttendanceStatus.PRESENT,
            alternate_instrument_id=tuba.id,
        ),
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["playability"]["status"] == "playable"
    p = data["playability"]["pupitres"][0]
    assert p["instrument_kind"] == "TUBA"
    assert p["present_count"] == 1


# --- Fanfare deletion ---


@pytest.mark.asyncio
async def test_request_deletion(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can request fanfare deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/request-deletion")

    assert response.status_code == 200
    data = response.json()
    await async_session.refresh(fanfare)
    assert fanfare.deletion_requested_at is not None
    due = fanfare.deletion_requested_at + timedelta(
        days=settings.fanfare_deletion_grace_days
    )
    # Compared as an instant, not as text: the field is a real datetime, so the
    # wire form is Pydantic's `Z` rather than isoformat's `+00:00`.
    assert datetime.fromisoformat(data["deletion_scheduled_for"]) == due


@pytest.mark.asyncio
async def test_request_deletion_cancels_the_subscription(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band on its way out pays no more. Nothing was paid yet, so the
    subscription ends now."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=1,
        next_due_on=date(2027, 7, 1),
    )
    async_session.add(subscription)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/request-deletion")

    assert response.status_code == 200
    await async_session.refresh(subscription)
    assert subscription.status is SubscriptionStatus.ENDED


@pytest.mark.asyncio
async def test_request_deletion_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot request deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/request-deletion")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_request_deletion_already_requested(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot request deletion twice."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/request-deletion")

    assert response.status_code == 409


@pytest.mark.asyncio
async def test_cancel_deletion(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can cancel a pending deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/cancel-deletion")

    assert response.status_code == 200
    await async_session.refresh(fanfare)
    assert fanfare.deletion_requested_at is None


@pytest.mark.asyncio
async def test_cancel_deletion_resumes_the_subscription(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch: pytest.MonkeyPatch,
):
    """The payments the deletion request stopped go on again."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    now = datetime.now(UTC)
    fanfare.created_at = now - timedelta(days=365)
    fanfare.deletion_requested_at = now
    subscription = Subscription(
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        rhythm=Rhythm.MONTHLY,
        amount_cents=1000,
        anchor_day=1,
        next_due_on=(now + timedelta(days=20)).date(),
        status=SubscriptionStatus.ACTIVE,
        cancelled_at=now,
        end_reason=EndReason.BAND_DELETED,
    )
    async_session.add_all([fanfare, subscription])
    await async_session.flush()
    cover = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.SUBSCRIPTION,
        starts_at=now - timedelta(days=10),
        ends_at=now + timedelta(days=20),
        subscription_id=subscription.id,
    )
    async_session.add(cover)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/cancel-deletion")

    assert response.status_code == 200
    await async_session.refresh(subscription)
    await async_session.refresh(cover)
    assert subscription.cancelled_at is None
    assert cover.ends_at is None


@pytest.mark.asyncio
async def test_cancel_deletion_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot cancel deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/cancel-deletion")

    # Non-board is blocked by the dependency (fanfare scheduled for deletion)
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_cancel_deletion_none_pending(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot cancel deletion when none is pending."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/cancel-deletion")

    assert response.status_code == 409


@pytest.mark.asyncio
async def test_cancel_deletion_non_board_no_deletion(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member gets 403 even when no deletion is pending."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/cancel-deletion")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_deleted_fanfare_blocks_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board members cannot access a fanfare scheduled for deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 403
    assert "scheduled for deletion" in response.json()["detail"]


@pytest.mark.asyncio
async def test_deleted_fanfare_allows_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board members can still access a fanfare scheduled for deletion."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.deletion_requested_at = datetime.now(UTC)
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfare"]["deletion_scheduled_for"] is not None


@pytest.mark.asyncio
async def test_fanfare_info_deletion_scheduled_for_is_null_by_default(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band nobody is deleting has no date to show."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    assert response.json()["fanfare"]["deletion_scheduled_for"] is None


# --- Left musician in event detail ---


@pytest.mark.asyncio
async def test_event_detail_left_musician_with_attendance(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Left musician with attendance record appears with has_left=True, avatar=None."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    left_user = UserFactory(name="Left Person", avatar="left-avatar.png")
    async_session.add(left_user)
    await async_session.commit()

    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(left_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event With Left",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=left_musician.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    left_att = [a for a in data["attendances"] if a["has_left"]]
    assert len(left_att) == 1
    assert left_att[0]["musician_name"] == "Left Person"
    assert left_att[0]["avatar"] is None
    assert left_att[0]["status"] == "PRESENT"


@pytest.mark.asyncio
async def test_event_detail_hides_the_contact_of_a_departed_attendee(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sharing was consent to being reachable while in the band. The board is
    the viewer that bypasses the sharing flags, so it is the one to check."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    left_user = UserFactory(
        name="Left Person", email="left@example.com", phone="+33600000009"
    )
    async_session.add(left_user)
    await async_session.commit()

    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        share_email=True,
        share_phone=True,
        left_at=datetime.now(UTC),
    )
    async_session.add(left_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=left_musician.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200

    left_att = [a for a in response.json()["attendances"] if a["has_left"]]
    assert len(left_att) == 1
    # The name stays: the event has to say who answered.
    assert left_att[0]["musician_name"] == "Left Person"
    assert left_att[0]["email"] is None
    assert left_att[0]["phone"] is None


@pytest.mark.asyncio
async def test_event_detail_hides_the_contact_of_a_departed_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Naming an organizer requires an active membership, but the row survives
    the departure — the organizer list used to hand out their details forever."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    left_user = UserFactory(
        name="Gone Organizer",
        email="gone@example.com",
        phone="+33600000008",
        avatar="gone.png",
    )
    async_session.add(left_user)
    await async_session.commit()

    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(left_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(
        EventOrganizerFactory(event_id=event.id, musician_id=left_musician.id)
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200

    organizer = response.json()["organizers"][0]
    assert organizer["name"] == "Gone Organizer"
    assert organizer["has_left"] is True
    assert organizer["email"] is None
    assert organizer["phone"] is None
    assert organizer["avatar"] is None


@pytest.mark.asyncio
async def test_event_detail_left_musician_without_attendance(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Left musician without attendance record does NOT appear."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    left_user = UserFactory(name="Left No Attendance")
    async_session.add(left_user)
    await async_session.commit()

    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(left_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    musician_ids = [a["musician_id"] for a in data["attendances"]]
    assert str(left_musician.id) not in musician_ids


# --- Confirmation status ---


@pytest.mark.asyncio
async def test_create_event_default_confirmation_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Created events default to PENDING confirmation status."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={"name": "New Event", "start_date": "2025-07-15T20:00:00"},
    )

    assert response.status_code == 201
    assert response.json()["confirmation_status"] == "PENDING"


@pytest.mark.asyncio
async def test_update_event_confirmation_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can update confirmation status via PATCH."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"confirmation_status": "CONFIRMED"},
    )

    assert response.status_code == 200
    assert response.json()["confirmation_status"] == "CONFIRMED"

    # Transition to CANCELLED
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"confirmation_status": "CANCELLED"},
    )

    assert response.status_code == 200
    assert response.json()["confirmation_status"] == "CANCELLED"

    # Back to PENDING
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"confirmation_status": "PENDING"},
    )

    assert response.status_code == 200
    assert response.json()["confirmation_status"] == "PENDING"


@pytest.mark.asyncio
async def test_update_confirmation_status_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board members cannot update confirmation status."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"confirmation_status": "CONFIRMED"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_list_events_status_filter_default_excludes_cancelled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Default status filter returns PENDING and CONFIRMED, excludes CANCELLED."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        confirmation_status="PENDING",
    )
    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed Event",
        start_date=datetime.now(UTC) + timedelta(days=8),
        confirmation_status="CONFIRMED",
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        name="Cancelled Event",
        start_date=datetime.now(UTC) + timedelta(days=9),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([pending, confirmed, cancelled])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert "Pending Event" in names
    assert "Confirmed Event" in names
    assert "Cancelled Event" not in names


@pytest.mark.asyncio
async def test_list_events_status_filter_pending_only(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Status filter can select only PENDING events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending",
        start_date=datetime.now(UTC) + timedelta(days=7),
        confirmation_status="PENDING",
    )
    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed",
        start_date=datetime.now(UTC) + timedelta(days=8),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([pending, confirmed])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&status=PENDING"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Pending"}


@pytest.mark.asyncio
async def test_list_events_status_filter_confirmed_only(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Status filter can select only CONFIRMED events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending",
        start_date=datetime.now(UTC) + timedelta(days=7),
        confirmation_status="PENDING",
    )
    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed",
        start_date=datetime.now(UTC) + timedelta(days=8),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([pending, confirmed])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&status=CONFIRMED"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Confirmed"}


@pytest.mark.asyncio
async def test_list_events_status_filter_all_statuses(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Status filter with all three values returns everything."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    pending = EventFactory(
        fanfare_id=fanfare.id,
        name="Pending",
        start_date=datetime.now(UTC) + timedelta(days=7),
        confirmation_status="PENDING",
    )
    confirmed = EventFactory(
        fanfare_id=fanfare.id,
        name="Confirmed",
        start_date=datetime.now(UTC) + timedelta(days=8),
        confirmation_status="CONFIRMED",
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        name="Cancelled",
        start_date=datetime.now(UTC) + timedelta(days=9),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([pending, confirmed, cancelled])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&status=PENDING,CONFIRMED,CANCELLED"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Pending", "Confirmed", "Cancelled"}


@pytest.mark.asyncio
async def test_list_events_event_type_filter_single(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event type filter returns only events of that type."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    festival = EventFactory(
        fanfare_id=fanfare.id,
        name="Festival Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.FESTIVAL,
    )
    rehearsal = EventFactory(
        fanfare_id=fanfare.id,
        name="Rehearsal Event",
        start_date=datetime.now(UTC) + timedelta(days=8),
        event_type=EventType.REHEARSAL,
    )
    async_session.add_all([festival, rehearsal])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&event_type=FESTIVAL"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Festival Event"}


@pytest.mark.asyncio
async def test_list_events_event_type_filter_multiple(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event type filter with multiple values returns events of all those types."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    festival = EventFactory(
        fanfare_id=fanfare.id,
        name="Festival Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.FESTIVAL,
    )
    rehearsal = EventFactory(
        fanfare_id=fanfare.id,
        name="Rehearsal Event",
        start_date=datetime.now(UTC) + timedelta(days=8),
        event_type=EventType.REHEARSAL,
    )
    volunteer = EventFactory(
        fanfare_id=fanfare.id,
        name="Volunteer Event",
        start_date=datetime.now(UTC) + timedelta(days=9),
        event_type=EventType.VOLUNTEER,
    )
    async_session.add_all([festival, rehearsal, volunteer])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&event_type=FESTIVAL,REHEARSAL"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Festival Event", "Rehearsal Event"}


@pytest.mark.asyncio
async def test_list_events_event_type_filter_excludes_untyped(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """When event_type is set, events without a type are excluded."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    typed = EventFactory(
        fanfare_id=fanfare.id,
        name="Typed Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.FESTIVAL,
    )
    untyped = EventFactory(
        fanfare_id=fanfare.id,
        name="Untyped Event",
        start_date=datetime.now(UTC) + timedelta(days=8),
    )
    async_session.add_all([typed, untyped])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&event_type=FESTIVAL"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Typed Event"}


@pytest.mark.asyncio
async def test_list_events_no_event_type_filter_shows_all(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Without event_type filter, all events are returned including untyped."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    typed = EventFactory(
        fanfare_id=fanfare.id,
        name="Typed Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.FESTIVAL,
    )
    untyped = EventFactory(
        fanfare_id=fanfare.id,
        name="Untyped Event",
        start_date=datetime.now(UTC) + timedelta(days=8),
    )
    async_session.add_all([typed, untyped])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert "Typed Event" in names
    assert "Untyped Event" in names


@pytest.mark.asyncio
async def test_list_events_event_type_filter_ignores_invalid_values(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Invalid values in event_type are silently ignored."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Festival Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        event_type=EventType.FESTIVAL,
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=upcoming&event_type=FESTIVAL,not-a-type,"
    )

    assert response.status_code == 200
    names = {e["name"] for e in response.json()["items"]}
    assert names == {"Festival Event"}


@pytest.mark.asyncio
async def test_event_detail_includes_confirmation_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail response includes confirmation_status."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
        confirmation_status="CONFIRMED",
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    assert response.json()["event"]["confirmation_status"] == "CONFIRMED"


# --- Attendance comment ---


@pytest.mark.asyncio
async def test_set_attendance_with_comment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician can set attendance with a comment."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "comment": "I'll bring the bass drum"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "PRESENT"
    assert data["comment"] == "I'll bring the bass drum"


@pytest.mark.asyncio
async def test_set_attendance_comment_persists_on_status_change(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Comment persists when status changes and comment is re-sent."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Set PRESENT with comment
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "comment": "Bringing my tuba"},
    )

    # Change to MAYBE, re-send same comment
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "MAYBE", "comment": "Bringing my tuba"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "MAYBE"
    assert response.json()["comment"] == "Bringing my tuba"


@pytest.mark.asyncio
async def test_set_attendance_clear_comment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sending null comment clears it."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Set with comment
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "comment": "Some note"},
    )

    # Clear comment
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT", "comment": None},
    )

    assert response.status_code == 200
    assert response.json()["comment"] is None


@pytest.mark.asyncio
async def test_set_attendance_without_comment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Comment defaults to null when not provided."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert response.json()["comment"] is None


@pytest.mark.asyncio
async def test_set_attendance_preserves_fields_when_only_status_sent(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sending only status preserves existing comment and alternate_instrument_id."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(instrument)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Set attendance with comment and alternate instrument
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={
            "status": "PRESENT",
            "comment": "I'll bring the bass drum",
            "alternate_instrument_id": str(instrument.id),
        },
    )

    # Update only status — comment and instrument should be preserved
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "MAYBE"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "MAYBE"
    assert data["comment"] == "I'll bring the bass drum"
    assert data["alternate_instrument_id"] == str(instrument.id)


@pytest.mark.asyncio
async def test_board_set_attendance_preserves_fields_when_only_status_sent(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board: sending only status preserves existing comment and alternate_instrument_id."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(instrument)
    await async_session.commit()

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Set attendance with comment and alternate instrument
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={
            "status": "PRESENT",
            "comment": "Bringing my tuba",
            "alternate_instrument_id": str(instrument.id),
        },
    )

    # Update only status — comment and instrument should be preserved
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "MAYBE"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "MAYBE"
    assert data["comment"] == "Bringing my tuba"
    assert data["alternate_instrument_id"] == str(instrument.id)


@pytest.mark.asyncio
async def test_set_attendance_update_with_explicit_fields(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Explicitly sending alternate_instrument_id and comment on update overwrites them."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    instrument2 = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add_all([instrument, instrument2])
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Create attendance with instrument and comment
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={
            "status": "PRESENT",
            "comment": "Original comment",
            "alternate_instrument_id": str(instrument.id),
        },
    )

    # Update with different instrument and comment
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={
            "status": "MAYBE",
            "comment": "New comment",
            "alternate_instrument_id": str(instrument2.id),
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "MAYBE"
    assert data["comment"] == "New comment"
    assert data["alternate_instrument_id"] == str(instrument2.id)


@pytest.mark.asyncio
async def test_board_set_attendance_update_with_explicit_fields(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board: explicitly sending fields on update overwrites them."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    instrument2 = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add_all([instrument, instrument2])
    await async_session.commit()

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Create attendance with instrument and comment
    await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={
            "status": "PRESENT",
            "comment": "Original",
            "alternate_instrument_id": str(instrument.id),
        },
    )

    # Update with different values
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={
            "status": "MAYBE",
            "comment": "Updated",
            "alternate_instrument_id": str(instrument2.id),
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "MAYBE"
    assert data["comment"] == "Updated"
    assert data["alternate_instrument_id"] == str(instrument2.id)


@pytest.mark.asyncio
async def test_board_set_own_attendance_skips_notification(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member setting their own attendance does not trigger notification."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{board_musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "PRESENT"


@pytest.mark.asyncio
async def test_event_detail_includes_comment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail attendances include comments."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
        comment="Arriving late",
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    att = data["attendances"][0]
    assert att["comment"] == "Arriving late"


@pytest.mark.asyncio
async def test_event_detail_comment_null_when_not_set(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-respondent musicians have null comment in event detail."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["attendances"][0]["comment"] is None


@pytest.mark.asyncio
async def test_board_set_attendance_with_comment(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member can set attendance with comment for another musician."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()

    target_musician = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(target_musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target_musician.id}",
        json={"status": "PRESENT", "comment": "Board note"},
    )

    assert response.status_code == 200
    assert response.json()["comment"] == "Board note"


@pytest.mark.asyncio
async def test_event_detail_navigation_ids(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail includes previous and next event IDs."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event1 = EventFactory(
        fanfare_id=fanfare.id,
        name="First",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    event2 = EventFactory(
        fanfare_id=fanfare.id,
        name="Second",
        start_date=datetime.now(UTC) + timedelta(days=2),
    )
    event3 = EventFactory(
        fanfare_id=fanfare.id,
        name="Third",
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([event1, event2, event3])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event2.id}")
    assert response.status_code == 200
    data = response.json()

    assert data["previous_event_id"] == str(event1.id)
    assert data["next_event_id"] == str(event3.id)


@pytest.mark.asyncio
async def test_event_detail_navigation_first_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """First event has no previous_event_id."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event1 = EventFactory(
        fanfare_id=fanfare.id,
        name="First",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    event2 = EventFactory(
        fanfare_id=fanfare.id,
        name="Second",
        start_date=datetime.now(UTC) + timedelta(days=2),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event1.id}")
    data = response.json()

    assert data["previous_event_id"] is None
    assert data["next_event_id"] == str(event2.id)


@pytest.mark.asyncio
async def test_event_detail_navigation_last_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Last event has no next_event_id."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event1 = EventFactory(
        fanfare_id=fanfare.id,
        name="First",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    event2 = EventFactory(
        fanfare_id=fanfare.id,
        name="Second",
        start_date=datetime.now(UTC) + timedelta(days=2),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event2.id}")
    data = response.json()

    assert data["previous_event_id"] == str(event1.id)
    assert data["next_event_id"] is None


@pytest.mark.asyncio
async def test_event_detail_navigation_skips_cancelled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Navigation IDs skip cancelled events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event1 = EventFactory(
        fanfare_id=fanfare.id,
        name="First",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        name="Cancelled",
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="CANCELLED",
    )
    event3 = EventFactory(
        fanfare_id=fanfare.id,
        name="Third",
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([event1, cancelled, event3])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event1.id}")
    data = response.json()

    assert data["next_event_id"] == str(event3.id)


@pytest.mark.asyncio
async def test_event_detail_navigation_single_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Single event has no navigation IDs."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Only",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    data = response.json()

    assert data["previous_event_id"] is None
    assert data["next_event_id"] is None


# --- Event organizers ---


@pytest.mark.asyncio
async def test_create_event_default_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating an event without organizer_ids defaults to the creator."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={"name": "Default Organizer", "start_date": "2025-07-15T20:00:00"},
    )
    assert response.status_code == 201
    event_id = UUID(response.json()["id"])

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event_id)
    )
    organizers = result.scalars().all()
    assert len(organizers) == 1
    assert organizers[0].musician_id == musician.id


@pytest.mark.asyncio
async def test_create_event_with_organizer_ids(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating an event with explicit organizer_ids sets those organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    user2 = UserFactory()
    async_session.add(user2)
    await async_session.commit()

    musician2 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user2.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(musician2)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Two Organizers",
            "start_date": "2025-07-15T20:00:00",
            "organizer_ids": [str(musician.id), str(musician2.id)],
        },
    )
    assert response.status_code == 201
    event_id = UUID(response.json()["id"])

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event_id)
    )
    organizers = result.scalars().all()
    assert len(organizers) == 2
    organizer_musician_ids = {c.musician_id for c in organizers}
    assert organizer_musician_ids == {musician.id, musician2.id}


@pytest.mark.asyncio
async def test_create_event_invalid_organizer_id(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating an event with a nonexistent organizer_id returns 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    from uuid import uuid4

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Bad Organizer",
            "start_date": "2025-07-15T20:00:00",
            "organizer_ids": [str(uuid4())],
        },
    )
    assert response.status_code == 400
    assert "Invalid organizer IDs" in response.json()["detail"]


@pytest.mark.asyncio
async def test_create_event_non_board_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating an event with a non-board musician as organizer succeeds."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    user2 = UserFactory()
    async_session.add(user2)
    await async_session.commit()

    non_board = MusicianFactory(user_id=user2.id, fanfare_id=fanfare.id)
    async_session.add(non_board)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Non Board Organizer",
            "start_date": "2025-07-15T20:00:00",
            "organizer_ids": [str(non_board.id)],
        },
    )
    assert response.status_code == 201
    event_id = response.json()["id"]
    detail = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{event_id}",
    )
    organizers = detail.json()["organizers"]
    assert len(organizers) == 1
    assert organizers[0]["musician_id"] == str(non_board.id)


@pytest.mark.asyncio
async def test_get_event_includes_organizers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail includes organizers with name and avatar."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Organizer Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    data = response.json()

    assert len(data["organizers"]) == 1
    assert data["organizers"][0]["musician_id"] == str(musician.id)
    assert data["organizers"][0]["name"] == user.name
    assert data["organizers"][0]["has_left"] is False
    assert data["organizers"][0]["avatar"] is None


@pytest.mark.asyncio
async def test_get_event_organizers_with_avatar(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event organizers include avatar URL when set."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    user.avatar = "avatar-test.jpg"
    async_session.add(user)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Avatar Organizer",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    data = response.json()
    assert data["organizers"][0]["avatar"] == "/uploads/avatar-test.jpg"


@pytest.mark.asyncio
async def test_update_event_replace_organizers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """PATCH with organizer_ids replaces existing organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    user2 = UserFactory()
    async_session.add(user2)
    await async_session.commit()

    musician2 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user2.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(musician2)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Replace Organizers",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"organizer_ids": [str(musician2.id)]},
    )
    assert response.status_code == 200

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event.id)
    )
    organizers = result.scalars().all()
    assert len(organizers) == 1
    assert organizers[0].musician_id == musician2.id


@pytest.mark.asyncio
async def test_update_event_without_organizer_ids_keeps_existing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """PATCH without organizer_ids field keeps existing organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Keep Organizers",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"name": "Renamed Event"},
    )
    assert response.status_code == 200

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event.id)
    )
    organizers = result.scalars().all()
    assert len(organizers) == 1
    assert organizers[0].musician_id == musician.id


@pytest.mark.asyncio
async def test_update_event_empty_organizer_ids(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """PATCH with organizer_ids=[] clears all organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Clear Organizers",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"organizer_ids": []},
    )
    assert response.status_code == 200

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event.id)
    )
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_delete_event_cascades_organizers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an event cascades to organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Cascade Organizers",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    organizer = EventOrganizerFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(organizer)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )
    assert response.status_code == 204

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_create_event_empty_organizer_ids(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating an event with organizer_ids=[] creates no organizers."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "No Organizers",
            "start_date": "2025-07-15T20:00:00",
            "organizer_ids": [],
        },
    )
    assert response.status_code == 201
    event_id = UUID(response.json()["id"])

    result = await async_session.execute(
        select(EventOrganizer).where(EventOrganizer.event_id == event_id)
    )
    assert result.scalars().all() == []


# --- Conflict detection ---


async def _setup_two_fanfares(session, fake_redis, client, *, is_board=False):
    """Create two fanfares with the same user as active member in both."""
    fanfare1 = FanfareFactory()
    fanfare2 = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare1, fanfare2, user])
    await session.commit()

    musician1 = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare1.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    musician2 = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare2.id,
    )
    session.add_all([musician1, musician2])
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare1, fanfare2, user, musician1, musician2


@pytest.mark.asyncio
async def test_list_events_conflicts_overlap(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Overlapping events in different fanfares produce overlap conflict."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="Local",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Other Band Gig",
        start_date=base + timedelta(hours=1),
        end_date=base + timedelta(hours=4),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 1
    conflicts = data[0]["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["type"] == "overlap"
    assert conflicts[0]["event_name"] == "Other Band Gig"
    assert conflicts[0]["event_type"] is None
    assert conflicts[0]["fanfare_slug"] == f2.slug
    assert conflicts[0]["fanfare_logo"] is None
    # The detail view badges the other event's lifecycle status onto its logo.
    assert conflicts[0]["confirmation_status"] == "CONFIRMED"


@pytest.mark.asyncio
async def test_a_conflict_with_no_name_is_sent_with_its_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The client names the other event from its type, in its own language."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)
    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    async_session.add_all(
        [
            EventFactory(fanfare_id=f1.id, start_date=base),
            EventFactory(
                fanfare_id=f2.id,
                name=None,
                event_type=EventType.REHEARSAL,
                start_date=base,
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")

    conflict = response.json()["items"][0]["conflicts"][0]
    assert (conflict["event_name"], conflict["event_type"]) == (None, "REHEARSAL")


@pytest.mark.asyncio
async def test_the_ended_list_shows_no_clash(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event over clashes with nothing any more, as in every band's list."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)
    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    async_session.add_all(
        [
            EventFactory(fanfare_id=f1.id, start_date=base),
            EventFactory(fanfare_id=f2.id, start_date=base + timedelta(hours=1)),
        ]
    )
    await async_session.commit()
    url = f"/api/fanfare/{f1.slug}/events"

    every = (await test_client.get(f"{url}?filter=all")).json()["items"]
    ended = (await test_client.get(f"{url}?filter=ended")).json()["items"]

    assert len(every[0]["conflicts"]) == 1
    assert ended[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_list_events_conflicts_same_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Same-day events without overlap produce same_day conflict."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 8, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="Morning",
        start_date=base,
        end_date=base + timedelta(hours=2),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Evening",
        start_date=base + timedelta(hours=10),
        end_date=base + timedelta(hours=13),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    data = response.json()["items"]
    conflicts = data[0]["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["type"] == "same_day"


@pytest.mark.asyncio
async def test_list_events_no_conflicts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events on different days produce no conflicts."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="Day1",
        start_date=base,
        end_date=base + timedelta(hours=2),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Day2",
        start_date=base + timedelta(days=1),
        end_date=base + timedelta(days=1, hours=2),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    data = response.json()["items"]
    assert data[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_list_events_conflicts_exclude_cancelled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cancelled events in other fanfares don't produce conflicts."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="Local",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Cancelled",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    data = response.json()["items"]
    assert data[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_list_events_conflicts_no_end_date(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event without end_date on same day produces same_day, not overlap."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="NoEnd",
        start_date=base,
        end_date=None,
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Other",
        start_date=base + timedelta(hours=2),
        end_date=base + timedelta(hours=5),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    data = response.json()["items"]
    conflicts = data[0]["conflicts"]
    assert len(conflicts) == 1
    assert conflicts[0]["type"] == "same_day"


@pytest.mark.asyncio
async def test_list_events_conflicts_only_other_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events in the same fanfare never produce conflicts."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="A",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f1.id,
        name="B",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")
    data = response.json()["items"]
    for event_data in data:
        assert event_data["conflicts"] == []


@pytest.mark.asyncio
async def test_list_events_conflicts_exclude_inactive(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pending or left musicians don't trigger conflicts."""
    fanfare1 = FanfareFactory()
    fanfare2 = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare1, fanfare2, user])
    await async_session.commit()

    musician1 = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare1.id,
    )
    # Pending membership in second fanfare
    musician2 = InvitationFactory(
        user_id=user.id,
        fanfare_id=fanfare2.id,
    )
    async_session.add_all([musician1, musician2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=fanfare1.id,
        name="Local",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=fanfare2.id,
        name="Other",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare1.slug}/events?filter=all")
    data = response.json()["items"]
    assert data[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_get_event_with_conflicts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event detail endpoint returns conflicts with full info."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)

    base = datetime(2025, 6, 15, 10, 0, tzinfo=UTC)
    ev1 = EventFactory(
        fanfare_id=f1.id,
        name="Local",
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    ev2 = EventFactory(
        fanfare_id=f2.id,
        name="Cross Band",
        start_date=base + timedelta(hours=1),
        end_date=base + timedelta(hours=4),
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([ev1, ev2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events/{ev1.id}")
    assert response.status_code == 200
    data = response.json()
    conflicts = data["event"]["conflicts"]
    assert len(conflicts) == 1
    c = conflicts[0]
    assert c["type"] == "overlap"
    assert c["event_name"] == "Cross Band"
    assert c["event_id"] == str(ev2.id)
    assert c["fanfare_name"] == f2.name
    assert c["fanfare_slug"] == f2.slug
    assert c["fanfare_logo"] is None
    assert c["start_date"] is not None
    assert c["end_date"] is not None


# --- Instrument ID in attendance items ---


@pytest.mark.asyncio
async def test_get_fanfare_info_includes_primary_instrument_id(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """get_fanfare_info returns primary_instrument_id in musician dict."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    musician.primary_instrument_id = instrument.id
    async_session.add(musician)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert response.status_code == 200
    data = response.json()
    assert data["musician"]["primary_instrument_id"] == str(instrument.id)


@pytest.mark.asyncio
async def test_get_fanfare_info_primary_instrument_id_null(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """primary_instrument_id is null when musician has no instrument."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert response.status_code == 200
    data = response.json()
    assert data["musician"]["primary_instrument_id"] is None


@pytest.mark.asyncio
async def test_get_event_attendance_instrument_id_primary(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """instrument_id is the primary when no alternate is set."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    musician.primary_instrument_id = instrument.id
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=5),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    att = response.json()["attendances"][0]
    assert att["instrument_id"] == str(instrument.id)
    assert att["instrument_kind"] == "TRUMPET"


@pytest.mark.asyncio
async def test_get_event_attendance_instrument_id_alternate(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """instrument_id is the alternate when it is set."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    trombone = InstrumentFactory(fanfare_id=fanfare.id, kind="TROMBONE")
    async_session.add_all([trumpet, trombone])
    await async_session.commit()

    musician.primary_instrument_id = trumpet.id
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=5),
    )
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
        alternate_instrument_id=trombone.id,
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    att = response.json()["attendances"][0]
    assert att["instrument_id"] == str(trombone.id)
    assert att["instrument_kind"] == "TROMBONE"


@pytest.mark.asyncio
async def test_get_event_attendance_instrument_id_none(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """instrument_id is null when musician has no instrument."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=5),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    att = response.json()["attendances"][0]
    assert att["instrument_id"] is None
    assert att["instrument_kind"] is None


# --- Attendance Matrix ---


@pytest.mark.asyncio
async def test_attendance_matrix_basic(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Response has the expected shape."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert response.status_code == 200
    data = response.json()
    assert "current_musician_id" in data
    assert "is_board" in data
    assert "instruments" in data
    assert "musicians" in data
    assert "events" in data
    assert "attendances" in data
    assert isinstance(data["instruments"], list)
    assert isinstance(data["musicians"], list)
    assert isinstance(data["events"], list)
    assert isinstance(data["attendances"], dict)
    assert len(data["events"]) == 1
    assert len(data["musicians"]) == 1


@pytest.mark.asyncio
async def test_attendance_matrix_only_upcoming(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Past events are excluded."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    past_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=3),
    )
    future_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert response.status_code == 200
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(future_event.id) in event_ids
    assert str(past_event.id) not in event_ids


@pytest.mark.asyncio
async def test_attendance_matrix_filter_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Past events appear when filter=past."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    past_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=3),
    )
    future_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?filter=past"
    )
    assert response.status_code == 200
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(past_event.id) in event_ids
    assert str(future_event.id) not in event_ids


@pytest.mark.asyncio
async def test_attendance_matrix_filter_upcoming_default(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Default filter is upcoming — only future events returned."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    past_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=3),
    )
    future_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?filter=upcoming"
    )
    assert response.status_code == 200
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(future_event.id) in event_ids
    assert str(past_event.id) not in event_ids


@pytest.mark.asyncio
async def test_attendance_matrix_filter_all(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """filter=all returns both past and future events."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    past_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=3),
    )
    future_event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?filter=all"
    )
    assert response.status_code == 200
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(past_event.id) in event_ids
    assert str(future_event.id) in event_ids


@pytest.mark.asyncio
async def test_attendance_matrix_status_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Status filter on matrix: default excludes CANCELLED, explicit includes it."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
        confirmation_status="CANCELLED",
    )
    pending = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=5),
        confirmation_status="PENDING",
    )
    async_session.add_all([cancelled, pending])
    await async_session.commit()

    # Default: excludes cancelled
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(cancelled.id) not in event_ids
    assert str(pending.id) in event_ids

    # Explicit: all statuses
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?status=PENDING,CONFIRMED,CANCELLED"
    )
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(cancelled.id) in event_ids
    assert str(pending.id) in event_ids

    # Only cancelled
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?status=CANCELLED"
    )
    data = response.json()
    event_ids = [e["id"] for e in data["events"]]
    assert str(cancelled.id) in event_ids
    assert str(pending.id) not in event_ids


@pytest.mark.asyncio
async def test_attendance_matrix_event_type_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event type filter on matrix returns only events of that type."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    typed = EventFactory(
        fanfare_id=fanfare.id,
        name="Concert",
        start_date=datetime.now(UTC) + timedelta(days=3),
        event_type=EventType.FESTIVAL,
    )
    untyped = EventFactory(
        fanfare_id=fanfare.id,
        name="No Type",
        start_date=datetime.now(UTC) + timedelta(days=5),
    )
    async_session.add_all([typed, untyped])
    await async_session.commit()

    # Without filter: both
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    assert len(data["events"]) == 2

    # With filter: only typed
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?event_type=FESTIVAL"
    )
    data = response.json()
    assert len(data["events"]) == 1
    assert data["events"][0]["name"] == "Concert"


@pytest.mark.asyncio
async def test_attendance_matrix_only_active_musicians(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Left, pending, and inactive musicians are excluded."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )

    left_user = UserFactory()
    pending_user = UserFactory()
    guest_user = UserFactory()
    async_session.add_all([event, left_user, pending_user, guest_user])
    await async_session.commit()

    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    pending_musician = InvitationFactory(
        user_id=pending_user.id,
        fanfare_id=fanfare.id,
    )
    guest_musician = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=guest_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([left_musician, pending_musician, guest_musician])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    musician_ids = [m["id"] for m in data["musicians"]]
    assert str(musician.id) in musician_ids
    assert str(left_musician.id) not in musician_ids
    assert str(pending_musician.id) not in musician_ids
    assert str(guest_musician.id) not in musician_ids


@pytest.mark.asyncio
async def test_attendance_matrix_musicians_ordered_by_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musicians are grouped by instrument position, then sorted by name."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    user.name = "Zara"
    async_session.add(user)

    inst_trombone = InstrumentFactory(
        fanfare_id=fanfare.id, kind="TROMBONE", position=1
    )
    inst_trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    async_session.add_all([inst_trombone, inst_trumpet])
    await async_session.commit()

    musician.primary_instrument_id = inst_trombone.id
    async_session.add(musician)

    alice_user = UserFactory(name="Alice")
    bob_user = UserFactory(name="Bob")
    async_session.add_all([alice_user, bob_user])
    await async_session.commit()

    alice = MusicianFactory(
        user_id=alice_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=inst_trumpet.id,
    )
    bob = MusicianFactory(
        user_id=bob_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=inst_trumpet.id,
    )
    async_session.add_all([alice, bob])
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    names = [m["name"] for m in data["musicians"]]
    # Trumpet (position 0) first, then Trombone (position 1)
    assert names.index("Alice") < names.index("Zara")
    assert names.index("Bob") < names.index("Zara")
    # Instruments list should deduplicate — Trumpet appears once despite 2 players
    instrument_kinds = [i["kind"] for i in data["instruments"]]
    assert instrument_kinds.count("TRUMPET") == 1


@pytest.mark.asyncio
async def test_attendance_matrix_sparse_attendances(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Attendances dict uses event_id:musician_id keys, only for existing records."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add(event)
    await async_session.commit()

    att = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status=AttendanceStatus.PRESENT
    )
    async_session.add(att)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    key = f"{event.id}:{musician.id}"
    assert key in data["attendances"]
    assert data["attendances"][key] == "PRESENT"
    assert len(data["attendances"]) == 1


@pytest.mark.asyncio
async def test_attendance_matrix_not_authenticated(test_client: AsyncClient):
    """Unauthenticated request returns 401."""
    response = await test_client.get("/api/fanfare/some-slug/attendance-matrix")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_attendance_matrix_not_a_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-member returns 403."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_attendance_matrix_empty(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """No upcoming events returns empty lists."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert response.status_code == 200
    data = response.json()
    assert data["events"] == []
    assert data["attendances"] == {}


@pytest.mark.asyncio
async def test_attendance_matrix_events_ordered_by_date(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events are ordered chronologically (earliest first)."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    later = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=10),
        name="Later",
    )
    sooner = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=2),
        name="Sooner",
    )
    async_session.add_all([later, sooner])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    assert data["events"][0]["name"] == "Sooner"
    assert data["events"][1]["name"] == "Later"


@pytest.mark.asyncio
async def test_attendance_matrix_current_musician_id_and_is_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """current_musician_id and is_board reflect the requesting user."""
    # Board member
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    assert data["current_musician_id"] == str(musician.id)
    assert data["is_board"] is True

    # Non-board member in same fanfare
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(other_musician)
    await async_session.commit()

    other_session_id = await create_session(fake_redis, other_user.id)
    test_client.cookies.set(SESSION_COOKIE, other_session_id)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    data = response.json()
    assert data["current_musician_id"] == str(other_musician.id)
    assert data["is_board"] is False


# --- Event attachments ---


async def _board_and_event(session, fake_redis, client):
    """Create a board member and a committed event of their fanfare."""
    fanfare, _user, _musician = await _setup_member(
        session, fake_redis, client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    session.add(event)
    await session.commit()
    return fanfare, event


@pytest.mark.asyncio
async def test_add_event_attachments(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """The board can attach files to an event, which lists them in upload order."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[
            ("files", ("poster.png", BytesIO(files.PNG), "image/png")),
            ("files", ("contract.pdf", BytesIO(files.PDF), "application/pdf")),
        ],
    )

    assert response.status_code == 201
    attachments = response.json()["attachments"]
    assert [a["original_name"] for a in attachments] == ["poster.png", "contract.pdf"]
    assert len(list(private_storage_dir.iterdir())) == 2

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    names = [a["original_name"] for a in detail.json()["attachments"]]
    assert names == ["poster.png", "contract.pdf"]


@pytest.mark.asyncio
async def test_add_event_attachments_record_their_size(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
):
    """Each stored file keeps its size, which the band's quota counts."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("contract.pdf", BytesIO(files.PDF), "application/pdf"))],
    )

    assert response.status_code == 201
    stored = (await async_session.execute(select(EventAttachment))).scalar_one()
    assert stored.size == len(files.PDF)


@pytest.mark.asyncio
async def test_add_event_attachments_past_the_storage_quota(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """A file that would take the band past its quota is refused, and nothing
    is stored."""
    monkeypatch.setattr(settings, "band_storage_quota", len(files.PDF) - 1)
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("contract.pdf", BytesIO(files.PDF), "application/pdf"))],
    )

    assert response.status_code == 400
    assert response.json()["code"] == "storage_quota_exceeded"
    assert not list(private_storage_dir.iterdir())


@pytest.mark.asyncio
async def test_add_event_attachments_clean_the_uploader_s_name(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
):
    """The name is the one thing about an upload still chosen by the uploader.

    It reaches every reader of the event, so it comes in bounded and readable:
    the direction override that made `gnp.exe` render as `.exe` is gone, and a
    4 kB name — accepted until now, ten per request — is cut to size.
    """
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[
            ("files", ("photo\u202egnp.exe", BytesIO(files.PNG), "image/png")),
            ("files", (f"{'a' * 4000}.pdf", BytesIO(files.PDF), "application/pdf")),
        ],
    )

    assert response.status_code == 201
    names = [a["original_name"] for a in response.json()["attachments"]]
    assert names[0] == "photo_gnp.exe"
    assert len(names[1]) == filetype.MAX_ORIGINAL_NAME


@pytest.mark.asyncio
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_add_event_attachments_writes_nothing_when_one_file_is_refused(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
):
    """A refusal on the last file used to leave the earlier ones in the bucket.

    Nothing here can name them afterwards — every script starts from the rows —
    so they were storage nobody could reclaim, at the same megabytes per request
    a successful upload costs. Validating the whole batch before writing any of
    it is what closes that; the write still happens before the commit, which is
    the same rule `delete_event` follows from the other side.
    """
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[
            ("files", ("first.png", BytesIO(files.PNG), "image/png")),
            ("files", ("second.pdf", BytesIO(files.PDF), "application/pdf")),
            ("files", ("bomb.png", BytesIO(files.PNG_BOMB), "image/png")),
        ],
    )

    assert response.status_code == 400
    assert not list(private_storage_dir.iterdir())


@pytest.mark.asyncio
async def test_add_event_attachments_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot attach files to an event."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attachments",
        files=[("files", ("poster.png", BytesIO(files.PNG), "image/png"))],
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_add_event_attachments_by_organizer(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
):
    """Preparing an event is what organizing means: attachments come with it."""
    fanfare, _user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("poster.png", BytesIO(files.PNG), "image/png"))],
    )

    assert response.status_code == 201


@pytest.mark.asyncio
async def test_add_event_attachments_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Attaching files to an unknown event returns 404."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attachments",
        files=[("files", ("poster.png", BytesIO(files.PNG), "image/png"))],
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_add_event_attachments_invalid_type(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An executable file attached to an event is refused."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("virus.exe", BytesIO(b"bad"), "application/x-executable"))],
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_add_event_attachments_believes_the_bytes(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
):
    """A page dressed as an image is still a page.

    Attachments here go to the public media host, which shares the app's site,
    so a document among them would run beside the session cookie.
    """
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("poster.png", BytesIO(files.HTML), "image/png"))],
    )

    assert response.status_code == 400


@pytest.mark.asyncio
@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_add_event_attachments_refuses_a_gif_bomb(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
):
    """A GIF is stored as it arrived, so refusing it is the only chance there is.

    The unit tests cover the cap itself; what this adds is that the refusal
    reaches the client and that nothing was written on the way.
    """
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[
            (
                "files",
                ("nice.gif", BytesIO(files.gif_claiming(8000, 7000)), "image/gif"),
            )
        ],
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Image exceeds 50 megapixels"
    assert not list(private_storage_dir.iterdir())


@pytest.mark.asyncio
async def test_add_event_attachments_too_large(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An event attachment larger than the size limit is refused."""
    monkeypatch.setattr(settings, "max_attachment_size", 100)
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("big.png", BytesIO(b"\x00" * 200), "image/png"))],
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_add_event_attachments_too_many(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Attaching more than ten files to an event is refused."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    files = [
        ("files", (f"file{i}.png", BytesIO(b"\x00"), "image/png")) for i in range(11)
    ]
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=files,
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_reorder_event_attachments(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """The board can reorder an event's attachments."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    add = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[
            ("files", ("a.png", BytesIO(files.PNG), "image/png")),
            ("files", ("b.pdf", BytesIO(files.PDF), "application/pdf")),
        ],
    )
    ids = [a["id"] for a in add.json()["attachments"]]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        json={"attachment_ids": [ids[1], ids[0]]},
    )
    assert response.status_code == 204

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    names = [a["original_name"] for a in detail.json()["attachments"]]
    assert names == ["b.pdf", "a.png"]


@pytest.mark.asyncio
async def test_reorder_event_attachments_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot reorder an event's attachments."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attachments",
        json={"attachment_ids": []},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_reorder_event_attachments_event_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reordering the attachments of an unknown event returns 404."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attachments",
        json={"attachment_ids": []},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_reorder_event_attachments_mismatch(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """A new order that does not match the event's attachments is refused."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        json={"attachment_ids": [str(uuid4())]},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_delete_event_attachment(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """Deleting an event attachment removes its record and its file."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    add = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    attachment_id = add.json()["attachments"][0]["id"]
    assert len(list(private_storage_dir.iterdir())) == 1

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments/{attachment_id}"
    )
    assert response.status_code == 204
    assert len(list(private_storage_dir.iterdir())) == 0

    remaining = await async_session.execute(
        select(EventAttachment).where(EventAttachment.event_id == event.id)
    )
    assert remaining.scalars().all() == []


@pytest.mark.asyncio
async def test_delete_event_attachment_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot delete an event attachment."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{uuid4()}/attachments/{uuid4()}"
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_event_attachment_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an unknown event attachment returns 404."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments/{uuid4()}"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_event_removes_attachment_files(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """Deleting an event also deletes its attachment files."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)

    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    assert len(list(private_storage_dir.iterdir())) == 1

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}"
    )
    assert response.status_code == 204
    assert len(list(private_storage_dir.iterdir())) == 0


def test_event_attachment_str():
    """An event attachment reads as its original file name."""
    attachment = EventAttachment(
        event_id=uuid4(),
        filename="event-x.png",
        original_name="poster.png",
        content_type="image/png",
    )
    assert str(attachment) == "poster.png"


# --- State-change notifications (playability) ---


@pytest.fixture
def captured_schedules(monkeypatch):
    """Capture calls to the debounced notification actor instead of enqueueing."""
    calls: list[dict] = []
    monkeypatch.setattr(
        "fanfaron.routers.events.evaluate_event_notification.send_with_options",
        lambda **kwargs: calls.append(kwargs),
    )
    return calls


@pytest.mark.asyncio
async def test_set_attendance_schedules_playability_check(
    test_client, async_session, fake_redis, captured_schedules
):
    """A member's answer queues a delayed playability check for the event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert captured_schedules == [
        {
            "args": (str(event.id),),
            "delay": settings.event_notification_debounce_seconds * 1000,
        }
    ]


@pytest.mark.asyncio
async def test_set_board_attendance_schedules_playability_check(
    test_client, async_session, fake_redis, captured_schedules
):
    """An answer set by the board queues a playability check for the event."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{musician.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert (str(event.id),) in [c["args"] for c in captured_schedules]


@pytest.mark.asyncio
async def test_set_board_attendance_removal_schedules_playability_check(
    test_client, async_session, fake_redis, captured_schedules
):
    """Clearing an answer from the board also queues a playability check."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()
    attendance = AttendanceFactory(
        event_id=event.id, musician_id=musician.id, status=AttendanceStatus.PRESENT
    )
    async_session.add(attendance)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{musician.id}",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    assert (str(event.id),) in [c["args"] for c in captured_schedules]


@pytest.mark.asyncio
async def test_schedule_swallows_broker_error(
    test_client, async_session, fake_redis, monkeypatch
):
    """An answer is saved even when the playability check cannot be queued."""

    def boom(**kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr(
        "fanfaron.routers.events.evaluate_event_notification.send_with_options", boom
    )
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT"},
    )

    # A broker failure must not break the user's request.
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_create_event_seeds_notified_complete(
    test_client, async_session, fake_redis
):
    """An event created with an unfilled desk starts incomplete."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()
    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=1
    )
    async_session.add(pupitre)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={"name": "Gig", "start_date": "2027-07-15T20:00:00"},
    )

    assert response.status_code == 201
    created = (
        await async_session.execute(select(Event).where(Event.fanfare_id == fanfare.id))
    ).scalar_one()
    # No attendances yet and a pupitre needs one player: born incomplete.
    assert created.notified_complete is False


@pytest.mark.asyncio
async def test_create_event_without_pupitres_is_complete(
    test_client, async_session, fake_redis
):
    """An event of a band without required desks starts complete."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={"name": "Gig", "start_date": "2027-07-15T20:00:00"},
    )

    assert response.status_code == 201
    created = (
        await async_session.execute(select(Event).where(Event.fanfare_id == fanfare.id))
    ).scalar_one()
    assert created.notified_complete is True


# --- Guests on events ---


async def _fanfare_with_guest(session, fake_redis, client):
    """Board member, an event, and a guest of the same band."""
    fanfare, event = await _board_and_event(session, fake_redis, client)
    guest_user = UserFactory(name="Guest Player")
    session.add(guest_user)
    await session.commit()
    guest = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=guest_user.id,
        fanfare_id=fanfare.id,
    )
    session.add(guest)
    await session.commit()
    return fanfare, event, guest


@pytest.mark.asyncio
async def test_event_detail_omits_guest_without_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A guest who has not answered stays out of the event's roster."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert response.status_code == 200
    ids = [a["musician_id"] for a in response.json()["attendances"]]
    assert str(guest.id) not in ids


@pytest.mark.asyncio
async def test_event_detail_lists_guest_who_answered(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Answering puts a guest on the roster, flagged as off the line-up."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=guest.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    entry = next(
        a for a in response.json()["attendances"] if a["musician_id"] == str(guest.id)
    )
    assert entry["status"] == "PRESENT"
    assert entry["off_roster"] is True
    assert entry["has_left"] is False


@pytest.mark.asyncio
async def test_event_detail_lists_a_guest_who_declined(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Any answer puts a guest on the roster, not just the ones coming: it is
    the silence that keeps them off it."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )
    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=guest.id,
            status=AttendanceStatus.ABSENT,
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    entry = next(
        a for a in response.json()["attendances"] if a["musician_id"] == str(guest.id)
    )
    assert entry["status"] == "ABSENT"
    assert entry["off_roster"] is True


@pytest.mark.asyncio
async def test_board_sets_attendance_for_a_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board brings a guest in by answering on their behalf."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{guest.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    entry = next(
        a for a in detail.json()["attendances"] if a["musician_id"] == str(guest.id)
    )
    assert entry["status"] == "PRESENT"


@pytest.mark.asyncio
async def test_attendance_matrix_shows_guests_only_once_they_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The matrix applies the event detail's rule to its rows."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )
    event.start_date = datetime.now(UTC) + timedelta(days=7)
    async_session.add(event)
    await async_session.commit()

    before = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert str(guest.id) not in [m["id"] for m in before.json()["musicians"]]

    async_session.add(
        AttendanceFactory(
            event_id=event.id,
            musician_id=guest.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    after = await test_client.get(f"/api/fanfare/{fanfare.slug}/attendance-matrix")
    assert str(guest.id) in [m["id"] for m in after.json()["musicians"]]


@pytest.mark.asyncio
async def test_guest_cannot_be_named_event_organizer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Organizing is a standing duty, so guests are not eligible."""
    fanfare, event, guest = await _fanfare_with_guest(
        async_session, fake_redis, test_client
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"organizer_ids": [str(guest.id)]},
    )

    assert response.status_code == 400


# --- Playability toggle ---


async def _band_with_unmet_pupitre(session, fake_redis, client):
    """A board member, one pupitre nobody can fill, and playability turned off."""
    fanfare, user, musician = await _setup_member(
        session, fake_redis, client, is_board=True
    )
    fanfare.playability_enabled = False
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    session.add_all([fanfare, instrument])
    await session.commit()
    session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=2
        )
    )
    await session.commit()
    return fanfare, musician


@pytest.mark.asyncio
async def test_event_detail_omits_playability_when_disabled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The stored pupitres are ignored rather than merely hidden by the client."""
    fanfare, _ = await _band_with_unmet_pupitre(async_session, fake_redis, test_client)
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
    )

    assert response.status_code == 200
    assert response.json()["playability"] is None


@pytest.mark.asyncio
async def test_create_event_skips_playability_seed_when_disabled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event created while playability is off keeps the default state."""
    fanfare, _ = await _band_with_unmet_pupitre(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Rehearsal",
            "start_date": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
        },
    )

    assert response.status_code == 201
    event = await async_session.get(Event, UUID(response.json()["id"]))
    assert event is not None
    assert event.notified_complete is True


@pytest.mark.asyncio
async def test_attendance_schedules_no_check_when_playability_disabled(
    test_client, async_session, fake_redis, captured_schedules
):
    """No worker wakes up 30 seconds later for a band that turned playability off."""
    fanfare, _ = await _band_with_unmet_pupitre(async_session, fake_redis, test_client)
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert captured_schedules == []


@pytest.mark.asyncio
async def test_reenabling_playability_resyncs_baselines(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Switching it back on re-reads the current state, so no phantom flip follows."""
    fanfare, _ = await _band_with_unmet_pupitre(async_session, fake_redis, test_client)
    upcoming = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=7)
    )
    past = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) - timedelta(days=7)
    )
    async_session.add_all([upcoming, past])
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/settings",
        json={"playability_enabled": True},
    )

    assert response.status_code == 200
    await async_session.refresh(upcoming)
    await async_session.refresh(past)
    assert upcoming.notified_complete is False
    # Past events are out of scope: playability alerts only concern what's ahead.
    assert past.notified_complete is True


@pytest.mark.asyncio
async def test_an_invited_account_is_never_named_on_an_attendance_list(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Somebody who never accepted cannot be marked: an invitation is no line
    of the band. Reading back their answer would name the account behind the
    invited address."""
    fanfare, user, board_musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    invitee = UserFactory(name="Camille Dupont", email="camille@example.com")
    async_session.add(invitee)
    await async_session.commit()
    pending = InvitationFactory(
        user_id=invitee.id,
        fanfare_id=fanfare.id,
        identifier="camille@example.com",
    )
    async_session.add(pending)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Event",
        start_date=datetime.now(UTC) + timedelta(days=7),
    )
    async_session.add(event)
    await async_session.commit()

    # Marking them is refused outright.
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{pending.id}",
        json={"status": "PRESENT"},
    )
    assert response.status_code == 404


# --- No notification for an event that is over ---

NOW = datetime.now(UTC)
UPCOMING = {"start_date": NOW + timedelta(days=7)}
OVER = {"start_date": NOW - timedelta(days=7)}
# Started yesterday, ends tomorrow: still going on, so not over.
ONGOING = {"start_date": NOW - timedelta(days=1), "end_date": NOW + timedelta(days=1)}
# Started an hour ago with no end: taken to last a day, so still on.
STARTED = {"start_date": NOW - timedelta(hours=1)}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dates", "notified"),
    [(UPCOMING, True), (ONGOING, True), (STARTED, True), (OVER, False)],
)
async def test_create_event_notifies_only_until_it_is_over(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    held_at_once,
    dates,
    notified,
):
    """Creating an event that is already over sends no push."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    with patch(
        "fanfaron.services.held_notifications.notify_event_created",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/events",
            json={"name": "Gig", **{k: v.isoformat() for k, v in dates.items()}},
        )

    assert response.status_code == 201
    assert notify.called is notified


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dates", "status", "target", "notified"),
    [
        (UPCOMING, "CONFIRMED", "notify_event_confirmed", True),
        (UPCOMING, "CANCELLED", "notify_event_cancelled", True),
        (STARTED, "CANCELLED", "notify_event_cancelled", True),
        (OVER, "CONFIRMED", "notify_event_confirmed", False),
        (OVER, "CANCELLED", "notify_event_cancelled", False),
    ],
)
async def test_status_change_notifies_only_until_the_event_is_over(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    debounced,
    dates,
    status,
    target,
    notified,
):
    """Confirming or cancelling an event that is over sends no push."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, name="Gig", **dates)
    async_session.add(event)
    await async_session.commit()

    with patch(
        f"fanfaron.services.held_notifications.{target}", new_callable=AsyncMock
    ) as notify:
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}",
            json={"confirmation_status": status},
        )
        await debounced.settle(async_session)

    assert response.status_code == 200
    assert notify.called is notified


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dates", "notified"), [(UPCOMING, True), (STARTED, True), (OVER, False)]
)
async def test_board_answer_notifies_only_until_the_event_is_over(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    debounced,
    dates,
    notified,
):
    """An answer the board gives for someone on an event that is over sends no push."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    target_user = UserFactory()
    async_session.add(target_user)
    await async_session.commit()
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id, name="Gig", **dates)
    async_session.add_all([target, event])
    await async_session.commit()

    with patch(
        "fanfaron.services.event_notifications.notify_board_attendance_set",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.put(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}",
            json={"status": "PRESENT"},
        )
        await debounced.settle(async_session)

    assert response.status_code == 200
    assert notify.called is notified


@pytest.mark.asyncio
async def test_a_status_put_right_at_once_reaches_nobody(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Cancelling by mistake and restoring before the edits settle sends nothing."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, confirmation_status="CONFIRMED", **UPCOMING
    )
    async_session.add(event)
    await async_session.commit()

    with (
        patch(
            "fanfaron.services.held_notifications.notify_event_cancelled",
            new_callable=AsyncMock,
        ) as cancelled,
        patch(
            "fanfaron.services.held_notifications.notify_event_confirmed",
            new_callable=AsyncMock,
        ) as confirmed,
    ):
        for status in ("CANCELLED", "CONFIRMED"):
            response = await test_client.patch(
                f"/api/fanfare/{fanfare.slug}/events/{event.id}",
                json={"confirmation_status": status},
            )
            assert response.status_code == 200

        await debounced.settle(async_session)

    cancelled.assert_not_awaited()
    confirmed.assert_not_awaited()
    held = (await async_session.execute(select(PendingNotification))).scalars().all()
    assert held == []


@pytest.mark.asyncio
async def test_a_status_set_back_to_pending_sends_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Going back to "to confirm" is a real change, but nobody is told of it."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, confirmation_status="CONFIRMED", **UPCOMING
    )
    async_session.add(event)
    await async_session.commit()

    with (
        patch(
            "fanfaron.services.held_notifications.notify_event_cancelled",
            new_callable=AsyncMock,
        ) as cancelled,
        patch(
            "fanfaron.services.held_notifications.notify_event_confirmed",
            new_callable=AsyncMock,
        ) as confirmed,
    ):
        await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}",
            json={"confirmation_status": "PENDING"},
        )
        await debounced.settle(async_session)

    cancelled.assert_not_awaited()
    confirmed.assert_not_awaited()


async def _board_and_target(session, fake_redis, client):
    """A board caller, a member of the same band, and an upcoming event."""
    fanfare, _, _ = await _setup_member(session, fake_redis, client, is_board=True)
    target_user = UserFactory()
    session.add(target_user)
    await session.commit()
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id, name="Gig", **UPCOMING)
    session.add_all([target, event])
    await session.commit()
    return fanfare, target, event


@pytest.mark.asyncio
async def test_a_board_answer_put_right_at_once_reaches_nobody(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """An answer set by mistake and cleared before the edits settle sends nothing."""
    fanfare, target, event = await _board_and_target(
        async_session, fake_redis, test_client
    )
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}"

    with patch(
        "fanfaron.services.event_notifications.notify_board_attendance_set",
        new_callable=AsyncMock,
    ) as notify:
        for status in ("PRESENT", "NOT_ANSWERED"):
            response = await test_client.put(url, json={"status": status})
            assert response.status_code == 200

        await debounced.settle(async_session)

    notify.assert_not_awaited()
    notices = (await async_session.execute(select(AttendanceNotice))).scalars().all()
    assert notices == []


@pytest.mark.asyncio
async def test_a_board_clearing_an_answer_alone_sends_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Clearing someone's answer is not announced on its own, as before."""
    fanfare, target, event = await _board_and_target(
        async_session, fake_redis, test_client
    )
    async_session.add(
        Attendance(
            event_id=event.id, musician_id=target.id, status=AttendanceStatus.PRESENT
        )
    )
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}",
        json={"status": "NOT_ANSWERED"},
    )

    assert response.status_code == 200
    assert [name for name, _ in debounced.queued if "attendance" in name] == []


@pytest.mark.asyncio
async def test_a_board_answer_tells_the_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Once the edits settle, the musician hears the board changed their answer."""
    fanfare, target, event = await _board_and_target(
        async_session, fake_redis, test_client
    )

    with patch(
        "fanfaron.services.notifications.notify_musicians", new_callable=AsyncMock
    ) as push:
        await test_client.put(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}",
            json={"status": "ABSENT"},
        )
        push.assert_not_awaited()
        await debounced.settle(async_session)

    push.assert_awaited_once()
    assert push.await_args.args[1] == [target.id]


@pytest.mark.asyncio
async def test_a_board_change_of_instrument_alone_tells_the_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Staying present but on another desk is news to the musician too."""
    fanfare, target, event = await _board_and_target(
        async_session, fake_redis, test_client
    )
    trombone = InstrumentFactory(fanfare_id=fanfare.id, kind="TROMBONE")
    async_session.add(trombone)
    async_session.add(
        Attendance(
            event_id=event.id, musician_id=target.id, status=AttendanceStatus.PRESENT
        )
    )
    await async_session.commit()

    with patch(
        "fanfaron.services.event_notifications.notify_board_attendance_set",
        new_callable=AsyncMock,
    ) as notify:
        await test_client.put(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}",
            json={"status": "PRESENT", "alternate_instrument_id": str(trombone.id)},
        )
        await debounced.settle(async_session)

    notify.assert_awaited_once()


@pytest.mark.asyncio
async def test_the_musician_answering_closes_the_board_notice(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """A musician who answers after the board knows their answer: nothing is sent."""
    fanfare, target, event = await _board_and_target(
        async_session, fake_redis, test_client
    )
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{target.id}"
    await test_client.put(url, json={"status": "PRESENT"})

    session_id = await create_session(fake_redis, target.user_id)
    test_client.cookies.set(SESSION_COOKIE, session_id)
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance",
        json={"status": "ABSENT"},
    )
    assert response.status_code == 200
    notices = (await async_session.execute(select(AttendanceNotice))).scalars().all()
    assert notices == []

    with patch(
        "fanfaron.services.event_notifications.notify_board_attendance_set",
        new_callable=AsyncMock,
    ) as notify:
        await debounced.settle(async_session)

    notify.assert_not_awaited()


@pytest.mark.asyncio
async def test_a_board_member_answering_for_themselves_closes_their_notice(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Through the board's route too, one's own answer is news to nobody."""
    fanfare, _, board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, name="Gig", **UPCOMING)
    async_session.add(event)
    await async_session.commit()
    async_session.add(
        AttendanceNotice(
            event_id=event.id,
            musician_id=board.id,
            status_before=AttendanceStatus.NOT_ANSWERED,
            change_id=uuid4(),
        )
    )
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attendance/{board.id}",
        json={"status": "PRESENT"},
    )

    assert response.status_code == 200
    assert [name for name, _ in debounced.queued if "attendance" in name] == []
    notices = (await async_session.execute(select(AttendanceNotice))).scalars().all()
    assert notices == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dates", "notified"), [(UPCOMING, True), (STARTED, True), (OVER, False)]
)
async def test_delete_event_notifies_only_until_it_is_over(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, dates, notified
):
    """Deleting an event that is over sends no push."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, name="Gig", **dates)
    async_session.add(event)
    await async_session.commit()

    with patch(
        "fanfaron.routers.events.send_event_deleted", new_callable=AsyncMock
    ) as notify:
        response = await test_client.delete(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}"
        )

    assert response.status_code == 204
    assert notify.called is notified
    if notified:
        _fanfare_id, _present, mention, _actor = notify.await_args.args
        assert mention["name"] == "Gig"
        assert notify.await_args.kwargs == {"board": True}


@pytest.mark.asyncio
async def test_an_event_deleted_while_its_creation_waits_reaches_only_who_answered(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event deleted before the band heard of it is news only to the
    musicians who answered present: the board and the others hear nothing."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    start = (UPCOMING["start_date"]).isoformat()
    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events", json={"name": "Gig", "start_date": start}
    )
    present_user = UserFactory()
    async_session.add(present_user)
    await async_session.flush()
    present = MusicianFactory(fanfare_id=fanfare.id, user_id=present_user.id)
    async_session.add(present)
    await async_session.flush()
    async_session.add(
        AttendanceFactory(event_id=UUID(created.json()["id"]), musician_id=present.id)
    )
    await async_session.commit()

    with patch(
        "fanfaron.routers.events.send_event_deleted", new_callable=AsyncMock
    ) as notify:
        response = await test_client.delete(
            f"/api/fanfare/{fanfare.slug}/events/{created.json()['id']}"
        )

    assert response.status_code == 204
    _fanfare_id, present_ids, _mention, _actor = notify.await_args.args
    assert present_ids == [present.id]
    assert notify.await_args.kwargs == {"board": False}
    held = (await async_session.execute(select(PendingNotification))).scalars().all()
    assert held == []


@pytest.mark.asyncio
async def test_an_event_cancelled_while_its_creation_waits_is_told_once(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """A cancellation made while the creation waits joins it. Once it stands,
    only who answered present hears of it, once."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    start = (UPCOMING["start_date"]).isoformat()
    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events", json={"name": "Gig", "start_date": start}
    )
    event_id = created.json()["id"]

    with (
        patch(
            "fanfaron.services.held_notifications.notify_event_created",
            new_callable=AsyncMock,
        ) as told_new,
        patch(
            "fanfaron.services.held_notifications.notify_event_cancelled",
            new_callable=AsyncMock,
        ) as told_cancelled,
    ):
        await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/events/{event_id}",
            json={"confirmation_status": "CANCELLED"},
        )
        await debounced.settle(async_session)

    told_new.assert_not_awaited()
    told_cancelled.assert_awaited_once()
    assert told_cancelled.await_args.kwargs == {"board": False}


# --- All-day events ---


def _today() -> datetime:
    """Today at 00:00 UTC, the way an all-day event stores its day."""
    return datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)


@pytest.mark.asyncio
async def test_create_all_day_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An all-day event is created with its first and last days."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Residency",
            "start_date": "2026-12-11T00:00:00Z",
            "end_date": "2026-12-13T00:00:00Z",
            "all_day": True,
        },
    )

    assert response.status_code == 201
    assert response.json()["all_day"] is True


@pytest.mark.asyncio
async def test_create_all_day_event_refuses_a_time(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An all-day date with a time is refused, not cut to its day."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Market",
            "start_date": "2026-12-04T23:00:00Z",
            "all_day": True,
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_all_day_dates"


@pytest.mark.asyncio
async def test_update_event_to_all_day_and_back(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The switch is sent with the dates, and an empty switch changes nothing."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime(2026, 12, 5, 20, 0, tzinfo=UTC),
        end_date=datetime(2026, 12, 5, 23, 0, tzinfo=UTC),
    )
    async_session.add(event)
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}"

    response = await test_client.patch(
        url,
        json={
            "all_day": True,
            "start_date": "2026-12-05T00:00:00Z",
            "end_date": None,
        },
    )
    assert response.status_code == 200
    assert response.json()["all_day"] is True
    assert response.json()["end_date"] is None

    response = await test_client.patch(url, json={"all_day": None, "name": "Gig"})
    assert response.json()["all_day"] is True

    response = await test_client.patch(
        url, json={"all_day": False, "start_date": "2026-12-05T20:00:00Z"}
    )
    assert response.json()["all_day"] is False


@pytest.mark.asyncio
async def test_create_event_refuses_an_end_before_the_start(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A timed event cannot end before it starts."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events",
        json={
            "name": "Gig",
            "start_date": "2027-02-06T13:30:00Z",
            "end_date": "2026-12-06T17:00:00Z",
        },
    )

    assert response.status_code == 422
    assert response.json()["code"] == "end_before_start"


@pytest.mark.asyncio
async def test_update_event_refuses_a_start_moved_past_the_end(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Moving the start alone past the end is refused: the dates are checked as
    the edit leaves the event."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime(2026, 12, 6, 13, 30, tzinfo=UTC),
        end_date=datetime(2026, 12, 6, 17, 0, tzinfo=UTC),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"start_date": "2027-02-06T13:30:00Z"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "end_before_start"


@pytest.mark.asyncio
async def test_update_event_keeps_taking_edits_with_dates_saved_before_the_rule(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event that ends before it starts, saved before the rule, still takes
    an edit that leaves its dates alone."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime(2027, 2, 6, 13, 30, tzinfo=UTC),
        end_date=datetime(2026, 12, 6, 17, 0, tzinfo=UTC),
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}", json={"name": "Gig"}
    )

    assert response.status_code == 200
    assert response.json()["name"] == "Gig"


@pytest.mark.asyncio
async def test_update_event_refuses_to_take_the_start_away(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A null start is refused, not stored."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}", json={"start_date": None}
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_update_all_day_event_refuses_a_last_day_before_the_first(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The dates are checked as the edit leaves the event."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime(2026, 12, 5, tzinfo=UTC),
        all_day=True,
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"end_date": "2026-12-04T00:00:00Z"},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_all_day_dates"


@pytest.mark.asyncio
async def test_all_day_event_is_upcoming_until_its_last_day(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An all-day event stays upcoming until its last day is over, and is past
    from its first day: going on, it is in both lists, and the matrix's."""
    fanfare, *_ = await _setup_member(async_session, fake_redis, test_client)
    today = EventFactory(
        fanfare_id=fanfare.id, name="Today", start_date=_today(), all_day=True
    )
    yesterday = EventFactory(
        fanfare_id=fanfare.id,
        name="Yesterday",
        start_date=_today() - timedelta(days=1),
        all_day=True,
    )
    running = EventFactory(
        fanfare_id=fanfare.id,
        name="Running",
        start_date=_today() - timedelta(days=2),
        end_date=_today(),
        all_day=True,
    )
    async_session.add_all([today, yesterday, running])
    await async_session.commit()
    base = f"/api/fanfare/{fanfare.slug}"

    upcoming = await test_client.get(f"{base}/events?filter=upcoming")
    past = await test_client.get(f"{base}/events?filter=past")
    matrix = await test_client.get(f"{base}/attendance-matrix?filter=upcoming")
    matrix_past = await test_client.get(f"{base}/attendance-matrix?filter=past")

    assert [e["name"] for e in upcoming.json()["items"]] == ["Running", "Today"]
    assert upcoming.json()["items"][0]["all_day"] is True
    assert [e["name"] for e in past.json()["items"]] == [
        "Today",
        "Yesterday",
        "Running",
    ]
    assert [e["name"] for e in matrix.json()["events"]] == ["Running", "Today"]
    assert matrix.json()["events"][0]["all_day"] is True
    assert [e["name"] for e in matrix_past.json()["events"]] == [
        "Today",
        "Yesterday",
        "Running",
    ]


@pytest.mark.asyncio
async def test_a_timed_event_going_on_is_in_both_lists(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A timed event is past once it starts and upcoming until it ends: going
    on, it is in both lists. One over is past only."""
    fanfare, *_ = await _setup_member(async_session, fake_redis, test_client)
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                name="Ongoing",
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            EventFactory(
                fanfare_id=fanfare.id,
                name="Over",
                start_date=now - timedelta(hours=4),
                end_date=now - timedelta(hours=2),
            ),
        ]
    )
    await async_session.commit()
    base = f"/api/fanfare/{fanfare.slug}"

    upcoming = await test_client.get(f"{base}/events?filter=upcoming")
    past = await test_client.get(f"{base}/events?filter=past")

    assert [e["name"] for e in upcoming.json()["items"]] == ["Ongoing"]
    assert [e["name"] for e in past.json()["items"]] == ["Ongoing", "Over"]


async def _ongoing_and_over(session: AsyncSession, fanfare_id) -> None:
    """An event going on, and two over: one two hours ago, one a week ago."""
    now = datetime.now(UTC)
    session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare_id,
                name="Ongoing",
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            EventFactory(
                fanfare_id=fanfare_id,
                name="Over",
                start_date=now - timedelta(hours=4),
                end_date=now - timedelta(hours=2),
            ),
            EventFactory(
                fanfare_id=fanfare_id,
                name="Last week",
                start_date=now - timedelta(days=7),
            ),
        ]
    )
    await session.commit()


@pytest.mark.asyncio
async def test_the_ended_list_leaves_out_an_event_going_on(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The agenda shows an event going on once, with the upcoming ones. Above
    today come only the events over, the latest first."""
    fanfare, *_ = await _setup_member(async_session, fake_redis, test_client)
    await _ongoing_and_over(async_session, fanfare.id)
    base = f"/api/fanfare/{fanfare.slug}"

    ended = await test_client.get(f"{base}/events?filter=ended")
    matrix = await test_client.get(f"{base}/attendance-matrix?filter=ended")

    assert [e["name"] for e in ended.json()["items"]] == ["Over", "Last week"]
    assert [e["name"] for e in matrix.json()["events"]] == ["Over", "Last week"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filter_", "days"),
    [("ended", [-1, -2, -3]), ("upcoming", [1, 2, 3])],
)
async def test_the_matrix_comes_in_pages_on_demand(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, filter_, days
):
    """With a limit, the table comes a page at a time, in the direction of its
    period."""
    fanfare, *_ = await _setup_member(async_session, fake_redis, test_client)
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                name=f"Day {day}",
                start_date=now + timedelta(days=day),
            )
            for day in days
        ]
    )
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/attendance-matrix?filter={filter_}&limit=2"

    first = (await test_client.get(url)).json()
    rest = (await test_client.get(f"{url}&cursor={first['next_cursor']}")).json()

    names = [f"Day {day}" for day in days]
    assert [e["name"] for e in first["events"]] == names[:2]
    assert [e["name"] for e in rest["events"]] == names[2:]
    assert rest["next_cursor"] is None


@pytest.mark.asyncio
async def test_the_matrix_without_a_limit_comes_in_one_page(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Installed clients ask for every event at once, and get them."""
    fanfare, *_ = await _setup_member(async_session, fake_redis, test_client)
    await _ongoing_and_over(async_session, fanfare.id)

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/attendance-matrix?filter=past"
    )

    assert len(response.json()["events"]) == 3
    assert response.json()["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_events_conflicts_all_day_overlap(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A gig on a middle day of another band's residency overlaps it."""
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)
    first_day = datetime(2026, 12, 11, tzinfo=UTC)
    gig = EventFactory(
        fanfare_id=f1.id,
        name="Gig",
        start_date=first_day + timedelta(days=1, hours=20),
        confirmation_status="CONFIRMED",
    )
    residency = EventFactory(
        fanfare_id=f2.id,
        name="Residency",
        start_date=first_day,
        end_date=first_day + timedelta(days=2),
        all_day=True,
        confirmation_status="CONFIRMED",
    )
    async_session.add_all([gig, residency])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{f1.slug}/events?filter=all")

    conflicts = response.json()["items"][0]["conflicts"]
    assert [(c["type"], c["event_name"], c["all_day"]) for c in conflicts] == [
        ("overlap", "Residency", True)
    ]


@pytest.mark.asyncio
async def test_update_all_day_event_takes_a_last_day_without_a_time_zone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A day sent without a time zone is a UTC day, compared with the stored one."""
    fanfare, *_ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime(2026, 12, 5, tzinfo=UTC),
        all_day=True,
    )
    async_session.add(event)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"end_date": "2026-12-07T00:00:00"},
    )

    assert response.status_code == 200


async def _gigs(session, fanfare_id, days):
    """One event per day offset in `days`, named after it, and their ids."""
    now = datetime.now(UTC)
    events = [
        EventFactory(
            name=f"Day {day}",
            fanfare_id=fanfare_id,
            start_date=now + timedelta(days=day),
            event_type="BUSKING",
        )
        for day in days
    ]
    session.add_all(events)
    await session.commit()
    return {e.name: e.id for e in events}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filter_", "days", "through", "names"),
    [
        (
            "ended",
            [-2, -3, -4, -5, -6],
            "Day -5",
            ["Day -2", "Day -3", "Day -4", "Day -5"],
        ),
        ("upcoming", [2, 3, 4, 5, 6], "Day 5", ["Day 2", "Day 3", "Day 4", "Day 5"]),
    ],
)
async def test_list_events_first_page_reaches_an_event(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    filter_,
    days,
    through,
    names,
):
    """A first page reaches the event asked for, and the next page goes on
    after it."""
    f1, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)
    ids = await _gigs(async_session, f1.id, days)
    url = f"/api/fanfare/{f1.slug}/events?filter={filter_}&limit=2"

    first = (await test_client.get(f"{url}&through={ids[through]}")).json()
    rest = (await test_client.get(f"{url}&cursor={first['next_cursor']}")).json()

    assert [e["name"] for e in first["items"]] == names
    assert [e["name"] for e in rest["items"]] == [f"Day {days[-1]}"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "through",
    [
        "unknown",
        "broken",
        "other band",
        "upcoming",
        "filtered out",
        "too far",
        "next page",
    ],
)
async def test_list_events_through_is_ignored(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch,
    through,
):
    """An event the list does not hold, or too far, leaves the page as it
    was. So does a next page."""
    monkeypatch.setattr("fanfaron.services.event_listing.THROUGH_MAX", 3)
    f1, f2, *_ = await _setup_two_fanfares(async_session, fake_redis, test_client)
    ids = await _gigs(async_session, f1.id, [-2, -3, -4, -5, -6, 2])
    other = await _gigs(async_session, f2.id, [-7])
    rehearsal = EventFactory(
        fanfare_id=f1.id,
        start_date=datetime.now(UTC) - timedelta(days=8),
        event_type="REHEARSAL",
    )
    async_session.add(rehearsal)
    await async_session.commit()
    target = {
        "unknown": uuid4(),
        "broken": "not-an-id",
        "other band": other["Day -7"],
        "upcoming": ids["Day 2"],
        "filtered out": rehearsal.id,
        "too far": ids["Day -5"],
        "next page": ids["Day -6"],
    }[through]
    url = f"/api/fanfare/{f1.slug}/events?filter=ended&limit=2&event_type=BUSKING"
    if through == "next page":
        first = (await test_client.get(url)).json()
        url += f"&cursor={first['next_cursor']}"

    response = await test_client.get(f"{url}&through={target}")

    assert response.status_code == 200
    assert len(response.json()["items"]) == 2


# ---------------------------------------------------------------------------
# Public events
# ---------------------------------------------------------------------------


async def _created_event(client: AsyncClient, slug: str, **fields) -> dict:
    """Create an event and read its detail back."""
    created = await client.post(
        f"/api/fanfare/{slug}/events",
        json={"start_date": "2027-07-15T20:00:00", **fields},
    )
    assert created.status_code == 201
    detail = await client.get(f"/api/fanfare/{slug}/events/{created.json()['id']}")
    return detail.json()["event"]


@pytest.mark.asyncio
async def test_an_event_from_an_app_without_the_box_stays_private(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An installed app that predates the flag never publishes: left out, it is
    private, whatever the type."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    event = await _created_event(test_client, fanfare.slug, event_type="BUSKING")

    assert event["is_public"] is False


@pytest.mark.asyncio
async def test_a_new_event_takes_the_public_flag_it_is_given(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The flag sent wins over the type: a private party, a public rehearsal."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    party = await _created_event(
        test_client, fanfare.slug, event_type="CONTRACT", is_public=False
    )
    rehearsal = await _created_event(
        test_client, fanfare.slug, event_type="REHEARSAL", is_public=True
    )

    assert party["is_public"] is False
    assert rehearsal["is_public"] is True


@pytest.mark.asyncio
async def test_a_new_event_has_no_meal_unless_it_says_so(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Left out, as from an app that predates the flag, an event has no meal."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    plain = await _created_event(test_client, fanfare.slug, event_type="CONTRACT")
    fed = await _created_event(
        test_client, fanfare.slug, event_type="CONTRACT", meal_provided=True
    )

    assert plain["meal_provided"] is False
    assert fed["meal_provided"] is True


@pytest.mark.asyncio
async def test_an_edit_sets_the_meal_and_a_null_leaves_it(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board turns the meal on; a null sent by an older app changes nothing."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _created_event(test_client, fanfare.slug, event_type="CONTRACT")
    url = f"/api/fanfare/{fanfare.slug}/events/{event['id']}"

    await test_client.patch(url, json={"meal_provided": True})
    await test_client.patch(url, json={"meal_provided": None})

    detail = await test_client.get(url)
    assert detail.json()["event"]["meal_provided"] is True


@pytest.mark.asyncio
async def test_an_edit_sets_the_public_flag_and_a_new_type_keeps_it(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Only the flag itself changes it: neither a new type nor a null does."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _created_event(test_client, fanfare.slug, event_type="CONTRACT")
    url = f"/api/fanfare/{fanfare.slug}/events/{event['id']}"

    await test_client.patch(url, json={"is_public": False})
    await test_client.patch(url, json={"event_type": "BUSKING"})
    await test_client.patch(url, json={"is_public": None})

    detail = await test_client.get(url)
    assert detail.json()["event"]["is_public"] is False


@pytest.mark.asyncio
async def test_the_band_gives_every_member_its_public_calendar(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A plain member reads the band's public address, the same for all."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    url = response.json()["fanfare"]["public_calendar_url"]
    assert url.endswith(f"/api/calendar/public/{fanfare.public_calendar_token}.ics")


@pytest.mark.asyncio
async def test_a_failed_commit_keeps_the_logo(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    failing_commit,
):
    """The logo stays when its deletion is not saved."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (storage_dir / "logo.png").write_bytes(b"img")
    fanfare.logo = "logo.png"
    async_session.add(fanfare)
    await async_session.commit()
    # Records the version of the app now, so that the commit that fails is the
    # route's own.
    await test_client.get("/api/auth/me")
    failing_commit()

    with pytest.raises(RuntimeError):
        await test_client.delete(f"/api/fanfare/{fanfare.slug}/logo")

    assert files.stored(storage_dir) == ["logo.png"]


@pytest.mark.asyncio
async def test_a_failed_commit_keeps_the_event_attachment(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    failing_commit,
):
    """An attachment's file stays when its deletion is not saved."""
    fanfare, event = await _board_and_event(async_session, fake_redis, test_client)
    add = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments",
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    attachment_id = add.json()["attachments"][0]["id"]
    before = files.stored(private_storage_dir)
    failing_commit()

    with pytest.raises(RuntimeError):
        await test_client.delete(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/attachments/{attachment_id}"
        )

    assert files.stored(private_storage_dir) == before
