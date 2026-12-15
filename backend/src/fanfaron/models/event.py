from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Optional
from uuid import UUID, uuid7

from sqlalchemy import false
from sqlmodel import Field, Relationship

from fanfaron.models.labels import join
from fanfaron.models.share_code import ShareCodeMixin
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_day

if TYPE_CHECKING:
    from fanfaron.models.attendance import Attendance
    from fanfaron.models.event_group import EventGroup
    from fanfaron.models.event_organizer import EventOrganizer
    from fanfaron.models.expense import Expense
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.setlist import EventSetlist


class Event(TimestampMixin, ShareCodeMixin, table=True):
    name: str | None = Field(default=None, index=True)
    start_date: datetime = Field(sa_type=TZDateTime)
    end_date: datetime | None = Field(default=None, sa_type=TZDateTime)
    # An all-day event has no time. Its dates are its first and last days at
    # 00:00 UTC, and the end is empty for a single day.
    all_day: bool = Field(default=False, sa_column_kwargs={"server_default": false()})
    location: str | None = None
    gps_lat: float | None = None
    gps_lon: float | None = None
    notes: str | None = None
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    event_type: str | None = Field(default=None, index=True)
    # Shown on the band's public calendar, once confirmed: its name, dates and
    # place only. The app starts a new event public from its type
    # (`public_by_default`); an app without the box leaves it private.
    is_public: bool = Field(default=False, sa_column_kwargs={"server_default": false()})
    # Most events have none: the meal count and the musicians' diets only show
    # where the board says there is a meal.
    meal_provided: bool = Field(
        default=False, sa_column_kwargs={"server_default": false()}
    )
    confirmation_status: str = Field(default="PENDING")
    # The festival, weekend or tour the event is part of, if any.
    group_id: UUID | None = Field(
        default=None, foreign_key="event_group.id", index=True, ondelete="SET NULL"
    )
    # Only board members and the event's own organizers see this. Nothing in the
    # model enforces that — the routes serving an event name the fields they
    # send, one by one. Anything that starts handing the row out wholesale has
    # to keep leaving this one out.
    private_notes: str | None = None
    # Whether the band was complete at the last playability check, so the
    # debounced worker only emits an activity on a genuine change.
    notified_complete: bool = Field(default=True)
    # The status before the first change of a burst of edits, or None when no
    # change is waiting. The debounced worker notifies only if the status that
    # stands at the end differs from it, so a slip put right is never sent.
    # Kept for one release, for the checks queued before held notifications:
    # new changes go to `PendingNotification`.
    status_before_change: str | None = Field(default=None)
    # The last change of that burst: only the check it queued acts, so the
    # burst settles from its last change, and on behalf of its author.
    status_change_id: UUID | None = Field(default=None)

    fanfare: "Fanfare" = Relationship(back_populates="events")
    group: Optional["EventGroup"] = Relationship(back_populates="events")
    attendances: list["Attendance"] = Relationship(
        back_populates="event",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    organizers: list["EventOrganizer"] = Relationship(
        back_populates="event",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    # The database keeps the claims of a deleted event, with no event.
    expenses: list["Expense"] = Relationship(
        back_populates="event", sa_relationship_kwargs={"passive_deletes": True}
    )
    setlist_links: list["EventSetlist"] = Relationship(
        back_populates="event",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    attachments: list["EventAttachment"] = Relationship(
        back_populates="event",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

    def __str__(self) -> str:
        """The name, else the type, and the day."""
        return join(self.name or self.event_type, paris_day(self.start_date))

    def ends_at(self) -> datetime:
        """When the event is over.

        An all-day event ends with its last day. Without an end, or with an end
        before the start (a typo), a timed event is taken to last a day: a gig
        that started an hour ago is still on.
        """
        end = self.end_date
        if self.all_day:
            return (end or self.start_date) + timedelta(days=1)
        if end is None or end < self.start_date:
            return self.start_date + timedelta(days=1)
        return end

    def has_ended(self) -> bool:
        """Whether the event is over."""
        return self.ends_at() < datetime.now(UTC)


class EventAttachment(TimestampMixin, table=True):
    __tablename__ = "event_attachment"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    event_id: UUID = Field(foreign_key="event.id", index=True, ondelete="CASCADE")
    filename: str
    original_name: str
    content_type: str
    position: int = Field(default=0)

    event: "Event" = Relationship(back_populates="attachments")

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
