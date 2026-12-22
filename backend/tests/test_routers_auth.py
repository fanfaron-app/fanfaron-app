from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy import event as sa_event
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    AttendanceStatus,
    EventSetlist,
    EventType,
    ExpenseStatus,
    InvitationKind,
    InvitationOutcome,
    MusicianRole,
    Setlist,
    SetlistItem,
    User,
)
from fanfaron.routers.dependencies import client_ip, get_redis
from fanfaron.services.identifier import normalize_identifier
from fanfaron.services.session import (
    SESSION_COOKIE,
    create_session,
    get_session_user_id,
)
from tests.factories import (
    AnnouncementFactory,
    AttendanceFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    OTPCodeFactory,
    PartFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """Yield an HTTP client that uses the test session and the fake Redis."""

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


# --- Login tests ---


@pytest.mark.asyncio
async def test_login_request_code_email(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Asking for a code with an e-mail address sends it by e-mail."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "email")

        response = await test_client.post(
            "/api/auth/login",
            json={"identifier": "test@example.com"},
        )

    assert response.status_code == 200
    assert response.json()["sent_to"] == "email"


@pytest.mark.asyncio
async def test_login_request_code_phone(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Asking for a code with a phone number sends it by SMS."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "phone")

        response = await test_client.post(
            "/api/auth/login",
            json={"identifier": "+33612345678"},
        )

    assert response.status_code == 200
    assert response.json()["sent_to"] == "phone"


@pytest.mark.asyncio
async def test_login_rejects_invalid_identifier(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Asking for a code with a malformed identifier returns 422."""
    response = await test_client.post(
        "/api/auth/login",
        json={"identifier": "not-a-valid-input"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert any(e["loc"] == ["body", "identifier"] for e in detail)


@pytest.mark.asyncio
async def test_login_verify_rejects_invalid_identifier(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Checking a code with a malformed identifier returns 422."""
    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "garbage", "code": "123456"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert any(e["loc"] == ["body", "identifier"] for e in detail)


@pytest.mark.asyncio
async def test_login_send_otp_failure(
    test_client: AsyncClient, async_session: AsyncSession
):
    """When the code cannot be sent, login returns 500 with a stable error code."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (False, "email")

        response = await test_client.post(
            "/api/auth/login",
            json={"identifier": "test@example.com"},
        )

    assert response.status_code == 500
    assert response.json()["detail"] == "Failed to send OTP"
    assert response.json()["code"] == "otp_send_failed"


# --- Rate limiting tests ---


def test_client_ip_present():
    """The client IP is the address of the peer."""
    request = Mock()
    request.client = Mock(host="9.8.7.6")
    assert client_ip(request) == "9.8.7.6"


def test_client_ip_missing():
    """A request with no peer reports the client IP as unknown."""
    request = Mock()
    request.client = None
    assert client_ip(request) == "unknown"


@pytest.mark.asyncio
async def test_login_returns_retry_after(
    test_client: AsyncClient, async_session: AsyncSession
):
    """After a code is sent, the reply gives the wait before another can be asked."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "email")
        response = await test_client.post(
            "/api/auth/login", json={"identifier": "rl@example.com"}
        )

    assert response.status_code == 200
    assert response.json()["retry_after"] == settings.otp_resend_base_cooldown_seconds


@pytest.mark.asyncio
async def test_login_second_request_is_rate_limited(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A second code request for the same address returns 429 with Retry-After."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "email")
        first = await test_client.post(
            "/api/auth/login", json={"identifier": "rl2@example.com"}
        )
        second = await test_client.post(
            "/api/auth/login", json={"identifier": "rl2@example.com"}
        )

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_login_a_second_casing_shares_the_first_one_s_cooldown(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Every counter is keyed on the identifier, so an unfolded address bought a
    fresh budget: thirty codes reached one mailbox where the backoff allows one,
    and the exponential resend delay never grew because each casing started it."""
    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "email")
        first = await test_client.post(
            "/api/auth/login", json={"identifier": "ampli@example.com"}
        )
        second = await test_client.post(
            "/api/auth/login", json={"identifier": "AMPLI@Example.COM"}
        )

    assert first.status_code == 200
    assert second.status_code == 429


@pytest.mark.asyncio
async def test_login_verify_folds_two_casings_into_one_account(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """One mailbox is one person, whichever way the address was typed in.

    Unfolded, signing in as `Twice@` after `twice@` opened a second account on
    the same inbox: two identities nobody can tell apart, each with its own
    bands, and a unique constraint that never saw them as the same.

    The code is filed under whatever the route will look it up as, so that a
    sign-in succeeds either way and the only thing measured here is how many
    accounts came out of the two.
    """
    for casing, code in (
        ("twice@example.com", "111111"),
        ("Twice@Example.COM", "222222"),
    ):
        async_session.add(
            OTPCodeFactory(
                identifier=normalize_identifier(casing),
                code=code,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            )
        )
        await async_session.commit()

        response = await test_client.post(
            "/api/auth/login/verify",
            json={"identifier": casing, "code": code},
        )

        assert response.status_code == 200

    found = await async_session.execute(select(User))
    assert [user.email for user in found.scalars().all()] == ["twice@example.com"]


@pytest.mark.asyncio
async def test_login_region_blocked(
    test_client: AsyncClient, async_session: AsyncSession, monkeypatch
):
    """A number outside the allowed regions is rejected with a 400."""
    monkeypatch.setattr(settings, "sms_allowed_regions", ["BE"])

    response = await test_client.post(
        "/api/auth/login", json={"identifier": "+33612345678"}
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "This phone number is not supported"


@pytest.mark.asyncio
async def test_login_landline_rejected(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A valid landline (right region) can't receive an SMS: 400."""
    response = await test_client.post(
        "/api/auth/login", json={"identifier": "+33123456789"}
    )

    assert response.status_code == 400
    assert response.json() == {
        "detail": "Please use a mobile phone number",
        "code": "phone_not_mobile",
    }


@pytest.mark.asyncio
async def test_login_global_sms_cap_returns_503(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Once the hourly SMS cap of the whole app is reached, phone logins return 503."""
    await fake_redis.set("sms:g:h", settings.sms_global_max_per_hour, ex=3600)

    response = await test_client.post(
        "/api/auth/login", json={"identifier": "+33612345678"}
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "SMS temporarily unavailable"
    assert int(response.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_login_sms_disabled_returns_503(
    test_client: AsyncClient, async_session: AsyncSession, monkeypatch
):
    """The SMS kill-switch rejects phone logins with a non-transient 503."""
    monkeypatch.setattr(settings, "sms_enabled", False)

    response = await test_client.post(
        "/api/auth/login", json={"identifier": "+33612345678"}
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "SMS temporarily unavailable"
    assert "retry-after" not in response.headers


@pytest.mark.asyncio
async def test_login_verify_too_many_attempts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """After too many wrong codes, checking a code returns 429 with Retry-After."""
    await fake_redis.set(
        "otp:verify:test@example.com", settings.otp_verify_max_attempts, ex=300
    )

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "test@example.com", "code": "123456"},
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "Too many attempts"
    assert int(response.headers["retry-after"]) > 0


@pytest.mark.asyncio
async def test_login_verify_invalid_code_counts_attempt(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A wrong guess at a code that exists spends that identifier's budget."""
    otp = OTPCodeFactory(
        identifier="counted@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "counted@example.com", "code": "999999"},
    )

    assert response.status_code == 400
    assert int(await fake_redis.get("otp:verify:counted@example.com")) == 1


@pytest.mark.asyncio
async def test_login_verify_cannot_lock_a_victim_out_of_their_own_code(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The denial that made this endpoint cheap to abuse: no code, no budget spent.

    An anonymous caller used to exhaust the attempts of any address it could
    name, and the owner's real code was refused afterwards.
    """
    for _ in range(settings.otp_verify_max_attempts):
        response = await test_client.post(
            "/api/auth/login/verify",
            json={"identifier": "victim@example.com", "code": "000001"},
        )
        assert response.status_code == 400

    assert await fake_redis.get("otp:verify:victim@example.com") is None

    otp = OTPCodeFactory(
        identifier="victim@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "victim@example.com", "code": "123456"},
    )

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_login_verify_bounds_a_source_that_names_many_identifiers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """What the per-identifier budget stops charging, the per-IP one still counts."""
    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "first@example.com", "code": "000001"},
    )
    assert response.status_code == 400

    keys = await fake_redis.keys("otp:verify:ip:*")
    assert len(keys) == 1
    await fake_redis.set(keys[0], settings.otp_verify_max_per_hour_ip, ex=3600)

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "second@example.com", "code": "000001"},
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "Too many attempts"


@pytest.mark.asyncio
async def test_login_verify_success_resets_limits(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A correct code clears the failed attempts and the resend wait."""
    await fake_redis.set("otp:verify:success@example.com", 2, ex=300)
    await fake_redis.set("otp:cooldown:success@example.com", "1", ex=30)

    otp = OTPCodeFactory(
        identifier="success@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "success@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    assert await fake_redis.get("otp:verify:success@example.com") is None
    assert await fake_redis.get("otp:cooldown:success@example.com") is None


@pytest.mark.asyncio
async def test_login_verify_new_user(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A correct code for a new address opens a session, with no account or band yet."""
    otp = OTPCodeFactory(
        identifier="newuser@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "newuser@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["user_exists"] is False
    assert data["has_fanfares"] is False
    assert data["session_id"]
    assert SESSION_COOKIE in response.cookies


@pytest.mark.asyncio
async def test_login_verify_sets_a_cookie_no_subdomain_can_forge(
    test_client: AsyncClient, async_session: AsyncSession
):
    """The `__Host-` prefix, and the three attributes a browser demands with it.

    Without it, a page on any sibling subdomain — the media host, staging —
    could set `session_id` for the parent domain, and the server would see two
    cookies of the same name with no way to tell which one it issued.
    """
    otp = OTPCodeFactory(
        identifier="prefixed@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "prefixed@example.com", "code": "123456"},
    )

    header = response.headers["set-cookie"]
    assert header.startswith("__Host-session_id=")
    assert "Secure" in header
    assert "HttpOnly" in header
    assert "Path=/" in header
    # A Domain would let the cookie travel to subdomains, and voids the prefix.
    assert "Domain" not in header


@pytest.mark.asyncio
async def test_login_verify_existing_user_with_fanfares(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A correct code for a member says the account exists and has a band."""
    user = UserFactory(email="existing@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="existing@example.com",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "existing@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["user_exists"] is True
    assert data["has_fanfares"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fields", "has_fanfares"),
    [
        ({}, True),
        (
            {"resolved_at": datetime.now(UTC), "outcome": InvitationOutcome.DECLINED},
            False,
        ),
        ({"expires_at": datetime.now(UTC) - timedelta(minutes=1)}, False),
    ],
)
async def test_login_verify_counts_an_invitation_still_waiting(
    test_client: AsyncClient, async_session: AsyncSession, fields, has_fanfares
):
    """Someone invited lands on the invitation, not on creating a band. An
    invitation answered long ago, or past its date, is no band."""
    user = UserFactory(email="invited@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add_all(
        [
            InvitationFactory(user_id=user.id, fanfare_id=fanfare.id, **fields),
            OTPCodeFactory(
                identifier="invited@example.com",
                code="123456",
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            ),
        ]
    )
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "invited@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    assert response.json()["has_fanfares"] is has_fanfares


@pytest.mark.asyncio
async def test_get_me_shows_an_invitation_as_a_membership_not_joined(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The app draws the invitation from it: the role offered, the invitation's
    id, no instrument."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=user.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
    )
    async_session.add(invitation)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/me")

    [membership] = response.json()["fanfares"]
    assert membership["slug"] == fanfare.slug
    assert membership["is_pending"] is True
    assert membership["musician_id"] == str(invitation.id)
    assert membership["role"] == "BOARD"
    assert membership["is_board"] is True
    assert membership["primary_instrument_id"] is None


@pytest.mark.asyncio
async def test_get_me_tells_who_invited_and_until_when(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A lapsed invitation is gone, even before the sweep closes it."""
    user = UserFactory()
    inviter = UserFactory(name="Bea")
    fanfare = FanfareFactory()
    lapsed_band = FanfareFactory()
    async_session.add_all([user, inviter, fanfare, lapsed_band])
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=user.id, fanfare_id=fanfare.id, invited_by_id=inviter.id
    )
    lapsed = InvitationFactory(
        user_id=user.id,
        fanfare_id=lapsed_band.id,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    async_session.add_all([invitation, lapsed])
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/me")

    [membership] = response.json()["fanfares"]
    assert membership["slug"] == fanfare.slug
    assert membership["invited_by_name"] == "Bea"
    expires_at = datetime.fromisoformat(membership["invitation_expires_at"])
    assert expires_at == invitation.expires_at


@pytest.mark.asyncio
async def test_get_me_shows_the_board_invitation_on_the_membership(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member invited onto the board answers from their membership: the band
    is listed once, not a second time as an invitation."""
    user = UserFactory()
    inviter = UserFactory(name="Bea")
    fanfare = FanfareFactory()
    async_session.add_all([user, inviter, fanfare])
    await async_session.commit()
    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()
    invitation = InvitationFactory(
        kind=InvitationKind.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
        musician_id=member.id,
        role=MusicianRole.BOARD,
        invited_by_id=inviter.id,
    )
    async_session.add(invitation)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/me")

    (membership,) = response.json()["fanfares"]
    assert membership["is_pending"] is False
    assert membership["role"] == "MEMBER"
    assert membership["board_invitation"]["id"] == str(invitation.id)
    assert membership["board_invitation"]["invited_by_name"] == "Bea"


@pytest.mark.asyncio
async def test_get_me_says_when_a_board_seat_is_needed(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with nobody on its board needs the seat taken. The name of an
    inviter whose account was deleted is not shown."""
    user = UserFactory()
    founder = UserFactory()
    gone = UserFactory(name="Deleted user", email=None)
    empty, seated = FanfareFactory(name="A"), FanfareFactory(name="B")
    async_session.add_all([user, founder, gone, empty, seated])
    await async_session.commit()
    async_session.add_all(
        [
            InvitationFactory(
                user_id=user.id,
                fanfare_id=empty.id,
                role=MusicianRole.BOARD,
                invited_by_id=gone.id,
            ),
            InvitationFactory(
                user_id=user.id, fanfare_id=seated.id, role=MusicianRole.BOARD
            ),
            MusicianFactory(
                user_id=founder.id, fanfare_id=seated.id, role=MusicianRole.BOARD
            ),
        ]
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/me")

    bands = {f["slug"]: f for f in response.json()["fanfares"]}
    assert bands[empty.slug]["board_seat_needed"] is True
    assert bands[empty.slug]["invited_by_name"] is None
    assert bands[seated.slug]["board_seat_needed"] is False


@pytest.mark.asyncio
async def test_login_verify_invalid_code(
    test_client: AsyncClient, async_session: AsyncSession
):
    """A wrong code is refused with 400."""
    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "test@example.com", "code": "999999"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired code"


@pytest.mark.asyncio
async def test_login_verify_with_phone(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Test login verification using phone number."""
    user = UserFactory(phone="+33612345678", email=None)
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="+33612345678",
        code="123456",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await test_client.post(
        "/api/auth/login/verify",
        json={"identifier": "+33612345678", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["user_exists"] is True


# --- Me endpoint tests ---


@pytest.mark.asyncio
async def test_get_me_success(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """/me returns the user, their bands and roles, and the right to create bands."""
    fanfare = FanfareFactory(name="My Fanfare")
    user = UserFactory(name="John", email="john@example.com")
    async_session.add_all([fanfare, user])
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=fanfare.id
    )
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/me")

    assert response.status_code == 200
    data = response.json()
    assert data["user"]["name"] == "John"
    assert data["user"]["email"] == "john@example.com"
    assert len(data["fanfares"]) == 1
    assert data["fanfares"][0]["name"] == "My Fanfare"
    assert data["fanfares"][0]["is_board"] is True
    assert data["fanfares"][0]["role"] == "BOARD"
    # Creation is open by default, so every account may found a band.
    assert data["user"]["can_create_bands"] is True


@pytest.mark.asyncio
async def test_get_me_tells_whether_the_account_may_create_bands(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """While creation is closed, /me says no unless the operator allowed it."""
    monkeypatch.setattr("fanfaron.config.settings.band_creation_open", False)
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    closed = await test_client.get("/api/auth/me")
    user.can_create_bands = True
    await async_session.commit()
    allowed = await test_client.get("/api/auth/me")

    assert closed.json()["user"]["can_create_bands"] is False
    assert allowed.json()["user"]["can_create_bands"] is True


@pytest.mark.asyncio
async def test_get_me_with_bearer_token(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Auth via Authorization Bearer header instead of cookie."""
    user = UserFactory(name="Bearer User", email="bearer@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)

    response = await test_client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {session_id}"},
    )

    assert response.status_code == 200
    assert response.json()["user"]["name"] == "Bearer User"


@pytest.mark.asyncio
async def test_get_me_with_malformed_bearer(test_client: AsyncClient):
    """Malformed Authorization header falls back to cookie (absent → 401)."""
    for header_value in ["Bearer", "Bearer ", "Basic abc123", ""]:
        response = await test_client.get(
            "/api/auth/me",
            headers={"Authorization": header_value},
        )
        assert response.status_code == 401


@pytest.mark.asyncio
async def test_logout_with_bearer_token(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Logout via Bearer token deletes the session."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)

    response = await test_client.post(
        "/api/auth/logout",
        headers={"Authorization": f"Bearer {session_id}"},
    )

    assert response.status_code == 200
    assert response.json()["success"] is True

    user_id = await get_session_user_id(fake_redis, session_id)
    assert user_id is None


@pytest.mark.asyncio
async def test_get_me_no_session(test_client: AsyncClient):
    """/me without a session cookie returns 401."""
    response = await test_client.get("/api/auth/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_invalid_session(test_client: AsyncClient):
    """/me with an unknown session returns 401."""
    test_client.cookies.set(SESSION_COOKIE, "invalid")

    response = await test_client.get("/api/auth/me")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_get_me_user_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """/me with a session for a user who no longer exists returns 401."""
    from uuid import uuid4

    fake_user_id = uuid4()
    session_id = await create_session(fake_redis, fake_user_id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/me")

    assert response.status_code == 401


# --- Logout tests ---


@pytest.mark.asyncio
async def test_logout_with_session(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Logout ends the current session."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.post("/api/auth/logout")

    assert response.status_code == 200
    assert response.json()["success"] is True

    user_id = await get_session_user_id(fake_redis, session_id)
    assert user_id is None


@pytest.mark.asyncio
async def test_logout_without_session(test_client: AsyncClient):
    """Logout without a session still succeeds."""
    response = await test_client.post("/api/auth/logout")

    assert response.status_code == 200
    assert response.json()["success"] is True


# --- My events tests ---


@pytest.mark.asyncio
async def test_list_my_events_not_authenticated(test_client: AsyncClient):
    """Unauthenticated request returns 401."""
    response = await test_client.get("/api/auth/events")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_my_events_no_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """User with no fanfares gets empty list."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_events_no_upcoming_events(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """User with a fanfare but no upcoming events gets empty list."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_events_with_events(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Returns upcoming events with correct my_status and fanfare info."""
    user = UserFactory()
    fanfare = FanfareFactory(name="Test Band", slug="test-band")
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event1 = EventFactory(
        name="Event A",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
        event_type=EventType.FESTIVAL,
        location="Paris",
    )
    event2 = EventFactory(
        name="Event B",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=3),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    attendance = AttendanceFactory(
        event_id=event1.id,
        musician_id=musician.id,
        status=AttendanceStatus.PRESENT,
    )
    async_session.add(attendance)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]

    assert len(data) == 2
    assert data[0]["name"] == "Event A"
    assert data[0]["my_status"] == "PRESENT"
    assert data[0]["fanfare_name"] == "Test Band"
    assert data[0]["fanfare_slug"] == "test-band"
    assert data[0]["event_type"] == "FESTIVAL"
    assert data[0]["location"] == "Paris"
    assert data[0]["gps_lat"] is None
    assert data[0]["gps_lon"] is None
    assert data[0]["fanfare_logo"] is None
    assert data[0]["conflicts"] == []
    assert data[1]["name"] == "Event B"
    assert data[1]["my_status"] is None
    assert data[1]["event_type"] is None


@pytest.mark.asyncio
async def test_list_my_events_multiple_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events from multiple fanfares are sorted chronologically."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    musician1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    musician2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([musician1, musician2])
    await async_session.commit()

    event1 = EventFactory(
        name="Later Event",
        fanfare_id=fanfare1.id,
        start_date=datetime.now(UTC) + timedelta(days=5),
    )
    event2 = EventFactory(
        name="Sooner Event",
        fanfare_id=fanfare2.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]

    assert len(data) == 2
    assert data[0]["name"] == "Sooner Event"
    assert data[0]["fanfare_slug"] == "band-b"
    assert data[1]["name"] == "Later Event"
    assert data[1]["fanfare_slug"] == "band-a"


@pytest.mark.asyncio
async def test_aggregated_lists_exclude_guest_bands(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated scope covers the bands played in, not the ones guested for."""
    user = UserFactory()
    roster_band = FanfareFactory(name="Band A", slug="band-a")
    guest_band = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, roster_band, guest_band])
    await async_session.commit()

    roster_musician = MusicianFactory(user_id=user.id, fanfare_id=roster_band.id)
    guest_musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=guest_band.id,
        role=MusicianRole.GUEST,
    )
    async_session.add_all([roster_musician, guest_musician])
    await async_session.commit()

    upcoming = datetime.now(UTC) + timedelta(days=1)
    async_session.add_all(
        [
            EventFactory(
                name="Roster Gig", fanfare_id=roster_band.id, start_date=upcoming
            ),
            EventFactory(
                name="Guest Gig", fanfare_id=guest_band.id, start_date=upcoming
            ),
            AnnouncementFactory(
                title="Roster News",
                fanfare_id=roster_band.id,
                author_id=roster_musician.id,
            ),
            AnnouncementFactory(
                title="Guest News",
                fanfare_id=guest_band.id,
                author_id=guest_musician.id,
            ),
            PieceFactory(title="Roster Tune", fanfare_id=roster_band.id),
            PieceFactory(title="Guest Tune", fanfare_id=guest_band.id),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    events = await test_client.get("/api/auth/events")
    assert [e["name"] for e in events.json()["items"]] == ["Roster Gig"]

    announcements = await test_client.get("/api/auth/announcements")
    assert [a["title"] for a in announcements.json()] == ["Roster News"]

    pieces = await test_client.get("/api/auth/pieces")
    assert [p["title"] for p in pieces.json()["items"]] == ["Roster Tune"]


@pytest.mark.asyncio
async def test_badge_counts_cover_guest_bands(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Badge counts stay per band, guests included, so browsing one still badges it."""
    user = UserFactory()
    guest_band = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, guest_band])
    await async_session.commit()

    guest_musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=guest_band.id,
        role=MusicianRole.GUEST,
    )
    async_session.add(guest_musician)
    await async_session.commit()

    async_session.add(
        AnnouncementFactory(
            title="Guest News",
            fanfare_id=guest_band.id,
            author_id=guest_musician.id,
        )
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/badge-counts")
    assert response.status_code == 200
    assert response.json()["band-b"]["unread_announcements"] == 1


@pytest.mark.asyncio
async def test_list_my_events_skips_band_with_events_disabled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Bands that disabled events are excluded from the aggregated list."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a", events_enabled=False)
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id),
            MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id),
        ]
    )
    await async_session.commit()

    async_session.add_all(
        [
            EventFactory(
                name="Hidden",
                fanfare_id=fanfare1.id,
                start_date=datetime.now(UTC) + timedelta(days=2),
            ),
            EventFactory(
                name="Shown",
                fanfare_id=fanfare2.id,
                start_date=datetime.now(UTC) + timedelta(days=1),
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]
    assert [e["fanfare_slug"] for e in data] == ["band-b"]


@pytest.mark.asyncio
async def test_list_my_events_excludes_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Past events are excluded."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    past_event = EventFactory(
        name="Past",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=2),
    )
    future_event = EventFactory(
        name="Future",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]

    assert len(data) == 1
    assert data[0]["name"] == "Future"


@pytest.mark.asyncio
async def test_list_my_events_lists_an_ongoing_event_in_both_periods(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An event going on is both upcoming and past, in every band's list."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    now = datetime.now(UTC)
    async_session.add(
        EventFactory(
            name="Ongoing",
            fanfare_id=fanfare.id,
            start_date=now - timedelta(hours=1),
            end_date=now + timedelta(hours=2),
        )
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    upcoming = await test_client.get("/api/auth/events")
    past = await test_client.get("/api/auth/events?filter=past")

    assert [e["name"] for e in upcoming.json()["items"]] == ["Ongoing"]
    assert [e["name"] for e in past.json()["items"]] == ["Ongoing"]


@pytest.mark.asyncio
async def test_list_my_events_past_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """filter=past returns past events without conflict detection."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    past_event = EventFactory(
        name="Past",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) - timedelta(days=2),
    )
    future_event = EventFactory(
        name="Future",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add_all([past_event, future_event])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events?filter=past")
    assert response.status_code == 200
    data = response.json()["items"]

    assert len(data) == 1
    assert data[0]["name"] == "Past"
    assert data[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_list_my_events_ended_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """filter=ended returns the events over, without the one going on, and
    finds no clash between them."""
    user = UserFactory()
    first, second = FanfareFactory(), FanfareFactory()
    async_session.add_all([user, first, second])
    await async_session.commit()
    async_session.add_all(
        [MusicianFactory(user_id=user.id, fanfare_id=f.id) for f in (first, second)]
    )
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                name="Ongoing",
                fanfare_id=first.id,
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            # The same evening in both bands: a clash, had it been ahead.
            EventFactory(
                name="Over here",
                fanfare_id=first.id,
                start_date=now - timedelta(days=2),
            ),
            EventFactory(
                name="Over there",
                fanfare_id=second.id,
                start_date=now - timedelta(days=2, minutes=30),
            ),
        ]
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/events?filter=ended")

    items = response.json()["items"]
    assert [e["name"] for e in items] == ["Over here", "Over there"]
    assert all(e["conflicts"] == [] for e in items)


@pytest.mark.asyncio
async def test_list_my_events_ended_comes_in_pages(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The events over come a page at a time, the latest first, with the
    filters applied."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                name=f"Day {day}",
                fanfare_id=fanfare.id,
                start_date=now - timedelta(days=day),
                event_type="BUSKING",
            )
            for day in (2, 3, 4)
        ]
        + [
            EventFactory(
                name="Rehearsal",
                fanfare_id=fanfare.id,
                start_date=now - timedelta(days=5),
                event_type="REHEARSAL",
            )
        ]
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    url = "/api/auth/events?filter=ended&limit=2&event_type=BUSKING"

    first = (await test_client.get(url)).json()
    rest = (await test_client.get(f"{url}&cursor={first['next_cursor']}")).json()

    assert [e["name"] for e in first["items"]] == ["Day 2", "Day 3"]
    assert [e["name"] for e in rest["items"]] == ["Day 4"]
    assert rest["next_cursor"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filter_", "offset", "descending"),
    [("upcoming", timedelta(days=1), False), ("past", timedelta(days=-2), True)],
)
async def test_list_my_events_ties_keep_their_order(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    filter_,
    offset,
    descending,
):
    """Events of two bands at the same time come in the order of their ids, in
    the direction of the list, as in a band's own list."""
    user = UserFactory()
    first, second = FanfareFactory(), FanfareFactory()
    async_session.add_all([user, first, second])
    await async_session.commit()

    async_session.add_all(
        [MusicianFactory(user_id=user.id, fanfare_id=f.id) for f in (first, second)]
    )
    when = datetime.now(UTC) + offset
    events = [EventFactory(fanfare_id=f.id, start_date=when) for f in (first, second)]
    async_session.add_all(events)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get(f"/api/auth/events?filter={filter_}")
    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert ids == sorted((str(e.id) for e in events), reverse=descending)


@pytest.mark.asyncio
async def test_list_my_events_imminent_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """filter=imminent returns the events going on and the next two days'."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                name="Ongoing",
                fanfare_id=fanfare.id,
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            EventFactory(
                name="Tomorrow",
                fanfare_id=fanfare.id,
                start_date=now + timedelta(days=1),
            ),
            EventFactory(
                name="Later",
                fanfare_id=fanfare.id,
                start_date=now + timedelta(days=5),
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events?filter=imminent")
    assert response.status_code == 200
    items = response.json()["items"]
    assert [e["name"] for e in items] == ["Ongoing", "Tomorrow"]
    assert datetime.fromisoformat(items[0]["ends_at"]) == datetime.fromisoformat(
        items[0]["end_date"]
    )


@pytest.mark.asyncio
async def test_list_my_events_status_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cancelled events are hidden by default and shown when requested."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    confirmed = EventFactory(
        name="Confirmed",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
        confirmation_status="CONFIRMED",
    )
    cancelled = EventFactory(
        name="Cancelled",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([confirmed, cancelled])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    default_resp = await test_client.get("/api/auth/events")
    default_names = {e["name"] for e in default_resp.json()["items"]}
    assert default_names == {"Confirmed"}

    cancelled_resp = await test_client.get("/api/auth/events?status=CANCELLED")
    cancelled_names = {e["name"] for e in cancelled_resp.json()["items"]}
    assert cancelled_names == {"Cancelled"}


@pytest.mark.asyncio
async def test_list_my_events_type_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Event type filter narrows the results; a non-matching filter is empty."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    festival = EventFactory(
        name="Festival",
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
        event_type=EventType.FESTIVAL,
    )
    async_session.add(festival)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    match_resp = await test_client.get("/api/auth/events?event_type=FESTIVAL")
    assert {e["name"] for e in match_resp.json()["items"]} == {"Festival"}

    # A filter matching nothing yields an empty page (no attendance lookup).
    empty_resp = await test_client.get("/api/auth/events?event_type=REHEARSAL")
    assert empty_resp.json()["items"] == []


@pytest.mark.asyncio
async def test_list_my_events_excludes_pending_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pending musicians don't see events."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_events_excludes_deleted_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Fanfares with deletion_requested_at are excluded."""
    user = UserFactory()
    fanfare = FanfareFactory(deletion_requested_at=datetime.now(UTC))
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


# --- Cancelled events exclusion ---


@pytest.mark.asyncio
async def test_my_events_excludes_cancelled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """GET /events excludes cancelled events."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    active = EventFactory(
        fanfare_id=fanfare.id,
        name="Active Event",
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    cancelled = EventFactory(
        fanfare_id=fanfare.id,
        name="Cancelled Event",
        start_date=datetime.now(UTC) + timedelta(days=2),
        confirmation_status="CANCELLED",
    )
    async_session.add_all([active, cancelled])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 1
    assert data[0]["name"] == "Active Event"
    assert data[0]["confirmation_status"] == "PENDING"


# --- Left musician exclusion ---


@pytest.mark.asyncio
async def test_me_excludes_left_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """GET /me excludes fanfares where the musician has left."""
    user = UserFactory(name="Left User")
    fanfare = FanfareFactory(name="Left Fanfare")
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(musician)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/me")

    assert response.status_code == 200
    data = response.json()
    assert data["fanfares"] == []


@pytest.mark.asyncio
async def test_events_excludes_left_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """GET /events excludes events from fanfares where the musician has left."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_events_with_conflicts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Dashboard events include cross-fanfare conflicts."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    musician1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    musician2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([musician1, musician2])
    await async_session.commit()

    base = datetime.now(UTC) + timedelta(days=2)
    event1 = EventFactory(
        name="Gig A",
        fanfare_id=fanfare1.id,
        start_date=base,
        end_date=base + timedelta(hours=3),
    )
    event2 = EventFactory(
        name="Gig B",
        fanfare_id=fanfare2.id,
        start_date=base + timedelta(hours=1),
        end_date=base + timedelta(hours=4),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 2

    # Both events should have conflicts with each other
    ev_a = next(e for e in data if e["name"] == "Gig A")
    ev_b = next(e for e in data if e["name"] == "Gig B")
    assert len(ev_a["conflicts"]) == 1
    assert ev_a["conflicts"][0]["type"] == "overlap"
    assert ev_a["conflicts"][0]["event_name"] == "Gig B"
    assert ev_a["conflicts"][0]["fanfare_slug"] == "band-b"
    assert ev_a["conflicts"][0]["fanfare_logo"] is None
    assert len(ev_b["conflicts"]) == 1
    assert ev_b["conflicts"][0]["event_name"] == "Gig A"
    assert ev_b["conflicts"][0]["event_type"] is None


@pytest.mark.asyncio
async def test_my_events_send_a_conflict_with_no_name_with_its_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The client names the other event from its type, in its own language."""
    user = UserFactory()
    fanfare1 = FanfareFactory()
    fanfare2 = FanfareFactory()
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()
    base = datetime.now(UTC) + timedelta(days=2)
    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id),
            MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id),
            EventFactory(name="Gig A", fanfare_id=fanfare1.id, start_date=base),
            EventFactory(
                name=None,
                event_type=EventType.REHEARSAL,
                fanfare_id=fanfare2.id,
                start_date=base,
            ),
        ]
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/events")

    gig = next(e for e in response.json()["items"] if e["name"] == "Gig A")
    conflict = gig["conflicts"][0]
    assert (conflict["event_name"], conflict["event_type"]) == (None, "REHEARSAL")


@pytest.mark.asyncio
async def test_list_my_events_conflict_has_status_and_my_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A clash carries the other event's status and my answer to it."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()
    musician1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    musician2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([musician1, musician2])
    base = datetime.now(UTC) + timedelta(days=2)
    event1 = EventFactory(
        name="Gig A",
        fanfare_id=fanfare1.id,
        start_date=base,
        end_date=base + timedelta(hours=3),
        confirmation_status="CONFIRMED",
    )
    event2 = EventFactory(
        name="Gig B",
        fanfare_id=fanfare2.id,
        start_date=base + timedelta(hours=1),
        end_date=base + timedelta(hours=4),
        confirmation_status="PENDING",
    )
    async_session.add_all([event1, event2])
    await async_session.commit()
    async_session.add(
        AttendanceFactory(
            event_id=event2.id,
            musician_id=musician2.id,
            status=AttendanceStatus.MAYBE,
        )
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    # One event per page: the answer to the other event is not on the page.
    response = await test_client.get("/api/auth/events?limit=1")

    assert response.status_code == 200
    [gig_a] = response.json()["items"]
    [clash] = gig_a["conflicts"]
    assert clash["event_name"] == "Gig B"
    assert clash["confirmation_status"] == "PENDING"
    assert clash["my_status"] == "MAYBE"


@pytest.mark.asyncio
async def test_list_my_events_shows_the_instrument_of_my_answer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A row names the instrument I answered with when it is not my main one
    in that band."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    drum = InstrumentFactory(fanfare_id=fanfare.id, kind="BASS_DRUM")
    async_session.add_all([trumpet, drum])
    await async_session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=trumpet.id,
    )
    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=2)
    )
    async_session.add_all([musician, event])
    await async_session.commit()
    async_session.add(
        AttendanceFactory(
            event_id=event.id, musician_id=musician.id, alternate_instrument_id=drum.id
        )
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    response = await test_client.get("/api/auth/events")

    assert response.status_code == 200
    [row] = response.json()["items"]
    assert row["my_alternate_instrument_kind"] == "BASS_DRUM"


@pytest.mark.asyncio
async def test_list_my_events_past_shows_the_clashes_of_an_event_going_on(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """In the past list, an event going on shows its clashes as it does in the
    upcoming list, with events not started yet too. An event over shows none."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=f.id)
            for f in (fanfare1, fanfare2)
        ]
    )
    now = datetime.now(UTC)
    long_ago = now - timedelta(days=3)
    async_session.add_all(
        [
            EventFactory(
                name="Parade A",
                fanfare_id=fanfare1.id,
                start_date=now - timedelta(hours=1),
                end_date=now + timedelta(hours=2),
            ),
            EventFactory(
                name="Gig B",
                fanfare_id=fanfare2.id,
                start_date=now + timedelta(minutes=30),
                end_date=now + timedelta(hours=3),
            ),
            EventFactory(
                name="Old A",
                fanfare_id=fanfare1.id,
                start_date=long_ago,
                end_date=long_ago + timedelta(hours=3),
            ),
            EventFactory(
                name="Old B",
                fanfare_id=fanfare2.id,
                start_date=long_ago + timedelta(hours=1),
                end_date=long_ago + timedelta(hours=4),
            ),
        ]
    )
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    past = (await test_client.get("/api/auth/events?filter=past")).json()["items"]
    upcoming = (await test_client.get("/api/auth/events")).json()["items"]

    by_name = {e["name"]: e for e in past}
    assert [c["event_name"] for c in by_name["Parade A"]["conflicts"]] == ["Gig B"]
    assert by_name["Old A"]["conflicts"] == []
    assert by_name["Old B"]["conflicts"] == []
    parade = next(e for e in upcoming if e["name"] == "Parade A")
    assert [c["event_name"] for c in parade["conflicts"]] == ["Gig B"]


@pytest.mark.asyncio
async def test_list_my_events_same_day_conflict(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Dashboard events detect same-day conflicts across fanfares."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    musician1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    musician2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([musician1, musician2])
    await async_session.commit()

    base = datetime(2030, 6, 15, 8, 0, tzinfo=UTC)
    event1 = EventFactory(
        name="Morning Gig",
        fanfare_id=fanfare1.id,
        start_date=base,
        end_date=base + timedelta(hours=2),
    )
    event2 = EventFactory(
        name="Evening Gig",
        fanfare_id=fanfare2.id,
        start_date=base + timedelta(hours=10),
        end_date=base + timedelta(hours=13),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    data = response.json()["items"]
    ev_a = next(e for e in data if e["name"] == "Morning Gig")
    assert len(ev_a["conflicts"]) == 1
    assert ev_a["conflicts"][0]["type"] == "same_day"
    assert ev_a["conflicts"][0]["event_name"] == "Evening Gig"


@pytest.mark.asyncio
async def test_list_my_events_no_conflicts_same_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Events from the same fanfare do not conflict with each other."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    base = datetime.now(UTC) + timedelta(days=2)
    event1 = EventFactory(
        name="Morning",
        fanfare_id=fanfare.id,
        start_date=base,
        end_date=base + timedelta(hours=3),
    )
    event2 = EventFactory(
        name="Afternoon",
        fanfare_id=fanfare.id,
        start_date=base + timedelta(hours=1),
        end_date=base + timedelta(hours=4),
    )
    async_session.add_all([event1, event2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    data = response.json()["items"]
    for ev in data:
        assert ev["conflicts"] == []


@pytest.mark.asyncio
async def test_list_my_events_includes_fanfare_logo(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Dashboard events include fanfare_logo field."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=1),
    )
    async_session.add(event)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    data = response.json()["items"]
    assert len(data) == 1
    assert data[0]["fanfare_logo"] is None
    assert data[0]["conflicts"] == []


@pytest.mark.asyncio
async def test_list_my_events_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Dashboard events support cursor-based pagination."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    for i in range(3):
        async_session.add(
            EventFactory(
                name=f"Event {i}",
                fanfare_id=fanfare.id,
                start_date=datetime.now(UTC) + timedelta(days=i + 1),
            )
        )

    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    # First page: limit=2
    response = await test_client.get("/api/auth/events?limit=2")
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 2
    assert body["next_cursor"] is not None

    # Second page
    response2 = await test_client.get(
        f"/api/auth/events?limit=2&cursor={body['next_cursor']}"
    )
    assert response2.status_code == 200
    body2 = response2.json()
    assert len(body2["items"]) == 1
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_my_events_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Invalid cursor returns 400."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events?cursor=not-valid")
    assert response.status_code == 400


# --- Announcements dashboard ---


@pytest.mark.asyncio
async def test_list_my_announcements(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """GET /announcements returns announcements from multiple fanfares."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A")
    fanfare2 = FanfareFactory(name="Band B")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    m1 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare1.id,
    )
    m2 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare2.id,
    )
    async_session.add_all([m1, m2])
    await async_session.commit()

    a1 = AnnouncementFactory(fanfare_id=fanfare1.id, author_id=m1.id, title="From A")
    a2 = AnnouncementFactory(fanfare_id=fanfare2.id, author_id=m2.id, title="From B")
    async_session.add_all([a1, a2])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/announcements")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    titles = {d["title"] for d in data}
    assert titles == {"From A", "From B"}
    assert all("fanfare_name" in d for d in data)
    assert all("fanfare_slug" in d for d in data)


@pytest.mark.asyncio
async def test_list_my_announcements_hides_a_departed_author_contact(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated feed serves the same announcements as the per-band one,
    and used to be the site where the same rule was missing."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    viewer = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    author_user = UserFactory(
        name="Former Member",
        email="former@example.com",
        phone="+33600000006",
        avatar="former.png",
    )
    async_session.add_all([viewer, author_user])
    await async_session.commit()

    author = MusicianFactory(
        user_id=author_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(author)
    await async_session.commit()

    async_session.add(
        AnnouncementFactory(fanfare_id=fanfare.id, author_id=author.id, title="Bye")
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/announcements")
    assert response.status_code == 200

    item = response.json()[0]
    assert item["author_name"] == "Former Member"
    assert item["author_email"] is None
    assert item["author_phone"] is None
    assert item["author_avatar"] is None


@pytest.mark.asyncio
async def test_aggregated_routes_refused_without_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated scope reads several bands at once without going through
    `get_fanfare_and_musician`, so it carries the identity check itself."""
    user = UserFactory(name="")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    assert (await test_client.get("/api/auth/announcements")).status_code == 403
    assert (await test_client.get("/api/auth/events")).status_code == 403
    assert (await test_client.get("/api/auth/badge-counts")).status_code == 403
    # The account still reaches what it needs to fix the situation.
    assert (await test_client.get("/api/auth/me")).status_code == 200


@pytest.mark.asyncio
async def test_list_my_announcements_excludes_deleted_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """GET /announcements excludes fanfares with deletion_requested_at."""
    user = UserFactory()
    fanfare = FanfareFactory(deletion_requested_at=datetime.now(UTC))
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(m)
    await async_session.commit()

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=m.id, title="Hidden")
    async_session.add(a)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/announcements")
    assert response.status_code == 200
    assert response.json() == []


# --- Pieces dashboard ---


@pytest.mark.asyncio
async def test_list_my_pieces_not_authenticated(test_client: AsyncClient):
    """GET /pieces requires authentication."""
    response = await test_client.get("/api/auth/pieces")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_my_pieces_no_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user with no active membership gets an empty list."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_pieces_across_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pieces from several fanfares are merged and sorted alphabetically."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a", logo="a.png")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    m1 = MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id)
    m2 = MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id)
    async_session.add_all([m1, m2])
    await async_session.commit()

    piece_b = PieceFactory(title="Beta", composer="X", fanfare_id=fanfare1.id)
    piece_a = PieceFactory(title="Alpha", fanfare_id=fanfare2.id)
    async_session.add_all([piece_b, piece_a])
    await async_session.commit()

    async_session.add(PartFactory(piece_id=piece_b.id))
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces")
    assert response.status_code == 200
    data = response.json()["items"]

    assert [p["title"] for p in data] == ["Alpha", "Beta"]
    assert data[0]["fanfare_slug"] == "band-b"
    assert data[0]["fanfare_logo"] is None
    assert data[0]["part_count"] == 0
    assert data[1]["fanfare_name"] == "Band A"
    assert data[1]["fanfare_logo"] == "/uploads/a.png"
    assert data[1]["composer"] == "X"
    assert data[1]["part_count"] == 1


@pytest.mark.asyncio
async def test_list_my_pieces_search(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The search filter matches piece titles case-insensitively."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    async_session.add_all(
        [
            PieceFactory(title="Bourree", fanfare_id=fanfare.id),
            PieceFactory(title="Tango", fanfare_id=fanfare.id),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces?search=TAN")
    assert response.status_code == 200
    data = response.json()["items"]
    assert [p["title"] for p in data] == ["Tango"]


@pytest.mark.asyncio
async def test_list_my_pieces_search_ignores_accents(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Typing a title without its accents still finds it, as in a band."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    async_session.add_all(
        [
            PieceFactory(title="Été indien", fanfare_id=fanfare.id),
            PieceFactory(title="Tango", fanfare_id=fanfare.id),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces?search=ete")
    assert response.status_code == 200
    assert [p["title"] for p in response.json()["items"]] == ["Été indien"]


@pytest.mark.asyncio
async def test_list_my_pieces_by_state(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated library keeps inactive pieces apart on demand."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    async_session.add_all(
        [
            PieceFactory(title="Bourree", fanfare_id=fanfare.id),
            PieceFactory(title="Tango", fanfare_id=fanfare.id, is_active=False),
        ]
    )
    await async_session.commit()
    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    active = (await test_client.get("/api/auth/pieces?active=true")).json()
    inactive = (await test_client.get("/api/auth/pieces?active=false")).json()

    assert [p["title"] for p in active["items"]] == ["Bourree"]
    assert [(p["title"], p["is_active"]) for p in inactive["items"]] == [
        ("Tango", False)
    ]


@pytest.mark.asyncio
async def test_list_my_pieces_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pieces support cursor-based pagination."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    for title in ["Aaa", "Bbb", "Ccc"]:
        async_session.add(PieceFactory(title=title, fanfare_id=fanfare.id))

    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces?limit=2")
    body = response.json()
    assert [p["title"] for p in body["items"]] == ["Aaa", "Bbb"]
    assert body["next_cursor"] is not None

    response2 = await test_client.get(
        f"/api/auth/pieces?limit=2&cursor={body['next_cursor']}"
    )
    body2 = response2.json()
    assert [p["title"] for p in body2["items"]] == ["Ccc"]
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_my_pieces_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An invalid pieces cursor returns 400."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces?cursor=not-valid")
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_list_my_pieces_excludes_deleted_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pieces from a fanfare pending deletion are hidden."""
    user = UserFactory()
    live = FanfareFactory(name="Live", slug="live")
    doomed = FanfareFactory(
        name="Doomed", slug="doomed", deletion_requested_at=datetime.now(UTC)
    )
    async_session.add_all([user, live, doomed])
    await async_session.commit()

    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=live.id),
            MusicianFactory(user_id=user.id, fanfare_id=doomed.id),
        ]
    )
    await async_session.commit()

    async_session.add_all(
        [
            PieceFactory(title="Kept", fanfare_id=live.id),
            PieceFactory(title="Gone", fanfare_id=doomed.id),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/pieces")
    data = response.json()["items"]
    assert [p["title"] for p in data] == ["Kept"]


# --- Setlists dashboard ---


@pytest.mark.asyncio
async def test_list_my_setlists_not_authenticated(test_client: AsyncClient):
    """GET /setlists requires authentication."""
    response = await test_client.get("/api/auth/setlists")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_my_setlists_no_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user with no active membership gets an empty list."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/setlists")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_list_my_setlists_across_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setlists from several fanfares are merged, sorted, tagged, and counted."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()

    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=fanfare1.id),
            MusicianFactory(user_id=user.id, fanfare_id=fanfare2.id),
        ]
    )
    await async_session.commit()

    beta = Setlist(fanfare_id=fanfare1.id, name="Beta")
    alpha = Setlist(fanfare_id=fanfare2.id, name="Alpha")
    async_session.add_all([beta, alpha])
    await async_session.commit()

    piece1 = PieceFactory(title="One", fanfare_id=fanfare1.id, duration_seconds=95)
    piece2 = PieceFactory(title="Two", fanfare_id=fanfare1.id)
    event = EventFactory(fanfare_id=fanfare1.id)
    async_session.add_all([piece1, piece2, event])
    await async_session.commit()

    async_session.add_all(
        [
            SetlistItem(setlist_id=beta.id, piece_id=piece1.id, position=0),
            SetlistItem(setlist_id=beta.id, piece_id=piece2.id, position=1),
            EventSetlist(event_id=event.id, setlist_id=beta.id, position=0),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/setlists")
    assert response.status_code == 200
    data = response.json()

    assert [s["name"] for s in data] == ["Alpha", "Beta"]
    assert data[0]["fanfare_name"] == "Band B"
    assert data[0]["fanfare_slug"] == "band-b"
    assert data[0]["tune_count"] == 0
    assert data[0]["event_count"] == 0
    assert data[1]["fanfare_name"] == "Band A"
    assert data[1]["fanfare_slug"] == "band-a"
    assert data[1]["tune_count"] == 2
    assert data[1]["duration_seconds"] == 95
    assert data[1]["untimed_count"] == 1
    assert data[1]["event_count"] == 1


# --- Expenses dashboard ---


@pytest.mark.asyncio
async def test_list_my_expenses_not_authenticated(test_client: AsyncClient):
    """GET /expenses requires authentication."""
    response = await test_client.get("/api/auth/expenses")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_my_expenses_no_fanfares(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user with no active membership gets an empty list."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


@pytest.mark.asyncio
async def test_list_my_expenses_scopes_by_role(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board sees every claim in their fanfare; members only their own."""
    user = UserFactory()
    other = UserFactory()
    board_band = FanfareFactory(name="Board Band", slug="board-band", logo="b.png")
    member_band = FanfareFactory(name="Member Band", slug="member-band")
    async_session.add_all([user, other, board_band, member_band])
    await async_session.commit()

    me_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=board_band.id,
    )
    me_member = MusicianFactory(user_id=user.id, fanfare_id=member_band.id)
    other_in_board = MusicianFactory(user_id=other.id, fanfare_id=board_band.id)
    other_in_member = MusicianFactory(user_id=other.id, fanfare_id=member_band.id)
    async_session.add_all([me_board, me_member, other_in_board, other_in_member])
    await async_session.commit()

    now = datetime.now(UTC)
    ev_board = EventFactory(
        fanfare_id=board_band.id, start_date=now + timedelta(days=1)
    )
    ev_member = EventFactory(
        fanfare_id=member_band.id, start_date=now + timedelta(days=1)
    )
    async_session.add_all([ev_board, ev_member])
    await async_session.commit()

    async_session.add_all(
        [
            ExpenseFactory(
                comment="board-mine",
                fanfare_id=ev_board.fanfare_id,
                event_id=ev_board.id,
                musician_id=me_board.id,
            ),
            ExpenseFactory(
                comment="board-other",
                fanfare_id=ev_board.fanfare_id,
                event_id=ev_board.id,
                musician_id=other_in_board.id,
            ),
            ExpenseFactory(
                comment="member-mine",
                fanfare_id=ev_member.fanfare_id,
                event_id=ev_member.id,
                musician_id=me_member.id,
            ),
            ExpenseFactory(
                comment="member-other",
                fanfare_id=ev_member.fanfare_id,
                event_id=ev_member.id,
                musician_id=other_in_member.id,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses")
    assert response.status_code == 200
    data = response.json()["items"]

    by_desc = {d["comment"]: d for d in data}
    assert set(by_desc) == {"board-mine", "board-other", "member-mine"}
    assert by_desc["board-mine"]["fanfare_slug"] == "board-band"
    assert by_desc["board-mine"]["fanfare_logo"] == "/uploads/b.png"
    assert by_desc["member-mine"]["fanfare_slug"] == "member-band"
    assert by_desc["member-mine"]["fanfare_logo"] is None


@pytest.mark.asyncio
async def test_list_my_expenses_reads_the_event_from_the_join(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """No second statement for the event, which is where the 500 came from.

    Each statement gets its own snapshot, so an event deleted between the two
    left the relationship None while the join had just vouched for it.
    """
    user = UserFactory()
    band = FanfareFactory()
    async_session.add_all([user, band])
    await async_session.commit()

    me = MusicianFactory(role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band.id)
    async_session.add(me)
    await async_session.commit()

    ev = EventFactory(fanfare_id=band.id, start_date=datetime.now(UTC) + timedelta(1))
    async_session.add(ev)
    await async_session.commit()
    async_session.add(
        ExpenseFactory(fanfare_id=ev.fanfare_id, event_id=ev.id, musician_id=me.id)
    )
    await async_session.commit()

    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    engine = async_session.get_bind().engine  # type: ignore[union-attr]
    sa_event.listen(engine, "before_cursor_execute", record)

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)
    response = await test_client.get("/api/auth/expenses")

    sa_event.remove(engine, "before_cursor_execute", record)

    assert response.status_code == 200
    assert response.json()["items"][0]["event_name"] == ev.name
    assert [s for s in statements if "FROM expense LEFT OUTER JOIN event" in s]
    assert not [s for s in statements if "FROM event WHERE" in s]


@pytest.mark.asyncio
async def test_list_my_expenses_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Expenses support cursor-based pagination, newest first."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(m)
    await async_session.commit()

    now = datetime.now(UTC)
    event = EventFactory(fanfare_id=fanfare.id, start_date=now + timedelta(days=1))
    async_session.add(event)
    await async_session.commit()

    for i in range(3):
        async_session.add(
            ExpenseFactory(
                comment=f"Expense {i}",
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=m.id,
                created_at=now - timedelta(days=i),
            )
        )

    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses?limit=2")
    body = response.json()
    assert [e["comment"] for e in body["items"]] == ["Expense 0", "Expense 1"]
    assert body["next_cursor"] is not None

    response2 = await test_client.get(
        f"/api/auth/expenses?limit=2&cursor={body['next_cursor']}"
    )
    body2 = response2.json()
    assert [e["comment"] for e in body2["items"]] == ["Expense 2"]
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_my_expenses_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An invalid expenses cursor returns 400."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=user.id,
            fanfare_id=fanfare.id,
        )
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses?cursor=not-valid")
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_list_my_expenses_status_filter(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated list can be filtered by status."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    m = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(m)
    await async_session.commit()

    now = datetime.now(UTC)
    event = EventFactory(fanfare_id=fanfare.id, start_date=now + timedelta(days=1))
    async_session.add(event)
    await async_session.commit()

    async_session.add_all(
        [
            ExpenseFactory(
                comment="pending",
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=m.id,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                comment="reimbursed",
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=m.id,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=1000,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses?status=PENDING")
    assert response.status_code == 200
    descs = {e["comment"] for e in response.json()["items"]}
    assert descs == {"pending"}


@pytest.mark.asyncio
async def test_my_expenses_by_musician_not_authenticated(test_client: AsyncClient):
    """The aggregated by-musician pivot requires authentication."""
    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_my_expenses_by_musician_no_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user who is board nowhere gets an empty by-musician pivot."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_offset": None}


@pytest.mark.asyncio
async def test_my_expenses_by_musician_board_lists_roster_up_to_date(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board fanfare with no expenses still lists its roster as up to date."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=user.id,
            fanfare_id=fanfare.id,
        )
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["pending_count"] == 0
    assert items[0]["pending_total"] == 0
    assert items[0]["has_left"] is False


@pytest.mark.asyncio
async def test_my_expenses_by_musician_keeps_an_unsettled_departure(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated pivot mirrors the mono one: a departure stays listed while
    a claim of theirs is pending, and drops off once it is decided."""
    user = UserFactory()
    owed_user = UserFactory()
    settled_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, owed_user, settled_user, fanfare])
    await async_session.commit()

    me = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    owed = MusicianFactory(
        user_id=owed_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    settled = MusicianFactory(
        user_id=settled_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([me, owed, settled])
    await async_session.commit()

    event = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=1)
    )
    async_session.add(event)
    await async_session.commit()

    async_session.add_all(
        [
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=owed.id,
                amount=3300,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=settled.id,
                amount=1200,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=0,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 200
    by_id = {i["musician_id"]: i for i in response.json()["items"]}

    assert by_id[str(owed.id)]["has_left"] is True
    assert by_id[str(owed.id)]["pending_total"] == 3300
    assert str(settled.id) not in by_id


@pytest.mark.asyncio
async def test_my_expenses_by_musician_aggregates(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pivot aggregates pending totals per musician over board fanfares only."""
    user = UserFactory(avatar=None)
    other = UserFactory(avatar="av.png")
    band_a = FanfareFactory(name="Band A", slug="band-a", logo="a.png")
    band_b = FanfareFactory(name="Band B", slug="band-b", logo=None)
    async_session.add_all([user, other, band_a, band_b])
    await async_session.commit()

    me_a = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band_a.id
    )
    me_b = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band_b.id
    )
    other_a = MusicianFactory(user_id=other.id, fanfare_id=band_a.id)
    async_session.add_all([me_a, me_b, other_a])
    await async_session.commit()

    now = datetime.now(UTC)
    ev_a = EventFactory(fanfare_id=band_a.id, start_date=now + timedelta(days=1))
    ev_b = EventFactory(fanfare_id=band_b.id, start_date=now + timedelta(days=1))
    async_session.add_all([ev_a, ev_b])
    await async_session.commit()

    async_session.add_all(
        [
            # other_a: two pending in band A (5000 + 3000 = 8000)
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=other_a.id,
                amount=5000,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=other_a.id,
                amount=3000,
                status=ExpenseStatus.PENDING,
            ),
            # me_a: one reimbursed only in band A (no pending)
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=me_a.id,
                amount=4000,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=4000,
            ),
            # me_b: one pending in band B (2000)
            ExpenseFactory(
                fanfare_id=ev_b.fanfare_id,
                event_id=ev_b.id,
                musician_id=me_b.id,
                amount=2000,
                status=ExpenseStatus.PENDING,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 200
    items = response.json()["items"]

    # Ordered by pending total desc: other_a (8000), me_b (2000), me_a (0)
    assert [i["pending_total"] for i in items] == [8000, 2000, 0]
    by_id = {i["musician_id"]: i for i in items}

    row_other = by_id[str(other_a.id)]
    assert row_other["pending_count"] == 2
    assert row_other["fanfare_slug"] == "band-a"
    assert row_other["fanfare_logo"] == "/uploads/a.png"
    assert row_other["musician_avatar"] == "/uploads/av.png"

    row_me_b = by_id[str(me_b.id)]
    assert row_me_b["fanfare_slug"] == "band-b"
    assert row_me_b["fanfare_logo"] is None
    assert row_me_b["musician_avatar"] is None

    assert by_id[str(me_a.id)]["pending_count"] == 0
    # No category: what the board would reimburse is what was spent.
    assert row_other["pending_due"] == 8000


@pytest.mark.asyncio
async def test_my_expenses_by_musician_lists_my_own_row_where_i_am_a_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """In a band where I am a plain member, the directory lists my own row and
    nobody else's, and only once I have claimed something there."""
    user = UserFactory()
    other = UserFactory()
    board_band = FanfareFactory(slug="board-band")
    member_band = FanfareFactory(slug="member-band")
    quiet_band = FanfareFactory(slug="quiet-band")
    async_session.add_all([user, other, board_band, member_band, quiet_band])
    await async_session.commit()

    me_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=board_band.id,
    )
    me_member = MusicianFactory(user_id=user.id, fanfare_id=member_band.id)
    me_quiet = MusicianFactory(user_id=user.id, fanfare_id=quiet_band.id)
    other_member = MusicianFactory(user_id=other.id, fanfare_id=member_band.id)
    async_session.add_all([me_board, me_member, me_quiet, other_member])
    await async_session.commit()

    event = EventFactory(
        fanfare_id=member_band.id, start_date=datetime.now(UTC) + timedelta(days=1)
    )
    async_session.add(event)
    await async_session.commit()
    async_session.add_all(
        [
            # Settled: my row still shows, so the claim stays reachable.
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=me_member.id,
                amount=1500,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=1500,
            ),
            # A large pending one: by amount alone, my row would come first.
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=me_member.id,
                amount=90000,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=other_member.id,
                amount=4000,
                status=ExpenseStatus.PENDING,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician")
    assert response.status_code == 200
    items = response.json()["items"]
    ids = {i["musician_id"] for i in items}
    assert str(me_board.id) in ids
    assert str(me_member.id) in ids
    # My own row comes after the rows I can act on, whatever its amount.
    assert items[-1]["musician_id"] == str(me_member.id)
    # Not the others of a band I do not run, nor me where I claimed nothing.
    assert str(other_member.id) not in ids
    assert str(me_quiet.id) not in ids


@pytest.mark.asyncio
async def test_my_expenses_by_musician_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The by-musician pivot supports offset pagination."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    me = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(me)
    await async_session.commit()

    now = datetime.now(UTC)
    event = EventFactory(fanfare_id=fanfare.id, start_date=now + timedelta(days=1))
    async_session.add(event)
    await async_session.commit()

    # Three musicians with distinct pending totals to make ordering deterministic.
    for i in range(3):
        other = UserFactory()
        async_session.add(other)
        await async_session.commit()
        musician = MusicianFactory(user_id=other.id, fanfare_id=fanfare.id)
        async_session.add(musician)
        await async_session.commit()
        async_session.add(
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=musician.id,
                amount=(i + 1) * 1000,
                status=ExpenseStatus.PENDING,
            )
        )
        await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-musician?limit=2")
    body = response.json()
    # Full roster: the three others (3000/2000/1000) plus board "me" up to date (0).
    assert [i["pending_total"] for i in body["items"]] == [3000, 2000]
    assert body["next_offset"] == 2

    response2 = await test_client.get("/api/auth/expenses/by-musician?limit=2&offset=2")
    body2 = response2.json()
    assert [i["pending_total"] for i in body2["items"]] == [1000, 0]
    assert body2["next_offset"] is None


@pytest.mark.asyncio
async def test_my_expenses_by_event_not_authenticated(test_client: AsyncClient):
    """The aggregated by-event pivot requires authentication."""
    response = await test_client.get("/api/auth/expenses/by-event")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_my_expenses_by_event_no_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user who is board nowhere gets an empty by-event pivot."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-event")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_offset": None}


@pytest.mark.asyncio
async def test_my_expenses_by_event_aggregates(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pivot totals event cost (reimbursed/pending) over board fanfares only."""
    user = UserFactory()
    other = UserFactory()
    band_a = FanfareFactory(name="Band A", slug="band-a", logo="a.png")
    band_b = FanfareFactory(name="Band B", slug="band-b", logo=None)
    async_session.add_all([user, other, band_a, band_b])
    await async_session.commit()

    me_a = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band_a.id
    )
    me_b = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band_b.id
    )
    other_a = MusicianFactory(user_id=other.id, fanfare_id=band_a.id)
    async_session.add_all([me_a, me_b, other_a])
    await async_session.commit()

    now = datetime.now(UTC)
    ev_a = EventFactory(
        fanfare_id=band_a.id, name="Gig A", start_date=now + timedelta(days=2)
    )
    ev_b = EventFactory(
        fanfare_id=band_b.id, name="Gig B", start_date=now + timedelta(days=1)
    )
    async_session.add_all([ev_a, ev_b])
    await async_session.commit()

    async_session.add_all(
        [
            # Gig A: pending 5000 + reimbursed 1500 (amount 3000) + refused 9000
            # => cost 6500, 3 claims, 2 distinct musicians.
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=me_a.id,
                amount=5000,
                status=ExpenseStatus.PENDING,
            ),
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=other_a.id,
                amount=3000,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=1500,
            ),
            ExpenseFactory(
                fanfare_id=ev_a.fanfare_id,
                event_id=ev_a.id,
                musician_id=other_a.id,
                amount=9000,
                status=ExpenseStatus.REIMBURSED,
                reimbursed_amount=0,
            ),
            # Gig B: one pending 2000.
            ExpenseFactory(
                fanfare_id=ev_b.fanfare_id,
                event_id=ev_b.id,
                musician_id=me_b.id,
                amount=2000,
                status=ExpenseStatus.PENDING,
            ),
        ]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-event")
    assert response.status_code == 200
    items = response.json()["items"]

    # Ordered by start_date desc: Gig A (day+2) before Gig B (day+1).
    assert [i["event_name"] for i in items] == ["Gig A", "Gig B"]
    by_id = {i["event_id"]: i for i in items}

    row_a = by_id[str(ev_a.id)]
    assert row_a["total_cost"] == 6500
    assert row_a["pending_due"] == 5000
    assert row_a["reimbursed_total"] == 1500
    assert row_a["claim_count"] == 3
    assert row_a["pending_count"] == 1  # the refused one is settled, not waiting
    assert row_a["person_count"] == 2
    assert row_a["fanfare_slug"] == "band-a"
    assert row_a["fanfare_logo"] == "/uploads/a.png"

    row_b = by_id[str(ev_b.id)]
    assert row_b["total_cost"] == 2000
    assert row_b["pending_count"] == 1
    assert row_b["fanfare_logo"] is None


@pytest.mark.asyncio
async def test_my_expenses_by_event_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The by-event pivot supports offset pagination."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    me = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(me)
    await async_session.commit()

    now = datetime.now(UTC)
    for i in range(3):
        event = EventFactory(
            fanfare_id=fanfare.id,
            name=f"Gig {i}",
            start_date=now + timedelta(days=i),
        )
        async_session.add(event)
        await async_session.commit()
        async_session.add(
            ExpenseFactory(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=me.id,
                status=ExpenseStatus.PENDING,
            )
        )
        await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/expenses/by-event?limit=2")
    body = response.json()
    # Newest first: Gig 2, Gig 1.
    assert [i["event_name"] for i in body["items"]] == ["Gig 2", "Gig 1"]
    assert body["next_offset"] == 2

    response2 = await test_client.get("/api/auth/expenses/by-event?limit=2&offset=2")
    body2 = response2.json()
    assert [i["event_name"] for i in body2["items"]] == ["Gig 0"]
    assert body2["next_offset"] is None


@pytest.mark.asyncio
async def test_list_my_events_all_day_conflicts(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A gig on the day of an all-day event in another band overlaps it."""
    user = UserFactory()
    fanfare1 = FanfareFactory(name="Band A", slug="band-a")
    fanfare2 = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, fanfare1, fanfare2])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(user_id=user.id, fanfare_id=f.id)
            for f in (fanfare1, fanfare2)
        ]
    )
    await async_session.commit()

    day = datetime(2030, 6, 15, tzinfo=UTC)
    market = EventFactory(
        name="Market", fanfare_id=fanfare1.id, start_date=day, all_day=True
    )
    gig = EventFactory(
        name="Gig", fanfare_id=fanfare2.id, start_date=day + timedelta(hours=20)
    )
    async_session.add_all([market, gig])
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    test_client.cookies.set(SESSION_COOKIE, session_id)

    response = await test_client.get("/api/auth/events")
    items = {e["name"]: e for e in response.json()["items"]}
    assert items["Market"]["all_day"] is True
    assert [(c["type"], c["event_name"]) for c in items["Market"]["conflicts"]] == [
        ("overlap", "Gig")
    ]
    assert items["Gig"]["conflicts"][0]["all_day"] is True


@pytest.mark.asyncio
async def test_my_expenses_include_the_claims_with_no_event(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The aggregated list and, when asked, the by-event directory carry the
    claims with no event, each in its band."""
    user = UserFactory()
    band_a = FanfareFactory(name="Band A", slug="band-a")
    band_b = FanfareFactory(name="Band B", slug="band-b")
    async_session.add_all([user, band_a, band_b])
    await async_session.commit()
    board_a = MusicianFactory(
        role=MusicianRole.BOARD, user_id=user.id, fanfare_id=band_a.id
    )
    member_b = MusicianFactory(user_id=user.id, fanfare_id=band_b.id)
    async_session.add_all([board_a, member_b])
    await async_session.commit()
    for musician in (board_a, member_b):
        async_session.add(
            ExpenseFactory(
                fanfare_id=musician.fanfare_id,
                musician_id=musician.id,
                spent_on=date(2099, 3, 4),
            )
        )

    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))

    listed = await test_client.get("/api/auth/expenses")
    plain = await test_client.get("/api/auth/expenses/by-event")
    asked = await test_client.get(
        "/api/auth/expenses/by-event", params={"include_no_event": "true"}
    )

    items = listed.json()["items"]
    assert {item["fanfare_slug"] for item in items} == {"band-a", "band-b"}
    assert {item["spent_on"] for item in items} == {"2099-03-04"}
    assert plain.json()["items"] == []
    rows = asked.json()["items"]
    assert [(row["event_id"], row["fanfare_slug"]) for row in rows] == [
        (None, "band-a")
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("filter_", "days", "through", "names"),
    [
        ("ended", [-2, -3, -4, -5], "Day -4", ["Day -2", "Day -3", "Day -4"]),
        ("upcoming", [2, 3, 4, 5], "Day 4", ["Day 2", "Day 3", "Day 4"]),
    ],
)
async def test_list_my_events_first_page_reaches_an_event(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    filter_,
    days,
    through,
    names,
):
    """A first page reaches the event asked for, and the next page goes on
    after it."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    now = datetime.now(UTC)
    events = [
        EventFactory(
            name=f"Day {day}",
            fanfare_id=fanfare.id,
            start_date=now + timedelta(days=day),
        )
        for day in days
    ]
    async_session.add_all(events)
    await async_session.commit()
    ids = {e.name: e.id for e in events}
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    url = f"/api/auth/events?filter={filter_}&limit=1"

    first = (await test_client.get(f"{url}&through={ids[through]}")).json()
    rest = (await test_client.get(f"{url}&cursor={first['next_cursor']}")).json()

    assert [e["name"] for e in first["items"]] == names
    assert [e["name"] for e in rest["items"]] == [f"Day {days[-1]}"]


@pytest.mark.asyncio
@pytest.mark.parametrize("filter_", ["ended", "upcoming"])
async def test_list_my_events_through_too_far_is_ignored(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    monkeypatch,
    filter_,
):
    """An event too far, or not in the list, leaves the page as it was."""
    monkeypatch.setattr("fanfaron.services.event_listing.THROUGH_MAX", 2)
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    sign = -1 if filter_ == "ended" else 1
    now = datetime.now(UTC)
    events = [
        EventFactory(fanfare_id=fanfare.id, start_date=now + timedelta(days=sign * day))
        for day in (2, 3, 4)
    ]
    async_session.add_all(events)
    await async_session.commit()
    test_client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    url = f"/api/auth/events?filter={filter_}&limit=1"

    too_far = (await test_client.get(f"{url}&through={events[2].id}")).json()
    unknown = (await test_client.get(f"{url}&through={uuid4()}")).json()
    broken = await test_client.get(f"{url}&through=not-an-id")

    assert len(too_far["items"]) == 1
    assert len(unknown["items"]) == 1
    assert broken.status_code == 200
    assert len(broken.json()["items"]) == 1
