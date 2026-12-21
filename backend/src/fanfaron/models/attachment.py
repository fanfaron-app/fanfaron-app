from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlmodel import Field, SQLModel

from fanfaron.models.types import TZDateTime


class AttachmentBase(SQLModel):
    """What every attachment table stores about its file. Each table adds the
    key to its owner."""

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    filename: str
    original_name: str
    content_type: str
    # Counts toward the band's storage quota (services/storage_quota.py). The
    # server default lets an older API insert rows during a deploy or after a
    # rollback. Zero means the size is not known yet.
    size: int = Field(default=0, sa_column_kwargs={"server_default": "0"})
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
