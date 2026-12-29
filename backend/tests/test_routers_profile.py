from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch

import pytest
from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.models import (
    ClientVersion,
    Diet,
    GarmentCut,
    GarmentSize,
    InvitationLink,
    Musician,
    MusicianRole,
    OTPCode,
    OTPPurpose,
    PushSubscription,
    User,
)
from fanfaron.services.account import close_account
from fanfaron.services.session import (
    SESSION_COOKIE,
    create_session,
    get_session_user_id,
)
from tests import files
from tests.factories import (
    FanfareFactory,
    MusicianFactory,
    OTPCodeFactory,
    PushSubscriptionFactory,
    UserFactory,
)


async def _auth_client(client: AsyncClient, redis, user_id) -> AsyncClient:
    """Set a valid session cookie on the client."""
    session_id = await create_session(redis, user_id)
    client.cookies.set(SESSION_COOKIE, session_id)
    return client


# --- Update name ---


async def test_update_name(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Update user name via PATCH /api/auth/profile."""
    user = UserFactory(name="Old Name")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch(
        "/api/auth/profile",
        json={"name": "New Name"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "New Name"
    assert data["id"] == str(user.id)


async def test_update_name_not_authenticated(api_client: AsyncClient):
    """401 when not authenticated."""
    response = await api_client.patch(
        "/api/auth/profile",
        json={"name": "New Name"},
    )
    assert response.status_code == 401


async def test_update_profile_refuses_an_unknown_field(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A field the model does not declare is an error, not something to skip.

    Dropping it in silence is what makes a client's typo look like a server
    that acknowledged the change and did nothing with it. Stands for every
    `RequestModel` — the rule is on the shared base, not on this one body."""
    user = UserFactory(name="Old Name")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch(
        "/api/auth/profile",
        json={"name": "New Name", "is_admin": True},
    )

    assert response.status_code == 422
    await async_session.refresh(user)
    assert user.name == "Old Name"


# --- Garment and diet ---


async def test_update_garment_and_diet(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The three logistics fields are set through the same profile PATCH."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch(
        "/api/auth/profile",
        json={"garment_cut": "FITTED", "garment_size": "L", "diet": "VEGAN"},
    )

    assert response.status_code == 200
    assert response.json()["garment_cut"] == "FITTED"
    assert response.json()["garment_size"] == "L"
    assert response.json()["diet"] == "VEGAN"
    await async_session.refresh(user)
    assert user.garment_cut == GarmentCut.FITTED
    assert user.garment_size == GarmentSize.L
    assert user.diet == Diet.VEGAN


async def test_clearing_a_logistics_field_takes_the_answer_back(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Sending null clears the value: leaving a field empty is the whole
    consent mechanism, so taking an answer back has to be possible."""
    user = UserFactory(diet=Diet.VEGAN, garment_size=GarmentSize.L)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch("/api/auth/profile", json={"diet": None})

    assert response.status_code == 200
    assert response.json()["diet"] is None
    await async_session.refresh(user)
    assert user.diet is None
    # Untouched, because the body did not mention it. `exclude_unset` is what
    # tells "clear this" from "I am not talking about this one".
    assert user.garment_size == GarmentSize.L


async def test_update_rejects_a_size_that_is_not_on_the_order_form(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A value outside the enum is refused rather than stored."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch(
        "/api/auth/profile", json={"garment_size": "XXXXL"}
    )

    assert response.status_code == 422
    await async_session.refresh(user)
    assert user.garment_size is None


async def test_me_carries_the_logistics_fields(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The profile form reads them back from /me, like the name and avatar."""
    user = UserFactory(
        garment_cut=GarmentCut.UNISEX, garment_size=GarmentSize.XS, diet=Diet.VEGETARIAN
    )
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.get("/api/auth/me")

    assert response.status_code == 200
    assert response.json()["user"]["garment_cut"] == "UNISEX"
    assert response.json()["user"]["garment_size"] == "XS"
    assert response.json()["user"]["diet"] == "VEGETARIAN"


# --- Language ---


async def test_update_locale(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The app saves the language it is read in, and /me gives it back."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch("/api/auth/profile", json={"locale": "fr"})

    assert response.status_code == 200
    assert response.json()["locale"] == "fr"
    await async_session.refresh(user)
    assert user.locale == "fr"
    response = await api_client.get("/api/auth/me")
    assert response.json()["user"]["locale"] == "fr"


async def test_update_rejects_an_unsupported_locale(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Only the languages the app is translated into are stored."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch("/api/auth/profile", json={"locale": "ja"})

    assert response.status_code == 422
    await async_session.refresh(user)
    assert user.locale is None


# --- Time zone ---


async def test_update_timezone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The app saves the time zone it is read in, and /me gives it back."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch(
        "/api/auth/profile", json={"timezone": "America/New_York"}
    )

    assert response.status_code == 200
    assert response.json()["timezone"] == "America/New_York"
    await async_session.refresh(user)
    assert user.timezone == "America/New_York"
    response = await api_client.get("/api/auth/me")
    assert response.json()["user"]["timezone"] == "America/New_York"


@pytest.mark.parametrize("name", ["Nowhere/Town", "../etc/passwd", ""])
async def test_update_rejects_an_unknown_timezone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, name: str
):
    """Only the names the time zone database knows are stored."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.patch("/api/auth/profile", json={"timezone": name})

    assert response.status_code == 422
    await async_session.refresh(user)
    assert user.timezone is None


# --- Upload avatar ---


async def test_upload_avatar(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Upload avatar via POST /api/auth/profile/avatar."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    fake_image = BytesIO(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.jpg", fake_image, "image/jpeg")},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["avatar"].startswith("/uploads/avatar-")
    assert data["avatar"].endswith(".jpg")


async def test_upload_avatar_invalid_type(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when file type is not allowed."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    fake_file = BytesIO(b"not an image")
    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.txt", fake_file, "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "File must be JPEG, PNG, or WebP"


async def test_upload_avatar_believes_the_bytes_and_not_the_declared_type(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A page announced as an image is a page, and is refused as one.

    Signing up is self-service, so this route is reachable by anyone on the
    internet, and the media domain shares the app's site: a document stored here
    would execute beside the session cookie.
    """
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.png", BytesIO(files.HTML), "image/png")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "File must be JPEG, PNG, or WebP"


async def test_upload_avatar_ignores_the_extension_the_client_asked_for(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The stored name comes from the bytes; the client does not get a say.

    The declared type used to be checked and the extension copied, so a real
    PNG called `x.html` was stored as HTML and served as a document.
    """
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("evil.html", BytesIO(files.PNG), "image/png")},
    )

    assert response.status_code == 200
    assert response.json()["avatar"].endswith(".webp")


async def test_upload_avatar_too_large(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when file exceeds 2 MB."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    big_file = BytesIO(b"\x00" * (3 * 1024 * 1024))
    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.jpg", big_file, "image/jpeg")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "File must be under 2 MB"


@pytest.mark.filterwarnings("ignore::PIL.Image.DecompressionBombWarning")
async def test_upload_avatar_too_many_pixels(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, storage_dir
):
    """The byte cap bounds nothing here: 69 bytes of header announce 56
    megapixels, which used to be decoded in full on the event loop."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.png", BytesIO(files.PNG_BOMB), "image/png")},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Image exceeds 50 megapixels"
    assert not list(storage_dir.iterdir())


async def test_upload_avatar_replaces_old(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, storage_dir
):
    """Uploading a new avatar deletes the old file."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    # Upload first avatar
    fake_image1 = BytesIO(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    response1 = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar1.jpg", fake_image1, "image/jpeg")},
    )
    assert response1.status_code == 200
    old_filename = response1.json()["avatar"].replace("/uploads/", "")
    old_path = storage_dir / old_filename
    assert old_path.exists()

    # Upload second avatar
    fake_image2 = BytesIO(b"\xff\xd8\xff\xe0" + b"\x00" * 200)
    response2 = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar2.jpg", fake_image2, "image/jpeg")},
    )
    assert response2.status_code == 200

    # Old file should be deleted
    assert not old_path.exists()


# --- Delete avatar ---


async def test_delete_avatar(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, storage_dir
):
    """Delete avatar via DELETE /api/auth/profile/avatar."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    # Upload first
    fake_image = BytesIO(b"\xff\xd8\xff\xe0" + b"\x00" * 100)
    upload_response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.jpg", fake_image, "image/jpeg")},
    )
    assert upload_response.status_code == 200
    filename = upload_response.json()["avatar"].replace("/uploads/", "")
    assert (storage_dir / filename).exists()

    # Delete
    response = await api_client.delete("/api/auth/profile/avatar")
    assert response.status_code == 204

    # File should be gone
    assert not (storage_dir / filename).exists()


