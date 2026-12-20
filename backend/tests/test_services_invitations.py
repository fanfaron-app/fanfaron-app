from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import fakeredis.aioredis
import pytest
from sqlalchemy import update
from sqlmodel import col, select

from fanfaron.errors import ApiError
from fanfaron.models import (
    Fanfare,
    Invitation,
    InvitationKind,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
)
from fanfaron.services.invitations import (
    answer_invitation,
    invite,
    invite_to_board,
    join_as_member,
    join_band,
    lapse_moment,
    send_invitation,
)
from tests.factories import (
    FanfareFactory,
    InstrumentFactory,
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
    """An invitation withdrawn by another request can no longer be declined."""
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


async def _band(session):
    """A band to invite people into."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.commit()
    return fanfare


@pytest.mark.asyncio
async def test_a_board_seat_needs_a_notified_invitee(async_session):
    """A board seat waits for an answer, so it cannot be given in silence."""
    fanfare = await _band(async_session)

    with pytest.raises(ApiError) as raised:
        await invite(
            async_session,
            fakeredis.aioredis.FakeRedis(),
            fanfare,
            "ana@example.com",
            MusicianRole.BOARD,
            notify=False,
            name="Ana",
        )

    assert raised.value.status_code == 400
    assert raised.value.code == "board_needs_consent"


@pytest.mark.parametrize(
    ("role", "days", "subject"),
    [
        (MusicianRole.MEMBER, 30, "Invitation to join {band}"),
        (MusicianRole.BOARD, 14, "Invitation to join the board of {band}"),
    ],
)
@pytest.mark.asyncio
async def test_an_invitation_lasts_less_for_a_board_seat(
    async_session, role, days, subject
):
    """The mail names the board seat and the last day to answer."""
    fanfare = await _band(async_session)

    with patch(
        "fanfaron.services.invitations.send_email",
        new_callable=AsyncMock,
        return_value=True,
    ) as mail:
        sent = await invite(
            async_session,
            fakeredis.aioredis.FakeRedis(),
            fanfare,
            "ana@example.com",
            role,
        )

    assert sent.invitation is not None
    lasts = sent.invitation.expires_at - sent.invitation.created_at
    # To the end of the last day.
    assert timedelta(days=days) <= lasts < timedelta(days=days + 1)
    assert mail.call_args[0][1] == subject.format(band=fanfare.name)
    assert "The invitation is valid until" in mail.call_args[0][2]


@pytest.mark.asyncio
async def test_a_board_seat_by_sms_says_so():
    """An invitation to the board sent by SMS says it is for the board."""
    with patch(
        "fanfaron.services.invitations.send_sms",
        new_callable=AsyncMock,
        return_value=True,
    ) as sms:
        sent = await send_invitation(
            "+33612345678",
            None,
            "Band",
            fakeredis.aioredis.FakeRedis(),
            board=True,
            valid_until=date(2027, 1, 12),
        )

    assert sent == "sms"
    assert "join the board of Band" in sms.call_args[0][1]


@pytest.mark.asyncio
async def test_an_invitation_past_its_date_cannot_be_accepted(async_session):
    """Before the sweep closes it, it already takes no answer."""
    invitation = await _invitation(
        async_session, expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )

    with pytest.raises(ApiError) as raised:
        await join_band(async_session, invitation)

    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_a_lapsed_invitation_does_not_stop_a_new_one(async_session):
    """The board can invite the person again at once: the old invitation is
    closed as expired, on the day it lapsed."""
    lapsed_on = datetime.now(UTC) - timedelta(hours=1)
    invitation = await _invitation(
        async_session, identifier="ana@example.com", expires_at=lapsed_on
    )
    fanfare = await async_session.get(Fanfare, invitation.fanfare_id)
    user = await async_session.get(User, invitation.user_id)
    assert fanfare is not None and user is not None

    with patch(
        "fanfaron.services.invitations.send_email",
        new_callable=AsyncMock,
        return_value=True,
    ):
        sent = await invite(
            async_session, fakeredis.aioredis.FakeRedis(), fanfare, user.email
        )

    await async_session.refresh(invitation)
    assert invitation.outcome == InvitationOutcome.EXPIRED
    assert invitation.resolved_at == lapsed_on
    assert sent.invitation is not None
    assert sent.invitation.id != invitation.id


def test_an_invitation_holds_all_its_last_day():
    """Sent on 13 December at 20:00 in Paris, a board seat is valid until 27
    December, all day long in Paris."""
    sent = datetime(2026, 12, 13, 19, tzinfo=UTC)

    lapses = lapse_moment(sent, MusicianRole.BOARD, ZoneInfo("Europe/Paris"))

    assert lapses == datetime(2026, 12, 27, 22, 59, 59, 999999, tzinfo=UTC)


async def _member(session):
    """A plain member of a band, and the board member who runs it."""
    fanfare = FanfareFactory()
    board_user, member_user = UserFactory(), UserFactory()
    session.add_all([fanfare, board_user, member_user])
    await session.commit()
    member = MusicianFactory(user_id=member_user.id, fanfare_id=fanfare.id)
    session.add(member)
    await session.commit()
    return member, board_user


@pytest.mark.asyncio
async def test_inviting_onto_the_board_twice_at_once_makes_one_invitation(
    async_session,
):
    """Of two requests at once, the second finds the first one's invitation
    when it tries to write its own."""
    member, board_user = await _member(async_session)
    first, created = await invite_to_board(async_session, member, board_user)
    await async_session.commit()
    assert created

    # The second request looked before the first one wrote.
    with patch(
        "fanfaron.services.invitations.pending_invitation",
        new_callable=AsyncMock,
        side_effect=[None, first],
    ):
        second, created = await invite_to_board(async_session, member, board_user)

    assert second.id == first.id
    assert not created
    rows = (await async_session.execute(select(Invitation))).scalars().all()
    assert [i.id for i in rows] == [first.id]


@pytest.mark.asyncio
async def test_joining_as_member_through_a_lapsed_invitation_fails(async_session):
    """An invitation answered or lapsed meanwhile cannot be kept waiting."""
    invitation = await _invitation(async_session, role=MusicianRole.BOARD)
    await _answered_elsewhere(async_session, invitation, InvitationOutcome.WITHDRAWN)

    with pytest.raises(ApiError) as raised:
        await join_as_member(async_session, invitation, None)

    assert raised.value.status_code == 404


@pytest.mark.asyncio
async def test_joining_as_member_keeps_the_board_invitation(async_session):
    """The instrument is taken, and the invitation turns into one onto the
    board, for the membership just made."""
    invitation = await _invitation(async_session, role=MusicianRole.BOARD)
    instrument = InstrumentFactory(fanfare_id=invitation.fanfare_id)
    async_session.add(instrument)
    await async_session.commit()

    musician = await join_as_member(async_session, invitation, instrument.id)
    await async_session.commit()

    assert musician.role == MusicianRole.MEMBER
    assert musician.primary_instrument_id == instrument.id
    assert invitation.kind == InvitationKind.BOARD
    assert invitation.musician_id == musician.id
    assert invitation.resolved_at is None
