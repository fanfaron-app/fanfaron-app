from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.attachment import AttachmentBase
from fanfaron.models.share_code import ShareCodeMixin
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.announcement_read import AnnouncementReadReceipt
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician


class Announcement(TimestampMixin, ShareCodeMixin, table=True):
    title: str | None = Field(default=None, max_length=200, index=True)
    content: str
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    author_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")

    fanfare: "Fanfare" = Relationship(back_populates="announcements")
    author: "Musician" = Relationship(back_populates="announcements")
    read_receipts: list["AnnouncementReadReceipt"] = Relationship(
        back_populates="announcement",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    attachments: list["AnnouncementAttachment"] = Relationship(
        back_populates="announcement",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "order_by": "AnnouncementAttachment.position",
        },
    )

    def __str__(self) -> str:
        """The title, else the start of the text, else the id."""
        return self.title or self.content.strip()[:60] or str(self.id)


class AnnouncementAttachment(AttachmentBase, TimestampMixin, table=True):
    __tablename__ = "announcement_attachment"

    announcement_id: UUID = Field(
        foreign_key="announcement.id", index=True, ondelete="CASCADE"
    )
    position: int = Field(default=0)

    announcement: "Announcement" = Relationship(back_populates="attachments")
