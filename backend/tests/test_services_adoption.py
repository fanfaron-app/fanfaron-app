from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import select

from fanfaron.models import (
    Activity,
    ActivityType,
    AttendanceStatus,
    ClientVersion,
    DailyUsage,
    MusicianRole,
)
from fanfaron.services.adoption import (
    Week,
    _nice_top,
    adoption_page,
    bar_chart,
    line_chart,
    record_daily_usage,
    week_starts,
)
from tests.factories import (
    AnnouncementFactory,
    AnnouncementReadReceiptFactory,
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    PushSubscriptionFactory,
    UserFactory,
)

# A Thursday: the week under way began on Monday 30 November.
NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)


BANDS = "{} bands".format
ACCOUNTS = "{} accounts".format


def _at(day: str, hour: int = 12) -> datetime:
    """A moment of that day, in UTC."""
    return datetime.fromisoformat(f"{day}T{hour:02}:00:00+00:00")


async def _add(session, *rows):
    """Store the rows in the order given."""
    for row in rows:
        session.add(row)
        await session.flush()
    await session.commit()


def _seen(user, moment, platform="pwa"):
    """The app as the account last ran it."""
    return ClientVersion(
        user_id=user.id,
        platform=platform,
        build="1764000000000",
        created_at=moment,
        updated_at=moment,
    )


def test_the_weeks_of_a_period_end_with_the_last_one_gone_by():
    """The week under way is left out; the period counts its weeks."""
    mondays = week_starts(NOW, None, "3m")

    assert len(mondays) == 13
    assert mondays[0] == date(2026, 8, 31)
    assert mondays[-1] == date(2026, 11, 23)


def test_the_weeks_of_all_time_start_with_the_first_thing_counted():
    """For all of it, the weeks run from the week of the first date."""
    mondays = week_starts(NOW, _at("2026-11-11"), "all")

    assert mondays == [date(2026, 11, 9), date(2026, 11, 16), date(2026, 11, 23)]


def test_all_time_with_nothing_counted_is_one_week():
    """With nothing counted yet, the chart still has a week to draw."""
    assert week_starts(NOW, None, "all") == [date(2026, 11, 23)]


def test_an_unknown_period_is_the_default_one():
    """A period nobody offers falls back on six months."""
    assert len(week_starts(NOW, None, "forever")) == 26


@pytest.mark.parametrize(
    ("value", "top"),
    [(0, 1), (1, 1), (7, 10), (10, 10), (74, 100), (101, 200), (150, 200), (450, 500)],
)
def test_the_top_of_a_chart_is_round(value, top):
    """The top of a chart is the next round value: 1, 2 or 5 of a power of ten."""
    assert _nice_top(value) == top


def test_a_line_chart_spans_the_width():
    """The first week sits on the left, the last on the right; each week has
    its own hover area and the month it starts is named."""
    mondays = [date(2026, 11, 23), date(2026, 11, 30)]

    chart = line_chart("Bands", BANDS, mondays, [0, 10], headline=10, note="+10")

    assert chart.points == "0.0,108.0 320.0,12.0"
    assert chart.dot is None
    assert [(hit.x, hit.width) for hit in chart.hits] == [(0.0, 160.0), (160.0, 160.0)]
    assert chart.hits[1].label == "Week of Nov 30, 2026: 10 bands"
    assert [tick.label for tick in chart.ticks] == ["Nov 2026"]
    assert chart.top == 10
    assert chart.aria == (
        "Bands, week by week from Nov 23, 2026: from 0 to 10 bands, at most 10"
    )


def test_a_line_chart_of_one_week_is_a_point():
    """A single week does not divide by zero."""
    chart = line_chart("Bands", BANDS, [date(2026, 11, 23)], [1], headline=1, note="")

    assert chart.points == "0.0,12.0"
    assert chart.dot == ("0.0", "12.0")


def test_a_bar_chart_leaves_the_weeks_not_counted_out():
    """A week with no count has no bar, and says so in the table."""
    mondays = [date(2026, 11, 16), date(2026, 11, 23)]

    chart = bar_chart("Active accounts", ACCOUNTS, mondays, [None, 5], note="")

    assert len(chart.bars) == 1
    assert (chart.bars[0].x, chart.bars[0].y, chart.bars[0].height) == (
        161.0,
        12.0,
        96.0,
    )
    assert chart.headline == 5
    assert not chart.empty
    assert chart.weeks[0] == Week("Nov 16, 2026", None)


def test_a_chart_with_no_count_is_empty():
    """Nothing counted: the chart says so instead of drawing nothing."""
    chart = bar_chart(
        "Active accounts", ACCOUNTS, [date(2026, 11, 23)], [None], note=""
    )

    assert chart.empty
    assert chart.dot is None
    assert chart.headline is None
    assert chart.aria == "Active accounts: no week counted yet"


