from datetime import UTC, datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Event
from fanfaron.services.event_dates import (
    check_dates,
    conflict_type,
    ended_list_clause,
    imminent_clause,
    is_upcoming,
    not_over_clause,
    upcoming_clause,
)
from tests.factories import EventFactory, FanfareFactory

DAY = datetime(2026, 12, 5, tzinfo=UTC)
# Mid-afternoon on that day.
NOW = DAY + timedelta(hours=15)


def _all_day(first: datetime, last: datetime | None = None) -> Event:
    """An all-day event from its first to its last day."""
    return EventFactory(start_date=first, end_date=last, all_day=True)


def _timed(start: datetime, end: datetime | None = None) -> Event:
    """A timed event."""
    return EventFactory(start_date=start, end_date=end, all_day=False)


# --- check_dates ---


def test_check_dates_accepts_a_timed_event_that_does_not_end_before_it_starts():
    """A timed event with an end after its start, or with no end, is accepted
    and keeps it."""
    end = DAY + timedelta(hours=23)
    assert check_dates(DAY + timedelta(hours=20), end, all_day=False) == end
    assert check_dates(DAY + timedelta(hours=20), None, all_day=False) is None
    # 22:00 in UTC+1 is 21:00 UTC, after 20:00 UTC.
    later = (DAY + timedelta(hours=22)).replace(tzinfo=timezone(timedelta(hours=1)))
    assert check_dates(DAY + timedelta(hours=20), later, all_day=False) == later


def test_check_dates_drops_a_timed_end_at_the_start():
    """A timed event that ends as it starts has no end, in any time zone."""
    start = DAY + timedelta(hours=20)
    same = start.astimezone(timezone(timedelta(hours=1)))
    assert check_dates(start, start, all_day=False) is None
    assert check_dates(start, same, all_day=False) is None


@pytest.mark.parametrize("end", [DAY + timedelta(hours=19), DAY - timedelta(days=61)])
def test_check_dates_refuses_a_timed_end_before_the_start(end):
    """A timed event that ends before it starts is refused."""
    with pytest.raises(ApiError) as raised:
        check_dates(DAY + timedelta(hours=20), end, all_day=False)

    assert raised.value.status_code == 422
    assert raised.value.code == ErrorCode.END_BEFORE_START


def test_check_dates_accepts_whole_days():
    """Days at 00:00 UTC, with or without a last day, are accepted."""
    check_dates(DAY, None, all_day=True)
    check_dates(DAY, DAY + timedelta(days=2), all_day=True)
    check_dates(DAY.replace(tzinfo=None), None, all_day=True)
    # 01:00 in UTC+1 is 00:00 UTC.
    check_dates(DAY.astimezone(timezone(timedelta(hours=1))), None, all_day=True)


def test_check_dates_compares_dates_with_and_without_a_time_zone():
    """A date without a time zone is in UTC, so it compares with one that has."""
    check_dates(DAY, DAY.replace(tzinfo=None) + timedelta(days=1), all_day=True)
    with pytest.raises(ApiError):
        check_dates(DAY, DAY.replace(tzinfo=None) - timedelta(days=1), all_day=True)


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (DAY + timedelta(hours=20), None),
        (DAY, DAY + timedelta(days=1, minutes=1)),
        (DAY.replace(tzinfo=timezone(timedelta(hours=1))), None),
        (DAY, DAY - timedelta(days=1)),
    ],
)
def test_check_dates_refuses_dates_that_are_not_whole_days(start, end):
    """A time, a time zone or a last day before the first one is refused."""
    with pytest.raises(ApiError) as raised:
        check_dates(start, end, all_day=True)

    assert raised.value.status_code == 422
    assert raised.value.code == ErrorCode.INVALID_ALL_DAY_DATES


# --- upcoming ---


def test_is_upcoming_keeps_an_all_day_event_until_its_last_day():
    """An all-day event of today, or a residency still running, is still to
    come. A timed one of this morning is not."""
    now = NOW
    assert is_upcoming(_all_day(DAY), now)
    assert is_upcoming(_all_day(DAY - timedelta(days=1), DAY), now)
    assert not is_upcoming(_all_day(DAY - timedelta(days=1)), now)
    assert not is_upcoming(
        _all_day(DAY - timedelta(days=3), DAY - timedelta(days=1)), now
    )
    assert not is_upcoming(_timed(DAY + timedelta(hours=10)), now)
    assert is_upcoming(_timed(DAY + timedelta(hours=20)), now)


async def test_upcoming_clause_matches_is_upcoming(async_session: AsyncSession):
    """The query and the Python rule pick the same events."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    events = [
        _all_day(DAY),
        _all_day(DAY - timedelta(days=1)),
        _all_day(DAY - timedelta(days=1), DAY),
        _all_day(DAY - timedelta(days=3), DAY - timedelta(days=1)),
        _timed(DAY + timedelta(hours=10)),
        _timed(DAY + timedelta(hours=20)),
    ]
    for event in events:
        event.fanfare_id = fanfare.id

    async_session.add_all(events)
    await async_session.commit()

    now = NOW
    result = await async_session.execute(select(Event.id).where(upcoming_clause(now)))
    assert set(result.scalars().all()) == {e.id for e in events if is_upcoming(e, now)}
    assert len({e.id for e in events if is_upcoming(e, now)}) == 3


async def _add_to_band(async_session: AsyncSession, events: list[Event]) -> None:
    """Save events in a new band."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    for event in events:
        event.fanfare_id = fanfare.id

    async_session.add_all(events)
    await async_session.commit()


