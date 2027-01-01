"""The lists across every band of the signed-in user: the "all" scope."""

from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from sqlalchemy import and_, case, func, or_, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.cursors import (
    decode_id_cursor,
    decode_index_cursor,
    decode_time_cursor,
    decode_title_cursor,
    encode_index_cursor,
    encode_time_cursor,
    encode_title_cursor,
)
from fanfaron.deleted_events import WITH_DELETED_EVENTS
from fanfaron.models import (
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    ConfirmationStatus,
    Event,
    Expense,
    ExpenseStatus,
    Fanfare,
    Musician,
    Piece,
    Setlist,
    User,
    feature_available,
)
from fanfaron.models.base import EventType
from fanfaron.routers.activity import ActivityFeedResponse
from fanfaron.routers.announcements import AnnouncementSummaryResponse
from fanfaron.routers.dependencies import (
    DbSession,
    IdentifiedUser,
)
from fanfaron.routers.event_schemas import (
    THROUGH_DESCRIPTION,
    ConflictResponse,
    EventRowResponse,
    group_ref,
)
from fanfaron.routers.expenses import (
    ExpenseByEventResponse,
    ExpenseByMusicianResponse,
    ExpenseResponse,
    _expense_query,
    _parse_expense_statuses,
    _serialize_expense,
    by_event_fields,
    by_event_query,
)
from fanfaron.routers.piece_schemas import PieceSummaryResponse
from fanfaron.routers.setlists import (
    SetlistResponse,
    _setlist_query,
    setlist_timing,
)
from fanfaron.schemas import DocModel
from fanfaron.services.activity import (
    count_unseen,
    list_activity,
    mark_seen,
    serialize_feed,
)
from fanfaron.services.event_dates import (
    conflict_type,
    imminent_clause,
    past_list_clause,
    upcoming_clause,
    upcoming_list_clause,
)
from fanfaron.services.event_groups import groups_of
from fanfaron.services.event_listing import (
    EventFilter,
    alternate_kind,
    answer_status,
    asks_for_deleted,
    in_period,
    parse_event_types,
    parse_statuses,
    reaching_index_limit,
    reaching_limit,
    whole_groups,
    whole_groups_index_limit,
    with_statuses,
)
from fanfaron.services.expense_sums import (
    pending_count,
    pending_due,
    pending_total,
    with_category,
)
from fanfaron.services.pieces import piece_query
from fanfaron.services.roster import band_access_clauses, has_left, on_roster_clauses
from fanfaron.services.search import title_matches
from fanfaron.services.storage import logo_url
from fanfaron.services.visibility import (
    display_name,
    visible_avatar,
    visible_identity,
    visible_name,
)

# Under /api/auth with the session routes, so the URLs stay where clients
# already call them.
router = APIRouter(prefix="/api/auth", tags=["auth"])


class FanfareContextResponse(DocModel):
    """Which band a row belongs to.

    Every aggregated row carries this: the route no longer names a band, so a
    reader cannot tell where a row comes from without it.
    """

    fanfare_name: str
    fanfare_slug: str
    fanfare_logo: str | None


class AggregatedConflictResponse(ConflictResponse):
    """A clash as the aggregated view reports it. The same fields as a band's
    list, under a name of its own in the API schema."""


class MyEventResponse(EventRowResponse, FanfareContextResponse):
    """An event, from the reader's whole-life view: a row, its band, and what
    clashes with it in the reader's other bands."""

    conflicts: list[AggregatedConflictResponse]


class MyEventListResponse(DocModel):
    """One page of events across every band the reader plays in."""

    items: list[MyEventResponse]
    next_cursor: str | None


class MyAnnouncementResponse(AnnouncementSummaryResponse, FanfareContextResponse):
    """An announcement, from the aggregated view."""


class MyPieceResponse(PieceSummaryResponse, FanfareContextResponse):
    """A tune, from the aggregated library."""


