from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid7

from sqlmodel import Field

from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime
from fanfaron.team_time import paris_day


class CoverSource(StrEnum):
    """Where a period of cover comes from."""

    GIFT = "gift"
    """Offered by the Fanfaron team from the backoffice."""
    SUBSCRIPTION = "subscription"
    """A subscription that holds. It has no end until the subscription stops."""
    TRANSFER = "transfer"
    """One year paid by bank transfer."""


class BandCover(TimestampMixin, table=True):
    """A period during which a band may be changed after its free months.

    The free period itself has no row: it follows from the band's creation date
    and the billing launch date.
    """

    __tablename__ = "band_cover"

    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    source: CoverSource
    starts_at: datetime = Field(sa_type=TZDateTime)
    ends_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """None for cover with no end."""
    note: str | None = Field(default=None)
    """Why the team offered it. Only shown in the backoffice."""
    revoked_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    """When the team took it back. A revoked row is kept for the history."""
    subscription_id: UUID | None = Field(
        default=None, foreign_key="subscription.id", index=True, ondelete="SET NULL"
    )
    """The subscription behind a SUBSCRIPTION cover."""
    payment_id: UUID | None = Field(
        default=None, foreign_key="payment.id", index=True, ondelete="SET NULL"
    )
    """The payment behind a TRANSFER cover."""

    def __str__(self) -> str:
        """The row as the backoffice lists it."""
        return f"{self.source} {paris_day(self.starts_at)}"
