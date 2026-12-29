import asyncio
import io
import json
import zipfile
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import (
    AnnouncementAttachment,
    BandExport,
    BandExportStatus,
    Diet,
    EventAttachment,
    EventSetlist,
    ExpenseCategory,
    Fanfare,
    GarmentCut,
    GarmentSize,
    Invoice,
    InvoiceKind,
    Musician,
    MusicianRole,
    PartInstrumentLink,
    Setlist,
    SetlistItem,
    User,
)
from fanfaron.services import band_export
from fanfaron.services.band_export import (
    GIVEN_UP_AFTER,
    KEPT_FOR,
    TooSoon,
    archive_name,
    band_data,
    export_ready_mail,
    given_up,
    latest_export,
    prepare_export,
    purge_exports,
    readme,
    request_export,
)
from fanfaron.services.storage import private_files, public_files
from tests.factories import (
    AnnouncementFactory,
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseAttachmentFactory,
    ExpenseFactory,
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    PartFactory,
    PieceArrangerFactory,
    PieceAttachmentFactory,
    PieceFactory,
    PupitreFactory,
    UserFactory,
)

NOW = datetime(2027, 3, 10, 9, 30, tzinfo=UTC)


async def _member(
    session: AsyncSession, fanfare: Fanfare, name: str, phone: str, **fields
) -> tuple[User, Musician]:
    """A member of the band, with an account of their own."""
    user = UserFactory(
        name=name,
        phone=phone,
        garment_cut=GarmentCut.UNISEX,
        garment_size=GarmentSize.M,
        diet=Diet.VEGETARIAN,
    )
    session.add(user)
    await session.flush()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, **fields)
    session.add(musician)
    await session.flush()
    return user, musician


