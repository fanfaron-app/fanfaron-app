"""The demo band routes, and how the other routes treat a demo band."""

from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from starlette.requests import Request

from fanfaron.admin import UserAdmin, _real_bands
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import Event, Fanfare, InvitationLink, MusicianRole, User
from fanfaron.routers import demo as demo_router
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.demo import (
    HUGO,
    DemoBand,
    build_demo,
    build_second_demo,
    demo_of,
    second_demo_of,
)
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    EventFactory,
    FanfareFactory,
    MusicianFactory,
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
        """The test's session."""
        yield async_session

    async def override_redis():
        """The test's Redis."""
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


@pytest.fixture(autouse=True)
def thumbnails(monkeypatch):
    """The thumbnails the routes ask the worker for."""
    asked: list[str] = []
    monkeypatch.setattr(
        demo_router, "schedule_thumbnail", lambda name, _type: asked.append(name)
    )
    return asked


async def _signed_in(
    client: AsyncClient, redis, session: AsyncSession, **fields: object
) -> User:
    """An account with a name, signed in on the client."""
    user = UserFactory(locale="en", **fields)
    session.add(user)
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(redis, user.id))
    return user


async def _real_band(session: AsyncSession, user: User) -> Fanfare:
    """A real band with the user on its board."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.flush()
    session.add(
        MusicianFactory(
            user_id=user.id,
            fanfare_id=fanfare.id,
            role=MusicianRole.BOARD,
        )
    )
    await session.commit()
    return fanfare


async def _demo_band(session: AsyncSession, user: User) -> Fanfare:
    """The user's demo band, committed."""
    demo = await build_demo(session, user, datetime.now(UTC))
    await session.commit()
    return demo.fanfare


# --- Open, start over, leave ------------------------------------------------


async def test_opening_needs_an_account(test_client):
    """Opening needs an account."""
    response = await test_client.post("/api/demo")

    assert response.status_code == 401


async def test_opening_builds_the_demo_once(
    test_client, fake_redis, async_session, thumbnails
):
    """Opening builds the demo once."""
    user = await _signed_in(test_client, fake_redis, async_session)

    first = await test_client.post("/api/demo")
    again = await test_client.post("/api/demo")

    assert first.status_code == again.status_code == 200
    assert first.json() == again.json()
    demo = await demo_of(async_session, user.id)
    assert demo is not None
    assert first.json()["slug"] == demo.slug
    assert len(thumbnails) == 48


async def test_opening_twice_at_once_returns_the_band_built_first(
    test_client, fake_redis, async_session, monkeypatch
):
    """Opening twice at once returns the band built first."""
    user = await _signed_in(test_client, fake_redis, async_session)
    other = await _demo_band(async_session, user)
    found = iter([None, other])

    async def racing_demo_of(_session, _user_id):
        """No demo at first, then the one another request built."""
        return next(found)

    async def failing_build(_session, _user, **_options):
        """Fail as when another request built the demo first."""
        raise IntegrityError("insert", {}, Exception("duplicate"))

    monkeypatch.setattr(demo_router, "demo_of", racing_demo_of)
    monkeypatch.setattr(demo_router, "_build", failing_build)

    response = await test_client.post("/api/demo")

    assert response.json() == {"slug": other.slug}


async def test_a_failure_that_built_nothing_is_raised(
    test_client, fake_redis, async_session, monkeypatch
):
    """A failure that built nothing is raised."""
    await _signed_in(test_client, fake_redis, async_session)

    async def no_demo(_session, _user_id):
        """No demo, ever."""
        return None

    async def failing_build(_session, _user, **_options):
        """Fail for another reason."""
        raise IntegrityError("insert", {}, Exception("broken"))

    monkeypatch.setattr(demo_router, "demo_of", no_demo)
    monkeypatch.setattr(demo_router, "_build", failing_build)

    with pytest.raises(IntegrityError):
        await test_client.post("/api/demo")


