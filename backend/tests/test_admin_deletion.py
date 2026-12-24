# The billing fixtures come from the service tests, and pytest finds them by
# their names here.
# ruff: noqa: F811
"""What a deletion in the backoffice takes with it."""

from datetime import UTC, date, datetime
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.main import app
from fanfaron.models import (
    AnnouncementAttachment,
    EndReason,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    EventSetlist,
    Expense,
    ExpenseAttachment,
    Fanfare,
    Instrument,
    Musician,
    Part,
    PartInstrumentLink,
    Piece,
    PieceAttachment,
    Setlist,
    SetlistItem,
    Subscription,
    SubscriptionStatus,
    User,
)
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    MusicianFactory,
    PartFactory,
    PieceAttachmentFactory,
    PieceFactory,
    UserFactory,
)
from tests.test_admin_forms import VIEWS
from tests.test_services_billing import (  # noqa: F401
    billing_launched,
    free_band,
    now,
    prices,
    subscribe_debit,
)

# When the repertoire was last changed, before the test.
STAMP = datetime(2026, 1, 1, tzinfo=UTC)

# The backoffice refuses a change sent from another site.
SAME_SITE = {"Origin": "http://test", "Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def backoffice(monkeypatch, db_session_maker):
    """The backoffice, on the test's database."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    for view in VIEWS:
        monkeypatch.setattr(view, "session_maker", db_session_maker)

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def band(db_session_maker, storage_dirs):
    """A band with a logo, an event in a group, a claim and an announcement,
    each with a stored file."""
    fanfare = FanfareFactory(logo="logo.png")
    user = UserFactory(avatar="avatar.png")
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    group = EventGroup(fanfare_id=fanfare.id, name="Tour")
    event = EventFactory(
        fanfare_id=fanfare.id,
        group_id=group.id,
        start_date=datetime(2027, 3, 6, 18, tzinfo=UTC),
    )
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    files = {
        "event": EventAttachment(event_id=event.id, position=0, **_file("event.pdf")),
        "event-group": EventGroupAttachment(
            group_id=group.id, position=0, **_file("group.pdf")
        ),
        "expense": ExpenseAttachment(expense_id=expense.id, **_file("receipt.pdf")),
        "announcement": AnnouncementAttachment(
            announcement_id=announcement.id, position=0, **_file("news.pdf")
        ),
    }
    async with db_session_maker() as session:
        for rows in (
            [fanfare, user],
            [musician, group],
            [event],
            [expense, announcement],
            list(files.values()),
        ):
            session.add_all(rows)
            await session.flush()

        await session.commit()

    for name in ("logo.png", "avatar.png"):
        (storage_dirs.public / name).write_bytes(b"x")

    for attachment in files.values():
        (storage_dirs.private / attachment.filename).write_bytes(b"x")

    return {
        "fanfare": fanfare,
        "user": user,
        "musician": musician,
        "group": group,
        "event": event,
        "expense": expense,
        "announcement": announcement,
        **{f"{kind}-attachment": row for kind, row in files.items()},
    }


def _file(name):
    """The file columns of an attachment named `name`."""
    return {
        "filename": name,
        "original_name": name,
        "content_type": "application/pdf",
    }


def _stored(storage_dirs):
    """The names of every stored file."""
    return {
        path.name
        for directory in (storage_dirs.public, storage_dirs.private)
        for path in directory.iterdir()
    }


async def _delete(backoffice, identity, row):
    """Delete a row from its backoffice list."""
    async with backoffice as client:
        return await client.delete(
            f"/admin/{identity}/delete?pks={row.id}", headers=SAME_SITE
        )


@pytest.mark.parametrize(
    ("identity", "gone"),
    [
        ("event-attachment", "event.pdf"),
        ("event-group-attachment", "group.pdf"),
        ("expense-attachment", "receipt.pdf"),
        ("announcement-attachment", "news.pdf"),
        ("expense", "receipt.pdf"),
        ("announcement", "news.pdf"),
    ],
)
async def test_a_deleted_row_takes_its_file_with_it(
    backoffice, band, storage_dirs, identity, gone
):
    """Deleting an attachment, a claim or an announcement in the backoffice
    deletes its stored file, and only that one."""
    before = _stored(storage_dirs)

    await _delete(backoffice, identity, band[identity])

    assert _stored(storage_dirs) == before - {gone}


async def test_a_deleted_event_is_deleted_as_in_the_app(
    backoffice, band, storage_dirs, db_session_maker
):
    """Deleting an event in the backoffice keeps its claims with the event's
    day, and drops the group it empties. Both their files go."""
    await _delete(backoffice, "event", band["event"])

    async with db_session_maker() as session:
        expense = await session.get_one(Expense, band["expense"].id)
        group = await session.get(EventGroup, band["group"].id)

    assert expense.event_id is None
    assert expense.spent_on == date(2027, 3, 6)
    assert group is None
    assert {"event.pdf", "group.pdf"}.isdisjoint(_stored(storage_dirs))
    assert "receipt.pdf" in _stored(storage_dirs)


async def test_a_deleted_band_is_purged(
    backoffice, band, storage_dirs, db_session_maker
):
    """Deleting a band in the backoffice purges it as its scheduled deletion
    does: its rows, its files and its logo. Its members' accounts stay."""
    await _delete(backoffice, "fanfare", band["fanfare"])

    async with db_session_maker() as session:
        fanfares = (await session.execute(select(Fanfare))).all()
        users = (await session.execute(select(User))).all()

    assert fanfares == []
    assert len(users) == 1
    assert _stored(storage_dirs) == {"avatar.png"}


async def test_a_deleted_band_stops_paying(
    backoffice, free_band, now, mollie_fake, db_session_maker
):
    """Deleting a band in the backoffice ends its subscription first, as when
    the board asks for the deletion: nobody pays for a band that is gone."""
    async with db_session_maker() as session:
        subscription = await subscribe_debit(session, free_band, now)

    await _delete(backoffice, "fanfare", free_band.fanfare)

    async with db_session_maker() as session:
        ended = await session.get_one(Subscription, subscription.id)

    assert ended.status is SubscriptionStatus.ENDED
    assert ended.end_reason is EndReason.BAND_DELETED


@pytest.fixture
async def repertoire(db_session_maker, storage_dirs, band):
    """A piece with two parts and an attachment, in a setlist played at the
    band's event. One part is the only one for an instrument off the
    line-up."""
    fanfare_id = band["fanfare"].id
    piece = PieceFactory(fanfare_id=fanfare_id, updated_at=STAMP)
    on_line_up = InstrumentFactory(fanfare_id=fanfare_id)
    off_line_up = InstrumentFactory(fanfare_id=fanfare_id, on_line_up=False)
    part = PartFactory(piece_id=piece.id, filename="part.pdf")
    other_part = PartFactory(piece_id=piece.id, filename="other-part.pdf")
    attachment = PieceAttachmentFactory(piece_id=piece.id, filename="score.mscz")
    setlist = Setlist(fanfare_id=fanfare_id, name="Carnival")
    async with db_session_maker() as session:
        for rows in (
            [piece, on_line_up, off_line_up, setlist],
            [part, other_part, attachment],
            [
                PartInstrumentLink(part_id=part.id, instrument_id=off_line_up.id),
                PartInstrumentLink(part_id=other_part.id, instrument_id=on_line_up.id),
                SetlistItem(setlist_id=setlist.id, piece_id=piece.id),
                EventSetlist(event_id=band["event"].id, setlist_id=setlist.id),
            ],
        ):
            session.add_all(rows)
            await session.flush()

        await session.commit()

    for row in (part, other_part, attachment):
        (storage_dirs.private / row.filename).write_bytes(b"x")

    return {
        "piece": piece,
        "part": part,
        "other-part": other_part,
        "piece-attachment": attachment,
        "setlist": setlist,
        "on-line-up": on_line_up,
        "off-line-up": off_line_up,
    }


async def _stamp(session_maker, piece):
    """When the piece was last changed, as stored."""
    async with session_maker() as session:
        stamp = (await session.get_one(Piece, piece.id)).updated_at

    return stamp.replace(tzinfo=stamp.tzinfo or UTC)


async def _all(session_maker, model):
    """Every row of a table."""
    async with session_maker() as session:
        return (await session.execute(select(model))).scalars().all()


async def test_a_deleted_attachment_of_a_piece_takes_its_file(
    backoffice, repertoire, storage_dirs, db_session_maker
):
    """Deleting a piece's attachment in the backoffice deletes its file. The
    piece and its parts stay."""
    before = _stored(storage_dirs)

    await _delete(backoffice, "piece-attachment", repertoire["piece-attachment"])

    assert _stored(storage_dirs) == before - {"score.mscz"}
    assert len(await _all(db_session_maker, Part)) == 2
    assert await _stamp(db_session_maker, repertoire["piece"]) > STAMP


async def test_a_deleted_part_drops_the_instrument_only_it_needed(
    backoffice, repertoire, storage_dirs, db_session_maker
):
    """Deleting a part in the backoffice deletes its file, and the instrument
    off the line-up that no other part is written for. The line-up stays."""
    before = _stored(storage_dirs)

    await _delete(backoffice, "part", repertoire["part"])

    instruments = {row.id for row in await _all(db_session_maker, Instrument)}
    assert _stored(storage_dirs) == before - {"part.pdf"}
    assert repertoire["off-line-up"].id not in instruments
    assert repertoire["on-line-up"].id in instruments
    assert await _stamp(db_session_maker, repertoire["piece"]) > STAMP


async def test_the_last_part_of_a_piece_cannot_be_deleted(
    backoffice, repertoire, storage_dirs, db_session_maker
):
    """A piece keeps at least one part, as in the app: deleting its last part
    is refused and says to delete the piece."""
    async with backoffice as client:
        await client.delete(
            f"/admin/part/delete?pks={repertoire['part'].id}", headers=SAME_SITE
        )
        before = _stored(storage_dirs)
        response = await client.delete(
            f"/admin/part/delete?pks={repertoire['other-part'].id}",
            headers=SAME_SITE,
        )

    # The list opens on this address, and shows the error it carries.
    error = parse_qs(urlsplit(response.text).query)["error"]
    assert error == ["This is the only part of its piece. Delete the piece."]
    assert len(await _all(db_session_maker, Part)) == 1
    assert _stored(storage_dirs) == before


async def test_a_deleted_piece_is_deleted_as_in_the_app(
    backoffice, repertoire, storage_dirs, db_session_maker
):
    """Deleting a piece in the backoffice deletes its parts, its attachment
    and their files, and takes it out of its setlist. The setlist stays."""
    await _delete(backoffice, "piece", repertoire["piece"])

    assert await _all(db_session_maker, Piece) == []
    assert await _all(db_session_maker, PieceAttachment) == []
    assert await _all(db_session_maker, SetlistItem) == []
    assert len(await _all(db_session_maker, Setlist)) == 1
    assert {"part.pdf", "other-part.pdf", "score.mscz"}.isdisjoint(
        _stored(storage_dirs)
    )


async def test_a_deleted_setlist_leaves_its_pieces(
    backoffice, repertoire, db_session_maker
):
    """Deleting a setlist in the backoffice takes it out of the event that
    played it. Its pieces stay."""
    response = await _delete(backoffice, "setlist", repertoire["setlist"])

    assert response.status_code == 200
    assert await _all(db_session_maker, Setlist) == []
    assert await _all(db_session_maker, EventSetlist) == []
    assert len(await _all(db_session_maker, Piece)) == 1


@pytest.mark.parametrize("identity", ["user", "musician"])
async def test_people_cannot_be_deleted_in_the_backoffice(
    backoffice, band, db_session_maker, identity
):
    """The backoffice deletes neither an account nor a musician: the app keeps
    their announcements and claims when they leave."""
    response = await _delete(backoffice, identity, band[identity])

    async with db_session_maker() as session:
        musicians = (await session.execute(select(Musician))).all()

    assert response.status_code == 403
    assert len(musicians) == 1


async def test_the_groups_are_listed(backoffice, band):
    """The backoffice lists the event groups with their band."""
    async with backoffice as client:
        response = await client.get("/admin/event-group/list")

    assert "Tour" in response.text
    assert band["fanfare"].name in response.text