async def _band(session: AsyncSession) -> dict:
    """A band with a record of every kind, and the stored files they use."""
    fanfare = FanfareFactory(name="Brass Band", tagline="Loud")
    fanfare.logo = public_files.sync.save(b"logo", "logo-brass.png")
    session.add(fanfare)
    await session.flush()
    trumpet = InstrumentFactory(fanfare_id=fanfare.id, kind="trumpet", position=0)
    session.add(trumpet)
    await session.flush()
    session.add(PupitreFactory(fanfare_id=fanfare.id, instrument_id=trumpet.id))
    category = ExpenseCategory(fanfare_id=fanfare.id, name="Travel", rate=50)
    session.add(category)

    alice, board = await _member(
        session,
        fanfare,
        "Alice",
        "+33612345678",
        role=MusicianRole.BOARD,
        primary_instrument_id=trumpet.id,
    )
    _, gone = await _member(
        session, fanfare, "Bob", "+33612345679", left_at=NOW - timedelta(30)
    )
    carol = UserFactory(name="Carol")
    session.add(carol)
    await session.flush()
    session.add(InvitationFactory(user_id=carol.id, fanfare_id=fanfare.id))

    event = EventFactory(
        fanfare_id=fanfare.id,
        name="Carnival",
        start_date=datetime(2027, 2, 14, 13, tzinfo=UTC),
        private_notes="Board only",
    )
    quiet = EventFactory(fanfare_id=fanfare.id, name="Rehearsal")
    session.add_all([event, quiet])
    await session.flush()
    session.add(
        AttendanceFactory(event_id=event.id, musician_id=board.id, comment="Late")
    )
    session.add(EventOrganizerFactory(event_id=event.id, musician_id=board.id))
    session.add(
        EventAttachment(
            event_id=event.id,
            filename=private_files.sync.save(b"map", "event-map.png"),
            original_name="map.png",
            content_type="image/png",
        )
    )

    piece = PieceFactory(
        fanfare_id=fanfare.id, title="AC/DC: Thunder?", duration_seconds=270
    )
    twin = PieceFactory(fanfare_id=fanfare.id, title="AC/DC: Thunder?")
    session.add_all([piece, twin])
    await session.flush()
    first = PartFactory(
        piece_id=piece.id,
        filename=private_files.sync.save(b"%PDF one", "part-one.pdf"),
        original_name="Trumpet.pdf",
        label="Trumpet 1",
        created_at=NOW - timedelta(2),
    )
    second = PartFactory(
        piece_id=piece.id,
        filename=private_files.sync.save(b"%PDF two", "part-two.pdf"),
        original_name="trumpet.pdf",
        created_at=NOW - timedelta(1),
    )
    session.add_all([first, second])
    await session.flush()
    session.add(PartInstrumentLink(part_id=first.id, instrument_id=trumpet.id))
    session.add(PieceArrangerFactory(piece_id=piece.id, name="Someone"))
    session.add(
        PieceAttachmentFactory(
            piece_id=piece.id,
            filename=private_files.sync.save(b"score", "piece-score.mscz"),
            original_name="score.mscz",
        )
    )
    setlist = Setlist(fanfare_id=fanfare.id, name="Summer")
    session.add(setlist)
    await session.flush()
    session.add(SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=0))
    session.add(EventSetlist(event_id=event.id, setlist_id=setlist.id, position=0))

    news = AnnouncementFactory(fanfare_id=fanfare.id, author_id=board.id, title="News")
    plain = AnnouncementFactory(fanfare_id=fanfare.id, author_id=board.id)
    session.add_all([news, plain])
    await session.flush()
    session.add(
        AnnouncementAttachment(
            announcement_id=news.id,
            filename=private_files.sync.save(b"text", "news-notes.txt"),
            original_name="notes.txt",
            content_type="text/plain",
        )
    )

    expense = ExpenseFactory(
        fanfare_id=fanfare.id,
        musician_id=board.id,
        event_id=event.id,
        category_id=category.id,
    )
    unreceipted = ExpenseFactory(fanfare_id=fanfare.id, musician_id=board.id)
    session.add_all([expense, unreceipted])
    await session.flush()
    session.add(
        ExpenseAttachmentFactory(
            expense_id=expense.id,
            filename=private_files.sync.save(b"receipt", "expense-receipt.jpg"),
            original_name="ticket.jpg",
        )
    )
    # A receipt whose file is gone from the storage: the archive leaves it out.
    session.add(
        ExpenseAttachmentFactory(
            expense_id=expense.id, filename="gone.jpg", original_name="gone.jpg"
        )
    )
    session.add_all(
        [
            Invoice(
                kind=InvoiceKind.INVOICE,
                fanfare_id=fanfare.id,
                band_name=fanfare.name,
                number="I-00001",
                issued_at=NOW - timedelta(60),
                amount_cents=600,
                pdf_key=private_files.sync.save(b"%PDF invoice", "invoice-1.pdf"),
            ),
            Invoice(
                kind=InvoiceKind.CREDIT_NOTE,
                fanfare_id=fanfare.id,
                band_name=fanfare.name,
                number="C-00001",
                issued_at=NOW - timedelta(50),
                amount_cents=600,
            ),
            Invoice(
                kind=InvoiceKind.INVOICE,
                fanfare_id=fanfare.id,
                band_name=fanfare.name,
                amount_cents=600,
            ),
        ]
    )
    await session.commit()
    return {
        "fanfare": fanfare,
        "alice": alice,
        "board": board,
        "gone": gone,
        "event": event,
        "piece": piece,
        "trumpet": trumpet,
        "setlist": setlist,
    }


