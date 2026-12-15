import secrets
from base64 import b64decode, b64encode
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid7
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, status
from fastapi.responses import Response
from pydantic import Field, model_validator
from sqlalchemy import ColumnElement, and_, delete, func, or_, tuple_, update
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    AttendanceStatus,
    ConfirmationStatus,
    Diet,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupOrganizer,
    EventOrganizer,
    EventSetlist,
    EventType,
    Expense,
    Fanfare,
    HeldTopic,
    Instrument,
    Musician,
    Pupitre,
    Setlist,
    SetlistItem,
    User,
    feature_available,
    feature_flags,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    BoardMember,
    CurrentUser,
    DbSession,
    RequestModel,
    allowed_when_read_only,
    can_edit_event,
    defer_follow_ups,
    require_board,
    require_event_editor,
    require_feature,
)
from fanfaron.routers.instruments import InstrumentRefResponse
from fanfaron.routers.setlists import setlist_timing
from fanfaron.schemas import DocModel
from fanfaron.services import billing_notices, filetype, images
from fanfaron.services.activity import (
    record_event_created,
)
from fanfaron.services.attachments import (
    ALLOWED_ATTACHMENT_TYPES,
    MAX_ATTACHMENTS,
    AttachmentResponse,
    read_valid_files,
    serialize_attachment,
)
from fanfaron.services.billing import (
    end_for_band_deletion,
    resume_for_band_restored,
)
from fanfaron.services.calendar import (
    build_fanfare_calendar_url,
    build_fanfare_confirmed_calendar_url,
    build_public_calendar_url,
    build_single_event_calendar,
)
from fanfaron.services.deletion import deletion_due_at
from fanfaron.services.event_dates import (
    check_dates,
    conflict_type,
    ended_list_clause,
    imminent_clause,
    is_upcoming,
    past_list_clause,
    upcoming_clause,
    upcoming_list_clause,
)
from fanfaron.services.event_groups import (
    band_group,
    delete_group_files,
    drop_empty_groups,
    groups_of,
    may_put_in_group,
    may_take_out_of_group,
)
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.held_notifications import hold, hold_change, release
from fanfaron.services.logos import check_logo, delete_logo_files, store_logo
from fanfaron.services.notifications import (
    _get_board_musician_ids,
    notify_event_deleted,
    recipient_locale,
)
from fanfaron.services.playability import (
    PlayabilityResponse,
    compute_playability,
    is_complete,
    load_playability_status,
)
from fanfaron.services.roster import band_access_clauses, has_left, on_roster_clauses
from fanfaron.services.storage import logo_url, private_files
from fanfaron.services.thumbnails import remove as remove_thumbnail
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
    schedule_thumbnail,
)

# Events-section endpoints are gated by the band's events toggle.
router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["events"],
    dependencies=[Depends(require_feature("events"))],
)
# Band-level endpoints (info, settings, logo, deletion) stay reachable even when
# the events section is disabled.
band_router = APIRouter(prefix="/api/fanfare/{slug}", tags=["fanfare"])


# --- Request / Response models ---


class FeatureFlagsResponse(DocModel):
    """The band's toggles, one field per entry of `FEATURE_TOGGLES`.

    Written out field by field even though `feature_flags()` builds the dict
    from that tuple: adding a toggle there and not here fails on the first call
    instead of quietly dropping a flag the settings page needs.
    """

    announcements_enabled: bool
    events_enabled: bool
    partitions_enabled: bool
    setlists_enabled: bool
    expenses_enabled: bool
    playability_enabled: bool
    """A behaviour inside the events section rather than a section of its own."""


class FanfareDetailResponse(FeatureFlagsResponse):
    """The band as its own pages read it, toggles included."""

    id: UUID
    name: str
    slug: str
    tagline: str | None
    logo: str | None
    deletion_scheduled_for: datetime | None
    """When the band goes away, or null while nobody has asked. The date rather
    than the request time and the grace period: whoever carries the deletion out
    owns when it happens."""

    max_attachment_size: int
    calendar_url: str
    calendar_confirmed_url: str
    """Same calendar, confirmed events only."""

    public_calendar_url: str
    """The band's public calendar, for its website: its confirmed public
    events, with their name, dates and place only. The same for every member."""


class MusicianMembershipResponse(DocModel):
    """The reader's own membership in this band."""

    id: UUID
    is_board: bool
    is_pending: bool
    """Always false: someone invited reads nothing of the band until they
    accept. Kept for the apps already installed."""
    role: str
    primary_instrument_id: UUID | None
    share_email: bool
    share_phone: bool


class FanfareSettingsResponse(FeatureFlagsResponse):
    """The band identity as the settings page leaves it."""

    id: UUID
    name: str
    slug: str
    tagline: str | None
    logo: str | None


class FanfareLogoResponse(DocModel):
    """Where the freshly stored logo can be read from."""

    logo: str | None


class DeletionCancelledResponse(DocModel):
    """The scheduled deletion was called off."""

    status: str


class DeletionScheduledResponse(DocModel):
    """When the band is due to go away."""

    deletion_scheduled_for: datetime | None


class FanfareInfoResponse(DocModel):
    """Everything a client needs on entering a band: the band, the reader's own
    membership, and the instrument sections to choose from."""

    fanfare: FanfareDetailResponse
    musician: MusicianMembershipResponse
    instruments: list[InstrumentRefResponse]
    """The line-up: the instruments the band plays."""

    other_instruments: list[InstrumentRefResponse] = []
    """Instruments the band does not play but keeps sheet music for, such as
    the conductor's score. They carry parts, nothing else."""


class MatrixMusicianResponse(DocModel):
    """One row of the attendance table."""

    id: UUID
    name: str
    instrument_id: UUID | None
    instrument_kind: str | None


class MatrixEventResponse(DocModel):
    """One column of the attendance table."""

    id: UUID
    name: str | None
    start_date: datetime
    all_day: bool
    confirmation_status: ConfirmationStatus
    event_type: EventType | None
    group: "EventGroupRefResponse | None" = None
    """The group the event is part of. A page holds every event of the groups
    it reaches, in the same period."""


class AttendanceMatrixResponse(DocModel):
    """A cross-table of events against members, with every answer in one call."""

    current_musician_id: UUID
    is_board: bool
    instruments: list[InstrumentRefResponse]
    musicians: list[MatrixMusicianResponse]
    events: list[MatrixEventResponse]
    attendances: dict[str, str]
    """Keyed `"{event_id}:{musician_id}"`, so a cell is one lookup. A pair with
    no answer is simply absent."""
    next_cursor: str | None = None
    """The next page, when the request set a limit and more events follow."""


