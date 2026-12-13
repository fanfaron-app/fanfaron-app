from datetime import UTC, date, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import Fanfare, InvitationOutcome, Musician, MusicianRole
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """A Redis of its own for each test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client of the app, on the test database."""

    async def override_session():
        """The test database session."""
        yield async_session

    async def override_redis():
        """The test Redis."""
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


async def _musician(
    session: AsyncSession, fanfare: Fanfare, role: MusicianRole, *, pending=False
) -> Musician:
    """A musician of the band, with an account of their own."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    factory = InvitationFactory if pending else MusicianFactory
    musician = factory(user_id=user.id, fanfare_id=fanfare.id, role=role)
    session.add(musician)
    await session.commit()
    return musician


async def _sign_in(fake_redis, client: AsyncClient, musician: Musician) -> None:
    """Sign the client in as the musician."""
    client.cookies.set(
        SESSION_COOKIE, await create_session(fake_redis, musician.user_id)
    )


async def _new_band(
    session: AsyncSession, fake_redis, client: AsyncClient, **fields
) -> tuple[Fanfare, Musician]:
    """A new band, with its founder signed in."""
    fanfare = FanfareFactory(shows_getting_started=True, **fields)
    session.add(fanfare)
    await session.commit()
    founder = await _musician(session, fanfare, MusicianRole.BOARD)
    await _sign_in(fake_redis, client, founder)
    return fanfare, founder


def _url(fanfare: Fanfare) -> str:
    """The card of the band."""
    return f"/api/fanfare/{fanfare.slug}/getting-started"


async def test_a_new_band_shows_its_board_the_steps(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board of a new band sees the four steps, none done yet."""
    fanfare, _ = await _new_band(async_session, fake_redis, test_client)

    response = await test_client.get(_url(fanfare))

    assert response.status_code == 200
    assert response.json() == {
        "steps": [
            {"key": "invite", "done": False},
            {"key": "event", "done": False},
            {"key": "sheet_music", "done": False},
            {"key": "announcement", "done": False},
        ],
        "invited": 0,
        "closed": False,
    }


