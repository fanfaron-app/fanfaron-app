from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid7

from sqlalchemy import BigInteger
from sqlmodel import Field

from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_minute


class BandExportStatus(StrEnum):
    """Where a band export stands."""

    PREPARING = "preparing"
    READY = "ready"
    FAILED = "failed"
    EXPIRED = "expired"
    """Its archive was deleted after a few days."""


class BandExport(TimestampMixin, table=True):
    """An archive of everything a band holds, asked for by a board member.

    The archive lives in the private bucket for a few days, then it is deleted
    and the row stays, expired, as the record of the export.
    """

    __tablename__ = "band_export"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    requested_by_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="SET NULL"
    )
    status: BandExportStatus = BandExportStatus.PREPARING
    filename: str | None = Field(default=None)
    """The archive's key in the private bucket, while it is kept. Set when the
    job starts, so that a failed job's archive is found and deleted."""
    size: int | None = Field(default=None, sa_type=BigInteger)
    """The archive's size in bytes."""
    ready_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    expires_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When the archive is deleted."""

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.status} {paris_minute(self.created_at)}"