class EventCreateRequest(RequestModel):
    name: str | None = Field(default=None, max_length=200)
    """Event name (optional; falls back to the event type for display)."""

    start_date: datetime
    """Event start date and time."""

    end_date: datetime | None = None
    """Event end date and time (optional). For an all-day event, its last day."""

    all_day: bool = False
    """Whether the event takes whole days. Its dates are then days at 00:00 UTC,
    and the end is empty for a single day."""

    location: str | None = None
    """Event location."""

    gps_lat: float | None = None
    """GPS latitude."""

    gps_lon: float | None = None
    """GPS longitude."""

    notes: str | None = None
    """Additional notes."""

    private_notes: str | None = None
    """Notes only board members and the event's organizers may read."""

    event_type: EventType | None = None
    """Event type (optional)."""

    is_public: bool | None = None
    """Whether the event is on the band's public calendar. Left out, it is
    not: the app sends the default it shows, which follows the type."""

    meal_provided: bool | None = None
    """Whether the musicians are fed at the event. Left out, they are not."""

    organizer_ids: list[UUID] | None = None
    """Board member IDs to set as event organizers (defaults to creator)."""

    group_id: UUID | None = None
    """The band's group the event is part of: a festival, a weekend, a tour."""

    new_group_name: str | None = Field(default=None, min_length=1, max_length=200)
    """The name of a new group to put the event in, made with it. Not with
    `group_id`."""

    @model_validator(mode="after")
    def _one_group(self) -> "EventCreateRequest":
        """A group to join, or one to make: not both."""
        if self.group_id is not None and self.new_group_name is not None:
            raise ValueError("Send group_id or new_group_name, not both")
        return self


class EventUpdateRequest(RequestModel):
    name: str | None = None
    """Event name."""

    start_date: datetime | None = None
    """Event start date and time."""

    end_date: datetime | None = None
    """Event end date and time."""

    all_day: bool | None = None
    """Whether the event takes whole days. Send the dates with it."""

    location: str | None = None
    """Event location."""

    gps_lat: float | None = None
    """GPS latitude."""

    gps_lon: float | None = None
    """GPS longitude."""

    notes: str | None = None
    """Additional notes."""

    private_notes: str | None = None
    """Notes only board members and the event's organizers may read."""

    event_type: EventType | None = None
    """Event type."""

    confirmation_status: ConfirmationStatus | None = None
    """Event confirmation status."""

    is_public: bool | None = None
    """Whether the event is on the band's public calendar. Changing the type
    leaves it as it is."""

    meal_provided: bool | None = None
    """Whether the musicians are fed at the event."""

    organizer_ids: list[UUID] | None = None
    """Board member IDs to set as event organizers."""

    group_id: UUID | None = None
    """The band's group the event is part of. Null takes it out of its group,
    which goes once it holds no event. Board members; an organizer of a group
    takes an event out of it, and puts in it an event they organize."""

    new_group_name: str | None = Field(default=None, min_length=1, max_length=200)
    """The name of a new group to move the event to, made with it. Not with
    `group_id`. Board members only."""

    @model_validator(mode="after")
    def _start_kept(self) -> "EventUpdateRequest":
        """An event always has a start: one may be sent, not taken away."""
        if "start_date" in self.model_fields_set and self.start_date is None:
            raise ValueError("start_date cannot be null")
        return self

    @model_validator(mode="after")
    def _one_group(self) -> "EventUpdateRequest":
        """A group to join, or one to make: not both."""
        if "group_id" in self.model_fields_set and self.new_group_name is not None:
            raise ValueError("Send group_id or new_group_name, not both")
        return self


class AttendanceRequest(RequestModel):
    status: AttendanceStatus
    """Attendance status."""

    alternate_instrument_id: UUID | None = None
    """Alternate instrument ID (optional)."""

    comment: str | None = None
    """Optional comment from the musician."""


