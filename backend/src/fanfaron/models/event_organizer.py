from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.musician import Musician


class EventOrganizer(TimestampMixin, table=True):
    """Junction table linking events to their organizers."""

    __tablename__ = "event_organizer"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    event_id: UUID = Field(foreign_key="event.id", index=True, ondelete="CASCADE")
    musician_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")

    event: "Event" = Relationship(back_populates="organizers")
    musician: "Musician" = Relationship(back_populates="event_organizers")

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("musician.user", "event")

    def __str__(self) -> str:
        """Who organizes which event, else the musician's id."""
        return join(
            name_of(loaded(self, "musician", "user")), loaded(self, "event")
        ) or str(self.musician_id)
