from datetime import UTC, datetime
from typing import TYPE_CHECKING, ClassVar, Optional
from uuid import UUID, uuid7

from sqlalchemy import Index, text
from sqlmodel import Field, Relationship

from fanfaron.models.base import InvitationKind, InvitationOutcome, MusicianRole
from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime

if TYPE_CHECKING:
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician
    from fanfaron.models.user import User

PENDING = "resolved_at IS NULL"


class Invitation(TimestampMixin, table=True):
    """A role a band offers to someone, until they answer.

    A new person joins the band by accepting one. A former member comes back
    the same way: the invitation points at their old membership, which keeps
    their past until they accept. Someone already in the band joins the board
    the same way too. The row stays once answered, with its outcome.
    """

    __tablename__ = "invitation"
    __table_args__ = (
        Index(
            "uq_invitation_pending_per_user",
            "fanfare_id",
            "user_id",
            unique=True,
            postgresql_where=text(PENDING),
            sqlite_where=text(PENDING),
        ),
    )

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    user_id: UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    musician_id: UUID | None = Field(
        default=None, foreign_key="musician.id", index=True, ondelete="CASCADE"
    )
    """The membership the invitation is about: a former member's, which it
    brings back, or a member's, whom it brings onto the board. None for someone
    who never was in the band."""
    kind: InvitationKind = Field(default=InvitationKind.BAND)
    """Whether accepting joins the band or, for a member, the board."""
    identifier: str | None = Field(default=None)
    """The address or number the board typed in. It is the only identity a
    pending invitation exposes: serving the account's own fields back would turn
    the invite form into a lookup service. Cleared once the invitation is
    declined or withdrawn. An expired one keeps it while the board still sees
    it, so it can invite the same person again."""
    role: MusicianRole = Field(default=MusicianRole.MEMBER)
    """The role offered."""
    invited_by_id: UUID | None = Field(
        default=None, foreign_key="user.id", ondelete="SET NULL"
    )
    expires_at: datetime = Field(sa_type=TZDateTime)
    """When the invitation lapses if nobody answers it."""
    resolved_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When it was answered. For an expired one, when it lapsed."""
    outcome: InvitationOutcome | None = Field(default=None)

    fanfare: "Fanfare" = Relationship()
    user: "User" = Relationship(
        sa_relationship_kwargs={"foreign_keys": "Invitation.user_id"}
    )
    musician: Optional["Musician"] = Relationship()
    invited_by: Optional["User"] = Relationship(
        sa_relationship_kwargs={"foreign_keys": "Invitation.invited_by_id"}
    )

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("user", "fanfare")

    def __str__(self) -> str:
        """The person and the band, else the role offered and the id."""
        return join(name_of(loaded(self, "user")), loaded(self, "fanfare")) or (
            f"{self.role} {self.id}"
        )

    @property
    def is_pending(self) -> bool:
        """Whether the invitation still waits for an answer, and may get one."""
        return self.resolved_at is None and self.expires_at > datetime.now(UTC)
