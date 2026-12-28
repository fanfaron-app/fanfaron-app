"""The prices anyone can read, for the pricing page."""

from datetime import UTC, date, datetime, timedelta

from fanfaron.config import settings
from fanfaron.models import Price, Rhythm
from fanfaron.services.billing import paris_today


def _price(rhythm: Rhythm, amount_cents: int, effective_on: date, **kwargs) -> Price:
    """A price row."""
    return Price(
        rhythm=rhythm, amount_cents=amount_cents, effective_on=effective_on, **kwargs
    )


async def test_the_prices_of_today_once_launched(
    api_client, async_session, monkeypatch
):
    """Once payments are open, the prices are those of today."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    async_session.add_all(
        [
            _price(Rhythm.MONTHLY, 600, date(2020, 1, 1)),
            _price(Rhythm.YEARLY, 7200, date(2020, 1, 1)),
        ]
    )
    await async_session.commit()

    response = await api_client.get("/api/billing/prices")

    assert response.status_code == 200
    assert response.json() == {
        "monthly_cents": 600,
        "yearly_cents": 7200,
        "free_months": 6,
        "opens_on": None,
    }


async def test_the_prices_of_the_launch_day_before_it(
    api_client, async_session, monkeypatch
):
    """Before the launch, the prices are those of the launch day, and the page
    says when payments open."""
    launch = paris_today(datetime.now(UTC)) + timedelta(days=30)
    monkeypatch.setattr(settings, "billing_launch_date", launch)
    async_session.add_all(
        [
            _price(Rhythm.MONTHLY, 500, date(2020, 1, 1)),
            _price(
                Rhythm.MONTHLY,
                600,
                launch,
                announced_at=datetime(2020, 1, 1, tzinfo=UTC),
            ),
            _price(Rhythm.YEARLY, 7200, launch),
        ]
    )
    await async_session.commit()

    response = await api_client.get("/api/billing/prices")

    assert response.json() == {
        "monthly_cents": 600,
        "yearly_cents": 7200,
        "free_months": 6,
        "opens_on": launch.isoformat(),
    }


async def test_a_new_price_shows_once_it_applies(
    api_client, async_session, monkeypatch
):
    """A new price shows from the day it applies to a new subscription, not
    before."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))
    tomorrow = paris_today(datetime.now(UTC)) + timedelta(days=1)
    async_session.add_all(
        [
            _price(Rhythm.MONTHLY, 600, date(2020, 1, 1)),
            _price(
                Rhythm.MONTHLY,
                700,
                tomorrow,
                announced_at=datetime(2020, 1, 1, tzinfo=UTC),
            ),
        ]
    )
    await async_session.commit()

    response = await api_client.get("/api/billing/prices")

    assert response.json()["monthly_cents"] == 600


async def test_no_amount_while_no_price_is_set(api_client, monkeypatch):
    """With no price, the page only gives the free months."""
    monkeypatch.setattr(settings, "billing_launch_date", date(2020, 1, 1))

    response = await api_client.get("/api/billing/prices")

    assert response.json() == {
        "monthly_cents": None,
        "yearly_cents": None,
        "free_months": 6,
        "opens_on": None,
    }


async def test_no_amount_while_no_launch_is_set(api_client, async_session, monkeypatch):
    """With no launch day, nobody pays: the page gives no amount, even with a
    price set."""
    monkeypatch.setattr(settings, "billing_launch_date", None)
    async_session.add(_price(Rhythm.MONTHLY, 600, date(2020, 1, 1)))
    await async_session.commit()

    response = await api_client.get("/api/billing/prices")

    assert response.json()["monthly_cents"] is None
