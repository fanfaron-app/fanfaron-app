from datetime import UTC, date, datetime

import pytest

from fanfaron.models import BandCover, CoverSource, MusicianRole
from fanfaron.services.cover import (
    Cover,
    CoverError,
    CoverState,
    add_months,
    band_blocking_creation,
    band_cover,
    cover_from,
    free_period_end,
    is_read_only,
    offer_months,
    offer_without_end,
    revoke,
)
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

LAUNCH = date(2027, 1, 1)


def _at(year: int, month: int, day: int) -> datetime:
    """Midnight UTC on that day."""
    return datetime(year, month, day, tzinfo=UTC)


@pytest.fixture
def launched(monkeypatch):
    """Billing launched on 1 January 2027."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH)


def _gift(fanfare, starts_at, ends_at=None, revoked_at=None) -> BandCover:
    """A cover row offered by the team."""
    return BandCover(
        fanfare_id=fanfare.id,
        source=CoverSource.GIFT,
        starts_at=starts_at,
        ends_at=ends_at,
        revoked_at=revoked_at,
    )


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (_at(2027, 3, 10), 6, _at(2027, 9, 10)),
        (_at(2027, 8, 31), 6, _at(2028, 2, 29)),
        (_at(2027, 11, 15), 3, _at(2028, 2, 15)),
    ],
)
def test_add_months(start, months, expected):
    """Same day later on, or the last day of a shorter month."""
    assert add_months(start, months) == expected


def test_free_period_end_before_launch_is_none():
    """Before billing is launched, no band has free months to count."""
    assert free_period_end(FanfareFactory()) is None


def test_free_period_end_counts_from_creation(launched):
    """A band created after the launch counts from its creation."""
    fanfare = FanfareFactory(created_at=_at(2027, 3, 10))

    assert free_period_end(fanfare) == _at(2027, 9, 10)


def test_free_period_end_counts_older_bands_from_launch(launched):
    """A band created before the launch counts from the launch."""
    fanfare = FanfareFactory(created_at=_at(2026, 6, 1))

    assert free_period_end(fanfare) == _at(2027, 7, 1)


def test_cover_before_launch_is_covered():
    """Nothing changes until billing is launched."""
    assert cover_from(FanfareFactory(), [], _at(2030, 1, 1)) == Cover(
        CoverState.COVERED, None
    )


def test_cover_in_free_months(launched):
    """Free until six months after creation."""
    fanfare = FanfareFactory(created_at=_at(2027, 3, 10))

    assert cover_from(fanfare, [], _at(2027, 9, 9)) == Cover(
        CoverState.FREE, _at(2027, 9, 10)
    )


def test_cover_read_only_after_free_months(launched):
    """No cover after the free months: read-only."""
    fanfare = FanfareFactory(created_at=_at(2027, 3, 10))

    assert cover_from(fanfare, [], _at(2027, 9, 10)) == Cover(
        CoverState.READ_ONLY, None
    )


def test_cover_chains_offered_months_after_free_months(launched):
    """Months offered from the end of the free months extend them."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    gift = _gift(fanfare, _at(2027, 7, 1), _at(2027, 9, 1))

    assert cover_from(fanfare, [gift], _at(2027, 6, 1)) == Cover(
        CoverState.FREE, _at(2027, 9, 1)
    )
    assert cover_from(fanfare, [gift], _at(2027, 8, 1)) == Cover(
        CoverState.COVERED, _at(2027, 9, 1)
    )


def test_cover_with_no_end(launched):
    """Cover with no end has no end date."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    gift = _gift(fanfare, _at(2027, 8, 1))

    assert cover_from(fanfare, [gift], _at(2028, 1, 1)) == Cover(
        CoverState.COVERED, None
    )


def test_cover_stops_at_a_gap(launched):
    """A later gift does not extend a run it does not touch."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    first = _gift(fanfare, _at(2027, 8, 1), _at(2027, 9, 1))
    later = _gift(fanfare, _at(2027, 10, 1), _at(2027, 11, 1))

    assert cover_from(fanfare, [first, later], _at(2027, 8, 15)) == Cover(
        CoverState.COVERED, _at(2027, 9, 1)
    )
    assert cover_from(fanfare, [first, later], _at(2027, 9, 15)).state == (
        CoverState.READ_ONLY
    )


