"""Groups of events: a festival, a weekend, a tour.

The event form puts an event in a group, or makes a new one (see
`routers/events.py`). These routes list the groups, show one with its events,
its notes, its files and its organizers, edit it, add events to it or take
them out, and delete it.

The board edits every group; an organizer of a group edits it too, and may
delete it, but names no organizer (see `services/event_groups.py`).
"""

import secrets
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from pydantic import Field
from sqlalchemy import delete, or_, update
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Attendance,
    ConfirmationStatus,
    Event,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventOrganizer,
    EventType,
    Musician,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    RequestModel,
    require_feature,
)
from fanfaron.routers.events import (
    EventAttachmentReorderRequest,
    EventAttachmentsResponse,
    EventGroupRefResponse,
    EventRowResponse,
    OrganizerResponse,
    _validate_organizer_ids,
    alternate_kind,
    answer_status,
    serialize_organizers,
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.attachments import (
    ALLOWED_ATTACHMENT_TYPES,
    MAX_ATTACHMENTS,
    AttachmentResponse,
    read_valid_files,
    serialize_attachment,
)
from fanfaron.services.event_dates import ended_list_clause, upcoming_list_clause
from fanfaron.services.event_groups import (
    band_group,
    can_edit_group,
    delete_group_files,
    drop_empty_groups,
    may_put_in_group,
    may_take_out_of_group,
    require_group_editor,
)
from fanfaron.services.storage import private_files
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.thumbnails import remove as remove_thumbnail
from fanfaron.tasks import schedule_thumbnail

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["event groups"],
    dependencies=[Depends(require_feature("events"))],
)

CANDIDATES_MAX = 100
"""The most events to come, and over, that "Add events" offers."""


class EventGroupResponse(DocModel):
    """A group as the event form lists it."""

    id: UUID
    name: str
    start_date: datetime
    """When its first event starts."""

    starts_all_day: bool
    """Whether its first event takes whole days: its start is then a day, at
    00:00 UTC."""

    end_date: datetime
    """The end of its last event, or its start when it has no end. An all-day
    event ends on its last day, at 00:00 UTC."""

    ends_all_day: bool
    """Whether the event that ends it takes whole days."""

    ends_at: datetime
    """When its last event is over: the group is still to come until then."""

    event_count: int


class EventGroupDetailResponse(EventGroupResponse):
    """A group with its events, in their order, as its page shows them."""

    notes: str | None
    """What every musician reads: the bus, the lodging, the road book."""

    private_notes: str | None
    """Null unless this reader edits the group: the server strips it."""

    organizers: list[OrganizerResponse]
    attachments: list[AttachmentResponse]
    can_edit: bool
    """The reader edits the group: the board, or one of its organizers."""

    can_manage: bool
    """The reader also names its organizers, deletes it and makes events in
    it: the board."""

    events: list[EventRowResponse]


class EventGroupUpdateRequest(RequestModel):
    """Changes to a group. A field left out stays as it is."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    notes: str | None = None
    private_notes: str | None = None
    organizer_ids: list[UUID] | None = None
    """Its organizers, among the band's line-up. Board members only."""


class EventGroupEventsRequest(RequestModel):
    """The events to put in a group."""

    event_ids: list[UUID] = Field(min_length=1, max_length=CANDIDATES_MAX)


class EventGroupCandidateResponse(DocModel):
    """An event "Add events" offers, with the group it is in, if any."""

    id: UUID
    name: str | None
    event_type: EventType | None
    start_date: datetime
    end_date: datetime | None
    all_day: bool
    confirmation_status: ConfirmationStatus
    group: EventGroupRefResponse | None


def _summary(group: EventGroup, events: list[Event]) -> EventGroupResponse:
    """A group and the dates its events span. `events` is never empty: a
    group with no event left is deleted."""
    first = min(events, key=lambda event: event.start_date)
    last = max(events, key=lambda event: event.end_date or event.start_date)
    return EventGroupResponse(
        id=group.id,
        name=group.name,
        start_date=first.start_date,
        starts_all_day=first.all_day,
        end_date=last.end_date or last.start_date,
        ends_all_day=last.all_day,
        ends_at=max(event.ends_at() for event in events),
        event_count=len(events),
    )


