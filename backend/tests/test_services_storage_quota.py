import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    AnnouncementAttachment,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
)
from fanfaron.services.storage_quota import (
    band_quota,
    band_storage,
    ensure_room,
    received,
    storage_overview,
)
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    ExpenseAttachmentFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
    PartFactory,
    PieceAttachmentFactory,
    PieceFactory,
    UserFactory,
)


async def _band_with_files(session: AsyncSession, *sizes: int, **band):
    """A band with one file of each kind, of the sizes given in turn."""
    fanfare = FanfareFactory(**band)
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.flush()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    session.add(musician)
    await session.flush()
    piece = PieceFactory(fanfare_id=fanfare.id)
    event = EventFactory(fanfare_id=fanfare.id)
    group = EventGroup(fanfare_id=fanfare.id, name="Carnival")
    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    expense = ExpenseFactory(fanfare_id=fanfare.id, musician_id=musician.id)
    session.add_all([piece, event, group, announcement, expense])
    await session.flush()
    part, piece_file, event_file, group_file, notice_file, receipt = sizes
    session.add_all(
        [
            PartFactory(piece_id=piece.id, size=part),
            PieceAttachmentFactory(piece_id=piece.id, size=piece_file),
            EventAttachment(
                event_id=event.id,
                filename=f"event-{event.id}.pdf",
                original_name="map.pdf",
                content_type="application/pdf",
                size=event_file,
            ),
            EventGroupAttachment(
                group_id=group.id,
                filename=f"group-{group.id}.pdf",
                original_name="plan.pdf",
                content_type="application/pdf",
                size=group_file,
            ),
            AnnouncementAttachment(
                announcement_id=announcement.id,
                filename=f"announcement-{announcement.id}.pdf",
                original_name="flyer.pdf",
                content_type="application/pdf",
                size=notice_file,
            ),
            ExpenseAttachmentFactory(expense_id=expense.id, size=receipt),
        ]
    )
    await session.commit()
    return fanfare


async def test_a_band_stores_its_parts_and_every_attachment(async_session, monkeypatch):
    """The usage adds the parts and the five kinds of attachments of the band,
    and nothing of another band."""
    monkeypatch.setattr(settings, "band_storage_quota", 252)
    band = await _band_with_files(async_session, 1, 2, 4, 8, 16, 32)
    await _band_with_files(async_session, 100, 100, 100, 100, 100, 100)

    stored = await band_storage(async_session, band)

    assert (stored.files, stored.used, stored.quota) == (6, 63, 252)
    assert stored.share == 0.25


async def test_a_band_without_files_stores_nothing(async_session):
    """A band with no file stores zero bytes."""
    band = FanfareFactory()
    async_session.add(band)
    await async_session.commit()

    stored = await band_storage(async_session, band)

    assert (stored.files, stored.used) == (0, 0)


@pytest.mark.parametrize(
    ("own", "quota"),
    [(None, 1000), (3 * 1024**3, 3 * 1024**3)],
    ids=["the default", "its own"],
)
def test_a_band_has_the_default_quota_or_its_own(monkeypatch, own, quota):
    """A band without a quota of its own has the one every band has."""
    monkeypatch.setattr(settings, "band_storage_quota", 1000)

    assert band_quota(FanfareFactory(storage_quota=own)) == quota


def test_received_adds_the_bytes_of_every_upload():
    """The bytes received are those of every validated file, in every list."""
    parts = [("a.pdf", b"12345", "application/pdf")]
    attachments = [("b.mp3", b"123", "audio/mpeg"), ("c.mp3", b"", "audio/mpeg")]

    assert received(parts, attachments) == 8


@pytest.mark.parametrize(
    ("added", "freed"),
    [(0, 0), (37, 0), (40, 3)],
    ids=["nothing", "up to the quota", "room freed by the same request"],
)
async def test_an_upload_within_the_quota_passes(
    async_session, monkeypatch, added, freed
):
    """An upload that keeps the band within its quota passes, counting what
    the same request removes."""
    monkeypatch.setattr(settings, "band_storage_quota", 100)
    band = await _band_with_files(async_session, 1, 2, 4, 8, 16, 32)

    await ensure_room(async_session, band, added, freed)


async def test_an_upload_past_the_quota_is_refused(async_session, monkeypatch):
    """An upload that would take the band past its quota is refused with a
    stable code and the quota in gigabytes."""
    monkeypatch.setattr(settings, "band_storage_quota", 5 * 1024**3)
    band = await _band_with_files(async_session, 1, 2, 4, 8, 16, 32)

    with pytest.raises(ApiError) as error:
        await ensure_room(async_session, band, 5 * 1024**3)

    assert error.value.code == ErrorCode.STORAGE_QUOTA_EXCEEDED
    assert error.value.params == {"quota_gb": 5.0}


async def test_a_band_is_held_to_its_own_quota(async_session, monkeypatch):
    """A band with a quota of its own may go past the default one, and is
    refused past its own, which the message gives."""
    monkeypatch.setattr(settings, "band_storage_quota", 100)
    band = await _band_with_files(
        async_session, 1, 2, 4, 8, 16, 32, storage_quota=2 * 1024**3
    )

    await ensure_room(async_session, band, 1024**3)
    with pytest.raises(ApiError) as error:
        await ensure_room(async_session, band, 2 * 1024**3)

    assert error.value.params == {"quota_gb": 2.0}


@pytest.mark.parametrize(("added", "freed"), [(10, 20), (20, 20)])
async def test_a_band_past_its_quota_may_still_replace_a_file(
    async_session, monkeypatch, added, freed
):
    """A band past a lowered quota may replace a file with one no larger."""
    monkeypatch.setattr(settings, "band_storage_quota", 100)
    band = await _band_with_files(async_session, 1, 2, 4, 8, 16, 32, storage_quota=50)

    await ensure_room(async_session, band, added, freed)

    with pytest.raises(ApiError):
        await ensure_room(async_session, band, freed + 1, freed)


async def test_the_overview_lists_the_fullest_real_bands(async_session, monkeypatch):
    """The backoffice sees the bands that use the largest share of their
    quota, fullest first, with their count of files, and the total of all
    real bands. A demo band and a band without files are left out."""
    monkeypatch.setattr(settings, "band_storage_quota", 1000)
    small = await _band_with_files(async_session, 1, 1, 1, 1, 1, 1, name="Small")
    large = await _band_with_files(async_session, 10, 10, 10, 10, 10, 10, name="Large")
    middle = await _band_with_files(
        async_session, 5, 5, 5, 5, 5, 5, name="Middle", storage_quota=60
    )
    owner = UserFactory()
    async_session.add(owner)
    await async_session.commit()
    await _band_with_files(
        async_session, 900, 0, 0, 0, 0, 0, name="Demo", demo_owner_id=owner.id
    )
    async_session.add(FanfareFactory(name="Empty"))
    await async_session.commit()

    overview = await storage_overview(async_session, shown=2)

    assert [
        (b.fanfare.id, b.files, b.used, b.quota, b.share) for b in overview.fullest
    ] == [(middle.id, 6, 30, 60, 0.5), (large.id, 6, 60, 1000, 0.06)]
    assert (overview.total, overview.bands, overview.quota) == (96, 3, 1000)
    assert small.id not in {b.fanfare.id for b in overview.fullest}
