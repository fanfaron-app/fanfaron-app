from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.base import InstrumentKind
from fanfaron.models.labels import loaded
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.instrument import Instrument


class Pupitre(TimestampMixin, table=True):
    minimum_required: int = Field(default=1)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    instrument_id: UUID = Field(
        foreign_key="instrument.id", index=True, ondelete="CASCADE"
    )

    fanfare: "Fanfare" = Relationship(back_populates="pupitres")
    instrument: "Instrument" = Relationship(back_populates="pupitres")

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("instrument",)

    def __str__(self) -> str:
        """How many of which instrument the band needs."""
        instrument = loaded(self, "instrument") or self.instrument_id
        return f"{self.minimum_required} × {instrument}"


# (instrument_kind, minimum_required). A pupitre is only created for the kinds
# a new band activates.
DEFAULT_PUPITRES: list[tuple[InstrumentKind, int]] = [
    (InstrumentKind.TRUMPET, 2),
    (InstrumentKind.TROMBONE, 2),
    (InstrumentKind.TUBA, 1),
    (InstrumentKind.SOUSAPHONE, 1),
    (InstrumentKind.DRUMS, 1),
    (InstrumentKind.CLARINET, 1),
    (InstrumentKind.SAX_ALTO, 1),
]
