from icalendar import Calendar
from icalendar import Event as IcsEvent
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.i18n import DEFAULT_LOCALE, Msg
from fanfaron.models import (
    Attendance,
    AttendanceStatus,
    ConfirmationStatus,
    Event,
    EventType,
    Fanfare,
    Musician,
    User,
)
from fanfaron.models.event_type import event_label, event_type_label, grouped_label
from fanfaron.services.event_dates import ONE_DAY
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.roster import band_access_clauses

_CONFIRMATION_TO_ICS_STATUS = {
    "CONFIRMED": "CONFIRMED",
    "PENDING": "TENTATIVE",
    "CANCELLED": "CANCELLED",
}

# The names of the feeds, as a calendar app lists them.
MY_EVENTS = Msg("My events")
MY_CONFIRMED_EVENTS = Msg("My events (confirmed)")
BAND_CONFIRMED_EVENTS = Msg("{band} (confirmed)")


# The token is the only thing in the URL: it names the feed and authorises it at
# once, so nothing has to be cross-checked against it and no row id leaks into
# the access logs alongside it.
def build_user_calendar_url(token: str) -> str:
    """Build the absolute URL for a user's personal calendar feed."""
    return f"{settings.app_url}/api/calendar/user/{token}.ics"


def build_user_confirmed_calendar_url(token: str) -> str:
    """Build the absolute URL for the confirmed-only personal calendar feed."""
    return f"{settings.app_url}/api/calendar/user/{token}/confirmed.ics"


def build_fanfare_calendar_url(token: str) -> str:
    """Build the absolute URL for a member's view of their band's calendar."""
    return f"{settings.app_url}/api/calendar/fanfare/{token}.ics"


def build_fanfare_confirmed_calendar_url(token: str) -> str:
    """Build the absolute URL for the confirmed-only band calendar."""
    return f"{settings.app_url}/api/calendar/fanfare/{token}/confirmed.ics"


def build_public_calendar_url(token: str) -> str:
    """Build the absolute URL for a band's public calendar."""
    return f"{settings.app_url}/api/calendar/public/{token}.ics"


def _build_ics_event(
    event: Event, locale: str, public_band: str | None = None
) -> IcsEvent:
    """Build an iCalendar VEVENT from a database Event, in this language.

    One for a band's public calendar, given the band's name, says no more than
    the name, the dates and the place: even the type would tell a website
    reader that a party was a paid contract. An event with no name takes the
    band's for the same reason.
    """
    ics_event = IcsEvent()
    ics_event.add("uid", f"{event.id}@fanfare")
    if event.all_day:
        # A DATE value, with an end the day after the last day (RFC 5545
        # §3.6.1). The app shows that last day, so the end moves by one here.
        last_day = event.end_date or event.start_date
        ics_event.add("dtstart", event.start_date.date())
        ics_event.add("dtend", last_day.date() + ONE_DAY)
    else:
        ics_event.add("dtstart", event.start_date)
        # An end must be after the start (RFC 5545 §3.8.2.2).
        if event.end_date and event.end_date > event.start_date:
            ics_event.add("dtend", event.end_date)

    named = bool(event.name and event.name.strip())
    if public_band is None:
        # After its group: "Dunkirk carnival · Parade", as a calendar lists it
        # among other events. Then the type: "Contract". The public calendar
        # says neither.
        ics_event.add("summary", grouped_label(event, locale))
        if event.event_type:
            ics_event.add(
                "description", event_type_label(EventType(event.event_type), locale)
            )
    elif named:
        ics_event.add("summary", event_label(event, locale))
    else:
        ics_event.add("summary", public_band)

    if event.location:
        ics_event.add("location", event.location)

    if event.gps_lat is not None and event.gps_lon is not None:
        ics_event.add("geo", (event.gps_lat, event.gps_lon))

    ics_status = _CONFIRMATION_TO_ICS_STATUS.get(event.confirmation_status)
    if ics_status:
        ics_event.add("status", ics_status)

    return ics_event


