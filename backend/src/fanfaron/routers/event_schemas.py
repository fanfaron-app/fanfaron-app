"""Requests and responses of the event routes, shared with the lists of event
groups and of every band."""

from collections.abc import Sequence
from datetime import date, datetime
from uuid import UUID

from pydantic import Field, model_validator

from fanfaron.models import (
    AttendanceStatus,
    ConfirmationStatus,
    Diet,
    Event,
    EventGroup,
    EventGroupOrganizer,
    EventOrganizer,
    EventType,
    Setlist,
)
from fanfaron.routers.dependencies import RequestModel
from fanfaron.routers.instruments import InstrumentRefResponse
from fanfaron.routers.setlists import setlist_timing
from fanfaron.schemas import DocModel
from fanfaron.services.attachments import AttachmentResponse
from fanfaron.services.event_listing import THROUGH_MAX
from fanfaron.services.playability import PlayabilityResponse
from fanfaron.services.roster import has_left
from fanfaron.services.visibility import visible_identity, visible_name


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

    is_draft: bool = False
    """Whether only the board sees the event, until it publishes it."""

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


class EventAttachmentReorderRequest(RequestModel):
    attachment_ids: list[UUID]
    """Attachment IDs in the desired order (exactly the event's attachments)."""


THROUGH_DESCRIPTION = (
    "The id of an event the first page must reach: the page holds every event "
    f"of the period up to it, {THROUGH_MAX} at most. Ignored when the event is "
    "not in the list, or when the id is not a valid one."
)


def group_ref(
    event: Event, groups: dict[UUID, EventGroup]
) -> EventGroupRefResponse | None:
    """The group of an event, as a row shows it."""
    group = groups.get(event.group_id) if event.group_id is not None else None
    if group is None:
        return None

    return EventGroupRefResponse(id=group.id, name=group.name)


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

    deleted_at: datetime | None = None
    """When the event was deleted. Only the board sees such an event, when the
    list asks for the `DELETED` status."""

    is_draft: bool = False
    """Whether the board still prepares the event. Only the board sees a draft,
    when a list asks for the `DRAFT` status."""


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
    deleted_at: datetime | None = None
    """When the event was deleted. Only the board sees such an event, and
    nobody edits it until the board restores it."""

    erased_on: date | None = None
    """The last day the board can restore a deleted event."""

    is_draft: bool = False
    """Whether the board still prepares the event. Only the board sees a draft,
    and nobody answers it."""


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


def serialize_attached_setlist(setlist: Setlist) -> AttachedSetlistResponse:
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
