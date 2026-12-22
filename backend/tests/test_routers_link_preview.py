import io
import json
from datetime import UTC, datetime, timedelta
from html import unescape
from pathlib import Path
from unittest.mock import patch
from uuid import uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.i18n import SUPPORTED_LOCALES
from fanfaron.main import app
from fanfaron.models import EventGroup, InvitationLink, Setlist, SetlistItem
from fanfaron.routers.dependencies import get_redis
from fanfaron.routers.link_preview import _APP_DESCRIPTION
from fanfaron.services.storage import absolute_url
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
async def test_client(async_session: AsyncSession):
    """A client whose requests read the test database."""

    async def override_session():
        yield async_session

    async def override_redis():
        return fakeredis.aioredis.FakeRedis()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def _band_with_link(
    session: AsyncSession, name: str, *, logo: str | None = None, days: int = 1
):
    """A band and an invitation link to it, with the token "tok"."""
    user = UserFactory()
    fanfare = FanfareFactory(name=name, logo=logo)
    session.add_all([user, fanfare])
    await session.commit()
    session.add(
        InvitationLink(
            fanfare_id=fanfare.id,
            token="tok",
            created_by=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=days),
        )
    )
    await session.commit()
    return fanfare


@pytest.mark.asyncio
async def test_preview_of_the_home_page_is_french_by_default(test_client):
    """A crawler that names no language gets the card in French."""
    response = await test_client.get("/api/link-preview/")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.headers["x-robots-tag"] == "noindex"
    html = response.text
    assert '<html lang="fr">' in html
    assert '<meta property="og:title" content="Fanfaron.app">' in html
    assert "aide les fanfares" in html
    assert '<meta property="og:locale" content="fr_FR">' in html
    assert '<meta property="og:locale:alternate" content="en_US">' in html
    assert '<meta property="og:url" content="https://fanfaron.app/">' in html
    assert (
        '<meta property="og:image" content="https://fanfaron.app/og-image.png">' in html
    )
    assert '<meta name="twitter:card" content="summary_large_image">' in html


@pytest.mark.asyncio
async def test_preview_follows_the_crawler_language(test_client):
    """A crawler that asks for English gets English."""
    response = await test_client.get(
        "/api/link-preview/", headers={"Accept-Language": "en-US,en;q=0.9"}
    )

    assert '<html lang="en">' in response.text
    assert "helps marching bands" in response.text
    assert '<meta property="og:locale" content="en_US">' in response.text
    assert response.headers["content-language"] == "en"


@pytest.mark.parametrize(
    ("fb_locale", "lang"),
    [("en_US", "en"), ("fr_FR", "fr"), ("de_DE", "de"), ("ja_JP", "en")],
)
@pytest.mark.asyncio
async def test_preview_takes_the_language_facebook_asks_for(
    test_client, fb_locale, lang
):
    """Facebook asks for a translation with fb_locale; one we lack falls back."""
    response = await test_client.get(
        "/api/link-preview/",
        params={"fb_locale": fb_locale},
        headers={"Accept-Language": "en"},
    )

    assert f'<html lang="{lang}">' in response.text


@pytest.mark.asyncio
async def test_preview_of_an_invitation_shows_the_band(
    test_client, async_session, storage_dir
):
    """An invitation shows the band it leads to, with its logo."""
    _store_logo(storage_dir, "logos/brass.png")
    await _band_with_link(async_session, "Brass Crew", logo="logos/brass.png")

    response = await test_client.get("/api/link-preview/join/tok")

    html = response.text
    assert "Rejoindre Brass Crew sur Fanfaron.app" in html
    assert "Brass Crew vous invite" in html
    assert "logos/brass-card.jpg" in html
    assert '<meta property="og:url" content="https://fanfaron.app/join/tok">' in html
    assert '<meta name="twitter:card" content="summary_large_image">' in html


@pytest.mark.asyncio
async def test_preview_of_an_invitation_without_logo_shows_the_app_image(
    test_client, async_session
):
    """A band with no logo takes the app's image."""
    await _band_with_link(async_session, "Brass Crew")

    response = await test_client.get(
        "/api/link-preview/join/tok", headers={"Accept-Language": "en"}
    )

    assert "Join Brass Crew on Fanfaron.app" in response.text
    assert "og-image.png" in response.text