async def _group_with_relations(
    session: DbSession, fanfare_id: UUID, group_id: UUID
) -> EventGroup:
    """The band's group, with its organizers and files, or a 404."""
    group = await band_group(session, fanfare_id, group_id)
    result = await session.execute(
        select(EventGroup)
        .where(EventGroup.id == group.id)
        .options(
            selectinload(EventGroup.organizers)
            .selectinload(EventGroupOrganizer.musician)
            .selectinload(Musician.user),
            selectinload(EventGroup.attachments),
        )
        .execution_options(populate_existing=True)
    )
    return result.scalar_one()


@router.get("/event-groups", summary="List the groups of events")
async def list_event_groups(
    fanfare: BandFanfare,
    session: DbSession,
) -> list[EventGroupResponse]:
    """Every group of the band, the latest to end first. A band makes a few
    a year, so they come in one page."""
    groups = (
        (
            await session.execute(
                select(EventGroup)
                .where(EventGroup.fanfare_id == fanfare.id)
                .options(selectinload(EventGroup.events))
            )
        )
        .scalars()
        .all()
    )
    summaries = [_summary(group, group.events) for group in groups if group.events]
    return sorted(summaries, key=lambda group: group.ends_at, reverse=True)


@router.get(
    "/event-groups/{group_id}",
    summary="A group and its events",
    responses={404: {"description": "Group not found"}},
)
async def get_event_group(
    group_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> EventGroupDetailResponse:
    """A group, with its notes, files and organizers, and each of its events
    with the reader's answer to it."""
    group = await _group_with_relations(session, fanfare.id, group_id)
    can_edit = await can_edit_group(session, group.id, musician)
    events = list(
        (
            await session.execute(
                select(Event)
                .where(Event.group_id == group.id)
                .order_by(col(Event.start_date).asc(), col(Event.id).asc())
            )
        )
        .scalars()
        .all()
    )
    answers = {
        attendance.event_id: attendance
        for attendance in (
            await session.execute(
                select(Attendance)
                .where(
                    Attendance.musician_id == musician.id,
                    col(Attendance.event_id).in_([event.id for event in events]),
                )
                .options(selectinload(Attendance.alternate_instrument))
            )
        )
        .scalars()
        .all()
    }
    ref = EventGroupRefResponse(id=group.id, name=group.name)
    return EventGroupDetailResponse(
        **_summary(group, events).model_dump(),
        notes=group.notes,
        private_notes=group.private_notes if can_edit else None,
        organizers=serialize_organizers(
            list(group.organizers),
            viewer_is_board=musician.is_board,
            viewer_user_id=user.id,
        ),
        attachments=[
            serialize_attachment(attachment)
            for attachment in sorted(group.attachments, key=lambda a: a.position)
        ],
        can_edit=can_edit,
        can_manage=can_edit and musician.is_board,
        events=[
            EventRowResponse(
                id=event.id,
                name=event.name,
                start_date=event.start_date,
                end_date=event.end_date,
                all_day=event.all_day,
                ends_at=event.ends_at(),
                location=event.location,
                gps_lat=event.gps_lat,
                gps_lon=event.gps_lon,
                event_type=EventType(event.event_type) if event.event_type else None,
                confirmation_status=ConfirmationStatus(event.confirmation_status),
                my_status=answer_status(answers.get(event.id)),
                my_alternate_instrument_kind=alternate_kind(
                    answers.get(event.id), musician.primary_instrument_id
                ),
                group=ref,
            )
            for event in events
        ],
    )


@router.patch(
    "/event-groups/{group_id}",
    summary="Edit a group",
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group not found"},
    },
)
async def update_event_group(
    group_id: UUID,
    body: EventGroupUpdateRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> EventGroupRefResponse:
    """Edit a group's name, notes and private notes (board members and its
    organizers), and its organizers (board members only)."""
    group = await band_group(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    changes = body.model_dump(exclude_unset=True)
    organizer_ids = changes.pop("organizer_ids", None)
    if organizer_ids is not None:
        # As with an event: an organizer who named others would spread their
        # rights without the board.
        if not musician.is_board:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.FORBIDDEN,
                detail="Board members only",
            )
        await _validate_organizer_ids(organizer_ids, fanfare.id, session)
        await session.execute(
            delete(EventGroupOrganizer).where(
                col(EventGroupOrganizer.group_id) == group.id
            )
        )
        for organizer_id in dict.fromkeys(organizer_ids):
            session.add(
                EventGroupOrganizer(group_id=group.id, musician_id=organizer_id)
            )
    if "name" in changes:
        name = (changes.pop("name") or "").strip()
        if not name:
            raise ApiError(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                code=ErrorCode.NAME_REQUIRED,
                detail="A group needs a name",
            )
        group.name = name
    for field in ("notes", "private_notes"):
        if field in changes:
            setattr(group, field, (changes[field] or "").strip() or None)
    group.updated_at = datetime.now(UTC)
    session.add(group)
    await session.commit()
    return EventGroupRefResponse(id=group.id, name=group.name)


@router.delete(
    "/event-groups/{group_id}",
    summary="Delete a group",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group not found"},
    },
)
async def delete_event_group(
    group_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete a group and keep its events, with their answers: the board, or
    an organizer of the group. Its files go with it."""
    group = await _group_with_relations(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    files = [attachment.filename for attachment in group.attachments]
    await session.execute(
        update(Event).where(col(Event.group_id) == group.id).values(group_id=None)
    )
    await session.delete(group)
    await session.commit()
    delete_group_files(files)


# --- Its events ---


@router.get(
    "/event-groups/{group_id}/candidates",
    summary="The events a reader may add to a group",
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group not found"},
    },
)
async def list_group_candidates(
    group_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> list[EventGroupCandidateResponse]:
    """The band's events not in the group: those to come, the closest first,
    then those over, the latest first, each up to a limit. An organizer of the
    group is offered only the events they organize, out of any group or in a
    group they organize too: they may take an event out of no other."""
    group = await band_group(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    stmt = (
        select(Event)
        .where(
            Event.fanfare_id == fanfare.id,
            or_(col(Event.group_id).is_(None), col(Event.group_id) != group.id),
        )
        .options(selectinload(Event.group))
    )
    if not musician.is_board:
        theirs = select(EventGroupOrganizer.group_id).where(
            EventGroupOrganizer.musician_id == musician.id
        )
        stmt = (
            stmt.join(EventOrganizer, col(EventOrganizer.event_id) == col(Event.id))
            .where(EventOrganizer.musician_id == musician.id)
            .where(or_(col(Event.group_id).is_(None), col(Event.group_id).in_(theirs)))
        )
    now = datetime.now(UTC)
    coming = stmt.where(upcoming_list_clause(now)).order_by(col(Event.start_date).asc())
    over = stmt.where(ended_list_clause(now)).order_by(col(Event.start_date).desc())
    events = [
        *(await session.execute(coming.limit(CANDIDATES_MAX))).scalars().all(),
        *(await session.execute(over.limit(CANDIDATES_MAX))).scalars().all(),
    ]
    return [
        EventGroupCandidateResponse(
            id=event.id,
            name=event.name,
            event_type=EventType(event.event_type) if event.event_type else None,
            start_date=event.start_date,
            end_date=event.end_date,
            all_day=event.all_day,
            confirmation_status=ConfirmationStatus(event.confirmation_status),
            group=(
                EventGroupRefResponse(id=event.group.id, name=event.group.name)
                if event.group is not None
                else None
            ),
        )
        for event in events
    ]


@router.post(
    "/event-groups/{group_id}/events",
    summary="Add events to a group",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Not allowed to add one of these events"},
        404: {"description": "Group or event not found"},
    },
)
async def add_group_events(
    group_id: UUID,
    body: EventGroupEventsRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Put events in a group, taking them out of theirs: the board, or an
    organizer of the group for the events they organize. A group left with
    no event goes."""
    group = await band_group(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    ids = list(dict.fromkeys(body.event_ids))
    events = list(
        (
            await session.execute(
                select(Event).where(
                    col(Event.id).in_(ids), Event.fanfare_id == fanfare.id
                )
            )
        )
        .scalars()
        .all()
    )
    if len(events) != len(ids):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )
    left: list[UUID | None] = []
    for event in events:
        if event.group_id == group.id:
            continue
        # Like a change of group on the event itself: it takes the right to
        # put it in this group, and the right to take it out of its own.
        allowed = await may_put_in_group(session, event.id, group.id, musician)
        if allowed and event.group_id is not None:
            allowed = await may_take_out_of_group(session, event.group_id, musician)
        if not allowed:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.FORBIDDEN,
                detail="Not allowed to add this event",
            )
        left.append(event.group_id)
        event.group_id = group.id
        session.add(event)
    files = await drop_empty_groups(session, left)
    await session.commit()
    delete_group_files(files)


