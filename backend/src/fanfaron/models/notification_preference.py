from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlalchemy import true
from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.musician import Musician


class NotificationPreference(TimestampMixin, table=True):
    """Per-musician notification preferences (one per fanfare membership)."""

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    musician_id: UUID = Field(
        foreign_key="musician.id", unique=True, index=True, ondelete="CASCADE"
    )
    events: bool = Field(default=True)
    announcements: bool = Field(default=True)
    expenses: bool = Field(default=True)
    management: bool = Field(default=True)
    pieces: bool = Field(default=True, sa_column_kwargs={"server_default": true()})

    musician: "Musician" = Relationship(
        back_populates="notification_preference",
    )

    def __str__(self) -> str:
        """The kinds of notification that are on."""
        kinds = ("events", "announcements", "expenses", "management", "pieces")
        return ", ".join(kind for kind in kinds if getattr(self, kind)) or "-"


class NotificationPreferenceRead(SQLModel):
    """Read schema for notification preferences."""

    events: bool = True
    announcements: bool = True
    expenses: bool = True
    management: bool = True
    pieces: bool = True
