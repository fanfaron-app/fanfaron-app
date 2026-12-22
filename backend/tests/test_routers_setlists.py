from unittest.mock import AsyncMock, patch
from uuid import uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import EventType, MusicianRole, Piece, Setlist
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import held_notifications
from fanfaron.services.notification_kinds import SETLIST_CREATED
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    EventFactory,
    EventOrganizerFactory,
    FanfareFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """A client of the app, on the test database and Redis."""

    async def override_session():
        yield async_session

    async def override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def _setup_member(
    session: AsyncSession, fake_redis, client: AsyncClient, *, is_board=False
):
    """Create a fanfare with an active non-pending musician and authenticate."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare, user, musician


async def _add_pieces(session, fanfare_id, *titles):
    """Persist pieces with the given titles and return them."""
    pieces = [PieceFactory(fanfare_id=fanfare_id, title=t) for t in titles]
    session.add_all(pieces)
    await session.commit()
    return pieces


async def _create_setlist(client, slug, name="Set"):
    response = await client.post(f"/api/fanfare/{slug}/setlists", json={"name": name})
    assert response.status_code == 201
    return response.json()["id"]


async def _add_item(client, slug, setlist_id, piece_id):
    response = await client.post(
        f"/api/fanfare/{slug}/setlists/{setlist_id}/items",
        json={"piece_id": str(piece_id)},
    )
    assert response.status_code == 200
    return response.json()


async def _create_event(session, fanfare_id, name="Gig"):
    event = EventFactory(fanfare_id=fanfare_id, name=name)
    session.add(event)
    await session.commit()
    return event


def test_setlist_str():
    """A setlist shows as its name."""
    assert str(Setlist(fanfare_id=uuid7(), name="Spring")) == "Spring"


# --- Listing and creation ---


@pytest.mark.asyncio
async def test_list_setlists_empty(test_client, async_session, fake_redis):
    """A band with no setlist lists none."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists")
    assert response.status_code == 200
    assert response.json() == []


@pytest.mark.asyncio
async def test_create_and_list_setlists_sorted(test_client, async_session, fake_redis):
    """Setlists are listed by name, case ignored, with their tune and event counts."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    await _create_setlist(test_client, fanfare.slug, "Bravo")
    await _create_setlist(test_client, fanfare.slug, "alpha")

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists")
    assert response.status_code == 200
    data = response.json()
    assert [s["name"] for s in data] == ["alpha", "Bravo"]
    assert data[0]["tune_count"] == 0
    assert data[0]["event_count"] == 0


@pytest.mark.asyncio
async def test_create_setlist_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot create a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists", json={"name": "Nope"}
    )
    assert response.status_code == 403


# --- Duplicate ---


@pytest.mark.asyncio
async def test_duplicate_setlist_copies_tunes_in_order(
    test_client, async_session, fake_redis
):
    """The copy has the source's tunes in the same order, repeats included."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    for piece in (pata, caravan, pata):
        await _add_item(test_client, fanfare.slug, sid, piece.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/duplicate",
        json={"name": "Spring (copy)"},
    )

    assert response.status_code == 201
    data = response.json()
    assert data["id"] != sid
    assert data["name"] == "Spring (copy)"
    assert [i["title"] for i in data["items"]] == ["Pata Pata", "Caravan", "Pata Pata"]
    source = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert len(source.json()["items"]) == 3


@pytest.mark.asyncio
async def test_duplicate_setlist_leaves_events_out(
    test_client, async_session, fake_redis
):
    """The copy is attached to none of the source's events."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    attach = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )
    assert attach.status_code < 300

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/duplicate",
        json={"name": "Copy"},
    )

    assert response.status_code == 201
    assert response.json()["events"] == []


@pytest.mark.asyncio
async def test_duplicate_setlist_refuses_a_name_too_long(
    test_client, async_session, fake_redis
):
    """A name longer than the column holds is refused before it is stored."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/duplicate",
        json={"name": "x" * 201},
    )

    assert response.status_code == 422


