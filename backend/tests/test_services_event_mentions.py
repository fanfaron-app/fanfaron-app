from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from fanfaron.i18n import Verbatim
from fanfaron.services.event_mentions import EventMention, event_mention
from tests.factories import EventFactory

PARIS = ZoneInfo("Europe/Paris")


def _concert(start: datetime) -> EventMention:
    """A timed event called Concert."""
    return EventMention(label=Verbatim("Concert"), start=start, all_day=False)


def test_render_leaves_out_the_current_year():
    """An event this year needs no year."""
    mention = _concert(datetime(2030, 11, 22, 19, tzinfo=UTC))
    now = datetime(2030, 3, 1, tzinfo=UTC)
    assert mention.render("fr", PARIS, now) == "Concert du vendredi 22 novembre"
    assert mention.render("en", PARIS, now) == "Concert on Friday, November 22"


def test_render_adds_another_year():
    """An event in another year says which one."""
    mention = _concert(datetime(2031, 1, 3, 19, tzinfo=UTC))
    now = datetime(2030, 12, 20, tzinfo=UTC)
    assert mention.render("fr", PARIS, now) == "Concert du vendredi 3 janvier 2031"


def test_render_reads_the_clock_by_default():
    """Without a given time, the current year is today's."""
    mention = _concert(datetime(2099, 6, 1, 12, tzinfo=UTC))
    assert mention.render("en", PARIS) == "Concert on Monday, June 1, 2099"


def test_an_all_day_event_keeps_its_date_in_every_time_zone():
    """An all-day event is a date, not an instant: no time zone moves it."""
    mention = EventMention(
        label=Verbatim("Festival"),
        start=datetime(2030, 6, 1, tzinfo=UTC),
        all_day=True,
    )
    assert mention.day(ZoneInfo("America/New_York")) == date(2030, 6, 1)
    assert mention.day(ZoneInfo("Asia/Tokyo")) == date(2030, 6, 1)


def test_event_mention_reads_the_event():
    """A mention copies the labels, the start and the all-day flag."""
    event = EventFactory(
        name="Concert", start_date=datetime(2030, 6, 1, 18, tzinfo=UTC), all_day=True
    )
    mention = event_mention(event)
    assert mention == EventMention(
        label=Verbatim("Concert"),
        start=datetime(2030, 6, 1, 18, tzinfo=UTC),
        all_day=True,
    )
