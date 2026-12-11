"""The refusal of a write a browser was talked into making from elsewhere.

`SameSite=Lax` is computed on the site, so it does not separate the app from a
page on a sibling subdomain — and the media host serves files the public
uploads. These cover the separation that does.
"""

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE


@pytest.fixture
async def bare_client(async_session):
    """A client that sends no fetch metadata of its own, unlike `client`.

    Every session it presents is unknown, so a request the gate lets through
    stops at 401 — which is how these tests tell "allowed" from "refused".
    """
    redis = fakeredis.aioredis.FakeRedis()
    app.dependency_overrides[get_session] = lambda: async_session
    app.dependency_overrides[get_redis] = lambda: redis

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    app.dependency_overrides.clear()


@pytest.mark.asyncio
@pytest.mark.parametrize("fetch_site", ["same-site", "cross-site"])
async def test_a_cookie_write_from_another_origin_is_refused(bare_client, fetch_site):
    """`same-site` included, which is precisely the media-domain case."""
    bare_client.cookies.set(SESSION_COOKIE, "whatever")

    response = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "Taken over"},
        headers={"Sec-Fetch-Site": fetch_site},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Cross-site request"


@pytest.mark.asyncio
@pytest.mark.parametrize("fetch_site", ["same-origin", "none"])
async def test_the_app_and_a_typed_url_are_let_through(bare_client, fetch_site):
    """Let through by this gate, then refused by the session that isn't one."""
    bare_client.cookies.set(SESSION_COOKIE, "not a real session")

    response = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "Legitimate"},
        headers={"Sec-Fetch-Site": fetch_site},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_a_read_is_never_refused(bare_client):
    """Forgery is about writing; a cross-site GET cannot be read back anyway."""
    bare_client.cookies.set(SESSION_COOKIE, "whatever")

    response = await bare_client.get(
        "/api/auth/me", headers={"Sec-Fetch-Site": "cross-site"}
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_a_bearer_token_is_exempt(bare_client):
    """A token has to be put on the request on purpose, so it cannot be forged.

    The native app authenticates this way and reaches the API from an origin
    that is cross-site by construction (`capacitor://localhost`).
    """
    response = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "From the app"},
        headers={
            "Authorization": "Bearer not-a-real-session",
            "Sec-Fetch-Site": "cross-site",
        },
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_a_write_without_a_session_is_not_this_gate_s_business(bare_client):
    """Logging in is a POST from nowhere in particular, and carries no cookie."""
    response = await bare_client.post(
        "/api/auth/login",
        json={"identifier": "someone@example.com"},
        headers={"Sec-Fetch-Site": "cross-site"},
    )

    assert response.status_code != 403


@pytest.mark.asyncio
async def test_a_client_sending_no_fetch_metadata_falls_back_to_the_origin(
    bare_client,
):
    """Pre-2023 browsers, and anything else that speaks HTTP by hand."""
    bare_client.cookies.set(SESSION_COOKIE, "whatever")

    refused = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "x"},
        headers={"Origin": "https://media.test"},
    )
    accepted = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "x"},
        headers={"Origin": "http://test"},
    )

    assert refused.status_code == 403
    assert accepted.status_code == 401


@pytest.mark.asyncio
async def test_a_cookie_write_with_no_provenance_at_all_is_refused(bare_client):
    """Neither header: nothing says a browser meant this, so it does not pass.

    Failing closed rather than open is what the guidance asks for, and it costs
    nothing here — the one non-browser client is the app, and it holds a token.
    """
    bare_client.cookies.set(SESSION_COOKIE, "whatever")

    response = await bare_client.patch("/api/auth/profile", json={"name": "x"})

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_the_native_app_origin_is_allowed_without_fetch_metadata(bare_client):
    """A configured origin passes the fallback, cookie or not."""
    bare_client.cookies.set(SESSION_COOKIE, "whatever")

    response = await bare_client.patch(
        "/api/auth/profile",
        json={"name": "x"},
        headers={"Origin": "capacitor://localhost"},
    )

    assert response.status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("fetch_site", ["same-site", "cross-site"])
async def test_a_backoffice_write_from_another_origin_is_refused(
    bare_client, fetch_site
):
    """The backoffice holds no session of ours, so nothing else covered it.

    It is authenticated by the reverse proxy's OIDC gate, whose cookie the
    browser attaches just as readily — and SQLAdmin has no token of its own.
    """
    response = await bare_client.post(
        "/admin/user/create",
        data={"name": "Taken over"},
        headers={"Sec-Fetch-Site": fetch_site},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Cross-site request"


@pytest.mark.asyncio
async def test_a_backoffice_write_from_the_backoffice_is_let_through(bare_client):
    """Negative control: the gate refuses the provenance, not the route.

    The path is deliberately one SQLAdmin does not serve. A real view answers
    from the application engine, which no fixture overrides, so the test would
    pass or fail on whether a development database happened to sit on the
    machine. Reaching the routing at all is the whole point here: the gate
    answers 403 before it, so a 404 says the write was let through.
    """
    response = await bare_client.post(
        "/admin/no-such-view/create",
        data={"name": "Legitimate"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_the_backoffice_rule_stops_at_the_path_segment(bare_client):
    """`/administration` would belong to somebody else; a prefix test would take
    it, and the same slip in the other direction is what leaves a gap."""
    response = await bare_client.post(
        "/administration",
        json={},
        headers={"Sec-Fetch-Site": "cross-site"},
    )

    assert response.status_code == 404