@pytest.mark.asyncio
async def test_duplicate_setlist_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot duplicate a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    setlist = Setlist(fanfare_id=fanfare.id, name="Spring")
    async_session.add(setlist)
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{setlist.id}/duplicate",
        json={"name": "Copy"},
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_duplicate_setlist_not_found(test_client, async_session, fake_redis):
    """Duplicating a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}/duplicate",
        json={"name": "Copy"},
    )

    assert response.status_code == 404


# --- Detail ---


@pytest.mark.asyncio
async def test_get_setlist_detail_with_tunes(test_client, async_session, fake_redis):
    """A setlist shows its pieces in order, with their positions and events."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, caravan.id)
    await _add_item(test_client, fanfare.slug, sid, pata.id)

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert response.status_code == 200
    data = response.json()
    assert [i["title"] for i in data["items"]] == ["Caravan", "Pata Pata"]
    assert [i["position"] for i in data["items"]] == [0, 1]
    assert data["events"] == []


@pytest.mark.asyncio
async def test_get_setlist_not_found(test_client, async_session, fake_redis):
    """Asking for a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_get_setlist_wrong_fanfare(test_client, async_session, fake_redis):
    """A setlist of another band answers 404."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    foreign = Setlist(fanfare_id=other.id, name="Foreign")
    async_session.add(foreign)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/setlists/{foreign.id}"
    )
    assert response.status_code == 404


# --- Rename / delete ---


@pytest.mark.asyncio
async def test_rename_setlist(test_client, async_session, fake_redis):
    """The board can rename a setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}", json={"name": "Summer"}
    )
    assert response.status_code == 200
    assert response.json()["name"] == "Summer"


@pytest.mark.asyncio
async def test_new_setlist_is_active(test_client, async_session, fake_redis):
    """A setlist is one the band plays until the board says otherwise."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists")
    assert [(s["id"], s["is_active"]) for s in response.json()] == [(sid, True)]


@pytest.mark.asyncio
async def test_set_a_setlist_aside_keeps_its_name(
    test_client, async_session, fake_redis
):
    """Turning a setlist off leaves its name alone, and it can come back."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    path = f"/api/fanfare/{fanfare.slug}/setlists/{sid}"

    response = await test_client.patch(path, json={"is_active": False})
    assert response.status_code == 200
    assert response.json()["name"] == "Spring"
    assert response.json()["is_active"] is False

    response = await test_client.patch(path, json={"is_active": True})
    assert response.json()["is_active"] is True


@pytest.mark.asyncio
async def test_rename_keeps_a_setlist_inactive(test_client, async_session, fake_redis):
    """Renaming an inactive setlist does not bring it back."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    path = f"/api/fanfare/{fanfare.slug}/setlists/{sid}"
    await test_client.patch(path, json={"is_active": False})

    response = await test_client.patch(path, json={"name": "Summer"})
    assert response.json()["name"] == "Summer"
    assert response.json()["is_active"] is False


@pytest.mark.asyncio
async def test_update_setlist_refuses_an_empty_name(
    test_client, async_session, fake_redis
):
    """A name, when sent, still has to be one."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}", json={"name": ""}
    )
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [{}, {"name": None}])
async def test_update_setlist_refuses_a_body_that_changes_nothing(
    test_client, async_session, fake_redis, body
):
    """A body with nothing to change is refused, as an empty one always was."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}", json=body
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_copy_of_an_inactive_setlist_is_active(
    test_client, async_session, fake_redis
):
    """A setlist is copied to be played again."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}", json={"is_active": False}
    )
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/duplicate",
        json={"name": "Spring (copy)"},
    )
    assert response.json()["is_active"] is True


@pytest.mark.asyncio
async def test_rename_setlist_not_found(test_client, async_session, fake_redis):
    """Renaming a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}", json={"name": "X"}
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_rename_setlist_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot rename a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}", json={"name": "X"}
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_setlist_keeps_pieces(test_client, async_session, fake_redis):
    """Deleting a setlist keeps the pieces it held."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (caravan,) = await _add_pieces(async_session, fanfare.id, "Caravan")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, caravan.id)

    response = await test_client.delete(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert response.status_code == 204

    gone = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert gone.status_code == 404

    result = await async_session.execute(select(Piece).where(Piece.id == caravan.id))
    assert result.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_delete_setlist_not_found(test_client, async_session, fake_redis):
    """Deleting a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}"
    )
    assert response.status_code == 404