def test_a_long_chart_names_a_few_months_and_the_years():
    """Over two years, a few months are named, the first with its year."""
    mondays = [date(2025, 1, 6) + timedelta(weeks=i) for i in range(104)]

    chart = line_chart("Bands", BANDS, mondays, [1] * 104, headline=1, note="")

    labels = [tick.label for tick in chart.ticks]
    assert len(labels) <= 8
    assert labels[0] == "Feb 2025"
    assert all(len(label) == 3 or label.endswith(("2025", "2026")) for label in labels)


def test_a_chart_starting_late_in_a_month_names_the_next_one_first():
    """A last week of August would sit under September: August gives way."""
    mondays = [date(2026, 8, 31) + timedelta(weeks=i) for i in range(13)]

    chart = line_chart("Bands", BANDS, mondays, [1] * 13, headline=1, note="")

    assert [tick.label for tick in chart.ticks] == ["Sep 2026", "Oct", "Nov"]


def test_a_january_names_its_year():
    """Each January names the year it starts."""
    mondays = [date(2026, 11, 2) + timedelta(weeks=i) for i in range(13)]

    chart = line_chart("Bands", BANDS, mondays, [1] * 13, headline=1, note="")

    assert [tick.label for tick in chart.ticks] == ["Nov 2026", "Dec", "Jan 2027"]


async def test_the_adoption_page_counts_the_real_bands_and_accounts(async_session):
    """Growth, weekly activity, sections, engagement and channels, from what
    the bands hold; demo bands and accounts nobody used are left out."""
    ana = UserFactory(name="Ana", created_at=_at("2026-10-10"))
    bob = UserFactory(
        name="Bob", email=None, phone="+33612345678", created_at=_at("2026-11-20")
    )
    cleo = UserFactory(name="Cleo", phone="+33612345679", created_at=_at("2026-06-01"))
    ghost = UserFactory(name="", created_at=_at("2026-11-01"))
    band = FanfareFactory(
        name="Band", created_at=_at("2026-09-15"), expenses_enabled=False
    )
    old = FanfareFactory(name="Old", created_at=_at("2026-01-01"))
    demo = FanfareFactory(
        name="Demo", demo_owner_id=ana.id, created_at=_at("2026-11-25")
    )
    going = FanfareFactory(
        name="Going", created_at=_at("2026-10-01"), deletion_requested_at=NOW
    )
    made_up = UserFactory(demo_fanfare_id=demo.id, created_at=_at("2026-11-25"))
    await _add(async_session, ana, bob, cleo, ghost, band, old, demo, going, made_up)
    ana_in_band = MusicianFactory(
        user_id=ana.id,
        fanfare_id=band.id,
        is_pending=False,
        created_at=_at("2026-10-10"),
    )
    bob_in_band = MusicianFactory(
        user_id=bob.id,
        fanfare_id=band.id,
        is_pending=False,
        created_at=_at("2026-11-20"),
        left_at=_at("2026-11-25"),
    )
    cleo_in_old = MusicianFactory(
        user_id=cleo.id,
        fanfare_id=old.id,
        is_pending=False,
        created_at=_at("2026-06-01"),
    )
    held = EventFactory(fanfare_id=band.id, start_date=_at("2026-11-26"))
    cancelled = EventFactory(
        fanfare_id=old.id, start_date=_at("2026-11-26"), confirmation_status="CANCELLED"
    )
    news = AnnouncementFactory(
        fanfare_id=band.id, author_id=ana_in_band.id, created_at=_at("2026-11-20")
    )
    unread = AnnouncementFactory(
        fanfare_id=old.id, author_id=cleo_in_old.id, created_at=_at("2026-11-01")
    )
    await _add(
        async_session,
        ana_in_band,
        bob_in_band,
        cleo_in_old,
        MusicianFactory(user_id=ghost.id, fanfare_id=band.id, role=MusicianRole.BOARD),
        MusicianFactory(user_id=made_up.id, fanfare_id=demo.id, is_pending=False),
        held,
        cancelled,
        news,
        unread,
        AttendanceFactory(
            event_id=held.id, musician_id=ana_in_band.id, created_at=_at("2026-11-24")
        ),
        AttendanceFactory(
            event_id=held.id,
            musician_id=bob_in_band.id,
            status=AttendanceStatus.NOT_ANSWERED,
            created_at=_at("2026-11-24"),
        ),
        AnnouncementReadReceiptFactory(
            announcement_id=news.id,
            musician_id=ana_in_band.id,
            read_at=_at("2026-11-21"),
        ),
        # Monday 23 November at midnight in Paris: the first moment of the last week.
        Activity(
            fanfare_id=band.id,
            type=ActivityType.MEMBER_JOINED,
            payload={},
            created_at=_at("2026-11-22", 23),
        ),
        Activity(
            fanfare_id=old.id,
            type=ActivityType.EVENT_HELD,
            payload={},
            created_at=_at("2026-11-26"),
        ),
        Activity(
            fanfare_id=old.id,
            type=ActivityType.MEMBER_JOINED,
            payload={},
            created_at=_at("2026-12-01"),
        ),
        Activity(
            fanfare_id=demo.id,
            type=ActivityType.MEMBER_JOINED,
            payload={},
            created_at=_at("2026-11-26"),
        ),
        _seen(ana, NOW - timedelta(days=2)),
        _seen(bob, NOW - timedelta(days=10), platform="android"),
        _seen(cleo, NOW - timedelta(days=40), platform="web"),
        _seen(made_up, NOW - timedelta(days=1)),
        PushSubscriptionFactory(user_id=ana.id),
        DailyUsage(day=date(2026, 11, 29), active_1d=2, active_7d=5, active_30d=9),
        DailyUsage(day=date(2026, 11, 28), active_1d=1, active_7d=4, active_30d=9),
        # A week whose Sunday was missed counts on its last day counted.
        DailyUsage(day=date(2026, 11, 14), active_1d=1, active_7d=3, active_30d=8),
    )

    page = await adoption_page(async_session, NOW, "3m")

    accounts, bands, members = page.growth
    assert (accounts.headline, accounts.weeks[0].value, accounts.weeks[-1].value) == (
        3,
        1,
        3,
    )
    assert accounts.note == "+2 in 13 weeks"
    assert (bands.headline, bands.weeks[0].value, bands.weeks[-1].value) == (2, 1, 2)
    assert (members.headline, members.weeks[-1].value) == (2, 2)
    assert members.weeks[-2].value == 3
    active_bands, answers, active_accounts = page.activity
    assert [week.value for week in active_bands.weeks[-2:]] == [0, 1]
    assert [week.value for week in answers.weeks[-2:]] == [0, 1]
    assert [week.value for week in active_accounts.weeks[-3:]] == [3, None, 5]
    assert page.bands == 2
    assert [(s.name, s.on, s.used) for s in page.sections] == [
        ("Events", 2, 2),
        ("Sheet music", 2, 0),
        ("Setlists", 2, 0),
        ("Announcements", 2, 1),
        ("Expenses", 1, 0),
        ("Playability", 2, None),
    ]
    engagement = page.engagement
    assert (
        engagement.band_size,
        engagement.smallest_band,
        engagement.largest_band,
    ) == (
        1,
        1,
        1,
    )
    assert engagement.answer_rate == 1.0
    assert engagement.read_rate == 0.5
    assert engagement.push_rate == 0.5
    assert (page.active_30d, page.accounts) == (2, 3)
    assert [(s.name, s.count) for s in page.platforms] == [("android", 1), ("pwa", 1)]
    assert [(s.name, s.count) for s in page.logins] == [
        ("E-mail only", 1),
        ("Phone only", 1),
        ("Both", 1),
    ]


