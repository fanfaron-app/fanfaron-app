from datetime import UTC, date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from sqlmodel import select

from fanfaron.models import (
    BandCover,
    CoverReminder,
    CoverSource,
    Musician,
    MusicianRole,
    Price,
    ReminderKind,
    Rhythm,
)
from fanfaron.services.cover_reminders import (
    cover_end,
    end_day,
    reminder_due,
    run_cover_reminders,
)
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

LAUNCH = date(2027, 1, 1)
# Free until 1 July 2027.
CREATED = datetime(2027, 1, 1, tzinfo=UTC)
END = datetime(2027, 7, 1, tzinfo=UTC)


def _at(year: int, month: int, day: int) -> datetime:
    """Midnight UTC on that day."""
    return datetime(year, month, day, tzinfo=UTC)


@pytest.fixture
def launched(monkeypatch):
    """Billing launched on 1 January 2027."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH)


@pytest.fixture
def senders():
    """Catch the e-mails, the SMS and the notifications."""
    with (
        patch(
            "fanfaron.services.cover_reminders.send_email",
            new_callable=AsyncMock,
            return_value=True,
        ) as email,
        patch(
            "fanfaron.services.cover_reminders.send_sms",
            new_callable=AsyncMock,
            return_value=True,
        ) as sms,
        patch(
            "fanfaron.services.cover_reminders.notify_cover_ending",
            new_callable=AsyncMock,
        ) as push,
    ):
        yield email, sms, push


async def _band(session, *, email="board@example.com", phone=None):
    """A band created on 1 January 2027, with one board member and one member."""
    fanfare = FanfareFactory(name="Brass Band", created_at=CREATED)
    board = UserFactory(email=email, phone=phone, locale="fr")
    member = UserFactory(email="member@example.com")
    session.add_all([fanfare, board, member])
    await session.commit()
    session.add_all(
        [
            MusicianFactory(
                user_id=board.id,
                fanfare_id=fanfare.id,
                role=MusicianRole.BOARD,
            ),
            MusicianFactory(user_id=member.id, fanfare_id=fanfare.id),
        ]
    )
    await session.commit()
    return fanfare


async def _other_band(session) -> Musician:
    """A band still in its free months, and its board member."""
    fanfare = FanfareFactory(name="Other Band", created_at=_at(2027, 5, 1))
    board = UserFactory(email="other-board@example.com")
    session.add_all([fanfare, board])
    await session.commit()
    musician = MusicianFactory(
        user_id=board.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
    )
    session.add(musician)
    await session.commit()
    return musician


async def _sent(session) -> list[ReminderKind]:
    """The reminders the journal holds."""
    result = await session.execute(select(CoverReminder.kind))
    return list(result.scalars())


@pytest.mark.parametrize(
    ("locale", "expected"),
    [("fr", "1 juillet 2027"), ("en", "July 1, 2027"), ("de", "1. Juli 2027")],
)
def test_end_day_reads_as_each_language_writes_a_day(locale, expected):
    """The day the cover ends, written per CLDR."""
    assert end_day(END).render(locale) == expected


@pytest.mark.parametrize(
    ("now", "read_only", "expected"),
    [
        (_at(2027, 5, 1), False, None),
        (_at(2027, 6, 1), False, ReminderKind.MONTH_LEFT),
        (_at(2027, 6, 24), False, ReminderKind.WEEK_LEFT),
        (_at(2027, 7, 1), True, ReminderKind.READ_ONLY),
        (_at(2027, 7, 9), True, None),
    ],
)
def test_reminder_due(now, read_only, expected):
    """The most urgent reminder for where the band stands."""
    assert reminder_due(read_only, END, now) == expected


def test_no_reminder_without_an_end():
    """Cover with no end needs no reminder."""
    assert reminder_due(False, None, _at(2027, 6, 1)) is None


def test_cover_end_of_a_read_only_band(launched):
    """A read-only band's end is when its last cover ran out."""
    fanfare = FanfareFactory(created_at=CREATED)
    gift = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=END,
        ends_at=_at(2027, 9, 1),
    )

    assert cover_end(fanfare, [gift], _at(2027, 9, 5)) == (_at(2027, 9, 1), True)
    assert cover_end(fanfare, [], _at(2027, 9, 5)) == (END, True)


def test_cover_end_of_a_band_whose_cover_was_taken_back(launched):
    """Taken back, the cover ends on the day it was: the band is read-only since."""
    fanfare = FanfareFactory(created_at=CREATED)
    gift = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=END,
        revoked_at=_at(2027, 9, 10),
    )

    assert cover_end(fanfare, [gift], _at(2027, 9, 12)) == (_at(2027, 9, 10), True)