# --- Items ---


@pytest.mark.asyncio
async def test_add_duplicate_tune(test_client, async_session, fake_redis):
    """A piece can appear more than once in a setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, caravan.id)
    await _add_item(test_client, fanfare.slug, sid, pata.id)
    data = await _add_item(test_client, fanfare.slug, sid, caravan.id)

    titles = [i["title"] for i in data["items"]]
    assert titles == ["Caravan", "Pata Pata", "Caravan"]


@pytest.mark.asyncio
async def test_add_item_piece_not_found(test_client, async_session, fake_redis):
    """Adding a piece that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items",
        json={"piece_id": str(uuid7())},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_add_item_piece_other_fanfare(test_client, async_session, fake_redis):
    """A piece of another band cannot be added to a setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    (foreign_piece,) = await _add_pieces(async_session, other.id, "Foreign")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items",
        json={"piece_id": str(foreign_piece.id)},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_add_item_setlist_not_found(test_client, async_session, fake_redis):
    """Adding a piece to a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (caravan,) = await _add_pieces(async_session, fanfare.id, "Caravan")
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}/items",
        json={"piece_id": str(caravan.id)},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_add_item_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot add a piece to a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}/items",
        json={"piece_id": str(uuid7())},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_reorder_items(test_client, async_session, fake_redis):
    """The board can reorder the pieces of a setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    a, b, c = await _add_pieces(async_session, fanfare.id, "A", "B", "C")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, a.id)
    await _add_item(test_client, fanfare.slug, sid, b.id)
    data = await _add_item(test_client, fanfare.slug, sid, c.id)
    ids = [i["id"] for i in data["items"]]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items",
        json={"item_ids": [ids[2], ids[0], ids[1]]},
    )
    assert response.status_code == 200
    assert [i["title"] for i in response.json()["items"]] == ["C", "A", "B"]


@pytest.mark.asyncio
async def test_reorder_items_invalid(test_client, async_session, fake_redis):
    """A new order that does not match the setlist's items is refused."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (a,) = await _add_pieces(async_session, fanfare.id, "A")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, a.id)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items",
        json={"item_ids": [str(uuid7())]},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_reorder_items_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot reorder a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}/items",
        json={"item_ids": []},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_remove_item(test_client, async_session, fake_redis):
    """Removing a piece from a setlist keeps the piece itself."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    a, b = await _add_pieces(async_session, fanfare.id, "A", "B")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, a.id)
    data = await _add_item(test_client, fanfare.slug, sid, b.id)
    a_item = next(i["id"] for i in data["items"] if i["title"] == "A")

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items/{a_item}"
    )
    assert response.status_code == 204

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert [i["title"] for i in detail.json()["items"]] == ["B"]
    result = await async_session.execute(select(Piece).where(Piece.id == a.id))
    assert result.scalar_one_or_none() is not None


@pytest.mark.asyncio
async def test_remove_item_not_found(test_client, async_session, fake_redis):
    """Removing an item that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid}/items/{uuid7()}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_remove_item_wrong_setlist(test_client, async_session, fake_redis):
    """An item cannot be removed through another setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (a,) = await _add_pieces(async_session, fanfare.id, "A")
    sid1 = await _create_setlist(test_client, fanfare.slug, "One")
    sid2 = await _create_setlist(test_client, fanfare.slug, "Two")
    data = await _add_item(test_client, fanfare.slug, sid1, a.id)
    item_id = data["items"][0]["id"]

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{sid2}/items/{item_id}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_remove_item_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot remove a piece from a setlist."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}/items/{uuid7()}"
    )
    assert response.status_code == 403


# --- Attach / detach ---


@pytest.mark.asyncio
async def test_attach_setlist_to_event(test_client, async_session, fake_redis):
    """The board can attach a setlist to an event."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    (caravan,) = await _add_pieces(async_session, fanfare.id, "Caravan")
    event = await _create_event(async_session, fanfare.id, "Town Festival")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, caravan.id)

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )
    assert response.status_code == 201
    assert [e["name"] for e in response.json()["events"]] == ["Town Festival"]


