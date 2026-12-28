from datetime import UTC, date, datetime, timedelta

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import (
    BandExport,
    BandExportStatus,
    Fanfare,
    Musician,
    MusicianRole,
)
from fanfaron.routers import band_export as band_export_router
from fanfaron.services.cover import is_read_only
from fanfaron.services.session import SESSION_COOKIE, create_session
from fanfaron.services.storage import private_files
from tests.factories import FanfareFactory, MusicianFactory, UserFactory


@pytest.fixture
def queued(monkeypatch) -> list:
    """The exports queued, kept rather than sent to the broker."""
    sent: list = []

    def keep(export_id):
        """Keep the export."""
        sent.append(export_id)
        return True

    monkeypatch.setattr(band_export_router, "queue_band_export", keep)
    return sent


async def _signed_in(
    session: AsyncSession,
    fake_redis,
    client: AsyncClient,
    role: MusicianRole = MusicianRole.BOARD,
    **band,
) -> tuple[Fanfare, Musician]:
    """A band, with one of its musicians signed in."""
    fanfare = FanfareFactory(**band)
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.flush()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, role=role)
    session.add(musician)
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return fanfare, musician


def _url(fanfare: Fanfare) -> str:
    """The band's export."""
    return f"/api/fanfare/{fanfare.slug}/export"


async def test_a_band_never_exported_has_no_export(
    api_client, async_session, fake_redis
):
    """The board reads null."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)

    response = await api_client.get(_url(fanfare))

    assert response.status_code == 200
    assert response.json() is None


async def test_a_member_cannot_export(api_client, async_session, fake_redis):
    """Only the board reads or asks for the export."""
    fanfare, _ = await _signed_in(
        async_session, fake_redis, api_client, MusicianRole.MEMBER
    )

    assert (await api_client.get(_url(fanfare))).status_code == 403
    assert (await api_client.post(_url(fanfare))).status_code == 403


async def test_the_board_asks_for_the_export(
    api_client, async_session, fake_redis, queued
):
    """The export is recorded, being prepared, and queued."""
    fanfare, musician = await _signed_in(async_session, fake_redis, api_client)

    response = await api_client.post(_url(fanfare))

    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "preparing"
    assert body["url"] is None
    export = (await async_session.execute(select(BandExport))).scalars().one()
    assert export.requested_by_user_id == musician.user_id
    assert queued == [export.id]
    assert (await api_client.get(_url(fanfare))).json()["status"] == "preparing"


async def test_a_second_export_the_same_day_is_refused(
    api_client, async_session, fake_redis, queued
):
    """The refusal says to come back the next day."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)
    await api_client.post(_url(fanfare))

    response = await api_client.post(_url(fanfare))

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_exports"
    assert int(response.headers["Retry-After"]) > 0
    assert len(queued) == 1


async def test_an_export_the_broker_cannot_take_fails(
    api_client, async_session, fake_redis, monkeypatch
):
    """The page shows it failed, and the board can ask again."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)
    monkeypatch.setattr(band_export_router, "queue_band_export", lambda _id: False)

    response = await api_client.post(_url(fanfare))

    assert response.json()["status"] == "failed"
    assert (await api_client.post(_url(fanfare))).status_code == 202


async def test_a_ready_export_gives_its_address(api_client, async_session, fake_redis):
    """While ready, the export has a download address."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)
    now = datetime.now(UTC)
    key = private_files.sync.save(b"zip", "band-exports/x/fanfaron-band.zip")
    async_session.add(
        BandExport(
            fanfare_id=fanfare.id,
            status=BandExportStatus.READY,
            filename=key,
            size=3,
            ready_at=now,
            expires_at=now + timedelta(days=7),
            created_at=now,
        )
    )
    await async_session.commit()

    body = (await api_client.get(_url(fanfare))).json()

    assert body["status"] == "ready"
    assert body["size"] == 3
    assert body["url"] == f"/private-uploads/{key}"


async def test_an_export_its_worker_gave_up_on_shows_as_failed(
    api_client, async_session, fake_redis
):
    """An export still being prepared long after shows as failed."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)
    async_session.add(
        BandExport(
            fanfare_id=fanfare.id, created_at=datetime.now(UTC) - timedelta(hours=2)
        )
    )
    await async_session.commit()

    body = (await api_client.get(_url(fanfare))).json()

    assert body["status"] == "failed"


async def test_an_export_past_its_days_shows_as_expired(
    api_client, async_session, fake_redis
):
    """Before the nightly purge, an archive past its days is no longer offered."""
    fanfare, _ = await _signed_in(async_session, fake_redis, api_client)
    past = datetime.now(UTC) - timedelta(days=8)
    async_session.add(
        BandExport(
            fanfare_id=fanfare.id,
            status=BandExportStatus.READY,
            filename="band-exports/old/a.zip",
            ready_at=past,
            expires_at=past + timedelta(days=7),
            created_at=past,
        )
    )
    await async_session.commit()

    body = (await api_client.get(_url(fanfare))).json()

    assert body["status"] == "expired"
    assert body["url"] is None


async def test_a_read_only_band_can_be_exported(
    api_client, async_session, fake_redis, queued, monkeypatch
):
    """Nothing can be changed in a read-only band, but it can be exported."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )
    fanfare, _ = await _signed_in(
        async_session,
        fake_redis,
        api_client,
        created_at=datetime(2020, 1, 1, tzinfo=UTC),
    )
    assert await is_read_only(async_session, fanfare, datetime.now(UTC))

    response = await api_client.post(_url(fanfare))

    assert response.status_code == 202
    assert len(queued) == 1