@pytest.mark.asyncio
async def test_preview_of_an_expired_invitation_names_no_band(
    test_client, async_session
):
    """A link that no longer works shows the app, not the band."""
    await _band_with_link(async_session, "Brass Crew", days=-1)

    response = await test_client.get("/api/link-preview/join/tok")

    assert "Brass Crew" not in response.text
    assert '<meta property="og:title" content="Fanfaron.app">' in response.text


@pytest.mark.asyncio
async def test_preview_of_a_private_page_shows_only_the_app(test_client, async_session):
    """A page behind sign-in shows the app and nothing of its content."""
    fanfare = FanfareFactory(name="Secret Band")
    async_session.add(fanfare)
    await async_session.commit()

    response = await test_client.get(f"/api/link-preview/fanfare/{fanfare.slug}/events")

    assert "Secret Band" not in response.text
    assert '<meta property="og:title" content="Fanfaron.app">' in response.text


@pytest.mark.asyncio
async def test_preview_escapes_what_a_band_named(test_client, async_session):
    """A band name is text, never markup."""
    await _band_with_link(async_session, '<script>"x"</script>')

    response = await test_client.get("/api/link-preview/join/tok")

    assert "<script>" not in response.text
    assert "&lt;script&gt;" in response.text


@pytest.mark.asyncio
async def test_preview_answers_a_head_request(test_client):
    """Some crawlers check a link with HEAD before they fetch it."""
    response = await test_client.head("/api/link-preview/join/tok")

    assert response.status_code == 200


@pytest.mark.asyncio
async def test_preview_keeps_its_address_on_the_site(test_client):
    """A path that looks like another host stays a path of the site."""
    response = await test_client.get("/api/link-preview///elsewhere.org/x")

    assert (
        '<meta property="og:url" content="https://fanfaron.app/elsewhere.org/x">'
        in response.text
    )


@pytest.mark.asyncio
@pytest.mark.asyncio
async def test_the_card_shows_the_logo_on_the_night_blue_of_the_app(
    test_client, async_session, storage_dir
):
    """The picture is a 1200 by 630 JPEG, shown large. A logo with a
    transparent background is centred on the night blue, which shows through
    it."""
    _store_logo(storage_dir, "logos/brass.webp", size=(600, 200))
    await _band_with_link(async_session, "Brass Crew", logo="logos/brass.webp")

    response = await test_client.get("/api/link-preview/join/tok")

    assert _og(response.text, "image").endswith("logos/brass-card.jpg")
    assert _og(response.text, "image:width") == "1200"
    assert _og(response.text, "image:height") == "630"
    assert '<meta name="twitter:card" content="summary_large_image">' in response.text
    with Image.open(storage_dir / "logos/brass-card.jpg") as card:
        assert (card.format, card.size) == ("JPEG", (1200, 630))
        assert _close(card.getpixel((10, 10)), NIGHT_BLUE)
        # The logo's transparent margin, inside its box.
        assert _close(card.getpixel((388, 245)), NIGHT_BLUE)
        assert _close(card.getpixel((600, 315)), (240, 180, 50))


@pytest.mark.asyncio
async def test_a_logo_with_its_own_background_is_drawn_as_a_rounded_card(
    test_client, async_session, storage_dir
):
    """A logo that covers its whole box gets rounded corners: its own corner
    shows the night blue, or the shadow under it, and not the logo."""
    _store_picture(
        storage_dir, "logos/red.png", Image.new("RGB", (400, 400), (200, 40, 40))
    )
    await _band_with_link(async_session, "Red Band", logo="logos/red.png")

    await test_client.get("/api/link-preview/join/tok")

    with Image.open(storage_dir / "logos/red-card.jpg") as card:
        # The logo fits in a 430 px square, centred.
        corner = card.getpixel((385, 100))
        assert not _close(corner, (200, 40, 40), tolerance=60)
        assert _close(card.getpixel((600, 315)), (200, 40, 40))


@pytest.mark.asyncio
async def test_a_dark_logo_on_a_transparent_background_goes_on_ivory(
    test_client, async_session, storage_dir
):
    """A dark logo would disappear on the night blue: it goes on ivory."""
    picture = Image.new("RGBA", (400, 400), (0, 0, 0, 0))
    picture.paste((10, 10, 10, 255), (50, 50, 350, 350))
    _store_picture(storage_dir, "logos/dark.png", picture)
    await _band_with_link(async_session, "Dark Band", logo="logos/dark.png")

    await test_client.get("/api/link-preview/join/tok")

    with Image.open(storage_dir / "logos/dark-card.jpg") as card:
        assert _close(card.getpixel((10, 10)), IVORY)
        assert _close(card.getpixel((600, 315)), (10, 10, 10))


