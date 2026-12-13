from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from sqlalchemy import update
from sqlmodel import col, select

from fanfaron.errors import ApiError
from fanfaron.models import (
    Fanfare,
    Invitation,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
)
from fanfaron.services.invitations import answer_invitation, invite, join_band
from tests.factories import (
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)


async def _invitation(session, **fields):
    """An invitation waiting for an account of its own."""
    user = UserFactory()
    fanfare = FanfareFactory()
    session.add_all([user, fanfare])
    await session.commit()
    invitation = InvitationFactory(user_id=user.id, fanfare_id=fanfare.id, **fields)
    session.add(invitation)
    await session.commit()
    return invitation


async def _answered_elsewhere(session, invitation, outcome):
    """Answer the invitation behind the loaded object's back, the way another
    request would."""
    await session.execute(
        update(Invitation)
        .where(col(Invitation.id) == invitation.id)
        .values(resolved_at=datetime.now(UTC), outcome=outcome)
    )
    await session.commit()


@pytest.mark.asyncio
async def test_an_invitation_accepted_twice_joins_once(async_session):
    """Of two requests accepting at once, the second gets a 404 and adds nothing."""
    invitation = await _invitation(async_session)
    await _answered_elsewhere(async_session, invitation, InvitationOutcome.ACCEPTED)

    with pytest.raises(ApiError) as raised:
        await join_band(async_session, invitation)

    assert raised.value.status_code == 404
    members = await async_session.execute(
        select(Musician).where(Musician.user_id == invitation.user_id)
    )
    assert members.scalars().all() == []


@pytest.mark.asyncio
async def test_an_invitation_withdrawn_meanwhile_cannot_be_declined(async_session):
    invitation = await _invitation(async_session, identifier="ana@example.com")
    await _answered_elsewhere(async_session, invitation, InvitationOutcome.WITHDRAWN)

    with pytest.raises(ApiError) as raised:
        await answer_invitation(async_session, invitation, InvitationOutcome.DECLINED)

    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_joining_brings_back_a_membership_the_invitation_misses(async_session):
    """One membership per account and band, even when the invitation does not
    point at the old one, as after two accounts merge."""
    invitation = await _invitation(async_session, role=MusicianRole.BOARD)
    former = MusicianFactory(
        user_id=invitation.user_id,
        fanfare_id=invitation.fanfare_id,
        left_at=datetime.now(UTC),
    )
    async_session.add(former)
    await async_session.commit()

    musician = await join_band(async_session, invitation)
    await async_session.commit()

    assert musician.id == former.id
    assert musician.left_at is None
    assert musician.role == MusicianRole.BOARD
    assert invitation.outcome == InvitationOutcome.ACCEPTED


@pytest.mark.asyncio
async def test_two_invitations_at_once_refuse_the_second(async_session):
    """The check passed for both: the database refuses the second, and the board
    gets the usual answer rather than a server error."""
    invitation = await _invitation(async_session)
    fanfare = await async_session.get(Fanfare, invitation.fanfare_id)
    user = await async_session.get(User, invitation.user_id)
    assert fanfare is not None and user is not None

    with (
        patch(
            "fanfaron.services.invitations.pending_invitation",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "fanfaron.services.invitations.send_email",
            new_callable=AsyncMock,
            return_value=True,
        ),
        pytest.raises(ApiError) as raised,
    ):
        await invite(async_session, fakeredis.aioredis.FakeRedis(), fanfare, user.email)

    assert raised.value.status_code == 400
    assert raised.value.code == "already_member"
