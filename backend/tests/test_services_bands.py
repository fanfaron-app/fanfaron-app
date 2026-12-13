from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from sqlmodel import select

from fanfaron.backoffice_text import backoffice_text
from fanfaron.models import Fanfare, Instrument, Invitation, Musician, MusicianRole
from fanfaron.models.instrument import DEFAULT_INSTRUMENT_KINDS
from fanfaron.services.bands import (
    BoardContactsError,
    found_band_for_board,
    invite_board,
    may_create_bands,
    parse_board_contacts,
)
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

LAUNCH = datetime(2027, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    ("open_to_all", "flagged", "now", "expected"),
    [
        (True, False, LAUNCH - timedelta(days=1), True),
        (False, True, LAUNCH - timedelta(days=1), True),
        (False, False, LAUNCH - timedelta(days=1), False),
        (False, False, LAUNCH, True),
    ],
)
def test_may_create_bands(monkeypatch, open_to_all, flagged, now, expected):
    """Anyone while creation is open or once billing has started, otherwise
    only flagged accounts."""
    monkeypatch.setattr("fanfaron.config.settings.band_creation_open", open_to_all)
    monkeypatch.setattr("fanfaron.config.settings.billing_launch_date", LAUNCH.date())
    user = UserFactory(can_create_bands=flagged)

    assert may_create_bands(user, now) is expected


def test_parse_board_contacts_normalizes_and_drops_repeats():
    """Blank lines go, and two spellings of one contact count once."""
    text = "Camille@Example.com\n\n  06 12 34 56 78 \ncamille@example.com\n"

    assert parse_board_contacts(text) == ["camille@example.com", "+33612345678"]


def test_parse_board_contacts_names_every_invalid_line():
    """The operator sees every line to fix at once."""
    with pytest.raises(BoardContactsError, match="nope, 123"):
        parse_board_contacts("ok@example.com\nnope\n123")


def test_parse_board_contacts_needs_one_contact():
    """A band cannot be founded for an empty board."""
    with pytest.raises(BoardContactsError, match="at least one"):
        parse_board_contacts(" \n")


@pytest.mark.asyncio
async def test_found_band_for_board_leaves_the_operator_out(async_session):
    """The band holds only its invited board, pending until they accept, with
    the time each was invited. It starts with the default instruments."""
    redis = fakeredis.aioredis.FakeRedis()
    before = datetime.now(UTC)
    with patch(
        "fanfaron.services.invitations.send_email",
        new_callable=AsyncMock,
        return_value=True,
    ):
        result = await found_band_for_board(
            async_session,
            redis,
            name="Les Fromages de Rythme",
            contacts=["a@example.com", "b@example.com"],
        )

    assert result.invited == ["a@example.com", "b@example.com"]
    assert result.failed == {}
    invitations = (
        (
            await async_session.execute(
                select(Invitation).where(Invitation.fanfare_id == result.fanfare.id)
            )
        )
        .scalars()
        .all()
    )
    assert len(invitations) == 2
    assert all(i.role == MusicianRole.BOARD and i.is_pending for i in invitations)
    assert all(i.created_at >= before for i in invitations)
    assert all(i.invited_by_id is None for i in invitations)
    members = await async_session.execute(
        select(Musician).where(Musician.fanfare_id == result.fanfare.id)
    )
    assert members.scalars().all() == []
    assert (await async_session.execute(select(Fanfare))).scalar_one().name == (
        "Les Fromages de Rythme"
    )
    instruments = await async_session.execute(
        select(Instrument.kind)
        .where(Instrument.fanfare_id == result.fanfare.id)
        .order_by(Instrument.position)
    )
    assert instruments.scalars().all() == [k.value for k in DEFAULT_INSTRUMENT_KINDS]


@pytest.mark.asyncio
async def test_invite_board_carries_on_past_a_failure(async_session):
    """One contact that cannot be invited does not stop the others."""
    fanfare = FanfareFactory()
    member = UserFactory(email="member@example.com")
    async_session.add_all([fanfare, member])
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=member.id, fanfare_id=fanfare.id))
    await async_session.commit()
    redis = fakeredis.aioredis.FakeRedis()

    with patch(
        "fanfaron.services.invitations.send_email",
        new_callable=AsyncMock,
        return_value=True,
    ):
        result = await invite_board(
            async_session,
            redis,
            fanfare,
            ["member@example.com", "new@example.com"],
        )

    assert result.invited == ["new@example.com"]
    assert result.failed == {"member@example.com": "Already a musician of this fanfare"}


@pytest.mark.asyncio
async def test_found_band_for_board_takes_back_a_band_nobody_joins(async_session):
    """With every invitation refused, no band is left without a board."""
    redis = fakeredis.aioredis.FakeRedis()
    with (
        patch(
            "fanfaron.services.invitations.send_email",
            new_callable=AsyncMock,
            return_value=False,
        ),
        pytest.raises(BoardContactsError, match="No band was created"),
    ):
        await found_band_for_board(
            async_session, redis, name="Nobody", contacts=["a@example.com"]
        )

    assert (await async_session.execute(select(Fanfare))).first() is None


def test_a_refusal_keeps_a_text_with_a_percent_sign():
    """A text with no values is never formatted."""
    error = BoardContactsError(backoffice_text("Up to 100% of them."))
    assert str(error) == "Up to 100% of them."
