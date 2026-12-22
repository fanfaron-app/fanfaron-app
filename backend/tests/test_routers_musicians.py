from datetime import UTC, date, datetime, timedelta
from unittest.mock import ANY, AsyncMock, patch
from uuid import uuid4, uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    Attendance,
    Diet,
    GarmentCut,
    GarmentSize,
    HeldTopic,
    Invitation,
    InvitationKind,
    InvitationOutcome,
    Musician,
    MusicianRole,
    PendingNotification,
    Rhythm,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.invitations import send_invitation
from fanfaron.services.session import SESSION_COOKIE, create_session
from fanfaron.services.visibility import display_name
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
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


async def _auth_client(client: AsyncClient, redis, user_id) -> AsyncClient:
    """Set a valid session cookie on the client."""
    session_id = await create_session(redis, user_id)
    client.cookies.set(SESSION_COOKIE, session_id)
    return client


# --- List musicians ---


@pytest.mark.asyncio
async def test_list_musicians_as_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Regular member sees only active, non-pending musicians."""
    user = UserFactory(name="Member")
    board_user = UserFactory(name="Board")
    pending_user = UserFactory(name="Pending")
    fanfare = FanfareFactory()
    async_session.add_all([user, board_user, pending_user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    pending = InvitationFactory(user_id=pending_user.id, fanfare_id=fanfare.id)
    async_session.add_all([member, board, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2
    names = {m["user_name"] for m in data}
    assert "Pending" not in names


@pytest.mark.asyncio
async def test_list_musicians_as_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board sees all musicians including pending."""
    board_user = UserFactory(name="Board")
    pending_user = UserFactory(name="Pending")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, pending_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    pending = InvitationFactory(user_id=pending_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 2


@pytest.mark.asyncio
async def test_list_musicians_includes_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The musician list shows each musician's main instrument."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["primary_instrument"]["kind"] == "TRUMPET"


# --- Invite ---


@pytest.mark.asyncio
async def test_invite_new_user_by_email(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board invites someone who has no account, by email."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)

    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "newperson@example.com"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["user_name"] == "newperson@example.com"
    assert data["email"] is None
    assert data["is_pending"] is True
    assert data["is_board"] is False
    assert data["sent_by"] == "email"
    mock_email.assert_called_once()


@pytest.mark.asyncio
async def test_invite_new_user_by_phone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board invites someone who has no account, by phone."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)

    with patch(
        "fanfaron.services.invitations.send_sms", new_callable=AsyncMock
    ) as mock_sms:
        mock_sms.return_value = True
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "+33612345678"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["user_name"] == "+33612345678"
    assert data["phone"] is None
    assert data["is_pending"] is True
    assert data["sent_by"] == "sms"
    mock_sms.assert_called_once()


@pytest.mark.asyncio
async def test_invite_refuses_a_landline(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A landline cannot get the sign-in SMS, so no account is made for it.

    Without a notification, nothing used to reach the number, so the account
    was created all the same.
    """
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "+33953524493", "notify": False, "name": "Tati"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "phone_not_mobile"
    users = await async_session.execute(
        select(User).where(User.phone == "+33953524493")
    )
    assert users.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_invite_refuses_a_phone_from_a_blocked_region(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """A number from a region SMS do not reach is refused, as at sign-in."""
    monkeypatch.setattr(settings, "sms_allowed_regions", ["BE"])
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "+33612345678", "notify": False, "name": "Ann"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "phone_not_supported"
    users = await async_session.execute(
        select(User).where(User.phone == "+33612345678")
    )
    assert users.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_invite_a_landline_with_an_address_by_mail(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An account with a landline and an address can sign in by mail.

    So its phone number is still accepted, and the invitation goes by mail.
    """
    fanfare = await _board_client(test_client, async_session, fake_redis)
    async_session.add(UserFactory(phone="+33953524493", email="tati@example.com"))
    await async_session.commit()

    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "+33953524493"},
        )

    assert response.status_code == 200
    assert response.json()["sent_by"] == "email"
    mock_email.assert_called_once()


@pytest.mark.asyncio
async def test_invite_existing_user(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board invites someone who already has an account."""
    board_user = UserFactory()
    existing_user = UserFactory(email="already@example.com", name="Already Here")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, existing_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)

    with patch("fanfaron.services.invitations.send_email", new_callable=AsyncMock):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "already@example.com"},
        )

    assert response.status_code == 200
    data = response.json()
    # Not "Already Here": an account exists, and the answer must not say so.
    assert data["user_name"] == "already@example.com"
    assert data["is_pending"] is True
    invitation = (
        await async_session.execute(
            select(Invitation).where(Invitation.user_id == existing_user.id)
        )
    ).scalar_one()
    assert data["id"] == str(invitation.id)
    assert invitation.invited_by_id == board_user.id
    assert invitation.identifier == "already@example.com"

    # Inviting them again is refused while the invitation waits.
    again = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "already@example.com"},
    )
    assert again.status_code == 400
    assert again.json()["code"] == "already_member"


async def _board_client(test_client, async_session, fake_redis):
    """Authenticate as the board member of a fresh fanfare, and return it."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    return fanfare


@pytest.mark.asyncio
async def test_invite_never_answers_with_the_account_it_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Inviting an address used to hand back the owner's name and mobile number.

    The invite form is reachable by anyone who creates a band, so that made it a
    lookup service turning an e-mail into a phone number the opt-in flag exists
    to protect.
    """
    victim = UserFactory(
        name="Victim Name", email="victim@example.com", phone="+33698765432"
    )
    async_session.add(victim)
    await async_session.commit()
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch("fanfaron.services.invitations.send_email", new_callable=AsyncMock):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "victim@example.com"},
        )

    assert response.status_code == 200
    body = response.text
    assert "Victim Name" not in body
    assert "+33698765432" not in body

    # And the list the board reads right after says no more than the answer did:
    # scrubbing one of the two would have closed nothing.
    listed = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")
    pending = [m for m in listed.json() if m["is_pending"]]
    assert pending[0]["user_name"] == "victim@example.com"
    assert pending[0]["phone"] is None
    assert "Victim Name" not in listed.text


@pytest.mark.asyncio
async def test_invite_answers_the_same_for_a_stranger(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The control the previous test needs: an unknown address reads identically."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch("fanfaron.services.invitations.send_email", new_callable=AsyncMock):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "nobody@example.com"},
        )

    data = response.json()
    assert data["user_name"] == "nobody@example.com"
    assert data["email"] is None
    assert data["avatar"] is None


@pytest.mark.asyncio
async def test_invite_normalizes_the_identifier(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A number typed as 06… has to reach the account holding its E.164 form."""
    existing = UserFactory(email=None, phone="+33612345678")
    async_session.add(existing)
    await async_session.commit()
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch(
        "fanfaron.services.invitations.send_sms", new_callable=AsyncMock
    ) as mock_sms:
        mock_sms.return_value = True
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "06 12 34 56 78"},
        )

    assert response.status_code == 200
    assert response.json()["user_name"] == "+33612345678"
    assert mock_sms.call_args[0][0] == "+33612345678"

    # No duplicate account: the invitation landed on the one already there.
    users = (await async_session.execute(select(User))).scalars().all()
    assert [u.phone for u in users if u.phone] == ["+33612345678"]


@pytest.mark.asyncio
async def test_invite_rejects_an_identifier_that_is_neither(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An invitation to something that is neither an e-mail nor a phone number is
    refused."""
    fanfare = await _board_client(test_client, async_session, fake_redis)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "not a contact"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invite_stops_at_the_band_quota(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Nothing bounded the mail and SMS a board member could pump out."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        for i in range(settings.invite_max_per_hour_fanfare):
            sent = await test_client.post(
                f"/api/fanfare/{fanfare.slug}/musicians/invite",
                json={"identifier": f"person{i}@example.com"},
            )
            assert sent.status_code == 200

        blocked = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "one-too-many@example.com"},
        )

    assert blocked.status_code == 429
    assert int(blocked.headers["retry-after"]) > 0
    assert mock_email.await_count == settings.invite_max_per_hour_fanfare


@pytest.mark.asyncio
async def test_invite_stops_re_notifying_the_same_person(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cancelling deletes the invitation, so re-inviting was an unbounded loop."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        for _ in range(settings.invite_max_per_day_identifier):
            created = await test_client.post(
                f"/api/fanfare/{fanfare.slug}/musicians/invite",
                json={"identifier": "target@example.com"},
            )
            assert created.status_code == 200
            cancelled = await test_client.delete(
                f"/api/fanfare/{fanfare.slug}/invitations/{created.json()['id']}"
            )
            assert cancelled.status_code == 200

        blocked = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "target@example.com"},
        )

    assert blocked.status_code == 429
    assert mock_email.await_count == settings.invite_max_per_day_identifier


@pytest.mark.asyncio
async def test_invite_refuses_when_no_channel_can_be_reached(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """A refused channel leaves no invitation nobody was ever told about."""
    monkeypatch.setattr(settings, "sms_enabled", False)
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "+33612345678"},
    )

    assert response.status_code == 400
    listed = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")
    assert [m for m in listed.json() if m["is_pending"]] == []


@pytest.mark.asyncio
async def test_invite_by_mail_never_sends_an_sms(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The channel follows the identifier: preferring the phone reached numbers
    for mail invitations, and did it where the SMS kill-switch is off."""
    known = UserFactory(email="both@example.com", phone="+33612345678")
    async_session.add(known)
    await async_session.commit()
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with (
        patch("fanfaron.services.invitations.send_sms", new_callable=AsyncMock) as sms,
        patch(
            "fanfaron.services.invitations.send_email", new_callable=AsyncMock
        ) as mail,
    ):
        mail.return_value = True
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "both@example.com"},
        )

    sms.assert_not_awaited()
    mail.assert_awaited_once()


