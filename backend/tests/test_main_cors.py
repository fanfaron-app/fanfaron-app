import pytest


@pytest.mark.asyncio
async def test_cors_preflight_allows_capacitor_origin(client):
    """The Capacitor mobile origin is allowed to call the API cross-origin."""
    response = await client.options(
        "/api/health",
        headers={
            "Origin": "capacitor://localhost",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.headers["access-control-allow-origin"] == "capacitor://localhost"
    assert response.headers["access-control-allow-credentials"] == "true"


@pytest.mark.asyncio
async def test_cors_rejects_unknown_origin(client):
    """An unlisted origin gets no allow-origin header (browser blocks it)."""
    response = await client.options(
        "/api/health",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert "access-control-allow-origin" not in response.headers


@pytest.mark.asyncio
async def test_cors_preflight_answer_is_cached_for_hours(client):
    """A preflight holds long enough that a sync pass does not repeat it."""
    response = await client.options(
        "/api/health",
        headers={
            "Origin": "capacitor://localhost",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    assert response.headers["access-control-max-age"] == "7200"


@pytest.mark.asyncio
async def test_cors_lets_the_app_read_how_long_to_wait(client):
    """A cross-origin response lets the app read Retry-After, which a refused
    login uses to say how long to wait."""
    response = await client.get(
        "/api/health", headers={"Origin": "capacitor://localhost"}
    )

    exposed = response.headers["access-control-expose-headers"].lower()
    assert "retry-after" in exposed
