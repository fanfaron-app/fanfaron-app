from datetime import datetime
from typing import TYPE_CHECKING, ClassVar, Optional
from uuid import UUID, uuid7

from sqlalchemy import false, true
from sqlmodel import Field, Relationship

from fanfaron.models.base import MusicianRole, new_calendar_token
from fanfaron.models.labels import join, loaded, name_of
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime

if TYPE_CHECKING:
    from fanfaron.models.announcement import Announcement
    from fanfaron.models.announcement_read import AnnouncementReadReceipt
    from fanfaron.models.attendance import Attendance
    from fanfaron.models.event_organizer import EventOrganizer
    from fanfaron.models.expense import Expense
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.instrument import Instrument
    from fanfaron.models.notification_preference import NotificationPreference
    from fanfaron.models.user import User


class Musician(TimestampMixin, table=True):
    role: MusicianRole = Field(default=MusicianRole.MEMBER)
    is_pending: bool = Field(default=True)
    # The role before the first change of a burst of edits, or None when no
    # change is waiting: see `Event.status_before_change`.
    role_before_change: MusicianRole | None = Field(default=None)
    role_change_id: UUID | None = Field(default=None)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    user_id: UUID = Field(foreign_key="user.id", index=True, ondelete="CASCADE")
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    primary_instrument_id: UUID | None = Field(
        default=None, foreign_key="instrument.id", ondelete="SET NULL"
    )
    left_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # The address or number the board typed in. It is the only identity a pending
    # invitation exposes: resolving one to an existing account and serving that
    # account's fields back turned the invite form into a lookup service, where
    # an e-mail returned the person's real name and mobile number.
    invited_identifier: str | None = Field(default=None)
    # When the invitation last went out. The row's own dates cannot tell:
    # `updated_at` moves with any change, and an invitation to a former musician
    # reuses their old row.
    invited_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    last_activity_seen_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # When this board member closed the band's getting started card.
    getting_started_closed_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # The band's ICS feeds are per member, not per band: one shared URL could
    # never be cut off for the one person who leaked it, and everybody keeps a
    # copy of it forever. This one dies with the membership.
    calendar_token: str = Field(
        default_factory=new_calendar_token, unique=True, index=True
    )
    # Whether the member shares each contact field with non-board members of
    # this fanfare. Email is opt-out (shared by default); the phone is more
    # sensitive, so it is opt-in (hidden by default). Board members and the
    # member themselves always see the full details regardless of these flags.
    share_email: bool = Field(default=True, sa_column_kwargs={"server_default": true()})
    share_phone: bool = Field(
        default=False, sa_column_kwargs={"server_default": false()}
    )

    user: "User" = Relationship(back_populates="musicians")
    fanfare: "Fanfare" = Relationship(back_populates="musicians")
    primary_instrument: Optional["Instrument"] = Relationship(
        back_populates="musicians"
    )
    attendances: list["Attendance"] = Relationship(
        back_populates="musician", sa_relationship_kwargs={"passive_deletes": True}
    )
    event_organizers: list["EventOrganizer"] = Relationship(
        back_populates="musician", sa_relationship_kwargs={"passive_deletes": True}
    )
    announcements: list["Announcement"] = Relationship(
        back_populates="author", sa_relationship_kwargs={"passive_deletes": True}
    )
    notification_preference: Optional["NotificationPreference"] = Relationship(
        back_populates="musician", sa_relationship_kwargs={"passive_deletes": True}
    )
    announcement_read_receipts: list["AnnouncementReadReceipt"] = Relationship(
        back_populates="musician", sa_relationship_kwargs={"passive_deletes": True}
    )
    expenses: list["Expense"] = Relationship(
        back_populates="musician", sa_relationship_kwargs={"passive_deletes": True}
    )

    LABEL_RELATIONS: ClassVar[tuple[str, ...]] = ("user", "fanfare")

    def __str__(self) -> str:
        """The name and the band, else the role and the id."""
        return join(name_of(loaded(self, "user")), loaded(self, "fanfare")) or (
            f"{self.role} {self.id}"
        )

    @property
    def is_board(self) -> bool:
        """Whether this member manages the band. Read-only: the role is the one
        source of truth, so a guest can never hold the seat by construction."""
        return self.role == MusicianRole.BOARD

    @property
    def is_guest(self) -> bool:
        """Whether this member is off the band's line-up."""
        return self.role == MusicianRole.GUEST
