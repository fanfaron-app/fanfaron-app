from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician


class EventGroup(TimestampMixin, table=True):
    """Events shown together: a festival, a weekend, a tour.

    A group is not an event. It has no answers and no dates of its own: its
    dates run from its first event to its last. A group with no event left is
    deleted.
    """

    __tablename__ = "event_group"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    name: str = Field(max_length=200)
    # What every musician reads: the bus, the lodging, the road book.
    notes: str | None = None
    # Only the board and the group's organizers see this, as with an event:
    # the routes name the fields they send.
    private_notes: str | None = None

    fanfare: "Fanfare" = Relationship()
    # Deleting a group keeps its events: the database unlinks them.
    events: list["Event"] = Relationship(
        back_populates="group", sa_relationship_kwargs={"passive_deletes": True}
    )
    organizers: list["EventGroupOrganizer"] = Relationship(
        back_populates="group",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    attachments: list["EventGroupAttachment"] = Relationship(
        back_populates="group",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

    def __str__(self) -> str:
        """The name."""
        return self.name


class EventGroupOrganizer(TimestampMixin, table=True):
    """A musician who runs a group: they edit it and each of its events."""

    __tablename__ = "event_group_organizer"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    group_id: UUID = Field(foreign_key="event_group.id", index=True, ondelete="CASCADE")
    musician_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")

    group: EventGroup = Relationship(back_populates="organizers")
    musician: "Musician" = Relationship()

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("musician.user", "group")

    def __str__(self) -> str:
        """Who runs which group, else the musician's id."""
        return join(
            name_of(loaded(self, "musician", "user")), loaded(self, "group")
        ) or str(self.musician_id)


class EventGroupAttachment(TimestampMixin, table=True):
    """A file of a group: a road book, a lodging list."""

    __tablename__ = "event_group_attachment"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    group_id: UUID = Field(foreign_key="event_group.id", index=True, ondelete="CASCADE")
    filename: str
    original_name: str
    content_type: str
    # Counts toward the band's storage quota (services/storage_quota.py). The
    # server default lets an older API insert rows during a deploy or after a
    # rollback. Zero means the size is not known yet.
    size: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    position: int = Field(default=0)

    group: EventGroup = Relationship(back_populates="attachments")

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
