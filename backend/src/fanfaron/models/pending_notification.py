from enum import StrEnum
from typing import Any
from uuid import UUID, uuid7

from sqlalchemy import JSON, String, UniqueConstraint
from sqlmodel import Field

from fanfaron.models.timestamps import TimestampMixin


class HeldTopic(StrEnum):
    """What a held notification is about. Changes on the same subject and topic
    share one row: an undo there cancels the change before it."""

    EVENT_CREATED = "event_created"
    EVENT_STATUS = "event_status"
    EVENT_DELETION = "event_deletion"
    MEMBER_ROLE = "member_role"
    ANNOUNCEMENT_CREATED = "announcement_created"
    PIECE_CREATED = "piece_created"
    PIECE_STATE = "piece_state"
    SETLIST_CREATED = "setlist_created"
    EXPENSE_SUBMITTED = "expense_submitted"
    BOARD_INVITATION = "board_invitation"
    BAND_DELETION = "band_deletion"


class PendingNotification(TimestampMixin, table=True):
    """A notification held back until its change settles.

    The first change of a burst opens it and keeps the state before it. Each
    change stamps a new change id: only the delayed check queued by the last one
    acts. That check reads what stands, tells the band if it differs from the
    state before, and removes the row.
    """

    __tablename__ = "pending_notification"
    __table_args__ = (UniqueConstraint("subject_id", "topic"),)

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    # Plain text rather than a database enum: a new topic needs no migration.
    topic: HeldTopic = Field(sa_type=String(40))
    # The event, piece, invitation or band the change is about.
    subject_id: UUID
    before: Any = Field(default=None, sa_type=JSON, nullable=True)
    # What the last change says of itself, such as who changed a role: the
    # member or the board.
    detail: Any = Field(default=None, sa_type=JSON, nullable=True)
    change_id: UUID
    # Who made the last change: they are not told about it.
    actor_user_id: UUID

    def __str__(self) -> str:
        """The topic and its subject."""
        return f"{self.topic} {self.subject_id}"
