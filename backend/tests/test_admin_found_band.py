from unittest.mock import AsyncMock, patch
from uuid import uuid4

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.main import app
from fanfaron.models import Fanfare, Invitation, MusicianRole
from tests.factories import FanfareFactory

URL = "/admin/found-band"


@pytest.fixture
async def session_maker(monkeypatch, db_session_maker):
    """Point the backoffice view at the test's database and a fake Redis."""
    redis = fakeredis.aioredis.FakeRedis()

    async def fake_get_redis(_request):
        return redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    return db_session_maker


@pytest.fixture
async def client(session_maker):
    """A client posting from the backoffice itself, as the browser would."""
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        with patch(
            "fanfaron.services.invitations.send_email",
            new_callable=AsyncMock,
            return_value=True,
        ):
            yield ac


async def _board(session_maker, fanfare_name: str) -> list[Invitation]:
    """The invitations into the named band."""
    async with session_maker() as session:
        fanfare = (
            await session.execute(select(Fanfare).where(Fanfare.name == fanfare_name))
        ).scalar_one()
        result = await session.execute(
            select(Invitation).where(Invitation.fanfare_id == fanfare.id)
        )
        return list(result.scalars())


@pytest.mark.asyncio
async def test_page_lists_the_bands(client, session_maker):
    """The second form offers every existing band."""
    async with session_maker() as session:
        session.add(FanfareFactory(name="Existing Band"))
        await session.commit()

    response = await client.get(URL)

    assert response.status_code == 200
    assert "Found a band for its board" in response.text
    assert "Existing Band" in response.text


@pytest.mark.asyncio
async def test_found_a_band_invites_its_board(client, session_maker):
    """The band is created with its board invited, and the operator not in it."""
    response = await client.post(
        URL,
        data={
            "action": "found",
            "token": uuid4().hex,
            "name": "Les Fromages de Rythme",
            "contacts": "a@example.com\nb@example.com",
        },
    )

    assert response.status_code == 200
    assert "Invited to the board: a@example.com, b@example.com" in response.text
    board = await _board(session_maker, "Les Fromages de Rythme")
    assert {m.role for m in board} == {MusicianRole.BOARD}
    assert len(board) == 2
    async with session_maker() as session:
        fanfare = (
            await session.execute(
                select(Fanfare).where(Fanfare.name == "Les Fromages de Rythme")
            )
        ).scalar_one()

    assert fanfare.shows_getting_started


@pytest.mark.asyncio
async def test_invite_to_an_existing_band_board(client, session_maker):
    """The second form adds board members to a band that already exists."""
    async with session_maker() as session:
        fanfare = FanfareFactory(name="Existing Band")
        session.add(fanfare)
        await session.commit()

    response = await client.post(
        URL,
        data={
            "action": "invite",
            "token": uuid4().hex,
            "fanfare_id": str(fanfare.id),
            "contacts": "c@example.com",
        },
    )

    assert "Invited to the board: c@example.com" in response.text
    board = await _board(session_maker, "Existing Band")
    assert [m.role for m in board] == [MusicianRole.BOARD]


@pytest.mark.asyncio
async def test_board_invitations_speak_the_operator_language(client):
    """The invitee's language is not known yet, so the operator's is used."""
    with patch(
        "fanfaron.services.invitations.send_email", new_callable=AsyncMock
    ) as mail:
        mail.return_value = True
        await client.post(
            URL,
            data={
                "action": "found",
                "token": uuid4().hex,
                "name": "Les Cuivres Polis",
                "contacts": "d@example.com",
            },
            headers={"Accept-Language": "fr"},
        )

    assert (
        mail.call_args[0][1] == "Invitation à rejoindre le bureau de Les Cuivres Polis"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("data", "message"),
    [
        ({"action": "found", "name": " ", "contacts": "a@example.com"}, "a name"),
        ({"action": "found", "name": "Band", "contacts": "nope"}, "nope"),
        ({"action": "invite", "fanfare_id": "", "contacts": "a@example.com"}, "Choose"),
        (
            {
                "action": "invite",
                "fanfare_id": "01a0bac8-0000-7000-8000-000000000000",
                "contacts": "a@example.com",
            },
            "Choose",
        ),
    ],
)
async def test_a_form_that_cannot_be_acted_on_creates_nothing(
    client, session_maker, data, message
):
    """The reason is shown and no band appears."""
    response = await client.post(URL, data={**data, "token": uuid4().hex})

    assert response.status_code == 200
    assert message in response.text
    async with session_maker() as session:
        assert (await session.execute(select(Fanfare))).first() is None


@pytest.mark.asyncio
async def test_a_form_is_acted_on_once(client, session_maker):
    """Sending the same form again (a reload of the result) founds nothing more."""
    data = {
        "action": "found",
        "token": uuid4().hex,
        "name": "Once",
        "contacts": "a@example.com",
    }

    await client.post(URL, data=data)
    again = await client.post(URL, data=data)

    assert "already sent" in again.text
    async with session_maker() as session:
        assert len((await session.execute(select(Fanfare))).all()) == 1


@pytest.mark.asyncio
async def test_a_success_does_not_fill_the_form_back_in(client):
    """One more click on a filled-in form would found the band twice."""
    response = await client.post(
        URL,
        data={
            "action": "found",
            "token": uuid4().hex,
            "name": "Les Cuivres Sauvages",
            "contacts": "a@example.com",
        },
    )

    assert 'value="Les Cuivres Sauvages"' not in response.text


@pytest.mark.asyncio
async def test_a_refusal_with_a_value_is_translated_with_it(client):
    """The contacts refused show in the French text, a % in them included."""
    response = await client.post(
        URL,
        data={
            "action": "found",
            "token": uuid4().hex,
            "name": "Band",
            "contacts": "50%off",
        },
        headers={"Accept-Language": "fr"},
    )

    assert "Ni une adresse e-mail ni un numéro de téléphone : 50%off" in (response.text)