@pytest.mark.asyncio
async def test_a_logo_with_nothing_to_show_stays_on_the_night_blue(
    test_client, async_session, storage_dir
):
    """A logo that is all transparent has no colour to weigh: the night blue
    stays."""
    _store_picture(
        storage_dir, "logos/empty.png", Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    )
    await _band_with_link(async_session, "Empty Band", logo="logos/empty.png")

    await test_client.get("/api/link-preview/join/tok")

    with Image.open(storage_dir / "logos/empty-card.jpg") as card:
        assert _close(card.getpixel((600, 315)), NIGHT_BLUE)


@pytest.mark.asyncio
async def test_a_small_logo_is_enlarged_twice_at_most(
    test_client, async_session, storage_dir
):
    """A 100 px logo grows to 200 px, not to the 430 px box: past that, it
    gets blurry."""
    _store_picture(
        storage_dir, "logos/small.png", Image.new("RGB", (100, 100), (200, 40, 40))
    )
    await _band_with_link(async_session, "Small Band", logo="logos/small.png")

    await test_client.get("/api/link-preview/join/tok")

    with Image.open(storage_dir / "logos/small-card.jpg") as card:
        # The logo runs from x 500 to 700: 520 is in, 480 is out.
        assert _close(card.getpixel((520, 315)), (200, 40, 40))
        assert not _close(card.getpixel((480, 315)), (200, 40, 40), tolerance=60)


@pytest.mark.asyncio
async def test_the_card_shows_the_address_of_the_app(
    test_client, async_session, storage_dir
):
    """The address in the corner of the picture is the app's own."""
    _store_logo(storage_dir, "logos/brass.png")
    await _band_with_link(async_session, "Brass Crew", logo="logos/brass.png")

    with patch(
        "fanfaron.services.logos.images.link_card", return_value=b"jpeg"
    ) as link_card:
        await test_client.get("/api/link-preview/join/tok")

    assert link_card.call_args.args[1] == "fanfaron.app"


@pytest.mark.asyncio
async def test_the_card_copy_of_the_logo_is_made_once(
    test_client, async_session, storage_dir
):
    """The second card reuses the copy the first one made."""
    _store_logo(storage_dir, "logos/brass.png")
    await _band_with_link(async_session, "Brass Crew", logo="logos/brass.png")
    await test_client.get("/api/link-preview/join/tok")

    with patch("fanfaron.services.logos.images.link_card") as link_card:
        response = await test_client.get("/api/link-preview/join/tok")

    link_card.assert_not_called()
    assert _og(response.text, "image").endswith("logos/brass-card.jpg")


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, b"not an image"])
async def test_a_logo_that_cannot_be_read_leaves_the_app_image(
    test_client, async_session, storage_dir, stored
):
    """A logo missing from the store, or not an image, gives the app's
    picture."""
    if stored is not None:
        (storage_dir / "brass.png").write_bytes(stored)

    await _band_with_link(async_session, "Brass Crew", logo="brass.png")

    response = await test_client.get("/api/link-preview/join/tok")

    assert "Brass Crew" in response.text
    assert _og(response.text, "image").endswith("og-image.png")


@pytest.mark.asyncio
async def test_preview_answers_during_maintenance(
    test_client, async_session, monkeypatch
):
    """In maintenance, a chat still gets the app's card, without the database."""
    await _band_with_link(async_session, "Brass Crew")
    monkeypatch.setattr(settings, "maintenance_mode", True)

    response = await test_client.get("/api/link-preview/join/tok")

    assert response.status_code == 200
    assert "Brass Crew" not in response.text
    assert '<meta property="og:title" content="Fanfaron.app">' in response.text


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_preview_describes_the_app_as_the_about_page_does(locale):
    """The card's text is the About page's, in each language."""
    messages = Path(__file__).parents[2] / "frontend" / "messages" / f"{locale}.json"
    about = json.loads(messages.read_text(encoding="utf-8"))["about_description"]
    assert _APP_DESCRIPTION.render(locale) == about


def test_preview_keeps_an_address_that_is_already_absolute():
    """A logo stored on S3 already has its full address."""
    url = "https://media.fanfaron.app/logos/brass.png"
    assert absolute_url(url) == url


