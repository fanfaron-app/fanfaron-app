"""The backoffice's adoption page: how the app spread and how it is used.

Weeks run from Monday to Sunday in Paris time, where the bands are. Only the
weeks gone by are drawn: the week under way would always look like a drop.
Demo bands and their made-up musicians are left out, as on the home.
"""

import statistics
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID

from sqladmin.i18n import gettext, ngettext
from sqlalchemy import select as sa_select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, func, select

from fanfaron.admin_format import day, month
from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ActivityType,
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    AttendanceStatus,
    ClientVersion,
    DailyUsage,
    Event,
    Expense,
    Fanfare,
    Musician,
    Piece,
    PushSubscription,
    Setlist,
    User,
)
from fanfaron.models.fanfare import feature_available
from fanfaron.services.backoffice import (
    active_accounts,
    live_bands,
    real_band,
    real_user,
    used_the_app,
)
from fanfaron.team_time import PARIS

PERIODS = {"3m": 13, "6m": 26, "12m": 52, "all": None}
"""The periods offered, in weeks; all of them for `all`."""
DEFAULT_PERIOD = "6m"
MONTH = timedelta(days=30)
READ_WITHIN = timedelta(days=7)
"""How soon an announcement must be read to count as read."""

# The drawing area of a chart, in the units of its viewBox: the maximum's
# label above, the months below.
WIDTH = 320
TOP = 12
HEIGHT = 96
MAX_TICKS = 8
TICK_GAP = 48
"""The room a month with its year takes under a chart."""


@dataclass(frozen=True)
class Hit:
    """The part of a line chart that tells one week's value on hover."""

    x: float
    width: float
    label: str


@dataclass(frozen=True)
class Bar:
    """One week of a bar chart."""

    x: float
    y: float
    width: float
    height: float
    label: str


@dataclass(frozen=True)
class Tick:
    """A month named under a chart."""

    x: float
    label: str


@dataclass(frozen=True)
class Week:
    """One week of a series, for the table under its chart."""

    label: str
    value: int | None


@dataclass(frozen=True)
class Chart:
    """A weekly series, drawn as a line or as bars."""

    title: str
    count: Callable[[int], str]
    """A value in words, such as “3 accounts”."""
    headline: int | None
    """The number shown big: the total now, or last week's."""
    note: str
    top: int
    """The value at the top of the chart."""
    weeks: list[Week]
    ticks: list[Tick]
    points: str = ""
    hits: tuple[Hit, ...] = ()
    bars: tuple[Bar, ...] = ()

    @property
    def empty(self) -> bool:
        """Whether no week has a value."""
        return all(week.value is None for week in self.weeks)

    @property
    def dot(self) -> tuple[str, str] | None:
        """Where a line of a single week sits: a line needs two points to show."""
        if " " in self.points or not self.points:
            return None
        x, y = self.points.split(",")
        return x, y

    @property
    def aria(self) -> str:
        """The chart in one sentence, for screen readers."""
        values = [week.value for week in self.weeks if week.value is not None]
        if not values:
            return gettext("%(title)s: no week counted yet") % {"title": self.title}
        return gettext(
            "%(title)s, week by week from %(week)s: from %(first)d to %(last)s,"
            " at most %(most)d"
        ) % {
            "title": self.title,
            "week": self.weeks[0].label,
            "first": values[0],
            "last": self.count(values[-1]),
            "most": max(values),
        }


@dataclass(frozen=True)
class SectionUse:
    """How many bands have a section on, and use it."""

    name: str
    on: int
    used: int | None
    """None for a section with nothing to count, as playability."""
    how: str


@dataclass(frozen=True)
class Share:
    """A part of a whole, as a count."""

    name: str
    count: int


@dataclass(frozen=True)
class Engagement:
    """How deep the bands use the app."""

    band_size: float | None
    smallest_band: int | None
    largest_band: int | None
    answer_rate: float | None
    """The share of musicians who answered, for the events held in 30 days."""
    read_rate: float | None
    """The share of members who read an announcement within 7 days."""
    push_rate: float | None
    """The share of active accounts with a device subscribed to notifications."""