@pytest.mark.asyncio
async def test_invite_without_notifying_adds_a_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A new account joins the band at once, under the given name, and nobody
    is told."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with (
        patch("fanfaron.services.invitations.send_sms", new_callable=AsyncMock) as sms,
        patch(
            "fanfaron.services.invitations.send_email", new_callable=AsyncMock
        ) as mail,
    ):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "0612345678", "notify": False, "name": " Bob "},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["user_name"] == "Bob"
    assert data["is_pending"] is False
    assert data["sent_by"] is None
    sms.assert_not_awaited()
    mail.assert_not_awaited()
    account = (
        await async_session.execute(select(User).where(User.phone == "+33612345678"))
    ).scalar_one()
    assert account.name == "Bob"


@pytest.mark.asyncio
async def test_invite_without_notifying_keeps_the_quota(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The answer tells a new account from an existing one, so the quota bounds
    how many identifiers a board can test, even when nobody is told."""
    fanfare = await _board_client(test_client, async_session, fake_redis)
    await fake_redis.set(
        f"invite:f:h:{fanfare.id}", settings.invite_max_per_hour_fanfare
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "quiet@example.com", "notify": False, "name": "Quiet"},
    )

    assert response.status_code == 429


@pytest.mark.asyncio
async def test_invite_without_notifying_spares_the_invitee_quota(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The per-invitee quota bounds how often a person is told. A silent
    invitation tells nobody, so it must not use up their real invitations."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "quiet@example.com", "notify": False, "name": "Quiet"},
    )

    assert response.status_code == 200
    assert await fake_redis.get("invite:t:d:quiet@example.com") is None
    assert await fake_redis.get(f"invite:f:d:{fanfare.id}") == b"1"


@pytest.mark.asyncio
async def test_a_notified_invitee_names_themselves(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A name sent with a real invitation is ignored: the invitee still goes
    through the name screen."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch("fanfaron.services.invitations.send_email", new_callable=AsyncMock):
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "told@example.com", "name": "Chosen"},
        )

    account = (
        await async_session.execute(
            select(User).where(User.email == "told@example.com")
        )
    ).scalar_one()
    assert account.name == ""


@pytest.mark.asyncio
async def test_a_bulk_inviter_skips_the_band_quota(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Someone who brings whole bands in is not held by the band quota."""
    operator = UserFactory(can_bulk_invite=True)
    fanfare = FanfareFactory()
    async_session.add_all([operator, fanfare])
    await async_session.commit()
    async_session.add(
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=operator.id,
            fanfare_id=fanfare.id,
        )
    )
    await async_session.commit()
    await _auth_client(test_client, fake_redis, operator.id)
    await fake_redis.set(
        f"invite:f:h:{fanfare.id}", settings.invite_max_per_hour_fanfare
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "quiet@example.com", "notify": False, "name": "Quiet"},
    )

    assert response.status_code == 200
    assert await fake_redis.get(f"invite:f:d:{fanfare.id}") is None


@pytest.mark.asyncio
async def test_invite_without_notifying_leaves_an_existing_account_to_accept(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board cannot pull an existing account into its band: it stays an
    invitation, and the account keeps its own name."""
    known = UserFactory(phone="+33612345678", name="Already Here")
    async_session.add(known)
    await async_session.commit()
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "+33612345678", "notify": False, "name": "Bob"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["is_pending"] is True
    assert data["user_name"] == "+33612345678"
    await async_session.refresh(known)
    assert known.name == "Already Here"


@pytest.mark.asyncio
async def test_invite_without_notifying_needs_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A silent invitation without a name would show a nameless member."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "+33612345678", "notify": False, "name": "  "},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_invite_speaks_the_inviter_language(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The invitee's language is not known yet, so the inviter's is used."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with (
        patch("fanfaron.services.invitations.send_sms", new_callable=AsyncMock) as sms,
        patch(
            "fanfaron.services.invitations.send_email", new_callable=AsyncMock
        ) as mail,
    ):
        sms.return_value = True
        mail.return_value = True
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "+33612345678"},
            headers={"Accept-Language": "fr-FR,fr;q=0.9"},
        )
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "new@example.com"},
            headers={"Accept-Language": "fr"},
        )

    assert sms.call_args[0][1].startswith("Invitation à rejoindre")
    subject, body = mail.call_args[0][1:3]
    assert subject.startswith("Invitation à rejoindre")
    assert body.startswith("Bonjour")


@pytest.mark.asyncio
async def test_invite_already_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot invite someone who is already a member."""
    board_user = UserFactory()
    existing_user = UserFactory(email="member@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, existing_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    existing_musician = MusicianFactory(user_id=existing_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, existing_musician])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "member@example.com"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Already a musician of this fanfare"


@pytest.mark.asyncio
async def test_invite_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot invite."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={"identifier": "someone@example.com"},
    )

    assert response.status_code == 403


# --- Accept invitation ---


@pytest.mark.asyncio
async def test_accept_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician accepts pending invitation."""
    invited_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([invited_user, fanfare])
    await async_session.commit()

    musician = InvitationFactory(user_id=invited_user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, invited_user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 200
    data = response.json()
    assert data["is_pending"] is False
    assert data["role"] == "MEMBER"


@pytest.mark.asyncio
async def test_accept_invitation_refused_without_a_name(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Accepting is the third door into a band. An invitee whose account was
    created by the invitation itself has no name until they set one."""
    invited_user = UserFactory(name="")
    fanfare = FanfareFactory()
    async_session.add_all([invited_user, fanfare])
    await async_session.commit()

    musician = InvitationFactory(user_id=invited_user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, invited_user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 403
    await async_session.refresh(musician)
    assert musician.is_pending is True


@pytest.mark.asyncio
async def test_accept_no_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """404 when no pending invitation exists."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 404
    assert response.json()["detail"] == "No pending invitation found"


@pytest.mark.asyncio
async def test_accept_fanfare_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Accepting an invitation to a band that does not exist answers 404."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post("/api/fanfare/nonexistent/invitations/accept")

    assert response.status_code == 404
    assert response.json()["detail"] == "Fanfare not found"


# --- Decline invitation ---


@pytest.mark.asyncio
async def test_decline_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician declines invitation, musician record is deleted."""
    invited_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([invited_user, fanfare])
    await async_session.commit()

    musician = InvitationFactory(user_id=invited_user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, invited_user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/decline"
    )

    assert response.status_code == 200
    assert response.json()["success"] is True

    # Verify musician was deleted
    from sqlmodel import select

    from fanfaron.models import Musician

    result = await async_session.execute(
        select(Musician).where(Musician.id == musician.id)
    )
    assert result.scalar_one_or_none() is None


@pytest.mark.asyncio
async def test_decline_no_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """404 when no pending invitation to decline."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/decline"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_decline_fanfare_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Declining an invitation to a band that does not exist answers 404."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post("/api/fanfare/nonexistent/invitations/decline")

    assert response.status_code == 404
    assert response.json()["detail"] == "Fanfare not found"


# --- Cancel invitation (board) ---


@pytest.mark.asyncio
async def test_cancel_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board withdraws a pending invitation: it stays, answered, without the
    address it went to."""
    board_user = UserFactory()
    invited_user = UserFactory(email="cancel-me@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, invited_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    pending = InvitationFactory(
        user_id=invited_user.id,
        fanfare_id=fanfare.id,
        identifier="cancel-me@example.com",
    )
    async_session.add_all([board, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{pending.id}"
    )

    assert response.status_code == 200
    assert response.json()["success"] is True

    await async_session.refresh(pending)
    assert pending.outcome == InvitationOutcome.WITHDRAWN
    assert pending.identifier is None

    again = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{pending.id}"
    )
    assert again.status_code == 400


@pytest.mark.asyncio
async def test_cancel_invitation_by_the_former_member_id(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An app that loaded the list before invitations had a table sends the
    former member's id: it withdraws the invitation that brings them back."""
    board_user = UserFactory()
    former_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, former_user, fanfare])
    await async_session.commit()
    former = MusicianFactory(
        user_id=former_user.id, fanfare_id=fanfare.id, left_at=datetime.now(UTC)
    )
    async_session.add_all(
        [
            MusicianFactory(
                role=MusicianRole.BOARD, user_id=board_user.id, fanfare_id=fanfare.id
            ),
            former,
        ]
    )
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=former_user.id, fanfare_id=fanfare.id, musician_id=former.id
    )
    async_session.add(invitation)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{former.id}"
    )

    assert response.status_code == 200
    await async_session.refresh(invitation)
    assert invitation.outcome == InvitationOutcome.WITHDRAWN