# --- Cards of events, pieces and setlists ---


async def _band(session: AsyncSession, *, logo: str | None = None, **flags):
    """A band named "Brass Crew"."""
    fanfare = FanfareFactory(name="Brass Crew", logo=logo, **flags)
    session.add(fanfare)
    await session.commit()
    return fanfare


def _og(html: str, prop: str) -> str:
    """The content of an Open Graph tag of the card."""
    start = html.index(f'<meta property="og:{prop}" content="') + len(
        f'<meta property="og:{prop}" content="'
    )
    return unescape(html[start : html.index('">', start)])


NIGHT_BLUE = (0x1C, 0x25, 0x41)
IVORY = (0xFA, 0xF7, 0xF0)


def _close(colour, expected, tolerance=12) -> bool:
    """Whether a colour of a JPEG is the one expected, give or take the
    compression."""
    return all(abs(a - b) <= tolerance for a, b in zip(colour, expected, strict=True))


def _store_picture(storage_dir, name: str, picture: Image.Image) -> None:
    """Store an image in the public store, as a PNG."""
    output = io.BytesIO()
    picture.save(output, "PNG")
    path = storage_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(output.getvalue())


def _store_logo(storage_dir, name: str, size=(400, 200)) -> None:
    """Store a logo image in the public store: a light box on a transparent
    background, which shows well on the night blue."""
    picture = Image.new("RGBA", size, (0, 0, 0, 0))
    picture.paste((240, 180, 50, 255), (10, 10, size[0] - 10, size[1] - 10))
    output = io.BytesIO()
    picture.save(output, "PNG")
    path = storage_dir / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(output.getvalue())


async def _card(client: AsyncClient, path: str, language: str = "en") -> str:
    """The card a crawler asking in a language gets for a path."""
    response = await client.get(
        f"/api/link-preview/{path}", headers={"Accept-Language": language}
    )
    assert response.status_code == 200
    return response.text


async def _parade(session: AsyncSession, fanfare, **fields):
    """An event of the band on Saturday, August 15, 2099, at 20:00 UTC."""
    fields.setdefault("start_date", datetime(2099, 8, 15, 20, tzinfo=UTC))
    event = EventFactory(fanfare_id=fanfare.id, name="Summer Parade", **fields)
    session.add(event)
    await session.commit()
    return event


@pytest.mark.asyncio
async def test_the_card_of_an_event_shows_its_day_time_band_and_place(
    test_client, async_session
):
    """The time is the one in Paris, and the year shows as it is not this one."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare, location="Place du Parlement")

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert (
        _og(html, "title") == "Summer Parade · Saturday, August 15, 2099, 10:00\u202fPM"
    )
    assert _og(html, "description") == "Brass Crew · Place du Parlement"


@pytest.mark.asyncio
async def test_the_card_of_an_event_leaves_its_group_out(test_client, async_session):
    """A crawler reads the card without logging in: the group's name, which the
    public calendar leaves out too, stays out of it."""
    fanfare = await _band(async_session)
    group = EventGroup(fanfare_id=fanfare.id, name="Dupont wedding")
    async_session.add(group)
    await async_session.commit()
    event = await _parade(async_session, fanfare, group_id=group.id)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert "Dupont wedding" not in html
    assert _og(html, "title").startswith("Summer Parade · ")


@pytest.mark.asyncio
async def test_the_card_of_an_event_reads_in_french(test_client, async_session):
    """A crawler that asks for French gets the day in French."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}", "fr")

    assert _og(html, "title") == "Summer Parade · samedi 15 août 2099, 22:00"
    assert _og(html, "description") == "Brass Crew"


@pytest.mark.asyncio
async def test_the_card_of_an_all_day_event_has_no_time(test_client, async_session):
    """An all-day event keeps its date and shows no hour."""
    fanfare = await _band(async_session)
    event = await _parade(
        async_session,
        fanfare,
        all_day=True,
        start_date=datetime(2099, 8, 15, tzinfo=UTC),
    )

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert _og(html, "title") == "Summer Parade · Saturday, August 15, 2099"


@pytest.mark.asyncio
async def test_the_card_of_an_event_this_year_has_no_year(test_client, async_session):
    """The year shows only when it is not the current one."""
    fanfare = await _band(async_session)
    now = datetime.now(UTC).replace(hour=12)
    event = await _parade(async_session, fanfare, start_date=now)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert str(now.year) not in _og(html, "title")


