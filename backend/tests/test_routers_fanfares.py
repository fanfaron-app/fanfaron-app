from uuid import UUID

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    Fanfare,
    Instrument,
    InstrumentKind,
    Musician,
)
from fanfaron.models.activity import TARGET_COLUMNS
from fanfaron.models.pupitre import DEFAULT_PUPITRES, Pupitre
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import UserFactory
from tests.files import GIF, PNG


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client of the app, on the test database and Redis."""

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


async def _auth_user(session: AsyncSession, fake_redis, client: AsyncClient):
    """Create and authenticate a user."""
    user = UserFactory()
    session.add(user)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return user


@pytest.mark.asyncio
async def test_create_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Successful creation produces fanfare, instruments, and board membership."""
    user = await _auth_user(async_session, fake_redis, test_client)
    kinds = [kind for kind, _ in DEFAULT_PUPITRES]

    response = await test_client.post(
        "/api/fanfares",
        data={"name": "Les Joyeux Trombones", "instruments": [k.value for k in kinds]},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["name"] == "Les Joyeux Trombones"
    assert "les-joyeux-trombones" in data["slug"]
    assert "id" in data

    fanfare_id = UUID(data["id"])
    fanfare = (
        await async_session.execute(select(Fanfare).where(Fanfare.id == fanfare_id))
    ).scalar_one()
    assert fanfare.name == "Les Joyeux Trombones"
    # A new band shows its board the getting started card.
    assert fanfare.shows_getting_started

    instruments = (
        (
            await async_session.execute(
                select(Instrument).where(Instrument.fanfare_id == fanfare.id)
            )
        )
        .scalars()
        .all()
    )
    assert [i.kind for i in sorted(instruments, key=lambda i: i.position)] == [
        k.value for k in kinds
    ]

    pupitres = (
        (
            await async_session.execute(
                select(Pupitre).where(Pupitre.fanfare_id == fanfare.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(pupitres) == len(DEFAULT_PUPITRES)

    musician = (
        await async_session.execute(
            select(Musician).where(
                Musician.user_id == user.id, Musician.fanfare_id == fanfare.id
            )
        )
    ).scalar_one()
    assert musician.is_board is True


@pytest.mark.asyncio
async def test_create_fanfare_records_activity(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating a band records a FANFARE_CREATED activity visible to everyone."""
    user = await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "Founding Band", "instruments": ["TRUMPET"]}
    )

    fanfare_id = UUID(response.json()["id"])
    activity = (
        await async_session.execute(
            select(Activity).where(Activity.fanfare_id == fanfare_id)
        )
    ).scalar_one()
    assert activity.type == ActivityType.FANFARE_CREATED
    assert activity.actor_id == user.id
    assert activity.visibility == ActivityVisibility.ALL
    assert all(getattr(activity, column) is None for column in TARGET_COLUMNS)
    assert activity.payload == {}


@pytest.mark.asyncio
async def test_create_fanfare_strips_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Leading/trailing whitespace is stripped from the name."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "  My Band  ", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 201
    assert response.json()["name"] == "My Band"


@pytest.mark.asyncio
async def test_create_fanfare_with_tagline(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An optional tagline is stored and returned, stripped."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={
            "name": "Brass Rebels",
            "tagline": "  Loud and proud  ",
            "instruments": ["TRUMPET"],
        },
    )

    assert response.status_code == 201
    data = response.json()
    assert data["tagline"] == "Loud and proud"

    fanfare = (
        await async_session.execute(
            select(Fanfare).where(Fanfare.id == UUID(data["id"]))
        )
    ).scalar_one()
    assert fanfare.tagline == "Loud and proud"


@pytest.mark.asyncio
async def test_create_fanfare_blank_tagline_is_null(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A whitespace-only tagline is stored as null."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={"name": "No Tagline Band", "tagline": "   ", "instruments": ["TRUMPET"]},
    )

    assert response.status_code == 201
    assert response.json()["tagline"] is None


@pytest.mark.asyncio
async def test_create_fanfare_with_disabled_sections(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sections can be opted out at creation; omitted flags default to enabled."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={
            "name": "Lean Brass",
            "expenses_enabled": False,
            "setlists_enabled": False,
            "instruments": ["TRUMPET"],
        },
    )

    assert response.status_code == 201
    fanfare = (
        await async_session.execute(
            select(Fanfare).where(Fanfare.id == UUID(response.json()["id"]))
        )
    ).scalar_one()
    assert fanfare.expenses_enabled is False
    assert fanfare.setlists_enabled is False
    assert fanfare.announcements_enabled is True
    assert fanfare.events_enabled is True
    assert fanfare.partitions_enabled is True


@pytest.mark.asyncio
async def test_create_fanfare_empty_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Empty or whitespace-only name is rejected."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "   ", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 422
    assert "empty" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_create_fanfare_refused_without_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating a band is one of the three doors into being visible to other
    people, so it is one of the three that check the name is set."""
    user = await _auth_user(async_session, fake_redis, test_client)
    user.name = ""
    async_session.add(user)
    await async_session.commit()

    response = await test_client.post(
        "/api/fanfares", data={"name": "Nameless", "instruments": ["TRUMPET"]}
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_create_fanfare_unauthenticated(test_client: AsyncClient):
    """Unauthenticated request is rejected."""
    response = await test_client.post(
        "/api/fanfares", data={"name": "Some Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_create_multiple_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Same user can create multiple fanfares."""
    user = await _auth_user(async_session, fake_redis, test_client)

    response1 = await test_client.post(
        "/api/fanfares", data={"name": "Band One", "instruments": ["TRUMPET"]}
    )
    response2 = await test_client.post(
        "/api/fanfares", data={"name": "Band Two", "instruments": ["TRUMPET"]}
    )

    assert response1.status_code == 201
    assert response2.status_code == 201
    assert response1.json()["slug"] != response2.json()["slug"]

    musicians = (
        (
            await async_session.execute(
                select(Musician).where(Musician.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(musicians) == 2
    assert all(m.is_board for m in musicians)


@pytest.mark.asyncio
async def test_create_fanfare_with_custom_instruments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Only the requested instruments are activated; duplicates are ignored, the
    conductor never makes a line-up, and a default pupitre is created only for
    kinds that have one."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={
            "name": "Custom Brass",
            "instruments": ["TRUMPET", "TRUMPET", "FLUTE", "CONDUCTOR"],
        },
    )

    assert response.status_code == 201
    fanfare_id = UUID(response.json()["id"])

    instruments = (
        (
            await async_session.execute(
                select(Instrument).where(Instrument.fanfare_id == fanfare_id)
            )
        )
        .scalars()
        .all()
    )
    assert {i.kind for i in instruments} == {"TRUMPET", "FLUTE"}

    # TRUMPET has a default pupitre (minimum 2); FLUTE has none.
    pupitres = (
        (
            await async_session.execute(
                select(Pupitre).where(Pupitre.fanfare_id == fanfare_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(pupitres) == 1
    assert pupitres[0].minimum_required == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("instruments", [[], ["CONDUCTOR"]])
async def test_create_fanfare_needs_an_instrument_to_play(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, instruments
):
    """A band without an instrument somebody plays is refused, and nothing is
    created."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "Empty Band", "instruments": instruments}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "instrument_required"
    fanfares = (await async_session.execute(select(Fanfare))).scalars().all()
    assert fanfares == []


@pytest.mark.asyncio
async def test_create_fanfare_with_the_creators_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The creator joins playing the instrument they picked."""
    user = await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={
            "name": "Tuba Band",
            "instruments": ["TRUMPET", "TUBA"],
            "primary_instrument": "TUBA",
        },
    )

    assert response.status_code == 201
    musician = (
        await async_session.execute(select(Musician).where(Musician.user_id == user.id))
    ).scalar_one()
    instrument = await async_session.get(Instrument, musician.primary_instrument_id)
    assert instrument is not None
    assert instrument.kind == "TUBA"


@pytest.mark.asyncio
async def test_create_fanfare_without_the_creators_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An older client sends no instrument for the creator, who joins without
    one."""
    user = await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "Quiet Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 201
    musician = (
        await async_session.execute(select(Musician).where(Musician.user_id == user.id))
    ).scalar_one()
    assert musician.primary_instrument_id is None


@pytest.mark.asyncio
@pytest.mark.parametrize("primary", ["TUBA", "CONDUCTOR"])
async def test_create_fanfare_refuses_an_instrument_the_band_lacks(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, primary
):
    """The creator's instrument must be one the band plays."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={
            "name": "Mismatch Band",
            "instruments": ["TRUMPET", "CONDUCTOR"],
            "primary_instrument": primary,
        },
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_instrument"
    fanfares = (await async_session.execute(select(Fanfare))).scalars().all()
    assert fanfares == []


@pytest.mark.asyncio
async def test_create_fanfare_skips_unknown_pupitre_instrument(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch,
):
    """Pupitres referencing a non-activated instrument are silently skipped."""
    await _auth_user(async_session, fake_redis, test_client)

    # Only a trumpet is sent, so nothing backs the BANJO pupitre.
    monkeypatch.setattr(
        "fanfaron.services.bands.DEFAULT_PUPITRES",
        [(InstrumentKind.BANJO, 1)],
    )

    response = await test_client.post(
        "/api/fanfares",
        data={"name": "Band With Missing Pupitre", "instruments": ["TRUMPET"]},
    )

    assert response.status_code == 201
    fanfare_id = UUID(response.json()["id"])
    pupitres = (
        (
            await async_session.execute(
                select(Pupitre).where(Pupitre.fanfare_id == fanfare_id)
            )
        )
        .scalars()
        .all()
    )
    assert len(pupitres) == 0


@pytest.mark.asyncio
async def test_create_fanfare_with_logo(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, storage_dir
):
    """A logo sent with the band is stored in the same request."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={"name": "Logo Band", "instruments": ["TRUMPET"]},
        files={"logo": ("logo.png", PNG, "image/png")},
    )

    assert response.status_code == 201
    fanfare = (
        await async_session.execute(
            select(Fanfare).where(Fanfare.id == UUID(response.json()["id"]))
        )
    ).scalar_one()
    assert fanfare.logo
    assert (storage_dir / fanfare.logo).exists()


@pytest.mark.asyncio
async def test_create_fanfare_refused_logo_creates_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, storage_dir
):
    """A refused logo refuses the whole band, so nothing is half made."""
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares",
        data={"name": "Gif Band", "instruments": ["TRUMPET"]},
        files={"logo": ("logo.gif", GIF, "image/gif")},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "image_type_not_allowed"
    fanfares = (await async_session.execute(select(Fanfare))).scalars().all()
    assert fanfares == []
    assert list(storage_dir.iterdir()) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("with_logo", [True, False])
async def test_create_fanfare_failed_commit_leaves_no_file(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
    with_logo: bool,
):
    """A commit that fails after the logo was stored removes that file."""
    await _auth_user(async_session, fake_redis, test_client)
    # Records the version of the app now, so that the commit that fails is the
    # route's own.
    await test_client.get("/api/auth/me")

    async def failing_commit() -> None:
        raise RuntimeError("database went away")

    monkeypatch.setattr(async_session, "commit", failing_commit)
    files = {"logo": ("logo.png", PNG, "image/png")} if with_logo else None

    with pytest.raises(RuntimeError):
        await test_client.post(
            "/api/fanfares",
            data={"name": "Doomed", "instruments": ["TRUMPET"]},
            files=files,
        )

    assert list(storage_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_create_fanfare_refused_while_creation_is_closed(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch,
):
    """An account the operator did not allow cannot found a band."""
    monkeypatch.setattr("fanfaron.config.settings.band_creation_open", False)
    await _auth_user(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "Closed Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 403
    assert response.json()["code"] == "band_creation_closed"
    assert (await async_session.execute(select(Fanfare))).first() is None


@pytest.mark.asyncio
async def test_create_fanfare_allowed_for_a_flagged_account(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch,
):
    """While creation is closed, the accounts the operator flagged still found."""
    monkeypatch.setattr("fanfaron.config.settings.band_creation_open", False)
    user = await _auth_user(async_session, fake_redis, test_client)
    user.can_create_bands = True
    await async_session.commit()

    response = await test_client.post(
        "/api/fanfares", data={"name": "Allowed Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 201