async def test_a_build_that_is_not_committed_leaves_no_file_behind(
    test_client, fake_redis, async_session, monkeypatch, storage_dir
):
    """A build that is not committed leaves no file behind."""
    await _signed_in(test_client, fake_redis, async_session)
    commit = async_session.commit
    build = demo_router.build_demo
    builds: list[DemoBand] = []

    async def counted_build(session, user, now):
        """Build a demo and keep it, to look at its files."""
        builds.append(await build(session, user, now))
        return builds[-1]

    lost: list[str] = []

    async def racing_commit():
        # The first build loses a race when it commits.
        """Fail the first commit, as when another request commits first."""
        if builds and not lost:
            lost.extend(builds[0].files.public)
            raise IntegrityError("insert", {}, Exception("duplicate"))

        await commit()

    monkeypatch.setattr(demo_router, "build_demo", counted_build)
    monkeypatch.setattr(async_session, "commit", racing_commit)

    response = await test_client.post("/api/demo")

    assert response.status_code == 200
    assert len(builds) == 2
    assert len(lost) == 13
    assert not any((storage_dir / name).exists() for name in lost)


async def test_starting_over_replaces_the_demo(test_client, fake_redis, async_session):
    """Starting over replaces the demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    old = await _demo_band(async_session, user)

    response = await test_client.post("/api/demo/reset")

    assert response.status_code == 200
    demo = await demo_of(async_session, user.id)
    assert demo is not None
    assert response.json()["slug"] == demo.slug != old.slug
    assert await async_session.get(Fanfare, old.id) is None


async def test_starting_over_without_a_demo_builds_one(
    test_client, fake_redis, async_session
):
    """Starting over without a demo builds one."""
    user = await _signed_in(test_client, fake_redis, async_session)

    response = await test_client.post("/api/demo/reset")

    assert response.status_code == 200
    assert await demo_of(async_session, user.id) is not None


async def test_starting_over_is_limited(test_client, fake_redis, async_session):
    """Starting over is limited."""
    user = await _signed_in(test_client, fake_redis, async_session)
    for _ in range(5):
        assert (await test_client.post("/api/demo/reset")).status_code == 200

    kept = await demo_of(async_session, user.id)

    response = await test_client.post("/api/demo/reset")

    assert response.status_code == 429
    assert response.json()["code"] == "too_many_requests"
    assert int(response.headers["Retry-After"]) > 0
    # Refused before anything is deleted: the demo is still there.
    assert await demo_of(async_session, user.id) == kept


async def test_every_build_counts_against_the_cap(
    test_client, fake_redis, async_session
):
    """Every build counts against the cap."""
    await _signed_in(test_client, fake_redis, async_session)
    for _ in range(5):
        assert (await test_client.post("/api/demo")).status_code == 200
        assert (await test_client.delete("/api/demo")).status_code == 204

    response = await test_client.post("/api/demo")

    assert response.status_code == 429


async def test_an_owner_who_left_the_band_gets_a_new_demo(
    test_client, fake_redis, async_session
):
    """An owner who left the band gets a new demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    old = await _demo_band(async_session, user)
    left = await test_client.post(f"/api/fanfare/{old.slug}/leave")
    assert left.status_code == 200

    response = await test_client.post("/api/demo")

    demo = await demo_of(async_session, user.id)
    assert demo is not None
    assert response.json()["slug"] == demo.slug != old.slug


async def test_leaving_deletes_the_demo(test_client, fake_redis, async_session):
    """Leaving deletes the demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    await _demo_band(async_session, user)

    response = await test_client.delete("/api/demo")

    assert response.status_code == 204
    assert await demo_of(async_session, user.id) is None


async def test_leaving_without_a_demo_changes_nothing(
    test_client, fake_redis, async_session
):
    """Leaving without a demo changes nothing."""
    await _signed_in(test_client, fake_redis, async_session)

    response = await test_client.delete("/api/demo")

    assert response.status_code == 204


# --- The second band --------------------------------------------------------


async def _with_second(session: AsyncSession, user: User) -> tuple[Fanfare, Fanfare]:
    """The user's demo band and its second band, committed."""
    demo = await _demo_band(session, user)
    second = await build_second_demo(session, demo, user, datetime.now(UTC))
    await session.commit()
    return demo, second.fanfare