@pytest.mark.asyncio
async def test_the_card_of_a_cancelled_event_says_so(test_client, async_session):
    """A cancelled event is not mistaken for one still on."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare, confirmation_status="CANCELLED")

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert _og(html, "title").startswith("Cancelled: Summer Parade")


@pytest.mark.asyncio
async def test_the_french_card_of_a_cancelled_event_says_so(test_client, async_session):
    """In French, a no-break space goes before the colon."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare, confirmation_status="CANCELLED")

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}", "fr")

    assert _og(html, "title").startswith("Annulé\u00a0: Summer Parade")


@pytest.mark.asyncio
async def test_the_card_of_an_event_edit_page_shows_the_event(
    test_client, async_session
):
    """A link to the edit page of an event shows the event too."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}/edit")

    assert _og(html, "title").startswith("Summer Parade")


@pytest.mark.asyncio
async def test_the_card_of_an_event_shows_the_band_logo(
    test_client, async_session, storage_dir
):
    """The band's logo is the picture of the card."""
    _store_logo(storage_dir, "logos/brass.png")
    fanfare = await _band(async_session, logo="logos/brass.png")
    event = await _parade(async_session, fanfare)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert _og(html, "image").endswith("logos/brass-card.jpg")
    assert _og(html, "image:alt") == "Brass Crew"


@pytest.mark.asyncio
async def test_the_card_of_a_piece_shows_its_composer_and_band(
    test_client, async_session
):
    """A piece reads as its title and composer, in its band's sheet music."""
    fanfare = await _band(async_session)
    piece = PieceFactory(
        fanfare_id=fanfare.id, title="Night Train", composer="Jimmy Forrest"
    )
    async_session.add(piece)
    await async_session.commit()

    html = await _card(test_client, f"fanfare/{fanfare.slug}/partitions/{piece.id}")

    assert _og(html, "title") == "Night Train, Jimmy Forrest"
    assert _og(html, "description") == "Sheet music of Brass Crew"


@pytest.mark.asyncio
async def test_the_card_of_a_piece_without_composer_shows_its_title(
    test_client, async_session
):
    """A piece with no composer reads as its title alone."""
    fanfare = await _band(async_session)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Night Train")
    async_session.add(piece)
    await async_session.commit()

    html = await _card(test_client, f"fanfare/all/partitions/{piece.id}", "fr")

    assert _og(html, "title") == "Night Train"
    assert _og(html, "description") == "Partition de Brass Crew"


async def _setlist(session: AsyncSession, fanfare, tunes: int):
    """A setlist "Carnival" of the band with some tunes."""
    setlist = Setlist(name="Carnival", fanfare_id=fanfare.id)
    session.add(setlist)
    await session.commit()
    for position in range(tunes):
        piece = PieceFactory(fanfare_id=fanfare.id)
        session.add(piece)
        await session.commit()
        session.add(
            SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=position)
        )

    await session.commit()
    return setlist


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("tunes", "language", "description"),
    [
        (2, "en", "Setlist of Brass Crew · 2 tunes"),
        (1, "en", "Setlist of Brass Crew · 1 tune"),
        (2, "fr", "Setlist de Brass Crew · 2 morceaux"),
        (1, "fr", "Setlist de Brass Crew · 1 morceau"),
    ],
)
async def test_the_card_of_a_setlist_counts_its_tunes(
    test_client, async_session, tunes, language, description
):
    """A setlist reads as its name, its band and how many tunes it has."""
    fanfare = await _band(async_session)
    setlist = await _setlist(async_session, fanfare, tunes)

    html = await _card(
        test_client,
        f"fanfare/{fanfare.slug}/partitions/setlists/{setlist.id}",
        language,
    )

    assert _og(html, "title") == "Carnival"
    assert _og(html, "description") == description


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("letter", "title"),
    [("e", "Summer Parade"), ("p", "Bella Ciao"), ("s", "Carnival")],
)
async def test_the_card_of_a_short_link_shows_what_it_leads_to(
    test_client, async_session, letter, title
):
    """A short link gets the card of its event, piece or setlist, at its own
    address."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Bella Ciao")
    setlist = Setlist(name="Carnival", fanfare_id=fanfare.id)
    async_session.add_all([piece, setlist])
    await async_session.commit()
    code = {"e": event, "p": piece, "s": setlist}[letter].share_code

    html = await _card(test_client, f"{letter}/{code}")

    assert _og(html, "title").startswith(title)
    assert _og(html, "url") == f"https://fanfaron.app/{letter}/{code}"


@pytest.mark.asyncio
async def test_the_code_of_an_event_is_no_short_link_to_a_piece(
    test_client, async_session
):
    """The letter tells where to look: the code of an event leads to no
    piece."""
    fanfare = await _band(async_session)
    event = await _parade(async_session, fanfare)

    html = await _card(test_client, f"p/{event.share_code}")

    assert _og(html, "title") == "Fanfaron.app"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "path",
    [
        "e/unknown0",
        "x/unknown0",
        "fanfare/brass/events/{missing}",
        "fanfare/brass/events/not-an-id",
        "fanfare/brass/partitions/new",
        "fanfare/brass/announcements/{missing}",
        "fanfare/brass/expenses/{missing}",
        "fanfare/brass/events",
        "profile/calendar/events/{missing}",
    ],
)
async def test_the_card_of_anything_else_shows_the_app(
    test_client, async_session, path
):
    """A link that leads to no event, piece or setlist gets the app's card."""
    html = await _card(test_client, path.format(missing=uuid7()))

    assert _og(html, "title") == "Fanfaron.app"