@router.delete(
    "/event-groups/{group_id}/events/{event_id}",
    summary="Take an event out of a group",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group or event not found"},
    },
)
async def remove_group_event(
    group_id: UUID,
    event_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Take an event out of a group and keep it: the board, or an organizer of
    the group. A group left with no event goes, with its files."""
    group = await band_group(session, fanfare.id, group_id)
    if not await may_take_out_of_group(session, group.id, musician):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Board members or the group's organizers only",
        )
    event = (
        await session.execute(
            select(Event).where(
                Event.id == event_id,
                Event.fanfare_id == fanfare.id,
                Event.group_id == group.id,
            )
        )
    ).scalar_one_or_none()
    if event is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found in this group",
        )
    event.group_id = None
    session.add(event)
    files = await drop_empty_groups(session, [group.id])
    await session.commit()
    delete_group_files(files)


# --- Its files ---


def _attachments_of(group: EventGroup) -> EventAttachmentsResponse:
    """A group's files, in their order."""
    return EventAttachmentsResponse(
        attachments=[
            serialize_attachment(attachment)
            for attachment in sorted(group.attachments, key=lambda a: a.position)
        ]
    )


@router.post(
    "/event-groups/{group_id}/attachments",
    status_code=status.HTTP_201_CREATED,
    summary="Add files to a group",
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group not found"},
    },
)
async def add_group_attachments(
    group_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    files: list[UploadFile] = [],  # noqa: B006
) -> EventAttachmentsResponse:
    """Attach files to a group, with the limits of an event's."""
    group = await _group_with_relations(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    if len(group.attachments) + len(files) > MAX_ATTACHMENTS:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS} attachments",
            params={"max": MAX_ATTACHMENTS},
        )
    contents = await read_valid_files(files, ALLOWED_ATTACHMENT_TYPES)
    await ensure_room(session, fanfare.id, received(contents))
    # Every refusal first, then every write, as for an event's files.
    prepared = [
        (name, *await images.downscale(content, ctype, images.ATTACHMENT_MAX_EDGE))
        for name, content, ctype in contents
    ]
    start = max((a.position for a in group.attachments), default=-1) + 1
    for offset, (original_name, data, ctype) in enumerate(prepared):
        filename = (
            f"group-{group.id}-{secrets.token_hex(4)}{filetype.extension_for(ctype)}"
        )
        private_files.save(data, filename)
        schedule_thumbnail(filename, ctype)
        session.add(
            EventGroupAttachment(
                group_id=group.id,
                filename=filename,
                original_name=original_name or "attachment",
                content_type=ctype,
                size=len(data),
                position=start + offset,
            )
        )
    await session.commit()
    return _attachments_of(await _group_with_relations(session, fanfare.id, group.id))