class MyPieceListResponse(DocModel):
    """One page of the aggregated library."""

    items: list[MyPieceResponse]
    next_cursor: str | None


class MyExpenseByMusicianResponse(ExpenseByMusicianResponse, FanfareContextResponse):
    """What one member is owed, in one named band."""


class MyExpenseByEventResponse(ExpenseByEventResponse, FanfareContextResponse):
    """What one event cost, in one named band."""


class MyExpenseByMusicianListResponse(DocModel):
    """The per-person reimbursement view across the bands the reader chairs."""

    items: list[MyExpenseByMusicianResponse]
    next_offset: int | None


class MyExpenseByEventListResponse(DocModel):
    """The per-event reimbursement view across the bands the reader chairs."""

    items: list[MyExpenseByEventResponse]
    next_offset: int | None


class BadgeCountsResponse(DocModel):
    """What is waiting for the reader in one band."""

    unanswered_events: int
    unread_announcements: int
    pending_expenses: int
    """Board only: nobody else acts on a claim, so it is zero for a member."""

    unseen_activity: int


async def _ended_page(
    session: DbSession,
    fanfare_ids: list[UUID],
    board_of: list[UUID],
    status: str | None,
    types: list[str],
    cursor: str | None,
    limit: int,
    through: str | None,
) -> tuple[list[Event], str | None]:
    """A page of the events over in the bands, the latest first, and the
    cursor of the next page. A first page reaches the event `through`. The
    deleted events show for the bands of `board_of`."""
    stmt = with_statuses(
        select(Event).where(col(Event.fanfare_id).in_(fanfare_ids)), status, board_of
    )
    if types:
        stmt = stmt.where(col(Event.event_type).in_(types))

    now = datetime.now(UTC)
    stmt = in_period(stmt, EventFilter.ENDED, now, cursor, whole_groups=True)
    if not cursor:
        limit = await reaching_limit(
            session, stmt, EventFilter.ENDED, now, through, limit
        )

    rows = list((await session.execute(stmt.limit(limit + 1))).scalars().all())
    rows, limit = await whole_groups(session, stmt, EventFilter.ENDED, now, rows, limit)
    page = rows[:limit]
    if len(rows) <= limit:
        return page, None

    return page, encode_time_cursor(page[-1].start_date, page[-1].id)


def _period_query(
    fanfare_ids: list[UUID], filter: EventFilter, now: datetime
) -> SelectOfScalar[Event]:
    """Every event of the bands in the period of a list that is not over yet."""
    stmt = select(Event).where(col(Event.fanfare_id).in_(fanfare_ids))
    # The id breaks ties, as in a band's list: two events at the same time keep
    # one order, so the pages and the swipe through them never swap them.
    if filter == EventFilter.PAST:
        return stmt.where(past_list_clause(now)).order_by(
            col(Event.start_date).desc(), col(Event.id).desc()
        )

    if filter == EventFilter.IMMINENT:
        return stmt.where(imminent_clause(now)).order_by(
            col(Event.start_date).asc(), col(Event.id).asc()
        )

    return stmt.where(upcoming_list_clause(now, whole_groups=True)).order_by(
        col(Event.start_date).asc(), col(Event.id).asc()
    )


def _cross_band_clashes(
    events: list[Event], active_events: list[Event]
) -> dict[UUID, list[tuple[Event, str]]]:
    """The clashes of each active event with the active events of other bands."""
    active_ids = {e.id for e in active_events}
    clashes: dict[UUID, list[tuple[Event, str]]] = {}
    for event in events:
        if event.id not in active_ids:
            continue

        found: list[tuple[Event, str]] = [
            (other, clash)
            for other in active_events
            if other.fanfare_id != event.fanfare_id
            and (clash := conflict_type(event, other)) is not None
        ]
        if found:
            clashes[event.id] = found

    return clashes