@pytest.mark.asyncio
async def test_cancel_invitation_not_pending(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cannot cancel invitation for an active (non-pending) musician."""
    board_user = UserFactory()
    active_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, active_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    active = MusicianFactory(user_id=active_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, active])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{active.id}"
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Musician is not a pending invitation"


@pytest.mark.asyncio
async def test_cancel_invitation_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """404 when musician does not exist."""

    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{uuid4()}"
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "Musician not found"


@pytest.mark.asyncio
async def test_cancel_invitation_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board member cannot cancel invitations."""
    user = UserFactory()
    invited_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, invited_user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    pending = InvitationFactory(user_id=invited_user.id, fanfare_id=fanfare.id)
    async_session.add_all([member, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{pending.id}"
    )

    assert response.status_code == 403


# --- Update musician ---


@pytest.mark.asyncio
async def test_board_role_invites_the_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Putting a member on the board only invites them, once, for two weeks at most."""
    board_user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, target_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    with patch(
        "fanfaron.routers.musicians.schedule_held", new_callable=AsyncMock
    ) as notify:
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
            json={"role": "BOARD"},
        )
        again = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
            json={"role": "BOARD"},
        )

    # The member stays one until they accept, and is told once.
    assert response.status_code == 200
    body = response.json()
    assert body["is_board"] is False
    assert body["role"] == "MEMBER"
    assert body["board_invitation"]["invited_by_name"] == board_user.name
    assert again.json()["board_invitation"]["id"] == body["board_invitation"]["id"]
    invitation = (await async_session.execute(select(Invitation))).scalar_one()
    notify.assert_awaited_once()
    assert notify.await_args.args == (HeldTopic.BOARD_INVITATION, invitation.id, ANY)
    assert invitation.kind == InvitationKind.BOARD
    assert invitation.role == MusicianRole.BOARD
    assert invitation.musician_id == target.id
    assert invitation.identifier is None
    # A board seat waits two weeks at most.
    assert invitation.expires_at <= datetime.now(UTC) + timedelta(days=15)


@pytest.mark.asyncio
async def test_demote_from_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board member can move another board member back to a plain member."""
    board_user1 = UserFactory()
    board_user2 = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user1, board_user2, fanfare])
    await async_session.commit()

    board1 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user1.id,
        fanfare_id=fanfare.id,
    )
    board2 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user2.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([board1, board2])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user1.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{board2.id}",
        json={"role": "MEMBER"},
    )

    assert response.status_code == 200
    assert response.json()["is_board"] is False


@pytest.mark.asyncio
async def test_demote_last_board_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The last board member cannot step down to a plain member."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{board.id}",
        json={"role": "MEMBER"},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot remove the last board member"


@pytest.mark.asyncio
async def test_update_status(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can make a member a guest."""
    board_user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, target_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"role": "GUEST"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "GUEST"


@pytest.mark.asyncio
async def test_update_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can change a musician's main instrument."""
    board_user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, target_user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TROMBONE")
    async_session.add(instrument)
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"primary_instrument_id": str(instrument.id)},
    )

    assert response.status_code == 200
    assert response.json()["primary_instrument"]["kind"] == "TROMBONE"


@pytest.mark.asyncio
async def test_update_invalid_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An instrument the band does not have is refused."""

    board_user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, target_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"primary_instrument_id": str(uuid4())},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid instrument"


@pytest.mark.asyncio
async def test_update_not_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member who is not on the board cannot edit another musician."""
    user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, target_user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    target = MusicianFactory(user_id=target_user.id, fanfare_id=fanfare.id)
    async_session.add_all([member, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"role": "GUEST"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_update_musician_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing a musician who does not exist answers 404."""

    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{uuid4()}",
        json={"role": "GUEST"},
    )

    assert response.status_code == 404


# --- Auth required ---


@pytest.mark.asyncio
async def test_clear_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting primary_instrument_id to null clears the instrument."""
    board_user = UserFactory()
    target_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, target_user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    target = MusicianFactory(
        user_id=target_user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    async_session.add_all([board, target])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}",
        json={"primary_instrument_id": None},
    )

    assert response.status_code == 200
    assert response.json()["primary_instrument"] is None


# --- Update own instrument (/musicians/me) ---


@pytest.mark.asyncio
async def test_update_own_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Member updates their own instrument via PATCH /musicians/me."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"primary_instrument_id": str(instrument.id)},
    )

    assert response.status_code == 200
    assert response.json()["primary_instrument"]["kind"] == "TRUMPET"


@pytest.mark.asyncio
async def test_update_own_instrument_invalid(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """400 when instrument doesn't belong to the fanfare."""

    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"primary_instrument_id": str(uuid4())},
    )

    assert response.status_code == 400
    assert response.json()["detail"] == "Invalid instrument"


@pytest.mark.asyncio
async def test_update_own_instrument_clear(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Setting primary_instrument_id to null clears the instrument."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(instrument)
    await async_session.commit()

    member = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"primary_instrument_id": None},
    )

    assert response.status_code == 200
    assert response.json()["primary_instrument"] is None


@pytest.mark.asyncio
async def test_update_own_instrument_empty_body(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Empty body is a no-op, returns current musician."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={},
    )

    assert response.status_code == 200
    assert response.json()["id"] == str(member.id)


@pytest.mark.asyncio
async def test_update_own_instrument_not_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """403 when user is not a member of the fanfare."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"primary_instrument_id": None},
    )

    assert response.status_code == 403


# --- Garment and diet visibility ---


async def _band_with_a_sized_member(session, *, viewer_role=MusicianRole.MEMBER):
    """A band with a viewer and one member who filled in their size and diet."""
    viewer_user = UserFactory(name="Viewer")
    other_user = UserFactory(
        name="Other",
        garment_cut=GarmentCut.FITTED,
        garment_size=GarmentSize.L,
        diet=Diet.VEGAN,
    )
    fanfare = FanfareFactory()
    session.add_all([viewer_user, other_user, fanfare])
    await session.commit()

    viewer = MusicianFactory(
        user_id=viewer_user.id,
        fanfare_id=fanfare.id,
        role=viewer_role,
    )
    other = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    session.add_all([viewer, other])
    await session.commit()
    return fanfare, viewer_user, other


@pytest.mark.asyncio
async def test_list_shows_the_order_form_to_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board places the order, so it reads the sizes and the diets."""
    fanfare, viewer_user, _ = await _band_with_a_sized_member(
        async_session, viewer_role=MusicianRole.BOARD
    )

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    item = next(m for m in response.json() if m["user_name"] == "Other")
    assert item["garment_cut"] == "FITTED"
    assert item["garment_size"] == "L"
    assert item["diet"] == "VEGAN"


@pytest.mark.asyncio
async def test_list_hides_the_order_form_from_a_plain_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Nobody else in the band reads what another member wears or eats."""
    fanfare, viewer_user, _ = await _band_with_a_sized_member(async_session)

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    item = next(m for m in response.json() if m["user_name"] == "Other")
    assert item["garment_cut"] is None
    assert item["garment_size"] is None
    assert item["diet"] is None


@pytest.mark.asyncio
async def test_list_shows_a_member_their_own_answers(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Reading back what you entered never needs the board seat."""
    viewer_user = UserFactory(name="Viewer", garment_size=GarmentSize.XS)
    fanfare = FanfareFactory()
    async_session.add_all([viewer_user, fanfare])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=viewer_user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    item = next(m for m in response.json() if m["user_name"] == "Viewer")
    assert item["garment_size"] == "XS"


@pytest.mark.asyncio
async def test_list_forgets_the_order_form_of_a_member_who_left(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Leaving takes it away from the board too, like the contact details."""
    fanfare, viewer_user, other = await _band_with_a_sized_member(
        async_session, viewer_role=MusicianRole.BOARD
    )
    other.left_at = datetime.now(UTC)
    async_session.add(other)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    item = next(m for m in response.json() if m["has_left"])
    assert item["garment_size"] is None
    assert item["diet"] is None


# --- Contact visibility ---


@pytest.mark.asyncio
async def test_list_hides_contact_from_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A non-board member cannot see contact fields a member chose to hide,
    but still sees their own."""
    viewer_user = UserFactory(name="Viewer")
    other_user = UserFactory(name="Other", phone="+33600000009")
    fanfare = FanfareFactory()
    async_session.add_all([viewer_user, other_user, fanfare])
    await async_session.commit()

    viewer = MusicianFactory(user_id=viewer_user.id, fanfare_id=fanfare.id)
    other = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
        share_email=False,
        share_phone=False,
    )
    async_session.add_all([viewer, other])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    other_item = next(m for m in data if m["user_name"] == "Other")
    assert other_item["email"] is None
    assert other_item["phone"] is None
    me_item = next(m for m in data if m["user_name"] == "Viewer")
    assert me_item["email"] == viewer_user.email


@pytest.mark.asyncio
async def test_list_shows_shared_contact_to_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A non-board member sees contact fields a member chose to share."""
    viewer_user = UserFactory(name="Viewer")
    other_user = UserFactory(name="Other", phone="+33600000009")
    fanfare = FanfareFactory()
    async_session.add_all([viewer_user, other_user, fanfare])
    await async_session.commit()

    viewer = MusicianFactory(user_id=viewer_user.id, fanfare_id=fanfare.id)
    other = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
        share_email=False,
        share_phone=True,
    )
    async_session.add_all([viewer, other])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, viewer_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    other_item = next(m for m in response.json() if m["user_name"] == "Other")
    assert other_item["email"] is None
    assert other_item["phone"] == "+33600000009"


@pytest.mark.asyncio
async def test_list_board_sees_hidden_contact(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board member sees contact fields regardless of the member's flags."""
    board_user = UserFactory(name="Board")
    other_user = UserFactory(name="Other", phone="+33600000009")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, other_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    other = MusicianFactory(
        user_id=other_user.id,
        fanfare_id=fanfare.id,
        share_email=False,
        share_phone=False,
    )
    async_session.add_all([board, other])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    other_item = next(m for m in response.json() if m["user_name"] == "Other")
    assert other_item["email"] == other_user.email
    assert other_item["phone"] == "+33600000009"


@pytest.mark.asyncio
async def test_fanfare_info_exposes_sharing_flags(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The fanfare info endpoint reports the current member's sharing flags:
    email shared by default, phone opt-in, reflecting updates via /musicians/me."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    info = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert info.json()["musician"]["share_email"] is True
    assert info.json()["musician"]["share_phone"] is False

    patched = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"share_email": False, "share_phone": True},
    )
    assert patched.status_code == 200

    info = await test_client.get(f"/api/fanfare/{fanfare.slug}")
    assert info.json()["musician"]["share_email"] is False
    assert info.json()["musician"]["share_phone"] is True


