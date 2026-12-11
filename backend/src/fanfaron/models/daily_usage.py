from datetime import date

from sqlmodel import Field

from fanfaron.models.timestamps import TimestampMixin


class DailyUsage(TimestampMixin, table=True):
    """How many accounts used the app, counted each night.

    Only totals, so nothing tells who used it. The accounts keep the last time
    they were seen only: without these counts, the past weeks could not be
    told apart. `updated_at` tells when a day was last counted: a count made
    late in the day reaches into it.
    """

    __tablename__ = "daily_usage"

    day: date = Field(primary_key=True)
    """The day counted, from midnight to midnight in Paris time."""
    active_1d: int
    """The accounts seen that day."""
    active_7d: int
    """The accounts seen in the 7 days up to that day."""
    active_30d: int
    """The accounts seen in the 30 days up to that day."""

    def __str__(self) -> str:
        """The day."""
        return self.day.isoformat()
