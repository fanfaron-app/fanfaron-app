from datetime import UTC, datetime

from sqlmodel import Field, SQLModel

from fanfaron.models.types import TZDateTime


def _now() -> datetime:
    """Current instant, timezone-aware UTC."""
    return datetime.now(UTC)


class TimestampMixin(SQLModel):
    """`created_at` and `updated_at`, the second maintained by the ORM itself.

    Carried by every model whose rows are updated after insertion. A table only
    ever inserted into and deleted from keeps `created_at` alone, so the column
    never claims to track something nothing changes.
    """

    created_at: datetime = Field(default_factory=_now, sa_type=TZDateTime)
    # `onupdate` fires on any UPDATE SQLAlchemy emits for the row, which is what
    # makes this a guarantee rather than something each handler has to remember.
    #
    # It is not a replacement for the explicit `updated_at = _now()` a few
    # handlers still write, and those are deliberately left in place. Measured:
    # `onupdate` does not fire when a child is removed from a relationship (the
    # parent row is never dirtied), nor when a field is reassigned its current
    # value (no UPDATE is emitted at all). So a piece losing a part, or an
    # announcement losing an attachment, moves nothing here — and those handlers
    # are precisely the ones whose timestamp stands for the whole aggregate.
    updated_at: datetime = Field(
        default_factory=_now, sa_type=TZDateTime, sa_column_kwargs={"onupdate": _now}
    )
