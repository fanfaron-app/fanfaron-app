"""Suspending an account, and removing an account's photo or a band's logo,
from the backoffice."""

from datetime import UTC, date, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Fanfare,
    MusicianRole,
    PushSubscription,
    Rhythm,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    MusicianFactory,
    OTPCodeFactory,
    PushSubscriptionFactory,
    UserFactory,
)
from tests.test_admin_forms import VIEWS

SUSPEND = "/admin/suspend-account"


@pytest.fixture
def fake_redis():
    """A Redis of its own for each test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def backoffice(monkeypatch, db_session_maker, fake_redis):
    """The backoffice on the test's database and Redis, posting from itself."""

    async def fake_get_redis(_request):
        """The test Redis."""
        return fake_redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    for view in VIEWS:
        monkeypatch.setattr(view, "session_maker", db_session_maker)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": "http://test", "Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client


@pytest.fixture
async def api(async_session, fake_redis):
    """A client of the app, on the test database and Redis."""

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


async def _add(session_maker, *rows):
    """Store the rows, in order."""
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()

        await session.commit()


async def _user(session_maker, user):
    """The account as stored now."""
    async with session_maker() as session:
        return await session.get_one(User, user.id)


async def _suspend(backoffice, user, reason):
    """Open the suspension form of the account, then send it."""
    page = await backoffice.get(SUSPEND, params={"pk": str(user.id)})
    token = page.text.split('name="token" value="')[1].split('"')[0]
    return await backoffice.post(
        SUSPEND, params={"pk": str(user.id)}, data={"token": token, "reason": reason}
    )


async def test_suspending_signs_the_account_out_everywhere(
    backoffice, db_session_maker, fake_redis
):
    """A suspension keeps its reason, ends every session of the account and
    drops its devices. Other accounts keep theirs."""
    user = UserFactory()
    other = UserFactory()
    await _add(
        db_session_maker,
        user,
        other,
        PushSubscriptionFactory(user_id=user.id),
        PushSubscriptionFactory(user_id=other.id),
    )
    await create_session(fake_redis, user.id)
    await create_session(fake_redis, user.id)
    kept = await create_session(fake_redis, other.id)

    response = await _suspend(backoffice, user, "Insults in the comments")

    assert response.status_code == 303
    assert response.headers["location"].endswith(f"/admin/user/details/{user.id}")
    stored = await _user(db_session_maker, user)
    assert stored.suspended_at is not None
    assert stored.suspension_reason == "Insults in the comments"
    assert [key async for key in fake_redis.scan_iter("session:*")] == [
        f"session:{kept}".encode()
    ]
    async with db_session_maker() as session:
        devices = (await session.execute(select(PushSubscription))).scalars().all()

    assert [device.user_id for device in devices] == [other.id]


async def test_a_suspension_needs_a_reason(backoffice, db_session_maker):
    """Without a reason, the form comes back with an error and nothing is
    suspended."""
    user = UserFactory()
    await _add(db_session_maker, user)

    response = await _suspend(backoffice, user, "  ")

    assert response.status_code == 200
    assert "Write the reason." in response.text
    assert (await _user(db_session_maker, user)).suspended_at is None


async def test_the_form_warns_of_bands_left_without_board_or_payer(
    backoffice, db_session_maker
):
    """The form names the bands where the account is the only board member,
    and the bands whose subscription it pays."""
    user = UserFactory()
    alone = FanfareFactory(name="Alone Band")
    shared = FanfareFactory(name="Shared Band")
    colleague = UserFactory()
    await _add(
        db_session_maker,
        user,
        colleague,
        alone,
        shared,
        MusicianFactory(user_id=user.id, fanfare_id=alone.id, role=MusicianRole.BOARD),
        MusicianFactory(user_id=user.id, fanfare_id=shared.id, role=MusicianRole.BOARD),
        MusicianFactory(
            user_id=colleague.id, fanfare_id=shared.id, role=MusicianRole.BOARD
        ),
        Subscription(
            fanfare_id=shared.id,
            band_name="Shared Band",
            rhythm=Rhythm.MONTHLY,
            amount_cents=500,
            anchor_day=1,
            next_due_on=date(2027, 2, 1),
            status=SubscriptionStatus.ACTIVE,
            payer_user_id=user.id,
        ),
    )

    response = await backoffice.get(SUSPEND, params={"pk": str(user.id)})

    assert "Only board member of: Alone Band." in response.text
    assert "Pays the subscription of: Shared Band." in response.text


