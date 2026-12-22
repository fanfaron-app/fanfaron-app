from datetime import UTC, datetime, timedelta
from uuid import uuid4

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    Attendance,
    AttendanceStatus,
    InstrumentKind,
    Musician,
    MusicianRole,
    Pupitre,
)
from fanfaron.models.instrument import kind_for_musicxml_sound
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.playability import absorb_line_up_change, load_line_up
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    InstrumentFactory,
    MusicianFactory,
    PartFactory,
    PieceFactory,
    PupitreFactory,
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


# --- List instruments ---


@pytest.mark.asyncio
async def test_list_instruments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """List instruments returns kind, minimum_required and musician_count."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()

    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=2
    )
    async_session.add(pupitre)
    await async_session.commit()

    # Add a musician with this instrument
    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trumpet.id,
    )
    async_session.add(other_musician)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["kind"] == "TRUMPET"
    assert data[0]["minimum_required"] == 2
    assert data[0]["musician_count"] == 1


@pytest.mark.asyncio
async def test_list_instruments_no_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Instrument without pupitre returns minimum_required as null."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="BANJO")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["minimum_required"] is None
    assert data[0]["musician_count"] == 0


# --- Create instrument ---


@pytest.mark.asyncio
async def test_create_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Activate a catalog instrument without pupitre."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "CLARINET"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["kind"] == "CLARINET"
    assert data["minimum_required"] is None
    assert data["musician_count"] == 0


@pytest.mark.asyncio
async def test_create_instrument_with_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Create instrument with minimum_required creates a pupitre."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "TRUMPET", "minimum_required": 2},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["kind"] == "TRUMPET"
    assert data["minimum_required"] == 2


@pytest.mark.asyncio
async def test_create_instrument_auto_position(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Created instruments get sequential positions."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments", json={"kind": "TRUMPET"}
    )
    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments", json={"kind": "TUBA"}
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")
    data = response.json()
    assert [d["kind"] for d in data] == ["TRUMPET", "TUBA"]


@pytest.mark.asyncio
async def test_create_instrument_duplicate(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Activating a kind already in the list returns 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "TRUMPET"},
    )

    assert response.status_code == 400
    assert "already in the list" in response.json()["detail"]


@pytest.mark.asyncio
async def test_create_instrument_invalid_kind(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A kind outside the fixed catalog is rejected with 422."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "KAZOO"},
    )

    assert response.status_code == 422


# --- Update instrument ---


@pytest.mark.asyncio
async def test_update_instrument_add_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting minimum_required on instrument without pupitre creates one."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 3},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "TRUMPET"
    assert body["minimum_required"] == 3


@pytest.mark.asyncio
async def test_update_instrument_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Updating a non-existent instrument returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{uuid4()}",
        json={"minimum_required": 1},
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Instrument not found"


@pytest.mark.asyncio
async def test_update_instrument_existing_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Updating minimum_required on an instrument with existing pupitre updates it."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=2
    )
    async_session.add(pupitre)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 5},
    )

    assert response.status_code == 200
    assert response.json()["minimum_required"] == 5


@pytest.mark.asyncio
async def test_update_instrument_set_zero_without_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting minimum_required to 0 on an instrument without pupitre is a no-op."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 0},
    )

    assert response.status_code == 200
    assert response.json()["minimum_required"] is None


@pytest.mark.asyncio
async def test_update_instrument_remove_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting minimum_required to 0 removes the pupitre."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=2
    )
    async_session.add(pupitre)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 0},
    )

    assert response.status_code == 200
    assert response.json()["minimum_required"] is None


@pytest.mark.asyncio
async def test_update_instrument_no_fields(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Updating with an empty body is a no-op and returns the current state."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["kind"] == "TRUMPET"
    assert body["minimum_required"] is None


async def _keep_another_instrument(session: AsyncSession, fanfare_id) -> None:
    """Give the band a second instrument: the last one cannot be removed."""
    session.add(InstrumentFactory(fanfare_id=fanfare_id, kind="BANJO", position=99))
    await session.commit()


# --- Delete instrument ---


@pytest.mark.asyncio
async def test_delete_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Delete an instrument."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    await _keep_another_instrument(async_session, fanfare.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}"
    )

    assert response.status_code == 204


@pytest.mark.asyncio
async def test_delete_instrument_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting a non-existent instrument returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{uuid4()}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Instrument not found"


@pytest.mark.asyncio
async def test_delete_instrument_with_pupitre(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an instrument also deletes its associated pupitre."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=2
    )
    async_session.add(pupitre)
    await async_session.commit()

    await _keep_another_instrument(async_session, fanfare.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}"
    )
    assert response.status_code == 204

    from fanfaron.models import Pupitre

    result = await async_session.execute(
        select(Pupitre).where(Pupitre.id == pupitre.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_delete_instrument_nullifies_musicians(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting instrument sets primary_instrument_id to null on musicians."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    other_user = UserFactory()
    async_session.add(other_user)
    await async_session.commit()
    other_musician = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    async_session.add(other_musician)
    await async_session.commit()

    await _keep_another_instrument(async_session, fanfare.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}"
    )
    assert response.status_code == 204

    result = await async_session.execute(
        select(Musician).where(Musician.id == other_musician.id)
    )
    updated = result.scalar_one()
    assert updated.primary_instrument_id is None


@pytest.mark.asyncio
async def test_delete_instrument_nullifies_attendances(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting instrument sets alternate_instrument_id to null on attendances."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(instrument)
    await async_session.commit()

    event = EventFactory(fanfare_id=fanfare.id, name="Concert")
    async_session.add(event)
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
        alternate_instrument_id=instrument.id,
    )
    async_session.add(attendance)
    await async_session.commit()

    await _keep_another_instrument(async_session, fanfare.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}"
    )
    assert response.status_code == 204

    result = await async_session.execute(
        select(Attendance).where(Attendance.id == attendance.id)
    )
    updated = result.scalar_one()
    assert updated.alternate_instrument_id is None


@pytest.mark.asyncio
async def test_the_last_instrument_stays(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Everyone plays: the last instrument of the line-up cannot be removed."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    async_session.add(
        InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", on_line_up=False)
    )
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{trumpet.id}"
    )

    assert response.status_code == 400
    assert response.json()["code"] == "last_instrument"
    await async_session.refresh(trumpet)
    assert trumpet.on_line_up is True


@pytest.mark.asyncio
async def test_an_instrument_off_the_line_up_can_go_after_the_last(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Removing an instrument kept for its sheet music leaves the line-up as it
    is, so the rule does not apply."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", on_line_up=False)
    async_session.add_all([trumpet, tuba])
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{tuba.id}"
    )

    assert response.status_code == 204


# --- Reorder instruments ---


@pytest.mark.asyncio
async def test_reorder_instruments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reorder instruments updates positions and list order."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    i1 = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    i2 = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", position=1)
    i3 = InstrumentFactory(fanfare_id=fanfare.id, kind="DRUMS", position=2)
    async_session.add_all([i1, i2, i3])
    await async_session.commit()

    # Reorder: Drums, Trumpet, Tuba
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/reorder",
        json={"instrument_ids": [str(i3.id), str(i1.id), str(i2.id)]},
    )

    assert response.status_code == 200
    data = response.json()
    assert [d["kind"] for d in data] == ["DRUMS", "TRUMPET", "TUBA"]

    # Verify list endpoint returns new order
    list_response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")
    assert list_response.status_code == 200
    kinds = [d["kind"] for d in list_response.json()]
    assert kinds == ["DRUMS", "TRUMPET", "TUBA"]


@pytest.mark.asyncio
async def test_reorder_instruments_invalid_ids(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reorder with wrong IDs returns 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    i1 = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    async_session.add(i1)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/reorder",
        json={"instrument_ids": [str(i1.id), str(uuid4())]},
    )

    assert response.status_code == 400
    assert "exactly all instrument IDs" in response.json()["detail"]


@pytest.mark.asyncio
async def test_reorder_instruments_requires_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reorder requires board membership."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/reorder",
        json={"instrument_ids": []},
    )

    assert response.status_code == 403


# --- Auth ---


@pytest.mark.asyncio
async def test_instruments_requires_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """POST/PUT/DELETE require board membership."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    # POST
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "TRUMPET"},
    )
    assert response.status_code == 403

    # Create an instrument for PUT/DELETE tests
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    # PUT
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 1},
    )
    assert response.status_code == 403

    # DELETE
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}"
    )
    assert response.status_code == 403

    # REORDER
    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/reorder",
        json={"instrument_ids": []},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_instruments_requires_auth(test_client: AsyncClient):
    """All instrument endpoints require authentication."""
    response = await test_client.get("/api/fanfare/nonexistent/instruments")
    assert response.status_code == 401

    response = await test_client.post(
        "/api/fanfare/nonexistent/instruments",
        json={"kind": "TRUMPET"},
    )
    assert response.status_code == 401

    response = await test_client.put(
        "/api/fanfare/nonexistent/instruments/reorder",
        json={"instrument_ids": []},
    )
    assert response.status_code == 401

    response = await test_client.put(
        f"/api/fanfare/nonexistent/instruments/{uuid4()}",
        json={"minimum_required": 1},
    )
    assert response.status_code == 401

    response = await test_client.delete(
        f"/api/fanfare/nonexistent/instruments/{uuid4()}"
    )
    assert response.status_code == 401