async def test_an_empty_base_has_nothing_to_rate(async_session):
    """No band, no account: the counts are zero and the rates unknown."""
    page = await adoption_page(async_session, NOW, "all")

    assert page.bands == 0
    assert [chart.headline for chart in page.growth] == [0, 0, 0]
    assert page.engagement.band_size is None
    assert page.engagement.answer_rate is None
    assert page.engagement.read_rate is None
    assert page.engagement.push_rate is None
    assert page.platforms == []


async def test_the_daily_usage_counts_the_day_before(async_session):
    """Soon after midnight in Paris, the day just over is counted; counted
    again, its row is replaced."""
    ana = UserFactory()
    bob = UserFactory()
    await _add(
        async_session,
        ana,
        bob,
        _seen(ana, _at("2026-12-02", 20)),
        _seen(bob, _at("2026-11-28")),
    )
    after_midnight = _at("2026-12-02", 23) + timedelta(minutes=30)

    usage = await record_daily_usage(async_session, after_midnight)

    assert (usage.day, usage.active_1d, usage.active_7d, usage.active_30d) == (
        date(2026, 12, 2),
        1,
        2,
        2,
    )
    await _add(async_session, _seen(bob, _at("2026-12-02", 21), platform="android"))
    await record_daily_usage(async_session, after_midnight)
    [row] = (await async_session.execute(select(DailyUsage))).scalars().all()
    assert row.active_1d == 2


async def test_the_weeks_past_the_kept_feed_are_not_counted(async_session):
    """The feed is purged after a while: those weeks show no count, not zero."""
    page = await adoption_page(async_session, NOW, "12m")

    active_bands = page.activity[0]
    assert active_bands.weeks[0].value is None
    assert active_bands.weeks[-1].value == 0


async def test_two_counts_of_the_same_day_keep_one_row(async_session):
    """Counted twice, a day keeps one row, with the last counts."""
    ana = UserFactory()
    await _add(async_session, ana, _seen(ana, _at("2026-12-02", 20)))
    after_midnight = _at("2026-12-02", 23) + timedelta(minutes=30)

    await record_daily_usage(async_session, after_midnight)
    usage = await record_daily_usage(async_session, after_midnight)

    rows = (await async_session.execute(select(DailyUsage))).scalars().all()
    assert len(rows) == 1
    assert usage.active_1d == 1
