from httpx2 import AsyncClient

from fanfaron.config import settings
from fanfaron.main import app
from fanfaron.routers.dependencies import get_redis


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


async def test_health_ready_ok(api_client):
    """Readiness returns 200 when Postgres and Redis answer."""
    response = await api_client.get("/api/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ready"}


async def test_health_ready_unavailable(api_client, monkeypatch):
    """Readiness returns 503 when a dependency is unreachable."""

    class _BrokenRedis:
        async def ping(self):
            raise ConnectionError("redis down")

    monkeypatch.setitem(app.dependency_overrides, get_redis, lambda: _BrokenRedis())
    response = await api_client.get("/api/health/ready")

    assert response.status_code == 503
