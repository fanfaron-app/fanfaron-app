from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from sqlalchemy import and_, delete, func, or_
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.cursors import encode_time_cursor
from fanfaron.database import get_or_404
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.hidden_events import WITH_DRAFT_EVENTS, WITH_HIDDEN_EVENTS, drafts_for
from fanfaron.models import (
    Attendance,
    AttendanceStatus,
    ConfirmationStatus,
    Event,
    EventAttachment,
    EventGroup,
    EventOrganizer,
    EventSetlist,
    EventType,
    Fanfare,
    HeldTopic,
    Instrument,
    Musician,
    Setlist,
    SetlistItem,
    User,
    feature_available,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    BoardMember,
    CurrentUser,
    DbSession,
    can_edit_event,
    require_board,
    require_event_editor,
    require_feature,
)
from fanfaron.routers.event_schemas import (
    THROUGH_DESCRIPTION,
    AttendanceClearedResponse,
    AttendanceMatrixResponse,
    AttendanceRequest,
    AttendanceResponse,
    AttendanceWriteResponse,
    ConflictResponse,
    EventAttachmentReorderRequest,
    EventAttachmentsResponse,
    EventBodyResponse,
    EventCreatedResponse,
    EventCreateRequest,
    EventDetailResponse,
    EventListResponse,
    EventSummaryResponse,
    EventUpdatedResponse,
    EventUpdateRequest,
    MatrixEventResponse,
    MatrixMusicianResponse,
    group_ref,
    serialize_attached_setlist,
    serialize_organizers,
)
from fanfaron.routers.instruments import InstrumentRefResponse
from fanfaron.services.activity import (
    record_event_created,
)
from fanfaron.services.attachments import (
    EVENT_FILES,
    apply_order,
    serialize_attachment,
    store_files,
)
from fanfaron.services.calendar import (
    build_single_event_calendar,
)
from fanfaron.services.event_dates import (
    check_dates,
    conflict_type,
    is_upcoming,
)
from fanfaron.services.event_deletion import erased_on, hide_event, restore_event
from fanfaron.services.event_groups import (
    band_group,
    drop_empty_groups,
    groups_of,
    may_put_in_group,
    may_take_out_of_group,
)
from fanfaron.services.event_listing import (
    EventFilter,
    alternate_kind,
    answer_status,
    in_period,
    neighbour_ids,
    parse_event_types,
    parse_statuses,
    reaching_limit,
    whole_groups,
    with_statuses,
)
from fanfaron.services.event_notifications import close_board_notice, note_board_edit
from fanfaron.services.held_notifications import hold, hold_change, resume
from fanfaron.services.instruments import check_line_up_instrument
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.organizers import check_organizer_ids
from fanfaron.services.playability import (
    compute_playability,
    is_complete,
    load_playability_status,
    load_pupitres,
)
from fanfaron.services.roster import band_access_clauses, on_roster_clauses
from fanfaron.services.storage import logo_url
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.thumbnails import delete_private_files
from fanfaron.services.visibility import (
    visible_diet,
    visible_identity,
    visible_name,
)
from fanfaron.tasks import (
    evaluate_attendance,
    evaluate_event_notification,
    schedule_debounced,
    schedule_held,
)

# Events-section endpoints are gated by the band's events toggle.
router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["events"],
    dependencies=[Depends(require_feature("events"))],
)


# --- Helpers ---


async def _set_group(
    session: DbSession,
    event: Event,
    musician: Musician,
    group_id: UUID | None,
    new_group_name: str | None,
) -> list[str]:
    """Put the event in the band's group `group_id`, or in a new group named
    `new_group_name`, or in none. The group it leaves goes if it is left
    empty: the names of its files come back, to delete once committed."""
    left = event.group_id
    if new_group_name is not None:
        name = new_group_name.strip()
        if not name:
            raise ApiError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code=ErrorCode.NAME_REQUIRED,
                detail="A group needs a name",
            )

        group = EventGroup(fanfare_id=event.fanfare_id, name=name)
        session.add(group)
        await session.flush()
        event.group_id = group.id
    elif group_id is not None:
        group = await band_group(session, event.fanfare_id, group_id, musician)
        event.group_id = group.id
    else:
        event.group_id = None

    session.add(event)
    if left == event.group_id:
        return []

    return await drop_empty_groups(session, [left])


async def _check_group_move(
    session: DbSession,
    event: Event,
    musician: Musician,
    group_id: UUID | None,
    new_group_name: str | None,
) -> None:
    """Refuse a change of group the musician may not make. The board makes any.
    An organizer of the group the event leaves takes it out; an organizer of
    the group it joins puts it in only if they organize the event. Making a
    group is the board's."""
    if musician.is_board:
        return

    leaving = event.group_id is not None and event.group_id != group_id
    allowed = new_group_name is None
    if allowed and leaving and event.group_id is not None:
        allowed = await may_take_out_of_group(session, event.group_id, musician)

    if allowed and group_id is not None and group_id != event.group_id:
        allowed = await may_put_in_group(session, event.id, group_id, musician)

    if not allowed:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed to change this event's group",
        )


