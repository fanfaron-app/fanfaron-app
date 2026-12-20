from datetime import UTC, datetime

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import MusicianRole, Setlist, SetlistItem
from fanfaron.models.share_code import SHARE_CODE_LENGTH
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    PieceFactory,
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


async def _member(
    session: AsyncSession,
    fake_redis,
    client: AsyncClient,
    *,
    role=MusicianRole.MEMBER,
    **fields,
):
    """A band with one signed-in member."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=role,
        **fields,
    )
    session.add(musician)
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return fanfare


async def _things(session: AsyncSession, fanfare_id):
    """An event, a piece, a setlist and an announcement of the band, the piece
    in the setlist."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    author = MusicianFactory(user_id=user.id, fanfare_id=fanfare_id)
    event = EventFactory(fanfare_id=fanfare_id, start_date=datetime.now(UTC))
    piece = PieceFactory(fanfare_id=fanfare_id)
    setlist = Setlist(name="Carnival", fanfare_id=fanfare_id)
    session.add_all([author, event, piece, setlist])
    await session.commit()
    notice = AnnouncementFactory(fanfare_id=fanfare_id, author_id=author.id)
    session.add_all(
        [notice, SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=0)]
    )
    await session.commit()
    return {"e": event, "p": piece, "s": setlist, "a": notice}


# --- The code of each thing ---


@pytest.mark.asyncio
async def test_every_thing_that_can_be_shared_has_its_own_code(async_session):
    """A code is made with each row, so the app has it before anyone shares."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    things = list((await _things(async_session, fanfare.id)).values())

    codes = {thing.share_code for thing in things}
    assert len(codes) == len(things)
    assert all(len(code) == SHARE_CODE_LENGTH for code in codes)


@pytest.mark.asyncio
async def test_the_pages_carry_the_code_of_their_short_link(
    test_client, async_session, fake_redis
):
    """The event, the piece, the setlist, a tune read in a setlist and the
    announcement."""
    fanfare = await _member(async_session, fake_redis, test_client)
    things = await _things(async_session, fanfare.id)
    base = f"/api/fanfare/{fanfare.slug}"
    event, piece, setlist = things["e"], things["p"], things["s"]

    event_page = await test_client.get(f"{base}/events/{event.id}")
    piece_page = await test_client.get(f"{base}/pieces/{piece.id}")
    setlist_page = await test_client.get(f"{base}/setlists/{setlist.id}")
    notice_page = await test_client.get(f"{base}/announcements/{things['a'].id}")
    tune_page = await test_client.get(
        f"{base}/pieces/{piece.id}", params={"setlist": str(setlist.id), "pos": 0}
    )

    assert event_page.json()["event"]["share_code"] == event.share_code
    assert piece_page.json()["share_code"] == piece.share_code
    assert setlist_page.json()["share_code"] == setlist.share_code
    assert tune_page.json()["setlist"]["share_code"] == setlist.share_code
    assert notice_page.json()["share_code"] == things["a"].share_code


@pytest.mark.asyncio
async def test_a_copy_of_a_setlist_has_a_code_of_its_own(
    test_client, async_session, fake_redis
):
    """The copy is another setlist, so its link leads to it and not to the
    first."""
    fanfare = await _member(
        async_session, fake_redis, test_client, role=MusicianRole.BOARD
    )
    setlist = (await _things(async_session, fanfare.id))["s"]

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{setlist.id}/duplicate",
        json={"name": "Carnival again"},
    )

    assert response.status_code == 201
    assert response.json()["share_code"] != setlist.share_code


# --- Opening a short link ---


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("letter", "path"),
    [
        ("e", "/fanfare/{slug}/events/{id}"),
        ("p", "/fanfare/{slug}/partitions/{id}"),
        ("s", "/fanfare/{slug}/partitions/setlists/{id}"),
        ("a", "/fanfare/{slug}/announcements/{id}"),
    ],
)
async def test_a_short_link_leads_a_member_to_the_page(
    test_client, async_session, fake_redis, letter, path
):
    """The page of the event, the piece, the setlist or the announcement, in
    its band."""
    fanfare = await _member(async_session, fake_redis, test_client)
    target = (await _things(async_session, fanfare.id))[letter]

    response = await test_client.get(f"/api/share-links/{letter}/{target.share_code}")

    assert response.status_code == 200
    assert response.json() == {"path": path.format(slug=fanfare.slug, id=target.id)}


@pytest.mark.asyncio
async def test_an_unknown_code_leads_nowhere(test_client, async_session, fake_redis):
    """A code nobody has gets a 404."""
    await _member(async_session, fake_redis, test_client)

    response = await test_client.get("/api/share-links/e/nothing0")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_the_code_of_an_event_leads_to_no_piece(
    test_client, async_session, fake_redis
):
    """The letter tells where to look."""
    fanfare = await _member(async_session, fake_redis, test_client)
    event = (await _things(async_session, fanfare.id))["e"]

    response = await test_client.get(f"/api/share-links/p/{event.share_code}")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_an_unknown_letter_is_refused(test_client, async_session, fake_redis):
    """Only e, p, s and a lead somewhere."""
    await _member(async_session, fake_redis, test_client)

    response = await test_client.get("/api/share-links/x/whatever")

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_a_short_link_leads_nowhere_outside_the_band(
    test_client, async_session, fake_redis
):
    """Someone of another band gets the answer of a link that does not exist."""
    fanfare = await _member(async_session, fake_redis, test_client)
    event = (await _things(async_session, fanfare.id))["e"]
    await _member(async_session, fake_redis, test_client)

    response = await test_client.get(f"/api/share-links/e/{event.share_code}")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_short_link_leads_nowhere_once_the_member_left(
    test_client, async_session, fake_redis
):
    """A member who left the band is no longer let in."""
    fanfare = await _member(
        async_session, fake_redis, test_client, left_at=datetime.now(UTC)
    )
    event = (await _things(async_session, fanfare.id))["e"]

    response = await test_client.get(f"/api/share-links/e/{event.share_code}")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_short_link_leads_nowhere_once_the_section_is_off(
    test_client, async_session, fake_redis
):
    """A band that turned its sheet music off no longer opens links to it."""
    fanfare = await _member(async_session, fake_redis, test_client)
    piece = (await _things(async_session, fanfare.id))["p"]
    fanfare.partitions_enabled = False
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(f"/api/share-links/p/{piece.share_code}")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_a_short_link_asks_to_sign_in(test_client):
    """Opening a short link needs an account."""
    response = await test_client.get("/api/share-links/e/whatever")

    assert response.status_code == 401
