from typing import TYPE_CHECKING
from uuid import UUID

from sqlmodel import Field, Relationship

from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.user import User


class ClientVersion(TimestampMixin, table=True):
    """A version of the app a user ran, on one platform.

    It tells when no active user runs an old version any more, so that the API
    can stop serving what only that version needs. `created_at` is when the
    user first ran this build on this platform. `updated_at` is when they last
    did, give or take a few hours.
    """

    __tablename__ = "client_version"

    user_id: UUID = Field(foreign_key="user.id", primary_key=True, ondelete="CASCADE")
    platform: str = Field(primary_key=True, max_length=16)
    """android, ios, pwa or web. Anything else reads as other, and a client
    that does not say reads as unknown."""

    build: str = Field(primary_key=True, max_length=32)
    """The build of the web app: a timestamp in milliseconds. unknown for a
    client that does not say."""

    native_build: str | None = Field(default=None, max_length=32)
    """The build of the native app (Android versionCode). None on the web."""

    user: "User" = Relationship()

    def __str__(self) -> str:
        """The platform and the build."""
        return f"{self.platform} {self.build}"
