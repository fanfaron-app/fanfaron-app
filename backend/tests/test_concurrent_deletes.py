"""Reads that a delete from another request lands in the middle of.

Each test deletes a row from a connection of its own while a request is
between two of its statements. PostgreSQL runs in READ COMMITTED, so each
statement of a request sees the rows committed when it starts.
"""

import pytest
from sqlalchemy import create_engine, delete, event
from sqlmodel import col

from fanfaron.models import EventSetlist, Musician, Piece, Setlist, SetlistItem
from fanfaron.models.event import Event
from tests.factories import EventFactory, PieceFactory
from tests.helpers import setup_member


@pytest.fixture
def delete_midway(db_engine, db_url):
    """Delete rows while a request runs, then return whether it happened.

    `arm(statement, after=...)` runs the delete before the first statement
    that follows one containing `after`. `arm(statement, before=...)` runs it
    before the first statement containing `before`. The delete commits on a
    connection of its own, as another request would.
    """
    deleter = create_engine(
        db_url.replace("+aiosqlite", "").replace("+asyncpg", "+psycopg")
    )
    state = {"seen": False, "done": False}
    listeners = []

    def arm(statement, *, after: str | None = None, before: str | None = None):
        """Set the delete to run at the given point of the next request."""

        def mark(_conn, _cursor, sql, *_args) -> None:
            """Note that the statement to wait for has run."""
            if after is not None and after in sql:
                state["seen"] = True

        def run(_conn, _cursor, sql, *_args) -> None:
            """Run the delete once, at the point asked for."""
            due = state["seen"] if after is not None else before in sql
            if due and not state["done"]:
                state["done"] = True
                with deleter.begin() as connection:
                    connection.execute(statement)

        for name, listener in (
            ("after_cursor_execute", mark),
            ("before_cursor_execute", run),
        ):
            event.listen(db_engine.sync_engine, name, listener)
            listeners.append((name, listener))

        return state

    yield arm
    for name, listener in listeners:
        event.remove(db_engine.sync_engine, name, listener)

    deleter.dispose()


async def _setlist_with_tune(session, fanfare_id):
    """A setlist with one tune of 3 minutes, and that tune."""
    piece = PieceFactory(fanfare_id=fanfare_id, title="Tune", duration_seconds=180)
    setlist = Setlist(fanfare_id=fanfare_id, name="Set")
    session.add_all([piece, setlist])
    await session.commit()

    session.add(SetlistItem(setlist_id=setlist.id, piece_id=piece.id))
    await session.commit()
    return setlist, piece


async def test_list_setlists_while_a_tune_is_deleted(
    api_client, async_session, fake_redis, delete_midway
):
    """A tune deleted while the setlists are read is counted with its piece.

    The tunes and their pieces come in one statement, so the delete lands
    after the read: nothing runs between the two any more.
    """
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    _, piece = await _setlist_with_tune(async_session, fanfare.id)
    delete_midway(
        delete(Piece).where(col(Piece.id) == piece.id), after="FROM setlist_item"
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/setlists")

    assert response.status_code == 200
    assert response.json()[0]["tune_count"] == 1
    assert response.json()[0]["duration_seconds"] == 180


async def test_event_page_while_a_tune_of_its_setlist_is_deleted(
    api_client, async_session, fake_redis, delete_midway
):
    """A tune deleted once the event's setlist is read still counts on the page."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    setlist, piece = await _setlist_with_tune(async_session, fanfare.id)
    gig = EventFactory(fanfare_id=fanfare.id)
    async_session.add(gig)
    await async_session.commit()

    async_session.add(EventSetlist(event_id=gig.id, setlist_id=setlist.id))
    await async_session.commit()
    deleted = delete_midway(
        delete(Piece).where(col(Piece.id) == piece.id), after="FROM setlist_item"
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/events/{gig.id}")

    assert response.status_code == 200
    assert deleted["done"]
    assert response.json()["setlists"][0]["tune_count"] == 1


async def test_setlist_page_while_its_event_is_deleted(
    api_client, async_session, fake_redis, delete_midway
):
    """An event deleted while a setlist is read is either listed or not
    counted."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    setlist, _ = await _setlist_with_tune(async_session, fanfare.id)
    gig = EventFactory(fanfare_id=fanfare.id)
    async_session.add(gig)
    await async_session.commit()

    async_session.add(EventSetlist(event_id=gig.id, setlist_id=setlist.id))
    await async_session.commit()
    delete_midway(
        delete(Event).where(col(Event.id) == gig.id), after="FROM event_setlist"
    )

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/setlists/{setlist.id}"
    )

    assert response.status_code == 200
    body = response.json()
    assert body["event_count"] == len(body["events"])


@pytest.mark.parametrize("feed", ["band", "all bands"])
async def test_feed_while_the_reader_is_deleted(
    api_client, async_session, fake_redis, delete_midway, feed
):
    """A feed still answers when the reader's membership is deleted before it
    is marked as seen, as when the band is purged at that moment."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    url = (
        f"/api/fanfare/{fanfare.slug}/activity"
        if feed == "band"
        else "/api/auth/activity"
    )
    deleted = delete_midway(
        delete(Musician).where(col(Musician.id) == musician.id),
        before="UPDATE musician",
    )

    response = await api_client.get(url)

    assert response.status_code == 200
    assert deleted["done"]
    assert await async_session.get(Musician, musician.id) is None
