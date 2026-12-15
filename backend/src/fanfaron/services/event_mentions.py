"""How a text sent outside the app refers to an event: its label and its day.

Several events share a label ("Rehearsal"). A notification that only gave the
label would not say which event it is about. The day is written in the
reader's language and time zone, which can differ from one recipient to the
next.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import TypedDict
from zoneinfo import ZoneInfo

from fanfaron.formatting import day_text
from fanfaron.i18n import Localized, Msg
from fanfaron.models.event import Event
from fanfaron.models.event_type import event_title, grouped_title, in_group, title_of
from fanfaron.models.labels import loaded

# TRANSLATORS: {label} is an event's name or type, such as "Rehearsal",
# after the name of its group when it has one, such as "Dunkirk carnival ·
# Rehearsal". {day} is the day it starts, such as "Saturday, June 1".
_ON_DAY = Msg("{label} on {day}")


@dataclass(frozen=True)
class EventMention:
    """What a text needs to refer to an event. A copy, so the text can still be
    written once the event is deleted."""

    label: Localized
    start: datetime
    all_day: bool

    def day(self, tz: ZoneInfo) -> date:
        """The day the event starts on for a reader in `tz`. An all-day event
        keeps its date wherever it is read."""
        return self.start.date() if self.all_day else self.start.astimezone(tz).date()

    def shows_year(self, tz: ZoneInfo, now: datetime | None = None) -> bool:
        """Whether a text gives the year: only when it is not the current one."""
        this_year = (now or datetime.now(UTC)).astimezone(tz).year
        return self.day(tz).year != this_year

    def day_label(self, locale: str, tz: ZoneInfo, now: datetime | None = None) -> str:
        """The day the event starts on, such as "Saturday, November 22"."""
        return day_text(
            self.day(tz), locale, weekday=True, year=self.shows_year(tz, now)
        )

    def render(self, locale: str, tz: ZoneInfo, now: datetime | None = None) -> str:
        """The event's label and its day, such as "Concert on Saturday,
        November 22". The year shows when it is not the current one."""
        return _ON_DAY.render(
            locale, label=self.label, day=self.day_label(locale, tz, now)
        )


def event_mention(event: Event, *, grouped: bool = True) -> EventMention:
    """What texts need to refer to this event: its label and its day. The
    label comes after its group's name when `grouped` and the group is loaded."""
    return EventMention(
        label=grouped_title(event) if grouped else event_title(event),
        start=event.start_date,
        all_day=event.all_day,
    )


class MentionArgs(TypedDict):
    """An event mention as plain values, for a task that runs once the event
    may be gone."""

    name: str | None
    event_type: str | None
    group: str | None
    start: str
    all_day: bool


def mention_args(event: Event) -> MentionArgs:
    """What a task needs to refer to this event, after its group's name when
    the group is loaded."""
    group = loaded(event, "group")
    return MentionArgs(
        name=event.name,
        event_type=event.event_type,
        group=group.name if group else None,
        start=event.start_date.isoformat(),
        all_day=event.all_day,
    )


def mention_from_args(args: MentionArgs) -> EventMention:
    """The mention a task was given, written in each reader's language."""
    return EventMention(
        label=in_group(args["group"], title_of(args["name"], args["event_type"])),
        start=datetime.fromisoformat(args["start"]),
        all_day=args["all_day"],
    )