def _schedule_event_check(fanfare: Fanfare, event_id: UUID) -> None:
    """Queue a debounced re-evaluation of an event's playability.

    Best-effort: a broker hiccup must never fail the user's request. A band that
    turned playability off gets no task at all, rather than a worker waking up
    30 seconds after every answer to find nothing to do.
    """
    if not feature_available(fanfare, "playability"):
        return

    schedule_debounced(evaluate_event_notification, str(event_id))


async def _announce_event(
    session: DbSession, fanfare: Fanfare, event: Event, user_id: UUID
) -> UUID:
    """Put a new event in the feed and hold its notification back, without
    committing. Returns the change id of the check to queue."""
    # Seed the notified state so the first attendance change doesn't spuriously
    # report an event that was born incomplete as "no longer complete".
    if feature_available(fanfare, "playability"):
        event.notified_complete = is_complete(
            await load_playability_status(session, event)
        )

    record_event_created(session, event=event, actor_id=user_id)
    return await hold(
        session,
        HeldTopic.EVENT_CREATED,
        event.id,
        user_id,
        before=event.confirmation_status,
    )


async def _detect_conflicts(
    user_id: UUID,
    current: Fanfare,
    events: list[Event],
    session: DbSession,
) -> dict[UUID, list[ConflictResponse]]:
    """Detect cross-band scheduling conflicts for a set of events. A demo
    band's dates clash with real ones too, so that the demo shows clashes."""
    if not events:
        return {}

    # Memberships in OTHER fanfares (exclude deleted fanfares). Guest bands
    # count: playing as a reinforcement is exactly what creates a clash.
    other_musicians_result = await session.execute(
        select(Musician)
        .where(
            Musician.user_id == user_id,
            Musician.fanfare_id != current.id,
            *band_access_clauses(),
        )
        .options(selectinload(Musician.fanfare))
    )
    other_musicians = other_musicians_result.scalars().all()

    other_fanfare_ids = [
        m.fanfare_id
        for m in other_musicians
        if m.fanfare and m.fanfare.deletion_requested_at is None
    ]
    if not other_fanfare_ids:
        return {}

    # Compute date range to query (±1 day for same_day boundary, and for the
    # last day of an all-day event, stored at its start)
    starts = [e.start_date for e in events]
    ends = [e.end_date or e.start_date for e in events]
    range_start = min(starts) - timedelta(days=1)
    range_end = max(ends) + timedelta(days=1)

    other_events_result = await session.execute(
        select(Event)
        .where(
            col(Event.fanfare_id).in_(other_fanfare_ids),
            Event.confirmation_status != "CANCELLED",
            col(Event.start_date) <= range_end,
            or_(
                col(Event.end_date) >= range_start,
                and_(
                    col(Event.end_date).is_(None), col(Event.start_date) >= range_start
                ),
            ),
        )
        .options(selectinload(Event.fanfare), selectinload(Event.group))
    )
    other_events = other_events_result.scalars().all()

    # Fetch attendance status for the user on other-fanfare events
    fanfare_to_musician = {m.fanfare_id: m.id for m in other_musicians}
    other_event_ids = [e.id for e in other_events]
    musician_ids = list(fanfare_to_musician.values())
    attendance_map: dict[tuple[UUID, UUID], str] = {}
    if other_event_ids and musician_ids:
        att_result = await session.execute(
            select(Attendance).where(
                col(Attendance.event_id).in_(other_event_ids),
                col(Attendance.musician_id).in_(musician_ids),
            )
        )
        attendance_map = {
            (a.event_id, a.musician_id): a.status.value
            for a in att_result.scalars().all()
        }

    conflicts: dict[UUID, list[ConflictResponse]] = {}
    for local_event in events:
        event_conflicts: list[ConflictResponse] = []
        for other_event in other_events:
            clash = conflict_type(local_event, other_event)
            if clash is None:
                continue

            musician_id = fanfare_to_musician.get(other_event.fanfare_id)
            my_status = (
                attendance_map.get((other_event.id, musician_id))
                if musician_id
                else None
            )

            event_conflicts.append(
                ConflictResponse(
                    type=clash,
                    event_name=other_event.name,
                    event_type=(
                        EventType(other_event.event_type)
                        if other_event.event_type
                        else None
                    ),
                    event_group_name=other_event.group.name
                    if other_event.group
                    else None,
                    event_id=other_event.id,
                    fanfare_name=other_event.fanfare.name,
                    fanfare_slug=other_event.fanfare.slug,
                    fanfare_logo=logo_url(other_event.fanfare.logo),
                    # The column is a plain str, the contract is the enum: the
                    # conversion is explicit so a value that is neither fails
                    # here rather than deep inside Pydantic.
                    confirmation_status=ConfirmationStatus(
                        other_event.confirmation_status
                    ),
                    start_date=other_event.start_date,
                    end_date=other_event.end_date,
                    all_day=other_event.all_day,
                    my_status=my_status,
                )
            )

        if event_conflicts:
            conflicts[local_event.id] = event_conflicts

    return conflicts


# --- Events CRUD ---