@pytest.mark.asyncio
async def test_send_invitation_falls_back_to_the_account_mail(fake_redis):
    """A refused SMS uses the address on file rather than dropping the invitation."""
    user = UserFactory(phone="+33612345678", email="known@example.com")

    with (
        patch(
            "fanfaron.services.invitations.send_sms", new_callable=AsyncMock
        ) as mock_sms,
        patch(
            "fanfaron.services.invitations.send_email", new_callable=AsyncMock
        ) as mock_email,
    ):
        mock_sms.return_value = False
        mock_email.return_value = True
        sent = await send_invitation(
            "+33612345678",
            user,
            "Test Fanfare",
            fake_redis,
            "fr",
            board=False,
            valid_until=date(2027, 1, 12),
        )

    assert sent == "email"
    assert mock_email.call_args[0][0] == "known@example.com"
    assert mock_email.call_args[0][1] == "Invitation à rejoindre Test Fanfare"
    assert "valable jusqu’au 12 janvier 2027." in mock_email.call_args[0][2]
    html = mock_email.call_args[0][3]
    assert '<html lang="fr">' in html
    assert "rejoindre Test Fanfare" in html
    assert f'href="{settings.app_url}"' in html


@pytest.mark.asyncio
async def test_invitation_mail_escapes_the_band_name(fake_redis):
    """A band name with markup stays text in the HTML version."""
    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mock_email:
        mock_email.return_value = True
        await send_invitation(
            "ann@example.com",
            None,
            "<a href=x>Band</a>",
            fake_redis,
            "en",
            board=False,
            valid_until=date(2027, 1, 12),
        )

    html = mock_email.call_args[0][3]
    assert "&lt;a href=x&gt;Band&lt;/a&gt;" in html
    assert "<a href=x>" not in html


@pytest.mark.asyncio
async def test_send_invitation_reports_an_unreachable_invitee(fake_redis):
    """No account and no SMS: there is nothing left to fall back on."""
    with patch(
        "fanfaron.services.invitations.send_sms", new_callable=AsyncMock
    ) as mock_sms:
        mock_sms.return_value = False
        sent = await send_invitation(
            "+33612345678",
            None,
            "Test Fanfare",
            fake_redis,
            board=False,
            valid_until=date(2027, 1, 12),
        )

    assert sent is None


# --- Avatar ---


@pytest.mark.asyncio
async def test_musician_includes_avatar(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician response includes avatar URL when user has an avatar."""
    user = UserFactory(avatar="avatar-abc123.png")
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["avatar"] == "/uploads/avatar-abc123.png"


@pytest.mark.asyncio
async def test_musician_avatar_null_when_missing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Musician response has null avatar when user has no avatar."""
    user = UserFactory(avatar=None)
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    musician = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(musician)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert data[0]["avatar"] is None


# --- Leave band ---


@pytest.mark.asyncio
async def test_leave_band(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Member leaves band, left_at is set, is_board becomes False."""
    user = UserFactory()
    other_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, other_user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    other = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=other_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([member, other])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    with patch(
        "fanfaron.routers.musicians.send_musician_left", new_callable=AsyncMock
    ) as send:
        response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200
    assert response.json()["success"] is True
    send.assert_awaited_once_with(fanfare.id, display_name(user), user.id)

    from sqlmodel import select

    from fanfaron.models import Musician

    result = await async_session.execute(
        select(Musician).where(Musician.id == member.id)
    )
    updated = result.scalar_one()
    assert updated.left_at is not None
    assert updated.is_board is False


@pytest.mark.asyncio
async def test_leave_band_as_board_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board member leaves when another board member exists."""
    user = UserFactory()
    other_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, other_user, fanfare])
    await async_session.commit()

    board1 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    board2 = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=other_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([board1, board2])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200

    from sqlmodel import select

    from fanfaron.models import Musician

    result = await async_session.execute(
        select(Musician).where(Musician.id == board1.id)
    )
    updated = result.scalar_one()
    assert updated.left_at is not None
    assert updated.is_board is False


@pytest.mark.asyncio
async def test_leave_band_last_board_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Last board member cannot leave."""
    user = UserFactory()
    other_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, other_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=user.id,
        fanfare_id=fanfare.id,
    )
    member = MusicianFactory(user_id=other_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board, member])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot leave as the last board member"


@pytest.mark.asyncio
async def test_leave_band_last_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Last member cannot leave."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 400
    assert response.json()["detail"] == "Cannot leave as the last musician"


@pytest.mark.asyncio
async def test_leave_band_not_authenticated(
    test_client: AsyncClient, async_session: AsyncSession
):
    """Unauthenticated user gets 401."""
    response = await test_client.post("/api/fanfare/test/leave")
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_leave_band_not_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-member gets 403."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_left_musician_info_hidden(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board sees left musician with hidden personal info."""
    from datetime import UTC, datetime

    board_user = UserFactory()
    left_user = UserFactory(
        email="left@example.com", phone="+33600000000", avatar="avatar.png"
    )
    fanfare = FanfareFactory()
    async_session.add_all([board_user, left_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    left = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([board, left])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    left_data = [m for m in data if m["has_left"]]
    assert len(left_data) == 1
    assert left_data[0]["email"] is None
    assert left_data[0]["phone"] is None
    assert left_data[0]["avatar"] is None
    assert left_data[0]["has_left"] is True


@pytest.mark.asyncio
async def test_left_musician_not_visible_to_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Regular member does not see left musicians."""
    from datetime import UTC, datetime

    user = UserFactory()
    left_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, left_user, fanfare])
    await async_session.commit()

    member = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    left = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([member, left])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["id"] == str(member.id)


@pytest.mark.asyncio
async def test_reinvite_left_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Board can reinvite a musician who left. They stay a former member, with
    their past, until they accept."""
    from datetime import UTC, datetime

    board_user = UserFactory()
    left_user = UserFactory(email="left@example.com")
    fanfare = FanfareFactory()
    async_session.add_all([board_user, left_user, fanfare])
    await async_session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    left = MusicianFactory(
        user_id=left_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add_all([board, left])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)

    with patch("fanfaron.services.invitations.send_email", new_callable=AsyncMock):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "left@example.com"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["is_pending"] is True
    assert data["has_left"] is False

    from sqlmodel import select

    from fanfaron.models import Musician

    result = await async_session.execute(select(Musician).where(Musician.id == left.id))
    updated = result.scalar_one()
    assert updated.left_at is not None
    invitation = (
        await async_session.execute(
            select(Invitation).where(Invitation.user_id == left_user.id)
        )
    ).scalar_one()
    assert invitation.musician_id == left.id
    assert data["id"] == str(invitation.id)


@pytest.mark.asyncio
async def test_former_member_gets_their_membership_back(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Accepting brings the old membership back, with its past."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    former = MusicianFactory(
        user_id=user.id, fanfare_id=fanfare.id, left_at=datetime.now(UTC)
    )
    async_session.add(former)
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        musician_id=former.id,
        role=MusicianRole.GUEST,
    )
    async_session.add(invitation)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 200
    assert response.json()["id"] == str(former.id)
    await async_session.refresh(former)
    assert former.left_at is None
    assert former.role == MusicianRole.GUEST
    memberships = await async_session.execute(
        select(Musician).where(Musician.user_id == user.id)
    )
    assert len(memberships.scalars().all()) == 1


@pytest.mark.asyncio
async def test_former_member_who_declines_keeps_their_past(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Declining used to delete the row, and with it everything it held."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    left_at = datetime.now(UTC)
    former = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, left_at=left_at)
    async_session.add(former)
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        musician_id=former.id,
        identifier=user.email,
    )
    async_session.add(invitation)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/decline"
    )

    assert response.status_code == 200
    await async_session.refresh(former)
    assert former.left_at is not None
    await async_session.refresh(invitation)
    assert invitation.outcome == InvitationOutcome.DECLINED
    assert invitation.identifier is None