async def _other_band(session: AsyncSession) -> dict:
    """A second band with a member and a record of each kind that holds
    personal data or a file."""
    fanfare = FanfareFactory(name="Other Band")
    session.add(fanfare)
    await session.flush()
    _, member = await _member(session, fanfare, "Olga", "+33698765432")
    event = EventFactory(fanfare_id=fanfare.id, name="Other parade")
    piece = PieceFactory(fanfare_id=fanfare.id, title="Other tune")
    session.add_all([event, piece])
    await session.flush()
    attendance = AttendanceFactory(event_id=event.id, musician_id=member.id)
    part = PartFactory(
        piece_id=piece.id,
        filename=private_files.sync.save(b"%PDF other part", "other-part.pdf"),
    )
    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=member.id)
    expense = ExpenseFactory(fanfare_id=fanfare.id, musician_id=member.id)
    session.add_all([attendance, part, announcement, expense])
    await session.flush()
    receipt = ExpenseAttachmentFactory(
        expense_id=expense.id,
        filename=private_files.sync.save(b"other receipt", "other-receipt.jpg"),
    )
    invoice = Invoice(
        kind=InvoiceKind.INVOICE,
        fanfare_id=fanfare.id,
        band_name=fanfare.name,
        number="I-00002",
        issued_at=NOW - timedelta(60),
        amount_cents=600,
        pdf_key=private_files.sync.save(b"%PDF other invoice", "other-invoice.pdf"),
    )
    session.add_all([receipt, invoice])
    await session.commit()
    return {
        "ids": [
            fanfare.id,
            member.id,
            event.id,
            piece.id,
            part.id,
            announcement.id,
            expense.id,
            receipt.id,
            invoice.id,
        ],
        "texts": ["Olga", "+33698765432", "Other parade", "Other tune", "I-00002"],
        "keys": [part.filename, receipt.filename, invoice.pdf_key],
        "contents": [b"%PDF other part", b"other receipt", b"%PDF other invoice"],
    }


async def test_another_band_stays_out_of_the_data(async_session):
    """No id, text or file of another band is in the data."""
    band = await _band(async_session)
    other = await _other_band(async_session)

    data, files = await band_data(async_session, band["fanfare"], NOW)

    text = json.dumps(data)
    for leaked in [*map(str, other["ids"]), *other["texts"]]:
        assert leaked not in text

    assert not {item.key for item in files} & set(other["keys"])


async def test_the_data_holds_every_record_of_the_band(async_session):
    """Each kind of record is in the data, linked by ids."""
    band = await _band(async_session)

    data, _files = await band_data(async_session, band["fanfare"], NOW)

    assert data["format"] == "fanfaron-band-export"
    assert data["version"] == 1
    assert data["exported_at"] == NOW.isoformat()
    assert data["band"]["name"] == "Brass Band"
    assert data["band"]["tagline"] == "Loud"
    assert data["band"]["logo"] == "logo.png"
    assert data["band"]["features"]["events"] is True
    assert data["instruments"] == [
        {
            "id": str(band["trumpet"].id),
            "kind": "trumpet",
            "position": 0,
            "on_line_up": True,
        }
    ]
    assert data["sections"] == [
        {"instrument_id": str(band["trumpet"].id), "minimum": 1}
    ]
    assert [row["name"] for row in data["expense_categories"]] == ["Travel"]
    event = next(row for row in data["events"] if row["name"] == "Carnival")
    assert event["private_notes"] == "Board only"
    assert event["organizer_ids"] == [str(band["board"].id)]
    assert event["setlist_ids"] == [str(band["setlist"].id)]
    assert event["attendances"][0]["musician_id"] == str(band["board"].id)
    assert event["attendances"][0]["comment"] == "Late"
    assert event["attachments"][0]["path"] == "events/2027-02-14 Carnival/map.png"
    assert data["setlists"][0]["piece_ids"] == [str(band["piece"].id)]
    assert data["announcements"][1]["attachments"] == []
    expense = data["expenses"][0]
    assert expense["amount_cents"] == 5000
    assert expense["event_id"] == str(band["event"].id)
    assert expense["receipts"][0]["name"] == "ticket.jpg"
    assert data["expenses"][1]["receipts"] == []
    assert [row["number"] for row in data["invoices"]] == ["I-00001", "C-00001"]
    assert data["invoices"][0]["path"] == "invoices/I-00001.pdf"
    assert data["invoices"][1]["path"] is None