@router.get(
    "/events",
    summary="List events",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_events(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
    filter: EventFilter = EventFilter.UPCOMING,
    status: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    through: Annotated[str | None, Query(description=THROUGH_DESCRIPTION)] = None,
) -> EventListResponse:
    """List events for the fanfare with cursor-based pagination."""
    stmt = with_statuses(
        select(Event).where(Event.fanfare_id == fanfare.id),
        status,
        [fanfare.id] if musician.is_board else [],
    )

    types = parse_event_types(event_type)
    if types:
        stmt = stmt.where(col(Event.event_type).in_(types))

    now = datetime.now(UTC)
    stmt = in_period(stmt, filter, now, cursor, whole_groups=True)
    if not cursor:
        limit = await reaching_limit(session, stmt, filter, now, through, limit)

    all_events = list((await session.execute(stmt.limit(limit + 1))).scalars().all())
    all_events, limit = await whole_groups(
        session, stmt, filter, now, all_events, limit
    )

    has_more = len(all_events) > limit
    events = all_events[:limit]

    # Get current musician's attendances in one query
    event_ids = [e.id for e in events]
    my_attendances: dict[UUID, Attendance] = {}
    if event_ids:
        att_result = await session.execute(
            select(Attendance)
            .where(
                Attendance.musician_id == musician.id,
                col(Attendance.event_id).in_(event_ids),
            )
            .options(selectinload(Attendance.alternate_instrument))
        )
        my_attendances = {att.event_id: att for att in att_result.scalars().all()}

    # A hidden event clashes with nothing, nor does an event over. The
    # upcoming list holds the events over of a group going on: they are left
    # out of the clashes.
    checked = [
        e
        for e in events
        if not e.is_hidden() and (filter != EventFilter.UPCOMING or not e.has_ended())
    ]
    conflicts_map = (
        {}
        if filter == EventFilter.ENDED
        else await _detect_conflicts(user.id, fanfare, checked, session)
    )
    groups = await groups_of(session, events)

    next_cursor = None
    if has_more and events:
        last = events[-1]
        next_cursor = encode_time_cursor(last.start_date, last.id)

    return EventListResponse(
        items=[
            EventSummaryResponse(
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
                my_status=answer_status(my_attendances.get(e.id)),
                my_alternate_instrument_kind=alternate_kind(
                    my_attendances.get(e.id), musician.primary_instrument_id
                ),
                group=group_ref(e, groups),
                deleted_at=e.deleted_at,
                is_draft=e.is_draft,
                conflicts=conflicts_map.get(e.id, []),
            )
            for e in events
        ],
        next_cursor=next_cursor,
    )


@router.post(
    "/events",
    summary="Create event",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
)
async def create_event(
    body: EventCreateRequest,
    fanfare: BandFanfare,
    musician: BoardMember,
    user: CurrentUser,
    session: DbSession,
) -> EventCreatedResponse:
    """Create a new event (board members only). The band does not hear of a
    draft until it is published."""
    # Validate organizer_ids if provided, otherwise default to creator
    organizer_ids = (
        body.organizer_ids if body.organizer_ids is not None else [musician.id]
    )
    await check_organizer_ids(organizer_ids, fanfare.id, session)
    end_date = check_dates(body.start_date, body.end_date, body.all_day)

    event = Event(
        fanfare_id=fanfare.id,
        name=body.name,
        start_date=body.start_date,
        end_date=end_date,
        all_day=body.all_day,
        location=body.location,
        gps_lat=body.gps_lat,
        gps_lon=body.gps_lon,
        notes=body.notes,
        private_notes=body.private_notes,
        event_type=body.event_type,
        # Left out, private: an app installed before the public calendar has
        # no box to show or untick, so it must not publish anything. Today's
        # app sends the default it shows, from the type.
        is_public=bool(body.is_public),
        meal_provided=bool(body.meal_provided),
        is_draft=body.is_draft,
    )
    session.add(event)
    await session.flush()
    if body.group_id is not None or body.new_group_name is not None:
        # A new event leaves no group: nothing to delete.
        await _set_group(session, event, musician, body.group_id, body.new_group_name)

    for cid in organizer_ids:
        session.add(EventOrganizer(event_id=event.id, musician_id=cid))

    held = None
    if not event.is_draft:
        held = await _announce_event(session, fanfare, event, user.id)

    await session.commit()
    await session.refresh(event)
    await session.refresh(event, ["group"])
    if held is not None:
        await schedule_held(HeldTopic.EVENT_CREATED, event.id, held)

    return EventCreatedResponse(
        id=event.id,
        name=event.name,
        start_date=event.start_date,
        end_date=event.end_date,
        all_day=event.all_day,
        location=event.location,
        event_type=EventType(event.event_type) if event.event_type else None,
        confirmation_status=ConfirmationStatus(event.confirmation_status),
    )


# --- Attendance Matrix ---


@router.get(
    "/attendance-matrix",
    summary="Attendance matrix of a period",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def get_attendance_matrix(
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    filter: EventFilter = EventFilter.UPCOMING,
    status: Annotated[str | None, Query()] = None,
    event_type: Annotated[str | None, Query()] = None,
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
    cursor: Annotated[str | None, Query()] = None,
) -> AttendanceMatrixResponse:
    """Return a cross-table of events x active musicians with attendances.

    Without a limit, every event of the period comes in one page.
    """
    statuses = parse_statuses(status)
    types = parse_event_types(event_type)

    events_query = select(Event).where(
        Event.fanfare_id == fanfare.id,
        col(Event.confirmation_status).in_(statuses),
    )
    if types:
        events_query = events_query.where(col(Event.event_type).in_(types))

    now = datetime.now(UTC)
    events_query = in_period(events_query, filter, now, cursor)
    if limit:
        events = list(
            (await session.execute(events_query.limit(limit + 1))).scalars().all()
        )
        events, limit = await whole_groups(
            session, events_query, filter, now, events, limit
        )
    else:
        events = list((await session.execute(events_query)).scalars().all())

    groups = await groups_of(session, events)

    next_cursor = None
    if limit and len(events) > limit:
        events = events[:limit]
        next_cursor = encode_time_cursor(events[-1].start_date, events[-1].id)

    # 2. All attendances for these events in bulk
    event_ids = [e.id for e in events]
    attendances_map: dict[str, str] = {}
    responded_ids: set[UUID] = set()
    if event_ids:
        att_result = await session.execute(
            select(Attendance).where(col(Attendance.event_id).in_(event_ids))
        )
        for att in att_result.scalars().all():
            key = f"{att.event_id}:{att.musician_id}"
            attendances_map[key] = att.status.value
            responded_ids.add(att.musician_id)

    # 3. Rows: the line-up, plus the guests who answered one of these events.
    # A guest with no answer stays out, the same rule the event detail applies.
    musicians_result = await session.execute(
        select(Musician)
        .join(User, col(Musician.user_id) == col(User.id))
        .outerjoin(
            Instrument,
            col(Musician.primary_instrument_id) == col(Instrument.id),
        )
        .where(
            Musician.fanfare_id == fanfare.id,
            or_(
                and_(*on_roster_clauses()),
                and_(*band_access_clauses(), col(Musician.id).in_(responded_ids)),
            ),
        )
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
        .order_by(
            col(Instrument.position).asc().nulls_last(),
            func.unaccent(User.name),
        )
    )
    musicians = list(musicians_result.scalars().all())

    # Collect unique instruments for grouping headers
    seen_instrument_ids: set[UUID] = set()
    instruments_list: list[InstrumentRefResponse] = []
    for m in musicians:
        if m.primary_instrument:
            iid = m.primary_instrument.id
            if iid not in seen_instrument_ids:
                seen_instrument_ids.add(iid)
                instruments_list.append(
                    InstrumentRefResponse(id=iid, kind=m.primary_instrument.kind)
                )

    return AttendanceMatrixResponse(
        current_musician_id=musician.id,
        is_board=musician.is_board,
        instruments=instruments_list,
        musicians=[
            MatrixMusicianResponse(
                id=m.id,
                name=visible_name(m),
                instrument_id=m.primary_instrument_id,
                instrument_kind=(
                    m.primary_instrument.kind if m.primary_instrument else None
                ),
            )
            for m in musicians
        ],
        events=[
            MatrixEventResponse(
                id=e.id,
                name=e.name,
                start_date=e.start_date,
                all_day=e.all_day,
                confirmation_status=ConfirmationStatus(e.confirmation_status),
                event_type=EventType(e.event_type) if e.event_type else None,
                group=group_ref(e, groups),
            )
            for e in events
        ],
        attendances=attendances_map,
        next_cursor=next_cursor,
    )


async def _event_answers(session: DbSession, event_id: UUID) -> list[Attendance]:
    """The answers to an event, with who gave them and on which instrument."""
    result = await session.execute(
        select(Attendance)
        .where(Attendance.event_id == event_id)
        .options(
            selectinload(Attendance.musician).selectinload(Musician.user),
            selectinload(Attendance.musician).selectinload(Musician.primary_instrument),
            selectinload(Attendance.alternate_instrument),
        )
    )
    return list(result.scalars().all())


async def _line_up(session: DbSession, fanfare_id: UUID) -> list[Musician]:
    """The band's line-up, by name. Guests are not on it."""
    result = await session.execute(
        select(Musician)
        .join(User, col(Musician.user_id) == col(User.id))
        .where(Musician.fanfare_id == fanfare_id, *on_roster_clauses())
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
        .order_by(func.unaccent(User.name))
    )
    return list(result.scalars().all())


def _attendance_row(
    member: Musician | None,
    attendance: Attendance | None,
    *,
    musician_id: UUID,
    off_roster: bool,
    viewer: Musician,
    viewer_user_id: UUID,
    can_edit: bool,
) -> AttendanceResponse:
    """One line of an event's answers. A member without an answer reads as not
    answered. Someone off the line-up has left the band if they are not a
    guest."""
    email, phone, avatar = (
        visible_identity(
            member, viewer_is_board=viewer.is_board, viewer_user_id=viewer_user_id
        )
        if member is not None
        else (None, None, None)
    )
    primary = member.primary_instrument if member is not None else None
    alternate = attendance.alternate_instrument if attendance is not None else None
    return AttendanceResponse(
        musician_id=musician_id,
        musician_name=visible_name(member),
        avatar=avatar,
        email=email,
        phone=phone,
        instrument_id=(
            attendance.alternate_instrument_id
            if attendance is not None and attendance.alternate_instrument_id
            else (member.primary_instrument_id if member is not None else None)
        ),
        instrument_kind=(
            alternate.kind
            if alternate is not None
            else (primary.kind if primary is not None else None)
        ),
        status=(
            attendance.status
            if attendance is not None
            else AttendanceStatus.NOT_ANSWERED
        ),
        comment=attendance.comment if attendance is not None else None,
        has_left=off_roster and (member is None or member.left_at is not None),
        off_roster=off_roster,
        diet=visible_diet(member, viewer_may_organize=can_edit),
    )


def _attendance_rows(
    line_up: list[Musician],
    attendances: list[Attendance],
    *,
    viewer: Musician,
    viewer_user_id: UUID,
    can_edit: bool,
) -> list[AttendanceResponse]:
    """An event's answers: the whole line-up, answered or not, then the people
    off the line-up who answered. These are guests brought in for this event,
    and members who left after answering. Only guests stay editable by the
    board, hence the two flags."""
    by_musician = {a.musician_id: a for a in attendances}
    on_line_up = {m.id for m in line_up}
    rows = [
        _attendance_row(
            m,
            by_musician.get(m.id),
            musician_id=m.id,
            off_roster=False,
            viewer=viewer,
            viewer_user_id=viewer_user_id,
            can_edit=can_edit,
        )
        for m in line_up
    ]
    rows += [
        _attendance_row(
            a.musician,
            a,
            musician_id=a.musician_id,
            off_roster=True,
            viewer=viewer,
            viewer_user_id=viewer_user_id,
            can_edit=can_edit,
        )
        for a in attendances
        if a.musician_id not in on_line_up
    ]
    return rows


@router.get(
    "/events/{event_id}",
    summary="Get event detail",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Event not found"},
    },
)
async def get_event(
    event_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> EventDetailResponse:
    """Get event details with all attendances. The board reads the drafts, and
    still reads a deleted event until it is erased."""
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .options(
            selectinload(Event.organizers)
            .selectinload(EventOrganizer.musician)
            .selectinload(Musician.user),
            # Joined, not selected apart: a setlist or a piece deleted between
            # two statements would leave a link or a tune without it.
            selectinload(Event.setlist_links)
            .joinedload(EventSetlist.setlist, innerjoin=True)
            .selectinload(Setlist.items)
            .joinedload(SetlistItem.piece, innerjoin=True),
            selectinload(Event.attachments),
        )
        .execution_options(**(WITH_HIDDEN_EVENTS if musician.is_board else {})),
        "Event",
    )
    deleted = event.deleted_at is not None

    # Every member reads this page, so the private note is filtered out here
    # rather than hidden by the client. can_edit tells the two cases apart: an
    # empty note and no right to see one both serialize to null. Read before the
    # attendance rows are built, since it gates the diet on each of them too.
    can_edit = await can_edit_event(event.id, musician, session)

    attendances = await _event_answers(session, event.id)
    attendance_items = _attendance_rows(
        await _line_up(session, fanfare.id),
        attendances,
        viewer=musician,
        viewer_user_id=user.id,
        can_edit=can_edit,
    )
    # Skipped entirely when the band turned playability off, so the query
    # isn't paid for either.
    pupitres = (
        await load_pupitres(session, fanfare.id)
        if feature_available(fanfare, "playability")
        else []
    )
    previous_event_id, next_event_id = await neighbour_ids(
        session, fanfare.id, event, musician
    )

    conflicts_map = await _detect_conflicts(
        user.id, fanfare, [] if event.is_hidden() else [event], session
    )
    groups = await groups_of(session, [event])

    return EventDetailResponse(
        event=EventBodyResponse(
            id=event.id,
            name=event.name,
            share_code=event.share_code,
            start_date=event.start_date,
            end_date=event.end_date,
            all_day=event.all_day,
            location=event.location,
            gps_lat=event.gps_lat,
            gps_lon=event.gps_lon,
            notes=event.notes,
            private_notes=event.private_notes if can_edit else None,
            event_type=EventType(event.event_type) if event.event_type else None,
            confirmation_status=ConfirmationStatus(event.confirmation_status),
            is_public=event.is_public,
            meal_provided=event.meal_provided,
            group=group_ref(event, groups),
            created_at=event.created_at,
            conflicts=conflicts_map.get(event.id, []),
            deleted_at=event.deleted_at,
            is_draft=event.is_draft,
            erased_on=erased_on(event.deleted_at) if event.deleted_at else None,
        ),
        can_edit=can_edit and not deleted,
        attendances=attendance_items,
        organizers=serialize_organizers(
            list(event.organizers),
            viewer_is_board=musician.is_board,
            viewer_user_id=user.id,
        ),
        setlists=[
            serialize_attached_setlist(esl.setlist)
            for esl in sorted(event.setlist_links, key=lambda link: link.position)
        ],
        attachments=[
            serialize_attachment(a)
            for a in sorted(event.attachments, key=lambda a: a.position)
        ],
        playability=compute_playability(pupitres, attendances),
        previous_event_id=previous_event_id,
        next_event_id=next_event_id,
    )


@router.patch(
    "/events/{event_id}",
    summary="Update event",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member nor an organizer"},
        404: {"description": "Event not found"},
    },
)
async def update_event(
    event_id: UUID,
    body: EventUpdateRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> EventUpdatedResponse:
    """Update an event (board members and its organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .execution_options(**drafts_for(musician)),
        "Event",
    )
    if event.is_draft and body.confirmation_status == ConfirmationStatus.CANCELLED:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="A draft cannot be cancelled: delete it",
        )

    old_status = event.confirmation_status
    update_data = body.model_dump(exclude_unset=True)

    # Handle organizer_ids separately
    organizer_ids = update_data.pop("organizer_ids", None)
    if organizer_ids is not None:
        # Organizers stop short of naming their peers: the permission would
        # spread without the board, and they could drop themselves out of it.
        if not musician.is_board:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.FORBIDDEN,
                detail="Board members only",
            )

        await check_organizer_ids(organizer_ids, fanfare.id, session)
        await session.execute(
            delete(EventOrganizer).where(EventOrganizer.event_id == event.id)
        )
        for cid in organizer_ids:
            session.add(EventOrganizer(event_id=event.id, musician_id=cid))

    group_id = update_data.pop("group_id", None)
    new_group_name = update_data.pop("new_group_name", None)
    dropped_files: list[str] = []
    if "group_id" in body.model_fields_set or new_group_name is not None:
        await _check_group_move(session, event, musician, group_id, new_group_name)
        dropped_files = await _set_group(
            session, event, musician, group_id, new_group_name
        )

    for flag in ("all_day", "is_public", "meal_provided"):
        if update_data.get(flag, False) is None:
            del update_data[flag]

    # An event saved before the rule may hold an end at its start. It reads as
    # no end, so it must not stay behind when the start moves.
    if not event.all_day and event.end_date == event.start_date:
        event.end_date = None

    for field, value in update_data.items():
        setattr(event, field, value)

    # Checked only when the dates change: an event saved before a rule was
    # added keeps taking its other edits.
    if update_data.keys() & {"start_date", "end_date", "all_day"}:
        event.end_date = check_dates(event.start_date, event.end_date, event.all_day)

    event.updated_at = datetime.now(UTC)
    # The status is announced once the edits settle, and only if it changed
    # by then: a slip put right at once reaches nobody. Nobody hears of a draft.
    held_status = None
    if event.confirmation_status != old_status and not event.is_draft:
        held_status = await hold_change(
            session,
            HeldTopic.EVENT_CREATED,
            HeldTopic.EVENT_STATUS,
            event.id,
            user.id,
            old_status,
        )

    session.add(event)
    await session.commit()
    await session.refresh(event)
    await delete_private_files(dropped_files)

    if held_status is not None:
        topic, change_id = held_status
        await schedule_held(topic, event.id, change_id)

    groups = await groups_of(session, [event])
    return EventUpdatedResponse(
        id=event.id,
        name=event.name,
        start_date=event.start_date,
        end_date=event.end_date,
        all_day=event.all_day,
        location=event.location,
        confirmation_status=ConfirmationStatus(event.confirmation_status),
        group=group_ref(event, groups),
    )


@router.delete(
    "/events/{event_id}",
    summary="Delete event",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Event not found"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_event(
    event_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> None:
    """Delete an event (board members only). The board can restore it for a
    few days, then it is erased."""
    # Locked, so a draft is not published meanwhile.
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .with_for_update()
        .execution_options(**WITH_DRAFT_EVENTS),
        "Event",
    )
    await hide_event(session, event)
    if event.is_draft:
        await session.commit()
        return

    # Told once it settles: an event restored at once reaches nobody. Before
    # the band heard of it, only the musicians who answered present know the
    # event: they alone hear of its deletion.
    topic, change_id = await hold_change(
        session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_DELETION,
        event.id,
        user.id,
        before=False,
    )
    await session.commit()
    await schedule_held(topic, event.id, change_id)


@router.post(
    "/events/{event_id}/restore",
    summary="Restore a deleted event",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Event not found, or already erased"},
    },
    dependencies=[Depends(require_board)],
)
async def restore_deleted_event(
    event_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> None:
    """Bring a deleted event back as it was (board members only). Nothing
    changes for an event that is not deleted."""
    # Locked, so the job that erases the events waits, then finds it restored.
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .with_for_update()
        .execution_options(**WITH_HIDDEN_EVENTS),
        "Event",
    )
    if event.deleted_at is None:
        return

    await restore_event(session, event)
    if event.is_draft:
        await session.commit()
        return

    topic, change_id = await hold_change(
        session,
        HeldTopic.EVENT_CREATED,
        HeldTopic.EVENT_DELETION,
        event.id,
        user.id,
        before=True,
    )
    # Its status may have changed just before its deletion, with nobody told.
    status_change_id = await resume(session, HeldTopic.EVENT_STATUS, event.id)
    await session.commit()
    await schedule_held(topic, event.id, change_id)
    if status_change_id is not None:
        await schedule_held(HeldTopic.EVENT_STATUS, event.id, status_change_id)

    # The line-up or the desks may have changed while the event was deleted.
    _schedule_event_check(fanfare, event.id)


@router.post(
    "/events/{event_id}/publish",
    summary="Publish a draft",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Event not found"},
    },
    dependencies=[Depends(require_board)],
)
async def publish_event(
    event_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> None:
    """Show a draft to the band, and tell the band as for a new event (board
    members only). Nothing changes for an event already published."""
    # Locked, so that two requests at once announce the event once.
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .with_for_update()
        .execution_options(**WITH_DRAFT_EVENTS),
        "Event",
    )
    if not event.is_draft:
        return

    event.is_draft = False
    session.add(event)
    held = await _announce_event(session, fanfare, event, user.id)
    await session.commit()
    await schedule_held(HeldTopic.EVENT_CREATED, event.id, held)


# --- Attachments ---


async def _save_event_attachments(
    session: DbSession,
    event_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
    start_position: int,
) -> list[EventAttachment]:
    """Write validated files to disk and add attachment rows to the session."""
    stored = await store_files(EVENT_FILES, file_contents, f"event-{event_id}")
    created = [
        EventAttachment(event_id=event_id, position=start_position + offset, **columns)
        for offset, columns in enumerate(stored)
    ]
    session.add_all(created)
    return created


async def _get_event_with_attachments_or_404(
    session: DbSession, fanfare_id: UUID, event_id: UUID, musician: Musician
) -> Event:
    """Load an event of the fanfare that the musician may see, with its
    attachments, or raise 404."""
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare_id)
        .options(selectinload(Event.attachments))
        .execution_options(populate_existing=True, **drafts_for(musician)),
        "Event",
    )
    return event


@router.post(
    "/events/{event_id}/attachments",
    status_code=status.HTTP_201_CREATED,
    summary="Add attachments to an event",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member nor an organizer"},
        404: {"description": "Event not found"},
    },
)
async def add_event_attachments(
    event_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    files: list[UploadFile] = [],  # noqa: B006
) -> EventAttachmentsResponse:
    """Attach files to an event (board members and its organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await _get_event_with_attachments_or_404(
        session, fanfare.id, event_id, musician
    )

    EVENT_FILES.check_count(len(event.attachments), len(files))

    file_contents = await EVENT_FILES.read(files)
    await ensure_room(session, fanfare, received(file_contents))
    start = max((a.position for a in event.attachments), default=-1) + 1
    await _save_event_attachments(session, event.id, file_contents, start)
    await session.commit()

    event = await _get_event_with_attachments_or_404(
        session, fanfare.id, event.id, musician
    )
    return EventAttachmentsResponse(
        attachments=[
            serialize_attachment(a)
            for a in sorted(event.attachments, key=lambda a: a.position)
        ]
    )


@router.delete(
    "/events/{event_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete an event attachment",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member nor an organizer"},
        404: {"description": "Attachment not found"},
    },
)
async def delete_event_attachment(
    event_id: UUID,
    attachment_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete a single attachment from an event (board members and its
    organizers)."""
    await require_event_editor(event_id, musician, session)

    attachment = await get_or_404(
        session,
        select(EventAttachment)
        .join(Event, col(EventAttachment.event_id) == col(Event.id))
        .where(
            EventAttachment.id == attachment_id,
            EventAttachment.event_id == event_id,
            Event.fanfare_id == fanfare.id,
        )
        .execution_options(**drafts_for(musician)),
        "Attachment",
    )

    filename = attachment.filename
    await session.delete(attachment)
    await session.commit()
    await delete_private_files([filename])


@router.patch(
    "/events/{event_id}/attachments",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reorder an event's attachments",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member nor an organizer"},
        404: {"description": "Event not found"},
    },
)
async def reorder_event_attachments(
    event_id: UUID,
    body: EventAttachmentReorderRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Reorder the attachments of an event (board members and its
    organizers)."""
    await require_event_editor(event_id, musician, session)

    event = await _get_event_with_attachments_or_404(
        session, fanfare.id, event_id, musician
    )
    apply_order(event.attachments, body.attachment_ids)
    await session.commit()


# --- ICS Export ---


@router.get(
    "/events/{event_id}/export.ics",
    summary="Export event as ICS",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "Event not found"},
    },
)
async def export_event_ics(
    event_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> Response:
    """Export a single event as an ICS calendar file, in the reader's language."""
    event = await get_or_404(
        session,
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .options(selectinload(Event.group)),
        "Event",
    )

    cal = build_single_event_calendar(event, recipient_locale(user))
    return Response(
        content=cal.to_ical(),
        media_type="text/calendar; charset=utf-8",
    )


# --- Attendance ---


async def _answer_of(
    session: DbSession, event_id: UUID, musician_id: UUID
) -> Attendance | None:
    """A musician's answer to an event, if they gave one."""
    result = await session.execute(
        select(Attendance).where(
            Attendance.event_id == event_id,
            Attendance.musician_id == musician_id,
        )
    )
    return result.scalar_one_or_none()


def _write_answer(
    session: DbSession,
    attendance: Attendance | None,
    event_id: UUID,
    musician_id: UUID,
    body: AttendanceRequest,
) -> Attendance:
    """Set an answer, or create it. The instrument and the comment change only
    when the request carries them."""
    if attendance is None:
        attendance = Attendance(
            event_id=event_id,
            musician_id=musician_id,
            status=body.status,
            alternate_instrument_id=body.alternate_instrument_id,
            comment=body.comment,
        )
        session.add(attendance)
        return attendance

    attendance.status = body.status
    if "alternate_instrument_id" in body.model_fields_set:
        attendance.alternate_instrument_id = body.alternate_instrument_id

    if "comment" in body.model_fields_set:
        attendance.comment = body.comment

    attendance.updated_at = datetime.now(UTC)
    return attendance


async def _clear_answer(
    session: DbSession,
    fanfare: Fanfare,
    attendance: Attendance | None,
    event_id: UUID,
    musician_id: UUID,
) -> AttendanceClearedResponse:
    """Remove an answer and commit. No row is kept for NOT_ANSWERED: a row
    counts as an answer."""
    if attendance is not None:
        await session.delete(attendance)

    await session.commit()
    if attendance is not None:
        _schedule_event_check(fanfare, event_id)

    return AttendanceClearedResponse(
        musician_id=musician_id, status=AttendanceStatus.NOT_ANSWERED
    )


def _written(attendance: Attendance) -> AttendanceWriteResponse:
    """The answer as it was saved."""
    return AttendanceWriteResponse(
        id=attendance.id,
        event_id=attendance.event_id,
        musician_id=attendance.musician_id,
        status=attendance.status,
        alternate_instrument_id=attendance.alternate_instrument_id,
        comment=attendance.comment,
    )


def _schedule_answer_notice(
    event_id: UUID, musician_id: UUID, change_id: UUID, editor_id: UUID
) -> None:
    """Queue the check that tells a musician the board changed their answer."""
    schedule_debounced(
        evaluate_attendance,
        str(event_id),
        str(musician_id),
        str(change_id),
        str(editor_id),
    )


@router.put(
    "/events/{event_id}/attendance",
    summary="Set attendance",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Event not found"},
    },
)
async def set_attendance(
    event_id: UUID,
    body: AttendanceRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> AttendanceWriteResponse | AttendanceClearedResponse:
    """Set or update attendance for the current musician (upsert).
    NOT_ANSWERED removes the answer."""
    await get_or_404(
        session,
        select(Event).where(Event.id == event_id, Event.fanfare_id == fanfare.id),
        "Event",
    )

    attendance = await _answer_of(session, event_id, musician.id)
    # Their own answer is news to nobody: it closes any announcement of a
    # board edit still waiting.
    await close_board_notice(session, event_id, musician.id)

    if body.status == AttendanceStatus.NOT_ANSWERED:
        return await _clear_answer(session, fanfare, attendance, event_id, musician.id)

    await check_line_up_instrument(session, fanfare.id, body.alternate_instrument_id)
    attendance = _write_answer(session, attendance, event_id, musician.id, body)

    await session.commit()
    await session.refresh(attendance)

    _schedule_event_check(fanfare, event_id)

    return _written(attendance)


@router.put(
    "/events/{event_id}/attendance/{musician_id}",
    summary="Set attendance for a musician (board only)",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Event or musician not found"},
    },
)
async def set_board_attendance(
    event_id: UUID,
    musician_id: UUID,
    body: AttendanceRequest,
    fanfare: BandFanfare,
    current_musician: BoardMember,
    user: CurrentUser,
    session: DbSession,
) -> AttendanceWriteResponse | AttendanceClearedResponse:
    """Set or update attendance for any musician (board members only)."""
    event = await get_or_404(
        session,
        select(Event).where(Event.id == event_id, Event.fanfare_id == fanfare.id),
        "Event",
    )

    # Guests off the line-up are deliberately markable — they get brought in for
    # one event. Somebody invited who never accepted has no membership to mark.
    musician_result = await session.execute(
        select(Musician).where(
            Musician.id == musician_id,
            Musician.fanfare_id == fanfare.id,
        )
    )
    target_musician = musician_result.scalar_one_or_none()
    # A member who left has no answer to the events still to come: leaving
    # took them away, and the board cannot put one back.
    left_before = (
        target_musician is not None
        and target_musician.left_at is not None
        and is_upcoming(event, datetime.now(UTC))
    )
    if not target_musician or left_before:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Musician not found",
        )

    attendance = await _answer_of(session, event_id, musician_id)

    # The board's answers for someone else are announced to them once the edits
    # settle, against the answer they had before the first one. Clearing an
    # answer is not announced on its own, as before. One's own answer is news
    # to nobody, so it closes any announcement still waiting.
    change_id: UUID | None = None
    if musician_id == current_musician.id:
        await close_board_notice(session, event_id, musician_id)
    else:
        change_id = await note_board_edit(
            session, event_id, musician_id, body.status, attendance
        )

    if body.status == AttendanceStatus.NOT_ANSWERED:
        cleared = await _clear_answer(
            session, fanfare, attendance, event_id, musician_id
        )
        if change_id:
            _schedule_answer_notice(event_id, musician_id, change_id, user.id)

        return cleared

    await check_line_up_instrument(session, fanfare.id, body.alternate_instrument_id)

    attendance = _write_answer(session, attendance, event_id, musician_id, body)

    await session.commit()
    await session.refresh(attendance)

    _schedule_event_check(fanfare, event_id)
    if change_id:
        _schedule_answer_notice(event_id, musician_id, change_id, user.id)

    return _written(attendance)
