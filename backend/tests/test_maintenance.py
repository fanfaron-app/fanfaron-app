import pytest
from httpx2 import AsyncClient

from fanfaron.config import settings


@pytest.mark.asyncio
async def test_maintenance_blocks_api(client: AsyncClient, monkeypatch):
    """Maintenance mode answers 503 with a marker the SPA can detect."""
    monkeypatch.setattr(settings, "maintenance_mode", True)
    response = await client.get("/api/config")
    assert response.status_code == 503
    assert response.json() == {"detail": "Service under maintenance"}
    assert response.headers["x-maintenance"] == "1"
    assert response.headers["retry-after"] == "3600"


@pytest.mark.asyncio
async def test_maintenance_exempts_health(client: AsyncClient, monkeypatch):
    """Health probes stay up during maintenance so containers aren't recycled."""
    monkeypatch.setattr(settings, "maintenance_mode", True)
    response = await client.get("/api/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