async def test_members_show_what_the_board_sees(async_session):
    """A member's contact details and logistics are in, a member who left keeps
    only a name, and an invitation never accepted is left out."""
    band = await _band(async_session)

    data, _files = await band_data(async_session, band["fanfare"], NOW)

    alice, bob = data["members"]
    assert alice["name"] == "Alice"
    assert alice["role"] == "BOARD"
    assert alice["instrument_id"] == str(band["trumpet"].id)
    assert alice["email"] == band["alice"].email
    assert alice["phone"] == "+33612345678"
    assert (alice["garment_cut"], alice["garment_size"], alice["diet"]) == (
        "UNISEX",
        "M",
        "VEGETARIAN",
    )
    assert bob == {"id": str(band["gone"].id), "name": "Bob"}


async def test_two_files_or_folders_never_share_a_path(async_session):
    """Names that clash, even by case, get a number. Characters a file system
    refuses are replaced."""
    band = await _band(async_session)

    data, files = await band_data(async_session, band["fanfare"], NOW)

    first, second = data["pieces"]
    assert [part["path"] for part in first["parts"]] == [
        "pieces/AC_DC_ Thunder_/Trumpet.pdf",
        "pieces/AC_DC_ Thunder_/trumpet (2).pdf",
    ]
    assert first["parts"][0]["instrument_ids"] == [str(band["trumpet"].id)]
    assert first["arrangers"] == [{"musician_id": None, "name": "Someone"}]
    assert first["duration_seconds"] == 270
    assert second["duration_seconds"] is None
    assert first["attachments"][0]["path"] == (
        "pieces/AC_DC_ Thunder_/attachments/score.mscz"
    )
    assert second["parts"] == []
    paths = [item.path for item in files]
    assert len(paths) == len(set(paths))


def test_a_name_is_cleaned_for_every_file_system():
    """Separators and control characters go, leading dots too, and the name is
    cut. An empty name falls back."""
    assert band_export._safe("../a\\b\x00c", "x") == "_a_b_c"
    assert band_export._safe(" .. ", "fallback") == "fallback"
    assert band_export._safe("a" * 300, "x") == "a" * 100
    assert band_export._safe("b" * 300 + ".pdf", "x") == "b" * 96 + ".pdf"
    assert band_export._safe("score." + "c" * 20, "x") == "score." + "c" * 20
    assert band_export._safe("final...", "x") == "final"
    assert band_export._safe("CON.txt", "x") == "_CON.txt"
    assert band_export._safe("nul", "x") == "_nul"


async def test_preparing_stores_the_archive_and_tells_who_asked(
    async_session, monkeypatch
):
    """The archive holds the texts and the files of the band, and nothing of
    another band. Who asked gets a mail and a push notification."""
    band = await _band(async_session)
    other = await _other_band(async_session)
    mails, pushes = [], []

    async def keep_mail(to, mail):
        """Keep the mail."""
        mails.append((to, mail))
        return True

    async def keep_push(_session, musician_ids, *_args, page=None, **_kwargs):
        """Keep who is notified, and the page a tap opens."""
        pushes.append((musician_ids, page))

    monkeypatch.setattr(band_export, "send_mail", keep_mail)
    monkeypatch.setattr(band_export, "notify_musicians", keep_push)
    export = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()

    await prepare_export(async_session, export.id, NOW)

    await async_session.refresh(export)
    assert export.status is BandExportStatus.READY
    assert export.ready_at is not None
    assert export.expires_at == export.ready_at + KEPT_FOR
    assert export.filename == (
        f"band-exports/{export.id}/fanfaron-{band['fanfare'].slug}-2027-03-10.zip"
    )
    with private_files.sync.open(export.filename) as handle:
        content = handle.read()

    assert export.size == len(content)
    archive = zipfile.ZipFile(io.BytesIO(content))
    names = archive.namelist()
    assert names[:3] == ["README.txt", "fanfare.json", "agenda.ics"]
    assert archive.read("pieces/AC_DC_ Thunder_/Trumpet.pdf") == b"%PDF one"
    assert archive.read("logo.png") == b"logo"
    assert archive.read("invoices/I-00001.pdf") == b"%PDF invoice"
    assert not any(name.endswith("gone.jpg") for name in names)
    data = json.loads(archive.read("fanfare.json"))
    assert data["band"]["slug"] == band["fanfare"].slug
    assert b"Carnival" in archive.read("agenda.ics")
    assert archive.getinfo("fanfare.json").compress_type == zipfile.ZIP_DEFLATED
    assert archive.getinfo("logo.png").compress_type == zipfile.ZIP_STORED
    notes = data["announcements"][0]["attachments"][0]["path"]
    assert archive.getinfo(notes).compress_type == zipfile.ZIP_DEFLATED
    for name in names:
        content = archive.read(name)
        assert content not in other["contents"]
        assert not any(text.encode() in content for text in other["texts"])

    assert [to for to, _mail in mails] == [band["alice"].email]
    assert "Brass Band" in mails[0][1].subject
    assert pushes == [([band["board"].id], "settings/exports")]


