from datetime import UTC, date, datetime

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.main import app
from fanfaron.models import BandCover, CoverSource
from tests.factories import FanfareFactory

URL = "/admin/band-cover"
OLD = datetime(2019, 1, 1, tzinfo=UTC)


@pytest.fixture
async def session_maker(monkeypatch, db_session_maker):
    """Point the backoffice view at the test's database and a fake Redis."""
    redis = fakeredis.aioredis.FakeRedis()

    async def fake_get_redis(_request):
        return redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    return db_session_maker


@pytest.fixture
async def client(session_maker):
    """A client posting from the backoffice itself, as the browser would."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        yield ac


@pytest.fixture
def launched(monkeypatch):
    """Billing launched long ago: an old band without cover is read-only."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )


@pytest.fixture
async def band(session_maker):
    """An old band, read-only once billing is launched."""
    fanfare = FanfareFactory(name="Brass Band", created_at=OLD)
    async with session_maker() as session:
        session.add(fanfare)
        await session.commit()

    return fanfare


async def _covers(session_maker) -> list[BandCover]:
    """Every cover row, oldest first."""
    async with session_maker() as session:
        result = await session.execute(select(BandCover).order_by(BandCover.starts_at))
        return list(result.scalars())


async def _post(client, band, token: str, **form) -> str:
    """Send one of the page's forms and return the page shown after it."""
    data = {"token": token, "fanfare_id": str(band.id), **form}
    response = await client.post(URL, data=data)
    assert response.status_code == 200
    return response.text


@pytest.mark.asyncio
async def test_page_lists_the_bands(client, band):
    """Without a band chosen, the page offers the picker only."""
    response = await client.get(URL)

    assert response.status_code == 200
    assert "Brass Band" in response.text
    assert "History" not in response.text


@pytest.mark.asyncio
async def test_page_ignores_an_unknown_band(client, band):
    """A band id that names nothing shows the picker only."""
    response = await client.get(URL, params={"fanfare_id": "nope"})

    assert response.status_code == 200
    assert "History" not in response.text


@pytest.mark.asyncio
async def test_page_says_billing_is_not_launched(client, band):
    """Before the launch every band is covered and the forms are disabled."""
    response = await client.get(URL, params={"fanfare_id": str(band.id)})

    assert "Billing is not launched" in response.text
    assert "Covered" in response.text


@pytest.mark.asyncio
async def test_page_shows_a_read_only_band(client, band, launched):
    """An old band without cover shows as read-only."""
    response = await client.get(URL, params={"fanfare_id": str(band.id)})

    assert "Read-only" in response.text
    assert "Jul 1, 2020" in response.text


@pytest.mark.asyncio
async def test_offer_months(client, session_maker, band, launched):
    """Offered months cover a read-only band from now on."""
    page = await _post(client, band, "t1", action="offer", months="3", note="School")

    covers = await _covers(session_maker)
    assert [(c.source, c.note) for c in covers] == [(CoverSource.GIFT, "School")]
    assert "Offered 3 months" in page
    assert "Covered" in page


@pytest.mark.asyncio
async def test_offer_months_in_free_months(client, session_maker, launched):
    """A band in its free months shows them, and the offer comes after."""
    fanfare = FanfareFactory(name="Young Band")
    async with session_maker() as session:
        session.add(fanfare)
        await session.commit()

    page = await _post(client, fanfare, "t1", action="offer", months="2")

    assert "Free months" in page
    assert "Offered 2 months" in page


@pytest.mark.asyncio
@pytest.mark.parametrize("months", ["0", "37", "many"])
async def test_offer_refuses_a_bad_number_of_months(client, band, launched, months):
    """Between 1 and 36 months."""
    page = await _post(client, band, "t1", action="offer", months=months)

    assert "Offer between 1 and 36 months." in page


@pytest.mark.asyncio
async def test_offer_before_launch_says_why(client, session_maker, band):
    """Nothing is offered before the launch, and the page says why."""
    page = await _post(client, band, "t1", action="offer", months="3")

    assert "Billing is not launched yet: every band is covered." in page
    assert await _covers(session_maker) == []


@pytest.mark.asyncio
async def test_offer_without_end_then_take_it_back(
    client, session_maker, band, launched
):
    """Cover with no end, then taken back: the band is read-only again."""
    await _post(client, band, "t1", action="without_end")
    [cover] = await _covers(session_maker)
    assert cover.ends_at is None

    page = await _post(client, band, "t2", action="revoke", cover_id=str(cover.id))

    [cover] = await _covers(session_maker)
    assert cover.revoked_at is not None
    assert "Cover taken back." in page
    assert "Read-only" in page
    assert "taken back" in page


@pytest.mark.asyncio
@pytest.mark.parametrize("cover_id", ["nope", "019a0000-0000-7000-8000-000000000000"])
async def test_take_back_refuses_an_unknown_cover(client, band, launched, cover_id):
    """Only a running cover of this band can be taken back."""
    page = await _post(client, band, "t1", action="revoke", cover_id=cover_id)

    assert "This cover is not there to take back." in page


@pytest.mark.asyncio
async def test_take_back_refuses_a_subscription(client, session_maker, band, launched):
    """A subscription keeps the band open: the team cannot take it back."""
    cover = BandCover(
        fanfare_id=band.id,
        source=CoverSource.SUBSCRIPTION,
        starts_at=datetime.now(UTC),
    )
    async with session_maker() as session:
        session.add(cover)
        await session.commit()

    page = await _post(client, band, "t1", action="revoke", cover_id=str(cover.id))

    assert "This cover is not there to take back." in page
    [kept] = await _covers(session_maker)
    assert kept.revoked_at is None
    assert "Subscription" in page


@pytest.mark.asyncio
async def test_unknown_action(client, band, launched):
    """A form with no known action changes nothing."""
    page = await _post(client, band, "t1", action="other")

    assert "Unknown action." in page


@pytest.mark.asyncio
async def test_a_form_is_sent_once(client, session_maker, band, launched):
    """Reloading the result page does not offer the months twice."""
    await _post(client, band, "t1", action="offer", months="3")
    page = await _post(client, band, "t1", action="offer", months="3")

    assert "already sent" in page
    assert len(await _covers(session_maker)) == 1
