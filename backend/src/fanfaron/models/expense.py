from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, ClassVar, Optional
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.base import ExpenseStatus
from fanfaron.models.labels import join, loaded
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_day

if TYPE_CHECKING:
    from fanfaron.models.event import Event
    from fanfaron.models.musician import Musician


class ExpenseCategory(TimestampMixin, table=True):
    """A kind of expense a band reimburses, and the share it usually pays back.

    The share only starts the reimbursed amount: the board adjusts it before
    deciding. Deleting a category leaves its claims without one.
    """

    __tablename__ = "expense_category"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    name: str = Field(max_length=80)
    rate: int = Field(default=100, ge=0, le=100)
    """The share of a claim reimbursed by default, as a whole percentage."""

    def __str__(self) -> str:
        """The name and the share, as the backoffice lists it."""
        return f"{self.name} ({self.rate} %)"


class Expense(TimestampMixin, table=True):
    """A member's claim to be paid back. It is for an event, or for a purchase
    outside any event, such as gear for the band. Deleting an event keeps its
    claims: they lose the event and keep its day."""

    amount: int = Field(ge=1)
    comment: str | None = Field(default=None, max_length=2000)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    event_id: UUID | None = Field(
        default=None, foreign_key="event.id", index=True, ondelete="SET NULL"
    )
    spent_on: date | None = Field(default=None)
    """The day of the purchase, for a claim with no event. Null with an event:
    the claim goes by the event's day."""

    musician_id: UUID = Field(foreign_key="musician.id", index=True, ondelete="CASCADE")
    status: ExpenseStatus = Field(default=ExpenseStatus.PENDING, index=True)
    category_id: UUID | None = Field(
        default=None, foreign_key="expense_category.id", index=True, ondelete="SET NULL"
    )
    reimbursed_amount: int | None = Field(default=None)
    board_note: str | None = Field(default=None, max_length=2000)
    """What the board says to the musician when it settles the claim."""

    decided_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When the board settled it, the date the accounts go by."""

    event: Optional["Event"] = Relationship(back_populates="expenses")
    category: ExpenseCategory | None = Relationship()
    musician: "Musician" = Relationship(back_populates="expenses")
    attachments: list["ExpenseAttachment"] = Relationship(
        back_populates="expense",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("event",)

    def __str__(self) -> str:
        """The amount and the day it is about: the day of the purchase, else of
        the event, else the day it was claimed."""
        event = loaded(self, "event")
        if self.spent_on:
            day = self.spent_on.isoformat()
        elif event:
            day = paris_day(event.start_date)
        else:
            day = paris_day(self.created_at)
        return join(f"{self.amount / 100:.2f}€", day)


class ExpenseAttachment(SQLModel, table=True):
    __tablename__ = "expense_attachment"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    expense_id: UUID = Field(foreign_key="expense.id", index=True, ondelete="CASCADE")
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

    expense: "Expense" = Relationship(back_populates="attachments")

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
