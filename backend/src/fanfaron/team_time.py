"""The time zone the team works in. The backoffice shows dates in it."""

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

PARIS = ZoneInfo("Europe/Paris")


def _in_paris(moment: datetime) -> datetime:
    """The moment in Paris. A naive one is UTC, as the database stores it."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)

    return moment.astimezone(PARIS)


def paris_day(moment: datetime) -> str:
    """The day in Paris, such as “2026-12-03”."""
    return f"{_in_paris(moment):%Y-%m-%d}"


def paris_minute(moment: datetime) -> str:
    """The day and the time in Paris, such as “2026-12-03 15:05”."""
    return f"{_in_paris(moment):%Y-%m-%d %H:%M}"
