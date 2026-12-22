"""The demo band: how it is built, how it is kept apart from real bands, and
when it goes."""

import random
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from string import Formatter
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import fakeredis.aioredis
import pytest
from sqlalchemy import delete
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.demo.content import TEXTS
from fanfaron.i18n import Verbatim
from fanfaron.models import (
    Activity,
    ActivityType,
    Announcement,
    Attendance,
    AttendanceStatus,
    Event,
    EventType,
    Fanfare,
    Musician,
    MusicianRole,
    User,
)
from fanfaron.services import cover_reminders
from fanfaron.services.account import close_account, sole_board_bands
from fanfaron.services.calendar import build_user_calendar
from fanfaron.services.cover import CoverState, band_blocking_creation, cover_from
from fanfaron.services.deletion import purge_fanfare
from fanfaron.services.demo import (
    FICTION_DOMAIN,
    FICTION_PHONES,
    NADIA,
    OWNER,
    ROSA,
    WITH_PHONE,
    WITHOUT_AVATAR,
    DemoBand,
    _free_phones,
    _handle,
    _same_day_slot,
    build_demo,
    build_second_demo,
    demo_of,
    note_opened,
    purge_stale_demos,
    second_demo_of,
)
from fanfaron.services.event_dates import conflict_type
from fanfaron.services.merge import merge_users
from fanfaron.services.notification_kinds import EVENT_CREATED
from fanfaron.services.notifications import notify_musicians
from fanfaron.tasks import purge_stale_demos_impl
from tests.factories import (
    EventFactory,
    FanfareFactory,
    PushSubscriptionFactory,
    UserFactory,
)

NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)
LAUNCH = date(2027, 1, 1)


async def _owner(session: AsyncSession, **fields: object) -> User:
    """An account that will open a demo band."""
    fields.setdefault("locale", "fr")
    fields.setdefault("timezone", "Europe/Paris")
    user = UserFactory(**fields)
    session.add(user)
    await session.commit()
    return user


async def _demo(session: AsyncSession, owner: User, now: datetime = NOW) -> DemoBand:
    """The owner's demo band, committed."""
    demo = await build_demo(session, owner, now)
    await session.commit()
    return demo


async def _made_up(session: AsyncSession, demo: DemoBand) -> list[User]:
    """The made-up musicians of a demo band still in the database."""
    result = await session.execute(
        select(User).where(col(User.demo_fanfare_id) == demo.fanfare.id)
    )
    return list(result.scalars())


def _avatars(demo: DemoBand) -> set[str]:
    """The avatars of a demo band's made-up musicians."""
    return {user.avatar for user in demo.users[1:] if user.avatar}


# --- Building ---------------------------------------------------------------


async def test_the_owner_sits_on_the_board_of_their_demo(async_session):
    """The owner sits on the board of their demo."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)

    assert demo.fanfare.is_demo
    assert demo.fanfare.demo_owner_id == owner.id
    assert demo.fanfare.demo_opened_at == NOW
    assert demo.fanfare.name == TEXTS["fr"].band
    assert demo.fanfare.tagline == TEXTS["fr"].demo_tagline
    assert demo.users[OWNER] is owner
    assert demo.musicians[OWNER].role == MusicianRole.BOARD
    # The demo is full already: it shows no getting started card.
    assert not demo.fanfare.shows_getting_started


async def test_the_made_up_musicians_cannot_be_reached(async_session):
    """The made-up musicians cannot be reached."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)

    made_up = demo.users[1:]
    assert len(made_up) == 15
    assert all(user.demo_fanfare_id == demo.fanfare.id for user in made_up)
    assert all(user.email.endswith(f"@{FICTION_DOMAIN}") for user in made_up)
    with_phone = [i for i, user in enumerate(demo.users) if user.phone]
    assert with_phone == list(WITH_PHONE)
    assert all(demo.users[i].phone.startswith(FICTION_PHONES) for i in with_phone)
    without_avatar = [i for i, user in enumerate(made_up, start=1) if not user.avatar]
    assert without_avatar == list(WITHOUT_AVATAR)


