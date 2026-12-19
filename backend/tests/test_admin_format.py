from datetime import UTC, date, datetime, timedelta

import pytest
from sqladmin.i18n import set_locale

from fanfaron.admin_format import (
    day,
    day_and_time,
    days_ago,
    days_left,
    file_size,
    long_day,
    month,
    percent,
)

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)


@pytest.fixture
def german():
    """Show the backoffice in German for one test, then in English again."""
    set_locale("de")
    yield
    set_locale("en")


def test_day_is_read_in_paris():
    """A late evening in UTC is already the next day in Paris."""
    assert day(datetime(2026, 12, 3, 23, 30, tzinfo=UTC)) == "Dec 4, 2026"
    assert day(date(2026, 12, 3)) == "Dec 3, 2026"


def test_long_day():
    """A day with its weekday, for the home's subtitle."""
    assert long_day(NOW) == "Thursday, December 3, 2026"


def test_day_and_time():
    """A day and its hour, in Paris, on 24 hours."""
    assert day_and_time(datetime(2026, 12, 3, 13, 5, tzinfo=UTC)) == (
        "Dec 3, 2026, 14:05"
    )


def test_month():
    """A month, with its year when asked."""
    assert month(date(2026, 8, 3), with_year=True) == "Aug 2026"
    assert month(date(2026, 8, 3), with_year=False) == "Aug"


def test_dates_follow_the_language(german):
    """The dates are written the way the language shown writes them."""
    assert day(date(2026, 12, 3)) == "03.12.2026"
    assert month(date(2026, 3, 2), with_year=True) == "März 2026"


@pytest.mark.parametrize(
    ("moment", "text"),
    [
        (NOW, "today"),
        (NOW + timedelta(hours=1), "today"),
        (NOW - timedelta(days=1), "yesterday"),
        (datetime(2026, 12, 2, 23, 30, tzinfo=UTC), "today"),
        (NOW - timedelta(days=12, hours=3), "12 days ago"),
    ],
)
def test_days_ago(moment, text):
    """A past moment in plain words, counted in Paris days as the date shown
    next to it."""
    assert days_ago(moment, NOW) == text


@pytest.mark.parametrize(
    ("moment", "text"),
    [
        (NOW, "today"),
        (NOW + timedelta(days=1), "tomorrow"),
        (datetime(2026, 12, 4, 23, 30, tzinfo=UTC), "in 2 days"),
        (NOW + timedelta(days=17, hours=3), "in 17 days"),
    ],
)
def test_days_left(moment, text):
    """A coming moment in plain words, counted in Paris days as the date
    shown next to it."""
    assert days_left(moment, NOW) == text


@pytest.mark.parametrize(
    ("size", "shown"),
    [
        (0, "0 kB"),
        (512, "0.5 kB"),
        (12 * 1024**2 + 512 * 1024, "12.5 MB"),
        (5 * 1024**3, "5 GB"),
    ],
)
def test_file_size(size, shown):
    """A size in the largest unit it reaches, to one decimal at most."""
    assert file_size(size) == shown


def test_file_size_and_percent_in_the_backoffice_language(german):
    """Sizes and shares follow the backoffice's language."""
    assert file_size(12 * 1024**2 + 512 * 1024) == "12,5 MB"
    assert percent(0.9) == "90\u00a0%"
