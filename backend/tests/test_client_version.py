from datetime import UTC, datetime
from uuid import uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select
from starlette.datastructures import Headers

from fanfaron.admin import _build_date
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import ClientVersion, User
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.client_version import (
    Client,
    client_from_headers,
    record_client_version,
)
from fanfaron.services.export import build_export
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import UserFactory

WEB = {"X-Client-Build": "1795123281441", "X-Client-Platform": "web"}
ANDROID = {
    "X-Client-Build": "1795123281441",
    "X-Client-Platform": "android",
    "X-Client-Native": "29875540",
}


@pytest.fixture
async def fake_redis():
    """A Redis of the test's own."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client on the test's database and Redis."""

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


async def _signed_in(session: AsyncSession, fake_redis, client: AsyncClient):
    """Create a user and sign the client in as them."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return user


async def _versions(session: AsyncSession) -> list[ClientVersion]:
    """Every recorded version, freshly read."""
    session.expire_all()
    result = await session.execute(
        select(ClientVersion).order_by(ClientVersion.platform, ClientVersion.build)
    )
    return list(result.scalars())


@pytest.mark.parametrize(
    ("headers", "client"),
    [
        ({}, None),
        ({"X-Client-Platform": "web"}, None),
        ({"X-Client-Build": "1795 123"}, None),
        ({"X-Client-Build": "1" * 33}, None),
        (WEB, Client("web", "1795123281441", None)),
        (ANDROID, Client("android", "1795123281441", "29875540")),
        (
            {"X-Client-Build": "1", "X-Client-Platform": "fridge"},
            Client("other", "1", None),
        ),
        (
            {"X-Client-Build": "1", "X-Client-Native": "<script>"},
            Client("other", "1", None),
        ),
    ],
)
def test_the_client_comes_from_the_headers(headers, client):
    """A build is required and must be plain. An unknown platform reads as
    other, and a malformed native build is left out."""
    assert client_from_headers(Headers(headers)) == client


@pytest.mark.asyncio
async def test_a_signed_in_request_records_the_version(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """One row per platform and build, with the native build."""
    user_id = (await _signed_in(async_session, fake_redis, test_client)).id

    await test_client.get("/api/auth/me", headers=WEB)
    await test_client.get("/api/auth/me", headers=ANDROID)

    versions = await _versions(async_session)
    assert [(v.user_id, v.platform, v.build, v.native_build) for v in versions] == [
        (user_id, "android", "1795123281441", "29875540"),
        (user_id, "web", "1795123281441", None),
    ]


@pytest.mark.asyncio
async def test_the_same_build_is_written_once_every_few_hours(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A second request with the same build leaves the row alone. A new build
    gets a row of its own at once, and the old one keeps when it was last
    seen."""
    await _signed_in(async_session, fake_redis, test_client)
    await test_client.get("/api/auth/me", headers=WEB)
    (first,) = await _versions(async_session)
    seen = first.updated_at

    await test_client.get("/api/auth/me", headers=WEB)
    (same,) = await _versions(async_session)
    assert same.updated_at == seen

    await test_client.get(
        "/api/auth/me", headers={**WEB, "X-Client-Build": "1795999999999"}
    )
    older, newer = await _versions(async_session)
    assert (older.build, older.updated_at) == ("1795123281441", seen)
    assert newer.build == "1795999999999"


@pytest.mark.asyncio
async def test_a_client_without_the_headers_reads_as_unknown(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A client from before the headers is seen too, so that its last use
    shows."""
    await _signed_in(async_session, fake_redis, test_client)

    response = await test_client.get("/api/auth/me")

    assert response.status_code == 200
    (version,) = await _versions(async_session)
    assert (version.platform, version.build, version.native_build) == (
        "unknown",
        "unknown",
        None,
    )


@pytest.mark.asyncio
async def test_the_preloaded_session_check_records_no_version(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The web app's first session check comes without the headers, in no-cors
    mode: it does not count as a client from before the headers."""
    await _signed_in(async_session, fake_redis, test_client)

    response = await test_client.get(
        "/api/auth/me", headers={"Sec-Fetch-Mode": "no-cors"}
    )

    assert response.status_code == 200
    assert await _versions(async_session) == []


@pytest.mark.asyncio
async def test_a_request_tags_its_errors_with_the_version(
    test_client: AsyncClient, monkeypatch
):
    """Signed in or not, an error report says which version of the app sent
    the request."""
    tags: dict[str, str] = {}
    monkeypatch.setattr(
        "fanfaron.services.client_version.sentry_sdk.set_tag", tags.__setitem__
    )

    await test_client.get("/api/config", headers=ANDROID)

    assert tags == {
        "client.platform": "android",
        "client.build": "1795123281441",
        "client.native_build": "29875540",
    }


@pytest.mark.asyncio
async def test_a_request_without_the_headers_sets_no_tag(
    test_client: AsyncClient, monkeypatch
):
    """Nothing to say, so nothing is said."""
    tags: dict[str, str] = {}
    monkeypatch.setattr(
        "fanfaron.services.client_version.sentry_sdk.set_tag", tags.__setitem__
    )

    await test_client.get("/api/config", headers=WEB | {"X-Client-Build": ""})

    assert tags == {}


@pytest.mark.asyncio
async def test_the_export_lists_the_versions(async_session: AsyncSession):
    """The versions are personal data like the rest of the account."""
    user = UserFactory()
    async_session.add(user)
    await async_session.flush()
    seen = datetime(2026, 11, 24, 12, tzinfo=UTC)
    async_session.add(
        ClientVersion(
            user_id=user.id,
            platform="web",
            build="1795123281441",
            created_at=seen,
            updated_at=seen,
        )
    )
    await async_session.commit()

    result = await build_export(async_session, user)

    assert result["account"]["app_versions"] == [
        {
            "platform": "web",
            "build": "1795123281441",
            "native_build": None,
            "first_seen_at": seen.isoformat(),
            "last_seen_at": seen.isoformat(),
        }
    ]


@pytest.mark.parametrize(
    ("build", "shown"),
    [
        ("1795123281441", "Nov 19, 2026, 22:21"),
        ("abc123", "abc123"),
        ("9" * 32, "9" * 32),
    ],
)
def test_the_backoffice_shows_a_web_build_as_its_date(build, shown):
    """A timestamp reads as the day and time it was made, in Paris. Anything else,
    a number too large for a date included, reads as it came."""
    version = ClientVersion(platform="web", build=build)
    assert _build_date(version, "build") == shown


@pytest.mark.asyncio
async def test_a_failed_write_leaves_the_request_alone(
    async_session: AsyncSession, fake_redis
):
    """The request goes on with its session usable, and the next one tries
    again."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    user_id = user.id
    stranger = uuid7()

    await record_client_version(
        async_session, fake_redis, stranger, Client("web", "1", None)
    )

    assert await _versions(async_session) == []
    assert await fake_redis.keys("client-version:*") == []
    assert (await async_session.get(User, user_id)) is not None


@pytest.mark.asyncio
async def test_a_session_with_pending_changes_is_not_committed(
    async_session: AsyncSession, fake_redis
):
    """A change made before the user is known stays for the route to commit
    or drop."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    user.name = "Not yet saved"

    await record_client_version(
        async_session, fake_redis, user.id, Client("web", "1", None)
    )

    await async_session.rollback()
    assert await _versions(async_session) == []
