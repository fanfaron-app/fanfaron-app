from datetime import UTC, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    InvitationKind,
    InvitationLink,
    InvitationOutcome,
    Musician,
    MusicianRole,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)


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


async def _auth_client(client: AsyncClient, redis, user_id) -> None:
    """Set a valid session cookie on the client."""
    session_id = await create_session(redis, user_id)
    client.cookies.set(SESSION_COOKIE, session_id)


def _link(fanfare_id, created_by, token="tok-valid", days=1) -> InvitationLink:
    """Build an invitation link expiring `days` from now (negative = expired)."""
    return InvitationLink(
        fanfare_id=fanfare_id,
        token=token,
        created_by=created_by,
        expires_at=datetime.now(UTC) + timedelta(days=days),
    )


# --- Link info ---


@pytest.mark.asyncio
async def test_get_link_info_returns_band_and_instruments(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The public link info exposes the band and its instruments in order."""
    user = UserFactory()
    fanfare = FanfareFactory(name="Brass Crew")
    async_session.add_all([user, fanfare])
    await async_session.commit()

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", position=1)
    async_session.add_all([trumpet, tuba, _link(fanfare.id, user.id)])
    await async_session.commit()

    response = await test_client.get("/api/invitations/link/tok-valid")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfare"]["name"] == "Brass Crew"
    assert data["fanfare"]["slug"] == fanfare.slug
    assert [i["kind"] for i in data["instruments"]] == ["TRUMPET", "TUBA"]
    assert datetime.fromisoformat(data["expires_at"]) > datetime.now(UTC)


@pytest.mark.asyncio
async def test_get_link_info_not_found(test_client: AsyncClient):
    """An unknown token is a 404."""
    response = await test_client.get("/api/invitations/link/nope")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_link_info_expired(
    test_client: AsyncClient, async_session: AsyncSession
):
    """An expired link is refused with 410."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, user.id, token="tok-old", days=-1))
    await async_session.commit()

    response = await test_client.get("/api/invitations/link/tok-old")

    assert response.status_code == 410
    assert "expired" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_get_link_info_of_a_band_on_its_way_out(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The preview turns a link down like redeeming it does, not after it."""
    user = UserFactory()
    fanfare = FanfareFactory(deletion_requested_at=datetime.now(UTC))
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, user.id, token="tok-doomed"))
    await async_session.commit()

    response = await test_client.get("/api/invitations/link/tok-doomed")

    assert response.status_code == 410
    assert "no longer available" in response.json()["detail"].lower()


# --- Redeem ---


@pytest.mark.asyncio
async def test_redeem_link_creates_active_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Redeeming a valid link makes the caller an active, non-board member."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, creator.id))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 200
    assert response.json() == {"slug": fanfare.slug, "already_member": False}

    musician = (
        await async_session.execute(
            select(Musician).where(
                Musician.user_id == joiner.id, Musician.fanfare_id == fanfare.id
            )
        )
    ).scalar_one()
    assert musician.left_at is None
    assert musician.is_board is False
    assert musician.role == MusicianRole.MEMBER


@pytest.mark.asyncio
async def test_redeem_link_refused_without_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Following a link is the second door into a band, and it checks the same
    thing as the other two."""
    creator = UserFactory()
    joiner = UserFactory(name="")
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, creator.id))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 403
    assert (
        await async_session.execute(
            select(Musician).where(Musician.user_id == joiner.id)
        )
    ).scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_redeem_link_with_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A chosen instrument is recorded on the new membership."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add_all([trumpet, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post(
        "/api/invitations/link/tok-valid/redeem",
        json={"primary_instrument_id": str(trumpet.id)},
    )

    assert response.status_code == 200
    musician = (
        await async_session.execute(
            select(Musician).where(Musician.user_id == joiner.id)
        )
    ).scalar_one()
    assert musician.primary_instrument_id == trumpet.id


