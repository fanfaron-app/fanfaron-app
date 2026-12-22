from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlalchemy import BigInteger, Index, false, text, true
from sqlmodel import Field, Relationship

from fanfaron.models.base import new_calendar_token
from fanfaron.models.timestamps import TimestampMixin
from fanfaron.models.types import TZDateTime


def _enabled_default() -> dict[str, object]:
    """DB-level default (fresh element per column) so raw INSERTs that omit the
    toggles still get a value, on top of the Python default for ORM inserts."""
    return {"server_default": true()}


if TYPE_CHECKING:
    from fanfaron.models.announcement import Announcement
    from fanfaron.models.event import Event
    from fanfaron.models.instrument import Instrument
    from fanfaron.models.musician import Musician
    from fanfaron.models.pupitre import Pupitre


class Fanfare(TimestampMixin, table=True):
    __table_args__ = (
        # Each account has one demo band of its own. A second demo band shares
        # its owner, so that every filter on the owner leaves it out too.
        Index(
            "uq_fanfare_demo_owner",
            "demo_owner_id",
            unique=True,
            postgresql_where=text("demo_parent_id IS NULL"),
            sqlite_where=text("demo_parent_id IS NULL"),
        ),
    )

    name: str = Field(index=True)
    tagline: str | None = Field(default=None)
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    slug: str = Field(unique=True, index=True)
    logo: str | None = Field(default=None)
    # Per-band feature toggles (opt-out: everything on by default). Setlists and
    # playability depend on another toggle; see feature_available.
    announcements_enabled: bool = Field(
        default=True, sa_column_kwargs=_enabled_default()
    )
    events_enabled: bool = Field(default=True, sa_column_kwargs=_enabled_default())
    partitions_enabled: bool = Field(default=True, sa_column_kwargs=_enabled_default())
    setlists_enabled: bool = Field(default=True, sa_column_kwargs=_enabled_default())
    expenses_enabled: bool = Field(default=True, sa_column_kwargs=_enabled_default())
    playability_enabled: bool = Field(default=True, sa_column_kwargs=_enabled_default())
    deletion_requested_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # Set on a demo band only: the account it was made for.
    demo_owner_id: UUID | None = Field(
        default=None, foreign_key="user.id", index=True, ondelete="CASCADE"
    )
    # Set on a second demo band only: the demo band it belongs to. It goes
    # with that band.
    demo_parent_id: UUID | None = Field(
        default=None,
        foreign_key="fanfare.id",
        unique=True,
        index=True,
        ondelete="CASCADE",
    )
    # When the owner last opened their demo band. One left alone for a while is
    # deleted.
    demo_opened_at: datetime | None = Field(default=None, sa_type=TZDateTime)
    # Whether the board sees the getting started card. Set on the bands created
    # since the card exists: the older ones were already running.
    shows_getting_started: bool = Field(
        default=False, sa_column_kwargs={"server_default": false()}
    )
    # The band's public calendar, for its website: the secret of its address.
    # It belongs to the band, unlike the members' feed tokens, and only the
    # board replaces it.
    public_calendar_token: str = Field(
        default_factory=new_calendar_token, unique=True, index=True
    )
    # The bytes the band may store, set by the team. Empty means the quota
    # every band has (settings.band_storage_quota).
    storage_quota: int | None = Field(default=None, sa_type=BigInteger)

    # passive_deletes: on delete, the database cascades through the ON DELETE of
    # each foreign key. Without it the ORM first sets the children's fanfare_id
    # to NULL, which the NOT NULL columns refuse. The same holds for every
    # one-to-many relationship that has no ORM cascade of its own.
    musicians: list["Musician"] = Relationship(
        back_populates="fanfare", sa_relationship_kwargs={"passive_deletes": True}
    )
    instruments: list["Instrument"] = Relationship(
        back_populates="fanfare", sa_relationship_kwargs={"passive_deletes": True}
    )
    pupitres: list["Pupitre"] = Relationship(
        back_populates="fanfare", sa_relationship_kwargs={"passive_deletes": True}
    )
    events: list["Event"] = Relationship(
        back_populates="fanfare", sa_relationship_kwargs={"passive_deletes": True}
    )
    announcements: list["Announcement"] = Relationship(
        back_populates="fanfare", sa_relationship_kwargs={"passive_deletes": True}
    )

    def __str__(self) -> str:
        """The name."""
        return self.name

    @property
    def is_demo(self) -> bool:
        """Whether this is a demo band, full of made-up content."""
        return self.demo_owner_id is not None


# Toggleable features (the "activity" home feed is always on). The first five
# are navigation sections; playability is a behaviour inside the events one.
FEATURE_TOGGLES = (
    "announcements",
    "events",
    "partitions",
    "setlists",
    "expenses",
    "playability",
)


def feature_available(fanfare: Fanfare, feature: str) -> bool:
    """Whether a feature is usable for a band, honoring feature dependencies."""
    if feature == "setlists":
        return fanfare.setlists_enabled and fanfare.partitions_enabled

    if feature == "playability":
        return fanfare.playability_enabled and fanfare.events_enabled

    return bool(getattr(fanfare, f"{feature}_enabled", True))


def feature_flags(fanfare: Fanfare) -> dict[str, bool]:
    """The raw stored toggles, for serialization to the board's settings UI."""
    return {f"{f}_enabled": getattr(fanfare, f"{f}_enabled") for f in FEATURE_TOGGLES}
