from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.instrument import Instrument
    from fanfaron.models.piece import Piece


class PartInstrumentLink(SQLModel, table=True):
    __tablename__ = "part_instrument"

    part_id: UUID = Field(foreign_key="part.id", primary_key=True, ondelete="CASCADE")
    instrument_id: UUID = Field(
        foreign_key="instrument.id", primary_key=True, ondelete="CASCADE"
    )

    def __str__(self) -> str:
        """The instrument the part is for."""
        return str(self.instrument_id)


class Part(TimestampMixin, table=True):
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    piece_id: UUID = Field(foreign_key="piece.id", index=True, ondelete="CASCADE")
    filename: str
    original_name: str
    content_type: str
    # Stored so the offline manifest can quote it without asking the object
    # store. Listing a desk's two hundred parts used to mean two hundred
    # sequential HEAD requests, each one blocking the event loop, on the very
    # request a phone makes before it can start downloading anything.
    size: int = Field(default=0)
    label: str | None = Field(default=None, max_length=200)

    piece: "Piece" = Relationship(back_populates="parts")
    instruments: list["Instrument"] = Relationship(link_model=PartInstrumentLink)

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