@pytest.mark.asyncio
async def test_the_card_of_a_piece_of_a_band_without_sheet_music_shows_the_app(
    test_client, async_session
):
    """A band that turned its sheet music off no longer shows its pieces."""
    fanfare = await _band(async_session, partitions_enabled=False)
    piece = PieceFactory(fanfare_id=fanfare.id, title="Night Train")
    async_session.add(piece)
    await async_session.commit()

    html = await _card(test_client, f"fanfare/{fanfare.slug}/partitions/{piece.id}")

    assert _og(html, "title") == "Fanfaron.app"


@pytest.mark.asyncio
async def test_the_card_of_an_event_of_a_band_being_deleted_shows_the_app(
    test_client, async_session
):
    """A band on its way out shows nothing of itself."""
    fanfare = await _band(async_session, deletion_requested_at=datetime.now(UTC))
    event = await _parade(async_session, fanfare)

    html = await _card(test_client, f"fanfare/{fanfare.slug}/events/{event.id}")

    assert _og(html, "title") == "Fanfaron.app"


async def _notice(session: AsyncSession, fanfare, **fields):
    """An announcement of the band, posted on March 10, 2099."""
    user = UserFactory()
    session.add(user)
    await session.commit()
    author = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    session.add(author)
    await session.commit()
    fields.setdefault("created_at", datetime(2099, 3, 10, 9, tzinfo=UTC))
    announcement = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=author.id,
        content="Call Anna on 06 12 34 56 78",
        **fields,
    )
    session.add(announcement)
    await session.commit()
    return announcement


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("language", "description"),
    [
        ("en", "Announcement of Brass Crew · March 10, 2099"),
        ("fr", "Annonce de Brass Crew · 10 mars 2099"),
    ],
)
async def test_the_card_of_an_announcement_shows_its_title_and_not_its_text(
    test_client, async_session, language, description
):
    """The text is written for the band, so only the title is shown."""
    fanfare = await _band(async_session)
    notice = await _notice(async_session, fanfare, title="Rehearsal moved")

    html = await _card(
        test_client, f"fanfare/{fanfare.slug}/announcements/{notice.id}", language
    )

    assert _og(html, "title") == "Rehearsal moved"
    assert _og(html, "description") == description
    assert "Anna" not in html


@pytest.mark.asyncio
async def test_the_card_of_an_announcement_without_title_shows_its_band(
    test_client, async_session
):
    """Without a title, the band takes its place."""
    fanfare = await _band(async_session)
    notice = await _notice(async_session, fanfare, title=None)

    html = await _card(test_client, f"a/{notice.share_code}")

    assert _og(html, "title") == "Announcement of Brass Crew"
    assert _og(html, "description") == "March 10, 2099"


@pytest.mark.asyncio
async def test_the_card_of_an_announcement_of_a_band_without_announcements_shows_the_app(
    test_client, async_session
):
    """A band that turned its announcements off shows nothing of them."""
    fanfare = await _band(async_session, announcements_enabled=False)
    notice = await _notice(async_session, fanfare, title="Rehearsal moved")

    html = await _card(test_client, f"a/{notice.share_code}")

    assert _og(html, "title") == "Fanfaron.app"
