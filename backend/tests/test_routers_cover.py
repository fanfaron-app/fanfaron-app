from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import select

from fanfaron.models import Invitation, InvitationKind, InvitationLink, MusicianRole
from fanfaron.services.cover import offer_without_end
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)

# Bands created long before a launch in the past are read-only today.
PAST_LAUNCH = date(2020, 1, 1)
OLD = datetime(2019, 1, 1, tzinfo=UTC)


@pytest.fixture
def launched(monkeypatch):
    """Billing launched long ago: an old band without cover is read-only."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", PAST_LAUNCH)


@pytest.fixture
def launched_today(monkeypatch):
    """Billing launched today: every band is in its free months."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", datetime.now(UTC).date()
    )


async def _member(session, redis, client, role=MusicianRole.BOARD, pending=False):
    """Log in a user who belongs to an old band, or is invited into it, and
    return both."""
    user = UserFactory()
    fanfare = FanfareFactory(created_at=OLD)
    session.add_all([user, fanfare])
    await session.commit()
    factory = InvitationFactory if pending else MusicianFactory
    session.add(factory(user_id=user.id, fanfare_id=fanfare.id, role=role))
    await session.commit()
    client.cookies.set(SESSION_COOKIE, await create_session(redis, user.id))
    return user, fanfare


async def test_read_only_band_refuses_a_write(
    api_client, async_session, fake_redis, launched
):
    """A write to a read-only band is refused before anything else."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    response = await api_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 403
    assert response.json()["code"] == "band_read_only"
    assert response.headers["X-Band-Read-Only"] == "1"


async def test_read_only_band_still_reads(
    api_client, async_session, fake_redis, launched
):
    """Reading a read-only band works as before."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/musicians")

    assert response.status_code == 200


async def test_read_only_band_lets_through_a_marked_write(
    api_client, async_session, fake_redis, launched
):
    """What each musician keeps the hand on still works."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements/mark-read"
    )

    assert response.status_code < 400


async def test_band_in_free_months_accepts_writes(
    api_client, async_session, fake_redis, launched_today
):
    """A band in its free months goes on to the route's own checks."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    response = await api_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 422


async def test_covered_band_accepts_writes(
    api_client, async_session, fake_redis, launched
):
    """Cover offered by the team lifts the read-only state."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)
    await offer_without_end(async_session, fanfare, None, datetime.now(UTC))
    await async_session.commit()

    response = await api_client.post(f"/api/fanfare/{fanfare.slug}/events", json={})

    assert response.status_code == 422


async def _link(session, fanfare, creator) -> str:
    """An invitation link to the band, valid for a week."""
    link = InvitationLink(
        fanfare_id=fanfare.id,
        token="frozen-link",
        created_by=creator.id,
        expires_at=datetime.now(UTC) + timedelta(days=7),
    )
    session.add(link)
    await session.commit()
    return link.token


async def test_invitation_link_is_frozen_for_a_read_only_band(
    api_client, async_session, fake_redis, launched
):
    """Nobody joins a read-only band by link, and the preview says so."""
    board, fanfare = await _member(async_session, fake_redis, api_client)
    token = await _link(async_session, fanfare, board)
    newcomer = UserFactory()
    async_session.add(newcomer)
    await async_session.commit()
    api_client.cookies.set(
        SESSION_COOKIE, await create_session(fake_redis, newcomer.id)
    )

    preview = await api_client.get(f"/api/invitations/link/{token}")
    redeem = await api_client.post(f"/api/invitations/link/{token}/redeem")

    for response in (preview, redeem):
        assert response.status_code == 403
        assert response.json()["code"] == "band_not_accepting_members"


async def test_pending_invitation_is_frozen_for_a_read_only_band(
    api_client, async_session, fake_redis, launched
):
    """A personal invitation cannot be accepted while the band is read-only."""
    _user, fanfare = await _member(
        async_session, fake_redis, api_client, MusicianRole.MEMBER, pending=True
    )

    response = await api_client.post(f"/api/fanfare/{fanfare.slug}/invitations/accept")

    assert response.status_code == 403
    assert response.json()["code"] == "band_not_accepting_members"


async def test_create_band_refused_while_on_a_board_without_cover(
    api_client, async_session, fake_redis, launched_today
):
    """One band without cover at a time: the error names it."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    response = await api_client.post(
        "/api/fanfares", data={"name": "Second Band", "instruments": ["TRUMPET"]}
    )

    assert response.status_code == 403
    assert response.json()["code"] == "band_creation_limit"
    assert response.json()["params"] == {"band": fanfare.name}


async def test_me_reports_cover_and_creation_block(
    api_client, async_session, fake_redis, launched
):
    """`/me` tells each band's state and which band blocks a new one."""
    _user, fanfare = await _member(async_session, fake_redis, api_client)

    body = (await api_client.get("/api/auth/me")).json()

    assert body["fanfares"][0]["cover"] == {"state": "read_only", "until": None}
    assert body["fanfares"][0]["created_at"].startswith("2019-01-01")
    assert body["user"]["band_creation_blocked_by"] == {
        "name": fanfare.name,
        "slug": fanfare.slug,
    }


async def test_me_before_launch_reports_every_band_covered(
    api_client, async_session, fake_redis
):
    """Before billing is launched nothing changes for anybody."""
    await _member(async_session, fake_redis, api_client)

    body = (await api_client.get("/api/auth/me")).json()

    assert body["fanfares"][0]["cover"] == {"state": "covered", "until": None}
    assert body["user"]["band_creation_blocked_by"] is None


async def test_member_following_a_frozen_link_is_told_they_are_in(
    api_client, async_session, fake_redis, launched
):
    """Following a link to one's own read-only band changes nothing, as before."""
    member, fanfare = await _member(async_session, fake_redis, api_client)
    token = await _link(async_session, fanfare, member)

    response = await api_client.post(f"/api/invitations/link/{token}/redeem")

    assert response.status_code == 200
    assert response.json()["already_member"] is True


async def test_read_only_band_lets_the_board_change_roles(
    api_client, async_session, fake_redis, launched
):
    """The last board member can hand over before leaving."""
    _board, fanfare = await _member(async_session, fake_redis, api_client)
    other = UserFactory()
    async_session.add(other)
    await async_session.commit()
    musician = MusicianFactory(user_id=other.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    await async_session.commit()

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/musicians/{musician.id}",
        json={"role": MusicianRole.BOARD.value},
    )

    assert response.status_code == 200
    # Joining the board takes the member's consent: an invitation is sent.
    invitation = (await async_session.execute(select(Invitation))).scalar_one()
    assert invitation.musician_id == musician.id
    assert invitation.kind is InvitationKind.BOARD
