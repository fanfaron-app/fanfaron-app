from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Optional
from uuid import UUID, uuid7

from sqlalchemy import JSON, CheckConstraint, Column, Index
from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.base import (
    ActivityType,
    ActivityVisibility,
)
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_minute

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician
    from fanfaron.models.user import User

# The five things an entry can be about, each its own nullable key. A single
# polymorphic (target_type, target_id) pair could not be a foreign key, so an
# entry outlived the expense or the event it described and went on showing its
# amount and its description from the payload. One column per kind buys the
# ON DELETE — including for a row swept up by a cascade of its own, which is
# what no amount of deleting-by-hand at the call sites ever covered.
TARGET_COLUMNS = (
    "event_id",
    "piece_id",
    "announcement_id",
    "expense_id",
    "musician_id",
)

_AT_MOST_ONE_TARGET = " + ".join(
    f"(CASE WHEN {column} IS NULL THEN 0 ELSE 1 END)" for column in TARGET_COLUMNS
)


class Activity(SQLModel, table=True):
    """A recorded domain event surfaced in the activity feed."""

    __tablename__ = "activity"
    __table_args__ = (
        Index("ix_activity_feed", "fanfare_id", "id"),
        CheckConstraint(f"{_AT_MOST_ONE_TARGET} <= 1", name="ck_activity_one_target"),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", ondelete="CASCADE")
    actor_id: UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    type: ActivityType
    event_id: UUID | None = Field(
        default=None, foreign_key="event.id", ondelete="CASCADE"
    )
    piece_id: UUID | None = Field(
        default=None, foreign_key="piece.id", ondelete="CASCADE"
    )
    announcement_id: UUID | None = Field(
        default=None, foreign_key="announcement.id", ondelete="CASCADE"
    )
    expense_id: UUID | None = Field(
        default=None, foreign_key="expense.id", ondelete="CASCADE"
    )
    musician_id: UUID | None = Field(
        default=None, foreign_key="musician.id", ondelete="CASCADE"
    )
    payload: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    visibility: ActivityVisibility = Field(default=ActivityVisibility.ALL)
    visible_to_user_id: UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    fanfare: "Fanfare" = Relationship()
    actor: Optional["User"] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "Activity.actor_id"},
    )
    musician: Optional["Musician"] = Relationship()
    event: Optional["Event"] = Relationship()

    def __str__(self) -> str:
        """The type and the time, as the backoffice lists it."""
        return f"{self.type} {paris_minute(self.created_at)}"
