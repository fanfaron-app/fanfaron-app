from datetime import date

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError

from fanfaron.config import Settings, settings


@pytest.mark.asyncio
async def test_public_config_default(client: AsyncClient):
    """SMS login is advertised as enabled by default."""
    response = await client.get("/api/config")
    assert response.status_code == 200
    assert response.json() == {
        "sms_enabled": True,
        "sms_allowed_regions": ["FR"],
        "default_phone_country": "FR",
        "sentry_dsn": None,
        "sentry_environment": None,
        "billing_launched": False,
    }


@pytest.mark.asyncio
async def test_public_config_billing_launched(client: AsyncClient, monkeypatch):
    """Once billing is launched, the board sees the subscription."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    response = await client.get("/api/config")
    assert response.json()["billing_launched"] is True


@pytest.mark.asyncio
async def test_public_config_sms_disabled(client: AsyncClient, monkeypatch):
    """The kill-switch is reflected in the public config the SPA reads."""
    monkeypatch.setattr(settings, "sms_enabled", False)
    response = await client.get("/api/config")
    assert response.json()["sms_enabled"] is False


@pytest.mark.asyncio
async def test_public_config_phone_country(client: AsyncClient, monkeypatch):
    """The SPA needs the region to read a number written without its prefix."""
    monkeypatch.setattr(settings, "default_phone_country", "BE")
    response = await client.get("/api/config")
    assert response.json()["default_phone_country"] == "BE"


@pytest.mark.asyncio
async def test_public_config_error_tracking(client: AsyncClient, monkeypatch):
    """The SPA reports its errors to the backend's project, under its
    environment."""
    dsn = "https://key@bugs.example.org/14"
    monkeypatch.setattr(settings, "sentry_dsn", dsn)
    monkeypatch.setattr(settings, "sentry_environment", "staging")
    response = await client.get("/api/config")
    assert response.json()["sentry_dsn"] == dsn
    assert response.json()["sentry_environment"] == "staging"


def test_app_host_comes_from_app_url():
    """Links and SMS name the site by the host of the app URL."""
    assert Settings(app_url="https://dev.fanfaron.app").app_host == "dev.fanfaron.app"


def test_app_url_without_a_scheme_is_refused():
    """A bare domain would put "None" in every login SMS."""
    with pytest.raises(ValidationError):
        Settings(app_url="fanfaron.app")


def test_an_empty_minimum_build_serves_every_build(monkeypatch):
    """An empty MIN_CLIENT_BUILD, as left in an env file, is no minimum."""
    monkeypatch.setenv("MIN_CLIENT_BUILD", "")
    assert Settings().min_client_build is None
    monkeypatch.setenv("MIN_CLIENT_BUILD", "1795123281441")
    assert Settings().min_client_build == 1795123281441