@pytest.mark.asyncio
async def test_band_cover_before_launch_reads_nothing(async_session):
    """Before the launch every band is covered, without a query."""
    fanfare = FanfareFactory()

    cover = await band_cover(async_session, fanfare, _at(2030, 1, 1))

    assert cover == Cover(CoverState.COVERED, None)


@pytest.mark.asyncio
async def test_band_cover_ignores_revoked_cover(async_session, launched):
    """Cover the team took back no longer counts."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    async_session.add(_gift(fanfare, _at(2027, 7, 1), revoked_at=_at(2027, 7, 15)))
    await async_session.commit()

    assert await is_read_only(async_session, fanfare, _at(2027, 8, 1))


@pytest.mark.asyncio
async def test_offer_months_after_free_months(async_session, launched):
    """Offered months start where the free months end."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()

    gift = await offer_months(async_session, fanfare, 2, "School band", _at(2027, 3, 1))

    assert (gift.starts_at, gift.ends_at, gift.note) == (
        _at(2027, 7, 1),
        _at(2027, 9, 1),
        "School band",
    )


@pytest.mark.asyncio
async def test_offer_months_to_a_read_only_band_starts_now(async_session, launched):
    """A read-only band gets its months from now on."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    now = _at(2027, 10, 1)

    gift = await offer_months(async_session, fanfare, 3, None, now)

    assert (gift.starts_at, gift.ends_at) == (now, _at(2028, 1, 1))
    assert not await is_read_only(async_session, fanfare, now)


@pytest.mark.asyncio
async def test_offer_months_refused_before_launch(async_session):
    """Nothing to offer while every band is covered."""
    with pytest.raises(CoverError, match="not launched"):
        await offer_months(async_session, FanfareFactory(), 3, None, _at(2027, 1, 1))


@pytest.mark.asyncio
async def test_offer_months_refuses_zero(async_session, launched):
    """At least one month."""
    with pytest.raises(CoverError, match="at least one"):
        await offer_months(async_session, FanfareFactory(), 0, None, _at(2027, 1, 1))


@pytest.mark.asyncio
async def test_offer_months_refused_on_cover_with_no_end(async_session, launched):
    """Months on top of cover with no end would mean nothing."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    await offer_without_end(async_session, fanfare, None, _at(2027, 2, 1))

    with pytest.raises(CoverError, match="no end"):
        await offer_months(async_session, fanfare, 3, None, _at(2027, 3, 1))


@pytest.mark.asyncio
async def test_offer_without_end_refused_before_launch(async_session):
    """Nothing to offer while every band is covered."""
    with pytest.raises(CoverError, match="not launched"):
        await offer_without_end(async_session, FanfareFactory(), None, _at(2027, 1, 1))


@pytest.mark.asyncio
async def test_revoke_makes_the_band_read_only_again(async_session, launched):
    """Taking cover back after the free months makes the band read-only."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    gift = await offer_without_end(async_session, fanfare, None, _at(2027, 8, 1))

    revoke(gift, _at(2027, 9, 1))
    await async_session.commit()

    assert gift.revoked_at == _at(2027, 9, 1)
    assert await is_read_only(async_session, fanfare, _at(2027, 9, 2))


async def _board_member(session, fanfare, role=MusicianRole.BOARD):
    """A user in the band, on its board unless told otherwise."""
    user = UserFactory()
    session.add_all([user, fanfare])
    session.add(
        MusicianFactory(
            user_id=user.id,
            fanfare_id=fanfare.id,
            role=role,
            is_pending=False,
        )
    )
    await session.commit()
    return user


@pytest.mark.asyncio
async def test_blocking_band_in_free_months(async_session, launched):
    """A band in its free months keeps its board from founding another one."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    user = await _board_member(async_session, fanfare)

    blocking = await band_blocking_creation(async_session, user, _at(2027, 2, 1))

    assert blocking is not None
    assert blocking.id == fanfare.id