def test_cover_taken_back_before_it_started_counts_for_nothing(launched):
    """A gift taken back before it began never covered the band."""
    fanfare = FanfareFactory(created_at=CREATED)
    gift = BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=_at(2027, 8, 1),
        ends_at=_at(2027, 9, 1),
        revoked_at=_at(2027, 6, 1),
    )

    assert cover_end(fanfare, [gift], _at(2027, 7, 3)) == (END, True)


def test_cover_end_of_a_covered_band(launched):
    """Still covered: the end of the cover, not yet passed."""
    fanfare = FanfareFactory(created_at=CREATED)

    assert cover_end(fanfare, [], _at(2027, 6, 1)) == (END, False)


def test_end_day_is_the_day_in_france():
    """Late in the UTC evening it is already the next day in Paris."""
    assert end_day(datetime(2027, 6, 30, 22, 30, tzinfo=UTC)).render("fr") == (
        "1 juillet 2027"
    )


async def test_month_reminder_mails_the_board_only(async_session, launched, senders):
    """A month ahead, the board gets an e-mail, and no notification yet. The
    board of another band gets nothing."""
    email, sms, push = senders
    await _band(async_session)
    await _other_band(async_session)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    email.assert_awaited_once()
    to, subject, body, html = email.await_args.args
    assert to == "board@example.com"
    assert subject == "Brass Band passera en lecture seule le 1 juillet 2027"
    assert "/billing/manage/" in body
    assert "par mois pour toute la fanfare" not in body
    assert "Gérer l’abonnement de Brass Band" in html
    sms.assert_not_awaited()
    push.assert_not_awaited()
    assert await _sent(async_session) == [ReminderKind.MONTH_LEFT]


async def test_a_reminder_is_sent_once(async_session, launched, senders):
    """The next day's run sends nothing new."""
    email, _sms, _push = senders
    await _band(async_session)
    redis = fakeredis.aioredis.FakeRedis()

    await run_cover_reminders(async_session, redis, _at(2027, 6, 1))
    await run_cover_reminders(async_session, redis, _at(2027, 6, 2))

    email.assert_awaited_once()


async def test_week_reminder_also_notifies(async_session, launched, senders):
    """A week ahead, the board also gets a neutral notification. The board of
    another band gets nothing."""
    _email, _sms, push = senders
    fanfare = await _band(async_session)
    await _other_band(async_session)
    board = (
        await async_session.execute(
            select(Musician.id).where(
                Musician.fanfare_id == fanfare.id, Musician.role == MusicianRole.BOARD
            )
        )
    ).scalar_one()

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 24)
    )

    push.assert_awaited_once()
    _session, board_ids, name, date = push.await_args.args
    assert board_ids == [board]
    assert name == fanfare.name
    assert date.render("fr") == "1 juillet 2027"
    assert push.await_args.kwargs == {"read_only": False}


async def test_read_only_reminder(async_session, launched, senders):
    """On the day the band becomes read-only, the board is told so."""
    email, _sms, push = senders
    await _band(async_session)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 7, 1)
    )

    assert email.await_args.args[1] == "Brass Band est désormais en lecture seule"
    assert push.await_args.kwargs == {"read_only": True}


async def test_a_board_member_with_no_email_gets_an_sms(
    async_session, launched, senders
):
    """Phone only: the same reminder, by SMS, with the link."""
    email, sms, _push = senders
    await _band(async_session, email=None, phone="+33612345678")

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    email.assert_not_awaited()
    to, message, _redis = sms.await_args.args
    assert to == "+33612345678"
    assert "1 juillet 2027" in message
    assert "/billing/manage/" in message


async def test_a_covered_band_gets_nothing(async_session, launched, senders):
    """Cover with no end: no reminder."""
    email, _sms, _push = senders
    fanfare = await _band(async_session)
    async_session.add(
        BandCover(fanfare_id=fanfare.id, source=CoverSource.GIFT, starts_at=CREATED)
    )
    await async_session.commit()

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 24)
    )

    email.assert_not_awaited()


async def test_nothing_before_the_launch(async_session, senders):
    """No billing, no reminder."""
    email, _sms, _push = senders
    await _band(async_session)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    email.assert_not_awaited()