async def test_a_suspended_account_has_no_form(backoffice, db_session_maker):
    """The page of an account already suspended says since when, and offers no
    second suspension."""
    user = UserFactory(suspended_at=datetime(2027, 1, 4, 9, tzinfo=UTC))
    await _add(db_session_maker, user)

    response = await backoffice.get(SUSPEND, params={"pk": str(user.id)})

    assert "This account is suspended since" in response.text
    assert 'name="reason"' not in response.text


@pytest.mark.parametrize("pk", ["not-an-id", "0190c2b4-6a7e-7000-8000-000000000000"])
async def test_the_form_needs_an_account(backoffice, pk):
    """The suspension page of an unknown account is not found."""
    response = await backoffice.get(SUSPEND, params={"pk": pk})

    assert response.status_code == 404


async def test_the_suspend_action_opens_the_form(backoffice, db_session_maker):
    """The account's “Suspend” button leads to the form for that account."""
    user = UserFactory()
    await _add(db_session_maker, user)

    response = await backoffice.get(
        "/admin/user/action/suspend", params={"pks": str(user.id)}
    )

    assert response.status_code == 303
    assert response.headers["location"].endswith(f"{SUSPEND}?pk={user.id}")


async def test_lifting_the_suspension_lets_the_account_back(
    backoffice, db_session_maker
):
    """Lifting the suspension clears it and its reason."""
    user = UserFactory(
        suspended_at=datetime(2027, 1, 4, 9, tzinfo=UTC), suspension_reason="Spam"
    )
    await _add(db_session_maker, user)

    response = await backoffice.post(
        "/admin/user/action/lift-suspension", params={"pks": str(user.id)}
    )

    assert response.status_code == 303
    stored = await _user(db_session_maker, user)
    assert stored.suspended_at is None
    assert stored.suspension_reason is None


async def test_removing_the_photo_deletes_its_file(
    backoffice, db_session_maker, storage_dirs
):
    """The operator removes an account's photo: the account shows none and the
    file is gone."""
    user = UserFactory(avatar="avatar.png")
    await _add(db_session_maker, user)
    (storage_dirs.public / "avatar.png").write_bytes(b"x")

    response = await backoffice.post(
        "/admin/user/action/remove-avatar", params={"pks": str(user.id)}
    )

    assert response.status_code == 303
    assert (await _user(db_session_maker, user)).avatar is None
    assert not (storage_dirs.public / "avatar.png").exists()


async def test_removing_the_logo_deletes_its_file(
    backoffice, db_session_maker, storage_dirs
):
    """The operator removes a band's logo: the band shows none and the file is
    gone."""
    fanfare = FanfareFactory(logo="logo.png")
    await _add(db_session_maker, fanfare)
    (storage_dirs.public / "logo.png").write_bytes(b"x")

    response = await backoffice.post(
        "/admin/fanfare/action/remove-logo", params={"pks": str(fanfare.id)}
    )

    assert response.status_code == 303
    async with db_session_maker() as session:
        assert (await session.get_one(Fanfare, fanfare.id)).logo is None

    assert not (storage_dirs.public / "logo.png").exists()


async def test_a_suspended_account_cannot_sign_in(api, async_session, fake_redis):
    """The right code of a suspended account opens no session: the app is told
    the account is suspended."""
    user = UserFactory(email="suspended@example.com", suspended_at=datetime.now(UTC))
    async_session.add_all(
        [
            user,
            OTPCodeFactory(
                identifier="suspended@example.com",
                code="123456",
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            ),
        ]
    )
    await async_session.commit()

    response = await api.post(
        "/api/auth/login/verify",
        json={"identifier": "suspended@example.com", "code": "123456"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "account_suspended"
    assert [key async for key in fake_redis.scan_iter("session:*")] == []


async def test_a_session_of_a_suspended_account_is_refused(
    api, async_session, fake_redis
):
    """A session left to a suspended account opens nothing."""
    user = UserFactory(suspended_at=datetime.now(UTC))
    async_session.add(user)
    await async_session.commit()
    session_id = await create_session(fake_redis, user.id)

    api.cookies.set(SESSION_COOKIE, session_id)
    response = await api.get("/api/auth/me")

    assert response.status_code == 401


async def test_the_feeds_of_a_suspended_account_stop(api, async_session):
    """The personal feed and the band feeds of a suspended account answer as
    an unknown token does."""
    user = UserFactory(suspended_at=datetime.now(UTC))
    fanfare = FanfareFactory()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all([user, fanfare])
    await async_session.flush()
    async_session.add(musician)
    await async_session.commit()

    personal = await api.get(f"/api/calendar/user/{user.calendar_token}.ics")
    band = await api.get(f"/api/calendar/fanfare/{musician.calendar_token}.ics")

    assert personal.status_code == 404
    assert band.status_code == 404