@pytest.mark.asyncio
async def test_setlist_sends_an_event_with_no_name_with_its_type(
    test_client, async_session, fake_redis
):
    """The client names an event that has no name of its own, from its type and
    in its own language."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id, name=None, event_type=EventType.REHEARSAL
    )
    async_session.add(event)
    await async_session.commit()
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )

    assert response.json()["events"] == [
        {"id": str(event.id), "name": None, "event_type": "REHEARSAL"}
    ]


@pytest.mark.asyncio
async def test_attach_setlist_by_organizer(test_client, async_session, fake_redis):
    """An organizer prepares their own event, setlists included."""
    fanfare, _, musician = await _setup_member(async_session, fake_redis, test_client)
    event = await _create_event(async_session, fanfare.id, "Town Festival")
    setlist = Setlist(fanfare_id=fanfare.id, name="Spring")
    async_session.add(setlist)
    await async_session.commit()

    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": str(setlist.id)},
    )
    assert response.status_code == 201


@pytest.mark.asyncio
async def test_attach_same_setlist_to_several_events(
    test_client, async_session, fake_redis
):
    """One setlist can be attached to several events."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    e1 = await _create_event(async_session, fanfare.id, "Town Festival")
    e2 = await _create_event(async_session, fanfare.id, "Charity Parade")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")

    for event in (e1, e2):
        r = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
            json={"setlist_id": sid},
        )
        assert r.status_code == 201

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert {e["name"] for e in detail.json()["events"]} == {
        "Town Festival",
        "Charity Parade",
    }


@pytest.mark.asyncio
async def test_attach_event_not_found(test_client, async_session, fake_redis):
    """Attaching a setlist to an event that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists",
        json={"setlist_id": sid},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_attach_setlist_not_found(test_client, async_session, fake_redis):
    """Attaching a setlist that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": str(uuid7())},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_attach_duplicate(test_client, async_session, fake_redis):
    """A setlist cannot be attached twice to the same event."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists"
    first = await test_client.post(url, json={"setlist_id": sid})
    assert first.status_code == 201
    second = await test_client.post(url, json={"setlist_id": sid})
    assert second.status_code == 400


@pytest.mark.asyncio
async def test_attach_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot attach a setlist to an event."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists",
        json={"setlist_id": str(uuid7())},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_detach_keeps_other_events(test_client, async_session, fake_redis):
    """Detaching a setlist from one event leaves it on the other events."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    e1 = await _create_event(async_session, fanfare.id, "Town Festival")
    e2 = await _create_event(async_session, fanfare.id, "Charity Parade")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    for event in (e1, e2):
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
            json={"setlist_id": sid},
        )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{e1.id}/setlists/{sid}"
    )
    assert response.status_code == 204

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    assert [e["name"] for e in detail.json()["events"]] == ["Charity Parade"]


@pytest.mark.asyncio
async def test_detach_event_not_found(test_client, async_session, fake_redis):
    """Detaching a setlist from an event that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists/{sid}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_detach_link_not_found(test_client, async_session, fake_redis):
    """Detaching a setlist that is not on the event answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists/{sid}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_detach_requires_board(test_client, async_session, fake_redis):
    """A member who is not on the board cannot detach a setlist from an event."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists/{uuid7()}"
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_reorder_event_setlists(test_client, async_session, fake_redis):
    """The board can reorder the setlists of an event."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id, "Gig")
    s1 = await _create_setlist(test_client, fanfare.slug, "Alpha")
    s2 = await _create_setlist(test_client, fanfare.slug, "Beta")
    s3 = await _create_setlist(test_client, fanfare.slug, "Gamma")
    for sid in (s1, s2, s3):
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
            json={"setlist_id": sid},
        )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_ids": [s3, s1, s2]},
    )
    assert response.status_code == 204

    detail = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert [s["name"] for s in detail.json()["setlists"]] == ["Gamma", "Alpha", "Beta"]