# --- Left musician exclusion from count ---


@pytest.mark.asyncio
async def test_instruments_exclude_left_musician_from_count(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Left musicians are not counted in musician_count."""
    from datetime import UTC, datetime

    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()

    # Active musician with trumpet
    active_user = UserFactory()
    async_session.add(active_user)
    await async_session.commit()
    active_musician = MusicianFactory(
        user_id=active_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trumpet.id,
    )
    async_session.add(active_musician)
    await async_session.commit()

    # Left musician with trumpet
    left_user = UserFactory()
    async_session.add(left_user)
    await async_session.commit()
    left_musician = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trumpet.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(left_musician)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["kind"] == "TRUMPET"
    assert data[0]["musician_count"] == 1


# --- Playability toggle ---


@pytest.mark.asyncio
async def test_list_instruments_hides_minimums_when_playability_off(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with playability off reads every minimum_required as null."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )
    fanfare.playability_enabled = False

    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add_all([fanfare, trumpet])
    await async_session.commit()
    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=2
        )
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")

    assert response.status_code == 200
    assert response.json()[0]["minimum_required"] is None


@pytest.mark.asyncio
async def test_create_instrument_with_minimum_rejected_when_playability_off(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Creating a pupitre is refused while playability is off."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.playability_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "TRUMPET", "minimum_required": 2},
    )

    assert response.status_code == 403
    result = await async_session.execute(select(Pupitre))
    assert result.scalars().all() == []


@pytest.mark.asyncio
async def test_create_instrument_without_minimum_allowed_when_playability_off(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Adding an instrument stays possible: only the pupitre part is gated."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.playability_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments",
        json={"kind": "TRUMPET"},
    )

    assert response.status_code == 201
    assert response.json()["minimum_required"] is None


@pytest.mark.asyncio
async def test_update_instrument_minimum_rejected_when_playability_off(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Even clearing a minimum is refused: the stored pupitres stay untouched."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.playability_enabled = False
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add_all([fanfare, instrument])
    await async_session.commit()
    async_session.add(
        PupitreFactory(
            fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=2
        )
    )
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{instrument.id}",
        json={"minimum_required": 0},
    )

    assert response.status_code == 403
    result = await async_session.execute(select(Pupitre))
    assert result.scalars().one().minimum_required == 2


# --- Instruments off the line-up ---


async def _part_for(session: AsyncSession, fanfare_id, instrument):
    """A piece with one part written for `instrument`."""
    piece = PieceFactory(fanfare_id=fanfare_id)
    session.add(piece)
    await session.flush()
    session.add(PartFactory(piece_id=piece.id, instruments=[instrument]))
    await session.commit()


@pytest.mark.asyncio
async def test_list_leaves_out_instruments_off_the_line_up(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The list holds the line-up only: an instrument kept for sheet music has
    no section to set."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    async_session.add_all(
        [
            InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET"),
            InstrumentFactory(
                fanfare_id=fanfare.id, kind="CONDUCTOR", on_line_up=False
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")

    assert [i["kind"] for i in response.json()] == ["TRUMPET"]


@pytest.mark.asyncio
async def test_adding_an_instrument_kept_for_sheet_music_puts_it_on_the_line_up(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Adding a kind the band already keeps parts for brings that instrument
    onto the line-up, with its parts."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", on_line_up=False)
    async_session.add(tuba)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments", json={"kind": "TUBA"}
    )

    assert response.status_code == 201
    assert response.json()["id"] == str(tuba.id)
    await async_session.refresh(tuba)
    assert tuba.on_line_up is True


@pytest.mark.asyncio
async def test_deleting_an_instrument_with_parts_keeps_it_off_the_line_up(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Its parts stay readable: the instrument leaves the line-up, not the band."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add(tuba)
    await async_session.commit()
    await _part_for(async_session, fanfare.id, tuba)

    await _keep_another_instrument(async_session, fanfare.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{tuba.id}"
    )

    assert response.status_code == 204
    await async_session.refresh(tuba)
    assert tuba.on_line_up is False
    listed = await test_client.get(f"/api/fanfare/{fanfare.slug}/instruments")
    assert [i["kind"] for i in listed.json()] == ["BANJO"]


@pytest.mark.asyncio
async def test_an_instrument_off_the_line_up_has_no_minimum_to_set(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Its section cannot be edited: it has none."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    conductor = InstrumentFactory(
        fanfare_id=fanfare.id, kind="CONDUCTOR", on_line_up=False
    )
    async_session.add(conductor)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{conductor.id}",
        json={"minimum_required": 1},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_reorder_takes_the_line_up_only(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The order sent names the line-up, as listed: instruments off it are left
    alone."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA", position=1)
    conductor = InstrumentFactory(
        fanfare_id=fanfare.id, kind="CONDUCTOR", on_line_up=False
    )
    async_session.add_all([trumpet, tuba, conductor])
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/reorder",
        json={"instrument_ids": [str(tuba.id), str(trumpet.id)]},
    )

    assert response.status_code == 200
    assert [i["kind"] for i in response.json()] == ["TUBA", "TRUMPET"]


@pytest.mark.asyncio
async def test_the_band_context_lists_other_instruments_apart(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Old clients read `instruments` as the line-up; the others come apart."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    async_session.add_all(
        [
            InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET"),
            InstrumentFactory(
                fanfare_id=fanfare.id, kind="CONDUCTOR", on_line_up=False
            ),
        ]
    )
    await async_session.commit()

    body = (await test_client.get(f"/api/fanfare/{fanfare.slug}")).json()

    assert [i["kind"] for i in body["instruments"]] == ["TRUMPET"]
    assert [i["kind"] for i in body["other_instruments"]] == ["CONDUCTOR"]


@pytest.mark.asyncio
async def test_an_instrument_off_the_line_up_is_nobody_s_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Nobody plays it: it cannot be a musician's instrument."""
    fanfare, _, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    conductor = InstrumentFactory(
        fanfare_id=fanfare.id, kind="CONDUCTOR", on_line_up=False
    )
    async_session.add(conductor)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"primary_instrument_id": str(conductor.id)},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "invalid_instrument"


