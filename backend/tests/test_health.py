import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.routers.dependencies import get_redis


@pytest.mark.asyncio
async def test_health(client: AsyncClient) -> None:
    """Liveness: the API process is up."""
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": None}


async def test_health_says_the_version(client: AsyncClient, monkeypatch) -> None:
    """An API built into an image says which commit it runs."""
    monkeypatch.setattr(settings, "fanfaron_version", "b42fe1e7")

    response = await client.get("/api/health")

    assert response.json()["version"] == "b42fe1e7"


@pytest.mark.asyncio
async def test_health_ready_ok(async_session):
    """Readiness returns 200 when Postgres and Redis answer."""
    app.dependency_overrides[get_session] = lambda: async_session
    app.dependency_overrides[get_redis] = lambda: fakeredis.aioredis.FakeRedis()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t"
        ) as c:
            response = await c.get("/api/health/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


@pytest.mark.asyncio
async def test_health_ready_unavailable(async_session):
    """Readiness returns 503 when a dependency is unreachable."""

    class _BrokenRedis:
        async def ping(self):
            raise ConnectionError("redis down")

    app.dependency_overrides[get_session] = lambda: async_session
    app.dependency_overrides[get_redis] = lambda: _BrokenRedis()
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://t"
        ) as c:
            response = await c.get("/api/health/ready")
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 503
