from datetime import date, datetime

import pytest

from fanfaron.formatting import Amount, Day, amount_text, day_text, moment_text

FIRST_OF_JUNE = date(2030, 6, 1)


@pytest.mark.parametrize(
    ("locale", "text"),
    [
        ("de", "Samstag, 1. Juni 2030"),
        ("en", "Saturday, June 1, 2030"),
        ("es", "sábado, 1 de junio de 2030"),
        ("fr", "samedi 1 juin 2030"),
        ("it", "sabato 1 giugno 2030"),
        ("nl", "zaterdag 1 juni 2030"),
        ("pt-PT", "sábado, 1 de junho de 2030"),
    ],
)
def test_a_full_day_reads_as_cldr_writes_it(locale, text):
    """Words, order and punctuation come from CLDR."""
    assert day_text(FIRST_OF_JUNE, locale, weekday=True, year=True) == text


@pytest.mark.parametrize(
    ("locale", "text"),
    [
        ("de", "Samstag, 1. Juni"),
        ("en", "Saturday, June 1"),
        ("es", "sábado, 1 de junio"),
        ("fr", "samedi 1 juin"),
        ("pt-PT", "sábado, 1 de junho"),
    ],
)
def test_a_day_of_this_year_leaves_out_the_year_and_what_leads_to_it(locale, text):
    """The full format without its year, nor the comma or the « de » before it."""
    assert day_text(FIRST_OF_JUNE, locale, weekday=True, year=False) == text


def test_a_day_without_its_weekday():
    """The long format with the year, the month and day alone without it."""
    assert day_text(FIRST_OF_JUNE, "de", weekday=False, year=True) == "1. Juni 2030"
    assert day_text(FIRST_OF_JUNE, "en", weekday=False, year=False) == "June 1"


def test_a_language_the_app_does_not_speak_reads_english():
    """A day for an unknown language is the English one."""
    assert day_text(FIRST_OF_JUNE, "ja", weekday=False, year=False) == "June 1"


@pytest.mark.parametrize(
    ("locale", "text"),
    [
        ("en", "Saturday, June 1, 8:30 PM"),
        ("fr", "samedi 1 juin, 20:30"),
        ("it", "sabato 1 giugno 20:30"),
    ],
)
def test_a_moment_joins_the_day_and_the_time_as_cldr_does(locale, text):
    """Each language joins them its own way, and English reads the clock in
    twelve hours."""
    moment = datetime(2030, 6, 1, 20, 30)
    assert moment_text(moment, locale, year=False) == text


@pytest.mark.parametrize(
    ("locale", "small", "large"),
    [
        ("en", "€1,234.50", "€12,345.00"),
        ("fr", "1 234,50 €", "12 345,00 €"),
        ("de", "1.234,50 €", "12.345,00 €"),
        ("nl", "€ 1.234,50", "€ 12.345,00"),
        ("es", "1234,50 €", "12.345,00 €"),
        ("it", "1234,50 €", "12.345,00 €"),
        ("pt-PT", "1234,50 €", "12 345,00 €"),
    ],
)
def test_an_amount_reads_as_the_browser_writes_it(locale, small, large):
    """CLDR's separators and symbol. Spanish, Italian and Portugal's
    Portuguese group the thousands from five digits on, as browsers do."""
    assert amount_text(123450, locale) == small
    assert amount_text(1234500, locale) == large


def test_day_and_amount_render_in_each_language():
    """Put into a text, they are written in the text's language."""
    assert Day(FIRST_OF_JUNE, weekday=False, year=False).render("fr") == "1 juin"
    assert Amount(1250).render("en") == "€12.50"
