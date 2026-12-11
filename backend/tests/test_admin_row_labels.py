from datetime import UTC, date, datetime
from types import SimpleNamespace
from uuid import uuid7

import pytest
from starlette.requests import Request

from fanfaron.admin import AttendanceAdmin, EventAdmin, FanfareAdmin, PieceAdmin
from fanfaron.models import (
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    AttendanceStatus,
    Event,
    EventOrganizer,
    EventSetlist,
    Expense,
    Fanfare,
    Instrument,
    Musician,
    MusicianRole,
    Piece,
    PieceArranger,
    Pupitre,
    Setlist,
    SetlistItem,
    User,
)
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    MusicianFactory,
    PieceArrangerFactory,
    PieceFactory,
    UserFactory,
)

CARNIVAL = datetime(2027, 2, 14, 15, tzinfo=UTC)
CARNIVAL_ID = uuid7()


@pytest.fixture
async def band(async_session):
    """A band with one musician, one event and the musician's answer."""
    user = UserFactory(name="Nadia")
    fanfare = FanfareFactory(name="Les Cuivres")
    async_session.add_all([user, fanfare])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id, name="Carnaval", start_date=CARNIVAL)
    async_session.add_all([musician, event])
    await async_session.commit()
    attendance = AttendanceFactory(event_id=event.id, musician_id=musician.id)
    async_session.add(attendance)
    await async_session.commit()
    return SimpleNamespace(fanfare=fanfare, event=event, musician=musician)


async def test_a_piece_page_lists_its_setlists_and_arrangers_by_name(
    band, async_session, db_session_maker
):
    """The page of a piece shows the setlists it is in and who arranged it."""
    piece = PieceFactory(fanfare_id=band.fanfare.id, title="Tico Tico")
    setlist = Setlist(fanfare_id=band.fanfare.id, name="Parade")
    async_session.add_all([piece, setlist])
    await async_session.commit()
    musician = band.musician
    async_session.add_all(
        [
            SetlistItem(setlist_id=setlist.id, piece_id=piece.id),
            PieceArrangerFactory(piece_id=piece.id, musician_id=musician.id),
        ]
    )
    await async_session.commit()

    query = PieceAdmin().details_query(_request(piece.id))
    async with db_session_maker() as session:
        loaded_piece = (await session.execute(query)).scalar_one()

    assert [str(item) for item in loaded_piece.setlist_items] == ["Parade · Tico Tico"]
    assert [str(arranger) for arranger in loaded_piece.arrangers] == ["Nadia"]


def _request(pk=None):
    """A backoffice request, for the row `pk` when given."""
    return Request(
        {"type": "http", "path_params": {"pk": str(pk)} if pk else {}, "headers": []}
    )


async def test_a_band_page_lists_its_musicians_by_name(band, db_session_maker):
    """The page of a band loads the names its musicians are shown by."""
    query = FanfareAdmin().details_query(_request(band.fanfare.id))
    async with db_session_maker() as session:
        fanfare = (await session.execute(query)).scalar_one()

    assert [str(musician) for musician in fanfare.musicians] == ["Nadia · Les Cuivres"]


async def test_an_event_page_lists_who_answered(band, db_session_maker):
    """The page of an event shows each answer with the musician's name."""
    query = EventAdmin().details_query(_request(band.event.id))
    async with db_session_maker() as session:
        event = (await session.execute(query)).scalar_one()

    assert [str(answer) for answer in event.attendances] == [
        "Nadia · Carnaval · 2027-02-14 · PRESENT"
    ]


async def test_the_answers_list_shows_musicians_by_name(band, db_session_maker):
    """The list of answers loads the names of the musicians it shows."""
    query = AttendanceAdmin().list_query(_request())
    async with db_session_maker() as session:
        answers = (await session.execute(query)).scalars().all()

    assert [str(answer.musician) for answer in answers] == ["Nadia · Les Cuivres"]


def test_labels_without_their_relations():
    """Without the related rows, a label falls back on its own columns."""
    musician = Musician(id=CARNIVAL_ID, role=MusicianRole.BOARD)
    pupitre = Pupitre(minimum_required=2, instrument_id=CARNIVAL_ID)

    assert str(musician) == f"BOARD {CARNIVAL_ID}"
    assert str(Attendance(status=AttendanceStatus.ABSENT)) == "ABSENT"
    assert str(EventOrganizer(musician_id=CARNIVAL_ID)) == str(CARNIVAL_ID)
    assert str(pupitre) == f"2 × {CARNIVAL_ID}"
    assert str(EventSetlist(setlist_id=CARNIVAL_ID)) == str(CARNIVAL_ID)
    assert str(SetlistItem(piece_id=CARNIVAL_ID)) == str(CARNIVAL_ID)
    assert str(PieceArranger(musician_id=CARNIVAL_ID)) == str(CARNIVAL_ID)


def test_labels_with_their_relations():
    """With the related rows at hand, a label shows them."""
    user = User(name="Nadia")
    musician = Musician(user=user, fanfare=Fanfare(name="Les Cuivres"))
    event = Event(name="Carnaval", start_date=CARNIVAL)
    trumpet = Instrument(kind="TRUMPET")
    receipt = AnnouncementReadReceipt(
        musician=musician,
        announcement=Announcement(title="Parade", content="Meet at 3"),
        read_at=CARNIVAL,
    )

    assert str(EventOrganizer(musician=musician, event=event)) == (
        "Nadia · Carnaval · 2027-02-14"
    )
    assert str(receipt) == "Nadia · Parade · 2027-02-14 16:00"
    assert str(Pupitre(minimum_required=2, instrument=trumpet)) == f"2 × {trumpet}"
    assert str(EventSetlist(setlist=Setlist(name="Parade"))) == "Parade"
    assert str(EventSetlist(event=event, setlist=Setlist(name="Parade"))) == (
        "Carnaval · 2027-02-14 · Parade"
    )
    assert str(SetlistItem(setlist=Setlist(name="Parade"), piece_id=CARNIVAL_ID)) == (
        f"Parade · {CARNIVAL_ID}"
    )
    item = SetlistItem(setlist=Setlist(name="Parade"), piece=Piece(title="Tico Tico"))
    assert str(item) == "Parade · Tico Tico"
    assert str(PieceArranger(musician=musician)) == "Nadia · Les Cuivres"
    assert str(PieceArranger(name="Bernard")) == "Bernard"


@pytest.mark.parametrize(
    ("spent_on", "event", "text"),
    [
        (date(2027, 2, 1), None, "12.50€ · 2027-02-01"),
        (
            None,
            Event(start_date=datetime(2027, 1, 9, 20, tzinfo=UTC)),
            "12.50€ · 2027-01-09",
        ),
        (None, None, "12.50€ · 2027-02-14"),
    ],
)
def test_an_expense_shows_its_day(spent_on, event, text):
    """The day of the purchase, else of the event, else of the claim."""
    expense = Expense(amount=1250, spent_on=spent_on, created_at=CARNIVAL)
    if event:
        expense.event = event

    assert str(expense) == text


def test_an_empty_name_is_left_out():
    """A related row with no text adds no separator."""
    musician = Musician(id=CARNIVAL_ID, role=MusicianRole.MEMBER, user=User(name=""))

    assert str(musician) == f"MEMBER {CARNIVAL_ID}"


def test_a_naive_time_is_utc():
    """A time without a zone is UTC, as the database stores it."""
    receipt = AnnouncementReadReceipt(read_at=datetime(2027, 2, 14, 23, 30))

    assert str(receipt) == "2027-02-15 00:30"