def _events_ending_around_now() -> list[Event]:
    """Events over and not over at NOW, of every kind."""
    return [
        _all_day(DAY),
        _all_day(DAY - timedelta(days=1)),
        _all_day(DAY - timedelta(days=2)),
        _all_day(DAY - timedelta(days=3), DAY - timedelta(days=1)),
        _timed(DAY + timedelta(hours=10), DAY + timedelta(hours=12)),
        _timed(DAY + timedelta(hours=14), DAY + timedelta(hours=17)),
        _timed(DAY + timedelta(hours=20)),
        # No end: taken to last a day.
        _timed(DAY - timedelta(hours=2)),
        _timed(DAY - timedelta(hours=12)),
        # An end before the start: taken to last a day too.
        _timed(DAY - timedelta(hours=2), DAY - timedelta(hours=5)),
        # An end at the start is no end: still on an hour later.
        _timed(NOW - timedelta(hours=1), NOW - timedelta(hours=1)),
    ]


async def test_not_over_clause_matches_ends_at(async_session: AsyncSession):
    """The query and `Event.ends_at` agree on which events are over."""
    events = _events_ending_around_now()
    await _add_to_band(async_session, events)

    result = await async_session.execute(select(Event.id).where(not_over_clause(NOW)))
    expected = {e.id for e in events if e.ends_at() >= NOW}
    assert set(result.scalars().all()) == expected
    assert len(expected) == 6


async def test_ended_list_clause_keeps_the_events_over(async_session: AsyncSession):
    """The ended list holds every event over, and none going on."""
    events = _events_ending_around_now()
    await _add_to_band(async_session, events)

    result = await async_session.execute(select(Event.id).where(ended_list_clause(NOW)))
    expected = {e.id for e in events if e.ends_at() < NOW}
    assert set(result.scalars().all()) == expected
    assert len(expected) == 5


async def test_imminent_clause_keeps_ongoing_and_next_two_days(
    async_session: AsyncSession,
):
    """Imminent: going on, or starting within two days, give or take a day."""
    ongoing = _timed(NOW - timedelta(hours=1), NOW + timedelta(hours=2))
    tomorrow = _timed(NOW + timedelta(days=1))
    in_three_days = _timed(NOW + timedelta(days=3))
    over = _timed(NOW - timedelta(days=2), NOW - timedelta(days=2) + timedelta(hours=1))
    await _add_to_band(async_session, [ongoing, tomorrow, in_three_days, over])

    result = await async_session.execute(select(Event.id).where(imminent_clause(NOW)))
    assert set(result.scalars().all()) == {ongoing.id, tomorrow.id}


# --- conflicts ---


def test_all_day_event_overlaps_a_timed_event_on_its_day():
    """A gig on the day of an all-day event overlaps it, end or not."""
    market = _all_day(DAY)
    assert conflict_type(market, _timed(DAY + timedelta(hours=20))) == "overlap"
    assert (
        conflict_type(
            _timed(DAY + timedelta(hours=20), DAY + timedelta(hours=23)), market
        )
        == "overlap"
    )


def test_all_day_event_overlaps_on_the_middle_day_of_a_range():
    """Every day of a residency counts, the middle one included."""
    residency = _all_day(DAY, DAY + timedelta(days=2))
    middle = _timed(DAY + timedelta(days=1, hours=20))
    assert conflict_type(residency, middle) == "overlap"


def test_all_day_event_does_not_clash_with_the_day_after():
    """The span of an all-day event stops at the end of its last day."""
    residency = _all_day(DAY, DAY + timedelta(days=2))
    assert conflict_type(residency, _timed(DAY + timedelta(days=3))) is None
    assert conflict_type(_timed(DAY - timedelta(hours=1)), residency) is None
    assert conflict_type(residency, _all_day(DAY + timedelta(days=3))) is None


def test_two_all_day_events_on_a_shared_day_overlap():
    """Two all-day events overlap when they share a day."""
    assert (
        conflict_type(
            _all_day(DAY, DAY + timedelta(days=2)),
            _all_day(DAY + timedelta(days=2)),
        )
        == "overlap"
    )


def test_all_day_event_and_a_timed_event_crossing_midnight():
    """A timed event that starts the day before and ends on the day overlaps."""
    night = _timed(DAY - timedelta(hours=2), DAY + timedelta(hours=1))
    assert conflict_type(_all_day(DAY), night) == "overlap"


def test_all_day_event_and_a_timed_event_with_an_end_before_its_start():
    """A typo end makes the timed event a single moment."""
    typo = _timed(DAY + timedelta(hours=20), DAY + timedelta(hours=1))
    assert conflict_type(_all_day(DAY), typo) == "overlap"


def test_timed_events_keep_their_rules():
    """Crossing times overlap, the same day without crossing is same_day."""
    morning = _timed(DAY + timedelta(hours=8), DAY + timedelta(hours=10))
    late_morning = _timed(DAY + timedelta(hours=9), DAY + timedelta(hours=11))
    evening = _timed(DAY + timedelta(hours=20))
    tomorrow = _timed(DAY + timedelta(days=1, hours=8))
    assert conflict_type(morning, late_morning) == "overlap"
    assert conflict_type(morning, evening) == "same_day"
    assert conflict_type(morning, tomorrow) is None


# --- has_ended ---


def test_all_day_event_ends_with_its_last_day():
    """An all-day event is over once its last day is."""
    today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    assert not _all_day(yesterday, today).has_ended()
    assert _all_day(yesterday - timedelta(days=1), yesterday).has_ended()
    assert not _all_day(today).has_ended()
    assert _all_day(yesterday).has_ended()
