import pytest

from fanfaron.models.base import EventType
from fanfaron.models.event_type import event_label, event_title, public_by_default
from tests.factories import EventFactory


def test_event_label_uses_name_when_present():
    """A named event keeps its name regardless of type."""
    event = EventFactory(name="Summer Gig", event_type=EventType.FESTIVAL)
    assert event_label(event, "en") == "Summer Gig"


def test_event_label_falls_back_to_type_when_no_name():
    """Without a name, the localized event-type label stands in."""
    event = EventFactory(name=None, event_type=EventType.REHEARSAL)
    assert event_label(event, "en") == "Rehearsal"
    assert event_label(event, "fr") == "Répétition"


def test_event_label_falls_back_to_generic_when_no_name_or_type():
    """Without a name or type, a generic localized label stands in."""
    event = EventFactory(name=None, event_type=None)
    assert event_label(event, "en") == "Untitled event"
    assert event_label(event, "fr") == "Événement sans titre"


def test_event_title_is_read_in_each_language():
    """A notification writes the title in each reader's own language; a name
    reads the same in all of them."""
    unnamed = EventFactory(name=None, event_type=EventType.REHEARSAL)
    assert event_title(unnamed).render("de") == "Probe"
    named = EventFactory(name="Summer Gig", event_type=EventType.FESTIVAL)
    assert event_title(named).render("de") == "Summer Gig"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (EventType.BUSKING, True),
        ("FESTIVAL", True),
        (EventType.CONTRACT, True),
        (EventType.REHEARSAL, False),
        ("RESIDENCY", False),
        (None, False),
    ],
)
def test_the_events_an_audience_comes_to_start_public(
    value: EventType | str | None, expected: bool
):
    """Busking, festivals and contracts start on the public calendar."""
    assert public_by_default(value) is expected
