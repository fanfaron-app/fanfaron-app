"""Link previews for the apps that fetch a page to show a card for a link.

Their crawlers do not run the app, so the tags it sets never reach them. nginx
sends the crawlers it recognises here (see the link preview map in the nginx
template), and every other visitor gets the app as usual.
"""

from html import escape
from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.responses import HTMLResponse

from fanfaron.config import settings
from fanfaron.errors import ApiError
from fanfaron.i18n import SUPPORTED_LOCALES, Msg, negotiate_locale
from fanfaron.models import Fanfare
from fanfaron.routers.dependencies import DbSession
from fanfaron.routers.invitations import valid_link_or_error
from fanfaron.services.link_cards import item_card
from fanfaron.services.logos import card_image
from fanfaron.services.storage import absolute_url

router = APIRouter(prefix="/api/link-preview", tags=["link-preview"])

# The bands that use the app are French: a crawler that says nothing gets that.
PREVIEW_DEFAULT_LOCALE = "fr"

# Open Graph writes a locale with an underscore and a territory (ogp.me).
_OG_LOCALES = {
    "de": "de_DE",
    "en": "en_US",
    "es": "es_ES",
    "fr": "fr_FR",
    "it": "it_IT",
    "nl": "nl_NL",
    "pt-PT": "pt_PT",
}

_SITE_NAME = "Fanfaron.app"

_APP_DESCRIPTION = Msg(
    "Fanfaron.app helps marching bands organize events, track attendance, "
    "and host their sheet music and setlists."
)
_JOIN_TITLE = Msg("Join {name} on Fanfaron.app")
_JOIN_DESCRIPTION = Msg(
    "{name} invites you to Fanfaron.app, where the band plans its events."
)
_IMAGE_ALT = Msg("The Fanfaron.app logo")


def _locale(fb_locale: str | None, accept_language: str | None) -> str:
    """The language of the card: the one Facebook asks for, else the crawler's."""
    crawler = negotiate_locale(accept_language, default=PREVIEW_DEFAULT_LOCALE)
    return negotiate_locale(fb_locale, default=crawler)


async def _band_picture(fanfare: Fanfare) -> str | None:
    """The address of the picture made from a band's logo, when it has one."""
    picture = await card_image(fanfare)
    return absolute_url(picture) if picture else None


def _on_site(path: str) -> str:
    """The address of a path on this site. A path that looks like another host
    ("//elsewhere.org") stays a path here."""
    return f"{settings.app_url}/{path.lstrip('/')}"


def _page(
    *,
    locale: str,
    url: str,
    title: str,
    description: str,
    image: str,
    image_alt: str,
) -> str:
    """The HTML of a card: its title and text, and the Open Graph tags."""
    alternates = "".join(
        f'<meta property="og:locale:alternate" content="{_OG_LOCALES[other]}">'
        for other in SUPPORTED_LOCALES
        if other != locale
    )
    # The app's picture and a band's are both 1200 by 630, and shown large.
    size = (
        '<meta property="og:image:width" content="1200">'
        '<meta property="og:image:height" content="630">'
    )
    e = escape
    return (
        f'<!doctype html><html lang="{locale}"><head><meta charset="utf-8">'
        f"<title>{e(title)}</title>"
        f'<meta name="description" content="{e(description)}">'
        f'<meta property="og:type" content="website">'
        f'<meta property="og:site_name" content="{_SITE_NAME}">'
        f'<meta property="og:url" content="{e(url)}">'
        f'<meta property="og:title" content="{e(title)}">'
        f'<meta property="og:description" content="{e(description)}">'
        f'<meta property="og:image" content="{e(image)}">'
        f"{size}"
        f'<meta property="og:image:alt" content="{e(image_alt)}">'
        f'<meta property="og:locale" content="{_OG_LOCALES[locale]}">'
        f"{alternates}"
        '<meta name="twitter:card" content="summary_large_image">'
        f"</head><body><h1>{e(title)}</h1><p>{e(description)}</p></body></html>"
    )


async def _band_card(
    session: DbSession, path: str, locale: str
) -> tuple[str, str, Fanfare] | None:
    """The title and text of the card of a page about a band, and the band:
    an invitation, or an event, a piece, a setlist or an announcement by its
    page or its short link."""
    parts = path.strip("/").split("/")
    if len(parts) == 2 and parts[0] == "join":
        try:
            _link, fanfare = await valid_link_or_error(parts[1], session)
        except ApiError:
            return None

        return (
            _JOIN_TITLE.render(locale, name=fanfare.name),
            _JOIN_DESCRIPTION.render(locale, name=fanfare.name),
            fanfare,
        )

    card = await item_card(session, path, locale)
    if not card:
        return None

    return card.title, card.description, card.fanfare


# HEAD too: some crawlers check a link with it before fetching the page. A
# route of its own, left out of the spec: one route with both methods gave them
# the same operationId, and FastAPI picked the method from a set, so the spec
# changed from one run to the next.
@router.head("/{path:path}", include_in_schema=False, response_class=HTMLResponse)
@router.get(
    "/{path:path}",
    summary="Link preview for a crawler",
    response_class=HTMLResponse,
)
async def link_preview(
    path: str,
    session: DbSession,
    fb_locale: Annotated[str | None, Query()] = None,
    accept_language: Annotated[str | None, Header()] = None,
) -> HTMLResponse:
    """The card for a page of the app. An invitation shows its band. An event,
    a piece, a setlist or an announcement, by its page or its short link,
    shows what it is and its band. Any other page shows the app and nothing of its content."""
    locale = _locale(fb_locale, accept_language)
    url = _on_site(path)
    title = _SITE_NAME
    description = _APP_DESCRIPTION.render(locale)
    image = absolute_url("/og-image.png")
    image_alt = _IMAGE_ALT.render(locale)

    # In maintenance the database may be away: the card shows the app only.
    band_card = (
        None if settings.maintenance_mode else await _band_card(session, path, locale)
    )
    if band_card:
        title, description, fanfare = band_card
        picture = await _band_picture(fanfare)
        if picture:
            image = picture
            image_alt = fanfare.name

    html = _page(
        locale=locale,
        url=url,
        title=title,
        description=description,
        image=image,
        image_alt=image_alt,
    )
    return HTMLResponse(
        html,
        headers={
            # A card, not a page to index.
            "X-Robots-Tag": "noindex",
            # nginx sends crawlers here and browsers to the app, from the same
            # address; the card also changes with the language asked for.
            "Vary": "User-Agent, Accept-Language",
            "Content-Language": locale,
        },
    )
