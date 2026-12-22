"""Languages and translations of the texts the server writes.

The code writes each text in English, as `Msg("…")`. `pybabel extract` finds
them, and `locales/<language>/LC_MESSAGES/messages.po` holds their
translations. The `.mo` files are compiled from those at build time: `just
i18n-compile`, the Containerfile and the test setup do it.

A text is rendered for a language given each time. Most texts go to other
users than the one who made the request, each in their own language.
"""

import gettext
import os
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Annotated, Literal, Protocol, get_args
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import babel
from pydantic import AfterValidator, Field

# Kept in sync with the frontend paraglide locales (project.inlang/settings.json).
Locale = Literal["de", "en", "es", "fr", "it", "nl", "pt-PT"]
DEFAULT_LOCALE = "en"
SUPPORTED_LOCALES: tuple[str, ...] = get_args(Locale)

LOCALES_DIR = Path(__file__).parent / "locales"
DOMAIN = "messages"


def babel_code(locale: str) -> str:
    """The code Babel and gettext know a language by: "pt_PT" for "pt-PT"."""
    return locale.replace("-", "_")


_SPELLINGS = {locale.lower(): locale for locale in SUPPORTED_LOCALES}


def _supported(tag: str) -> str | None:
    """The supported language a tag such as "fr-FR" or "pt_PT" asks for, per
    Babel: the tag itself, else its language alone. Per CLDR, "pt" alone is
    the Portuguese of Brazil, like "pt-BR": it asks for none. Babel's own
    aliases, which make it Portugal's, are left out, as the app does."""
    found = babel.negotiate_locale(
        [tag.strip().replace("_", "-")], SUPPORTED_LOCALES, sep="-", aliases={}
    )
    # Babel answers in the spelling it was given, such as "pt-pt".
    return _SPELLINGS.get(found.lower()) if found else None


@cache
def catalog(locale: str) -> gettext.NullTranslations:
    """The translations of a language. English, the language of the code,
    needs none; nor does a language the app does not speak, which reads
    English."""
    if locale == DEFAULT_LOCALE or locale not in SUPPORTED_LOCALES:
        return gettext.NullTranslations()

    try:
        return gettext.translation(DOMAIN, LOCALES_DIR, languages=[babel_code(locale)])
    except FileNotFoundError as exc:
        raise RuntimeError(
            f"No compiled translations for {locale}: run `just i18n-compile`"
        ) from exc


def check_catalogs() -> None:
    """Load every catalog now: a process started without its compiled
    translations stops at once, rather than on its first translated text."""
    for locale in SUPPORTED_LOCALES:
        catalog(locale)


class Localized(Protocol):
    """Something written in each reader's language."""

    def render(self, locale: str) -> str:
        """The text in this language."""


type Param = str | int | Localized
"""A value put into a text. A localized one is written in the text's language."""


def _fill(text: str, locale: str, params: dict[str, Param]) -> str:
    """Put the parameters into a translated text."""
    return text.format(
        **{
            key: value if isinstance(value, str | int) else value.render(locale)
            for key, value in params.items()
        }
    )


@dataclass(frozen=True)
class Msg:
    """A text of the server, written in English and translated when rendered.
    The context tells apart two meanings of the same English text."""

    text: str
    context: str | None = None

    def render(self, locale: str, **params: Param) -> str:
        """The text in this language, with its parameters."""
        translations = catalog(locale)
        text = (
            translations.pgettext(self.context, self.text)
            if self.context
            else translations.gettext(self.text)
        )
        return _fill(text, locale, params)

    def bind(self, **params: Param) -> Bound:
        """The text with its parameters, to render later in a reader's language."""
        return Bound(self, params)


@dataclass(frozen=True)
class Plural:
    """A text whose words depend on a number, such as "{count} tunes"."""

    singular: str
    plural: str

    def render(self, locale: str, *, count: int, **params: Param) -> str:
        """The text for this number, in this language."""
        text = catalog(locale).ngettext(self.singular, self.plural, count)
        return _fill(text, locale, {"count": count, **params})

    def bind(self, *, count: int, **params: Param) -> Bound:
        """The text with its number, to render later in a reader's language."""
        return Bound(self, {"count": count, **params})


@dataclass(frozen=True)
class Bound:
    """A text and its parameters, rendered later in a reader's language."""

    message: Msg | Plural
    params: dict[str, Param] = field(default_factory=dict)

    def render(self, locale: str) -> str:
        """The text in this language."""
        return self.message.render(locale, **self.params)  # type: ignore[arg-type]


@dataclass(frozen=True)
class Verbatim:
    """A text that reads the same in every language, such as one a member
    wrote."""

    text: str

    def render(self, _locale: str) -> str:
        """The text, whatever the language."""
        return self.text


def negotiate_locale(accept_language: str | None, default: str = DEFAULT_LOCALE) -> str:
    """Pick a supported locale from an Accept-Language header, else `default`."""
    if not accept_language:
        return default

    for part in accept_language.split(","):
        if supported := _supported(part.split(";")[0]):
            return supported

    return default


def system_locale() -> str:
    """Best-effort UI locale from the environment: LC_ALL, else LC_MESSAGES,
    else LANG, as POSIX reads them. Not `babel.default_locale`: it also reads
    LC_CTYPE, the character set, which Python sets to C.UTF-8 when the
    machine lacks the language LANG asks for (PEP 538)."""
    raw = (
        os.environ.get("LC_ALL")
        or os.environ.get("LC_MESSAGES")
        or os.environ.get("LANG")
        or ""
    )
    return _supported(raw.split(".")[0]) or DEFAULT_LOCALE


def _known_time_zone(name: str) -> str:
    """Refuse a name the time zone database does not know."""
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError) as exc:
        raise ValueError("Unknown time zone") from exc

    return name


TimeZoneName = Annotated[
    str, Field(min_length=1, max_length=64), AfterValidator(_known_time_zone)
]
"""An IANA time zone name, such as "Europe/Paris"."""
