from dataclasses import dataclass
from typing import TYPE_CHECKING

from fanfaron.i18n import Localized, Msg, Verbatim
from fanfaron.models.base import EventType
from fanfaron.models.labels import loaded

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


def title_of(name: str | None, event_type: str | None) -> Localized:
    """What an event with this name and type is called: its name, else its
    type, else a generic label."""
    if name and name.strip():
        return Verbatim(name)

    if event_type:
        return EVENT_TYPE_LABELS[EventType(event_type)]

    return EVENT_UNTITLED_LABEL


def event_title(event: "Event") -> Localized:
    """What an event is called: its name, else its type, else a generic label."""
    return title_of(event.name, event.event_type)


def event_label(event: "Event", locale: str) -> str:
    """What an event is called, in this language."""
    return event_title(event).render(locale)


@dataclass(frozen=True)
class _InGroup:
    """An event's label after its group's name: "Dunkirk carnival · Concert".
    The dot reads the same in every language."""

    group: str
    label: Localized

    def render(self, locale: str) -> str:
        """The group's name, then the event's label in this language."""
        return f"{self.group} · {self.label.render(locale)}"


def grouped_title(event: "Event") -> Localized:
    """What an event is called where it shows alone, out of its group: after
    its group's name, when it has a group. The group must be loaded."""
    group = loaded(event, "group")
    return in_group(group.name if group else None, event_title(event))


def in_group(group: str | None, label: Localized) -> Localized:
    """An event's label after the name of its group, when it has one."""
    return label if group is None else _InGroup(group, label)


def grouped_label(event: "Event", locale: str) -> str:
    """What an event is called out of its group, in this language."""
    return grouped_title(event).render(locale)
