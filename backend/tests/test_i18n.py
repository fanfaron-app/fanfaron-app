import pytest

from fanfaron.i18n import (
    DEFAULT_LOCALE,
    Msg,
    Plural,
    Verbatim,
    babel_code,
    catalog,
    check_catalogs,
    negotiate_locale,
    system_locale,
)


@pytest.fixture
def no_locale_env(monkeypatch):
    """No language in the environment, whatever the machine running the tests
    sets."""
    for name in ("LC_ALL", "LC_MESSAGES", "LANG"):
        monkeypatch.delenv(name, raising=False)

    return monkeypatch


def test_negotiate_locale_none_returns_default():
    """A missing header falls back to the default locale."""
    assert negotiate_locale(None) == DEFAULT_LOCALE


def test_negotiate_locale_empty_returns_default():
    """An empty header falls back to the default locale."""
    assert negotiate_locale("") == DEFAULT_LOCALE


def test_negotiate_locale_supported_tag():
    """A bare supported tag is returned as-is."""
    assert negotiate_locale("fr") == "fr"


def test_negotiate_locale_parses_weighted_header():
    """A weighted, region-tagged header resolves to its primary supported subtag."""
    assert negotiate_locale("fr-FR,fr;q=0.9,en;q=0.8") == "fr"


def test_negotiate_locale_unsupported_returns_default():
    """A header with only unsupported languages falls back to the default."""
    assert negotiate_locale("ja-JP,ja;q=0.9") == DEFAULT_LOCALE


@pytest.mark.parametrize(
    ("header", "locale"),
    [("pt-PT", "pt-PT"), ("pt_PT", "pt-PT"), ("PT-pt", "pt-PT")],
)
def test_negotiate_locale_finds_the_portuguese_of_portugal(header, locale):
    """The app's Portuguese is Portugal's, whatever the spelling."""
    assert negotiate_locale(header) == locale


@pytest.mark.parametrize("header", ["pt-BR,es;q=0.8", "pt,es;q=0.8"])
def test_negotiate_locale_does_not_take_brazil_for_portugal(header):
    """The Portuguese of Brazil is another language, and so is "pt" alone per
    CLDR: the next one asked for wins, as in the app."""
    assert negotiate_locale(header) == "es"


def test_babel_code_uses_an_underscore():
    """Babel and gettext write "pt_PT" where the app writes "pt-PT"."""
    assert babel_code("pt-PT") == "pt_PT"
    assert babel_code("fr") == "fr"


def test_english_needs_no_catalog():
    """The code is written in English: its texts are the English ones."""
    assert catalog("en").gettext("Rehearsal") == "Rehearsal"


def test_a_language_the_app_does_not_speak_reads_english():
    """A text for an unknown language is the English one."""
    assert Msg("Rehearsal").render("ja") == "Rehearsal"


def test_msg_reads_the_catalog_of_the_language():
    """A text is translated when it is rendered."""
    assert Msg("Rehearsal").render("fr") == "Répétition"
    assert Msg("Rehearsal").render("pt-PT") == "Ensaio"


def test_msg_fills_its_parameters():
    """The parameters go into the translated text."""
    assert Msg("{name} is a member again").render("en", name="Kim") == (
        "Kim is a member again"
    )


def test_a_localized_parameter_reads_in_the_language_of_the_text():
    """A parameter that is itself a text is translated in the same language."""
    rendered = Msg("Cancelled: {title}").render("fr", title=Msg("Rehearsal"))
    assert rendered == "Annulé : Répétition"


def test_a_bound_text_renders_later():
    """A text keeps its parameters until a reader's language is known."""
    bound = Msg("{name} is a member again").bind(name=Verbatim("Kim"))
    assert bound.render("en") == "Kim is a member again"


@pytest.mark.parametrize(
    ("count", "locale", "text"),
    [
        (1, "en", "1 tune"),
        (2, "en", "2 tunes"),
        (0, "fr", "0 morceau"),
        (2, "fr", "2 morceaux"),
        (1_000_000, "fr", "1000000 morceaux"),
        (0, "pt-PT", "0 temas"),
    ],
)
def test_plural_follows_the_rules_of_the_language(count, locale, text):
    """CLDR's plural rules: French has 0 in the singular, Portugal's
    Portuguese does not, and both say millions in the plural."""
    tunes = Plural("{count} tune", "{count} tunes")
    assert tunes.render(locale, count=count) == text
    assert tunes.bind(count=count).render(locale) == text


def test_verbatim_reads_the_same_in_every_language():
    """A text a member wrote is not translated."""
    assert Verbatim("Concert").render("fr") == "Concert"


def test_system_locale_reads_lang(no_locale_env):
    """A supported LANG (region + encoding stripped) is resolved."""
    no_locale_env.setenv("LANG", "fr_FR.UTF-8")
    assert system_locale() == "fr"


def test_system_locale_prefers_lc_all(no_locale_env):
    """LC_ALL wins over LANG."""
    no_locale_env.setenv("LC_ALL", "fr_FR.UTF-8")
    no_locale_env.setenv("LANG", "en_US.UTF-8")
    assert system_locale() == "fr"


def test_system_locale_reads_the_portuguese_of_portugal(no_locale_env):
    """The region of the environment's language counts."""
    no_locale_env.setenv("LANG", "pt_PT.UTF-8")
    assert system_locale() == "pt-PT"


def test_system_locale_unsupported_returns_default(no_locale_env):
    """An unsupported environment locale falls back to the default."""
    no_locale_env.setenv("LANG", "ja_JP.UTF-8")
    assert system_locale() == DEFAULT_LOCALE


def test_system_locale_ignores_the_character_set(no_locale_env):
    """LC_CTYPE says how characters are encoded, not the language: Python
    sets it to C.UTF-8 when the machine lacks the language of LANG."""
    no_locale_env.setenv("LC_CTYPE", "C.UTF-8")
    no_locale_env.setenv("LANG", "fr_FR.UTF-8")
    assert system_locale() == "fr"


def test_system_locale_empty_returns_default(no_locale_env):
    """No environment locale falls back to the default."""
    assert system_locale() == DEFAULT_LOCALE


def test_a_missing_compiled_catalog_says_what_to_run(monkeypatch, tmp_path):
    """Without its .mo files, a process stops with the command that makes
    them, not on its first translated text."""
    catalog.cache_clear()
    monkeypatch.setattr("fanfaron.i18n.LOCALES_DIR", tmp_path)
    try:
        with pytest.raises(RuntimeError, match="just i18n-compile"):
            check_catalogs()
    finally:
        catalog.cache_clear()


def test_check_catalogs_loads_every_language():
    """With the catalogs compiled, every language loads."""
    check_catalogs()
    assert catalog("de").gettext("Rehearsal") == "Probe"