@pytest.mark.asyncio
async def test_no_blocking_band_with_offered_time(async_session, launched):
    """Offered time, even to come, frees the board."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    user = await _board_member(async_session, fanfare)
    await offer_months(async_session, fanfare, 3, None, _at(2027, 2, 1))

    assert await band_blocking_creation(async_session, user, _at(2027, 2, 1)) is None


@pytest.mark.asyncio
async def test_no_blocking_band_for_an_allowed_account(async_session, launched):
    """An account the team allowed to found bands is never held back."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    user = await _board_member(async_session, fanfare)
    user.can_create_bands = True

    assert await band_blocking_creation(async_session, user, _at(2027, 2, 1)) is None


@pytest.mark.asyncio
async def test_no_blocking_band_before_launch(async_session):
    """Nothing holds anybody back before the launch."""
    user = await _board_member(async_session, FanfareFactory())

    assert await band_blocking_creation(async_session, user, _at(2027, 2, 1)) is None


@pytest.mark.asyncio
async def test_no_blocking_band_for_a_plain_member(async_session, launched):
    """Only the board is held back."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    user = await _board_member(async_session, fanfare, MusicianRole.MEMBER)

    assert await band_blocking_creation(async_session, user, _at(2027, 2, 1)) is None


@pytest.mark.asyncio
async def test_no_blocking_band_on_its_way_out(async_session, launched):
    """A band being deleted holds nobody back."""
    fanfare = FanfareFactory(
        created_at=_at(2027, 1, 1), deletion_requested_at=_at(2027, 1, 15)
    )
    user = await _board_member(async_session, fanfare)

    assert await band_blocking_creation(async_session, user, _at(2027, 2, 1)) is None


def test_cover_row_label_is_its_source_and_start():
    """The backoffice lists a cover row by its source and start date."""
    gift = _gift(FanfareFactory(), _at(2027, 7, 1))

    assert str(gift) == "gift 2027-07-01"


def test_launch_set_in_advance_waits_its_day(monkeypatch):
    """A launch date set ahead changes nothing until it comes."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH)
    fanfare = FanfareFactory(created_at=_at(2026, 6, 1))

    assert cover_from(fanfare, [], _at(2026, 12, 31)) == Cover(CoverState.COVERED, None)
    assert cover_from(fanfare, [], _at(2027, 1, 1)).state == CoverState.FREE


@pytest.mark.asyncio
async def test_no_blocking_band_before_the_launch_day(async_session, monkeypatch):
    """Nobody is held back before the launch day, even with the date set."""
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH)
    user = await _board_member(async_session, FanfareFactory())

    assert await band_blocking_creation(async_session, user, _at(2026, 12, 1)) is None


@pytest.mark.asyncio
async def test_offer_without_end_refused_twice(async_session, launched):
    """One cover with no end is enough."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    await offer_without_end(async_session, fanfare, None, _at(2027, 2, 1))

    with pytest.raises(CoverError, match="no end"):
        await offer_without_end(async_session, fanfare, None, _at(2027, 3, 1))


@pytest.mark.asyncio
async def test_offer_months_comes_after_every_scheduled_cover(async_session, launched):
    """New months never overlap months already offered, even after a gap."""
    fanfare = FanfareFactory(created_at=_at(2027, 1, 1))
    async_session.add(fanfare)
    await async_session.commit()
    async_session.add(_gift(fanfare, _at(2027, 8, 1), _at(2027, 11, 1)))
    await async_session.commit()

    gift = await offer_months(async_session, fanfare, 2, None, _at(2027, 3, 1))

    assert (gift.starts_at, gift.ends_at) == (_at(2027, 11, 1), _at(2028, 1, 1))
