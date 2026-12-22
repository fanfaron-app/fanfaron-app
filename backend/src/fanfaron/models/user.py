from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlalchemy import false
from sqlmodel import Field, Relationship

from fanfaron.models.base import Diet, GarmentCut, GarmentSize, new_calendar_token
from fanfaron.models.labels import join
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime

if TYPE_CHECKING:
    from fanfaron.models.musician import Musician
    from fanfaron.models.push_subscription import PushSubscription


class User(TimestampMixin, table=True):
    name: str = Field(index=True)
    email: str | None = Field(default=None, unique=True, index=True)
    phone: str | None = Field(default=None, unique=True, index=True)
    avatar: str | None = Field(default=None)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    calendar_token: str = Field(
        default_factory=new_calendar_token, unique=True, index=True
    )
    # What the band needs to clothe and to feed the person, kept on the
    # account rather than the membership because a body and a diet do not change
    # from one band to the next. All three are optional, and that is the whole
    # consent mechanism: leaving one empty is how you decline to say, so there is
    # no sharing flag beside them. Only the boards of the bands they belong to,
    # and an event's organizers for the diet, ever read them back.
    garment_cut: GarmentCut | None = Field(default=None)
    garment_size: GarmentSize | None = Field(default=None)
    diet: Diet | None = Field(default=None)
    # The language the person reads the app in, for the texts sent to them
    # outside a request of theirs: push notifications. Null until the app
    # first reports it.
    locale: str | None = Field(default=None, max_length=8)
    # The time zone the person reads the app in, so the dates in those texts
    # fall on their day. Null until the app first reports it.
    timezone: str | None = Field(default=None, max_length=64)
    # Set by the operator in the backoffice. Only read while band creation is
    # closed to everyone: `band_creation_open` is false and billing has not
    # started.
    can_create_bands: bool = Field(
        default=False, sa_column_kwargs={"server_default": false()}
    )
    # Set by the operator in the backoffice, for the people who bring whole
    # bands in. Lifts the per-band invitation quotas, not the per-invitee one.
    can_bulk_invite: bool = Field(
        default=False, sa_column_kwargs={"server_default": false()}
    )
    # Set on the made-up musicians of a demo band only: that band. Nobody signs
    # in as them, and they go with their band. No foreign key: the band already
    # points to its owner, and the two would form a cycle.
    demo_fanfare_id: UUID | None = Field(default=None, index=True)
    # Set by the operator in the backoffice. A suspended account cannot sign
    # in, and its calendar feeds stop serving.
    suspended_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # Why, as the operator wrote it. The person will be sent it (DSA art. 17).
    suspension_reason: str | None = Field(default=None)

    musicians: list["Musician"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"passive_deletes": True}
    )
    push_subscriptions: list["PushSubscription"] = Relationship(
        back_populates="user", sa_relationship_kwargs={"passive_deletes": True}
    )

    def __str__(self) -> str:
        """The name and the email or the phone: a name can be empty or shared."""
        return join(self.name, self.email or self.phone) or str(self.id)