async def test_the_demo_speaks_the_owner_language_on_their_clock(async_session):
    """The demo speaks the owner language on their clock."""
    owner = await _owner(async_session, locale="de", timezone="America/New_York")
    demo = await _demo(async_session, owner)

    assert demo.fanfare.name == TEXTS["de"].band
    assert all(user.locale == "de" for user in demo.users[1:])
    result = await async_session.execute(
        select(Event).where(
            col(Event.fanfare_id) == demo.fanfare.id, col(Event.name).is_(None)
        )
    )
    zone = ZoneInfo("America/New_York")
    tomorrow = NOW.astimezone(zone).date() + timedelta(days=1)
    starts = [event.start_date.astimezone(zone) for event in result.scalars()]
    assert any(start.date() == tomorrow and start.hour == 20 for start in starts)


async def test_each_demo_owns_its_copies_of_the_scores(
    async_session, private_storage_dir
):
    """Each demo owns its copies of the scores."""
    first = await _demo(async_session, await _owner(async_session))
    second = await _demo(async_session, await _owner(async_session))

    assert len(first.files.private) == 48
    assert not set(first.files.private) & set(second.files.private)
    assert {path.name for path in private_storage_dir.iterdir()} == {
        *first.files.private,
        *second.files.private,
    }


async def test_the_feed_tells_the_story_of_the_band(async_session):
    """The feed tells the story of the band."""
    demo = await _demo(async_session, await _owner(async_session))

    result = await async_session.execute(
        select(Activity).where(col(Activity.fanfare_id) == demo.fanfare.id)
    )
    entries = list(result.scalars())
    held = [entry for entry in entries if entry.type == ActivityType.EVENT_HELD]
    assert len(held) == 2
    # Within the feed's retention, which would delete older entries at night.
    assert all(NOW - timedelta(days=365) < entry.created_at < NOW for entry in entries)


async def test_each_demo_draws_its_own_avatars(async_session, storage_dir):
    """Each demo draws its own avatars."""
    first = await _demo(async_session, await _owner(async_session))
    second = await _demo(async_session, await _owner(async_session))

    assert len(_avatars(first)) == 15 - len(WITHOUT_AVATAR)
    drawings = [
        {(storage_dir / name).read_text() for name in _avatars(demo)}
        for demo in (first, second)
    ]
    assert all(drawing.startswith("<svg") for drawing in drawings[0])
    assert not drawings[0] & drawings[1]


async def test_a_failed_build_leaves_no_file_behind(
    async_session, storage_dir, private_storage_dir, monkeypatch
):
    """A failed build leaves no file behind."""
    owner = await _owner(async_session)
    taken = f"{FICTION_PHONES}0001"
    async_session.add(UserFactory(phone=taken))
    await async_session.commit()

    async def taken_phones(_session, count, _rng):
        """Hand out a number another account holds."""
        return [taken] * count

    monkeypatch.setattr("fanfaron.services.demo._free_phones", taken_phones)

    with pytest.raises(IntegrityError):
        await build_demo(async_session, owner, NOW)

    assert not any(storage_dir.glob("*demo*"))
    assert not any(private_storage_dir.iterdir())


def test_a_handle_keeps_plain_letters_only():
    """A handle keeps plain letters only."""
    assert _handle("Zoë Ånström") == "zoeanstrom"
    assert _handle("李") == "musician"


async def test_a_number_already_held_is_not_handed_out(async_session):
    """A number already held is not handed out."""
    async_session.add(UserFactory(phone=f"{FICTION_PHONES}0001"))
    await async_session.commit()

    numbers = await _free_phones(async_session, 10_000, random.Random(1))

    assert len(numbers) == 9_999
    assert f"{FICTION_PHONES}0001" not in numbers


async def test_an_account_finds_its_demo(async_session):
    """An account finds its demo."""
    owner = await _owner(async_session)
    assert await demo_of(async_session, owner.id) is None

    demo = await _demo(async_session, owner)

    assert await demo_of(async_session, owner.id) == demo.fanfare


# --- Visits and expiry ------------------------------------------------------


