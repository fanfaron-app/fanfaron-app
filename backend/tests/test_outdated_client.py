import pytest
from httpx2 import AsyncClient

from fanfaron.config import settings
from fanfaron.services.client_version import Client, is_outdated

MINIMUM = 1795123281441


def _app(build: str) -> dict[str, str]:
    """The headers of the app at this build."""
    return {"X-Client-Build": build, "X-Client-Platform": "android"}


@pytest.fixture
def minimum(monkeypatch):
    """Serve only the builds from MINIMUM on."""
    monkeypatch.setattr(settings, "min_client_build", MINIMUM)


@pytest.mark.parametrize(
    ("client", "minimum", "outdated"),
    [
        (Client("web", str(MINIMUM - 1), None), MINIMUM, True),
        (Client("web", str(MINIMUM), None), MINIMUM, False),
        (Client("web", str(MINIMUM + 1), None), MINIMUM, False),
        (Client("web", "1.2.3", None), MINIMUM, False),
        (Client("web", "1", None), None, False),
        (None, MINIMUM, False),
    ],
)
def test_an_app_is_outdated_below_the_minimum(client, minimum, outdated):
    """Only a numeric build under the minimum is outdated."""
    assert is_outdated(client, minimum) is outdated


@pytest.mark.asyncio
@pytest.mark.usefixtures("minimum")
async def test_an_outdated_app_is_asked_to_update(client: AsyncClient):
    """An app older than the minimum gets 426 with a marker it can detect."""
    response = await client.get("/api/config", headers=_app(str(MINIMUM - 1)))
    assert response.status_code == 426
    assert response.json() == {
        "detail": "This version of the app is no longer supported",
        "code": "client_outdated",
    }
    assert response.headers["x-client-outdated"] == "1"


@pytest.mark.asyncio
@pytest.mark.usefixtures("minimum")
async def test_a_recent_app_is_served(client: AsyncClient):
    """The first build that works with the API, and those after it, pass."""
    for build in (MINIMUM, MINIMUM + 1):
        response = await client.get("/api/config", headers=_app(str(build)))
        assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("minimum")
async def test_a_caller_without_a_build_is_served(client: AsyncClient):
    """A client from before the headers, or any other caller, is never
    blocked: nothing tells it apart from a legitimate one."""
    response = await client.get("/api/config")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_every_build_is_served_without_a_minimum(client: AsyncClient):
    """No minimum, the default, serves even the oldest app."""
    response = await client.get("/api/config", headers=_app("1"))
    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.usefixtures("minimum")
async def test_an_outdated_app_still_reaches_health_and_error_reports(
    client: AsyncClient,
):
    """Probes still answer, and the errors of old builds still come in."""
    old = _app(str(MINIMUM - 1))
    assert (await client.get("/api/health", headers=old)).status_code == 200
    # Error tracking is off in the tests: the relay answers 404, not 426.
    reported = await client.post("/api/client-errors", headers=old, content=b"")
    assert reported.status_code == 404


@pytest.mark.asyncio
@pytest.mark.usefixtures("minimum")
async def test_the_mobile_app_can_read_the_marker(client: AsyncClient):
    """The packaged app calls the API from another origin: CORS must let it
    read the marker."""
    response = await client.get(
        "/api/config",
        headers={**_app(str(MINIMUM - 1)), "Origin": "https://localhost"},
    )
    assert response.status_code == 426
    exposed = response.headers["access-control-expose-headers"]
    assert "X-Client-Outdated" in exposed
