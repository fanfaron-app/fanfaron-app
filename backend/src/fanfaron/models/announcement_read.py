from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlalchemy import UniqueConstraint
from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_minute

if TYPE_CHECKING:
    from fanfaron.models.announcement import Announcement
    from fanfaron.models.musician import Musician


class AnnouncementReadReceipt(SQLModel, table=True):
    """Tracks which announcements have been read by which musicians."""

    __tablename__ = "announcement_read_receipt"
    __table_args__ = (UniqueConstraint("announcement_id", "musician_id"),)

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    announcement_id: UUID = Field(
        foreign_key="announcement.id", index=True, ondelete="CASCADE"
    )
    musician_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")
    read_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    announcement: "Announcement" = Relationship(back_populates="read_receipts")
    musician: "Musician" = Relationship(back_populates="announcement_read_receipts")

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("musician.user", "announcement")

    def __str__(self) -> str:
        """Who read which announcement, and when."""
        return join(
            name_of(loaded(self, "musician", "user")),
            loaded(self, "announcement"),
            paris_minute(self.read_at),
        )
