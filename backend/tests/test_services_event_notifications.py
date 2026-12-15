from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4

import pytest
from dramatiq.brokers.redis import RedisBroker
from dramatiq.brokers.stub import StubBroker
from sqlalchemy import text
from sqlmodel import select

from fanfaron import tasks
from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ActivityType,
    ActivityVisibility,
    AttendanceNotice,
    AttendanceStatus,
    MusicianRole,
)
from fanfaron.services.event_notifications import (
    run_attendance_check,
    run_event_notification_check,
    run_event_status_check,
)
from fanfaron.services.member_notifications import run_role_check
from fanfaron.services.playability import compute_playability, is_complete
from fanfaron.tasks import _build_broker, evaluate_event_notification_impl
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    FanfareFactory,
    InstrumentFactory,
    MusicianFactory,
    PupitreFactory,
    UserFactory,
)


async def _make_event(
    session,
    *,
    start_offset_days=7,
    minimum=1,
    attendance_status=None,
):
    """Set up a fanfare with one pupitre and a future event, optionally with a response."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.flush()
    instrument = InstrumentFactory(fanfare_id=fanfare.id, kind="TRUMPET")
    session.add(instrument)
    await session.flush()
    pupitre = PupitreFactory(
        fanfare_id=fanfare.id, instrument_id=instrument.id, minimum_required=minimum
    )
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
    )
    session.add_all([pupitre, musician])
    await session.flush()
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + timedelta(days=start_offset_days),
    )
    session.add(event)
    await session.flush()
    if attendance_status is not None:
        session.add(
            AttendanceFactory(
                event_id=event.id, musician_id=musician.id, status=attendance_status
            )
        )
    await session.commit()
    return fanfare, event, musician


async def _activities_for(session, event_id):
    result = await session.execute(
        select(Activity).where(Activity.event_id == event_id)
    )
    return list(result.scalars().all())


@pytest.mark.asyncio
async def test_playability_flip_to_unplayable(async_session):
    _, event, _ = await _make_event(async_session, attendance_status=None)
    event.notified_complete = True
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    acts = await _activities_for(async_session, event.id)
    assert len(acts) == 1
    assert acts[0].type == ActivityType.EVENT_BECAME_UNPLAYABLE
    assert acts[0].visibility == ActivityVisibility.BOARD
    assert acts[0].actor_id is None
    await async_session.refresh(event)
    assert event.notified_complete is False


@pytest.mark.asyncio
async def test_playability_flip_to_playable(async_session):
    _, event, _ = await _make_event(
        async_session, attendance_status=AttendanceStatus.PRESENT
    )
    event.notified_complete = False
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    acts = await _activities_for(async_session, event.id)
    assert len(acts) == 1
    assert acts[0].type == ActivityType.EVENT_BECAME_PLAYABLE
    await async_session.refresh(event)
    assert event.notified_complete is True


@pytest.mark.asyncio
async def test_playability_no_change_is_silent(async_session):
    _, event, _ = await _make_event(async_session, attendance_status=None)
    event.notified_complete = False
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    assert await _activities_for(async_session, event.id) == []


@pytest.mark.asyncio
async def test_playability_past_event_skipped(async_session):
    _, event, _ = await _make_event(
        async_session, start_offset_days=-7, attendance_status=None
    )
    event.notified_complete = True
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    assert await _activities_for(async_session, event.id) == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("was_complete", "expected"),
    [(True, [ActivityType.EVENT_BECAME_UNPLAYABLE]), (False, [])],
)
async def test_playability_uncertain_counts_as_incomplete(
    async_session, was_complete, expected
):
    """A desk filled only by "maybe" answers is not complete."""
    _, event, _ = await _make_event(
        async_session, attendance_status=AttendanceStatus.MAYBE
    )
    event.notified_complete = was_complete
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    acts = await _activities_for(async_session, event.id)
    assert [a.type for a in acts] == expected


def test_band_without_required_desks_is_complete():
    """A band that sets no minimum per desk is always complete."""
    assert is_complete(None) is True


@pytest.mark.asyncio
async def test_fanout_board_plus_non_board_organizer(async_session):
    fanfare, event, _ = await _make_event(async_session, attendance_status=None)
    event.notified_complete = True
    board_user = UserFactory()
    nb_user = UserFactory()
    async_session.add_all([board_user, nb_user])
    await async_session.flush()
    board_org = MusicianFactory(
        role=MusicianRole.BOARD,
        user_id=board_user.id,
        fanfare_id=fanfare.id,
    )
    nb_org = MusicianFactory(user_id=nb_user.id, fanfare_id=fanfare.id)
    async_session.add_all([board_org, nb_org])
    await async_session.flush()
    async_session.add_all(
        [
            EventOrganizerFactory(event_id=event.id, musician_id=board_org.id),
            EventOrganizerFactory(event_id=event.id, musician_id=nb_org.id),
        ]
    )
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    acts = await _activities_for(async_session, event.id)
    board_acts = [a for a in acts if a.visibility == ActivityVisibility.BOARD]
    user_acts = [a for a in acts if a.visibility == ActivityVisibility.USER]
    assert len(board_acts) == 1
    # Only the non-board organizer gets a personal copy; the board one is covered
    # by the BOARD activity.
    assert len(user_acts) == 1
    assert user_acts[0].visible_to_user_id == nb_user.id


@pytest.mark.asyncio
async def test_unknown_event_is_noop(async_session):
    await run_event_notification_check(async_session, uuid4())
    assert await _activities_for(async_session, uuid4()) == []


def test_compute_playability_without_pupitres_is_none():
    assert compute_playability([], []) is None


@pytest.mark.asyncio
async def test_actor_impl_opens_a_session(async_session, monkeypatch):
    @asynccontextmanager
    async def fake_session():
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    # Unknown id: exercises the glue (session open + dispatch) without side effects.
    await evaluate_event_notification_impl(str(uuid4()))


def test_broker_is_stub_under_tests():
    assert isinstance(tasks.broker, StubBroker)


def test_build_broker_uses_redis_outside_tests(monkeypatch):
    monkeypatch.setattr(settings, "testing", False)
    assert isinstance(_build_broker(), RedisBroker)


@pytest.mark.asyncio
async def test_playability_disabled_is_noop(async_session):
    """A task still in flight when the band switched playability off does nothing."""
    fanfare, event, _ = await _make_event(async_session, attendance_status=None)
    event.notified_complete = True
    fanfare.playability_enabled = False
    await async_session.commit()

    await run_event_notification_check(async_session, event.id)

    assert await _activities_for(async_session, event.id) == []
    await async_session.refresh(event)
    assert event.notified_complete is True


@pytest.mark.asyncio
async def test_debounced_actor_impls_open_a_session(async_session, monkeypatch):
    """Each delayed check opens its own session; unknown ids leave nothing to do."""

    @asynccontextmanager
    async def fake_session():
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    await tasks.evaluate_event_status_impl(str(uuid4()), str(uuid4()), str(uuid4()))
    await tasks.evaluate_attendance_impl(
        str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())
    )
    await tasks.evaluate_role_impl(str(uuid4()), str(uuid4()), str(uuid4()), "board")


def test_schedule_debounced_survives_an_unreachable_broker(monkeypatch, caplog):
    """A broker hiccup never fails the request that queued the check."""

    def explode(**kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr(tasks.evaluate_role, "send_with_options", explode)

    tasks.schedule_debounced(tasks.evaluate_role, "musician", "change", "actor", "self")

    assert "Failed to enqueue evaluate_role_impl" in caplog.text


@pytest.mark.asyncio
async def test_status_check_without_a_waiting_change_does_nothing(async_session):
    """A check whose change was already announced, by an earlier one, stops."""
    _, event, _ = await _make_event(async_session)

    await run_event_status_check(async_session, event.id, uuid4(), uuid4())

    activities = (await async_session.execute(select(Activity))).scalars().all()
    assert activities == []


def test_attendance_notice_reads_as_the_answer_before():
    """The backoffice shows the answer the musician gave before the change."""
    event_id, musician_id = uuid4(), uuid4()
    notice = AttendanceNotice(
        event_id=event_id,
        musician_id=musician_id,
        status_before=AttendanceStatus.PRESENT,
        change_id=uuid4(),
    )
    assert str(notice) == AttendanceStatus.PRESENT


def _race_after_read(monkeypatch, session, method, sql, **params):
    """Commit a newer change right after the check reads, as an edit landing
    between its read and its write would. Raw SQL, so what the check read
    stays as it was."""
    original = getattr(session, method)

    async def read_then_race(*args, **kwargs):
        """Read as asked, then let the newer change land, once."""
        monkeypatch.setattr(session, method, original)
        found = await original(*args, **kwargs)
        await session.execute(text(sql), params)
        await session.commit()
        return found

    monkeypatch.setattr(session, method, read_then_race)


async def _stored(session, sql, **params):
    """Read one id straight from the database.

    SQLite hands back the 32 hex digits it stores, PostgreSQL a UUID.
    """
    return UUID(str((await session.execute(text(sql), params)).scalar_one()))


@pytest.mark.asyncio
async def test_status_check_leaves_a_newer_change_to_its_own_check(
    async_session, monkeypatch
):
    """A change committed after the check read the event keeps its marker,
    so the check it queued still finds it waiting."""
    _, event, _ = await _make_event(async_session)
    event_id, first, newer = event.id, uuid4(), uuid4()
    event.status_before_change = "PENDING"
    event.status_change_id = first
    event.confirmation_status = "CONFIRMED"
    await async_session.commit()
    _race_after_read(
        monkeypatch,
        async_session,
        "get",
        "UPDATE event SET status_change_id = :newer WHERE id = :id",
        newer=newer.hex,
        id=event_id.hex,
    )

    with patch(
        "fanfaron.services.event_notifications.notify_event_confirmed",
        new_callable=AsyncMock,
    ) as notify:
        await run_event_status_check(async_session, event_id, first, uuid4())

    notify.assert_not_awaited()
    assert (
        await _stored(
            async_session,
            "SELECT status_change_id FROM event WHERE id = :id",
            id=event_id.hex,
        )
        == newer
    )


@pytest.mark.asyncio
async def test_attendance_check_leaves_a_newer_change_to_its_own_check(
    async_session, monkeypatch
):
    _, event, musician = await _make_event(async_session)
    event_id, musician_id, first, newer = event.id, musician.id, uuid4(), uuid4()
    async_session.add(
        AttendanceNotice(
            event_id=event_id,
            musician_id=musician_id,
            status_before=AttendanceStatus.PRESENT,
            change_id=first,
        )
    )
    await async_session.commit()
    _race_after_read(
        monkeypatch,
        async_session,
        "get",
        "UPDATE attendance_notice SET change_id = :newer",
        newer=newer.hex,
    )

    with patch(
        "fanfaron.services.event_notifications.notify_board_attendance_set",
        new_callable=AsyncMock,
    ) as notify:
        await run_attendance_check(async_session, event_id, musician_id, first, uuid4())

    notify.assert_not_awaited()
    assert (
        await _stored(async_session, "SELECT change_id FROM attendance_notice") == newer
    )


@pytest.mark.asyncio
async def test_role_check_leaves_a_newer_change_to_its_own_check(
    async_session, monkeypatch
):
    _, _, musician = await _make_event(async_session)
    musician_id, first, newer = musician.id, uuid4(), uuid4()
    musician.role_before_change = MusicianRole.MEMBER
    musician.role_change_id = first
    musician.role = MusicianRole.GUEST
    await async_session.commit()
    _race_after_read(
        monkeypatch,
        async_session,
        "execute",
        "UPDATE musician SET role_change_id = :newer WHERE id = :id",
        newer=newer.hex,
        id=musician_id.hex,
    )

    with patch(
        "fanfaron.services.member_notifications.notify_musician_role_changed",
        new_callable=AsyncMock,
    ) as notify:
        await run_role_check(async_session, musician_id, first, uuid4(), by_self=False)

    notify.assert_not_awaited()
    assert (
        await _stored(
            async_session,
            "SELECT role_change_id FROM musician WHERE id = :id",
            id=musician_id.hex,
        )
        == newer
    )


# The status and role checks below stay for one release, for the checks queued
# before the held notifications. Their tests go with them.


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("days", "before", "now", "sent"),
    [
        (7, "PENDING", "CANCELLED", "cancelled"),
        (7, "PENDING", "CONFIRMED", "confirmed"),
        (7, "PENDING", "PENDING", None),
        (7, "CONFIRMED", "PENDING", None),
        (-7, "PENDING", "CANCELLED", None),
    ],
)
async def test_a_status_check_queued_before_the_held_notifications_still_runs(
    async_session, days, before, now, sent
):
    _, event, musician = await _make_event(async_session, start_offset_days=days)
    change = uuid4()
    event.status_before_change = before
    event.status_change_id = change
    event.confirmation_status = now
    await async_session.commit()

    with (
        patch(
            "fanfaron.services.event_notifications.notify_event_cancelled",
            new_callable=AsyncMock,
        ) as cancelled,
        patch(
            "fanfaron.services.event_notifications.notify_event_confirmed",
            new_callable=AsyncMock,
        ) as confirmed,
    ):
        await run_event_status_check(async_session, event.id, change, musician.user_id)

    assert (cancelled.await_count, confirmed.await_count) == (
        sent == "cancelled",
        sent == "confirmed",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("now", "by_self", "left", "sent"),
    [
        (MusicianRole.GUEST, True, False, "board"),
        (MusicianRole.GUEST, False, False, "member"),
        (MusicianRole.BOARD, False, False, "member"),
        (MusicianRole.GUEST, False, True, None),
        (MusicianRole.MEMBER, False, False, None),
    ],
)
async def test_a_role_check_queued_before_the_held_notifications_still_runs(
    async_session, now, by_self, left, sent
):
    _, _, musician = await _make_event(async_session)
    change = uuid4()
    musician.role_before_change = MusicianRole.MEMBER
    musician.role_change_id = change
    musician.role = now
    musician.left_at = datetime.now(UTC) if left else None
    await async_session.commit()

    with (
        patch(
            "fanfaron.services.member_notifications.notify_board_own_role_changed",
            new_callable=AsyncMock,
        ) as board,
        patch(
            "fanfaron.services.member_notifications.notify_musician_role_changed",
            new_callable=AsyncMock,
        ) as member,
    ):
        await run_role_check(
            async_session, musician.id, change, musician.user_id, by_self=by_self
        )

    assert (board.await_count, member.await_count) == (
        sent == "board",
        sent == "member",
    )