@pytest.mark.asyncio
async def test_reorder_event_setlists_invalid(test_client, async_session, fake_redis):
    """A new order that does not match the event's setlists is refused."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Alpha")
    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_ids": [str(uuid7())]},
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_reorder_event_setlists_event_not_found(
    test_client, async_session, fake_redis
):
    """Reordering the setlists of an event that does not exist answers 404."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists",
        json={"setlist_ids": []},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_reorder_event_setlists_requires_board(
    test_client, async_session, fake_redis
):
    """A member who is not on the board cannot reorder an event's setlists."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{uuid7()}/setlists",
        json={"setlist_ids": []},
    )
    assert response.status_code == 403


# --- Durations ---


async def test_setlist_adds_up_the_durations_of_its_tunes(
    test_client, async_session, fake_redis
):
    """A tune listed twice counts twice; a tune with no duration is counted out."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    caravan.duration_seconds = 270
    await async_session.commit()
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    for piece in (caravan, caravan, pata):
        await _add_item(test_client, fanfare.slug, sid, piece.id)

    listed = (await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists")).json()
    detail = (
        await test_client.get(f"/api/fanfare/{fanfare.slug}/setlists/{sid}")
    ).json()

    assert (listed[0]["duration_seconds"], listed[0]["untimed_count"]) == (540, 1)
    assert (detail["duration_seconds"], detail["untimed_count"]) == (540, 1)
    assert [item["duration_seconds"] for item in detail["items"]] == [270, 270, None]


# --- Event payload ---


@pytest.mark.asyncio
async def test_event_payload_shows_setlists(test_client, async_session, fake_redis):
    """An event shows each setlist with its tune count, known duration, untimed pieces
    and first piece."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    caravan.duration_seconds = 270
    await async_session.commit()
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, caravan.id)
    await _add_item(test_client, fanfare.slug, sid, pata.id)
    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.status_code == 200
    setlists = response.json()["setlists"]
    assert len(setlists) == 1
    assert setlists[0]["name"] == "Spring"
    assert setlists[0]["tune_count"] == 2
    assert setlists[0]["duration_seconds"] == 270
    assert setlists[0]["untimed_count"] == 1
    assert setlists[0]["first_piece_id"] == str(caravan.id)


@pytest.mark.asyncio
async def test_event_payload_empty_setlist(test_client, async_session, fake_redis):
    """An empty setlist on an event shows no tune and no first piece."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    event = await _create_event(async_session, fanfare.id)
    sid = await _create_setlist(test_client, fanfare.slug, "Empty")
    await test_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}/setlists",
        json={"setlist_id": sid},
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    setlists = response.json()["setlists"]
    assert setlists[0]["tune_count"] == 0
    assert setlists[0]["first_piece_id"] is None


@pytest.mark.asyncio
async def test_event_payload_no_setlist(test_client, async_session, fake_redis):
    """An event without setlists shows an empty list."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    event = await _create_event(async_session, fanfare.id)
    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")
    assert response.json()["setlists"] == []


# --- Reading a piece in setlist context ---


async def _setlist_with(test_client, async_session, fanfare, *titles):
    """Board-create a setlist containing the given pieces, in that order."""
    pieces = await _add_pieces(async_session, fanfare.id, *titles)
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    for piece in pieces:
        await _add_item(test_client, fanfare.slug, sid, piece.id)

    return sid, pieces


@pytest.mark.asyncio
async def test_read_follows_setlist_order_first(test_client, async_session, fake_redis):
    """In a setlist, the first piece leads to the next piece of the setlist."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{zulu.id}?setlist={sid}&pos=0"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["previous_id"] is None
    assert data["next_id"] == str(alpha.id)
    assert data["setlist"]["position"] == 0
    assert data["setlist"]["size"] == 2