async def test_a_phone_only_account_gets_no_mail(async_session, monkeypatch):
    """Without an address, who asked only gets the push notification."""
    band = await _band(async_session)
    band["alice"].email = None
    await async_session.commit()
    mails, pushes = [], []

    async def keep_mail(to, mail):
        """Keep the mail."""
        mails.append(to)
        return True

    async def keep_push(_session, musician_ids, *_args, **_kwargs):
        """Keep who is notified."""
        pushes.append(musician_ids)

    monkeypatch.setattr(band_export, "send_mail", keep_mail)
    monkeypatch.setattr(band_export, "notify_musicians", keep_push)
    export = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()

    await prepare_export(async_session, export.id, NOW)

    assert mails == []
    assert pushes == [[band["board"].id]]


async def test_nobody_is_told_when_the_account_is_gone(async_session, monkeypatch):
    """The export of an account closed since is prepared, in English, and
    nobody is told."""
    band = await _band(async_session)
    export = BandExport(fanfare_id=band["fanfare"].id, created_at=NOW)
    async_session.add(export)
    await async_session.commit()

    async def fail(*_args, **_kwargs):
        """Nobody is to be told."""
        raise AssertionError

    monkeypatch.setattr(band_export, "send_mail", fail)
    monkeypatch.setattr(band_export, "notify_musicians", fail)

    await prepare_export(async_session, export.id, NOW)

    await async_session.refresh(export)
    assert export.status is BandExportStatus.READY
    with private_files.sync.open(export.filename) as handle:
        archive = zipfile.ZipFile(io.BytesIO(handle.read()))

    assert archive.read("README.txt").startswith(b"This archive holds")


async def test_a_failure_leaves_the_export_failed(async_session, monkeypatch, caplog):
    """An error while preparing is logged, and the export fails."""
    band = await _band(async_session)
    export = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()

    async def broken(*_args):
        """The data cannot be read."""
        raise RuntimeError

    monkeypatch.setattr(band_export, "band_data", broken)

    await prepare_export(async_session, export.id, NOW)

    await async_session.refresh(export)
    assert export.status is BandExportStatus.FAILED
    assert export.filename is not None
    assert "failed" in caplog.text


async def test_a_cancelled_job_leaves_the_export_failed(async_session, monkeypatch):
    """A job stopped by its time limit or by the worker shutting down still
    marks the export failed, then lets the cancellation through."""
    band = await _band(async_session)
    export = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()

    async def stopped(*_args):
        """The job is cancelled."""
        raise asyncio.CancelledError

    monkeypatch.setattr(band_export, "band_data", stopped)

    with pytest.raises(asyncio.CancelledError):
        await prepare_export(async_session, export.id, NOW)

    await async_session.refresh(export)
    assert export.status is BandExportStatus.FAILED


