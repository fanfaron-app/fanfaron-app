import re
import tomllib
from pathlib import Path

import pytest
from babel.messages.extract import extract_from_dir
from babel.messages.frontend import parse_keywords
from babel.messages.pofile import read_po

from fanfaron.i18n import (
    DEFAULT_LOCALE,
    DOMAIN,
    LOCALES_DIR,
    SUPPORTED_LOCALES,
    babel_code,
)

# gettext shows the English text for a text a catalog lacks, and Python prints
# a placeholder it does not know as is. Nothing else would notice.

BACKEND = Path(__file__).parent.parent
TRANSLATED = [locale for locale in SUPPORTED_LOCALES if locale != DEFAULT_LOCALE]


def _catalog(locale: str):
    """The catalog of a language, as its .po file holds it."""
    path = LOCALES_DIR / babel_code(locale) / "LC_MESSAGES" / f"{DOMAIN}.po"
    with path.open("rb") as file:
        return read_po(file, locale=babel_code(locale))


def _in_code() -> set[tuple[str | None, str]]:
    """The texts of the code, as `pybabel extract` finds them: each one's
    context and English text."""
    config = tomllib.loads((BACKEND / "pyproject.toml").read_text())
    options = config["tool"]["babel"]["extract_messages"]
    keywords = parse_keywords(options["keywords"].split())
    found = set()
    for _file, _line, message, _comments, context in extract_from_dir(
        BACKEND / options["input-paths"], keywords=keywords
    ):
        singular = message[0] if isinstance(message, tuple) else message
        found.add((context, singular))

    return found


def _slots(text: str) -> list[str]:
    """The placeholders of a text, sorted."""
    return sorted(re.findall(r"\{[^}]*\}", text))


@pytest.mark.parametrize("locale", TRANSLATED)
def test_every_text_of_the_code_is_translated(locale):
    """A text added to the code needs `just i18n` and its translations."""
    catalog = _catalog(locale)
    held = {
        (message.context, message.id[0] if message.pluralizable else message.id)
        for message in catalog
        if message.id
    }
    assert held == _in_code()


@pytest.mark.parametrize("locale", TRANSLATED)
def test_no_translation_is_empty_or_fuzzy(locale):
    """gettext leaves out an empty or fuzzy translation, and shows English."""
    catalog = _catalog(locale)
    for message in catalog:
        if not message.id:
            continue

        forms = message.string if message.pluralizable else (message.string,)
        assert all(forms), message.id
        assert not message.fuzzy, message.id

    assert not catalog.obsolete


@pytest.mark.parametrize("locale", TRANSLATED)
def test_translations_keep_the_placeholders(locale):
    """Each translation has the placeholders of its English text, and no
    other."""
    for message in _catalog(locale):
        if not message.id:
            continue

        english = message.id[-1] if message.pluralizable else message.id
        forms = message.string if message.pluralizable else (message.string,)
        for form in forms:
            assert _slots(form) == _slots(english), (message.id, form)