@router.get(
    "/events",
    summary="List upcoming events across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_events(
    user: IdentifiedUser,
    session: DbSession,
    filter: EventFilter = EventFilter.UPCOMING,
    status: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    through: Annotated[str | None, Query(description=THROUGH_DESCRIPTION)] = None,
) -> MyEventListResponse:
    """List events across the bands the user is on the line-up of.

    Conflicts are detected on the full non-cancelled upcoming set so filtering
    the displayed statuses/types never hides a real clash; past events are not
    conflict-checked.
    """
    # Validate cursor early so invalid cursors always fail. The ended events
    # page by their dates instead, which `in_period` reads.
    ended = filter == EventFilter.ENDED
    start = decode_index_cursor(cursor) if cursor and not ended else 0

    statuses = parse_statuses(status)
    types = parse_event_types(event_type)
    is_past = filter == EventFilter.PAST

    # 1. Get the line-ups the user belongs to, with their fanfares
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()

    # Exclude fanfares pending deletion or with the events section disabled.
    musicians = [
        m
        for m in musicians
        if _in_aggregate(m) and feature_available(m.fanfare, "events")
    ]
    if not musicians:
        return MyEventListResponse(items=[], next_cursor=None)

    fanfare_ids = [m.fanfare_id for m in musicians]
    musician_ids = [m.id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    board_of = [m.fanfare_id for m in musicians if m.is_board]

    clashes: dict[UUID, list[tuple[Event, str]]] = {}
    if ended:
        # An event over clashes with nothing: the page comes straight from the
        # database, filtered there.
        page_events, next_cursor = await _ended_page(
            session, fanfare_ids, board_of, status, types, cursor, limit, through
        )
    else:
        # 2. Load every event in the period (all statuses) so cancelled ones can be
        #    displayed on demand while conflict detection still sees the full set.
        now = datetime.now(UTC)
        stmt = _period_query(fanfare_ids, filter, now)
        if board_of and asks_for_deleted(status):
            stmt = stmt.where(
                or_(
                    col(Event.deleted_at).is_(None),
                    col(Event.fanfare_id).in_(board_of),
                )
            ).execution_options(**WITH_DELETED_EVENTS)

        period_events = list((await session.execute(stmt)).scalars().all())

        if not period_events:
            return MyEventListResponse(items=[], next_cursor=None)

        # 3. Cross-fanfare conflicts, for the events not over: in the past list,
        #    the ones going on, which the upcoming list shows too. They clash with
        #    any event not over, so the past list reads those apart.
        if is_past:
            not_over = list(
                (
                    await session.execute(
                        select(Event).where(
                            col(Event.fanfare_id).in_(fanfare_ids),
                            upcoming_list_clause(now),
                        )
                    )
                )
                .scalars()
                .all()
            )
        else:
            not_over = period_events

        # The upcoming list holds the events over of a group going on: they
        # clash with nothing.
        active_events = [
            e
            for e in not_over
            if e.deleted_at is None
            and e.confirmation_status != ConfirmationStatus.CANCELLED
            and (filter != EventFilter.UPCOMING or not e.has_ended())
        ]
        clashes = _cross_band_clashes(period_events, active_events)

        # 4. Filter the displayed set by status and type, then paginate by offset.
        display_events = [
            e
            for e in period_events
            if (e.deleted_at is not None or e.confirmation_status in statuses)
            and (not types or e.event_type in types)
        ]
        if start == 0:
            limit = reaching_index_limit(display_events, through, limit)

        limit = whole_groups_index_limit(display_events, start, limit)
        page_events = display_events[start : start + limit]

        next_cursor = None
        if start + limit < len(display_events):
            next_cursor = encode_index_cursor(start + limit)

    # 5. Attendances for the page's events and for the events they clash with.
    page_ids = [e.id for e in page_events]
    answered_ids = set(page_ids) | {
        other.id for e in page_events for other, _ in clashes.get(e.id, [])
    }
    my_answers: dict[UUID, Attendance] = {}
    if page_ids:
        att_result = await session.execute(
            select(Attendance)
            .where(
                col(Attendance.event_id).in_(answered_ids),
                col(Attendance.musician_id).in_(musician_ids),
            )
            .options(selectinload(Attendance.alternate_instrument))
        )
        my_answers = {att.event_id: att for att in att_result.scalars().all()}

    primary_by_fanfare = {m.fanfare_id: m.primary_instrument_id for m in musicians}
    clashing = [other for e in page_events for other, _ in clashes.get(e.id, [])]
    groups = await groups_of(session, [*page_events, *clashing])

    def conflicts_of(event: Event) -> list[AggregatedConflictResponse]:
        """The clashes of a page event, as the response shows them."""
        return [
            AggregatedConflictResponse(
                type=clash,
                event_name=other.name,
                event_type=EventType(other.event_type) if other.event_type else None,
                event_group_name=groups[other.group_id].name
                if other.group_id in groups
                else None,
                event_id=other.id,
                fanfare_name=fanfare_by_id[other.fanfare_id].name,
                fanfare_slug=fanfare_by_id[other.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[other.fanfare_id].logo),
                confirmation_status=ConfirmationStatus(other.confirmation_status),
                start_date=other.start_date,
                end_date=other.end_date,
                all_day=other.all_day,
                my_status=answer_status(my_answers.get(other.id)),
            )
            for other, clash in clashes.get(event.id, [])
        ]

    return MyEventListResponse(
        items=[
            MyEventResponse(
                id=e.id,
                name=e.name,
                start_date=e.start_date,
                end_date=e.end_date,
                all_day=e.all_day,
                ends_at=e.ends_at(),
                location=e.location,
                gps_lat=e.gps_lat,
                gps_lon=e.gps_lon,
                event_type=EventType(e.event_type) if e.event_type else None,
                confirmation_status=ConfirmationStatus(e.confirmation_status),
                my_status=answer_status(my_answers.get(e.id)),
                my_alternate_instrument_kind=alternate_kind(
                    my_answers.get(e.id), primary_by_fanfare[e.fanfare_id]
                ),
                fanfare_name=fanfare_by_id[e.fanfare_id].name,
                fanfare_slug=fanfare_by_id[e.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[e.fanfare_id].logo),
                group=group_ref(e, groups),
                deleted_at=e.deleted_at,
                conflicts=conflicts_of(e),
            )
            for e in page_events
        ],
        next_cursor=next_cursor,
    )


@router.get(
    "/announcements",
    summary="List recent announcements across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_announcements(
    user: IdentifiedUser,
    session: DbSession,
) -> list[MyAnnouncementResponse]:
    """List recent announcements across the bands the user is on the line-up of."""
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()

    musicians = [
        m
        for m in musicians
        if _in_aggregate(m) and feature_available(m.fanfare, "announcements")
    ]
    if not musicians:
        return []

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    board_fanfare_ids = {m.fanfare_id for m in musicians if m.is_board}

    result = await session.execute(
        select(Announcement)
        .where(col(Announcement.fanfare_id).in_(fanfare_ids))
        .order_by(col(Announcement.created_at).desc())
        .options(
            selectinload(Announcement.author).selectinload(Musician.user),
        )
    )
    announcements = result.scalars().all()

    items: list[MyAnnouncementResponse] = []
    for a in announcements:
        author = a.author
        name = visible_name(author)
        fanfare = fanfare_by_id[a.fanfare_id]
        author_email, author_phone, avatar = (
            visible_identity(
                author,
                viewer_is_board=a.fanfare_id in board_fanfare_ids,
                viewer_user_id=user.id,
            )
            if author is not None
            else (None, None, None)
        )
        items.append(
            MyAnnouncementResponse(
                id=a.id,
                title=a.title,
                content=a.content,
                author_name=name,
                author_avatar=avatar,
                author_email=author_email,
                author_phone=author_phone,
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
                created_at=a.created_at,
            )
        )

    return items


def _in_aggregate(musician: Musician) -> bool:
    """Whether a band shows in the all-bands views: one not on its way out. The
    demo band shows too, so that a musician of one band sees what these views
    do."""
    return not musician.fanfare.deletion_requested_at


async def _active_memberships(
    user: User, session: AsyncSession, section: str | None = None
) -> list[Musician]:
    """Line-up memberships whose fanfare isn't pending deletion.

    Feeds the aggregated scope, which only aggregates the bands the user plays
    in — a guest reads their band one at a time. When a section is given, bands
    that disabled it are dropped too.
    """
    result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = result.scalars().all()
    return [
        m
        for m in musicians
        if _in_aggregate(m)
        and (section is None or feature_available(m.fanfare, section))
    ]


@router.get(
    "/pieces",
    summary="List sheet music across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_pieces(
    user: IdentifiedUser,
    session: DbSession,
    search: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> MyPieceListResponse:
    """List pieces across the bands the user is on the line-up of, alphabetically.

    `active` filters on whether the bands still play them, as for one band.
    """
    musicians = await _active_memberships(user, session, "partitions")
    if not musicians:
        return MyPieceListResponse(items=[], next_cursor=None)

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    conditions: list[Any] = [col(Piece.fanfare_id).in_(fanfare_ids)]
    if search:
        # The same search as a band's list.
        conditions.append(title_matches(search))

    if active is not None:
        conditions.append(Piece.is_active == active)

    stmt = (
        piece_query()
        .where(*conditions)
        .order_by(func.lower(col(Piece.title)).asc(), col(Piece.id).asc())
    )
    if cursor:
        cursor_title, cursor_id = decode_title_cursor(cursor)
        piece_tuple = tuple_(func.lower(col(Piece.title)), col(Piece.id))
        cursor_tuple = (cursor_title.lower(), cursor_id)
        stmt = stmt.where(piece_tuple > cursor_tuple)

    stmt = stmt.limit(limit + 1)

    all_pieces = list((await session.execute(stmt)).scalars().all())
    has_more = len(all_pieces) > limit
    pieces = all_pieces[:limit]

    next_cursor = None
    if has_more and pieces:
        last = pieces[-1]
        next_cursor = encode_title_cursor(last.title, last.id)

    return MyPieceListResponse(
        items=[
            MyPieceResponse(
                id=p.id,
                title=p.title,
                composer=p.composer,
                part_count=len(p.parts),
                is_active=p.is_active,
                fanfare_name=fanfare_by_id[p.fanfare_id].name,
                fanfare_slug=fanfare_by_id[p.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[p.fanfare_id].logo),
            )
            for p in pieces
        ],
        next_cursor=next_cursor,
    )


class MySetlistResponse(SetlistResponse):
    """A setlist seen from the aggregated scope, where the band is not implied.

    Its fanfare is named on the row itself: the aggregated list mixes bands, so
    a reader cannot read it off the route the way a band-scoped list allows.
    """

    fanfare_name: str
    fanfare_slug: str


@router.get(
    "/setlists",
    summary="List setlists across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_setlists(
    user: IdentifiedUser,
    session: DbSession,
) -> list[MySetlistResponse]:
    """List setlists across the user's active fanfares, alphabetically."""
    musicians = await _active_memberships(user, session, "setlists")
    if not musicians:
        return []

    fanfare_ids = [m.fanfare_id for m in musicians]
    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    result = await session.execute(
        _setlist_query()
        .where(col(Setlist.fanfare_id).in_(fanfare_ids))
        .order_by(func.lower(col(Setlist.name)), col(Setlist.id))
    )
    setlists = []
    for s in result.scalars().all():
        timing = setlist_timing(s.items)
        setlists.append(
            MySetlistResponse(
                id=s.id,
                name=s.name,
                share_code=s.share_code,
                is_active=s.is_active,
                tune_count=len(s.items),
                duration_seconds=timing.duration_seconds,
                untimed_count=timing.untimed_count,
                event_count=len(s.event_links),
                created_at=s.created_at,
                updated_at=s.updated_at,
                fanfare_name=fanfare_by_id[s.fanfare_id].name,
                fanfare_slug=fanfare_by_id[s.fanfare_id].slug,
            )
        )

    return setlists


class MyExpenseResponse(ExpenseResponse):
    """A claim seen from the aggregated scope, which band and all."""

    fanfare_name: str
    fanfare_slug: str
    fanfare_logo: str | None


class MyExpenseListResponse(DocModel):
    """One page of claims across every band the reader belongs to."""

    items: list[MyExpenseResponse]
    next_cursor: str | None


@router.get(
    "/expenses",
    summary="List expenses across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses(
    user: IdentifiedUser,
    session: DbSession,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> MyExpenseListResponse:
    """List expenses across the user's fanfares.

    Board members see every claim in their fanfares; regular members see only
    their own.
    """
    musicians = await _active_memberships(user, session, "expenses")
    if not musicians:
        return MyExpenseListResponse(items=[], next_cursor=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    member_musician_ids = [m.id for m in musicians if not m.is_board]

    conditions: list[Any] = [
        or_(
            col(Expense.fanfare_id).in_(board_fanfare_ids),
            col(Expense.musician_id).in_(member_musician_ids),
        )
    ]
    statuses = _parse_expense_statuses(status_filter)
    if statuses:
        conditions.append(col(Expense.status).in_(statuses))

    stmt = (
        _expense_query(event_from_join=True)
        .outerjoin(Event, col(Expense.event_id) == col(Event.id))
        .where(*conditions)
        .order_by(col(Expense.created_at).desc(), col(Expense.id).desc())
    )
    if cursor:
        cursor_date, cursor_id = decode_time_cursor(cursor)
        expense_tuple = tuple_(col(Expense.created_at), col(Expense.id))
        cursor_tuple = (cursor_date, cursor_id)
        stmt = stmt.where(expense_tuple < cursor_tuple)

    stmt = stmt.limit(limit + 1)

    all_expenses = list((await session.execute(stmt)).scalars().all())
    has_more = len(all_expenses) > limit
    expenses = all_expenses[:limit]

    next_cursor = None
    if has_more and expenses:
        last = expenses[-1]
        next_cursor = encode_time_cursor(last.created_at, last.id)

    items = []
    for e in expenses:
        fanfare = fanfare_by_id[e.fanfare_id]
        # See the note in `expenses.get_expense`: the inherited fields come from
        # an ExpenseResponse built one line up, so unpacking them cannot drop one.
        items.append(
            MyExpenseResponse(
                **_serialize_expense(e).model_dump(),
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
            )
        )

    return MyExpenseListResponse(items=items, next_cursor=next_cursor)


@router.get(
    "/expenses/by-musician",
    summary="Reimbursement summary by musician across board fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses_by_musician(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> MyExpenseByMusicianListResponse:
    """Musician directory with pending totals, aggregated over board fanfares."""
    musicians = await _active_memberships(user, session, "expenses")
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    if not board_fanfare_ids:
        return MyExpenseByMusicianListResponse(items=[], next_offset=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}
    # In a band where I am a plain member, the directory lists my own row and
    # nobody else's. Without it, my claims there are reachable nowhere in this
    # view, whose master shows the directories only.
    own_member_ids = [m.id for m in musicians if not m.is_board]

    in_board_band = col(Musician.fanfare_id).in_(board_fanfare_ids)

    # Start from Musician with a LEFT JOIN so the whole current roster shows,
    # including members with nothing to reimburse (rendered "up to date"),
    # mirroring the single-band view — the HAVING that keeps an unsettled
    # departure listed included. My own row elsewhere only shows once I have
    # claimed something there: an "up to date" row per band says nothing.
    # The list shows what the board would reimburse, so it sorts on it.
    due = pending_due()
    waiting = pending_count()
    stmt = (
        with_category(
            select(Musician, waiting, pending_total(), due)
            .select_from(Musician)
            .join(User, col(Musician.user_id) == col(User.id))
            .outerjoin(Expense, col(Expense.musician_id) == col(Musician.id))
        )
        .where(
            or_(in_board_band, col(Musician.id).in_(own_member_ids)),
        )
        .options(contains_eager(Musician.user))
        .group_by(col(Musician.id), col(User.id))
        .having(
            or_(
                and_(
                    in_board_band,
                    or_(col(Musician.left_at).is_(None), waiting > 0),
                ),
                and_(
                    col(Musician.id).in_(own_member_ids),
                    func.count(col(Expense.id)) > 0,
                ),
            )
        )
        .order_by(
            # The rows the board can act on first; my own rows elsewhere, which
            # only open my claims read only, come after them.
            case((in_board_band, 0), else_=1),
            due.desc(),
            col(User.name),
            col(Musician.id),
        )
        .offset(offset)
        .limit(limit + 1)
    )

    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    return MyExpenseByMusicianListResponse(
        items=[
            MyExpenseByMusicianResponse(
                musician_id=musician.id,
                musician_name=display_name(musician.user),
                musician_avatar=visible_avatar(musician),
                has_left=has_left(musician),
                pending_count=int(pcount or 0),
                pending_total=int(ptotal or 0),
                pending_due=int(pdue or 0),
                fanfare_name=fanfare_by_id[musician.fanfare_id].name,
                fanfare_slug=fanfare_by_id[musician.fanfare_id].slug,
                fanfare_logo=logo_url(fanfare_by_id[musician.fanfare_id].logo),
            )
            for musician, pcount, ptotal, pdue in rows
        ],
        next_offset=offset + limit if has_more else None,
    )


@router.get(
    "/expenses/by-event",
    summary="Reimbursement summary by event across board fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_expenses_by_event(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    include_no_event: Annotated[
        bool,
        Query(
            description="Add a row per band for the claims with no event. Older "
            "clients leave it out: they cannot open that row."
        ),
    ] = False,
) -> MyExpenseByEventListResponse:
    """Event directory with total reimbursement cost over board fanfares."""
    musicians = await _active_memberships(user, session, "expenses")
    board_fanfare_ids = [m.fanfare_id for m in musicians if m.is_board]
    if not board_fanfare_ids:
        return MyExpenseByEventListResponse(items=[], next_offset=None)

    fanfare_by_id: dict[UUID, Fanfare] = {m.fanfare_id: m.fanfare for m in musicians}

    stmt = by_event_query(board_fanfare_ids, include_no_event).offset(offset)
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    has_more = len(rows) > limit

    items = []
    for row in rows[:limit]:
        fanfare = fanfare_by_id[row[1]]
        items.append(
            MyExpenseByEventResponse(
                **by_event_fields(row),
                fanfare_name=fanfare.name,
                fanfare_slug=fanfare.slug,
                fanfare_logo=logo_url(fanfare.logo),
            )
        )

    return MyExpenseByEventListResponse(
        items=items, next_offset=offset + limit if has_more else None
    )


@router.get(
    "/activity",
    summary="Activity feed across all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def list_my_activity(
    user: IdentifiedUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> ActivityFeedResponse:
    """Return the aggregated activity feed for the bands the user is on the line-up of."""
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *on_roster_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = [m for m in musician_result.scalars().all() if _in_aggregate(m)]
    if not musicians:
        return ActivityFeedResponse(items=[], next_cursor=None)

    cursor_uuid = decode_id_cursor(cursor) if cursor else None

    all_ids = [m.fanfare_id for m in musicians]
    board_ids = [m.fanfare_id for m in musicians if m.is_board]
    seen_by_fanfare = {m.fanfare_id: m.last_activity_seen_at for m in musicians}

    items, next_cursor = await list_activity(
        session,
        all_fanfare_ids=all_ids,
        board_fanfare_ids=board_ids,
        user_id=user.id,
        cursor=cursor_uuid,
        limit=limit,
    )
    serialized = await serialize_feed(
        session,
        items,
        reader_musician_ids=[m.id for m in musicians],
        board_fanfare_ids=board_ids,
        seen_by_fanfare=seen_by_fanfare,
    )

    if cursor is None:
        await mark_seen(session, [m.id for m in musicians])
        await session.commit()

    return ActivityFeedResponse(
        items=serialized,
        next_cursor=str(next_cursor) if next_cursor else None,
    )


@router.get(
    "/badge-counts",
    summary="Get badge counts for all fanfares",
    responses={401: {"description": "Not authenticated"}},
)
async def get_badge_counts(
    user: IdentifiedUser,
    session: DbSession,
) -> dict[str, BadgeCountsResponse]:
    """Return unread announcement, unanswered event and pending expense counts per fanfare.

    Counts every band the user may read, guests included: the app reads this
    per band to badge its nav, so dropping guest bands here would blank their
    badges while browsing them. Leaving them out of the aggregated total is the
    caller's job.
    """
    musician_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user.id,
            *band_access_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    musicians = musician_result.scalars().all()
    musicians = [m for m in musicians if not m.fanfare.deletion_requested_at]

    if not musicians:
        return {}

    now = datetime.now(UTC)
    result: dict[str, BadgeCountsResponse] = {}

    for m in musicians:
        slug = m.fanfare.slug

        # Unanswered events: future, non-cancelled, no attendance record
        unanswered = 0
        if feature_available(m.fanfare, "events"):
            event_result = await session.execute(
                select(Event.id).where(
                    Event.fanfare_id == m.fanfare_id,
                    upcoming_clause(now),
                    Event.confirmation_status != "CANCELLED",
                )
            )
            event_ids = [row[0] for row in event_result.all()]
            if event_ids:
                att_result = await session.execute(
                    select(Attendance.event_id).where(
                        col(Attendance.event_id).in_(event_ids),
                        Attendance.musician_id == m.id,
                    )
                )
                answered_event_ids = {row[0] for row in att_result.all()}
                unanswered = len(event_ids) - len(answered_event_ids)

        # Unread announcements: no read receipt
        unread = 0
        if feature_available(m.fanfare, "announcements"):
            ann_result = await session.execute(
                select(Announcement.id).where(
                    Announcement.fanfare_id == m.fanfare_id,
                )
            )
            announcement_ids = [row[0] for row in ann_result.all()]
            if announcement_ids:
                read_result = await session.execute(
                    select(AnnouncementReadReceipt.announcement_id).where(
                        col(AnnouncementReadReceipt.announcement_id).in_(
                            announcement_ids
                        ),
                        AnnouncementReadReceipt.musician_id == m.id,
                    )
                )
                read_ids = {row[0] for row in read_result.all()}
                unread = len(announcement_ids) - len(read_ids)

        # Pending expenses to process: only the board acts on these.
        pending_expenses = 0
        if m.is_board and feature_available(m.fanfare, "expenses"):
            exp_result = await session.execute(
                select(func.count(col(Expense.id))).where(
                    col(Expense.fanfare_id) == m.fanfare_id,
                    col(Expense.status) == ExpenseStatus.PENDING,
                )
            )
            pending_expenses = exp_result.scalar_one()

        unseen_activity = await count_unseen(
            session,
            fanfare_id=m.fanfare_id,
            user_id=user.id,
            is_board=m.is_board,
            since=m.last_activity_seen_at,
        )

        result[slug] = BadgeCountsResponse(
            unanswered_events=unanswered,
            unread_announcements=unread,
            pending_expenses=pending_expenses,
            unseen_activity=unseen_activity,
        )

    return result
