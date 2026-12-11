from datetime import UTC, datetime, timedelta, timezone

from fanfaron.models.types import TZDateTime


def test_bind_none_returns_none():
    """Binding None stays None (nullable columns)."""
    assert TZDateTime().process_bind_param(None, None) is None


def test_bind_naive_assumed_utc():
    """A naive value is interpreted as UTC and stored naive."""
    stored = TZDateTime().process_bind_param(datetime(2027, 8, 15, 20, 0), None)
    assert stored == datetime(2027, 8, 15, 20, 0)
    assert stored.tzinfo is None


def test_bind_aware_converted_to_utc():
    """An offset-aware value is converted to UTC before being stored naive."""
    aware = datetime(2027, 8, 15, 22, 0, tzinfo=timezone(timedelta(hours=2)))
    stored = TZDateTime().process_bind_param(aware, None)
    assert stored == datetime(2027, 8, 15, 20, 0)
    assert stored.tzinfo is None


def test_result_none_returns_none():
    """Reading NULL stays None."""
    assert TZDateTime().process_result_value(None, None) is None


def test_result_attaches_utc():
    """Loaded values are re-tagged as UTC-aware."""
    loaded = TZDateTime().process_result_value(datetime(2027, 8, 15, 20, 0), None)
    assert loaded == datetime(2027, 8, 15, 20, 0, tzinfo=UTC)
    assert loaded.tzinfo is UTC