async def test_the_steps_follow_what_the_band_holds(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A step is done once the band holds what it asks for, whoever added it."""
    fanfare, founder = await _new_band(async_session, fake_redis, test_client)
    # A musician who has not joined yet counts. Another board member does not:
    # the steps are about the musicians the board brings in.
    await _musician(async_session, fanfare, MusicianRole.MEMBER, pending=True)
    await _musician(async_session, fanfare, MusicianRole.MEMBER)
    await _musician(async_session, fanfare, MusicianRole.BOARD)
    # One who never answered still counts: the board did invite them.
    lapsed = UserFactory()
    async_session.add(lapsed)
    await async_session.commit()
    async_session.add(
        InvitationFactory(
            user_id=lapsed.id,
            fanfare_id=fanfare.id,
            expires_at=datetime.now(UTC) - timedelta(days=1),
            resolved_at=datetime.now(UTC) - timedelta(days=1),
            outcome=InvitationOutcome.EXPIRED,
        )
    )
    # One whose account is gone no longer counts.
    gone = await _musician(async_session, fanfare, MusicianRole.MEMBER)
    gone.left_at = datetime.now(UTC)
    async_session.add(gone)
    async_session.add_all(
        [
            EventFactory(fanfare_id=fanfare.id),
            AnnouncementFactory(fanfare_id=fanfare.id, author_id=founder.id),
        ]
    )
    await async_session.commit()

    response = await test_client.get(_url(fanfare))

    assert response.json() == {
        "steps": [
            {"key": "invite", "done": True},
            {"key": "event", "done": True},
            {"key": "sheet_music", "done": False},
            {"key": "announcement", "done": True},
        ],
        "invited": 3,
        "closed": False,
    }


async def test_a_step_whose_feature_is_off_is_left_out(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band without sheet music or events has no step for them."""
    fanfare, _ = await _new_band(
        async_session,
        fake_redis,
        test_client,
        partitions_enabled=False,
        events_enabled=False,
    )

    response = await test_client.get(_url(fanfare))

    assert [step["key"] for step in response.json()["steps"]] == [
        "invite",
        "announcement",
    ]


async def test_the_card_goes_once_every_step_is_done(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Once every step is done, there is no card left to show."""
    fanfare, founder = await _new_band(
        async_session, fake_redis, test_client, announcements_enabled=False
    )
    await _musician(async_session, fanfare, MusicianRole.MEMBER)
    async_session.add_all(
        [EventFactory(fanfare_id=fanfare.id), PieceFactory(fanfare_id=fanfare.id)]
    )
    await async_session.commit()

    response = await test_client.get(_url(fanfare))

    assert response.status_code == 200
    assert response.json() is None


async def test_an_older_band_shows_no_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band created before the card existed shows none: it is running."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    board = await _musician(async_session, fanfare, MusicianRole.BOARD)
    await _sign_in(fake_redis, test_client, board)

    response = await test_client.get(_url(fanfare))

    assert response.status_code == 200
    assert response.json() is None


async def test_a_band_past_its_first_days_shows_no_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The card goes once the band is older than its lifetime, done or not."""
    lifetime = timedelta(days=settings.getting_started_lifetime_days)
    fanfare, _ = await _new_band(
        async_session,
        fake_redis,
        test_client,
        created_at=datetime.now(UTC) - lifetime - timedelta(hours=1),
    )

    response = await test_client.get(_url(fanfare))

    assert response.status_code == 200
    assert response.json() is None


async def test_a_band_on_its_last_day_still_shows_the_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Up to the end of its lifetime, the band still shows the card."""
    lifetime = timedelta(days=settings.getting_started_lifetime_days)
    fanfare, _ = await _new_band(
        async_session,
        fake_redis,
        test_client,
        created_at=datetime.now(UTC) - lifetime + timedelta(hours=1),
    )

    assert (await test_client.get(_url(fanfare))).json() is not None


async def test_a_band_about_to_be_deleted_shows_no_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band waiting for its deletion has nothing to start."""
    fanfare, _ = await _new_band(
        async_session,
        fake_redis,
        test_client,
        deletion_requested_at=datetime.now(UTC),
    )

    assert (await test_client.get(_url(fanfare))).json() is None


async def test_the_account_tells_until_when_each_band_shows_the_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The account lists when the card of each band goes, so the navigation
    asks only the bands that have one."""
    created = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)
    fanfare, founder = await _new_band(
        async_session, fake_redis, test_client, created_at=created
    )
    older = FanfareFactory()
    async_session.add(older)
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            user_id=founder.user_id,
            fanfare_id=older.id,
            role=MusicianRole.BOARD,
        )
    )
    await async_session.commit()

    response = await test_client.get("/api/auth/me")

    until = {
        band["slug"]: band["getting_started_until"]
        for band in response.json()["fanfares"]
    }
    lifetime = timedelta(days=settings.getting_started_lifetime_days)
    assert datetime.fromisoformat(until[fanfare.slug]) == created + lifetime
    assert until[older.slug] is None


async def test_a_member_cannot_read_the_card(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The card is for the board only."""
    fanfare, _ = await _new_band(async_session, fake_redis, test_client)
    member = await _musician(async_session, fanfare, MusicianRole.MEMBER)
    await _sign_in(fake_redis, test_client, member)

    assert (await test_client.get(_url(fanfare))).status_code == 403
    assert (await test_client.post(f"{_url(fanfare)}/close")).status_code == 403


async def test_closing_hides_the_card_for_that_board_member_only(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board member who closes the card sees it marked closed: the feed drops
    it, the navigation still leads to it. The rest of the board is not told."""
    fanfare, founder = await _new_band(async_session, fake_redis, test_client)
    other = await _musician(async_session, fanfare, MusicianRole.BOARD)

    response = await test_client.post(f"{_url(fanfare)}/close")

    assert response.status_code == 204
    await async_session.refresh(founder)
    assert founder.getting_started_closed_at is not None
    assert (await test_client.get(_url(fanfare))).json()["closed"] is True
    await _sign_in(fake_redis, test_client, other)
    assert (await test_client.get(_url(fanfare))).json()["closed"] is False


async def test_a_read_only_band_lets_the_card_be_closed(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """Closing the card is a setting of one's own, allowed on a read-only band."""
    # Billing launched long before: an old band without cover is read-only.
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )
    fanfare, _ = await _new_band(
        async_session,
        fake_redis,
        test_client,
        created_at=datetime(2019, 1, 1, tzinfo=UTC),
    )
    # The band is read-only indeed: a write that is not marked is refused.
    refused = await test_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})
    assert refused.json()["code"] == "band_read_only"

    response = await test_client.post(f"{_url(fanfare)}/close")

    assert response.status_code == 204