@router.delete(
    "/event-groups/{group_id}/attachments/{attachment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a file of a group",
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "File not found"},
    },
)
async def delete_group_attachment(
    group_id: UUID,
    attachment_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete one file of a group."""
    group = await band_group(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    attachment = (
        await session.execute(
            select(EventGroupAttachment).where(
                EventGroupAttachment.id == attachment_id,
                EventGroupAttachment.group_id == group.id,
            )
        )
    ).scalar_one_or_none()
    if attachment is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Attachment not found",
        )
    filename = attachment.filename
    await session.delete(attachment)
    await session.commit()
    private_files.delete(filename)
    remove_thumbnail(filename)


@router.patch(
    "/event-groups/{group_id}/attachments",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Reorder a group's files",
    responses={
        403: {"description": "Not a board member nor an organizer of the group"},
        404: {"description": "Group not found"},
    },
)
async def reorder_group_attachments(
    group_id: UUID,
    body: EventAttachmentReorderRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Reorder the files of a group."""
    group = await _group_with_relations(session, fanfare.id, group_id)
    await require_group_editor(session, group.id, musician)
    by_id = {attachment.id: attachment for attachment in group.attachments}
    if set(body.attachment_ids) != set(by_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="attachment_ids must contain exactly all attachment IDs",
        )
    for position, attachment_id in enumerate(body.attachment_ids):
        by_id[attachment_id].position = position
    await session.commit()
