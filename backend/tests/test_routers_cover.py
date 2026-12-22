from datetime import UTC, date, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import InvitationLink, MusicianRole
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.cover import offer_without_end
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)

# Bands created long before a launch in the past are read-only today.
PAST_LAUNCH = date(2020, 1, 1)
OLD = datetime(2019, 1, 1, tzinfo=UTC)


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


@pytest.fixture
def launched(monkeypatch):
    """Billing launched long ago: an old band without cover is read-only."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", PAST_LAUNCH)


@pytest.fixture
def launched_today(monkeypatch):
    """Billing launched today: every band is in its free months."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", datetime.now(UTC).date()
    )


async def _member(session, redis, client, role=MusicianRole.BOARD, pending=False):
    """Log in a user who belongs to an old band, or is invited into it, and
    return both."""
    user = UserFactory()
    fanfare = FanfareFactory(created_at=OLD)
    session.add_all([user, fanfare])
    await session.commit()
    factory = InvitationFactory if pending else MusicianFactory
    session.add(factory(user_id=user.id, fanfare_id=fanfare.id, role=role))
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(redis, user.id))
    return user, fanfare


@pytest.mark.asyncio
async def test_read_only_band_refuses_a_write(
    test_client, async_session, fake_redis, launched
):
    """A write to a read-only band is refused before anything else."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 403
    assert response.json()["code"] == "band_read_only"
    assert response.headers["X-Band-Read-Only"] == "1"


@pytest.mark.asyncio
async def test_read_only_band_still_reads(
    test_client, async_session, fake_redis, launched
):
    """Reading a read-only band works as before."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_read_only_band_lets_through_a_marked_write(
    test_client, async_session, fake_redis, launched
):
    """What each musician keeps the hand on still works."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )

    assert response.status_code < 400


@pytest.mark.asyncio
async def test_band_in_free_months_accepts_writes(
    test_client, async_session, fake_redis, launched_today
):
    """A band in its free months goes on to the route's own checks."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_covered_band_accepts_writes(
    test_client, async_session, fake_redis, launched
):
    """Cover offered by the team lifts the read-only state."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)
    await offer_without_end(async_session, fanfare, None, datetime.now(UTC))
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 422


async def _link(session, fanfare, creator) -> str:
    """An invitation link to the band, valid for a week."""
    link = InvitationLink(
        fanfare_id=fanfare.id,
        token="frozen-link",
        created_by=creator.id,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    session.add(link)
    await session.commit()
    return link.token


@pytest.mark.asyncio
async def test_invitation_link_is_frozen_for_a_read_only_band(
    test_client, async_session, fake_redis, launched
):
    """Nobody joins a read-only band by link, and the preview says so."""
    board, fanfare = await _member(async_session, fake_redis, test_client)
    token = await _link(async_session, fanfare, board)
    newcomer = UserFactory()
    async_session.add(newcomer)
    await async_session.commit()
    test_client.cookies.set(
        SESSION_COOKIE, await create_session(fake_redis, newcomer.id)
    )

    preview = await test_client.get(f"/api/invitations/link/{token}")
    redeem = await test_client.post(f"/api/invitations/link/{token}/redeem")

    for response in (preview, redeem):
        assert response.status_code == 403
        assert response.json()["code"] == "band_not_accepting_members"


@pytest.mark.asyncio
async def test_pending_invitation_is_frozen_for_a_read_only_band(
    test_client, async_session, fake_redis, launched
):
    """A personal invitation cannot be accepted while the band is read-only."""
    _user, fanfare = await _member(
        async_session, fake_redis, test_client, MusicianRole.MEMBER, pending=True
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 403
    assert response.json()["code"] == "band_not_accepting_members"


@pytest.mark.asyncio
async def test_create_band_refused_while_on_a_board_without_cover(
    test_client, async_session, fake_redis, launched_today
):
    """One band without cover at a time: the error names it."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    response = await test_client.post(
        "/api/fanfares", data={"name": "Second Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 403
    assert response.json()["code"] == "band_creation_limit"
    assert response.json()["params"] == {"band": fanfare.name}


@pytest.mark.asyncio
async def test_me_reports_cover_and_creation_block(
    test_client, async_session, fake_redis, launched
):
    """`/me` tells each band's state and which band blocks a new one."""
    _user, fanfare = await _member(async_session, fake_redis, test_client)

    body = (await test_client.get("/api/auth/me")).json()

    assert body["fanfares"][0]["cover"] == {"state": "read_only", "until": None}
    assert body["fanfares"][0]["created_at"].startswith("2019-01-01")
    assert body["user"]["band_creation_blocked_by"] == {
        "name": fanfare.name,
        "slug": fanfare.slug,
    }


@pytest.mark.asyncio
async def test_me_before_launch_reports_every_band_covered(
    test_client, async_session, fake_redis
):
    """Before billing is launched nothing changes for anybody."""
    await _member(async_session, fake_redis, test_client)

    body = (await test_client.get("/api/auth/me")).json()

    assert body["fanfares"][0]["cover"] == {"state": "covered", "until": None}
    assert body["user"]["band_creation_blocked_by"] is None


@pytest.mark.asyncio
async def test_member_following_a_frozen_link_is_told_they_are_in(
    test_client, async_session, fake_redis, launched
):
    """Following a link to one's own read-only band changes nothing, as before."""
    member, fanfare = await _member(async_session, fake_redis, test_client)
    token = await _link(async_session, fanfare, member)

    response = await test_client.post(f"/api/invitations/link/{token}/redeem")

    assert response.status_code == 200
    assert response.json()["already_member"] is True


@pytest.mark.asyncio
async def test_read_only_band_lets_the_board_change_roles(
    test_client, async_session, fake_redis, launched
):
    """The last board member can hand over before leaving."""
    _board, fanfare = await _member(async_session, fake_redis, test_client)
    other = UserFactory()
    async_session.add(other)
    await async_session.commit()
    musician = MusicianFactory(user_id=other.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{musician.id}",
        json={"role": MusicianRole.BOARD.value},
    )

    assert response.status_code == 200
