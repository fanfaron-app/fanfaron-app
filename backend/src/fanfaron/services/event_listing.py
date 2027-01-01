"""Shared pieces of the event lists: periods, page sizes, filters, answers."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import ColumnElement, and_, func, or_, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.cursors import decode_time_cursor
from fanfaron.hidden_events import WITH_HIDDEN_EVENTS, drafts_for
from fanfaron.models import Attendance, ConfirmationStatus, Event, EventType, Musician
from fanfaron.services.event_dates import (
    ended_list_clause,
    imminent_clause,
    past_list_clause,
    upcoming_list_clause,
)


class EventFilter(StrEnum):
    UPCOMING = "upcoming"
    PAST = "past"
    ALL = "all"
    IMMINENT = "imminent"
    """Going on, or starting within two days."""
    ENDED = "ended"
    """Over, the latest to start first. Unlike `past`, without the events going
    on."""


def period_clause(
    period: EventFilter, now: datetime, whole_groups: bool = False
) -> tuple[ColumnElement[bool] | None, bool]:
    """The events of a period, and whether its list runs forward in time. With
    `whole_groups`, as in the agenda, a group still going on is upcoming
    whole."""
    if period == EventFilter.UPCOMING:
        return upcoming_list_clause(now, whole_groups), True

    if period == EventFilter.IMMINENT:
        return imminent_clause(now), True

    if period == EventFilter.PAST:
        return past_list_clause(now), False

    if period == EventFilter.ENDED:
        return ended_list_clause(now, whole_groups), False

    return None, False


def in_period(
    stmt: SelectOfScalar[Event],
    period: EventFilter,
    now: datetime,
    cursor: str | None,
    whole_groups: bool = False,
) -> SelectOfScalar[Event]:
    """Keep the events of a period, in its order, from the cursor on. The id
    breaks ties, so the pages never swap two events at the same time."""
    where, ascending = period_clause(period, now, whole_groups)
    if where is not None:
        stmt = stmt.where(where)

    if ascending:
        stmt = stmt.order_by(col(Event.start_date).asc(), col(Event.id).asc())
    else:
        stmt = stmt.order_by(col(Event.start_date).desc(), col(Event.id).desc())

    if not cursor:
        return stmt

    after = decode_time_cursor(cursor)
    sort_key = tuple_(col(Event.start_date), col(Event.id))
    return stmt.where(sort_key > after if ascending else sort_key < after)


THROUGH_MAX = 500
"""The most events a first page may hold to reach the event asked for."""


def _through_id(through: str | None) -> UUID | None:
    """The event a first page must reach. A link may carry a broken id: the
    list then opens as usual."""
    try:
        return UUID(through) if through else None
    except ValueError:
        return None


def _count_of(stmt: SelectOfScalar[Event]) -> SelectOfScalar[int]:
    """Count the events of a list, which may hold hidden ones."""
    return (
        select(func.count())
        .select_from(stmt.order_by(None).subquery())
        .execution_options(**stmt.get_execution_options())
    )


async def reaching_limit(
    session: AsyncSession,
    stmt: SelectOfScalar[Event],
    period: EventFilter,
    now: datetime,
    through: str | None,
    limit: int,
) -> int:
    """The size of a first page that reaches the event `through`, when the
    list `stmt` holds it. An event not in the list, or past THROUGH_MAX,
    leaves the page as it was."""
    event_id = _through_id(through)
    if event_id is None:
        return limit

    target = (await session.execute(stmt.where(Event.id == event_id))).scalars().first()
    if target is None:
        return limit

    _, ascending = period_clause(period, now)
    sort_key = tuple_(col(Event.start_date), col(Event.id))
    bound = (target.start_date, target.id)
    up_to = stmt.where(sort_key <= bound if ascending else sort_key >= bound)
    count = await session.scalar(_count_of(up_to))
    if count is None or count > THROUGH_MAX:
        return limit

    return max(limit, count)


def reaching_index_limit(events: list[Event], through: str | None, limit: int) -> int:
    """The size of a first page of `events` that reaches the event `through`.
    An event not in the list, or past THROUGH_MAX, leaves the page as it was."""
    event_id = _through_id(through)
    index = next((i for i, e in enumerate(events) if e.id == event_id), None)
    if index is None or index >= THROUGH_MAX:
        return limit

    return max(limit, index + 1)


async def whole_groups(
    session: AsyncSession,
    stmt: SelectOfScalar[Event],
    period: EventFilter,
    now: datetime,
    rows: list[Event],
    limit: int,
) -> tuple[list[Event], int]:
    """The rows and the size of a page of the list `stmt` that holds every event
    of the groups it reaches, up to THROUGH_MAX. `rows` is the page as fetched,
    with one row more than `limit` when more follow.

    A page that grows may reach another group, so the page grows until it
    holds every group it reaches."""
    _, ascending = period_clause(period, now)
    sort_key = tuple_(col(Event.start_date), col(Event.id))
    while len(rows) > limit:
        page = rows[:limit]
        ids = {event.group_id for event in page if event.group_id is not None}
        if not ids:
            break

        last = (page[-1].start_date, page[-1].id)
        beyond = stmt.where(
            col(Event.group_id).in_(ids),
            sort_key > last if ascending else sort_key < last,
        ).order_by(None)
        farthest = (
            (
                await session.execute(
                    beyond.order_by(col(Event.start_date).desc(), col(Event.id).desc())
                    if ascending
                    else beyond.order_by(
                        col(Event.start_date).asc(), col(Event.id).asc()
                    )
                )
            )
            .scalars()
            .first()
        )
        if farthest is None:
            break

        bound = (farthest.start_date, farthest.id)
        up_to = stmt.where(sort_key <= bound if ascending else sort_key >= bound)
        count = await session.scalar(_count_of(up_to))
        if count is None or count > THROUGH_MAX:
            break

        limit = count
        rows = list((await session.execute(stmt.limit(limit + 1))).scalars().all())

    return rows, limit


def whole_groups_index_limit(events: list[Event], start: int, limit: int) -> int:
    """The size of a page of `events` from `start` that holds every event of
    the groups it reaches, up to THROUGH_MAX."""
    end = start + limit
    while end < len(events) and end - start < THROUGH_MAX:
        ids = {e.group_id for e in events[start:end] if e.group_id is not None}
        last = max(
            (i for i in range(end, len(events)) if events[i].group_id in ids),
            default=None,
        )
        if last is None:
            break

        end = min(last + 1, start + THROUGH_MAX)

    return end - start


DELETED = "DELETED"
"""The status a list filters on to show the deleted events. It is no status of
an event: a deleted one keeps its own, to come back with."""

DRAFT = "DRAFT"
"""The status a list filters on to show the drafts. It is no status of an event
either: a draft is to confirm or confirmed."""

_DEFAULT_STATUSES = [ConfirmationStatus.PENDING, ConfirmationStatus.CONFIRMED]


def parse_statuses(raw: str | None) -> list[str]:
    """Parse a CSV string of confirmation statuses, falling back to defaults."""
    if not raw:
        return list(_DEFAULT_STATUSES)

    values = [v.strip().upper() for v in raw.split(",") if v.strip()]
    valid = {s.value for s in ConfirmationStatus}
    parsed = [v for v in values if v in valid]
    if not parsed and not {DELETED, DRAFT} & set(values):
        return list(_DEFAULT_STATUSES)

    return parsed


def hidden_clauses(raw: str | None, board_of: list[UUID]) -> list[ColumnElement[bool]]:
    """The hidden events that a CSV string of statuses asks for: the deleted
    ones, the drafts, or both. They show for the bands of `board_of` only."""
    asked = {v.strip().upper() for v in (raw or "").split(",")}
    theirs = col(Event.fanfare_id).in_(board_of)
    clauses = []
    if board_of and DELETED in asked:
        clauses.append(and_(col(Event.deleted_at).is_not(None), theirs))

    if board_of and DRAFT in asked:
        clauses.append(
            and_(col(Event.deleted_at).is_(None), col(Event.is_draft).is_(True), theirs)
        )

    return clauses


def with_hidden(
    stmt: SelectOfScalar[Event],
    raw: str | None,
    board_of: list[UUID],
    *kept: ColumnElement[bool],
) -> SelectOfScalar[Event]:
    """Keep the events that meet the conditions `kept`, and the hidden ones
    that the statuses ask for (`hidden_clauses`), whatever their own status."""
    hidden = hidden_clauses(raw, board_of)
    if not hidden:
        return stmt.where(*kept)

    return stmt.where(
        or_(
            and_(
                col(Event.deleted_at).is_(None), col(Event.is_draft).is_(False), *kept
            ),
            *hidden,
        )
    ).execution_options(**WITH_HIDDEN_EVENTS)


def with_statuses(
    stmt: SelectOfScalar[Event], raw: str | None, board_of: list[UUID]
) -> SelectOfScalar[Event]:
    """Keep the events with the statuses asked for. The hidden events show for
    the bands of `board_of` only, whatever their status is."""
    kept = col(Event.confirmation_status).in_(parse_statuses(raw))
    return with_hidden(stmt, raw, board_of, kept)


def parse_event_types(raw: str | None) -> list[str]:
    """Parse a CSV string of event types, keeping only valid enum values."""
    if not raw:
        return []

    values = [v.strip().upper() for v in raw.split(",") if v.strip()]
    valid = {t.value for t in EventType}
    return [v for v in values if v in valid]


def answer_status(attendance: Attendance | None) -> str | None:
    """The status of an answer, or None when there is no answer."""
    return attendance.status.value if attendance else None


def alternate_kind(
    attendance: Attendance | None, primary_instrument_id: UUID | None
) -> str | None:
    """The instrument of an answer, when it is not the musician's main one.

    Sent whatever the answer: the client shows it for a musician who comes,
    and changes the answer before the server replies."""
    if attendance is None or attendance.alternate_instrument is None:
        return None

    if attendance.alternate_instrument_id == primary_instrument_id:
        return None

    return attendance.alternate_instrument.kind


async def neighbour_ids(
    session: AsyncSession, fanfare_id: UUID, event: Event, musician: Musician
) -> tuple[UUID | None, UUID | None]:
    """The events just before and just after `event` in the band's agenda, as
    the musician sees it. Cancelled events are left out."""
    sort_key = tuple_(col(Event.start_date), col(Event.id))
    here = (event.start_date, event.id)
    agenda = (
        select(Event.id)
        .where(Event.fanfare_id == fanfare_id, Event.confirmation_status != "CANCELLED")
        .execution_options(**drafts_for(musician))
    )
    previous = await session.scalar(
        agenda.where(sort_key < here)
        .order_by(col(Event.start_date).desc(), col(Event.id).desc())
        .limit(1)
    )
    following = await session.scalar(
        agenda.where(sort_key > here)
        .order_by(col(Event.start_date).asc(), col(Event.id).asc())
        .limit(1)
    )
    return previous, following