@pytest.mark.asyncio
async def test_left_musician_cannot_access_fanfare(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A musician who left gets 403 on fanfare endpoints."""
    from datetime import UTC, datetime

    user = UserFactory()
    other_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, other_user, fanfare])
    await async_session.commit()

    left = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    other = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=other_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add_all([left, other])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 403


# --- Auth required ---


@pytest.mark.asyncio
async def test_requires_auth(test_client: AsyncClient, async_session: AsyncSession):
    """The musician list needs a signed-in user."""
    response = await test_client.get("/api/fanfare/test/musicians")
    assert response.status_code == 401


# --- Invitation links ---


@pytest.mark.asyncio
async def test_create_invitation_link_as_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board member gets a token and an expiry back."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()
    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")

    assert response.status_code == 200
    data = response.json()
    assert data["token"]
    assert data["expires_at"]


@pytest.mark.asyncio
async def test_create_invitation_link_reuses_valid_link(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Calling twice returns the same still-valid token."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()
    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    first = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")
    second = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")

    assert first.json()["token"] == second.json()["token"]


@pytest.mark.asyncio
async def test_create_invitation_link_forbidden_for_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A regular member cannot create an invitation link."""
    member_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([member_user, fanfare])
    await async_session.commit()
    member = MusicianFactory(user_id=member_user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, member_user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_revoking_the_invitation_link_stops_it_working(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A URL that got out has a way off, and the next one is a different token."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([board_user, fanfare])
    await async_session.commit()
    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    leaked = (
        await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")
    ).json()["token"]

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/invitations/link")
    assert response.status_code == 200

    assert (await test_client.get(f"/api/invitations/link/{leaked}")).status_code == 404
    assert (
        await test_client.post(f"/api/invitations/link/{leaked}/redeem")
    ).status_code == 404

    minted = (
        await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")
    ).json()["token"]
    assert minted != leaked


@pytest.mark.asyncio
async def test_revoking_a_link_leaves_another_band_alone(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The delete is scoped to the band, a shared table being easy to over-clear."""
    board_user = UserFactory()
    mine, theirs = FanfareFactory(), FanfareFactory()
    async_session.add_all([board_user, mine, theirs])
    await async_session.commit()
    async_session.add_all(
        [
            MusicianFactory(
                role=MusicianRole.BOARD,
                user_id=board_user.id,
                fanfare_id=f.id,
            )
            for f in (mine, theirs)
        ]
    )
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board_user.id)
    kept = (
        await test_client.post(f"/api/fanfare/{theirs.slug}/invitations/link")
    ).json()["token"]
    await test_client.post(f"/api/fanfare/{mine.slug}/invitations/link")

    await test_client.delete(f"/api/fanfare/{mine.slug}/invitations/link")

    assert (await test_client.get(f"/api/invitations/link/{kept}")).status_code == 200


@pytest.mark.asyncio
async def test_revoke_invitation_link_forbidden_for_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A regular member cannot cut the band's link."""
    member_user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([member_user, fanfare])
    await async_session.commit()
    member = MusicianFactory(user_id=member_user.id, fanfare_id=fanfare.id)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, member_user.id)
    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/invitations/link")

    assert response.status_code == 403


# --- Pending invitation info ---


@pytest.mark.asyncio
async def test_get_invitation_returns_band_and_instruments(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A pending invitee sees the band and its instruments."""
    user = UserFactory()
    fanfare = FanfareFactory(name="Pending Band")
    async_session.add_all([user, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET", position=0)
    pending = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all([trumpet, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/invitation")

    assert response.status_code == 200
    data = response.json()
    assert data["name"] == "Pending Band"
    assert [i["kind"] for i in data["instruments"]] == ["TRUMPET"]


@pytest.mark.asyncio
async def test_get_invitation_without_pending_is_404(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A user with no pending invitation gets a 404."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    active = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(active)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/invitation")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_invitation_unknown_fanfare_is_404(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An unknown slug gives a 404."""
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get("/api/fanfare/ghost/invitation")

    assert response.status_code == 404


# --- Accept with instrument ---


@pytest.mark.asyncio
async def test_accept_invitation_with_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Accepting records the chosen instrument and activates the membership."""
    user = UserFactory()
    fanfare = FanfareFactory()
    async_session.add_all([user, fanfare])
    await async_session.commit()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    pending = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all([trumpet, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept",
        json={"primary_instrument_id": str(trumpet.id)},
    )

    assert response.status_code == 200
    await async_session.refresh(pending)
    assert pending.is_pending is False
    assert pending.outcome == InvitationOutcome.ACCEPTED
    musician = (
        await async_session.execute(select(Musician).where(Musician.user_id == user.id))
    ).scalar_one()
    assert musician.primary_instrument_id == trumpet.id


@pytest.mark.asyncio
async def test_accept_invitation_with_invalid_instrument(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An instrument from another band is rejected on accept."""
    user = UserFactory()
    fanfare = FanfareFactory()
    other = FanfareFactory()
    async_session.add_all([user, fanfare, other])
    await async_session.commit()
    foreign = InstrumentFactory(fanfare_id=other.id, kind="TRUMPET")
    pending = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all([foreign, pending])
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept",
        json={"primary_instrument_id": str(foreign.id)},
    )

    assert response.status_code == 400


# --- Guest status ---


async def _band_with_guest(session, fake_redis, client):
    """A band with a board member, a plain member, and a guest."""
    fanfare = FanfareFactory()
    board_user, member_user, guest_user = (
        UserFactory(),
        UserFactory(),
        UserFactory(name="Guest Player"),
    )
    session.add_all([fanfare, board_user, member_user, guest_user])
    await session.commit()

    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    member = MusicianFactory(user_id=member_user.id, fanfare_id=fanfare.id)
    guest = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=guest_user.id,
        fanfare_id=fanfare.id,
    )
    session.add_all([board, member, guest])
    await session.commit()
    return fanfare, board, member, guest


@pytest.mark.asyncio
async def test_guest_reaches_the_band(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A guest reads the band like any member instead of getting a 403."""
    fanfare, _board, _member, guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, guest.user_id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}")

    assert response.status_code == 200
    assert response.json()["musician"]["role"] == "GUEST"


@pytest.mark.asyncio
async def test_members_see_guests_in_the_directory(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Guests stay reachable: calling one in happens outside the app."""
    fanfare, _board, member, guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, member.user_id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    listed = {m["id"]: m for m in response.json()}
    assert str(guest.id) in listed
    assert listed[str(guest.id)]["role"] == "GUEST"


@pytest.mark.asyncio
async def test_becoming_a_guest_gives_up_the_board_seat(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A silent board member would be a contradiction — and with one exclusive
    role field it is not even representable."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    member.role = MusicianRole.BOARD
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
        json={"role": "GUEST"},
    )

    assert response.status_code == 200
    assert response.json()["is_board"] is False


@pytest.mark.asyncio
async def test_last_board_member_cannot_be_made_a_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The guard that protects the last seat covers the status route too."""
    fanfare, board, _member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{board.id}",
        json={"role": "GUEST"},
    )

    assert response.status_code == 400
    assert "last board member" in response.json()["detail"]


@pytest.mark.asyncio
async def test_member_declares_themselves_a_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Stepping off the line-up is self-service."""
    fanfare, _board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, member.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"role": "GUEST"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "GUEST"


@pytest.mark.asyncio
async def test_last_board_member_cannot_self_declare_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Self-service does not bypass the last-board-member guard."""
    fanfare, board, _member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"role": "GUEST"},
    )

    assert response.status_code == 400
    assert "last board member" in response.json()["detail"]


@pytest.mark.asyncio
async def test_last_musician_cannot_self_declare_guest(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band cannot end up with an empty line-up."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()
    only = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(only)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"role": "GUEST"},
    )

    assert response.status_code == 400
    assert "last musician" in response.json()["detail"]


@pytest.mark.asyncio
async def test_self_service_role_change_notifies_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Stepping off the line-up reaches the board, and so does coming back:
    otherwise the board plans a gig around someone who quietly left it."""
    fanfare, _board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, member.user_id)
    with patch(
        "fanfaron.services.held_notifications.notify_board_own_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/me",
            json={"role": "GUEST"},
        )
        assert response.status_code == 200
        await debounced.settle(async_session)
        assert notify.await_args.args[3] == MusicianRole.GUEST

        await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/me",
            json={"role": "MEMBER"},
        )
        await debounced.settle(async_session)
        assert notify.await_args.args[3] == MusicianRole.MEMBER
        assert notify.await_count == 2


@pytest.mark.asyncio
async def test_a_role_put_right_at_once_reaches_nobody(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """A wrong pick undone before the edits settle sends nothing and leaves
    nothing in the feed: what counts is the role that stands at the end."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    with patch(
        "fanfaron.services.held_notifications.notify_musician_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        for role in ("GUEST", "MEMBER"):
            response = await test_client.patch(
                f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
                json={"role": role},
            )
            assert response.status_code == 200

        await debounced.settle(async_session)

    notify.assert_not_awaited()
    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert activities == []
    held = (await async_session.execute(select(PendingNotification))).scalars().all()
    assert held == []


@pytest.mark.asyncio
async def test_a_role_changed_twice_announces_the_last_one(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Two picks in a row make one announcement, of the role that stands."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    member.role = MusicianRole.BOARD
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    with patch(
        "fanfaron.services.held_notifications.notify_musician_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        for role in ("MEMBER", "GUEST"):
            await test_client.patch(
                f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
                json={"role": role},
            )

        await debounced.settle(async_session)

    notify.assert_awaited_once()
    assert notify.await_args.args[2] == MusicianRole.GUEST


@pytest.mark.asyncio
async def test_the_board_seat_is_not_self_service(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Nobody hands themselves the board seat through the self-service route —
    least of all a guest, which is how a band puts someone aside."""
    fanfare, _board, member, guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    for musician in (member, guest):
        await _auth_client(test_client, fake_redis, musician.user_id)
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/me",
            json={"role": "BOARD"},
        )

        assert response.status_code == 422
        await async_session.refresh(musician, attribute_names=["role"])
        assert musician.role != MusicianRole.BOARD


@pytest.mark.asyncio
async def test_last_board_member_cannot_self_demote_to_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Stepping down is giving up the seat just like becoming a guest, so it
    meets the same guard instead of leaving the band with no board at all."""
    fanfare, board, _member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me",
        json={"role": "MEMBER"},
    )

    assert response.status_code == 400
    assert "last board member" in response.json()["detail"]
    await async_session.refresh(board, attribute_names=["role"])
    assert board.role == MusicianRole.BOARD


@pytest.mark.asyncio
async def test_self_service_without_a_role_change_stays_quiet(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Editing only the sharing flags is not a line-up change."""
    fanfare, _board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, member.user_id)
    with patch(
        "fanfaron.services.held_notifications.notify_board_own_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/me",
            json={"share_phone": True},
        )
        assert response.status_code == 200
        await debounced.settle(async_session)
        notify.assert_not_awaited()

    assert debounced.queued == []


# --- Removing a musician ---


async def _band_with(session, fake_redis, client, *, members=2, boards=1):
    """A fanfare with a board caller and `members` other musicians on the roster."""
    board_user = UserFactory()
    fanfare = FanfareFactory()
    session.add_all([board_user, fanfare])
    await session.commit()
    board = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    session.add(board)
    others = []
    for n in range(members):
        u = UserFactory()
        session.add(u)
        await session.commit()
        mu = MusicianFactory(
            role=MusicianRole.BOARD if n < boards - 1 else MusicianRole.MEMBER,
            user_id=u.id,
            fanfare_id=fanfare.id,
        )
        session.add(mu)
        others.append(mu)

    await session.commit()

    await _auth_client(client, fake_redis, board_user.id)
    return fanfare, board, others