async def test_delete_avatar_none(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """204 no-op when user has no avatar."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.delete("/api/auth/profile/avatar")
    assert response.status_code == 204
    assert (await async_session.get(User, user.id)).avatar is None


# --- Identity: POST /identity ---


async def test_request_identity_otp_email(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """POST /identity sends OTP and returns sent_to."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (True, "email")
        response = await api_client.post(
            "/api/auth/profile/identity",
            json={"identifier": "new@example.com"},
        )

    assert response.status_code == 200
    assert response.json()["sent_to"] == "email"


async def test_request_identity_otp_already_owned(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when the identifier is already owned by the user."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity",
        json={"identifier": "alice@example.com"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Identity already owned"


# --- Identity: POST /identity/verify ---


async def test_verify_identity_add_phone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Verify OTP adds a phone to an email-only user."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="+33612345678",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "+33612345678", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["phone"] == "+33612345678"
    assert data["email"] == "alice@example.com"


async def test_verify_identity_add_email(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Verify OTP adds an email to a phone-only user."""
    user = UserFactory(email=None, phone="+33612345678", name="Alice")
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="alice@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "alice@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "alice@example.com"
    assert data["phone"] == "+33612345678"


async def test_verify_identity_change_email(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Verify OTP replaces an existing email."""
    user = UserFactory(email="old@example.com", phone="+33612345678")
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="new@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "new@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "new@example.com"


async def test_verify_identity_invalid_code(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when the OTP code is invalid."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "new@example.com", "code": "999999"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid or expired code"


async def test_the_debug_code_adds_an_address(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """In development, 000000 adds an address as it signs in: no code is
    stored, so none is consumed."""
    user = UserFactory(email=None, phone="+33612345678")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    with patch("fanfaron.services.otp.settings", debug=True):
        response = await api_client.post(
            "/api/auth/profile/identity/verify",
            json={"identifier": "new@example.com", "code": "000000"},
        )

    assert response.status_code == 200, response.text
    assert response.json()["email"] == "new@example.com"


async def test_verify_identity_too_many_attempts(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """429 once the code has been guessed at too many times."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="new@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    await fake_redis.set(
        "otp:verify:new@example.com", settings.otp_verify_max_attempts, ex=300
    )

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "new@example.com", "code": "123456"},
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "Too many attempts"
    assert int(response.headers["retry-after"]) > 0

    await async_session.refresh(user, attribute_names=["email"])
    assert user.email == "alice@example.com"


async def test_identity_guesses_burn_the_login_attempts(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """One budget of guesses per identifier, whichever route burns it.

    The two codes are distinct, but they reach the same person: counting them
    apart would double what an attacker is allowed to throw at them.
    """
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    # A code has to be in flight for a wrong guess to spend anyone's budget.
    otp = OTPCodeFactory(
        identifier="victim@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    for _ in range(settings.otp_verify_max_attempts):
        response = await api_client.post(
            "/api/auth/profile/identity/verify",
            json={"identifier": "victim@example.com", "code": "999999"},
        )
        assert response.status_code == 400

    response = await api_client.post(
        "/api/auth/login/verify",
        json={"identifier": "victim@example.com", "code": "999999"},
    )

    assert response.status_code == 429
    assert response.json()["detail"] == "Too many attempts"


async def test_verify_identity_clears_the_attempt_counter(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A right code clears the failures, so near misses never lock the owner out."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="new@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)
    await fake_redis.set(
        "otp:verify:new@example.com", settings.otp_verify_max_attempts - 1, ex=300
    )

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "new@example.com", "code": "123456"},
    )

    assert response.status_code == 200
    assert await fake_redis.get("otp:verify:new@example.com") is None


async def test_a_login_code_does_not_open_an_identity_change(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The login route mails a code to whoever asks, no session required.

    Were the two flows to honour each other's codes, that unauthenticated
    route would hand out the one credential an identity takeover needs.
    """
    user = UserFactory(email="alice@example.com", phone=None)
    victim = UserFactory(email="victim@example.com", phone=None)
    async_session.add_all([user, victim])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="victim@example.com",
        code="123456",
        purpose=OTPPurpose.LOGIN,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "victim@example.com", "code": "123456"},
    )

    assert response.status_code == 400
    await async_session.refresh(victim, attribute_names=["email"])
    assert victim.email == "victim@example.com"


async def test_an_identity_code_does_not_open_a_session(
    api_client: AsyncClient, async_session: AsyncSession
):
    """And the other way round: a code minted to move an address is no login."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="alice@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    response = await api_client.post(
        "/api/auth/login/verify",
        json={"identifier": "alice@example.com", "code": "123456"},
    )

    assert response.status_code == 400
    assert SESSION_COOKIE not in response.cookies


async def test_verify_identity_merge(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Merge when identity belongs to another user (no conflict)."""
    alice = UserFactory(name="Alice", email="alice@example.com", phone=None)
    bob = UserFactory(name="Bob", email=None, phone="+33600000001")
    fanfare = FanfareFactory(name="Jazz Band")
    async_session.add_all([alice, bob, fanfare])
    await async_session.commit()

    m_bob = MusicianFactory(user_id=bob.id, fanfare_id=fanfare.id)
    async_session.add(m_bob)
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="+33600000001",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "+33600000001", "code": "123456"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["phone"] == "+33600000001"
    assert data["email"] == "alice@example.com"

    # Bob should be deleted
    result = await async_session.execute(select(User).where(User.id == bob.id))
    assert result.scalar_one_or_none() is None

    # Alice should have Bob's musician
    result = await async_session.execute(
        select(Musician).where(Musician.user_id == alice.id)
    )
    musicians = result.scalars().all()
    fanfare_ids = {m.fanfare_id for m in musicians}
    assert fanfare.id in fanfare_ids


async def test_verify_identity_merge_conflict_409(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """409 when merge would lose the other user's second identity."""
    alice = UserFactory(name="Alice", email="alice@example.com", phone=None)
    bob = UserFactory(name="Bob", email="bob@example.com", phone="+33600000001")
    async_session.add_all([alice, bob])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="+33600000001",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "+33600000001", "code": "123456"},
    )

    assert response.status_code == 409
    data = response.json()
    assert data["detail"] == "merge_conflict"
    assert data["lost_identity"]["type"] == "email"
    assert data["lost_identity"]["value"] == "bob@example.com"

    # Bob should still exist (OTP not consumed)
    result = await async_session.execute(select(User).where(User.id == bob.id))
    assert result.scalar_one_or_none() is not None


async def test_verify_identity_refuses_to_absorb_a_suspended_account(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Adding the identity of a suspended account merges nothing: the account
    stays suspended, and the app is told why."""
    alice = UserFactory(email="alice@example.com", phone=None)
    bob = UserFactory(
        email="bob@example.com", phone=None, suspended_at=datetime.now(UTC)
    )
    async_session.add_all([alice, bob])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="bob@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "bob@example.com", "code": "123456"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "account_suspended"
    await async_session.refresh(bob)
    assert bob.suspended_at is not None


async def test_verify_identity_merge_force(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """force=true proceeds with merge despite identity loss."""
    alice = UserFactory(name="Alice", email="alice@example.com", phone=None)
    bob = UserFactory(name="Bob", email="bob@example.com", phone="+33600000001")
    async_session.add_all([alice, bob])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="+33600000001",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={
            "identifier": "+33600000001",
            "code": "123456",
            "force": True,
        },
    )

    assert response.status_code == 200
    data = response.json()
    assert data["phone"] == "+33600000001"

    # Bob should be deleted
    result = await async_session.execute(select(User).where(User.id == bob.id))
    assert result.scalar_one_or_none() is None


# --- Identity: DELETE /identity ---


async def test_delete_identity_email(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Remove email when phone is present."""
    user = UserFactory(email="alice@example.com", phone="+33612345678")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.request(
        "DELETE",
        "/api/auth/profile/identity",
        json={"type": "email"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] is None
    assert data["phone"] == "+33612345678"


async def test_delete_identity_phone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Remove phone when email is present."""
    user = UserFactory(email="alice@example.com", phone="+33612345678")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.request(
        "DELETE",
        "/api/auth/profile/identity",
        json={"type": "phone"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["phone"] is None
    assert data["email"] == "alice@example.com"


async def test_delete_identity_last_identity(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when trying to remove the last identity."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.request(
        "DELETE",
        "/api/auth/profile/identity",
        json={"type": "email"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot remove last identity"


async def test_delete_identity_last_phone(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when trying to remove phone as last identity."""
    user = UserFactory(email=None, phone="+33612345678")
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.request(
        "DELETE",
        "/api/auth/profile/identity",
        json={"type": "phone"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot remove last identity"


async def test_request_identity_otp_send_failure(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """500 when OTP sending fails."""
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    with patch("fanfaron.routers.auth.send_otp", new_callable=AsyncMock) as mock_send:
        mock_send.return_value = (False, "email")
        response = await api_client.post(
            "/api/auth/profile/identity",
            json={"identifier": "new@example.com"},
        )

    assert response.status_code == 500
    assert response.json()["detail"] == "Failed to send OTP"


async def test_request_identity_otp_sms_disabled(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """The SMS kill-switch also blocks adding a phone identity."""
    monkeypatch.setattr(settings, "sms_enabled", False)
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity",
        json={"identifier": "+33612345678"},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "SMS temporarily unavailable"


async def test_request_identity_otp_region_blocked(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """A phone outside the allowed regions can't be added as an identity."""
    monkeypatch.setattr(settings, "sms_allowed_regions", ["BE"])
    user = UserFactory(email="alice@example.com", phone=None)
    async_session.add(user)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.post(
        "/api/auth/profile/identity",
        json={"identifier": "+33612345678"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "This phone number is not supported"


async def test_verify_identity_merge_conflict_phone_lost(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """409 when taking email from a user who also has a phone."""
    alice = UserFactory(name="Alice", email=None, phone="+33600000001")
    bob = UserFactory(name="Bob", email="bob@example.com", phone="+33600000002")
    async_session.add_all([alice, bob])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="bob@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "bob@example.com", "code": "123456"},
    )

    assert response.status_code == 409
    data = response.json()
    assert data["detail"] == "merge_conflict"
    assert data["lost_identity"]["type"] == "phone"
    assert data["lost_identity"]["value"] == "+33600000002"


async def test_verify_identity_merge_email_force(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Force merge via email path."""
    alice = UserFactory(name="Alice", email=None, phone="+33600000001")
    bob = UserFactory(name="Bob", email="bob@example.com", phone="+33600000002")
    async_session.add_all([alice, bob])
    await async_session.commit()

    otp = OTPCodeFactory(
        identifier="bob@example.com",
        code="123456",
        purpose=OTPPurpose.IDENTITY,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add(otp)
    await async_session.commit()

    await _auth_client(api_client, fake_redis, alice.id)

    response = await api_client.post(
        "/api/auth/profile/identity/verify",
        json={"identifier": "bob@example.com", "code": "123456", "force": True},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["email"] == "bob@example.com"

    # Bob should be deleted
    result = await async_session.execute(select(User).where(User.id == bob.id))
    assert result.scalar_one_or_none() is None


# --- Account closure ---


async def _sole_board(async_session, name="Solo Band"):
    """Create a user who is the only board member of a fresh band."""
    user = UserFactory()
    fanfare = FanfareFactory(name=name)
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
    return user, fanfare


# --- Data export ---


async def test_export_downloads_a_named_json_file(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The export arrives as an attachment the browser saves under a dated name."""
    user = UserFactory(name="Exporting User")
    async_session.add(user)
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.get("/api/auth/profile/export")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    disposition = response.headers["content-disposition"]
    assert disposition.startswith('attachment; filename="fanfaron-export-')
    assert disposition.endswith('.json"')
    assert response.json()["account"]["name"] == "Exporting User"


async def test_export_not_authenticated(api_client: AsyncClient):
    """401 when not authenticated."""
    response = await api_client.get("/api/auth/profile/export")
    assert response.status_code == 401


async def test_export_is_capped_per_day(
    api_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Past the daily cap the endpoint refuses with a retry delay."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    with patch.object(settings, "export_max_per_day", 1):
        assert (await api_client.get("/api/auth/profile/export")).status_code == 200
        response = await api_client.get("/api/auth/profile/export")

    assert response.status_code == 429
    assert int(response.headers["retry-after"]) > 0


async def test_deletion_blockers_sole_board(api_client, async_session, fake_redis):
    """A sole board member's band blocks closure."""
    user, _ = await _sole_board(async_session, name="Solo Band")
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.get("/api/auth/profile/deletion-blockers")

    assert response.status_code == 200
    assert response.json() == {"bands": ["Solo Band"]}


async def test_deletion_blockers_with_co_board(api_client, async_session, fake_redis):
    """A band with a second board member does not block closure."""
    user = UserFactory()
    other = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, other, fanfare])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(
                role=MusicianRole.BOARD,
                user_id=user.id,
                fanfare_id=fanfare.id,
            ),
            MusicianFactory(
                role=MusicianRole.BOARD,
                user_id=other.id,
                fanfare_id=fanfare.id,
            ),
        ]
    )
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.get("/api/auth/profile/deletion-blockers")

    assert response.status_code == 200
    assert response.json() == {"bands": []}


async def test_deletion_blockers_plain_member(api_client, async_session, fake_redis):
    """A non-board membership never blocks closure."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.get("/api/auth/profile/deletion-blockers")

    assert response.status_code == 200
    assert response.json() == {"bands": []}


async def test_close_account_blocked_for_sole_board(
    api_client, async_session, fake_redis
):
    """Closing is refused while the user is a band's only board member."""
    user, _ = await _sole_board(async_session, name="Solo Band")
    await _auth_client(api_client, fake_redis, user.id)

    response = await api_client.delete("/api/auth/profile")

    assert response.status_code == 409
    assert "Solo Band" in response.json()["detail"]
    assert response.json()["code"] == "board_handover_required"
    assert response.json()["params"] == {"bands": "Solo Band"}
    refreshed = (
        await async_session.execute(select(User).where(User.id == user.id))
    ).scalar_one()
    assert refreshed.name != "Deleted user"
    assert refreshed.email is not None


async def test_close_account_success(
    api_client, async_session, fake_redis, storage_dir
):
    """Closing anonymizes the user, severs memberships, purges data and logs out."""
    user = UserFactory(
        name="To Delete",
        email="del@example.com",
        phone="+33611111111",
        garment_cut=GarmentCut.FITTED,
        garment_size=GarmentSize.L,
        diet=Diet.VEGAN,
    )
    other = UserFactory()
    fanfare_a = FanfareFactory()
    fanfare_b = FanfareFactory()
    async_session.add_all([user, other, fanfare_a, fanfare_b])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare_a.id,
    )
    co_board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=other.id,
        fanfare_id=fanfare_a.id,
    )
    left_already = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare_b.id,
        left_at=datetime.now(UTC) - timedelta(days=1),
    )
    push = PushSubscriptionFactory(user_id=user.id)
    otp = OTPCodeFactory(
        identifier="del@example.com",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    invite = InvitationLink(
        fanfare_id=fanfare_a.id,
        token="tok-close",
        created_by=user.id,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    app_version = ClientVersion(user_id=user.id, platform="web", build="1795123281441")
    async_session.add_all(
        [board, co_board, left_already, push, otp, invite, app_version]
    )
    await async_session.commit()

    session_id = await create_session(fake_redis, user.id)
    api_client.cookies.set(SESSION_COOKIE, session_id)

    # Give the user an avatar on disk so closure removes the file too.
    up = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.jpg", BytesIO(files.JPEG), "image/jpeg")},
    )
    assert up.status_code == 200
    avatar_name = up.json()["avatar"].replace("/uploads/", "")
    assert (storage_dir / avatar_name).exists()

    response = await api_client.delete("/api/auth/profile")

    assert response.status_code == 204
    assert await get_session_user_id(fake_redis, session_id) is None

    refreshed = (
        await async_session.execute(select(User).where(User.id == user.id))
    ).scalar_one()
    assert refreshed.name == "Deleted user"
    assert refreshed.email is None
    assert refreshed.phone is None
    assert refreshed.avatar is None
    # The garment size and the diet are personal data like the rest: a closed
    # account must not leave the board an order form with a body on it.
    assert refreshed.garment_cut is None
    assert refreshed.garment_size is None
    assert refreshed.diet is None
    assert not (storage_dir / avatar_name).exists()

    board_ref = (
        await async_session.execute(select(Musician).where(Musician.id == board.id))
    ).scalar_one()
    assert board_ref.left_at is not None
    assert board_ref.is_board is False

    pushes = (
        (
            await async_session.execute(
                select(PushSubscription).where(PushSubscription.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert pushes == []
    apps = (
        (
            await async_session.execute(
                select(ClientVersion).where(ClientVersion.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert apps == []
    invites = (
        (
            await async_session.execute(
                select(InvitationLink).where(InvitationLink.created_by == user.id)
            )
        )
        .scalars()
        .all()
    )
    assert invites == []
    otps = (
        (
            await async_session.execute(
                select(OTPCode).where(OTPCode.identifier == "del@example.com")
            )
        )
        .scalars()
        .all()
    )
    assert otps == []


async def test_close_account_service_bare_user(async_session, fake_redis):
    """The service handles a user with no email, phone or avatar."""
    user = UserFactory(name="Bare", email=None, phone=None, avatar=None)
    async_session.add(user)
    await async_session.commit()

    await close_account(async_session, fake_redis, user)

    assert user.name == "Deleted user"
    assert user.email is None
    assert user.phone is None


@pytest.mark.parametrize("change", ["replace", "delete"])
async def test_a_failed_commit_keeps_the_avatar(
    api_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    failing_commit,
    change: str,
):
    """The avatar shown stays when its change is not saved."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    await _auth_client(api_client, fake_redis, user.id)
    response = await api_client.post(
        "/api/auth/profile/avatar",
        files={"file": ("avatar.jpg", BytesIO(files.JPEG), "image/jpeg")},
    )
    avatar = response.json()["avatar"].removeprefix("/uploads/")
    failing_commit()

    with pytest.raises(RuntimeError):
        if change == "replace":
            await api_client.post(
                "/api/auth/profile/avatar",
                files={"file": ("other.jpg", BytesIO(files.JPEG), "image/jpeg")},
            )
        else:
            await api_client.delete("/api/auth/profile/avatar")

    assert (storage_dir / avatar).exists()