@pytest.mark.asyncio
async def test_read_follows_setlist_order_last(test_client, async_session, fake_redis):
    """In a setlist, the last piece leads back to the previous one and no further."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{alpha.id}?setlist={sid}&pos=1"
    )
    data = response.json()
    assert data["previous_id"] == str(zulu.id)
    assert data["next_id"] is None


@pytest.mark.asyncio
async def test_read_setlist_duplicate_disambiguated(
    test_client, async_session, fake_redis
):
    """For a piece that appears twice, the position picks which occurrence is read."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    a, b = await _add_pieces(async_session, fanfare.id, "A", "B")
    sid = await _create_setlist(test_client, fanfare.slug, "Spring")
    await _add_item(test_client, fanfare.slug, sid, a.id)
    await _add_item(test_client, fanfare.slug, sid, b.id)
    await _add_item(test_client, fanfare.slug, sid, a.id)

    # third position is the second occurrence of A
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{a.id}?setlist={sid}&pos=2"
    )
    data = response.json()
    assert data["previous_id"] == str(b.id)
    assert data["next_id"] is None


@pytest.mark.asyncio
async def test_read_setlist_invalid_falls_back(test_client, async_session, fake_redis):
    """An unknown setlist is ignored, and the reader follows the library order."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    caravan, pata = await _add_pieces(async_session, fanfare.id, "Caravan", "Pata Pata")
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{caravan.id}?setlist={uuid7()}&pos=0"
    )
    data = response.json()
    assert "setlist" not in data
    assert data["next_id"] == str(pata.id)


@pytest.mark.asyncio
async def test_read_setlist_pos_out_of_range(test_client, async_session, fake_redis):
    """A position past the end of the setlist is ignored."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{zulu.id}?setlist={sid}&pos=9"
    )
    assert "setlist" not in response.json()


@pytest.mark.asyncio
async def test_read_setlist_pos_negative(test_client, async_session, fake_redis):
    """A negative position in the setlist is ignored."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{zulu.id}?setlist={sid}&pos=-1"
    )
    assert "setlist" not in response.json()


@pytest.mark.asyncio
async def test_read_setlist_piece_mismatch(test_client, async_session, fake_redis):
    """A position that holds another piece is ignored."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    # pos 1 is Alpha, but we ask for Zulu -> mismatch -> fallback
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{zulu.id}?setlist={sid}&pos=1"
    )
    assert "setlist" not in response.json()


@pytest.mark.asyncio
async def test_read_setlist_without_pos(test_client, async_session, fake_redis):
    """A setlist given without a position is ignored."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    sid, (zulu, alpha) = await _setlist_with(
        test_client, async_session, fanfare, "Zulu", "Alpha"
    )
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{zulu.id}?setlist={sid}"
    )
    assert "setlist" not in response.json()


@pytest.mark.asyncio
async def test_read_setlist_other_fanfare_falls_back(
    test_client, async_session, fake_redis
):
    """A setlist of another band is ignored when reading a piece."""
    fanfare, _, _ = await _setup_member(async_session, fake_redis, test_client)
    (caravan,) = await _add_pieces(async_session, fanfare.id, "Caravan")
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    foreign = Setlist(fanfare_id=other.id, name="Foreign")
    async_session.add(foreign)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/{caravan.id}?setlist={foreign.id}&pos=0"
    )
    assert "setlist" not in response.json()


@pytest.mark.asyncio
async def test_a_new_setlist_is_announced_to_the_band(
    test_client, async_session, fake_redis, held_at_once
):
    """A setlist created or copied tells the band, but not the board member
    who made it."""
    fanfare, user, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    with patch.object(
        held_notifications, "notify_library_change", new=AsyncMock()
    ) as notify:
        sid = await _create_setlist(test_client, fanfare.slug, "Spring Concert")
        copy = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/setlists/{sid}/duplicate",
            json={"name": "Summer Concert"},
        )

    sent = [call.args[1:] for call in notify.await_args_list]
    copy_id = copy.json()["id"]
    assert sent == [
        (
            SETLIST_CREATED,
            fanfare.id,
            f"partitions/setlists/{sid}",
            "Spring Concert",
            user.id,
        ),
        (
            SETLIST_CREATED,
            fanfare.id,
            f"partitions/setlists/{copy_id}",
            "Summer Concert",
            user.id,
        ),
    ]
