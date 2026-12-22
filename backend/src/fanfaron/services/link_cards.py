"""What the card of a link to an event, a piece, a setlist or an announcement
says.

A messaging app reads a link without signing in, so the card says only what
whoever holds the link may know: what it leads to, and the band. The place of
an event is shown; its notes and the answers of the musicians are not. Of an
announcement, only the title is shown: its text is written for the band.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.formatting import day_text, moment_text
from fanfaron.i18n import Msg, Plural
from fanfaron.models import Announcement, Event, Fanfare, Piece, SetlistItem
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.share_links import (
    SHARE_LETTERS,
    ShareKind,
    Target,
    find_by_code,
    find_target,
)

# A card has no reader to ask for a time zone.
CARD_TIME_ZONE = ZoneInfo(settings.default_user_timezone)

_CANCELLED = Msg("Cancelled: {title}")
_SHEET_MUSIC = Msg("Sheet music of {band}")
_SETLIST = Msg("Setlist of {band}")
_TUNES = Plural("{count} tune", "{count} tunes")
_ANNOUNCEMENT = Msg("Announcement of {band}")


@dataclass(frozen=True)
class ItemCard:
    """The title and text of a card, and the band it belongs to."""

    title: str
    description: str
    fanfare: Fanfare


def item_in_path(path: str) -> tuple[ShareKind, UUID] | None:
    """The event, piece, setlist or announcement a page of the app shows, if
    any. Its edit page counts too."""
    parts = path.strip("/").split("/")
    if len(parts) < 4 or parts[0] != "fanfare":
        return None

    section = parts[2:]
    if section[0] == "events":
        kind: ShareKind = "event"
        raw = section[1]
    elif section[0] == "partitions" and section[1] == "setlists" and len(section) > 2:
        kind = "setlist"
        raw = section[2]
    elif section[0] == "partitions":
        kind = "piece"
        raw = section[1]
    elif section[0] == "announcements":
        kind = "announcement"
        raw = section[1]
    else:
        return None

    try:
        return kind, UUID(raw)
    except ValueError:
        return None


def _event_card(event: Event, fanfare: Fanfare, locale: str) -> ItemCard:
    """An event: its label, day and time, then its band and place."""
    # A crawler reads the card without logging in: the group stays out, as on
    # the public calendar.
    mention = event_mention(event, grouped=False)
    if event.all_day:
        when = mention.day_label(locale, CARD_TIME_ZONE)
    else:
        when = moment_text(
            event.start_date.astimezone(CARD_TIME_ZONE),
            locale,
            year=mention.shows_year(CARD_TIME_ZONE),
        )

    title = f"{mention.label.render(locale)} · {when}"
    if event.confirmation_status == "CANCELLED":
        title = _CANCELLED.render(locale, title=title)

    description = " · ".join(filter(None, [fanfare.name, event.location]))
    return ItemCard(title=title, description=description, fanfare=fanfare)


def _piece_card(piece: Piece, fanfare: Fanfare, locale: str) -> ItemCard:
    """A piece: its title and composer, then its band."""
    title = ", ".join(filter(None, [piece.title, piece.composer]))
    description = _SHEET_MUSIC.render(locale, band=fanfare.name)
    return ItemCard(title=title, description=description, fanfare=fanfare)


def _announcement_card(
    announcement: Announcement, fanfare: Fanfare, locale: str
) -> ItemCard:
    """An announcement: its title, then its band and the day it was posted.
    Without a title, the band comes first."""
    band = _ANNOUNCEMENT.render(locale, band=fanfare.name)
    day = announcement.created_at.astimezone(CARD_TIME_ZONE).date()
    this_year = datetime.now(UTC).astimezone(CARD_TIME_ZONE).year
    when = day_text(day, locale, weekday=False, year=day.year != this_year)
    if not announcement.title:
        return ItemCard(title=band, description=when, fanfare=fanfare)

    return ItemCard(
        title=announcement.title, description=f"{band} · {when}", fanfare=fanfare
    )


async def _setlist_card(
    session: AsyncSession, name: str, setlist_id: UUID, fanfare: Fanfare, locale: str
) -> ItemCard:
    """A setlist: its name, then its band and how many tunes it has."""
    count = (
        await session.execute(
            select(func.count())
            .select_from(SetlistItem)
            .where(SetlistItem.setlist_id == setlist_id)
        )
    ).scalar_one()
    tunes = _TUNES.render(locale, count=count)
    band = _SETLIST.render(locale, band=fanfare.name)
    return ItemCard(title=name, description=f"{band} · {tunes}", fanfare=fanfare)


async def _found(session: AsyncSession, path: str) -> tuple[Target, Fanfare] | None:
    """The event, piece, setlist or announcement a link leads to, by its page
    or its short link, and its band."""
    parts = path.strip("/").split("/")
    if len(parts) == 2 and parts[0] in SHARE_LETTERS:
        return await find_by_code(session, SHARE_LETTERS[parts[0]], parts[1])

    item = item_in_path(path)
    return item and await find_target(session, *item)


async def item_card(session: AsyncSession, path: str, locale: str) -> ItemCard | None:
    """The card of a link to an event, a piece, a setlist or an announcement,
    while it leads somewhere."""
    found = await _found(session, path)
    if found is None:
        return None

    target, fanfare = found
    if isinstance(target, Event):
        return _event_card(target, fanfare, locale)

    if isinstance(target, Piece):
        return _piece_card(target, fanfare, locale)

    if isinstance(target, Announcement):
        return _announcement_card(target, fanfare, locale)

    return await _setlist_card(session, target.name, target.id, fanfare, locale)
