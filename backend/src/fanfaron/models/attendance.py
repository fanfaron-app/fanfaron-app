from typing import TYPE_CHECKING, ClassVar, Optional
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.base import AttendanceStatus
from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.instrument import Instrument
    from fanfaron.models.musician import Musician


class Attendance(TimestampMixin, table=True):
    status: AttendanceStatus = Field(default=AttendanceStatus.NOT_ANSWERED)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    event_id: UUID = Field(foreign_key="event.id", index=True, ondelete="CASCADE")
    musician_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")
    alternate_instrument_id: UUID | None = Field(
        default=None, foreign_key="instrument.id", ondelete="SET NULL"
    )
    comment: str | None = Field(default=None)

    event: "Event" = Relationship(back_populates="attendances")
    musician: "Musician" = Relationship(back_populates="attendances")
    alternate_instrument: Optional["Instrument"] = Relationship()

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("musician.user", "event")

    def __str__(self) -> str:
        """Who, for which event, and the answer."""
        return join(
            name_of(loaded(self, "musician", "user")),
            loaded(self, "event"),
            self.status,
        )


class AttendanceNotice(TimestampMixin, table=True):
    """The answer a musician had before the board started changing it.

    A board edit opens one when none is waiting, and stamps it with its change
    id. The debounced worker reads it, tells the musician if their answer ended
    up different, and removes it. It lives apart from the answer because
    clearing an answer deletes that row.
    """

    __tablename__ = "attendance_notice"

    event_id: UUID = Field(foreign_key="event.id", primary_key=True, ondelete="CASCADE")
    musician_id: UUID = Field(
        foreign_key="musician.id", primary_key=True, ondelete="CASCADE"
    )
    status_before: AttendanceStatus
    instrument_before: UUID | None = Field(default=None)
    # The board's last change: only the check it queued acts, so a burst of
    # changes settles from its last one.
    change_id: UUID

    def __str__(self) -> str:
        """The answer before the change."""
        return str(self.status_before)
