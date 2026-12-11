from fanfaron.models import feature_available, feature_flags
from tests.factories import FanfareFactory


def test_feature_available_direct_sections():
    """Announcements, events, partitions and expenses map to their own toggle."""
    fanfare = FanfareFactory(announcements_enabled=False, expenses_enabled=False)
    assert feature_available(fanfare, "announcements") is False
    assert feature_available(fanfare, "events") is True
    assert feature_available(fanfare, "partitions") is True
    assert feature_available(fanfare, "expenses") is False


def test_feature_available_expenses_independent_of_events():
    """Expenses is a first-level toggle: it does not depend on events."""
    fanfare = FanfareFactory(expenses_enabled=True, events_enabled=False)
    assert feature_available(fanfare, "expenses") is True


def test_feature_available_setlists_requires_partitions():
    """Setlists need partitions on, whatever their own toggle."""
    assert (
        feature_available(
            FanfareFactory(setlists_enabled=True, partitions_enabled=False), "setlists"
        )
        is False
    )
    assert (
        feature_available(
            FanfareFactory(setlists_enabled=False, partitions_enabled=True), "setlists"
        )
        is False
    )
    assert (
        feature_available(
            FanfareFactory(setlists_enabled=True, partitions_enabled=True), "setlists"
        )
        is True
    )


def test_feature_available_playability_requires_events():
    """Playability needs events on, whatever its own toggle."""
    assert (
        feature_available(
            FanfareFactory(playability_enabled=True, events_enabled=False),
            "playability",
        )
        is False
    )
    assert (
        feature_available(
            FanfareFactory(playability_enabled=False, events_enabled=True),
            "playability",
        )
        is False
    )
    assert (
        feature_available(
            FanfareFactory(playability_enabled=True, events_enabled=True), "playability"
        )
        is True
    )


def test_feature_available_unknown_section_defaults_on():
    """The always-on activity feed has no toggle and stays available."""
    assert feature_available(FanfareFactory(), "activity") is True


def test_feature_flags_serializes_raw_toggles():
    """feature_flags returns the raw stored booleans for the settings UI."""
    flags = feature_flags(FanfareFactory(expenses_enabled=False))
    assert flags == {
        "announcements_enabled": True,
        "events_enabled": True,
        "partitions_enabled": True,
        "setlists_enabled": True,
        "expenses_enabled": False,
        "playability_enabled": True,
    }
