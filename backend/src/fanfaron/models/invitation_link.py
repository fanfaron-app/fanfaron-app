from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlmodel import Field, SQLModel

from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_day


class InvitationLink(SQLModel, table=True):
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    token: str = Field(unique=True, index=True)
    created_by: UUID = Field(foreign_key="user.id", ondelete="CASCADE")
    expires_at: datetime = Field(sa_type=TZDateTime)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    def __str__(self) -> str:
        """When the link was made and when it expires. Never the token: it lets
        anyone join the band."""
        return f"{paris_day(self.created_at)} - {paris_day(self.expires_at)}"