def test_a_visit_is_noted_at_most_once_a_day():
    """A visit is noted at most once a day."""
    real = FanfareFactory()
    demo = FanfareFactory(demo_owner_id=UserFactory().id)

    assert not note_opened(real, NOW)
    assert note_opened(demo, NOW)
    assert demo.demo_opened_at == NOW
    assert not note_opened(demo, NOW + timedelta(hours=23))
    assert note_opened(demo, NOW + timedelta(days=1))


async def test_a_demo_left_alone_is_deleted(
    async_session, private_storage_dir, storage_dir
):
    """A demo left alone is deleted."""
    forgotten = await _demo(
        async_session, await _owner(async_session), NOW - timedelta(days=31)
    )
    visited = await _demo(
        async_session, await _owner(async_session), NOW - timedelta(days=29)
    )
    real = FanfareFactory()
    async_session.add(real)
    await async_session.commit()

    assert await purge_stale_demos(async_session, NOW) == 1

    bands = set((await async_session.execute(select(Fanfare.id))).scalars())
    assert bands == {visited.fanfare.id, real.id}
    assert await _made_up(async_session, forgotten) == []
    assert len(await _made_up(async_session, visited)) == 15
    assert {path.name for path in private_storage_dir.iterdir()} == set(
        visited.files.private
    )
    assert not any((storage_dir / name).exists() for name in _avatars(forgotten))
    assert all((storage_dir / name).exists() for name in _avatars(visited))


async def test_a_demo_opened_since_it_was_listed_is_kept(async_session, monkeypatch):
    """A demo its owner opened after the nightly task listed it is kept."""
    demo = await _demo(async_session, await _owner(async_session))

    async def listed_before_the_visit(_session, _now):
        """The demo, as listed a moment before its owner opened it."""
        return [demo.fanfare]

    monkeypatch.setattr("fanfaron.services.demo.stale_demos", listed_before_the_visit)

    assert await purge_stale_demos(async_session, NOW) == 0
    assert await demo_of(async_session, demo.fanfare.demo_owner_id) is not None


async def test_the_made_up_musicians_of_a_band_deleted_elsewhere_go(
    async_session, storage_dir
):
    """The made-up musicians of a band deleted elsewhere go."""
    demo = await _demo(async_session, await _owner(async_session))
    # As the backoffice does: the band's row only.
    await async_session.execute(
        delete(Fanfare).where(col(Fanfare.id) == demo.fanfare.id)
    )
    await async_session.commit()

    assert await purge_stale_demos(async_session, NOW) == 0

    assert await _made_up(async_session, demo) == []
    assert not any((storage_dir / name).exists() for name in _avatars(demo))


async def test_the_nightly_task_deletes_forgotten_demos(async_session, monkeypatch):
    """The nightly task deletes forgotten demos."""

    @asynccontextmanager
    async def fake_session():
        """The test's session, in place of the app's."""
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    await _demo(async_session, await _owner(async_session), NOW - timedelta(days=60))

    await purge_stale_demos_impl()
    await purge_stale_demos_impl()

    assert (await async_session.execute(select(Fanfare))).first() is None


# --- Kept apart from real bands ---------------------------------------------


async def test_a_demo_band_notifies_nobody(async_session):
    """A demo band notifies nobody."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)
    async_session.add(PushSubscriptionFactory(user_id=owner.id, token="tok-demo"))
    await async_session.commit()

    with patch(
        "fanfaron.services.notifications.send_fcm", new_callable=AsyncMock
    ) as send:
        await notify_musicians(
            async_session,
            [demo.musicians[OWNER].id],
            EVENT_CREATED,
            Verbatim("Body"),
        )

    send.assert_not_called()


async def test_a_demo_band_is_never_billed(async_session, monkeypatch):
    """A demo band is never billed."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH)
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)
    long_after = datetime(2028, 1, 1, tzinfo=UTC)

    assert cover_from(demo.fanfare, [], long_after).state == CoverState.COVERED
    assert await band_blocking_creation(async_session, owner, long_after) is None
    assert await cover_reminders._due(async_session, long_after) == []