async def test_adding_the_second_band_needs_a_demo(
    test_client, fake_redis, async_session
):
    """Adding the second band needs a demo the owner is still in."""
    user = await _signed_in(test_client, fake_redis, async_session)

    without = await test_client.post("/api/demo/second")
    demo = await _demo_band(async_session, user)
    assert (await test_client.post(f"/api/fanfare/{demo.slug}/leave")).is_success
    left = await test_client.post("/api/demo/second")

    assert without.status_code == left.status_code == 404
    assert without.json()["code"] == "not_found"


async def test_adding_the_second_band_builds_it_once(
    test_client, fake_redis, async_session
):
    """Adding the second band builds it once."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo = await _demo_band(async_session, user)

    first = await test_client.post("/api/demo/second")
    again = await test_client.post("/api/demo/second")

    assert first.status_code == again.status_code == 200
    second = await second_demo_of(async_session, demo)
    assert second is not None
    assert first.json() == again.json() == {"slug": second.slug}


async def test_an_owner_who_left_the_second_band_gets_a_new_one(
    test_client, fake_redis, async_session
):
    """An owner who left the second band through its pages gets a new one."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo, old = await _with_second(async_session, user)
    left = await test_client.post(f"/api/fanfare/{old.slug}/leave")
    assert left.status_code == 200

    response = await test_client.post("/api/demo/second")

    second = await second_demo_of(async_session, demo)
    assert second is not None
    assert response.json()["slug"] == second.slug != old.slug


async def test_adding_the_second_band_twice_at_once_returns_the_first(
    test_client, fake_redis, async_session, monkeypatch
):
    """Adding the second band twice at once returns the band added first."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo, second = await _with_second(async_session, user)
    calls: list[object] = []

    async def racing_second_demo_of(session, parent):
        """None at first, as before the other request committed."""
        calls.append(parent)
        return None if len(calls) == 1 else await second_demo_of(session, parent)

    monkeypatch.setattr(demo_router, "second_demo_of", racing_second_demo_of)

    response = await test_client.post("/api/demo/second")

    assert response.status_code == 200
    assert response.json()["slug"] == second.slug
    assert await second_demo_of(async_session, demo) == second


async def test_a_failure_that_added_no_second_band_is_raised(
    test_client, fake_redis, async_session, monkeypatch
):
    """A failure that added no second band is raised."""
    user = await _signed_in(test_client, fake_redis, async_session)
    await _demo_band(async_session, user)

    async def none(_session, _parent):
        """No second band, ever."""
        return None

    async def failing_build(*_args):
        """Fail as a duplicate would."""
        raise IntegrityError("insert", {}, Exception("broken"))

    monkeypatch.setattr(demo_router, "second_demo_of", none)
    monkeypatch.setattr(demo_router, "build_second_demo", failing_build)

    with pytest.raises(IntegrityError):
        await test_client.post("/api/demo/second")


async def test_a_second_band_not_committed_leaves_no_logo_behind(
    test_client, fake_redis, async_session, monkeypatch, storage_dir
):
    """A second band that is not committed leaves no logo behind."""
    user = await _signed_in(test_client, fake_redis, async_session)
    await _demo_band(async_session, user)
    logos = set(storage_dir.glob("logo-*"))

    async def failing_commit():
        """Fail the commit."""
        raise IntegrityError("insert", {}, Exception("broken"))

    monkeypatch.setattr(async_session, "commit", failing_commit)

    with pytest.raises(IntegrityError):
        await test_client.post("/api/demo/second")

    assert set(storage_dir.glob("logo-*")) == logos


async def test_turning_the_second_band_off_keeps_the_demo(
    test_client, fake_redis, async_session
):
    """Turning the second band off deletes it alone."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo, second = await _with_second(async_session, user)

    response = await test_client.delete("/api/demo/second")

    assert response.status_code == 204
    assert await demo_of(async_session, user.id) == demo
    assert await async_session.get(Fanfare, second.id) is None


