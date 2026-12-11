from enum import StrEnum
from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlmodel import Field, Relationship

from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.user import User


class PushTransport(StrEnum):
    FCM = "FCM"
    WEB_PUSH = "WEB_PUSH"


class PushSubscription(TimestampMixin, table=True):
    """A push notification subscription for a user's device or browser."""

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    user_id: UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    transport: PushTransport
    token: str = Field(unique=True, index=True)

    user: "User" = Relationship(back_populates="push_subscriptions")

    def __str__(self) -> str:
        """The transport and the id. Never the token: it lets anyone push to the device."""
        return f"{self.transport} {self.id}"
