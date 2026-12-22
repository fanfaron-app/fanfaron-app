from unittest.mock import patch
from uuid import UUID, uuid4

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    ExpenseCategory,
    MusicianRole,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    EventFactory,
    ExpenseFactory,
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
    session: AsyncSession, fake_redis, client: AsyncClient, *, board=False
):
    """A band with one signed-in member, on the board or not."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return fanfare, musician


async def _category(session: AsyncSession, fanfare_id, name="Meals", rate=50):
    """A category of the band."""
    category = ExpenseCategory(fanfare_id=fanfare_id, name=name, rate=rate)
    session.add(category)
    await session.commit()
    return category


async def _event(session: AsyncSession, fanfare_id):
    """An event of the band."""
    event = EventFactory(fanfare_id=fanfare_id)
    session.add(event)
    await session.commit()
    return event


# --- The band's categories ---


@pytest.mark.asyncio
async def test_members_list_the_categories_by_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Every member files claims under them, so every member reads them."""
    fanfare, _ = await _member(async_session, fake_redis, test_client)
    await _category(async_session, fanfare.id, "meals", 50)
    await _category(async_session, fanfare.id, "Fuel", 100)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/expense-categories")

    assert response.status_code == 200
    assert [(c["name"], c["rate"]) for c in response.json()] == [
        ("Fuel", 100),
        ("meals", 50),
    ]


@pytest.mark.asyncio
async def test_the_board_adds_a_category(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The name loses its surrounding spaces."""
    fanfare, _ = await _member(async_session, fake_redis, test_client, board=True)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expense-categories",
        json={"name": "  Meals ", "rate": 50},
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Meals"
    assert response.json()["rate"] == 50


@pytest.mark.asyncio
async def test_a_member_cannot_set_the_categories(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Only the board sets what the band reimburses."""
    fanfare, _ = await _member(async_session, fake_redis, test_client)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expense-categories",
        json={"name": "Meals", "rate": 50},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({"name": "PÉAGE", "rate": 100}, 409, "expense_category_name_taken"),
        ({"name": "   ", "rate": 100}, 422, "name_required"),
        ({"name": "Toll", "rate": 101}, 422, None),
    ],
)
async def test_a_category_needs_a_free_name_and_a_share(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    body,
    status,
    code,
):
    """Two categories never share a name, case aside, accented letters
    included, and a share is 0 to 100."""
    fanfare, _ = await _member(async_session, fake_redis, test_client, board=True)
    await _category(async_session, fanfare.id, "Péage")

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/expense-categories", json=body
    )

    assert response.status_code == status
    if code:
        assert response.json()["code"] == code


@pytest.mark.asyncio
async def test_the_board_renames_a_category_and_changes_its_share(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A category keeps its own name when only its share changes."""
    fanfare, _ = await _member(async_session, fake_redis, test_client, board=True)
    category = await _category(async_session, fanfare.id, "Meals", 50)
    url = f"/api/fanfare/{fanfare.slug}/expense-categories/{category.id}"

    same_name = await test_client.patch(url, json={"name": "Meals", "rate": 60})
    renamed = await test_client.patch(url, json={"name": "Food", "rate": 40})

    assert same_name.status_code == 200
    assert renamed.json() == {"id": str(category.id), "name": "Food", "rate": 40}


@pytest.mark.asyncio
async def test_a_renamed_category_cannot_take_another_ones_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The name check skips the category itself, not the others."""
    fanfare, _ = await _member(async_session, fake_redis, test_client, board=True)
    await _category(async_session, fanfare.id, "Meals")
    fuel = await _category(async_session, fanfare.id, "Fuel")

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expense-categories/{fuel.id}",
        json={"name": "meals", "rate": 100},
    )

    assert response.status_code == 409


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["patch", "delete"])
async def test_another_bands_category_is_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, method
):
    """A category is reached through its own band only."""
    fanfare, _ = await _member(async_session, fake_redis, test_client, board=True)
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    foreign = await _category(async_session, other.id)

    for category_id in (foreign.id, uuid4()):
        url = f"/api/fanfare/{fanfare.slug}/expense-categories/{category_id}"
        if method == "patch":
            response = await test_client.patch(url, json={"name": "X", "rate": 1})
        else:
            response = await test_client.delete(url)

        assert response.status_code == 404