def _make_calendar(name: str) -> Calendar:
    """Create a base VCALENDAR with common properties."""
    cal = Calendar()
    cal.add("prodid", "-//Fanfare//Calendar//EN")
    cal.add("version", "2.0")
    cal.add("x-wr-calname", name)
    return cal


def build_single_event_calendar(event: Event, locale: str) -> Calendar:
    """Build an ICS calendar containing a single event, in this language."""
    cal = _make_calendar(grouped_label(event, locale))
    cal.add_component(_build_ics_event(event, locale))
    return cal


async def build_user_calendar(
    session: AsyncSession, user: User, confirmed_only: bool = False
) -> Calendar:
    """Build an ICS calendar with events where the user is present, or only the
    confirmed ones among them, in the user's language.

    Bands on their way out drop off the feed: their pages already refuse to
    open, and a subscription is the one place their dates would keep arriving.
    A demo band's made-up dates stay out of it too, and so do the dates of a
    band that turned its events off.
    """
    musician_result = await session.execute(
        select(Musician)
        .join(Fanfare, col(Fanfare.id) == col(Musician.fanfare_id))
        .where(
            Musician.user_id == user.id,
            col(Fanfare.deletion_requested_at).is_(None),
            col(Fanfare.demo_owner_id).is_(None),
            col(Fanfare.events_enabled).is_(True),
            *band_access_clauses(),
        )
    )
    musicians = musician_result.scalars().all()

    locale = recipient_locale(user)
    title = MY_CONFIRMED_EVENTS if confirmed_only else MY_EVENTS
    cal = _make_calendar(title.render(locale))

    if not musicians:
        return cal

    query = (
        select(Event)
        .join(Attendance, col(Attendance.event_id) == col(Event.id))
        .options(selectinload(Event.group))
        .where(
            col(Attendance.musician_id).in_([m.id for m in musicians]),
            Attendance.status == AttendanceStatus.PRESENT,
        )
    )
    if confirmed_only:
        query = query.where(Event.confirmation_status == ConfirmationStatus.CONFIRMED)

    for event in (await session.execute(query)).scalars().all():
        cal.add_component(_build_ics_event(event, locale))

    return cal


async def build_fanfare_calendar(
    session: AsyncSession,
    fanfare: Fanfare,
    locale: str,
    confirmed_only: bool = False,
    *,
    events: bool = True,
) -> Calendar:
    """Build an ICS calendar with events for a fanfare, in this language. With
    `events` false, the calendar is empty: the band feed while the band has
    its events off, so that the subscription keeps working."""
    cal = _make_calendar(
        BAND_CONFIRMED_EVENTS.render(locale, band=fanfare.name)
        if confirmed_only
        else fanfare.name
    )
    if not events:
        return cal

    query = (
        select(Event)
        .where(Event.fanfare_id == fanfare.id)
        .options(selectinload(Event.group))
    )
    if confirmed_only:
        query = query.where(Event.confirmation_status == ConfirmationStatus.CONFIRMED)

    for event in (await session.execute(query)).scalars().all():
        cal.add_component(_build_ics_event(event, locale))

    return cal


async def build_public_calendar(session: AsyncSession, fanfare: Fanfare) -> Calendar:
    """Build the band's public calendar: its confirmed public events, with
    their name, dates and place only. Empty while the band has its events off,
    so that the websites showing it keep working."""
    cal = _make_calendar(fanfare.name)
    if not fanfare.events_enabled:
        return cal
    query = select(Event).where(
        Event.fanfare_id == fanfare.id,
        col(Event.is_public).is_(True),
        Event.confirmation_status == ConfirmationStatus.CONFIRMED,
    )
    for event in (await session.execute(query)).scalars().all():
        # No language to pick: a public event shows its own name, or the band's.
        cal.add_component(
            _build_ics_event(event, DEFAULT_LOCALE, public_band=fanfare.name)
        )

    return cal