async def test_a_demo_band_never_blocks_closing_the_account(async_session):
    """A demo band never blocks closing the account."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)
    for index in (NADIA, ROSA):
        demo.musicians[index].role = MusicianRole.MEMBER

    await async_session.commit()

    assert await sole_board_bands(async_session, owner.id) == []


async def test_closing_the_account_deletes_its_demo(
    async_session, private_storage_dir, storage_dir
):
    """Closing the account deletes its demo."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)

    await close_account(async_session, fakeredis.aioredis.FakeRedis(), owner)

    assert await demo_of(async_session, owner.id) is None
    assert await _made_up(async_session, demo) == []
    assert not any(private_storage_dir.iterdir())
    assert not (storage_dir / demo.fanfare.logo).exists()
    assert not any((storage_dir / name).exists() for name in _avatars(demo))


async def test_a_merged_account_takes_over_the_demo(async_session):
    """A merged account takes over the demo."""
    initiator = await _owner(async_session)
    absorbed = await _owner(async_session)
    demo = await _demo(async_session, absorbed)

    await merge_users(
        async_session, fakeredis.aioredis.FakeRedis(), initiator, absorbed
    )
    await async_session.commit()

    assert await demo_of(async_session, initiator.id) == demo.fanfare


async def test_a_merged_account_keeps_one_demo(async_session, private_storage_dir):
    """A merged account keeps one demo."""
    initiator = await _owner(async_session)
    absorbed = await _owner(async_session)
    kept = await _demo(async_session, initiator)
    dropped = await _demo(async_session, absorbed)

    files = await merge_users(
        async_session, fakeredis.aioredis.FakeRedis(), initiator, absorbed
    )
    # The files wait for the merge to be committed.
    assert set(files.private) == set(dropped.files.private)
    assert set(files.public) == _avatars(dropped)
    assert all((private_storage_dir / name).exists() for name in dropped.files.private)
    await async_session.commit()
    await files.delete()

    assert await demo_of(async_session, initiator.id) == kept.fanfare
    assert await _made_up(async_session, dropped) == []
    assert {path.name for path in private_storage_dir.iterdir()} == set(
        kept.files.private
    )
    memberships = await async_session.execute(
        select(Musician.fanfare_id).where(col(Musician.user_id) == initiator.id)
    )
    assert set(memberships.scalars()) == {kept.fanfare.id}


async def test_the_personal_calendar_leaves_the_demo_out(async_session):
    """The personal calendar leaves the demo out."""
    owner = await _owner(async_session)
    await _demo(async_session, owner)

    calendar = await build_user_calendar(async_session, owner)

    assert calendar.walk("VEVENT") == []


async def test_the_rehearsals_say_what_they_work_on(async_session):
    """Three rehearsals cite the pieces they work on, an event and musicians."""
    demo = await _demo(async_session, await _owner(async_session))

    result = await async_session.execute(
        select(Event).where(
            col(Event.fanfare_id) == demo.fanfare.id,
            col(Event.event_type) == "REHEARSAL",
            col(Event.notes).is_not(None),
        )
    )
    notes = [event.notes or "" for event in result.scalars()]
    assert len(notes) == 3
    slug = demo.fanfare.slug
    assert all(f"](/fanfare/{slug}/partitions/" in note for note in notes)
    assert any(f"](/fanfare/{slug}/events/" in note for note in notes)
    assert any(f"](/fanfare/{slug}/settings/members/" in note for note in notes)
    assert not any("{" in note for note in notes)


