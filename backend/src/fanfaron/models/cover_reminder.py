from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID, uuid7

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, SQLModel

from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_day


class ReminderKind(StrEnum):
    """Which reminder the board got before its band became read-only."""

    MONTH_LEFT = "month_left"
    """About 30 days before the end of the cover."""
    WEEK_LEFT = "week_left"
    """7 days before."""
    READ_ONLY = "read_only"
    """On the day the band became read-only."""


class CoverReminder(SQLModel, table=True):
    """A reminder sent, so the daily job never sends it twice.

    Keyed on the end of the cover it is about: cover offered or paid in the
    meantime moves the end, and the reminders start again for the new one.
    """

    __tablename__ = "cover_reminder"
    __table_args__ = (UniqueConstraint("fanfare_id", "cover_end", "kind"),)

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    # No index of its own: the unique constraint starts with it.
    fanfare_id: UUID = Field(foreign_key="fanfare.id", ondelete="CASCADE")
    cover_end: datetime = Field(sa_type=TZDateTime)
    kind: ReminderKind
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.kind} {paris_day(self.cover_end)}"
