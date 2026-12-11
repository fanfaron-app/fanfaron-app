from datetime import UTC, datetime, timedelta

import pytest
from httpx2 import ASGITransport, AsyncClient

from fanfaron.main import app
from fanfaron.models import ClientVersion, DailyUsage
from tests.factories import FanfareFactory, MusicianFactory, UserFactory


@pytest.fixture
async def client(monkeypatch, db_session_maker):
    """A client of the backoffice, on the test's database."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def test_an_empty_adoption_page_says_what_is_not_counted_yet(client):
    """With nothing in the base, the charts draw flat and the rates are blank."""
    response = await client.get("/admin/adoption")

    text = response.text
    assert response.status_code == 200
    assert (
        '<a class="btn btn-primary" href="http://test/admin/adoption?period=6m" aria-current="page">6 months</a>'
        in text
    )
    assert "No week counted yet." in text
    assert "Of 0 bands" in text
    assert "No account in 30 days." in text


async def test_the_adoption_page_draws_the_weeks(client, db_session_maker):
    """The charts, their tables, the sections and the channels are filled in."""
    now = datetime.now(UTC)
    ana = UserFactory(phone="+33612345678", created_at=now - timedelta(days=40))
    band = FanfareFactory(name="Band", created_at=now - timedelta(days=40))
    last_sunday = now.date() - timedelta(days=now.date().weekday() + 1)
    async with db_session_maker() as session:
        for row in (
            ana,
            band,
            MusicianFactory(
                user_id=ana.id,
                fanfare_id=band.id,
                is_pending=False,
                created_at=now - timedelta(days=40),
            ),
            ClientVersion(
                user_id=ana.id,
                platform="pwa",
                build="1764000000000",
                created_at=now,
                updated_at=now,
            ),
            DailyUsage(day=last_sunday, active_1d=1, active_7d=1, active_30d=1),
        ):
            session.add(row)
            await session.flush()
        await session.commit()

    response = await client.get("/admin/adoption", params={"period": "3m"})

    text = response.text
    assert '<polyline points="' in text
    assert "<title>Week of " in text
    assert "Week by week" in text
    assert "Of 1 band" in text
    assert '1 <span class="fs-4 fw-normal text-secondary">musicians, median' in text
    assert "From 1 to 1" in text
    assert ">pwa<" in text
    assert "Both" in text
    assert 'aria-current="page">3 months</a>' in text
    assert "No week counted yet." not in text.split("Active accounts")[1]


async def test_an_unknown_period_shows_the_default_one(client):
    """A period nobody offers shows six months."""
    response = await client.get("/admin/adoption", params={"period": "forever"})

    assert 'aria-current="page">6 months</a>' in response.text


async def test_the_home_leads_to_the_adoption_page(client):
    """The home's adoption cards lead to the trends."""
    response = await client.get("/admin/")

    assert 'href="http://test/admin/adoption">See the trends</a>' in response.text