async def test_a_failed_reminder_is_logged_and_not_sent_again(
    async_session, launched, senders, caplog
):
    """A sender that breaks is logged; the journal keeps the board from getting
    the reminder twice."""
    email, _sms, _push = senders
    email.side_effect = RuntimeError("SMTP down")
    await _band(async_session)
    redis = fakeredis.aioredis.FakeRedis()

    await run_cover_reminders(async_session, redis, _at(2027, 6, 1))
    await run_cover_reminders(async_session, redis, _at(2027, 6, 2))

    assert "Cover reminder" in caplog.text
    assert email.await_count == 1
    assert await _sent(async_session) == [ReminderKind.MONTH_LEFT]


async def test_offered_time_starts_the_reminders_again(
    async_session, launched, senders
):
    """Months offered after a reminder move the end: a new month reminder."""
    email, _sms, _push = senders
    fanfare = await _band(async_session)
    redis = fakeredis.aioredis.FakeRedis()
    await run_cover_reminders(async_session, redis, _at(2027, 6, 1))
    async_session.add(
        BandCover(
            fanfare_id=fanfare.id,
            source=CoverSource.GIFT,
            starts_at=END,
            ends_at=END + timedelta(days=61),
        )
    )
    await async_session.commit()

    await run_cover_reminders(async_session, redis, _at(2027, 8, 1))

    assert email.await_count == 2


async def test_a_board_member_with_no_address_at_all_gets_nothing(
    async_session, launched, senders
):
    """No e-mail, no phone: nothing to send to, the journal still records it."""
    email, sms, _push = senders
    await _band(async_session, email=None)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    email.assert_not_awaited()
    sms.assert_not_awaited()
    assert await _sent(async_session) == [ReminderKind.MONTH_LEFT]


def test_journal_row_label_is_its_kind_and_end():
    """The backoffice lists a journal row by its kind and the end it is about."""
    row = CoverReminder(
        fanfare_id=FanfareFactory().id, cover_end=END, kind=ReminderKind.WEEK_LEFT
    )

    assert str(row) == "week_left 2027-07-01"


async def test_the_week_reminder_gives_the_date(async_session, launched, senders):
    """Sent with fewer than 7 days left, it gives the day, not « in 7 days »."""
    email, _sms, _push = senders
    await _band(async_session)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 27)
    )

    assert email.await_args.args[1] == (
        "Brass Band passera en lecture seule le 1 juillet 2027"
    )


async def test_a_cover_taken_back_brings_the_read_only_reminder(
    async_session, launched, senders
):
    """Cover taken back after the free months: the board hears it is read-only."""
    email, _sms, _push = senders
    fanfare = await _band(async_session)
    async_session.add(
        BandCover(
            fanfare_id=fanfare.id,
            source=CoverSource.GIFT,
            starts_at=CREATED,
            revoked_at=_at(2027, 9, 10),
        )
    )
    await async_session.commit()

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 9, 11)
    )

    assert email.await_args.args[1] == "Brass Band est désormais en lecture seule"


async def test_a_reminder_recorded_by_another_run_is_left_to_it(
    async_session, launched, senders, monkeypatch
):
    """Two runs at once: the one that records the reminder second sends nothing,
    and the next bands still get theirs."""
    email, _sms, _push = senders
    fanfare = await _band(async_session)
    original = async_session.execute

    async def another_run_records_it_first(statement, *args, **kwargs):
        """Read what was sent, then let the other run record this reminder."""
        result = await original(statement, *args, **kwargs)
        monkeypatch.setattr(async_session, "execute", original)
        async_session.add(
            CoverReminder(
                fanfare_id=fanfare.id, cover_end=END, kind=ReminderKind.MONTH_LEFT
            )
        )
        await async_session.commit()
        return result

    # The race lands right after the run reads the journal.
    async def watch(statement, *args, **kwargs):
        """Pass the queries through until the journal is read."""
        if "FROM cover_reminder" in str(statement):
            return await another_run_records_it_first(statement, *args, **kwargs)

        return await original(statement, *args, **kwargs)

    monkeypatch.setattr(async_session, "execute", watch)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    email.assert_not_awaited()
    assert await _sent(async_session) == [ReminderKind.MONTH_LEFT]


async def test_the_reminder_gives_the_monthly_price_of_the_day(
    async_session, launched, senders
):
    """The price comes from the price list."""
    email, _sms, _push = senders
    async_session.add(
        Price(rhythm=Rhythm.MONTHLY, amount_cents=1200, effective_on=date(2020, 1, 1))
    )
    await _band(async_session)

    await run_cover_reminders(
        async_session, fakeredis.aioredis.FakeRedis(), _at(2027, 6, 1)
    )

    _to, _subject, body, _html = email.await_args.args
    assert "12,00\u00a0€ par mois pour toute la fanfare" in body
