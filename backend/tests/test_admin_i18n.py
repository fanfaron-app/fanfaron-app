"""The backoffice in French: its own catalog, merged into sqladmin's."""

import re
from pathlib import Path

import pytest
from babel.messages.extract import extract_from_dir
from babel.messages.frontend import parse_mapping_cfg
from babel.messages.pofile import read_po
from sqladmin import i18n as sqladmin_i18n

from fanfaron import admin
from fanfaron.admin import ADMIN_DOMAIN, ADMIN_LOCALES, add_backoffice_translations
from fanfaron.i18n import LOCALES_DIR

BACKEND = Path(__file__).parent.parent
# The keywords `just i18n` passes to `pybabel extract` for this domain.
KEYWORDS = {
    "gettext": None,
    "ngettext": (1, 2),
    "lazy_gettext": None,
    "_": None,
    "backoffice_text": None,
}


def _catalog(locale: str):
    """The backoffice catalog of a language, as its .po file holds it."""
    path = LOCALES_DIR / locale / "LC_MESSAGES" / f"{ADMIN_DOMAIN}.po"
    with path.open("rb") as file:
        return read_po(file, locale=locale)


def _in_code() -> set[str]:
    """The backoffice texts, as `just i18n` finds them."""
    with (BACKEND / "babel-admin.cfg").open() as file:
        method_map, options_map = parse_mapping_cfg(file)

    found = set()
    for _file, _line, message, _comments, _context in extract_from_dir(
        BACKEND / "src" / "fanfaron",
        method_map=method_map,
        options_map=options_map,
        keywords=KEYWORDS,
    ):
        found.add(message[0] if isinstance(message, tuple) else message)

    return found


def _slots(text: str) -> list[str]:
    """The placeholders of a text, sorted."""
    return sorted(re.findall(r"%\(\w+\)[sd]", text))


@pytest.mark.parametrize("locale", ADMIN_LOCALES)
def test_every_backoffice_text_is_translated(locale):
    """A text added to the backoffice needs `just i18n` and its translation."""
    catalog = _catalog(locale)
    held = {
        message.id[0] if message.pluralizable else message.id
        for message in catalog
        if message.id
    }
    assert held == _in_code()


@pytest.mark.parametrize("locale", ADMIN_LOCALES)
def test_no_backoffice_translation_is_empty_or_fuzzy(locale):
    """gettext leaves out an empty or fuzzy translation, and shows English."""
    catalog = _catalog(locale)
    for message in catalog:
        if not message.id:
            continue

        forms = message.string if message.pluralizable else (message.string,)
        assert all(forms), message.id
        assert not message.fuzzy, message.id

    assert not catalog.obsolete


@pytest.mark.parametrize("locale", ADMIN_LOCALES)
def test_backoffice_translations_keep_the_placeholders(locale):
    """A translation has the placeholders of its English text. The singular
    of a plural may leave out the number."""
    for message in _catalog(locale):
        if not message.id:
            continue

        if message.pluralizable:
            assert _slots(message.string[-1]) == _slots(message.id[-1]), message.id
            assert set(_slots(message.string[0])) <= set(_slots(message.id[0]))
        else:
            assert _slots(message.string) == _slots(message.id), message.id


@pytest.mark.parametrize("locale", ADMIN_LOCALES)
def test_a_count_picks_the_right_plural(locale):
    """The merged catalog counts with sqladmin's plural rule: one for 1, the
    plural for any other count."""
    merged = sqladmin_i18n.translations[locale]
    for message in _catalog(locale):
        if not (message.id and message.pluralizable):
            continue

        assert merged.ngettext(*message.id, 1) == message.string[0]
        for count in (2, 5, 1_000_000):
            assert merged.ngettext(*message.id, count) == message.string[-1]


def test_a_missing_compiled_catalog_stops_the_start(monkeypatch, tmp_path):
    """Without its .mo file, the backoffice would show English: it says so at
    once."""
    monkeypatch.setattr(admin, "LOCALES_DIR", tmp_path)
    with pytest.raises(RuntimeError, match="just i18n-compile"):
        add_backoffice_translations()