async def test_a_part_cannot_take_the_name_of_the_attachments_folder(async_session):
    """A part named like the folder of the attachments gets a number."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    piece = PieceFactory(fanfare_id=fanfare.id, title="Song")
    async_session.add(piece)
    await async_session.flush()
    async_session.add(PartFactory(piece_id=piece.id, original_name="attachments"))
    async_session.add(
        PieceAttachmentFactory(piece_id=piece.id, original_name="score.mscz")
    )
    await async_session.commit()

    data, _files = await band_data(async_session, fanfare, NOW)

    piece_data = data["pieces"][0]
    assert piece_data["parts"][0]["path"] == "pieces/Song/attachments (2)"
    assert piece_data["attachments"][0]["path"] == "pieces/Song/attachments/score.mscz"


async def test_only_an_export_being_prepared_is_prepared(async_session):
    """An export already done, an unknown one, or one whose band is gone, is
    left as it is."""
    band = await _band(async_session)
    done = BandExport(
        fanfare_id=band["fanfare"].id, status=BandExportStatus.EXPIRED, created_at=NOW
    )
    async_session.add(done)
    await async_session.commit()

    await prepare_export(async_session, done.id, NOW)
    await prepare_export(async_session, BandExport().id, NOW)

    await async_session.refresh(done)
    assert done.status is BandExportStatus.EXPIRED


async def test_a_band_is_exported_once_a_day(async_session):
    """A second export the same day in France is refused until midnight there.
    The next day, it is taken."""
    band = await _band(async_session)
    first = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()

    with pytest.raises(TooSoon) as refusal:
        await request_export(async_session, band["fanfare"], band["alice"], NOW)

    # 9:30 UTC is 10:30 in Paris in March: 13 h 30 to midnight.
    assert refusal.value.retry_after == 13 * 3600 + 30 * 60
    tomorrow = NOW + timedelta(days=1)
    second = await request_export(
        async_session, band["fanfare"], band["alice"], tomorrow
    )
    assert second.id != first.id
    assert (await latest_export(async_session, band["fanfare"].id)) is second


async def test_an_export_its_worker_gave_up_on_does_not_block(async_session):
    """An export still being prepared an hour later failed: the board asks
    again the same day, and the old one is recorded as failed."""
    band = await _band(async_session)
    stuck = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    await async_session.commit()
    later = NOW + GIVEN_UP_AFTER

    assert given_up(stuck, later)
    again = await request_export(async_session, band["fanfare"], band["alice"], later)

    assert again.id != stuck.id
    assert stuck.status is BandExportStatus.FAILED


async def test_a_failed_export_can_be_asked_again(async_session):
    """The day's export failed: the board asks again the same day."""
    band = await _band(async_session)
    first = await request_export(async_session, band["fanfare"], band["alice"], NOW)
    first.status = BandExportStatus.FAILED
    await async_session.commit()

    again = await request_export(
        async_session, band["fanfare"], band["alice"], NOW + timedelta(minutes=5)
    )

    assert again.status is BandExportStatus.PREPARING