async def test_some_demo_events_provide_a_meal(async_session):
    """The festival's concert and the charity run provide a meal."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)

    result = await async_session.execute(
        select(Event.name).where(
            col(Event.fanfare_id) == demo.fanfare.id, col(Event.meal_provided)
        )
    )
    texts = TEXTS["fr"]
    assert set(result.scalars()) == {texts.festival_concert, texts.charity_run}


async def test_the_new_tune_announcement_cites_its_setlist_and_rehearsals(
    async_session,
):
    """The new tune's announcement cites the piece, its setlist, two rehearsals
    by their day and the street party it is played at. The festival, a group,
    is named without a link."""
    demo = await _demo(async_session, await _owner(async_session))

    result = await async_session.execute(
        select(Announcement.content).where(
            col(Announcement.fanfare_id) == demo.fanfare.id,
            col(Announcement.title) == TEXTS["fr"].announcements[1][0],
        )
    )
    content = result.scalar_one()
    slug = demo.fanfare.slug
    assert f"](/fanfare/{slug}/partitions/setlists/" in content
    assert content.count(f"](/fanfare/{slug}/events/") == 3
    assert TEXTS["fr"].festival in content
    assert "{" not in content


def test_every_language_cites_the_same_items():
    """Each demo text cites the same items in every language, so no language
    asks for a link the build does not make."""

    def cited(text: str) -> set[str]:
        """The names a text cites."""
        return {name for _, name, _, _ in Formatter().parse(text) if name}

    english = TEXTS["en"]
    for texts in TEXTS.values():
        for text, reference in zip(
            texts.rehearsal_notes, english.rehearsal_notes, strict=True
        ):
            assert cited(text) == cited(reference)

        for (_, text), (_, reference) in zip(
            texts.announcements, english.announcements, strict=True
        ):
            assert cited(text) == cited(reference)


# --- The second band --------------------------------------------------------


async def _second(
    session: AsyncSession, demo: DemoBand, owner: User, now: datetime = NOW
) -> Fanfare:
    """The second band of a demo band, committed."""
    second = await build_second_demo(session, demo.fanfare, owner, now)
    await session.commit()
    return second.fanfare


async def _events(session: AsyncSession, fanfare: Fanfare) -> list[Event]:
    """A band's events, in time order."""
    result = await session.execute(
        select(Event)
        .where(col(Event.fanfare_id) == fanfare.id)
        .order_by(col(Event.start_date))
    )
    return list(result.scalars())


async def _answer_of(session: AsyncSession, owner: User, event: Event) -> object:
    """The owner's answer to an event, if any."""
    result = await session.execute(
        select(Attendance.status)
        .join(Musician, col(Musician.id) == Attendance.musician_id)
        .where(
            col(Attendance.event_id) == event.id,
            col(Musician.user_id) == owner.id,
        )
    )
    return result.scalar_one_or_none()


async def test_the_second_band_clashes_with_the_demo(async_session, storage_dir):
    """The second band's events clash three ways with the demo's: a concert
    overlaps the street party, unanswered; a rehearsal falls on the day of the
    next rehearsal; a rehearsal overlaps the market, where the owner is away."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)

    second = await _second(async_session, demo, owner)

    assert second.name == TEXTS["fr"].other_band
    assert second.demo_owner_id == owner.id
    assert second.demo_parent_id == demo.fanfare.id
    assert (storage_dir / second.logo).exists()
    assert await demo_of(async_session, owner.id) == demo.fanfare
    assert await second_demo_of(async_session, demo.fanfare) == second
    roles = await async_session.execute(
        select(Musician.user_id, Musician.role).where(
            col(Musician.fanfare_id) == second.id
        )
    )
    players = dict(roles.all())
    assert players[owner.id] == MusicianRole.MEMBER
    names = await async_session.execute(
        select(User.name).where(col(User.id).in_(players))
    )
    assert set(names.scalars()) >= {
        TEXTS["fr"].musicians[1],
        TEXTS["fr"].musicians[ROSA],
    }

    same_day, concert, settled = await _events(async_session, second)
    by_id = {e.id: e for e in await _events(async_session, demo.fanfare)}
    clashes = {
        (event.id, conflict_type(event, other), other.id)
        for event in (concert, same_day, settled)
        for other in by_id.values()
        if conflict_type(event, other) == "overlap"
        or conflict_type(event, other) == "same_day"
    }
    street_party = demo.street_party
    assert (concert.id, "overlap", street_party.id) in clashes
    assert concert.event_type == EventType.CONTRACT
    assert any(clash[0] == same_day.id and clash[1] == "same_day" for clash in clashes)
    assert not any(
        clash[0] == same_day.id and clash[1] == "overlap" for clash in clashes
    )
    assert any(clash[0] == settled.id and clash[1] == "overlap" for clash in clashes)
    assert await _answer_of(async_session, owner, concert) is None
    assert await _answer_of(async_session, owner, same_day) == AttendanceStatus.PRESENT
    assert await _answer_of(async_session, owner, settled) == AttendanceStatus.ABSENT


async def test_the_second_band_clashes_with_the_events_still_to_come(
    async_session,
):
    """Added a week after the demo, the second band clashes with the events
    still to come: the street party is over by then."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner, NOW - timedelta(days=7))

    second = await _second(async_session, demo, owner)

    events = await _events(async_session, second)
    assert len(events) == 3
    assert all(event.start_date > NOW for event in events)