def test_a_musicxml_sound_finds_its_kind():
    """The longest known prefix wins, and a written version counts as its
    instrument."""
    assert kind_for_musicxml_sound("brass.trumpet.bflat") is InstrumentKind.TRUMPET
    assert kind_for_musicxml_sound("brass.flugelhorn") is InstrumentKind.TRUMPET
    assert kind_for_musicxml_sound("brass.baritone-horn") is InstrumentKind.EUPHONIUM
    assert kind_for_musicxml_sound("drum.group.set") is InstrumentKind.DRUMS
    assert kind_for_musicxml_sound("drum.group") is InstrumentKind.PERCUSSION
    assert kind_for_musicxml_sound("brass.trumpeter") is None
    assert kind_for_musicxml_sound("keyboard.piano") is None


@pytest.mark.asyncio
async def test_the_conductor_never_joins_the_line_up(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Nobody plays it: it only carries sheet music."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/instruments", json={"kind": "CONDUCTOR"}
    )

    assert response.status_code == 400


async def _complete_event(session: AsyncSession, fanfare, *, notified: bool):
    """An upcoming event that one trumpeter fills, with a tuba also on the
    line-up, and the given state last announced."""
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    user = UserFactory()
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=7),
        notified_complete=notified,
    )
    session.add_all([trumpet, tuba, user, event])
    await session.commit()
    player = MusicianFactory(
        user_id=user.id, fanfare_id=fanfare.id, primary_instrument_id=trumpet.id
    )
    session.add_all(
        [
            player,
            PupitreFactory(
                fanfare_id=fanfare.id, instrument_id=trumpet.id, minimum_required=1
            ),
        ]
    )
    await session.commit()
    session.add(AttendanceFactory(event_id=event.id, musician_id=player.id))
    await session.commit()
    return event, trumpet, tuba


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("change", "complete"),
    [("raise", False), ("add", False), ("delete", True)],
)
async def test_a_line_up_change_resyncs_the_announced_state_silently(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    change,
    complete,
):
    """A board change that flips an event moves its announced state along,
    without a feed entry, so the next answer announces no flip it did not
    cause."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event, trumpet, tuba = await _complete_event(
        async_session, fanfare, notified=not complete
    )
    base = f"/api/fanfare/{fanfare.slug}/instruments"
    if change == "delete":
        # A tuba desk nobody fills: the event is incomplete until it goes.
        async_session.add(
            PupitreFactory(
                fanfare_id=fanfare.id, instrument_id=tuba.id, minimum_required=1
            )
        )
        await async_session.commit()

    if change == "raise":
        response = await test_client.put(
            f"{base}/{trumpet.id}", json={"minimum_required": 2}
        )
    elif change == "add":
        response = await test_client.post(
            base, json={"kind": "TROMBONE", "minimum_required": 1}
        )
    else:
        response = await test_client.delete(f"{base}/{tuba.id}")

    assert response.status_code < 300
    await async_session.refresh(event)
    assert event.notified_complete is complete
    activities = await async_session.execute(
        select(Activity).where(Activity.event_id == event.id)
    )
    assert activities.scalars().all() == []


@pytest.mark.asyncio
async def test_deleting_an_instrument_without_playability_resyncs_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band that turned playability off keeps its stored state untouched."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    fanfare.playability_enabled = False
    async_session.add(fanfare)
    await async_session.commit()
    event, trumpet, _tuba = await _complete_event(
        async_session, fanfare, notified=False
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{trumpet.id}"
    )

    assert response.status_code == 204
    await async_session.refresh(event)
    assert event.notified_complete is False


@pytest.mark.asyncio
async def test_a_line_up_change_leaves_a_pending_flip_to_its_check(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An answer made the event incomplete and its check has not run yet. A
    board edit that does not change the event keeps the old announced state,
    so the check still announces the flip."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event, trumpet, _tuba = await _complete_event(async_session, fanfare, notified=True)
    answer = (
        await async_session.execute(
            select(Attendance).where(Attendance.event_id == event.id)
        )
    ).scalar_one()
    answer.status = AttendanceStatus.ABSENT
    async_session.add(answer)
    await async_session.commit()

    response = await test_client.put(
        f"/api/fanfare/{fanfare.slug}/instruments/{trumpet.id}",
        json={"minimum_required": 1},
    )

    assert response.status_code == 200
    await async_session.refresh(event)
    assert event.notified_complete is True


@pytest.mark.asyncio
async def test_an_answer_given_during_a_line_up_change_is_left_to_its_check(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An answer saved while the board edits the desks is not taken for the
    board's change: its own check still announces it."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event, _trumpet, _tuba = await _complete_event(
        async_session, fanfare, notified=True
    )
    line_up = await load_line_up(async_session, fanfare.id)
    # Another request saves the trumpeter's "absent" behind this session's back.
    await async_session.execute(
        update(Attendance)
        .where(Attendance.event_id == event.id)
        .values(status=AttendanceStatus.ABSENT)
        .execution_options(synchronize_session=False)
    )

    await absorb_line_up_change(async_session, line_up)

    assert event.notified_complete is True


@pytest.mark.asyncio
async def test_a_line_up_change_reads_the_same_whatever_the_number_of_events(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Moving the announced state costs as many queries for many events as for
    one."""
    fanfare, _user, _board = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    await _complete_event(async_session, fanfare, notified=True)
    engine = async_session.bind.sync_engine
    statements: list[str] = []

    def record(_conn, _cursor, statement, *_args):
        statements.append(statement)

    async def count() -> int:
        statements.clear()
        sa_event.listen(engine, "before_cursor_execute", record)
        try:
            await absorb_line_up_change(
                async_session, await load_line_up(async_session, fanfare.id)
            )
        finally:
            sa_event.remove(engine, "before_cursor_execute", record)

        return len(statements)

    one = await count()
    async_session.add_all(
        EventFactory(
            fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=day)
        )
        for day in range(8, 18)
    )
    await async_session.commit()

    assert await count() == one