async def test_purging_deletes_the_archives_past_their_days(async_session):
    """An archive past its days is deleted and its export expires. An export
    stuck being prepared fails. The others stay."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    old_key = private_files.sync.save(b"zip", "band-exports/old/a.zip")
    old = BandExport(
        fanfare_id=fanfare.id,
        status=BandExportStatus.READY,
        filename=old_key,
        expires_at=NOW - timedelta(minutes=1),
        created_at=NOW - KEPT_FOR,
    )
    fresh = BandExport(
        fanfare_id=fanfare.id,
        status=BandExportStatus.READY,
        filename=private_files.sync.save(b"zip", "band-exports/fresh/a.zip"),
        expires_at=NOW + timedelta(days=1),
        created_at=NOW,
    )
    stuck = BandExport(
        fanfare_id=fanfare.id,
        created_at=NOW - GIVEN_UP_AFTER - timedelta(1),
        filename=private_files.sync.save(b"half", "band-exports/stuck/a.zip"),
    )
    running = BandExport(fanfare_id=fanfare.id, created_at=NOW)
    async_session.add_all([old, fresh, stuck, running])
    await async_session.commit()

    assert await purge_exports(async_session, NOW) == 1

    states = {
        row.id: (row.status, row.filename)
        for row in (await async_session.execute(select(BandExport))).scalars()
    }
    assert states[old.id] == (BandExportStatus.EXPIRED, None)
    assert states[fresh.id][0] is BandExportStatus.READY
    assert states[stuck.id] == (BandExportStatus.FAILED, None)
    assert states[running.id][0] is BandExportStatus.PREPARING
    with pytest.raises(FileNotFoundError):
        private_files.sync.open(old_key)


def test_the_readme_is_in_the_language_of_who_asked():
    """The README is translated, with the band and the day."""
    text = readme("Brass Band", date(2027, 3, 10), "fr")

    assert text.startswith("Cette archive contient les données de Brass Band")
    assert "2027" in text
    assert text.endswith("\n")


def test_the_ready_mail_links_to_the_exports_page():
    """The mail gives the last day and the exports page."""
    mail = export_ready_mail("Brass Band", "brass-band", date(2027, 3, 16), "en")

    assert mail.subject == "The export of Brass Band is ready"
    assert "March 16, 2027" in mail.text
    assert "/fanfare/brass-band/settings/exports" in mail.text
    assert mail.html is not None
    assert "/fanfare/brass-band/settings/exports" in mail.html


def test_the_archive_is_named_after_the_band_and_the_day():
    """The file name says which band and which day, in France."""
    fanfare = FanfareFactory(slug="brass-band")

    assert archive_name(fanfare, datetime(2027, 3, 10, 23, 30, tzinfo=UTC)) == (
        "fanfaron-brass-band-2027-03-11.zip"
    )


async def test_an_archive_whose_export_is_gone_is_deleted(async_session):
    """The band was deleted while its archive was built: the archive goes."""
    key = private_files.sync.save(b"zip", "band-exports/gone/a.zip")

    assert (
        await band_export._record_ready(async_session, BandExport().id, key, 3) is None
    )
    with pytest.raises(FileNotFoundError):
        private_files.sync.open(key)


async def test_an_archive_of_an_export_given_up_on_is_deleted(async_session):
    """The board asked again meanwhile: the late archive is not offered."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    export = BandExport(
        fanfare_id=fanfare.id, status=BandExportStatus.FAILED, created_at=NOW
    )
    async_session.add(export)
    await async_session.commit()
    key = private_files.sync.save(b"zip", "band-exports/late/a.zip")

    assert await band_export._record_ready(async_session, export.id, key, 3) is None
    await async_session.refresh(export)
    assert export.status is BandExportStatus.FAILED
    with pytest.raises(FileNotFoundError):
        private_files.sync.open(key)


async def test_a_failure_after_the_band_is_gone_deletes_the_archive(async_session):
    """Nothing is left to mark failed, so the archive it may have stored goes."""
    key = private_files.sync.save(b"zip", "band-exports/orphan/a.zip")

    await band_export._fail(async_session, BandExport().id, key)

    with pytest.raises(FileNotFoundError):
        private_files.sync.open(key)


async def test_a_failed_purge_keeps_the_archives(async_session, failing_commit):
    """The archives stay when the purge is not saved."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    expired = private_files.sync.save(b"zip", "band-exports/old/a.zip")
    failed = private_files.sync.save(b"half", "band-exports/failed/a.zip")
    async_session.add_all(
        [
            BandExport(
                fanfare_id=fanfare.id,
                status=BandExportStatus.READY,
                filename=expired,
                expires_at=NOW - timedelta(minutes=1),
                created_at=NOW - KEPT_FOR,
            ),
            BandExport(
                fanfare_id=fanfare.id,
                status=BandExportStatus.FAILED,
                filename=failed,
                created_at=NOW,
            ),
        ]
    )
    await async_session.commit()
    failing_commit()

    with pytest.raises(RuntimeError):
        await purge_exports(async_session, NOW)

    assert private_files.sync.size(expired) == 3
    assert private_files.sync.size(failed) == 4