async def test_a_second_band_with_nothing_to_clash_with_has_no_events(
    async_session,
):
    """A demo with no event to come gets a second band without events."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner, NOW - timedelta(days=60))

    second = await _second(async_session, demo, owner)

    assert await _events(async_session, second) == []


def test_a_same_day_slot_falls_after_an_early_event():
    """Before an event early in the day would fall on the day before: the slot
    falls after it."""
    early = EventFactory(
        start_date=datetime(2026, 12, 3, 1, tzinfo=UTC),
        end_date=datetime(2026, 12, 3, 2, tzinfo=UTC),
    )
    late = EventFactory(
        start_date=datetime(2026, 12, 3, 19, tzinfo=UTC),
        end_date=datetime(2026, 12, 3, 21, tzinfo=UTC),
    )

    assert _same_day_slot(early) == (
        datetime(2026, 12, 3, 3, tzinfo=UTC),
        datetime(2026, 12, 3, 5, tzinfo=UTC),
    )
    assert _same_day_slot(late) == (
        datetime(2026, 12, 3, 16, tzinfo=UTC),
        datetime(2026, 12, 3, 18, tzinfo=UTC),
    )


async def test_a_failed_second_build_leaves_no_file_behind(
    async_session, storage_dir, monkeypatch
):
    """A failed second build leaves no logo behind."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)
    logos = set(storage_dir.glob("logo-*"))

    async def broken(*_args):
        """Fail once the logo is stored."""
        raise RuntimeError("broken")

    monkeypatch.setattr("fanfaron.services.demo._demo_players", broken)

    with pytest.raises(RuntimeError):
        await build_second_demo(async_session, demo.fanfare, owner, NOW)

    assert set(storage_dir.glob("logo-*")) == logos


async def test_deleting_the_demo_deletes_its_second_band(async_session, storage_dir):
    """Deleting the demo deletes its second band, with its logo."""
    owner = await _owner(async_session)
    demo = await _demo(async_session, owner)
    second = await _second(async_session, demo, owner)
    logo = second.logo

    await purge_fanfare(async_session, demo.fanfare)

    assert await async_session.get(Fanfare, second.id) is None
    assert not (storage_dir / logo).exists()


async def test_a_second_band_opened_lately_keeps_the_demo(
    async_session, private_storage_dir, storage_dir
):
    """A demo whose second band was opened lately is kept; one where neither
    band was is deleted with its second band."""
    kept_owner = await _owner(async_session)
    kept = await _demo(async_session, kept_owner, NOW - timedelta(days=31))
    await _second(async_session, kept, kept_owner, NOW - timedelta(days=1))
    gone_owner = await _owner(async_session)
    gone = await _demo(async_session, gone_owner, NOW - timedelta(days=31))
    gone_second = await _second(
        async_session, gone, gone_owner, NOW - timedelta(days=31)
    )

    assert await purge_stale_demos(async_session, NOW) == 1

    assert await demo_of(async_session, kept_owner.id) is not None
    assert await demo_of(async_session, gone_owner.id) is None
    assert await async_session.get(Fanfare, gone_second.id) is None


async def test_a_merged_account_takes_over_the_second_band(async_session):
    """A merged account takes over the demo with its second band."""
    initiator = await _owner(async_session)
    absorbed = await _owner(async_session)
    demo = await _demo(async_session, absorbed)
    second = await _second(async_session, demo, absorbed)

    await merge_users(
        async_session, fakeredis.aioredis.FakeRedis(), initiator, absorbed
    )
    await async_session.commit()

    assert await demo_of(async_session, initiator.id) == demo.fanfare
    await async_session.refresh(second)
    assert second.demo_owner_id == initiator.id
