import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from sqlmodel import select

from fanfaron import tasks
from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ActivityType,
    DailyUsage,
    Event,
    Fanfare,
    InvitationOutcome,
    OTPCode,
    OTPPurpose,
)
from tests.factories import FanfareFactory, InvitationFactory, UserFactory


@pytest.fixture
def _task_session(async_session, monkeypatch):
    """Make the periodic actor impls open the in-memory test session."""

    @asynccontextmanager
    async def fake_session():
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)


@pytest.mark.asyncio
async def test_purge_old_activities_impl_removes_stale(async_session, _task_session):
    """The job deletes feed entries past the retention period and keeps recent ones."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    old = Activity(
        fanfare_id=fanfare.id,
        type=ActivityType.PIECE_ADDED,
        payload={},
        created_at=datetime.now(UTC) - timedelta(days=400),
    )
    recent = Activity(
        fanfare_id=fanfare.id,
        type=ActivityType.PIECE_ADDED,
        payload={},
        created_at=datetime.now(UTC) - timedelta(days=10),
    )
    async_session.add_all([old, recent])
    await async_session.commit()

    await tasks.purge_old_activities_impl()

    remaining = (await async_session.execute(select(Activity))).scalars().all()
    assert [a.id for a in remaining] == [recent.id]


@pytest.mark.asyncio
async def test_record_held_events_impl_records_and_commits(
    async_session, _task_session
):
    """The job adds the confirmed events that just ended to the feed."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    now = datetime.now(UTC)
    event = Event(
        name="Gig",
        fanfare_id=fanfare.id,
        start_date=now - timedelta(hours=3),
        end_date=now - timedelta(hours=1),
        confirmation_status="CONFIRMED",
    )
    async_session.add(event)
    await async_session.commit()

    await tasks.record_held_events_impl()

    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert [(a.type, a.event_id) for a in activities] == [
        (ActivityType.EVENT_HELD, event.id)
    ]


@pytest.mark.asyncio
async def test_purge_deleted_fanfares_impl_only_takes_the_overdue(
    async_session, _task_session, caplog
):
    """The job carries out the deletions whose grace period is over."""
    grace = timedelta(days=settings.fanfare_deletion_grace_days)
    overdue = FanfareFactory(
        name="Overdue", deletion_requested_at=datetime.now(UTC) - grace - timedelta(1)
    )
    waiting = FanfareFactory(name="Waiting", deletion_requested_at=datetime.now(UTC))
    alive = FanfareFactory(name="Alive")
    async_session.add_all([overdue, waiting, alive])
    await async_session.commit()

    with caplog.at_level(logging.INFO):
        await tasks.purge_deleted_fanfares_impl()

    remaining = (await async_session.execute(select(Fanfare))).scalars().all()
    assert sorted(f.name for f in remaining) == ["Alive", "Waiting"]
    assert overdue.slug in caplog.text


@pytest.mark.asyncio
async def test_purge_expired_otps_impl_removes_expired(async_session, _task_session):
    """The job deletes expired login codes and keeps valid ones."""
    expired = OTPCode(
        identifier="a@b.co",
        code="111111",
        purpose=OTPPurpose.LOGIN,
        expires_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    valid = OTPCode(
        identifier="c@d.co",
        code="222222",
        purpose=OTPPurpose.LOGIN,
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    async_session.add_all([expired, valid])
    await async_session.commit()

    await tasks.purge_expired_otps_impl()

    remaining = (await async_session.execute(select(OTPCode))).scalars().all()
    assert [o.identifier for o in remaining] == ["c@d.co"]


@pytest.mark.asyncio
async def test_send_cover_reminders_impl_runs_the_reminders(
    async_session, _task_session, monkeypatch
):
    """The daily job runs the reminders with a Redis client, then closes it."""
    redis = fakeredis.aioredis.FakeRedis()
    monkeypatch.setattr("fanfaron.tasks.Redis.from_url", lambda _url: redis)
    with patch("fanfaron.tasks.run_cover_reminders", new_callable=AsyncMock) as run:
        await tasks.send_cover_reminders_impl()

    session, client, now = run.await_args.args
    assert (session, client) == (async_session, redis)
    assert now.tzinfo is not None


@pytest.mark.asyncio
async def test_record_daily_usage_impl_counts_the_day_before(
    async_session, _task_session
):
    """The nightly job writes the counts of the day just over."""
    await tasks.record_daily_usage_impl()

    [usage] = (await async_session.execute(select(DailyUsage))).scalars().all()
    assert usage.active_1d == 0


@pytest.mark.asyncio
async def test_run_billing_impl_runs_the_billing_job(async_session, _task_session):
    """The daily job charges and ends subscriptions with the current time."""
    with patch("fanfaron.tasks.run_billing", new_callable=AsyncMock) as run:
        await tasks.run_billing_impl()

    session, now = run.await_args.args
    assert session is async_session
    assert now.tzinfo is not None


@pytest.mark.asyncio
async def test_expire_invitations_impl_closes_the_overdue_ones(
    async_session, _task_session
):
    """A lapsed invitation is closed and keeps its identifier for the board.
    One the board no longer sees forgets it. One still running is left alone."""
    now = datetime.now(UTC)
    fanfare = FanfareFactory()
    users = [UserFactory() for _ in range(3)]
    async_session.add_all([fanfare, *users])
    await async_session.commit()

    def invitation(user, **fields):
        return InvitationFactory(
            fanfare_id=fanfare.id, user_id=user.id, identifier="x@example.com", **fields
        )

    overdue = invitation(users[0], expires_at=now - timedelta(hours=1))
    long_gone = invitation(
        users[1],
        expires_at=now - timedelta(days=31),
        resolved_at=now - timedelta(days=31),
        outcome=InvitationOutcome.EXPIRED,
    )
    running = invitation(users[2], expires_at=now + timedelta(days=1))
    async_session.add_all([overdue, long_gone, running])
    await async_session.commit()

    await tasks.expire_invitations_impl()

    for row in (overdue, long_gone, running):
        await async_session.refresh(row)

    assert overdue.outcome == InvitationOutcome.EXPIRED
    assert overdue.resolved_at == overdue.expires_at
    assert overdue.identifier == "x@example.com"
    assert long_gone.identifier is None
    assert running.resolved_at is None