@pytest.mark.asyncio
async def test_removing_a_category_leaves_its_claims_without_one(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The claims stay, with what was already decided about them."""
    fanfare, musician = await _member(
        async_session, fake_redis, test_client, board=True
    )
    category = await _category(async_session, fanfare.id)
    event = await _event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        category_id=category.id,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/expense-categories/{category.id}"
    )
    claim = await test_client.get(f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}")

    assert response.status_code == 204
    assert claim.json()["category"] is None


# --- A new band's categories ---


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("locale", "names"),
    [
        ("fr", ["Boissons et nourriture", "Déplacements"]),
        ("en", ["Drinks and food", "Travel"]),
    ],
)
async def test_a_new_band_starts_with_its_default_categories_in_its_creators_language(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, locale, names
):
    """Reimbursed in full, so nothing changes until the board says so."""
    user = UserFactory(locale=locale)
    async_session.add(user)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.post(
        "/api/fanfares", data={"name": "Brass Test", "instruments": ["TRUMPET"]}
    )

    categories = (
        (
            await async_session.execute(
                select(ExpenseCategory)
                .where(ExpenseCategory.fanfare_id == UUID(response.json()["id"]))
                .order_by(ExpenseCategory.name)
            )
        )
        .scalars()
        .all()
    )
    assert [(c.name, c.rate) for c in categories] == [(name, 100) for name in names]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("default", "names"),
    [
        ("fr", ["Boissons et nourriture", "Déplacements"]),
        ("en", ["Drinks and food", "Travel"]),
    ],
)
async def test_a_creator_without_a_language_gets_the_default_one(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, default, names
):
    """An account that never chose a language gets the default user language."""
    user = UserFactory(locale=None)
    async_session.add(user)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    with patch.object(settings, "default_user_locale", default):
        response = await test_client.post(
            "/api/fanfares", data={"name": "Brass", "instruments": ["TRUMPET"]}
        )

    categories = (
        await async_session.execute(
            select(ExpenseCategory.name)
            .where(ExpenseCategory.fanfare_id == UUID(response.json()["id"]))
            .order_by(ExpenseCategory.name)
        )
    ).scalars()
    assert list(categories) == names


# --- A claim under a category ---


async def _claim(client: AsyncClient, fanfare, event, **fields):
    """Submit a claim of 25 € for the event, with the given fields."""
    return await client.post(
        f"/api/fanfare/{fanfare.slug}/expenses",
        data={"amount": "2500", "event_id": str(event.id), **fields},
    )


@pytest.mark.asyncio
async def test_a_claim_reads_as_its_category(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The activity feed reads a claim as its category."""
    fanfare, _ = await _member(async_session, fake_redis, test_client)
    category = await _category(async_session, fanfare.id, "Meals", 50)
    event = await _event(async_session, fanfare.id)

    response = await _claim(
        test_client, fanfare, event, category_id=str(category.id), comment="Lunch"
    )

    assert response.status_code == 201
    data = response.json()
    assert data["category"] == {"id": str(category.id), "name": "Meals", "rate": 50}
    assert data["comment"] == "Lunch"
    activity = (await async_session.execute(select(Activity))).scalars().all()
    assert [a.payload["subject"] for a in activity] == ["Meals"]


@pytest.mark.asyncio
async def test_a_claim_may_have_no_category(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """It then reads as nothing, and each screen says « No category »."""
    fanfare, _ = await _member(async_session, fake_redis, test_client)
    event = await _event(async_session, fanfare.id)

    response = await _claim(test_client, fanfare, event, category_id="")

    assert response.status_code == 201
    assert response.json()["category"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("foreign", [True, False])
async def test_a_claim_takes_only_its_bands_categories(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, foreign
):
    """Another band's category, or no category at all, is not found."""
    fanfare, _ = await _member(async_session, fake_redis, test_client)
    event = await _event(async_session, fanfare.id)
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    category_id = (
        str((await _category(async_session, other.id)).id) if foreign else "nope"
    )

    response = await _claim(test_client, fanfare, event, category_id=category_id)

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_editing_a_claim_without_a_category_keeps_its_category(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An edit that leaves the category out keeps the one the claim had."""
    fanfare, musician = await _member(async_session, fake_redis, test_client)
    category = await _category(async_session, fanfare.id, "Meals")
    event = await _event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id,
        event_id=event.id,
        musician_id=musician.id,
        category_id=category.id,
    )
    async_session.add(expense)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}",
        data={"amount": "2500", "event_id": str(event.id)},
    )

    assert response.json()["category"]["id"] == str(category.id)


@pytest.mark.asyncio
async def test_editing_a_claim_changes_or_clears_its_category(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A newer client always sends the category, empty for none."""
    fanfare, musician = await _member(async_session, fake_redis, test_client)
    meals = await _category(async_session, fanfare.id, "Meals")
    event = await _event(async_session, fanfare.id)
    expense = ExpenseFactory(
        fanfare_id=event.fanfare_id, event_id=event.id, musician_id=musician.id
    )
    async_session.add(expense)
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/expenses/{expense.id}"
    form = {"amount": "2500", "event_id": str(event.id)}

    set_ = await test_client.patch(url, data={**form, "category_id": str(meals.id)})
    cleared = await test_client.patch(url, data={**form, "category_id": ""})

    assert set_.json()["category"]["name"] == "Meals"
    assert cleared.json()["category"] is None


def test_a_category_reads_as_its_name_and_share():
    """As the admin pages list it."""
    assert str(ExpenseCategory(name="Meals", rate=50)) == "Meals (50 %)"