class FanfareSettingsRequest(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Fanfare name."""

    tagline: str | None = None
    """Fanfare tagline."""

    announcements_enabled: bool | None = None
    """Whether the announcements section is enabled for this band."""

    events_enabled: bool | None = None
    """Whether the events section is enabled for this band."""

    partitions_enabled: bool | None = None
    """Whether the sheet music section is enabled for this band."""

    setlists_enabled: bool | None = None
    """Whether setlists are enabled (requires partitions)."""

    expenses_enabled: bool | None = None
    """Whether the expenses section is enabled (requires events)."""

    playability_enabled: bool | None = None
    """Whether playability is computed for events (requires events)."""


class EventAttachmentReorderRequest(RequestModel):
    attachment_ids: list[UUID]
    """Attachment IDs in the desired order (exactly the event's attachments)."""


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
    after = _decode_event_cursor(cursor)
    sort_key = tuple_(col(Event.start_date), col(Event.id))
    return stmt.where(sort_key > after if ascending else sort_key < after)


THROUGH_MAX = 500
"""The most events a first page may hold to reach the event asked for."""

THROUGH_DESCRIPTION = (
    "The id of an event the first page must reach: the page holds every event "
    f"of the period up to it, {THROUGH_MAX} at most. Ignored when the event is "
    "not in the list, or when the id is not a valid one."
)


def _through_id(through: str | None) -> UUID | None:
    """The event a first page must reach. A link may carry a broken id: the
    list then opens as usual."""
    try:
        return UUID(through) if through else None
    except ValueError:
        return None


async def reaching_limit(
    session: DbSession,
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
    count = await session.scalar(
        select(func.count()).select_from(up_to.order_by(None).subquery())
    )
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
    session: DbSession,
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
        count = await session.scalar(
            select(func.count()).select_from(up_to.order_by(None).subquery())
        )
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


def group_ref(
    event: Event, groups: dict[UUID, EventGroup]
) -> EventGroupRefResponse | None:
    """The group of an event, as a row shows it."""
    group = groups.get(event.group_id) if event.group_id is not None else None
    if group is None:
        return None
    return EventGroupRefResponse(id=group.id, name=group.name)


async def _set_group(
    session: DbSession,
    event: Event,
    fanfare_id: UUID,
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
        group = EventGroup(fanfare_id=fanfare_id, name=name)
        session.add(group)
        await session.flush()
        event.group_id = group.id
    elif group_id is not None:
        event.group_id = (await band_group(session, fanfare_id, group_id)).id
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


_DEFAULT_STATUSES = [ConfirmationStatus.PENDING, ConfirmationStatus.CONFIRMED]


def _parse_statuses(raw: str | None) -> list[str]:
    """Parse a CSV string of confirmation statuses, falling back to defaults."""
    if not raw:
        return list(_DEFAULT_STATUSES)
    values = [v.strip().upper() for v in raw.split(",") if v.strip()]
    valid = {s.value for s in ConfirmationStatus}
    parsed = [v for v in values if v in valid]
    return parsed or list(_DEFAULT_STATUSES)


def _parse_event_types(raw: str | None) -> list[str]:
    """Parse a CSV string of event types, keeping only valid enum values."""
    if not raw:
        return []
    values = [v.strip().upper() for v in raw.split(",") if v.strip()]
    valid = {t.value for t in EventType}
    return [v for v in values if v in valid]


# --- Helpers ---


def _logo_url(fanfare: Fanfare) -> str | None:
    """Build the public URL for a fanfare logo."""
    return logo_url(fanfare.logo)


def _deletion_scheduled_for(fanfare: Fanfare) -> datetime | None:
    """The date the band goes away, or None while nobody has asked for it.

    The client is given the date rather than the request time and the grace
    period: whoever carries out the deletion owns when it happens.
    """
    return deletion_due_at(fanfare)


async def _note_board_answer(
    session: DbSession,
    event_id: UUID,
    musician_id: UUID,
    before: Attendance | None,
) -> UUID:
    """Record a board edit to someone's answer, for the check that announces it.

    The first edit of a burst keeps the answer from before it. Each edit stamps
    a new change id, so only the check queued by the last one acts. One upsert,
    so two edits arriving together cannot both open a notice.
    """
    change_id = uuid7()
    now = datetime.now(UTC)
    insert = (
        postgresql_insert
        if session.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    await session.execute(
        insert(AttendanceNotice)
        .values(
            event_id=event_id,
            musician_id=musician_id,
            status_before=before.status if before else AttendanceStatus.NOT_ANSWERED,
            instrument_before=before.alternate_instrument_id if before else None,
            change_id=change_id,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["event_id", "musician_id"],
            set_={"change_id": change_id, "updated_at": now},
        )
    )
    return change_id


async def _close_board_notice(
    session: DbSession, event_id: UUID, musician_id: UUID
) -> None:
    """Drop the announcement of a board edit the musician has answered over."""
    await session.execute(
        delete(AttendanceNotice).where(
            col(AttendanceNotice.event_id) == event_id,
            col(AttendanceNotice.musician_id) == musician_id,
        )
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


async def _resync_playability_baselines(session: DbSession, fanfare_id: UUID) -> None:
    """Re-seed the notified playability state of a band's upcoming events.

    Nothing keeps that reference current while playability is off, so without
    this the first answer after switching it back on would compare against a
    stale state and announce a flip nobody witnessed.
    """
    result = await session.execute(
        select(Event).where(
            Event.fanfare_id == fanfare_id,
            upcoming_clause(datetime.now(UTC)),
        )
    )
    for event in result.scalars().all():
        event.notified_complete = is_complete(
            await load_playability_status(session, event)
        )
    await session.commit()


async def _validate_organizer_ids(
    organizer_ids: list[UUID], fanfare_id: UUID, session: DbSession
) -> None:
    """Validate that all organizer_ids are on the fanfare's line-up. Organizing
    is a standing responsibility, so guests are not eligible."""
    if not organizer_ids:
        return
    result = await session.execute(
        select(Musician.id).where(
            col(Musician.id).in_(organizer_ids),
            Musician.fanfare_id == fanfare_id,
            *on_roster_clauses(),
        )
    )
    found_ids = set(result.scalars().all())
    missing = set(organizer_ids) - found_ids
    if missing:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_ORGANIZERS,
            detail="Invalid organizer IDs: must be active musicians",
        )


class ConflictResponse(DocModel):
    """Another event the reader is expected at, overlapping this one.

    Carries its band's identity because the aggregated view shows conflicts
    across every band the reader plays in, not just this one.
    """

    type: str
    """`overlap` when the dates cross, `same_day` when they merely share a day."""

    event_name: str | None
    """The other event's own name. Null when it has none: the client then calls
    it by its type, in the reader's language."""

    event_type: EventType | None
    event_group_name: str | None = None
    """The name of the other event's group, when it has one: out of its group,
    the client names the event after it."""

    event_id: UUID
    fanfare_name: str
    fanfare_slug: str
    fanfare_logo: str | None
    confirmation_status: ConfirmationStatus
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    my_status: str | None
    """The reader's answer to the other event, when they have given one."""


class EventGroupRefResponse(DocModel):
    """The group an event is part of: a festival, a weekend, a tour."""

    id: UUID
    name: str


class EventRowResponse(DocModel):
    """An event as a list row shows it, in one band or across them."""

    id: UUID
    name: str | None
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    ends_at: datetime
    """When the event is over. A timed event without an end is taken to last a
    day, so this is not always a time to show."""

    location: str | None
    gps_lat: float | None
    gps_lon: float | None
    event_type: EventType | None
    confirmation_status: ConfirmationStatus
    my_status: str | None
    """The reader's own answer, absent from the row when they have not given
    one."""

    my_alternate_instrument_kind: str | None = None
    """The instrument the reader answered with, when it is not their main one."""

    group: EventGroupRefResponse | None = None
    """The group the event is part of. A page of a list holds every event of
    the groups it reaches, in the same list."""


class EventSummaryResponse(EventRowResponse):
    """An event as the band's list shows it: a row, plus what clashes."""

    conflicts: list["ConflictResponse"]


class EventListResponse(DocModel):
    """One page of events, in the order the filter asked for."""

    items: list[EventSummaryResponse]
    next_cursor: str | None


class EventCreatedResponse(DocModel):
    """The event that was just created, without the people around it yet."""

    id: UUID
    name: str | None
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    location: str | None
    event_type: EventType | None
    confirmation_status: ConfirmationStatus


class EventUpdatedResponse(DocModel):
    """The event as the edit left it. No `event_type`: the edit route does not
    change it, so it does not report it either."""

    id: UUID
    name: str | None
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    location: str | None
    confirmation_status: ConfirmationStatus
    group: EventGroupRefResponse | None = None
    """The group the event is part of, such as the one the edit made."""


class EventAttachmentsResponse(DocModel):
    """An event's files, in the order the event keeps them."""

    attachments: list[AttachmentResponse]


class AttendanceWriteResponse(DocModel):
    """One answer as it now stands."""

    id: UUID
    event_id: UUID
    musician_id: UUID
    status: AttendanceStatus
    alternate_instrument_id: UUID | None
    """The desk they are playing here instead of their usual one."""

    comment: str | None


class AttendanceClearedResponse(DocModel):
    """The answer was withdrawn, so there is no row left to describe.

    Deliberately a shape of its own rather than the one above with everything
    nulled: there is no attendance id to send, and inventing one would say a row
    exists. Order within the union does not matter — Pydantic resolves unions by
    best match, not first match, so a full answer keeps its fields either way
    (measured both ways round).
    """

    musician_id: UUID
    status: AttendanceStatus


class EventBodyResponse(DocModel):
    """The event itself, without the people around it."""

    id: UUID
    name: str | None
    """Optional: an event with no name of its own is labelled from its type."""

    share_code: str
    """The code of its short link."""
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    location: str | None
    gps_lat: float | None
    gps_lon: float | None
    notes: str | None
    private_notes: str | None
    """Null unless this reader may edit the event — the server strips it."""

    event_type: EventType | None
    confirmation_status: ConfirmationStatus
    is_public: bool
    """On the band's public calendar once confirmed."""

    meal_provided: bool
    """Whether the musicians are fed at the event."""

    group: EventGroupRefResponse | None = None
    """The group the event is part of."""

    created_at: datetime
    conflicts: list[ConflictResponse]


class AttendanceResponse(DocModel):
    """One member's answer, or the absence of one."""

    musician_id: UUID
    musician_name: str
    avatar: str | None
    email: str | None
    """Null unless the reader may see it — sharing flags, or the board."""

    phone: str | None
    instrument_id: UUID | None
    """The desk they are playing here: their alternate for this event when they
    picked one, their usual otherwise."""

    instrument_kind: str | None
    status: AttendanceStatus
    comment: str | None
    has_left: bool
    """They have left the band since answering; the answer is kept and marked."""

    off_roster: bool
    """They answered while on the roster and are no longer counted in it."""

    diet: Diet | None
    """What they eat, or null — both where they did not say and where this
    reader does not run the event."""


class OrganizerResponse(DocModel):
    """Somebody named as running this event."""

    musician_id: UUID
    name: str
    avatar: str | None
    email: str | None
    phone: str | None
    has_left: bool
    """No longer in the band: their contact details are no longer served."""


class AttachedSetlistResponse(DocModel):
    """A setlist attached to the event, as the detail page lists them."""

    id: UUID
    name: str
    tune_count: int
    duration_seconds: int
    """The durations of its tunes added up. A tune with no duration adds
    nothing: see `untimed_count`."""

    untimed_count: int
    """How many of its tunes have no duration."""

    first_piece_id: UUID | None
    """Where "play this setlist" starts, or null for an empty one."""


def _serialize_attached_setlist(setlist: Setlist) -> AttachedSetlistResponse:
    """Serialize a setlist as the event's page lists it."""
    timing = setlist_timing(setlist.items)
    ordered = sorted(setlist.items, key=lambda item: item.position)
    return AttachedSetlistResponse(
        id=setlist.id,
        name=setlist.name,
        tune_count=len(setlist.items),
        duration_seconds=timing.duration_seconds,
        untimed_count=timing.untimed_count,
        first_piece_id=ordered[0].piece_id if ordered else None,
    )


class EventDetailResponse(DocModel):
    """Everything the event detail page is built from."""

    event: EventBodyResponse
    can_edit: bool
    attendances: list[AttendanceResponse]
    organizers: list[OrganizerResponse]
    setlists: list[AttachedSetlistResponse]
    attachments: list[AttachmentResponse]
    playability: PlayabilityResponse | None
    """Null for a band with no desks defined: there is nothing to be short of."""

    previous_event_id: UUID | None
    next_event_id: UUID | None


def serialize_organizers(
    organizers: Sequence[EventOrganizer | EventGroupOrganizer],
    *,
    viewer_is_board: bool,
    viewer_user_id: UUID,
) -> list[OrganizerResponse]:
    """Serialize the organizers of an event or a group. Contact fields are filtered for non-board
    viewers per each organizer's sharing flags."""
    result: list[OrganizerResponse] = []
    for c in organizers:
        m = c.musician
        name = visible_name(m)
        email, phone, avatar = (
            visible_identity(
                m, viewer_is_board=viewer_is_board, viewer_user_id=viewer_user_id
            )
            if m is not None
            else (None, None, None)
        )
        result.append(
            OrganizerResponse(
                musician_id=c.musician_id,
                name=name,
                avatar=avatar,
                email=email,
                phone=phone,
                has_left=m is None or has_left(m),
            )
        )
    return result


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


# --- Fanfare info ---


@band_router.get(
    "",
    summary="Get fanfare info",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Fanfare not found"},
    },
)
async def get_fanfare_info(
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> FanfareInfoResponse:
    """Get fanfare details, musician info, instruments, and event types."""
    inst_result = await session.execute(
        select(Instrument)
        .where(Instrument.fanfare_id == fanfare.id)
        .order_by(col(Instrument.position))
    )
    instruments = inst_result.scalars().all()

    return FanfareInfoResponse(
        fanfare=FanfareDetailResponse(
            id=fanfare.id,
            name=fanfare.name,
            slug=fanfare.slug,
            tagline=fanfare.tagline,
            logo=_logo_url(fanfare),
            deletion_scheduled_for=_deletion_scheduled_for(fanfare),
            max_attachment_size=settings.max_attachment_size,
            calendar_url=build_fanfare_calendar_url(musician.calendar_token),
            calendar_confirmed_url=build_fanfare_confirmed_calendar_url(
                musician.calendar_token
            ),
            public_calendar_url=build_public_calendar_url(
                fanfare.public_calendar_token
            ),
            **feature_flags(fanfare),
        ),
        musician=MusicianMembershipResponse(
            id=musician.id,
            is_board=musician.is_board,
            is_pending=False,
            role=musician.role.value,
            primary_instrument_id=musician.primary_instrument_id,
            share_email=musician.share_email,
            share_phone=musician.share_phone,
        ),
        instruments=[
            InstrumentRefResponse(id=i.id, kind=i.kind)
            for i in instruments
            if i.on_line_up
        ],
        other_instruments=[
            InstrumentRefResponse(id=i.id, kind=i.kind)
            for i in instruments
            if not i.on_line_up
        ],
    )


# --- Fanfare settings ---


@band_router.patch(
    "/settings",
    summary="Update fanfare settings",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def update_fanfare_settings(
    body: FanfareSettingsRequest,
    fanfare: BandFanfare,
    session: DbSession,
) -> FanfareSettingsResponse:
    """Update fanfare name and tagline (board members only)."""
    was_playable = feature_available(fanfare, "playability")

    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(fanfare, field, value)

    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    await session.refresh(fanfare)

    if not was_playable and feature_available(fanfare, "playability"):
        await _resync_playability_baselines(session, fanfare.id)

    return FanfareSettingsResponse(
        id=fanfare.id,
        name=fanfare.name,
        slug=fanfare.slug,
        tagline=fanfare.tagline,
        logo=_logo_url(fanfare),
        **feature_flags(fanfare),
    )


@band_router.post(
    "/logo",
    summary="Upload fanfare logo",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        400: {"description": "Invalid file"},
    },
    dependencies=[Depends(require_board)],
)
async def upload_logo(
    file: UploadFile,
    fanfare: BandFanfare,
    session: DbSession,
) -> FanfareLogoResponse:
    """Upload or replace the fanfare logo (board members only)."""
    previous = store_logo(fanfare, await check_logo(file))
    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    delete_logo_files(previous)

    return FanfareLogoResponse(logo=_logo_url(fanfare))


@band_router.delete(
    "/logo",
    summary="Delete fanfare logo",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_logo(
    fanfare: BandFanfare,
    session: DbSession,
) -> None:
    """Delete the fanfare logo (board members only)."""
    delete_logo_files(fanfare.logo)

    fanfare.logo = None
    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()


# --- Events CRUD ---


def _encode_event_cursor(start_date: datetime, event_id: UUID) -> str:
    """Encode a cursor from event sort fields."""
    return b64encode(f"{start_date.isoformat()}|{event_id}".encode()).decode()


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


def _decode_event_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode a cursor into event sort fields."""
    try:
        decoded = b64decode(cursor).decode()
        date_str, id_str = decoded.split("|", 1)
        return datetime.fromisoformat(date_str), UUID(id_str)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid cursor",
        ) from exc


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
    stmt = select(Event).where(Event.fanfare_id == fanfare.id)

    statuses = _parse_statuses(status)
    stmt = stmt.where(col(Event.confirmation_status).in_(statuses))

    types = _parse_event_types(event_type)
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

    # An event over clashes with nothing any more. The upcoming list holds the
    # events over of a group going on: they are left out of the clashes.
    checked = (
        [e for e in events if not e.has_ended()]
        if filter == EventFilter.UPCOMING
        else events
    )
    conflicts_map = (
        {}
        if filter == EventFilter.ENDED
        else await _detect_conflicts(user.id, fanfare, checked, session)
    )
    groups = await groups_of(session, events)

    next_cursor = None
    if has_more and events:
        last = events[-1]
        next_cursor = _encode_event_cursor(last.start_date, last.id)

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
    """Create a new event (board members only)."""
    # Validate organizer_ids if provided, otherwise default to creator
    organizer_ids = (
        body.organizer_ids if body.organizer_ids is not None else [musician.id]
    )
    await _validate_organizer_ids(organizer_ids, fanfare.id, session)
    check_dates(body.start_date, body.end_date, body.all_day)

    event = Event(
        fanfare_id=fanfare.id,
        name=body.name,
        start_date=body.start_date,
        end_date=body.end_date,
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
    )
    session.add(event)
    await session.flush()
    if body.group_id is not None or body.new_group_name is not None:
        # A new event leaves no group: nothing to delete.
        await _set_group(session, event, fanfare.id, body.group_id, body.new_group_name)

    for cid in organizer_ids:
        session.add(EventOrganizer(event_id=event.id, musician_id=cid))

    # Seed the notified state so the first attendance change doesn't spuriously
    # report an event that was born incomplete as "no longer complete".
    if feature_available(fanfare, "playability"):
        event.notified_complete = is_complete(
            await load_playability_status(session, event)
        )

    record_event_created(session, event=event, actor_id=user.id)
    held = await hold(
        session,
        HeldTopic.EVENT_CREATED,
        event.id,
        user.id,
        before=event.confirmation_status,
    )
    await session.commit()
    await session.refresh(event)
    await session.refresh(event, ["group"])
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
    statuses = _parse_statuses(status)
    types = _parse_event_types(event_type)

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
        next_cursor = _encode_event_cursor(events[-1].start_date, events[-1].id)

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
    """Get event details with all attendances."""
    result = await session.execute(
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .options(
            selectinload(Event.organizers)
            .selectinload(EventOrganizer.musician)
            .selectinload(Musician.user),
            selectinload(Event.setlist_links)
            .selectinload(EventSetlist.setlist)
            .selectinload(Setlist.items)
            .selectinload(SetlistItem.piece),
            selectinload(Event.attachments),
            selectinload(Event.group),
        )
    )
    event = result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )

    # Every member reads this page, so the private note is filtered out here
    # rather than hidden by the client. can_edit tells the two cases apart: an
    # empty note and no right to see one both serialize to null. Read before the
    # attendance rows are built, since it gates the diet on each of them too.
    can_edit = await can_edit_event(event.id, musician, session)

    # Load attendances with musician and user info
    att_result = await session.execute(
        select(Attendance)
        .where(Attendance.event_id == event.id)
        .options(
            selectinload(Attendance.musician).selectinload(Musician.user),
            selectinload(Attendance.musician).selectinload(Musician.primary_instrument),
            selectinload(Attendance.alternate_instrument),
        )
    )
    attendances = list(att_result.scalars().all())

    # Load the line-up so non-respondents are listed too. Guests are not on it:
    # they only show up below, once they have an answer.
    all_musicians_result = await session.execute(
        select(Musician)
        .join(User, col(Musician.user_id) == col(User.id))
        .where(
            Musician.fanfare_id == fanfare.id,
            *on_roster_clauses(),
        )
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
        .order_by(func.unaccent(User.name))
    )
    all_musicians = all_musicians_result.scalars().all()
    roster_musician_ids = {m.id for m in all_musicians}

    # Build attendance map keyed by musician_id
    att_by_musician: dict[UUID, Attendance] = {a.musician_id: a for a in attendances}

    # Build response including all active musicians
    attendance_items: list[AttendanceResponse] = []
    for m in all_musicians:
        musician_email, musician_phone, avatar = visible_identity(
            m, viewer_is_board=musician.is_board, viewer_user_id=user.id
        )

        att = att_by_musician.get(m.id)
        if att:
            attendance_items.append(
                AttendanceResponse(
                    musician_id=m.id,
                    musician_name=visible_name(m),
                    avatar=avatar,
                    email=musician_email,
                    phone=musician_phone,
                    instrument_id=(
                        att.alternate_instrument_id
                        if att.alternate_instrument_id
                        else m.primary_instrument_id
                    ),
                    instrument_kind=(
                        att.alternate_instrument.kind
                        if att.alternate_instrument
                        else (
                            m.primary_instrument.kind if m.primary_instrument else None
                        )
                    ),
                    status=att.status,
                    comment=att.comment,
                    has_left=False,
                    off_roster=False,
                    diet=visible_diet(m, viewer_may_organize=can_edit),
                )
            )
        else:
            attendance_items.append(
                AttendanceResponse(
                    musician_id=m.id,
                    musician_name=visible_name(m),
                    avatar=avatar,
                    email=musician_email,
                    phone=musician_phone,
                    instrument_id=m.primary_instrument_id,
                    instrument_kind=(
                        m.primary_instrument.kind if m.primary_instrument else None
                    ),
                    status=AttendanceStatus.NOT_ANSWERED,
                    comment=None,
                    has_left=False,
                    off_roster=False,
                    diet=visible_diet(m, viewer_may_organize=can_edit),
                )
            )

    # Add the off-line-up musicians who have an answer: guests brought in for
    # this event, and members who left after answering. Only the former stay
    # editable by the board, hence the two flags.
    for att in attendances:
        if att.musician_id not in roster_musician_ids:
            m = att.musician
            left = m.left_at is not None if m else True
            musician_name = visible_name(m)
            instrument_kind = (
                att.alternate_instrument.kind
                if att.alternate_instrument
                else (m.primary_instrument.kind if m and m.primary_instrument else None)
            )
            instrument_id = (
                att.alternate_instrument_id
                if att.alternate_instrument_id
                else (
                    m.primary_instrument_id if m and m.primary_instrument_id else None
                )
            )
            off_email, off_phone, off_avatar = (
                visible_identity(
                    m, viewer_is_board=musician.is_board, viewer_user_id=user.id
                )
                if m is not None
                else (None, None, None)
            )
            attendance_items.append(
                AttendanceResponse(
                    musician_id=att.musician_id,
                    musician_name=musician_name,
                    avatar=off_avatar,
                    email=off_email,
                    phone=off_phone,
                    instrument_id=instrument_id,
                    instrument_kind=instrument_kind,
                    status=att.status,
                    comment=att.comment,
                    has_left=left,
                    off_roster=True,
                    diet=visible_diet(m, viewer_may_organize=can_edit),
                )
            )

    # Load pupitres for playability calculation (skipped entirely when the band
    # turned playability off, so the query isn't paid for either)
    pupitres: list[Pupitre] = []
    if feature_available(fanfare, "playability"):
        pupitre_result = await session.execute(
            select(Pupitre)
            .join(Instrument, col(Pupitre.instrument_id) == col(Instrument.id))
            .where(Pupitre.fanfare_id == fanfare.id)
            .options(selectinload(Pupitre.instrument))
            .order_by(col(Instrument.position))
        )
        pupitres = list(pupitre_result.scalars().all())

    # Find previous and next events for navigation (chronological order)
    prev_result = await session.execute(
        select(Event.id)
        .where(
            Event.fanfare_id == fanfare.id,
            Event.confirmation_status != "CANCELLED",
            or_(
                col(Event.start_date) < event.start_date,
                and_(
                    col(Event.start_date) == event.start_date,
                    col(Event.id) < event.id,
                ),
            ),
        )
        .order_by(col(Event.start_date).desc(), col(Event.id).desc())
        .limit(1)
    )
    previous_event_id = prev_result.scalar_one_or_none()

    next_result = await session.execute(
        select(Event.id)
        .where(
            Event.fanfare_id == fanfare.id,
            Event.confirmation_status != "CANCELLED",
            or_(
                col(Event.start_date) > event.start_date,
                and_(
                    col(Event.start_date) == event.start_date,
                    col(Event.id) > event.id,
                ),
            ),
        )
        .order_by(col(Event.start_date).asc(), col(Event.id).asc())
        .limit(1)
    )
    next_event_id = next_result.scalar_one_or_none()

    conflicts_map = await _detect_conflicts(user.id, fanfare, [event], session)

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
            group=(
                EventGroupRefResponse(id=event.group.id, name=event.group.name)
                if event.group is not None
                else None
            ),
            created_at=event.created_at,
            conflicts=conflicts_map.get(event.id, []),
        ),
        can_edit=can_edit,
        attendances=attendance_items,
        organizers=serialize_organizers(
            list(event.organizers),
            viewer_is_board=musician.is_board,
            viewer_user_id=user.id,
        ),
        setlists=[
            _serialize_attached_setlist(esl.setlist)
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

    result = await session.execute(
        select(Event).where(Event.id == event_id, Event.fanfare_id == fanfare.id)
    )
    event = result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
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
        await _validate_organizer_ids(organizer_ids, fanfare.id, session)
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
            session, event, fanfare.id, group_id, new_group_name
        )

    for flag in ("all_day", "is_public", "meal_provided"):
        if update_data.get(flag, False) is None:
            del update_data[flag]
    for field, value in update_data.items():
        setattr(event, field, value)
    # Checked only when the dates change: an event saved before a rule was
    # added keeps taking its other edits.
    if update_data.keys() & {"start_date", "end_date", "all_day"}:
        check_dates(event.start_date, event.end_date, event.all_day)

    event.updated_at = datetime.now(UTC)
    # The status is announced once the edits settle, and only if it changed
    # by then: a slip put right at once reaches nobody.
    held_status = None
    if event.confirmation_status != old_status:
        # A burst begun before held notifications keeps its state before, and
        # the check it queued then finds nothing to do. Goes with the columns.
        before = event.status_before_change or old_status
        event.status_before_change = None
        event.status_change_id = None
        held_status = await hold_change(
            session,
            HeldTopic.EVENT_CREATED,
            HeldTopic.EVENT_STATUS,
            event.id,
            user.id,
            before,
        )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    delete_group_files(dropped_files)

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
    """Delete an event and its attendances (board members only)."""
    result = await session.execute(
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .options(
            selectinload(Event.attendances),
            selectinload(Event.organizers),
            selectinload(Event.attachments),
            selectinload(Event.group),
        )
    )
    event = result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )

    attachments = [att.filename for att in event.attachments]

    # Collect IDs before deletion for notification
    present_musician_ids = [
        a.musician_id for a in event.attendances if a.status == AttendanceStatus.PRESENT
    ]
    board_musician_ids = await _get_board_musician_ids(session, fanfare.id)
    mention = event_mention(event)
    ended = event.has_ended()

    # The claims outlive the event, so the money paid back stays in the
    # accounts. The database unlinks them; they keep the event's day.
    await session.execute(
        update(Expense)
        .where(col(Expense.event_id) == event.id)
        .values(spent_on=mention.day(ZoneInfo(settings.default_user_timezone)))
    )
    await session.delete(event)
    group_files = await drop_empty_groups(session, [event.group_id])
    unannounced = await release(session, HeldTopic.EVENT_CREATED, event.id)
    await session.commit()

    # Files after the commit: an object left in a bucket costs storage, a row
    # pointing at a file that is already gone breaks a page.
    for filename in attachments:
        private_files.delete(filename)
        remove_thumbnail(filename)
    delete_group_files(group_files)

    # Before the band heard of it, only the musicians who answered present
    # know the event: they alone hear of its deletion.
    if not ended:
        await notify_event_deleted(
            session,
            present_musician_ids,
            [] if unannounced else board_musician_ids,
            mention,
            user.id,
        )


# --- Attachments ---


async def _save_event_attachments(
    session: DbSession,
    event_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
    start_position: int,
) -> list[EventAttachment]:
    """Write validated files to disk and add attachment rows to the session."""
    created: list[EventAttachment] = []
    # Every refusal first, then every write. `downscale` answers a decompression
    # bomb with a 400, and raising it mid-pass left the files already written in
    # the bucket with no row that names them: 26 MB a request, invisible to every
    # script here, since all of them start from the rows. Writing before the
    # commit is deliberate — see the note on deletion in `delete_event`, which is
    # the same rule seen from the other side — so what had to change is the
    # interleaving, not the order.
    prepared: list[tuple[str, bytes, str]] = []
    for original_name, content, content_type in file_contents:
        data, ctype = await images.downscale(
            content, content_type, images.ATTACHMENT_MAX_EDGE
        )
        prepared.append((original_name, data, ctype))

    for offset, (original_name, data, ctype) in enumerate(prepared):
        ext = filetype.extension_for(ctype)
        filename = f"event-{event_id}-{secrets.token_hex(4)}{ext}"
        private_files.save(data, filename)
        schedule_thumbnail(filename, ctype)
        attachment = EventAttachment(
            event_id=event_id,
            filename=filename,
            original_name=original_name or "attachment",
            content_type=ctype,
            position=start_position + offset,
        )
        session.add(attachment)
        created.append(attachment)
    return created


async def _get_event_with_attachments_or_404(
    session: DbSession, fanfare_id: UUID, event_id: UUID
) -> Event:
    """Load an event of the fanfare with its attachments, or raise 404."""
    result = await session.execute(
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare_id)
        .options(selectinload(Event.attachments))
        .execution_options(populate_existing=True)
    )
    event = result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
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

    event = await _get_event_with_attachments_or_404(session, fanfare.id, event_id)

    if len(event.attachments) + len(files) > MAX_ATTACHMENTS:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS} attachments",
            params={"max": MAX_ATTACHMENTS},
        )

    file_contents = await read_valid_files(files, ALLOWED_ATTACHMENT_TYPES)
    start = max((a.position for a in event.attachments), default=-1) + 1
    await _save_event_attachments(session, event.id, file_contents, start)
    await session.commit()

    event = await _get_event_with_attachments_or_404(session, fanfare.id, event.id)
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

    result = await session.execute(
        select(EventAttachment)
        .join(Event, col(EventAttachment.event_id) == col(Event.id))
        .where(
            EventAttachment.id == attachment_id,
            EventAttachment.event_id == event_id,
            Event.fanfare_id == fanfare.id,
        )
    )
    attachment = result.scalar_one_or_none()
    if not attachment:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Attachment not found",
        )

    private_files.delete(attachment.filename)
    remove_thumbnail(attachment.filename)
    await session.delete(attachment)
    await session.commit()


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

    event = await _get_event_with_attachments_or_404(session, fanfare.id, event_id)
    by_id = {a.id: a for a in event.attachments}

    if set(body.attachment_ids) != set(by_id.keys()):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="attachment_ids must contain exactly all attachment IDs",
        )

    for position, attachment_id in enumerate(body.attachment_ids):
        by_id[attachment_id].position = position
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
    result = await session.execute(
        select(Event)
        .where(Event.id == event_id, Event.fanfare_id == fanfare.id)
        .options(selectinload(Event.group))
    )
    event = result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )

    cal = build_single_event_calendar(event, recipient_locale(user))
    return Response(
        content=cal.to_ical(),
        media_type="text/calendar; charset=utf-8",
    )


# --- Attendance ---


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
) -> AttendanceWriteResponse:
    """Set or update attendance for the current musician (upsert)."""
    event_result = await session.execute(
        select(Event).where(Event.id == event_id, Event.fanfare_id == fanfare.id)
    )
    if not event_result.scalar_one_or_none():
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )

    validated_instrument_id = body.alternate_instrument_id
    if (
        "alternate_instrument_id" in body.model_fields_set
        and body.alternate_instrument_id
    ):
        inst_result = await session.execute(
            select(Instrument).where(
                Instrument.id == body.alternate_instrument_id,
                Instrument.fanfare_id == fanfare.id,
                col(Instrument.on_line_up).is_(True),
            )
        )
        if not inst_result.scalar_one_or_none():
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.INVALID_INSTRUMENT,
                detail="Invalid instrument",
            )

    att_result = await session.execute(
        select(Attendance).where(
            Attendance.event_id == event_id,
            Attendance.musician_id == musician.id,
        )
    )
    attendance: Attendance | None = att_result.scalar_one_or_none()

    if attendance:
        attendance.status = body.status
        if "alternate_instrument_id" in body.model_fields_set:
            attendance.alternate_instrument_id = validated_instrument_id
        if "comment" in body.model_fields_set:
            attendance.comment = body.comment
        attendance.updated_at = datetime.now(UTC)
    else:
        attendance = Attendance(
            event_id=event_id,
            musician_id=musician.id,
            status=body.status,
            alternate_instrument_id=body.alternate_instrument_id,
            comment=body.comment,
        )
        session.add(attendance)

    # Their own answer is news to nobody: it closes any announcement of a
    # board edit still waiting.
    await _close_board_notice(session, event_id, musician.id)

    await session.commit()
    await session.refresh(attendance)

    _schedule_event_check(fanfare, event_id)

    return AttendanceWriteResponse(
        id=attendance.id,
        event_id=attendance.event_id,
        musician_id=attendance.musician_id,
        status=attendance.status,
        alternate_instrument_id=attendance.alternate_instrument_id,
        comment=attendance.comment,
    )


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
    current_musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> AttendanceWriteResponse | AttendanceClearedResponse:
    """Set or update attendance for any musician (board members only)."""
    if not current_musician.is_board:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members only",
        )

    event_result = await session.execute(
        select(Event).where(Event.id == event_id, Event.fanfare_id == fanfare.id)
    )
    event = event_result.scalar_one_or_none()
    if not event:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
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

    att_result = await session.execute(
        select(Attendance).where(
            Attendance.event_id == event_id,
            Attendance.musician_id == musician_id,
        )
    )
    attendance: Attendance | None = att_result.scalar_one_or_none()

    # The board's answers for someone else are announced to them once the edits
    # settle, against the answer they had before the first one. Clearing an
    # answer is not announced on its own, as before. One's own answer is news
    # to nobody, so it closes any announcement still waiting.
    change_id: UUID | None = None
    if musician_id == current_musician.id:
        await _close_board_notice(session, event_id, musician_id)
    else:
        clearing = body.status == AttendanceStatus.NOT_ANSWERED
        waiting = (
            await session.get(AttendanceNotice, (event_id, musician_id))
            if clearing
            else None
        )
        if not clearing or waiting is not None:
            change_id = await _note_board_answer(
                session, event_id, musician_id, attendance
            )

    # NOT_ANSWERED means "remove the response"
    if body.status == AttendanceStatus.NOT_ANSWERED:
        if attendance:
            await session.delete(attendance)
        await session.commit()
        if attendance:
            _schedule_event_check(fanfare, event_id)
        if change_id:
            schedule_debounced(
                evaluate_attendance,
                str(event_id),
                str(musician_id),
                str(change_id),
                str(user.id),
            )
        return AttendanceClearedResponse(
            musician_id=musician_id,
            status=AttendanceStatus.NOT_ANSWERED,
        )

    validated_instrument_id = body.alternate_instrument_id
    if (
        "alternate_instrument_id" in body.model_fields_set
        and body.alternate_instrument_id
    ):
        inst_result = await session.execute(
            select(Instrument).where(
                Instrument.id == body.alternate_instrument_id,
                Instrument.fanfare_id == fanfare.id,
                col(Instrument.on_line_up).is_(True),
            )
        )
        if not inst_result.scalar_one_or_none():
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.INVALID_INSTRUMENT,
                detail="Invalid instrument",
            )

    if attendance:
        attendance.status = body.status
        if "alternate_instrument_id" in body.model_fields_set:
            attendance.alternate_instrument_id = validated_instrument_id
        if "comment" in body.model_fields_set:
            attendance.comment = body.comment
        attendance.updated_at = datetime.now(UTC)
    else:
        attendance = Attendance(
            event_id=event_id,
            musician_id=musician_id,
            status=body.status,
            alternate_instrument_id=body.alternate_instrument_id,
            comment=body.comment,
        )
        session.add(attendance)

    await session.commit()
    await session.refresh(attendance)

    _schedule_event_check(fanfare, event_id)
    if change_id:
        schedule_debounced(
            evaluate_attendance,
            str(event_id),
            str(musician_id),
            str(change_id),
            str(user.id),
        )

    return AttendanceWriteResponse(
        id=attendance.id,
        event_id=attendance.event_id,
        musician_id=attendance.musician_id,
        status=attendance.status,
        alternate_instrument_id=attendance.alternate_instrument_id,
        comment=attendance.comment,
    )


# --- Event Types ---


# --- Fanfare deletion ---


@band_router.post(
    "/request-deletion",
    summary="Request fanfare deletion",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        409: {"description": "Deletion already requested"},
    },
    dependencies=[Depends(require_board), Depends(defer_follow_ups)],
)
@allowed_when_read_only
async def request_deletion(
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> DeletionScheduledResponse:
    """Schedule the fanfare for deletion once its grace period is over."""
    if fanfare.deletion_requested_at:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.DELETION_ALREADY_REQUESTED,
            detail="Deletion already requested",
        )

    now = datetime.now(UTC)
    fanfare.deletion_requested_at = now
    fanfare.updated_at = now
    session.add(fanfare)
    # No payment after this. The period paid stays covered, in case the
    # board cancels the deletion.
    await end_for_band_deletion(session, fanfare, now)
    held = await hold(
        session, HeldTopic.BAND_DELETION, fanfare.id, user.id, before=False
    )
    await session.commit()
    await session.refresh(fanfare)

    await schedule_held(HeldTopic.BAND_DELETION, fanfare.id, held)
    await billing_notices.follow(session, now)

    return DeletionScheduledResponse(
        deletion_scheduled_for=_deletion_scheduled_for(fanfare)
    )


@band_router.post(
    "/cancel-deletion",
    summary="Cancel fanfare deletion",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        409: {"description": "No deletion pending"},
    },
    dependencies=[Depends(require_board), Depends(defer_follow_ups)],
)
@allowed_when_read_only
async def cancel_deletion(
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> DeletionCancelledResponse:
    """Cancel a pending fanfare deletion."""
    if not fanfare.deletion_requested_at:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.NO_DELETION_PENDING,
            detail="No deletion pending",
        )

    now = datetime.now(UTC)
    fanfare.deletion_requested_at = None
    fanfare.updated_at = now
    session.add(fanfare)
    await session.flush()
    # The payments stopped with the deletion request: they go on again.
    await resume_for_band_restored(session, fanfare, now)
    held = await hold(
        session, HeldTopic.BAND_DELETION, fanfare.id, user.id, before=True
    )
    await session.commit()

    await schedule_held(HeldTopic.BAND_DELETION, fanfare.id, held)

    return DeletionCancelledResponse(status="deletion cancelled")