@dataclass(frozen=True)
class AdoptionPage:
    """Everything the adoption page shows."""

    growth: list[Chart]
    activity: list[Chart]
    bands: int
    sections: list[SectionUse]
    engagement: Engagement
    active_30d: int
    accounts: int
    platforms: list[Share]
    logins: list[Share]


def _paris_midnight(day: date) -> datetime:
    """The start of a day in Paris, in UTC."""
    return datetime.combine(day, time(), PARIS).astimezone(UTC)


def week_starts(now: datetime, first: datetime | None, period: str) -> list[date]:
    """The Mondays of the weeks gone by in the period, oldest first.

    For `all`, the weeks since `first`, the earliest thing counted.
    """
    today = now.astimezone(PARIS).date()
    this_week = today - timedelta(days=today.weekday())
    count = PERIODS.get(period, PERIODS[DEFAULT_PERIOD])
    if count is None:
        start = (first or now).astimezone(PARIS).date()
        count = max(1, (this_week - start).days // 7 + 1)
    return [this_week - timedelta(weeks=count - i) for i in range(count)]


def _nice_top(value: int) -> int:
    """A round value at or above the largest, for the top of a chart."""
    if value <= 1:
        return 1
    magnitude = int(10 ** (len(str(value)) - 1))
    return next(step * magnitude for step in (1, 2, 5, 10) if value <= step * magnitude)


def _week_label(monday: date) -> str:
    """A week as the day it starts."""
    return day(monday)


def _week_value(label: str, value: str) -> str:
    """The text shown when hovering over a week of a chart."""
    return gettext("Week of %(week)s: %(value)s") % {"week": label, "value": value}


def _ticks(mondays: list[date]) -> list[Tick]:
    """The months under a chart: one where each starts, a few at most.

    The first names its year, as does each January. A month the chart starts
    in gives way to the next when the two would overlap.
    """
    slot = WIDTH / len(mondays)
    starts = [
        (i, monday)
        for i, monday in enumerate(mondays)
        if i == 0 or monday.month != mondays[i - 1].month
    ]
    if len(starts) > 1 and (starts[1][0] - starts[0][0]) * slot < TICK_GAP:
        starts = starts[1:]
    step = -(-len(starts) // MAX_TICKS)
    return [
        Tick(
            x=round(i * slot, 1),
            label=month(monday, with_year=n == 0 or monday.month == 1),
        )
        for n, (i, monday) in enumerate(starts[::step])
    ]


def _y(value: int, top: int) -> float:
    """Where a value sits on a chart."""
    return round(TOP + HEIGHT - value / top * HEIGHT, 1)


def line_chart(
    title: str,
    count: Callable[[int], str],
    mondays: list[date],
    values: list[int],
    *,
    headline: int,
    note: str,
) -> Chart:
    """A total week after week, as a line."""
    top = _nice_top(max(values, default=0))
    slot = WIDTH / len(mondays)
    step = WIDTH / max(len(mondays) - 1, 1)
    labels = [_week_label(monday) for monday in mondays]
    return Chart(
        title=title,
        count=count,
        headline=headline,
        note=note,
        top=top,
        weeks=[Week(label, value) for label, value in zip(labels, values, strict=True)],
        ticks=_ticks(mondays),
        points=" ".join(
            f"{round(i * step, 1)},{_y(value, top)}" for i, value in enumerate(values)
        ),
        hits=tuple(
            Hit(
                x=round(i * slot, 1),
                width=round(slot, 1),
                label=_week_value(label, count(value)),
            )
            for i, (label, value) in enumerate(zip(labels, values, strict=True))
        ),
    )


def bar_chart(
    title: str,
    count: Callable[[int], str],
    mondays: list[date],
    values: Sequence[int | None],
    *,
    note: str,
) -> Chart:
    """A count for each week, as bars. A week without a count has no bar."""
    counted = [value for value in values if value is not None]
    top = _nice_top(max(counted, default=0))
    slot = WIDTH / len(mondays)
    labels = [_week_label(monday) for monday in mondays]
    bars = []
    for i, (label, value) in enumerate(zip(labels, values, strict=True)):
        if value is None:
            continue
        height = round(value / top * HEIGHT, 1)
        bars.append(
            Bar(
                x=round(i * slot + 1, 1),
                y=round(TOP + HEIGHT - height, 1),
                width=round(max(slot - 2, 1), 1),
                height=height,
                label=_week_value(label, count(value)),
            )
        )
    return Chart(
        title=title,
        count=count,
        headline=values[-1],
        note=note,
        top=top,
        weeks=[Week(label, value) for label, value in zip(labels, values, strict=True)],
        ticks=_ticks(mondays),
        bars=tuple(bars),
    )


def _totals(moments: Sequence[datetime], ends: list[datetime]) -> list[int]:
    """How many moments came before each end."""
    ordered = sorted(moments)
    return [bisect_left(ordered, end) for end in ends]


def _week_of(moment: datetime, bounds: list[datetime]) -> int | None:
    """The week a moment falls in, by its index, or None outside them all.

    `bounds` holds each week's start, then the end of the last.
    """
    week = bisect_right(bounds, moment) - 1
    return week if 0 <= week < len(bounds) - 1 else None


def _bounds(mondays: list[date]) -> list[datetime]:
    """Each week's start, then the end of the last."""
    return [
        _paris_midnight(day) for day in [*mondays, mondays[-1] + timedelta(weeks=1)]
    ]


def _per_week(moments: Sequence[datetime], mondays: list[date]) -> list[int]:
    """How many moments fall in each week."""
    bounds = _bounds(mondays)
    counts = Counter(_week_of(moment, bounds) for moment in moments)
    return [counts[i] for i in range(len(mondays))]


async def _account_dates(session: AsyncSession) -> list[datetime]:
    """When each account that someone used was made."""
    result = await session.execute(
        select(User.created_at).where(real_user(), used_the_app())
    )
    return list(result.scalars())


async def _band_dates(session: AsyncSession) -> list[datetime]:
    """When each real band was created, but those about to be deleted."""
    result = await session.execute(
        select(Fanfare.created_at).where(col(Fanfare.id).in_(live_bands()))
    )
    return list(result.scalars())


async def _memberships(session: AsyncSession) -> list[tuple[datetime, datetime | None]]:
    """When each musician of a real band joined, and left if they did.

    An approximation: the app records when a musician was invited, not when
    they accepted, and a former musician invited again gets their old row
    back, so they count from their first arrival and without the gap.
    """
    result = await session.execute(
        sa_select(col(Musician.created_at), col(Musician.left_at)).where(
            col(Musician.is_pending).is_(False),
            col(Musician.fanfare_id).in_(select(Fanfare.id).where(real_band())),
        )
    )
    return list(result.tuples())


def _members_at(
    memberships: list[tuple[datetime, datetime | None]], end: datetime
) -> int:
    """How many musicians were in a band at that moment."""
    return sum(
        1
        for joined, left in memberships
        if joined < end and (left is None or left >= end)
    )


async def _active_bands(
    session: AsyncSession, mondays: list[date], now: datetime
) -> list[int | None]:
    """How many bands had something new in their feed, each week.

    The events marked as held do not count: the app adds them by itself. The
    feed is purged after a while: a week partly purged is not counted.
    """
    kept_since = now - timedelta(days=settings.activity_retention_days)
    since = _paris_midnight(mondays[0])
    result = await session.execute(
        sa_select(col(Activity.fanfare_id), col(Activity.created_at)).where(
            col(Activity.created_at) >= since,
            col(Activity.type) != ActivityType.EVENT_HELD,
            col(Activity.fanfare_id).in_(select(Fanfare.id).where(real_band())),
        )
    )
    bounds = _bounds(mondays)
    bands: dict[int | None, set[UUID]] = defaultdict(set)
    for fanfare_id, moment in result.tuples():
        bands[_week_of(moment, bounds)].add(fanfare_id)
    return [
        len(bands[i]) if bounds[i] >= kept_since else None for i in range(len(mondays))
    ]


async def _answer_dates(session: AsyncSession, since: datetime) -> list[datetime]:
    """When each answer for an event of a real band was first given.

    By the musician or by the board for them: the app does not tell apart.
    """
    result = await session.execute(
        select(Attendance.created_at)
        .join(Event, col(Event.id) == Attendance.event_id)
        .where(
            col(Attendance.created_at) >= since,
            col(Attendance.status) != AttendanceStatus.NOT_ANSWERED,
            col(Event.fanfare_id).in_(select(Fanfare.id).where(real_band())),
        )
    )
    return list(result.scalars())


async def _weekly_active_accounts(
    session: AsyncSession, mondays: list[date]
) -> list[int | None]:
    """How many accounts used the app each week, from the nightly counts.

    A week counts on its last day counted, its Sunday unless a night was
    missed: the 7 days up to an earlier day are close enough.
    """
    result = await session.execute(
        select(DailyUsage)
        .where(
            col(DailyUsage.day) >= mondays[0],
            col(DailyUsage.day) < mondays[-1] + timedelta(weeks=1),
        )
        .order_by(col(DailyUsage.day))
    )
    counts: dict[int, int] = {}
    for usage in result.scalars():
        counts[(usage.day - mondays[0]).days // 7] = usage.active_7d
    return [counts.get(i) for i in range(len(mondays))]


def _section_table() -> tuple[tuple[str, str, Any, str, str], ...]:
    """What tells that a band uses each section: a row of the section's own
    table, made or changed lately. Playability has nothing of its own to count.
    """
    return (
        ("events", gettext("Events"), Event, "created_at", gettext("An event created")),
        (
            "partitions",
            gettext("Sheet music"),
            Piece,
            "created_at",
            gettext("A piece added"),
        ),
        (
            "setlists",
            gettext("Setlists"),
            Setlist,
            "updated_at",
            gettext("A setlist created or changed"),
        ),
        (
            "announcements",
            gettext("Announcements"),
            Announcement,
            "created_at",
            gettext("An announcement published"),
        ),
        (
            "expenses",
            gettext("Expenses"),
            Expense,
            "created_at",
            gettext("An expense submitted"),
        ),
        (
            "playability",
            gettext("Playability"),
            None,
            "",
            gettext("Shown on events: nothing to count"),
        ),
    )


async def _sections(
    session: AsyncSession, bands: list[Fanfare], now: datetime
) -> list[SectionUse]:
    """For each section, how many bands have it on and used it in 30 days."""
    ids = [band.id for band in bands]
    sections = []
    for feature, name, model, moment, how in _section_table():
        on = sum(feature_available(band, feature) for band in bands)
        used = None
        if model is not None:
            result = await session.execute(
                select(func.count(func.distinct(model.fanfare_id))).where(
                    col(getattr(model, moment)) >= now - MONTH,
                    col(model.fanfare_id).in_(ids),
                )
            )
            used = result.scalar_one()
        sections.append(SectionUse(name=name, on=on, used=used, how=how))
    return sections


async def _band_sizes(session: AsyncSession, bands: list[Fanfare]) -> dict[UUID, int]:
    """How many musicians are in each band now."""
    result = await session.execute(
        sa_select(col(Musician.fanfare_id), func.count())
        .where(
            col(Musician.fanfare_id).in_([band.id for band in bands]),
            col(Musician.is_pending).is_(False),
            col(Musician.left_at).is_(None),
        )
        .group_by(col(Musician.fanfare_id))
    )
    sizes = dict.fromkeys((band.id for band in bands), 0)
    sizes.update(result.tuples().all())
    return sizes


async def _answer_rate(
    session: AsyncSession, sizes: dict[UUID, int], now: datetime
) -> float | None:
    """The share of musicians who answered, for the events held in 30 days.

    Each event counts the band as it is now: who joined or left since is not
    told apart.
    """
    events = await session.execute(
        sa_select(col(Event.id), col(Event.fanfare_id)).where(
            col(Event.start_date) >= now - MONTH,
            col(Event.start_date) < now,
            col(Event.confirmation_status) != "CANCELLED",
            col(Event.fanfare_id).in_(list(sizes)),
        )
    )
    held = list(events.tuples())
    expected = sum(sizes[fanfare_id] for _, fanfare_id in held)
    if not expected:
        return None
    answered = await session.execute(
        select(func.count()).where(
            col(Attendance.event_id).in_([event_id for event_id, _ in held]),
            col(Attendance.status) != AttendanceStatus.NOT_ANSWERED,
        )
    )
    return min(answered.scalar_one() / expected, 1.0)


async def _read_rate(
    session: AsyncSession, sizes: dict[UUID, int], now: datetime
) -> float | None:
    """The share of members who read an announcement within 7 days.

    Over the announcements published in the 30 days before the last 7, so that
    each had its 7 days.
    """
    published = await session.execute(
        sa_select(
            col(Announcement.id),
            col(Announcement.fanfare_id),
            col(Announcement.created_at),
        ).where(
            col(Announcement.created_at) >= now - MONTH - READ_WITHIN,
            col(Announcement.created_at) < now - READ_WITHIN,
            col(Announcement.fanfare_id).in_(list(sizes)),
        )
    )
    announcements = {row[0]: row for row in published.tuples()}
    expected = sum(sizes[fanfare_id] for _, fanfare_id, _ in announcements.values())
    if not expected:
        return None
    reads = await session.execute(
        sa_select(
            col(AnnouncementReadReceipt.announcement_id),
            col(AnnouncementReadReceipt.read_at),
        ).where(col(AnnouncementReadReceipt.announcement_id).in_(list(announcements)))
    )
    in_time = sum(
        1
        for announcement_id, read_at in reads.tuples()
        if read_at <= announcements[announcement_id][2] + READ_WITHIN
    )
    return min(in_time / expected, 1.0)


async def _push_rate(session: AsyncSession, now: datetime) -> float | None:
    """The share of the accounts active in 30 days with a device subscribed."""
    active = (
        select(ClientVersion.user_id)
        .join(User, col(User.id) == ClientVersion.user_id)
        .where(col(ClientVersion.updated_at) >= now - MONTH, real_user())
        .distinct()
    )
    total = (
        await session.execute(select(func.count()).select_from(active.subquery()))
    ).scalar_one()
    if not total:
        return None
    subscribed = (
        await session.execute(
            select(func.count(func.distinct(PushSubscription.user_id))).where(
                col(PushSubscription.user_id).in_(active)
            )
        )
    ).scalar_one()
    return subscribed / total


async def _platforms(session: AsyncSession, now: datetime) -> list[Share]:
    """How many accounts used the app on each platform in 30 days, most first.

    An account used on two platforms counts on both.
    """
    accounts = func.count(func.distinct(col(ClientVersion.user_id)))
    result = await session.execute(
        sa_select(col(ClientVersion.platform), accounts)
        .join(User, col(User.id) == ClientVersion.user_id)
        .where(col(ClientVersion.updated_at) >= now - MONTH, real_user())
        .group_by(col(ClientVersion.platform))
        .order_by(accounts.desc(), col(ClientVersion.platform))
    )
    return [Share(name=platform, count=count) for platform, count in result.tuples()]


async def _logins(session: AsyncSession) -> list[Share]:
    """How the accounts someone used sign in: by e-mail, phone, or both."""
    result = await session.execute(
        sa_select(col(User.email).is_not(None), col(User.phone).is_not(None)).where(
            real_user(), used_the_app()
        )
    )
    kinds = Counter(result.tuples())
    return [
        Share(gettext("E-mail only"), kinds[True, False]),
        Share(gettext("Phone only"), kinds[False, True]),
        Share(gettext("Both"), kinds[True, True]),
    ]


def _accounts(count: int) -> str:
    """A number of accounts, in words."""
    return ngettext("%(num)d account", "%(num)d accounts", count) % {"num": count}


def _bands(count: int) -> str:
    """A number of bands, in words."""
    return ngettext("%(num)d band", "%(num)d bands", count) % {"num": count}


def _musicians(count: int) -> str:
    """A number of musicians, in words."""
    return ngettext("%(num)d musician", "%(num)d musicians", count) % {"num": count}


def _answers(count: int) -> str:
    """A number of attendance answers, in words."""
    return ngettext("%(num)d answer", "%(num)d answers", count) % {"num": count}


async def adoption_page(
    session: AsyncSession, now: datetime, period: str
) -> AdoptionPage:
    """Everything the adoption page shows, over the period asked for."""
    accounts = await _account_dates(session)
    band_dates = await _band_dates(session)
    memberships = await _memberships(session)
    mondays = week_starts(now, min([*accounts, *band_dates], default=None), period)
    ends = [_paris_midnight(monday + timedelta(weeks=1)) for monday in mondays]
    span = len(mondays)

    def grown(total: int, start: int) -> str:
        """How much a total grew over the period."""
        return ngettext(
            "+%(added)d in %(num)d week", "+%(added)d in %(num)d weeks", span
        ) % {"added": total - start, "num": span}

    account_totals = _totals(accounts, ends)
    band_totals = _totals(band_dates, ends)
    member_totals = [_members_at(memberships, end) for end in ends]
    members_now = _members_at(memberships, now)
    start = _paris_midnight(mondays[0])
    growth = [
        line_chart(
            gettext("Accounts"),
            _accounts,
            mondays,
            account_totals,
            headline=len(accounts),
            note=grown(len(accounts), _totals(accounts, [start])[0]),
        ),
        line_chart(
            gettext("Bands"),
            _bands,
            mondays,
            band_totals,
            headline=len(band_dates),
            note=grown(len(band_dates), _totals(band_dates, [start])[0]),
        ),
        line_chart(
            gettext("Musicians in a band"),
            _musicians,
            mondays,
            member_totals,
            headline=members_now,
            note=grown(members_now, _members_at(memberships, start)),
        ),
    ]
    activity = [
        bar_chart(
            gettext("Active bands"),
            _bands,
            mondays,
            await _active_bands(session, mondays, now),
            note=gettext("With something new in their feed"),
        ),
        bar_chart(
            gettext("Attendance answers"),
            _answers,
            mondays,
            _per_week(await _answer_dates(session, start), mondays),
            note=gettext("Given by musicians, or by the board for them"),
        ),
        bar_chart(
            gettext("Active accounts"),
            _accounts,
            mondays,
            await _weekly_active_accounts(session, mondays),
            note=gettext("Counted each night since this page exists"),
        ),
    ]
    bands = list(
        (
            await session.execute(
                select(Fanfare).where(col(Fanfare.id).in_(live_bands()))
            )
        )
        .scalars()
        .all()
    )
    sizes = await _band_sizes(session, bands)
    populated = sorted(sizes.values())
    return AdoptionPage(
        growth=growth,
        activity=activity,
        bands=len(bands),
        sections=await _sections(session, bands, now),
        engagement=Engagement(
            band_size=statistics.median(populated) if populated else None,
            smallest_band=populated[0] if populated else None,
            largest_band=populated[-1] if populated else None,
            answer_rate=await _answer_rate(session, sizes, now),
            read_rate=await _read_rate(session, sizes, now),
            push_rate=await _push_rate(session, now),
        ),
        active_30d=await active_accounts(session, now - MONTH),
        accounts=len(accounts),
        platforms=await _platforms(session, now),
        logins=await _logins(session),
    )


async def record_daily_usage(session: AsyncSession, now: datetime) -> DailyUsage:
    """Count the accounts that used the app on the day before, in Paris time.

    Run soon after midnight. The accounts keep only the last time they were
    seen, so the count reaches to now: someone seen since midnight also counts
    for the day before, and a run held up until late in the day counts that
    day too. Run again for the same day, it counts again.
    """
    day = now.astimezone(PARIS).date() - timedelta(days=1)
    counts = {
        "active_1d": await active_accounts(session, _paris_midnight(day)),
        "active_7d": await active_accounts(
            session, _paris_midnight(day - timedelta(days=6))
        ),
        "active_30d": await active_accounts(
            session, _paris_midnight(day - timedelta(days=29))
        ),
    }
    insert = (
        postgresql_insert
        if session.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    # One statement, so that two runs at once cannot both insert the day. It
    # is no ORM update, so it sets `updated_at` itself.
    changes = {**counts, "updated_at": now}
    await session.execute(
        insert(DailyUsage)
        .values(day=day, created_at=now, **changes)
        .on_conflict_do_update(index_elements=["day"], set_=changes)
    )
    await session.commit()
    usage = await session.get(DailyUsage, day, populate_existing=True)
    assert usage is not None  # just written
    return usage
