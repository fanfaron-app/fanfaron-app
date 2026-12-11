from typing import TYPE_CHECKING

from fanfaron.i18n import Localized, Msg, Verbatim
from fanfaron.models.base import EventType

if TYPE_CHECKING:
    from fanfaron.models.event import Event

# Fallback label for an event that has neither a name nor a type.
EVENT_UNTITLED_LABEL = Msg("Untitled event")

# Localized display labels for the fixed set of event types. The frontend has its
# own paraglide copies; these serve server-generated content (iCal export, admin).
EVENT_TYPE_LABELS: dict[EventType, Msg] = {
    EventType.CONTRACT: Msg("Contract"),
    EventType.BUSKING: Msg("Busking"),
    EventType.VOLUNTEER: Msg("Volunteer"),
    EventType.REHEARSAL: Msg("Rehearsal"),
    EventType.RESIDENCY: Msg("Residency"),
    EventType.FESTIVAL: Msg("Festival"),
    EventType.INTER_FANFARE: Msg("Inter-band"),
}


# The types an audience comes to: a new event of one of them starts on the
# band's public calendar. A contract that is a private party is made private by
# hand.
PUBLIC_BY_DEFAULT = frozenset(
    {EventType.BUSKING, EventType.FESTIVAL, EventType.CONTRACT}
)


def public_by_default(value: EventType | str | None) -> bool:
    """Whether a new event of this type starts on the public calendar."""
    return value is not None and EventType(value) in PUBLIC_BY_DEFAULT


def event_type_label(value: EventType, locale: str) -> str:
    """Localized display label for an event type."""
    return EVENT_TYPE_LABELS[value].render(locale)


def event_title(event: "Event") -> Localized:
    """What an event is called: its name, else its type, else a generic label."""
    if event.name and event.name.strip():
        return Verbatim(event.name)
    if event.event_type:
        return EVENT_TYPE_LABELS[EventType(event.event_type)]
    return EVENT_UNTITLED_LABEL


def event_label(event: "Event", locale: str) -> str:
    """What an event is called, in this language."""
    return event_title(event).render(locale)
