"""How the backoffice writes dates, durations, amounts and sizes, in the
language it shows.

The language is sqladmin's, set for each request from the browser: French or
English. Dates are in Paris time, where the team works.
"""

from datetime import date, datetime

from babel import Locale, dates, numbers
from babel.units import format_unit
from sqladmin.i18n import get_locale, gettext, ngettext

from fanfaron.team_time import PARIS


def _in_paris(moment: date | datetime) -> date | datetime:
    """Convert a datetime to Paris time. Return a date unchanged."""
    if isinstance(moment, datetime):
        return moment.astimezone(PARIS)

    return moment


def day(moment: date | datetime) -> str:
    """A day, such as “Dec 3, 2026”."""
    return dates.format_date(_in_paris(moment), "medium", locale=get_locale())


def long_day(moment: date | datetime) -> str:
    """A day with its weekday, such as “Thursday, December 3, 2026”."""
    return dates.format_date(_in_paris(moment), "full", locale=get_locale())


def day_and_time(moment: datetime) -> str:
    """A day and its hour, such as “Dec 3, 2026, 14:05”."""
    local = moment.astimezone(PARIS)
    locale = Locale.parse(get_locale())
    # Joined as Babel joins a date and a time, in the language's own order.
    return (
        str(locale.datetime_formats["medium"])
        .replace("'", "")
        .replace("{0}", dates.format_skeleton("Hm", local, locale=locale))
        .replace("{1}", dates.format_date(local, "medium", locale=locale))
    )


def month(moment: date, *, with_year: bool) -> str:
    """A month, such as “Aug” or “Aug 2026”."""
    return dates.format_skeleton(
        "yMMM" if with_year else "MMM", moment, locale=get_locale()
    )


def _days_between(earlier: datetime, later: datetime) -> int:
    """The number of days between two moments, by the Paris calendar."""
    return (later.astimezone(PARIS).date() - earlier.astimezone(PARIS).date()).days


def days_ago(moment: datetime, now: datetime) -> str:
    """How long ago, in days, in plain words."""
    days = _days_between(moment, now)
    if days <= 0:
        return gettext("today")

    if days == 1:
        return gettext("yesterday")

    return ngettext("%(num)d day ago", "%(num)d days ago", days) % {"num": days}


def days_left(moment: datetime, now: datetime) -> str:
    """How long until then, in days, in plain words."""
    days = _days_between(now, moment)
    if days <= 0:
        return gettext("today")

    if days == 1:
        return gettext("tomorrow")

    return ngettext("in %(num)d day", "in %(num)d days", days) % {"num": days}


def euros(cents: int) -> str:
    """An amount in cents, in euros, such as “€10.00”."""
    return numbers.format_currency(cents / 100, "EUR", locale=get_locale())


_UNITS = (
    (1024**3, "digital-gigabyte"),
    (1024**2, "digital-megabyte"),
    (1024, "digital-kilobyte"),
)


def file_size(size: int) -> str:
    """A size in bytes, such as “12.5 MB” or “1.2 GB”."""
    step, unit = next(
        ((step, unit) for step, unit in _UNITS if size >= step), _UNITS[-1]
    )
    return format_unit(
        size / step, unit, length="short", format="#,##0.#", locale=get_locale()
    )


def percent(share: float) -> str:
    """A share, such as “45%”."""
    return numbers.format_percent(share, locale=get_locale())