async def test_turning_off_a_second_band_not_there_changes_nothing(
    test_client, fake_redis, async_session
):
    """Turning off a second band that is not there changes nothing."""
    user = await _signed_in(test_client, fake_redis, async_session)

    without_demo = await test_client.delete("/api/demo/second")
    await _demo_band(async_session, user)
    without_second = await test_client.delete("/api/demo/second")

    assert without_demo.status_code == without_second.status_code == 204
    assert await demo_of(async_session, user.id) is not None


async def test_starting_over_brings_the_second_band_back(
    test_client, fake_redis, async_session
):
    """Starting over a demo with a second band brings both back as new."""
    user = await _signed_in(test_client, fake_redis, async_session)
    old, old_second = await _with_second(async_session, user)

    response = await test_client.post("/api/demo/reset")

    assert response.status_code == 200
    demo = await demo_of(async_session, user.id)
    assert demo is not None
    assert demo.id != old.id
    second = await second_demo_of(async_session, demo)
    assert second is not None
    assert second.id != old_second.id
    assert await async_session.get(Fanfare, old_second.id) is None


async def test_leaving_deletes_the_second_band_too(
    test_client, fake_redis, async_session
):
    """Leaving the demo deletes its second band too."""
    user = await _signed_in(test_client, fake_redis, async_session)
    _demo, second = await _with_second(async_session, user)

    response = await test_client.delete("/api/demo")

    assert response.status_code == 204
    assert await async_session.get(Fanfare, second.id) is None


async def test_the_account_lists_the_second_band_after_the_demo(
    test_client, fake_redis, async_session
):
    """The account lists the second band after the demo, so that the apps
    installed before it take the first one as the demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo, second = await _with_second(async_session, user)

    response = await test_client.get("/api/auth/me")

    bands = [
        (band["slug"], band["is_demo"], band["is_second_demo"])
        for band in response.json()["fanfares"]
    ]
    assert bands == [(demo.slug, True, False), (second.slug, True, True)]


# --- The demo in use --------------------------------------------------------


async def test_a_visit_keeps_the_demo(test_client, fake_redis, async_session):
    """A visit keeps the demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo = await _demo_band(async_session, user)
    demo.demo_opened_at = datetime.now(UTC) - timedelta(days=10)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{demo.slug}/musicians")

    assert response.status_code == 200
    await async_session.refresh(demo)
    assert datetime.now(UTC) - demo.demo_opened_at < timedelta(minutes=1)


async def test_the_account_lists_its_demo(test_client, fake_redis, async_session):
    """The account lists its demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    real = await _real_band(async_session, user)
    demo = await _demo_band(async_session, user)

    response = await test_client.get("/api/auth/me")

    flags = {band["slug"]: band["is_demo"] for band in response.json()["fanfares"]}
    assert flags == {real.slug: False, demo.slug: True}


@pytest.mark.parametrize(
    "path", ["/api/auth/events", "/api/auth/announcements", "/api/auth/pieces"]
)
async def test_the_all_bands_lists_show_the_demo(
    test_client, fake_redis, async_session, path
):
    """The all-bands lists show the demo, as any band of the user."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo = await _demo_band(async_session, user)

    response = await test_client.get(path)

    assert response.status_code == 200
    body = response.json()
    items = body["items"] if isinstance(body, dict) else body
    assert items
    assert {item["fanfare_slug"] for item in items} == {demo.slug}


