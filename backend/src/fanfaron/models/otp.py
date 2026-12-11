from datetime import UTC, datetime
from uuid import UUID, uuid7

from sqlmodel import Field, SQLModel

from fanfaron.models.base import OTPPurpose
from fanfaron.models.types import TZDateTime


class OTPCode(SQLModel, table=True):
    __tablename__ = "otp_code"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    identifier: str = Field(index=True)
    code: str
    purpose: OTPPurpose
    """What the code opens. No default on purpose: a caller minting a code has
    to say what for, rather than inherit the most permissive scope by silence."""
    expires_at: datetime = Field(sa_type=TZDateTime)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC), sa_type=TZDateTime
    )

    def __str__(self) -> str:
        """The email or the phone the code was sent to. Never the code."""
        return self.identifier

    @property
    def is_expired(self) -> bool:
        return datetime.now(UTC) > self.expires_at
