from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar
from uuid import UUID, uuid7

from sqlalchemy import CheckConstraint, true
from sqlmodel import Field, Relationship, SQLModel

from fanfaron.models.labels import loaded
from fanfaron.models.share_code import ShareCodeMixin
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime

if TYPE_CHECKING:
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician
    from fanfaron.models.part import Part
    from fanfaron.models.setlist import SetlistItem


class Piece(TimestampMixin, ShareCodeMixin, table=True):
    __table_args__ = (
        CheckConstraint(
            "duration_seconds IS NULL OR duration_seconds > 0",
            name="ck_piece_duration_positive",
        ),
    )

    title: str = Field(max_length=200)
    composer: str | None = Field(default=None, max_length=200)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    # Off once the band no longer plays it: the library list leaves it out, but
    # a search, its setlists and its parts still reach it.
    is_active: bool = Field(default=True, sa_column_kwargs={"server_default": true()})
    # What the band notes about it: its form, its key, a recording to listen to.
    notes: str | None = None
    # How long the band plays it, in seconds. Typed by hand, so often unknown.
    duration_seconds: int | None = None

    fanfare: "Fanfare" = Relationship()
    arrangers: list["PieceArranger"] = Relationship(
        back_populates="piece",
        sa_relationship_kwargs={
            "cascade": "all, delete-orphan",
            "order_by": "PieceArranger.position",
        },
    )
    parts: list["Part"] = Relationship(
        back_populates="piece",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    attachments: list["PieceAttachment"] = Relationship(
        back_populates="piece",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    setlist_items: list["SetlistItem"] = Relationship(
        back_populates="piece",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )

    def __str__(self) -> str:
        """The title."""
        return self.title


class PieceArranger(SQLModel, table=True):
    """Someone credited for arranging a piece, in the order they were entered.

    Either a band member or a bare name, never both: a member's credit is read
    off their profile, so a rename carries over and an avatar comes with it,
    while anyone outside the band is written down as text.
    """

    __tablename__ = "piece_arranger"
    __table_args__ = (
        CheckConstraint(
            "(musician_id IS NULL) <> (name IS NULL)",
            name="ck_piece_arranger_member_xor_name",
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    piece_id: UUID = Field(foreign_key="piece.id", index=True, ondelete="CASCADE")
    position: int = Field(default=0)
    # Cascades rather than nulls, unlike the other optional references: the
    # check above forbids a row that names nobody, so a credit cannot outlive
    # the member it points at.
    musician_id: UUID | None = Field(
        default=None, foreign_key="musician.id", index=True, ondelete="CASCADE"
    )
    name: str | None = Field(default=None, max_length=200)

    piece: "Piece" = Relationship(back_populates="arrangers")
    musician: "Musician" = Relationship()

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("musician.user",)

    def __str__(self) -> str:
        """The name written down, else the credited member."""
        return self.name or str(loaded(self, "musician") or self.musician_id)


class PieceAttachment(SQLModel, table=True):
    """A piece-level file of any type (conductor score, audio…) for download."""

    __tablename__ = "piece_attachment"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    piece_id: UUID = Field(foreign_key="piece.id", index=True, ondelete="CASCADE")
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

    piece: "Piece" = Relationship(back_populates="attachments")

    def __str__(self) -> str:
        """The file name as uploaded."""
        return self.original_name
