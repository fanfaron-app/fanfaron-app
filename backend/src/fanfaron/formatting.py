"""Days and amounts written the way each language writes them, per CLDR, for
the texts the server sends: e-mails, text messages and push notifications."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from babel.dates import (
    format_date,
    format_skeleton,
    format_time,
    get_date_format,
    get_datetime_format,
    tokenize_pattern,
    untokenize_pattern,
)
from babel.numbers import format_currency

from fanfaron.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, babel_code

# These languages group the thousands from five digits on: "1234,50 €" but
# "12.345,50 €". CLDR says so, and browsers follow it, but Babel does not.
_GROUP_FROM_FIVE_DIGITS = {"es", "it", "pt-PT"}


def _without_year(pattern: str) -> str:
    """A CLDR date pattern without its year and the text that leads to it:
    "EEEE, MMMM d, y" becomes "EEEE, MMMM d". CLDR has no full format without
    the year, and Babel's skeletons do not widen the weekday to its full name."""
    tokens = tokenize_pattern(pattern)
    year = next(
        index
        for index, (kind, value) in enumerate(tokens)
        if kind == "field" and value[0] == "y"
    )
    start = year
    while start > 0 and tokens[start - 1][0] == "chars":
        start -= 1

    return untokenize_pattern(tokens[:start] + tokens[year + 1 :])


def _language(locale: str) -> str:
    """The language to write in: this one, or the default one when the app
    does not speak it."""
    return locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE


def day_text(day: date, locale: str, *, weekday: bool, year: bool) -> str:
    """A day in words, such as "Saturday, June 1, 2030"."""
    language = _language(locale)
    code = babel_code(language)
    if weekday and year:
        return format_date(day, "full", locale=code)

    if weekday:
        full = get_date_format("full", locale=code).pattern
        return format_date(day, _without_year(full), locale=code)

    if year:
        return format_date(day, "long", locale=code)

    return format_skeleton("MMMMd", day, locale=code)


def moment_text(moment: datetime, locale: str, *, year: bool) -> str:
    """A day and a time, such as "Saturday, June 1, 8:30 PM". The moment is
    written as given: convert it to the reader's time zone first."""
    language = _language(locale)
    code = babel_code(language)
    day = day_text(moment.date(), language, weekday=True, year=year)
    time = format_time(moment.time(), "short", locale=code)
    # How CLDR joins a day and a time: "{1}, {0}" in English, "{1} {0}" in
    # Italian. Quotes mark literal text in it, as in the other patterns.
    pattern = str(get_datetime_format("full", locale=code)).replace("'", "")
    return pattern.replace("{1}", day).replace("{0}", time)


def amount_text(cents: int, locale: str) -> str:
    """A sum in euros, such as "€1,234.50"."""
    language = _language(locale)
    return format_currency(
        Decimal(cents) / 100,
        "EUR",
        locale=babel_code(language),
        group_separator=(
            language not in _GROUP_FROM_FIVE_DIGITS or abs(cents) >= 1_000_000
        ),
    )


@dataclass(frozen=True)
class Day:
    """A day, written in each reader's language."""

    day: date
    weekday: bool
    year: bool

    def render(self, locale: str) -> str:
        """The day in this language."""
        return day_text(self.day, locale, weekday=self.weekday, year=self.year)


@dataclass(frozen=True)
class Amount:
    """A sum in euros, written in each reader's language."""

    cents: int

    def render(self, locale: str) -> str:
        """The sum in this language."""
        return amount_text(self.cents, locale)
