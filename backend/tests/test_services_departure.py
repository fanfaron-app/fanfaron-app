from datetime import UTC, datetime, timedelta
from uuid import uuid4

import fakeredis.aioredis
import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    AttendanceStatus,
    InvitationOutcome,
)
from fanfaron.services.account import close_account
from fanfaron.services.departure import drop_upcoming_answers
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)

NOW = datetime(2026, 11, 19, 18, 0, tzinfo=UTC)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


async def _band(session: AsyncSession):
    """A band with two members."""
    fanfare = FanfareFactory()
    leaving_user, staying_user = UserFactory(), UserFactory()
    session.add_all([fanfare, leaving_user, staying_user])
    await session.commit()
    leaving = MusicianFactory(user_id=leaving_user.id, fanfare_id=fanfare.id)
    staying = MusicianFactory(user_id=staying_user.id, fanfare_id=fanfare.id)
    session.add_all([leaving, staying])
    await session.commit()
    return fanfare, leaving_user, leaving, staying


async def _answers(session: AsyncSession, musician_id) -> set:
    """The ids of the events the musician answered."""
    rows = await session.execute(
        select(Attendance.event_id).where(Attendance.musician_id == musician_id)
    )
    return set(rows.scalars().all())


async def _events(session: AsyncSession, fanfare_id, musicians):
    """A past event, one going on, an all-day one today and an upcoming one,
    each answered by every musician given."""
    past = EventFactory(fanfare_id=fanfare_id, start_date=NOW - timedelta(days=3))
    started = EventFactory(fanfare_id=fanfare_id, start_date=NOW - timedelta(hours=1))
    today = EventFactory(
        fanfare_id=fanfare_id,
        start_date=NOW.replace(hour=0),
        all_day=True,
    )
    upcoming = EventFactory(fanfare_id=fanfare_id, start_date=NOW + timedelta(days=3))
    session.add_all([past, started, today, upcoming])
    await session.commit()
    session.add_all(
        [
            AttendanceFactory(event_id=event.id, musician_id=musician.id)
            for event in (past, started, today, upcoming)
            for musician in musicians
        ]
    )
    await session.commit()
    return past, started, today, upcoming


@pytest.mark.asyncio
async def test_leaving_drops_only_the_answers_to_come(async_session: AsyncSession):
    """The answers to the events still to come go; the past and the events
    going on keep theirs, and so does everybody else."""
    fanfare, _, leaving, staying = await _band(async_session)
    past, started, today, upcoming = await _events(
        async_session, fanfare.id, [leaving, staying]
    )

    dropped = await drop_upcoming_answers(async_session, [leaving.id], NOW)
    await async_session.commit()

    assert set(dropped) == {today.id, upcoming.id}
    assert await _answers(async_session, leaving.id) == {past.id, started.id}
    assert await _answers(async_session, staying.id) == {
        past.id,
        started.id,
        today.id,
        upcoming.id,
    }


@pytest.mark.asyncio
async def test_leaving_drops_a_pending_notice_of_the_board(
    async_session: AsyncSession,
):
    """Nobody tells a member who left that the board changed their answer to
    an event still to come."""
    fanfare, _, leaving, _ = await _band(async_session)
    past, _, _, upcoming = await _events(async_session, fanfare.id, [leaving])
    async_session.add_all(
        [
            AttendanceNotice(
                event_id=event.id,
                musician_id=leaving.id,
                status_before=AttendanceStatus.NOT_ANSWERED,
                change_id=uuid4(),
            )
            for event in (past, upcoming)
        ]
    )
    await async_session.commit()

    await drop_upcoming_answers(async_session, [leaving.id], NOW)
    await async_session.commit()

    notices = await async_session.execute(select(AttendanceNotice.event_id))
    assert set(notices.scalars().all()) == {past.id}


@pytest.mark.asyncio
async def test_closing_an_account_drops_its_answers_to_come(
    async_session: AsyncSession, fake_redis, debounced
):
    """Closing an account is leaving every band at once."""
    fanfare, leaving_user, leaving, _ = await _band(async_session)
    upcoming = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=3)
    )
    async_session.add(upcoming)
    await async_session.commit()
    async_session.add(AttendanceFactory(event_id=upcoming.id, musician_id=leaving.id))
    await async_session.commit()

    await close_account(async_session, fake_redis, leaving_user)

    assert await _answers(async_session, leaving.id) == set()
    assert debounced.queued == [
        ("evaluate_event_notification_impl", (str(upcoming.id),))
    ]


@pytest.mark.asyncio
async def test_closing_an_account_declines_its_invitations(
    async_session: AsyncSession, fake_redis, debounced
):
    """The invitations still waiting are declined, and no invitation keeps the
    address it was sent to."""
    user = UserFactory(email="ana@example.com")
    waiting_band, joined_band = FanfareFactory(), FanfareFactory()
    async_session.add_all([user, waiting_band, joined_band])
    await async_session.commit()
    waiting = InvitationFactory(
        user_id=user.id, fanfare_id=waiting_band.id, identifier="ana@example.com"
    )
    accepted = InvitationFactory(
        user_id=user.id,
        fanfare_id=joined_band.id,
        identifier="ana@example.com",
        resolved_at=datetime.now(UTC),
        outcome=InvitationOutcome.ACCEPTED,
    )
    async_session.add_all([waiting, accepted])
    await async_session.commit()

    await close_account(async_session, fake_redis, user)

    await async_session.refresh(waiting)
    await async_session.refresh(accepted)
    assert waiting.outcome == InvitationOutcome.DECLINED
    assert accepted.outcome == InvitationOutcome.ACCEPTED
    assert waiting.identifier is None
    assert accepted.identifier is None


@pytest.mark.asyncio
async def test_a_failed_commit_keeps_the_avatar_of_a_closing_account(
    async_session: AsyncSession, fake_redis, storage_dir, failing_commit
):
    """The avatar stays when the closing of the account is not saved."""
    user = UserFactory(avatar="ana.jpg")
    async_session.add(user)
    await async_session.commit()
    (storage_dir / "ana.jpg").write_bytes(b"img")
    failing_commit()

    with pytest.raises(RuntimeError):
        await close_account(async_session, fake_redis, user)

    assert (storage_dir / "ana.jpg").exists()
