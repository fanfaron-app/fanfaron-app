from datetime import UTC, datetime
from typing import override

from sqlalchemy import DateTime
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator


class TZDateTime(TypeDecorator[datetime]):
    """Store datetimes as UTC and always return timezone-aware UTC values.

    SQLite has no native timezone support, so a plain column silently drops
    tzinfo on write and reads back naive. Normalizing on both sides keeps
    comparisons and ISO serialization consistent (aware UTC, with a 'Z' suffix).
    """

    impl = DateTime
    cache_ok = True

    @override
    def process_bind_param(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        """Coerce any incoming value to naive UTC for storage."""
        if value is None:
            return None

        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)

        return value.astimezone(UTC).replace(tzinfo=None)

    @override
    def process_result_value(
        self, value: datetime | None, dialect: Dialect
    ) -> datetime | None:
        """Re-attach UTC so loaded values are always timezone-aware."""
        if value is None:
            return None

        return value.replace(tzinfo=UTC)