@pytest.mark.asyncio
async def test_redeem_link_invalid_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An instrument from another band is rejected."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    other = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare, other])
    await async_session.commit()
    foreign = InstrumentFactory(fanfare_id=other.id, kind="TRUMPET")
    async_session.add_all([foreign, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post(
        "/api/invitations/link/tok-valid/redeem",
        json={"primary_instrument_id": str(foreign.id)},
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_redeem_link_already_member_is_idempotent(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Redeeming while already active is a no-op success."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    existing = MusicianFactory(user_id=joiner.id, fanfare_id=fanfare.id)
    async_session.add_all([existing, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 200
    assert response.json() == {"slug": fanfare.slug, "already_member": True}


@pytest.mark.asyncio
async def test_redeem_link_accepts_the_personal_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Redeeming with a personal invitation waiting accepts it, with the role it
    offers. In a band with nobody on its board, that includes the seat: the
    band would have nobody to run it."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    pending = InvitationFactory(
        user_id=joiner.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
    )
    async_session.add_all([pending, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 200
    await async_session.refresh(pending)
    assert pending.outcome == InvitationOutcome.ACCEPTED
    musician = (
        await async_session.execute(
            select(Musician).where(Musician.user_id == joiner.id)
        )
    ).scalar_one()
    assert musician.role == MusicianRole.BOARD
    assert musician.primary_instrument_id is None


@pytest.mark.asyncio
async def test_redeem_link_leaves_the_board_seat_to_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The link asks nothing about the board: someone invited onto it joins as
    a member, and the invitation waits for their answer, with its date."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    pending = InvitationFactory(
        user_id=joiner.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD,
        identifier="joiner@example.com",
    )
    expires_at = pending.expires_at
    board = MusicianFactory(
        user_id=creator.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
    )
    async_session.add_all([pending, board, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 200
    musician = (
        await async_session.execute(
            select(Musician).where(Musician.user_id == joiner.id)
        )
    ).scalar_one()
    assert musician.role == MusicianRole.MEMBER
    await async_session.refresh(pending)
    assert pending.outcome is None
    assert pending.kind == InvitationKind.BOARD
    assert pending.musician_id == musician.id
    assert pending.expires_at == expires_at

    # Leaving withdraws it, and the address it was sent to goes.
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")
    assert response.status_code == 200
    await async_session.refresh(pending)
    assert pending.outcome == InvitationOutcome.WITHDRAWN
    assert pending.identifier is None


@pytest.mark.asyncio
async def test_redeem_link_does_not_revive_a_member_who_left(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A link brings new people in; it does not undo a departure.

    A board that takes somebody off the roster would otherwise find them back
    on it with a URL that is still doing the rounds. Coming back goes through
    the band, which means a fresh invitation.
    """
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    left = MusicianFactory(
        user_id=joiner.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([trumpet, left, _link(fanfare.id, creator.id)])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post(
        "/api/invitations/link/tok-valid/redeem",
        json={"primary_instrument_id": str(trumpet.id)},
    )

    assert response.status_code == 409
    await async_session.refresh(left)
    assert left.left_at is not None
    assert left.primary_instrument_id is None


@pytest.mark.asyncio
async def test_redeem_link_still_accepts_a_pending_invitee(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Somebody invited by name may join through the link instead of the button,
    a former member included: the band asked them back."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    former = MusicianFactory(
        user_id=joiner.id, fanfare_id=fanfare.id, left_at=datetime.now(UTC)
    )
    async_session.add_all([trumpet, former, _link(fanfare.id, creator.id)])
    await async_session.commit()
    pending = InvitationFactory(
        user_id=joiner.id,
        fanfare_id=fanfare.id,
        musician_id=former.id,
        identifier=joiner.email,
    )
    async_session.add(pending)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post(
        "/api/invitations/link/tok-valid/redeem",
        json={"primary_instrument_id": str(trumpet.id)},
    )

    assert response.status_code == 200
    await async_session.refresh(pending)
    assert pending.is_pending is False
    await async_session.refresh(former)
    assert former.left_at is None
    assert former.primary_instrument_id == trumpet.id


@pytest.mark.asyncio
async def test_redeem_link_expired(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expired link cannot be redeemed."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, user.id, token="tok-old", days=-1))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post("/api/invitations/link/tok-old/redeem")

    assert response.status_code == 410


@pytest.mark.asyncio
async def test_redeem_link_deletion_requested(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band scheduled for deletion cannot be joined."""
    creator = UserFactory()
    joiner = UserFactory()
    fanfare = FanfareFactory(deletion_requested_at=datetime.now(UTC))
    async_session.add_all([creator, joiner, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, creator.id))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, joiner.id)
    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 410


@pytest.mark.asyncio
async def test_redeem_link_unauthenticated(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Redeeming requires authentication."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(_link(fanfare.id, user.id))
    await async_session.commit()

    response = await test_client.post("/api/invitations/link/tok-valid/redeem")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_redeem_link_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Redeeming an unknown token is a 404."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post("/api/invitations/link/nope/redeem")

    assert response.status_code == 404
