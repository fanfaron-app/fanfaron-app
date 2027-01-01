"""When an event takes place: all-day events, the upcoming filter and clashes.

An all-day event stores its first and last days at 00:00 UTC. Days are cut in
UTC: the band has no time zone, and each person reads dates in their own.
"""

from datetime import UTC, datetime, time, timedelta
from typing import Literal

from fastapi import status
from sqlalchemy import ColumnElement, and_, exists, func, not_, or_, select
from sqlalchemy.orm import aliased
from sqlalchemy.orm.util import AliasedClass
from sqlmodel import col

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import ConfirmationStatus, Event

ONE_DAY = timedelta(days=1)

ConflictType = Literal["overlap", "same_day"]


def _as_utc(value: datetime) -> datetime:
    """A date in UTC. A date without a time zone is in UTC, as the database
    reads it."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


def check_dates(
    start: datetime, end: datetime | None, all_day: bool
) -> datetime | None:
    """Refuse dates that end before they start. Returns the end to store.

    A timed event that ends as it starts has no end: the form fills the end
    with the start. An all-day event may end on its first day, and its dates
    must be whole days. A time on an all-day date is refused rather than cut off: it means the client converted a day through a
    time zone, and cutting would move the event to the day before or after.
    """
    if not all_day:
        if end is not None and _as_utc(end) < _as_utc(start):
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.END_BEFORE_START,
                "The end comes before the start",
            )

        if end is not None and _as_utc(end) == _as_utc(start):
            return None

        return end

    start = _as_utc(start)
    end = _as_utc(end) if end is not None else None
    if start.time() != time(0) or (end is not None and end.time() != time(0)):
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.INVALID_ALL_DAY_DATES,
            "All-day dates must be days at 00:00 UTC",
        )

    if end is not None and end < start:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            ErrorCode.INVALID_ALL_DAY_DATES,
            "The last day comes before the first one",
        )

    return end


def upcoming_clause(now: datetime) -> ColumnElement[bool]:
    """Events not started yet; an all-day event, until its last day is over.

    What the unanswered badge counts, a departure clears and playability
    watches: an event under way is past for them. The lists keep it until it
    is over instead (`upcoming_list_clause`).
    """
    last_day = func.coalesce(Event.end_date, Event.start_date)
    return or_(
        col(Event.start_date) >= now,
        and_(Event.all_day, last_day > now - ONE_DAY),
    )


def not_over_clause(
    at: datetime, event: type[Event] | AliasedClass[Event] = Event
) -> ColumnElement[bool]:
    """Events not over at `at`: the rule of `Event.ends_at`, in SQL. `event`
    may be an alias of the table."""
    end = col(event.end_date)
    start = col(event.start_date)
    all_day = col(event.all_day).is_(True)
    timed = col(event.all_day).is_(False)
    has_end = and_(end.is_not(None), end > start)
    return or_(
        and_(all_day, func.coalesce(end, start) >= at - ONE_DAY),
        and_(timed, has_end, end >= at),
        and_(timed, ~has_end, start >= at - ONE_DAY),
    )


def group_not_over_clause(now: datetime) -> ColumnElement[bool]:
    """Events in a group that still has an event to come, not cancelled. The
    agenda shows a group whole, so its events over stay with the ones to
    come. A deleted event or a draft does not count, even in a list that shows
    them: most readers do not see it."""
    other = aliased(Event)
    return exists(
        select(other.id).where(
            col(other.group_id) == col(Event.group_id),
            col(other.confirmation_status) != ConfirmationStatus.CANCELLED,
            col(other.deleted_at).is_(None),
            col(other.is_draft).is_(False),
            not_over_clause(now, other),
        )
    )


def upcoming_list_clause(
    now: datetime, whole_groups: bool = False
) -> ColumnElement[bool]:
    """The events the "upcoming" list shows: the ones not over yet. An event
    going on is in both lists. With `whole_groups`, as in the agenda, the
    events over of a group still going on too. The attendance table and the
    clashes take each event on its own."""
    if not whole_groups:
        return not_over_clause(now)

    return or_(not_over_clause(now), group_not_over_clause(now))


def past_list_clause(now: datetime) -> ColumnElement[bool]:
    """The events the "past" list shows: the ones that have started. An event
    going on is in both lists."""
    return col(Event.start_date) < now


def ended_list_clause(now: datetime, whole_groups: bool = False) -> ColumnElement[bool]:
    """The events the agenda shows above today: the ones over. An event going
    on is only below today, with the upcoming ones. With `whole_groups`, so is
    an event over in a group still going on."""
    return not_(upcoming_list_clause(now, whole_groups))


IMMINENT_HORIZON = timedelta(days=2)


def imminent_clause(now: datetime) -> ColumnElement[bool]:
    """Events going on, or starting within two days, with a day of margin on
    each side.

    The margins cover today and tomorrow in every time zone: an all-day event
    is over at the end of its UTC day, still today further west. The client
    keeps the ones going on, today or tomorrow, where the reader is.
    """
    return and_(
        not_over_clause(now - ONE_DAY),
        col(Event.start_date) < now + IMMINENT_HORIZON,
    )


def is_upcoming(event: Event, now: datetime) -> bool:
    """The rule of `upcoming_clause` (not started yet), for an event already
    loaded."""
    if event.all_day:
        return (event.end_date or event.start_date) > now - ONE_DAY

    return event.start_date >= now


def _span(event: Event) -> tuple[datetime, datetime]:
    """The time an event takes. A timed event without an end is a single moment.

    An all-day event takes its days in full, so its span ends the day after
    its last day.
    """
    if event.all_day:
        return event.start_date, (event.end_date or event.start_date) + ONE_DAY

    if event.end_date is None or event.end_date < event.start_date:
        return event.start_date, event.start_date

    return event.start_date, event.end_date


def _meet(a: tuple[datetime, datetime], b: tuple[datetime, datetime]) -> bool:
    """Whether two spans share some time. A moment meets the span it falls in."""
    (a_start, a_end), (b_start, b_end) = a, b
    if a_start == a_end:
        return b_start <= a_start < b_end

    if b_start == b_end:
        return a_start <= b_start < a_end

    return a_start < b_end and b_start < a_end


def conflict_type(a: Event, b: Event) -> ConflictType | None:
    """How two events clash, or None when they do not.

    Two timed events overlap when both have an end and their times cross, and
    are on the same day when they start on the same UTC day. An all-day event
    overlaps anything that falls on one of its days.
    """
    if a.all_day or b.all_day:
        return "overlap" if _meet(_span(a), _span(b)) else None

    if (
        a.end_date is not None
        and b.end_date is not None
        and a.start_date < b.end_date
        and b.start_date < a.end_date
    ):
        return "overlap"

    if a.start_date.date() == b.start_date.date():
        return "same_day"

    return None
