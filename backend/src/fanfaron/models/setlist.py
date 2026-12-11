from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlalchemy import true
from sqlmodel import Field, Relationship

from fanfaron.models.labels import join, loaded
from fanfaron.models.share_code import ShareCodeMixin
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.piece import Piece


class Setlist(TimestampMixin, ShareCodeMixin, table=True):
    name: str = Field(max_length=200)
    """An ordered, reusable list of tunes owned by the band."""
    is_active: bool = Field(default=True, sa_column_kwargs={"server_default": true()})
    """Off once the band no longer plays it: the setlists view leaves it out,
    but its events and its tunes still reach it."""

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")

    fanfare: "Fanfare" = Relationship()
    items: list["SetlistItem"] = Relationship(
        back_populates="setlist",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "order_by": "SetlistItem.position",
        },
    )
    event_links: list["EventSetlist"] = Relationship(
        back_populates="setlist",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

    def __str__(self) -> str:
        """The name."""
        return self.name


class SetlistItem(TimestampMixin, table=True):
    """A tune at a given position inside a setlist; the shared order lives here."""

    __tablename__ = "setlist_item"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    setlist_id: UUID = Field(foreign_key="setlist.id", index=True, ondelete="CASCADE")
    piece_id: UUID = Field(foreign_key="piece.id", index=True, ondelete="CASCADE")
    position: int = Field(default=0)

    setlist: "Setlist" = Relationship(back_populates="items")
    piece: "Piece" = Relationship(back_populates="setlist_items")

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("setlist", "piece")

    def __str__(self) -> str:
        """The setlist and the piece played at this place."""
        return join(loaded(self, "setlist"), loaded(self, "piece") or self.piece_id)


class EventSetlist(TimestampMixin, table=True):
    """Link attaching a reusable setlist to an event, ordered within the event."""

    __tablename__ = "event_setlist"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    event_id: UUID = Field(foreign_key="event.id", index=True, ondelete="CASCADE")
    setlist_id: UUID = Field(foreign_key="setlist.id", index=True, ondelete="CASCADE")
    position: int = Field(default=0)

    event: "Event" = Relationship(back_populates="setlist_links")
    setlist: "Setlist" = Relationship(back_populates="event_links")

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("event", "setlist")

    def __str__(self) -> str:
        """The event and the setlist attached to it."""
        return join(loaded(self, "event"), loaded(self, "setlist") or self.setlist_id)