async def test_the_all_bands_feed_shows_the_demo(
    test_client, fake_redis, async_session
):
    """The all-bands feed shows the demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    await _demo_band(async_session, user)

    response = await test_client.get("/api/auth/activity")

    assert response.json()["items"]


async def test_a_demo_event_clashes_with_a_real_one(
    test_client, fake_redis, async_session
):
    """A demo event and a real one at the same time clash, both ways."""
    user = await _signed_in(test_client, fake_redis, async_session)
    real = await _real_band(async_session, user)
    demo = await _demo_band(async_session, user)
    demo_event = (
        (
            await async_session.execute(
                select(Event).where(col(Event.fanfare_id) == demo.id)
            )
        )
        .scalars()
        .first()
    )
    real_event = EventFactory(
        fanfare_id=real.id,
        start_date=demo_event.start_date,
        end_date=demo_event.end_date,
    )
    async_session.add(real_event)
    await async_session.commit()

    from_real = await test_client.get(
        f"/api/fanfare/{real.slug}/events/{real_event.id}"
    )
    from_demo = await test_client.get(
        f"/api/fanfare/{demo.slug}/events/{demo_event.id}"
    )

    from_real_slugs = {
        c["fanfare_slug"] for c in from_real.json()["event"]["conflicts"]
    }
    from_demo_slugs = {
        c["fanfare_slug"] for c in from_demo.json()["event"]["conflicts"]
    }
    assert from_real_slugs == {demo.slug}
    assert from_demo_slugs == {real.slug}


# --- Nobody real comes in ---------------------------------------------------


async def test_nobody_is_invited_into_a_demo(test_client, fake_redis, async_session):
    """Nobody is invited into a demo."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo = await _demo_band(async_session, user)

    invited = await test_client.post(
        f"/api/fanfare/{demo.slug}/musicians/invite",
        json={"identifier": "friend@example.com"},
    )
    link = await test_client.post(f"/api/fanfare/{demo.slug}/invitations/link")

    assert invited.status_code == link.status_code == 403
    assert invited.json()["code"] == link.json()["code"] == "demo_band"


async def test_a_link_to_a_demo_leads_nowhere(test_client, fake_redis, async_session):
    """A link to a demo leads nowhere."""
    user = await _signed_in(test_client, fake_redis, async_session)
    demo = await _demo_band(async_session, user)
    async_session.add(
        InvitationLink(
            fanfare_id=demo.id,
            token="tok-demo",
            created_by=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
        )
    )
    await async_session.commit()

    response = await test_client.get("/api/invitations/link/tok-demo")

    assert response.status_code == 410
    assert response.json()["code"] == "band_unavailable"


async def test_a_made_up_musician_cannot_be_invited_elsewhere(
    test_client, fake_redis, async_session
):
    """A made-up musician cannot be invited elsewhere."""
    user = await _signed_in(test_client, fake_redis, async_session)
    real = await _real_band(async_session, user)
    demo = await build_demo(async_session, user, datetime.now(UTC))
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{real.slug}/musicians/invite",
        json={"identifier": demo.users[HUGO].phone},
    )

    # A number of the fiction range is not a valid number.
    assert response.status_code == 422


async def test_nobody_signs_in_as_a_made_up_musician(
    test_client, fake_redis, async_session
):
    """Nobody signs in as a made-up musician."""
    owner = UserFactory()
    async_session.add(owner)
    await async_session.commit()
    demo = await build_demo(async_session, owner, datetime.now(UTC))
    await async_session.commit()

    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as send:
        response = await test_client.post(
            "/api/auth/login", json={"identifier": demo.users[HUGO].phone}
        )

    assert response.status_code == 422
    send.assert_not_called()


async def test_the_backoffice_lists_real_bands_only(async_session):
    """The backoffice lists real bands only."""
    owner = UserFactory()
    async_session.add(owner)
    await async_session.commit()
    real = await _real_band(async_session, owner)
    await _demo_band(async_session, owner)

    bands = (await async_session.execute(_real_bands())).scalars().all()

    assert bands == [real]


async def test_the_backoffice_lists_real_people_only(async_session):
    """The backoffice lists and counts real accounts, not made-up musicians."""
    owner = UserFactory()
    async_session.add(owner)
    await async_session.commit()
    await _demo_band(async_session, owner)
    view = UserAdmin()
    request = Request({"type": "http"})

    users = (await async_session.execute(view.list_query(request))).scalars().all()
    count = (await async_session.execute(view.count_query(request))).scalar_one()

    assert users == [owner]
    assert count == 1