@pytest.mark.asyncio
async def test_board_removes_a_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The band gets a way to take somebody off its roster."""
    fanfare, board, (target, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    target_user = await async_session.get(User, target.user_id)

    with patch(
        "fanfaron.routers.musicians.send_musician_left", new_callable=AsyncMock
    ) as send:
        response = await test_client.delete(
            f"/api/fanfare/{fanfare.slug}/musicians/{target.id}"
        )

    assert response.status_code == 200
    send.assert_awaited_once_with(fanfare.id, display_name(target_user), board.user_id)
    await async_session.refresh(target)
    assert target.left_at is not None
    assert target.role == MusicianRole.MEMBER


async def _answered_both_ways(session: AsyncSession, fanfare, musician):
    """A past and an upcoming event, both answered by the musician."""
    now = datetime.now(UTC)
    past = EventFactory(fanfare_id=fanfare.id, start_date=now - timedelta(days=3))
    upcoming = EventFactory(fanfare_id=fanfare.id, start_date=now + timedelta(days=3))
    session.add_all([past, upcoming])
    await session.commit()
    session.add_all(
        [
            AttendanceFactory(event_id=e.id, musician_id=musician.id)
            for e in (past, upcoming)
        ]
    )
    await session.commit()
    return past, upcoming


async def _answered_events(session: AsyncSession, musician) -> set:
    """The events the musician has an answer to."""
    rows = await session.execute(
        select(Attendance.event_id).where(Attendance.musician_id == musician.id)
    )
    return set(rows.scalars().all())


@pytest.mark.asyncio
async def test_a_removed_musician_no_longer_answers_the_events_to_come(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The line-up of an upcoming event stops counting a removed musician;
    the past keeps who was there."""
    fanfare, _board, (target, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    past, _upcoming = await _answered_both_ways(async_session, fanfare, target)

    await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{target.id}")

    assert await _answered_events(async_session, target) == {past.id}


@pytest.mark.asyncio
async def test_leaving_withdraws_the_answers_to_come(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A musician who leaves is no longer counted on the events to come."""
    fanfare, _board, (leaving, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    past, _upcoming = await _answered_both_ways(async_session, fanfare, leaving)
    await _auth_client(test_client, fake_redis, leaving.user_id)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200
    assert await _answered_events(async_session, leaving) == {past.id}


@pytest.mark.asyncio
@pytest.mark.parametrize("playability", [True, False])
@pytest.mark.parametrize("how", ["leave", "remove"])
async def test_a_departure_rechecks_the_line_ups_it_changed(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    debounced,
    how,
    playability,
):
    """An upcoming event that loses an answer is checked again, as after any
    answer, so a line-up that falls short is announced; a band without
    playability has nothing to check."""
    fanfare, _board, (gone, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    fanfare.playability_enabled = playability
    async_session.add(fanfare)
    await async_session.commit()
    _past, upcoming = await _answered_both_ways(async_session, fanfare, gone)

    if how == "leave":
        await _auth_client(test_client, fake_redis, gone.user_id)
        await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")
    else:
        await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{gone.id}")

    checks = [q for q in debounced.queued if q[0] == "evaluate_event_notification_impl"]
    assert checks == (
        [("evaluate_event_notification_impl", (str(upcoming.id),))]
        if playability
        else []
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("playability", [True, False])
@pytest.mark.parametrize("who", ["self", "board"])
async def test_a_new_main_instrument_rechecks_the_line_ups(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    debounced,
    who,
    playability,
):
    """An upcoming event where the musician's answer counts for their main
    instrument is checked again, as after an answer. An answer given for
    another instrument and a past event are left alone."""
    fanfare, _board, (player, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    fanfare.playability_enabled = playability
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    tuba = InstrumentFactory(fanfare_id=fanfare.id, kind="TUBA")
    async_session.add_all([fanfare, trumpet, tuba])
    await async_session.commit()
    player.primary_instrument_id = trumpet.id
    async_session.add(player)
    await async_session.commit()
    _past, upcoming = await _answered_both_ways(async_session, fanfare, player)
    elsewhere = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=4)
    )
    async_session.add(elsewhere)
    await async_session.commit()
    async_session.add(
        AttendanceFactory(
            event_id=elsewhere.id,
            musician_id=player.id,
            alternate_instrument_id=trumpet.id,
        )
    )
    await async_session.commit()

    if who == "self":
        await _auth_client(test_client, fake_redis, player.user_id)
        url = f"/api/fanfare/{fanfare.slug}/musicians/me"
    else:
        url = f"/api/fanfare/{fanfare.slug}/musicians/{player.id}"

    response = await test_client.patch(
        url, json={"primary_instrument_id": str(tuba.id)}
    )

    assert response.status_code == 200
    checks = [q for q in debounced.queued if q[0] == "evaluate_event_notification_impl"]
    assert checks == (
        [("evaluate_event_notification_impl", (str(upcoming.id),))]
        if playability
        else []
    )


@pytest.mark.asyncio
async def test_keeping_the_same_main_instrument_rechecks_nothing(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Saving the profile with the same instrument changes no line-up."""
    fanfare, _board, (player, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    async_session.add(trumpet)
    await async_session.commit()
    player.primary_instrument_id = trumpet.id
    async_session.add(player)
    await async_session.commit()
    await _answered_both_ways(async_session, fanfare, player)

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{player.id}",
        json={"primary_instrument_id": str(trumpet.id)},
    )

    assert response.status_code == 200
    assert debounced.queued == []


@pytest.mark.asyncio
async def test_removing_a_musician_takes_their_band_access_with_it(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """What GUEST could not do: a removed musician stops reading the band."""
    fanfare, _board, (target, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    target_user_id = target.user_id

    await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{target.id}")

    await _auth_client(test_client, fake_redis, target_user_id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code in (403, 404)


@pytest.mark.asyncio
async def test_a_removed_musician_cannot_walk_back_in_with_the_link(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The removal holds against a URL that is still doing the rounds."""
    fanfare, _board, (target, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    token = (
        await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/link")
    ).json()["token"]
    target_user_id = target.user_id

    await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{target.id}")

    await _auth_client(test_client, fake_redis, target_user_id)
    response = await test_client.post(f"/api/invitations/link/{token}/redeem")

    assert response.status_code == 409
    await async_session.refresh(target)
    assert target.left_at is not None


@pytest.mark.asyncio
async def test_removals_cannot_leave_the_band_without_a_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Refusing the caller is the floor: whoever is left holding the board stays.

    Two board members removing each other is the only way to run the seats down,
    and it stops one short — the last remover cannot remove themselves.
    """
    fanfare, board, (other_board, _member) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    other_board.role = MusicianRole.BOARD
    async_session.add(other_board)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, other_board.user_id)
    assert (
        await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{board.id}")
    ).status_code == 200

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{other_board.id}"
    )
    assert response.status_code == 400

    board_left = (
        (
            await async_session.execute(
                select(Musician).where(
                    Musician.fanfare_id == fanfare.id,
                    Musician.role == MusicianRole.BOARD,
                    col(Musician.left_at).is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    assert len(board_left) == 1


@pytest.mark.asyncio
async def test_a_guest_can_be_removed_from_a_one_member_band(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The floor is the board, not the line-up: a guest is not counted in it."""
    fanfare, _board, _others = await _band_with(
        async_session, fake_redis, test_client, members=0
    )
    visitor = UserFactory()
    async_session.add(visitor)
    await async_session.commit()
    guest = MusicianFactory(
        role=MusicianRole.GUEST,
        user_id=visitor.id,
        fanfare_id=fanfare.id,
    )
    async_session.add(guest)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{guest.id}"
    )

    assert response.status_code == 200
    await async_session.refresh(guest)
    assert guest.left_at is not None


@pytest.mark.asyncio
async def test_removal_refuses_the_caller_themselves(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Stepping off the band is `leave`, which has its own floors and notice."""
    fanfare, board, _others = await _band_with(
        async_session, fake_redis, test_client, members=2
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{board.id}"
    )

    assert response.status_code == 400
    assert "leave" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_removal_refuses_a_pending_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An invitation is no musician: it is cancelled through its own route."""
    fanfare, _board, _others = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    invitee = UserFactory()
    async_session.add(invitee)
    await async_session.commit()
    pending = InvitationFactory(
        user_id=invitee.id, fanfare_id=fanfare.id, identifier=invitee.email
    )
    async_session.add(pending)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{pending.id}"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_removal_is_not_repeatable(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A musician already removed cannot be removed again."""
    fanfare, _board, (target, _spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )
    await test_client.delete(f"/api/fanfare/{fanfare.slug}/musicians/{target.id}")

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}"
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_removal_of_an_unknown_musician(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Removing a musician who does not exist answers 404."""
    fanfare, _board, _others = await _band_with(
        async_session, fake_redis, test_client, members=2
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{uuid7()}"
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_removal_forbidden_for_a_plain_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A plain member cannot remove another musician."""
    fanfare, _board, (target, spare) = await _band_with(
        async_session, fake_redis, test_client, members=2
    )

    await _auth_client(test_client, fake_redis, spare.user_id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{target.id}"
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_a_member_who_left_meanwhile_is_not_told_their_new_role(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Someone gone from the band by the time the edits settle hears nothing,
    though the feed still records the seat they lost."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    member.role = MusicianRole.BOARD
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
        json={"role": "MEMBER"},
    )
    member.left_at = datetime.now(UTC)
    async_session.add(member)
    await async_session.commit()
    with patch(
        "fanfaron.services.held_notifications.notify_musician_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        await debounced.settle(async_session)

    notify.assert_not_awaited()
    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert [a.type for a in activities] == ["BOARD_REVOKED"]


@pytest.mark.asyncio
async def test_a_board_member_stepping_down_through_the_board_route_is_recorded(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """Changing one's own seat through the board's route is a board decision:
    it reaches the feed, not the board's line-up notice."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    member.role = MusicianRole.BOARD
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    with patch(
        "fanfaron.services.held_notifications.notify_board_own_role_changed",
        new_callable=AsyncMock,
    ) as line_up:
        response = await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/{board.id}",
            json={"role": "MEMBER"},
        )
        assert response.status_code == 200
        await debounced.settle(async_session)

    line_up.assert_not_awaited()
    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert [a.type for a in activities] == ["BOARD_REVOKED"]


# --- The person who pays stays on the board ---


async def band_with_payer(session: AsyncSession, **subscription):
    """A band with two board members, the first of them paying."""
    payer, other = UserFactory(), UserFactory()
    fanfare = FanfareFactory()
    session.add_all([payer, other, fanfare])
    await session.commit()
    seats = [
        MusicianFactory(
            role=MusicianRole.BOARD,
            user_id=user.id,
            fanfare_id=fanfare.id,
        )
        for user in (payer, other)
    ]
    session.add_all(seats)
    session.add(
        Subscription(
            fanfare_id=fanfare.id,
            band_name=fanfare.name,
            rhythm=Rhythm.MONTHLY,
            amount_cents=1000,
            anchor_day=5,
            next_due_on=date(2027, 1, 5),
            status=SubscriptionStatus.ACTIVE,
            payer_user_id=payer.id,
            **subscription,
        )
    )
    await session.commit()
    return fanfare, seats[0], seats[1]


@pytest.mark.asyncio
async def test_the_payer_cannot_leave(test_client, async_session, fake_redis):
    """Leaving the band is refused while paying."""
    fanfare, payer, _other = await band_with_payer(async_session)
    await _auth_client(test_client, fake_redis, payer.user_id)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 400
    assert response.json()["code"] == "payer_on_board"


@pytest.mark.asyncio
async def test_the_payer_cannot_step_down(test_client, async_session, fake_redis):
    """Giving up the seat is refused while paying."""
    fanfare, payer, _other = await band_with_payer(async_session)
    await _auth_client(test_client, fake_redis, payer.user_id)

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me", json={"role": "MEMBER"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "payer_on_board"


@pytest.mark.asyncio
async def test_the_board_cannot_remove_the_payer(
    test_client, async_session, fake_redis
):
    """Another board member can neither take the payer off the band nor off
    the board."""
    fanfare, payer, other = await band_with_payer(async_session)
    await _auth_client(test_client, fake_redis, other.user_id)

    removed = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{payer.id}"
    )
    demoted = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{payer.id}", json={"role": "MEMBER"}
    )

    assert removed.json()["code"] == "payer_on_board"
    assert demoted.json()["code"] == "payer_on_board"


@pytest.mark.asyncio
async def test_a_cancelled_subscription_lets_the_payer_go(
    test_client, async_session, fake_redis
):
    """Nothing more will be charged: the payer may leave."""
    fanfare, payer, _other = await band_with_payer(
        async_session, cancelled_at=datetime.now(UTC)
    )
    await _auth_client(test_client, fake_redis, payer.user_id)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_another_board_member_may_leave(test_client, async_session, fake_redis):
    """Only the person who pays is held."""
    fanfare, _payer, other = await band_with_payer(async_session)
    await _auth_client(test_client, fake_redis, other.user_id)

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200


# --- Board seats and expiry ---


@pytest.mark.asyncio
async def test_invite_to_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can offer a seat on it. The person has 14 days to answer."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    with patch(
        "fanfaron.services.invitations.send_email",
        new_callable=AsyncMock,
        return_value=True,
    ):
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/musicians/invite",
            json={"identifier": "seat@example.com", "role": "BOARD"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "BOARD"
    assert data["is_pending"] is True
    assert data["is_expired"] is False
    lasts = datetime.fromisoformat(data["invitation_expires_at"]) - datetime.now(UTC)
    # To the end of the 14th day.
    assert timedelta(days=13, hours=23) < lasts < timedelta(days=15)


@pytest.mark.asyncio
async def test_invite_to_the_board_without_notifying_is_refused(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An invitation to the board must notify the person, since they have to consent."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/musicians/invite",
        json={
            "identifier": "seat@example.com",
            "role": "BOARD",
            "notify": False,
            "name": "Seat",
        },
    )

    assert response.status_code == 400
    assert response.json()["code"] == "board_needs_consent"


async def _invited(session, role=MusicianRole.MEMBER, *, board=True, **fields):
    """A named account invited into a fresh band, and the band. The band has
    someone on its board unless told otherwise."""
    user = UserFactory()
    founder = UserFactory()
    fanfare = FanfareFactory()
    session.add_all([user, founder, fanfare])
    await session.commit()
    session.add(
        InvitationFactory(user_id=user.id, fanfare_id=fanfare.id, role=role, **fields)
    )
    if board:
        session.add(
            MusicianFactory(
                user_id=founder.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
            )
        )

    await session.commit()
    return user, fanfare


@pytest.mark.asyncio
async def test_join_as_a_member_instead_of_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A person invited to the board can join as a plain member instead."""
    user, fanfare = await _invited(async_session, MusicianRole.BOARD)

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept", json={"role": "MEMBER"}
    )

    assert response.status_code == 200
    assert response.json()["role"] == "MEMBER"


@pytest.mark.asyncio
async def test_the_only_board_seat_cannot_be_turned_down(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with nobody on its board, such as one the team founded, would be
    left without anyone to run it."""
    user, fanfare = await _invited(async_session, MusicianRole.BOARD, board=False)

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept", json={"role": "MEMBER"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "board_seat_needed"


@pytest.mark.asyncio
async def test_a_lapsed_invitation_cannot_be_cancelled(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """It is no longer pending, even before the sweep closes it."""
    fanfare = await _board_client(test_client, async_session, fake_redis)
    user = UserFactory()
    async_session.add(user)
    await async_session.commit()
    lapsed = InvitationFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    async_session.add(lapsed)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{lapsed.id}"
    )

    assert response.status_code == 400
    assert response.json()["code"] == "not_pending_invitation"
    await async_session.refresh(lapsed)
    assert lapsed.outcome == InvitationOutcome.EXPIRED


@pytest.mark.asyncio
async def test_accepting_takes_the_board_seat_offered(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A person invited to the board who accepts it joins the board."""
    user, fanfare = await _invited(async_session, MusicianRole.BOARD)

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept", json={"role": "BOARD"}
    )

    assert response.status_code == 200
    assert response.json()["role"] == "BOARD"


@pytest.mark.asyncio
async def test_a_member_invitation_gives_no_board_seat(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A person invited as a member cannot accept a board role."""
    user, fanfare = await _invited(async_session)

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept", json={"role": "BOARD"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "role_not_offered"


@pytest.mark.asyncio
async def test_a_lapsed_invitation_cannot_be_accepted(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An expired invitation cannot be accepted."""
    user, fanfare = await _invited(
        async_session, expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_the_board_sees_lapsed_invitations_on_request(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Lapsed in the last 30 days, unless the person, or the identifier, was
    invited again or the person joined since. They never come with the
    roster."""
    fanfare = await _board_client(test_client, async_session, fake_redis)
    now = datetime.now(UTC)
    users = [UserFactory() for _ in range(7)]
    async_session.add_all(users)
    await async_session.commit()

    def invitation(user, identifier, **fields):
        return InvitationFactory(
            fanfare_id=fanfare.id, user_id=user.id, identifier=identifier, **fields
        )

    expired = {
        "outcome": InvitationOutcome.EXPIRED,
        "expires_at": now - timedelta(days=2),
        "resolved_at": now - timedelta(days=2),
        "created_at": now - timedelta(days=32),
    }
    async_session.add_all(
        [
            invitation(users[0], "pending@example.com"),
            invitation(users[1], "expired@example.com", **expired),
            invitation(
                users[2], "overdue@example.com", expires_at=now - timedelta(hours=1)
            ),
            invitation(
                users[3],
                "forgotten@example.com",
                **{**expired, "expires_at": now - timedelta(days=31)},
            ),
            invitation(users[4], "again@example.com", **expired),
            invitation(users[4], "again@example.com"),
            invitation(users[5], "joined@example.com", **expired),
            MusicianFactory(user_id=users[5].id, fanfare_id=fanfare.id),
            # The account changed its address: inviting it again reached
            # another account.
            invitation(users[1], "moved@example.com", **expired),
            invitation(users[6], "moved@example.com"),
        ]
    )
    await async_session.commit()

    url = f"/api/fanfare/{fanfare.slug}/musicians"
    plain = (await test_client.get(url)).json()
    lapsed = (await test_client.get(url, params={"expired": "true"})).json()

    def invitations(rows):
        return [
            (row["user_name"], row["is_pending"], row["is_expired"])
            for row in rows
            if row["invitation_expires_at"]
        ]

    assert invitations(plain) == [
        ("pending@example.com", True, False),
        ("again@example.com", True, False),
        ("moved@example.com", True, False),
    ]
    assert invitations(lapsed) == [
        ("expired@example.com", False, True),
        ("overdue@example.com", False, True),
    ]


@pytest.mark.asyncio
async def test_a_member_gets_no_lapsed_invitations(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A plain member who asks for expired invitations gets none."""
    user, fanfare = await _invited(async_session)
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=fanfare.id))
    await async_session.commit()

    await _auth_client(test_client, fake_redis, user.id)
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/musicians", params={"expired": "true"}
    )

    assert response.status_code == 200
    assert response.json() == []


async def _pending_seat(test_client, async_session, fake_redis, **fields):
    """A board's band and an invitation into it sent by Bea, logged in as the
    board."""
    fanfare = await _board_client(test_client, async_session, fake_redis)
    invitee, inviter = UserFactory(), UserFactory(name="Bea")
    async_session.add_all([invitee, inviter])
    await async_session.commit()
    invitation = InvitationFactory(
        user_id=invitee.id,
        fanfare_id=fanfare.id,
        identifier="seat@example.com",
        invited_by_id=inviter.id,
        **fields,
    )
    async_session.add(invitation)
    await async_session.commit()
    return fanfare, invitation


@pytest.mark.asyncio
async def test_the_board_offers_a_seat_instead(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A board seat waits less: the invitation lapses after 14 days at most."""
    fanfare, invitation = await _pending_seat(test_client, async_session, fake_redis)

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/invitations/{invitation.id}",
        json={"role": "BOARD"},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["role"] == "BOARD"
    assert data["invited_by_name"] == "Bea"
    lasts = datetime.fromisoformat(data["invitation_expires_at"]) - datetime.now(UTC)
    # To the end of the 14th day.
    assert timedelta(days=13, hours=23) < lasts < timedelta(days=15)


@pytest.mark.asyncio
async def test_the_board_offers_a_member_place_instead(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The invitation keeps its date."""
    fanfare, invitation = await _pending_seat(
        test_client, async_session, fake_redis, role=MusicianRole.BOARD
    )
    expires_at = invitation.expires_at

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/invitations/{invitation.id}",
        json={"role": "MEMBER"},
    )

    assert response.status_code == 200
    assert response.json()["role"] == "MEMBER"
    await async_session.refresh(invitation)
    assert invitation.role == MusicianRole.MEMBER
    assert invitation.expires_at == expires_at


@pytest.mark.asyncio
async def test_a_lapsed_invitation_keeps_its_role(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The role of an expired invitation cannot be changed."""
    fanfare, invitation = await _pending_seat(
        test_client,
        async_session,
        fake_redis,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/invitations/{invitation.id}",
        json={"role": "BOARD"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "not_pending_invitation"


@pytest.mark.asyncio
async def test_changing_the_role_of_an_unknown_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Changing the role of an invitation that does not exist answers 404."""
    fanfare = await _board_client(test_client, async_session, fake_redis)

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/invitations/{uuid7()}",
        json={"role": "BOARD"},
    )

    assert response.status_code == 404


# --- Invitation onto the board ---


async def _invited_onto_board(session, fake_redis, client):
    """A band whose board invited its plain member onto the board. The client
    is left signed in as that member."""
    fanfare, board, member, guest = await _band_with_guest(session, fake_redis, client)
    await _auth_client(client, fake_redis, board.user_id)
    with patch("fanfaron.routers.musicians.schedule_held", new_callable=AsyncMock):
        response = await client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
            json={"role": "BOARD"},
        )

    assert response.status_code == 200
    invitation = (await session.execute(select(Invitation))).scalar_one()
    await _auth_client(client, fake_redis, member.user_id)
    return fanfare, board, member, guest, invitation


async def _outcome(session, invitation) -> InvitationOutcome | None:
    """The answer the invitation got, read again from the database."""
    await session.refresh(invitation)
    return invitation.outcome


@pytest.mark.asyncio
async def test_board_role_in_a_demo_band_is_given_at_once(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The musicians of a demo band are made up: nobody could accept."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    fanfare.demo_owner_id = board.user_id
    async_session.add(fanfare)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
        json={"role": "BOARD"},
    )

    assert response.json()["is_board"] is True
    assert (await async_session.execute(select(Invitation))).first() is None


@pytest.mark.asyncio
async def test_board_role_is_refused_for_a_member_who_left(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Someone off the band is invited back into it, not onto its board."""
    fanfare, board, member, _guest = await _band_with_guest(
        async_session, fake_redis, test_client
    )
    member.left_at = datetime.now(UTC)
    async_session.add(member)
    await async_session.commit()

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}",
        json={"role": "BOARD"},
    )

    assert response.status_code == 400
    assert response.json()["code"] == "musician_already_left"


@pytest.mark.asyncio
async def test_the_board_sees_the_invitation_on_the_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The member keeps one row, which carries the invitation for the board
    only. The list of invitations into the band does not repeat them."""
    fanfare, board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    members_view = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")
    await _auth_client(test_client, fake_redis, board.user_id)
    board_view = await test_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    rows = {r["id"]: r for r in board_view.json()}
    assert len(rows) == 3
    assert rows[str(member.id)]["board_invitation"]["id"] == str(invitation.id)
    assert all(r["board_invitation"] is None for r in members_view.json())


@pytest.mark.asyncio
async def test_accepting_the_board_invitation_seats_the_member(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, debounced
):
    """The member joins the board, keeps their instrument, and the board hears
    of it like of any role change the member makes."""
    fanfare, _board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )
    instrument = member.primary_instrument_id

    with patch(
        "fanfaron.services.held_notifications.notify_board_own_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/invitations/accept",
            json={"role": "BOARD", "primary_instrument_id": None},
        )
        await debounced.settle(async_session)

    assert response.status_code == 200
    assert response.json()["is_board"] is True
    assert await _outcome(async_session, invitation) == InvitationOutcome.ACCEPTED
    await async_session.refresh(member)
    assert member.role == MusicianRole.BOARD
    assert member.primary_instrument_id == instrument
    assert notify.await_args.args[3] == MusicianRole.BOARD
    granted = (
        (
            await async_session.execute(
                select(Activity).where(Activity.type == ActivityType.BOARD_GRANTED)
            )
        )
        .scalars()
        .all()
    )
    assert [a.musician_id for a in granted] == [member.id]


@pytest.mark.asyncio
async def test_the_board_invitation_offers_no_other_role(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Staying a member is what declining does."""
    fanfare, _board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/accept", json={"role": "MEMBER"}
    )

    assert response.status_code == 400
    assert response.json()["code"] == "role_not_offered"
    assert await _outcome(async_session, invitation) is None


@pytest.mark.asyncio
async def test_declining_the_board_invitation_tells_the_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The member stays a member, and only the board's feed says they
    declined."""
    fanfare, _board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/invitations/decline"
    )

    assert response.status_code == 200
    assert await _outcome(async_session, invitation) == InvitationOutcome.DECLINED
    await async_session.refresh(member)
    assert member.role == MusicianRole.MEMBER
    assert member.left_at is None
    declined = (
        await async_session.execute(
            select(Activity).where(Activity.type == ActivityType.BOARD_DECLINED)
        )
    ).scalar_one()
    assert declined.musician_id == member.id
    assert declined.visibility == ActivityVisibility.BOARD


@pytest.mark.asyncio
async def test_the_board_invitation_offers_no_role_to_change(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Changing the role offered is for an invitation into the band."""
    fanfare, board, _member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/invitations/{invitation.id}",
        json={"role": "MEMBER"},
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_the_board_withdraws_its_invitation_by_its_id(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The member's own id does not stand for the invitation: it would read as
    a member's place being withdrawn."""
    fanfare, board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    by_member = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{member.id}"
    )
    by_invitation = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/invitations/{invitation.id}"
    )

    assert by_member.status_code == 400
    assert by_invitation.status_code == 200
    assert await _outcome(async_session, invitation) == InvitationOutcome.WITHDRAWN


@pytest.mark.asyncio
async def test_a_guest_loses_the_board_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Stepping off the line-up, by oneself or by the board, withdraws it."""
    fanfare, board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/me", json={"role": "GUEST"}
    )

    assert response.status_code == 200
    assert await _outcome(async_session, invitation) == InvitationOutcome.WITHDRAWN

    # Invited again, then made a guest by the board.
    await _auth_client(test_client, fake_redis, board.user_id)
    await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}", json={"role": "MEMBER"}
    )
    with patch("fanfaron.routers.musicians.schedule_held", new_callable=AsyncMock):
        await test_client.patch(
            f"/api/fanfare/{fanfare.slug}/musicians/{member.id}", json={"role": "BOARD"}
        )

    await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}", json={"role": "GUEST"}
    )
    outcomes = (await async_session.execute(select(Invitation.outcome))).scalars().all()
    assert outcomes == [InvitationOutcome.WITHDRAWN, InvitationOutcome.WITHDRAWN]


@pytest.mark.asyncio
async def test_leaving_withdraws_the_board_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member who leaves takes no invitation onto the board along."""
    fanfare, _board, _member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/leave")

    assert response.status_code == 200
    assert await _outcome(async_session, invitation) == InvitationOutcome.WITHDRAWN


@pytest.mark.asyncio
async def test_removal_withdraws_the_board_invitation(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member the board takes off the band loses the invitation too."""
    fanfare, board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )

    await _auth_client(test_client, fake_redis, board.user_id)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/musicians/{member.id}"
    )

    assert response.status_code == 200
    assert await _outcome(async_session, invitation) == InvitationOutcome.WITHDRAWN


@pytest.mark.asyncio
async def test_a_board_invitation_left_behind_brings_nobody_back(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member marked as left elsewhere, such as in the backoffice, cannot
    come back onto the board through the invitation they still had."""
    fanfare, _board, member, _guest, invitation = await _invited_onto_board(
        async_session, fake_redis, test_client
    )
    member.left_at = datetime.now(UTC)
    async_session.add(member)
    await async_session.commit()

    response = await test_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 404
    await async_session.refresh(member)
    assert member.left_at is not None
    assert member.role == MusicianRole.MEMBER
