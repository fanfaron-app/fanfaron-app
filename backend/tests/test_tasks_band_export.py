import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest

from fanfaron import tasks
from fanfaron.models import BandExport, BandExportStatus
from fanfaron.services.storage import private_files
from tests.factories import FanfareFactory


@pytest.fixture
def _task_session(async_session, monkeypatch):
    """Make the actors open the test session."""

    @asynccontextmanager
    async def fake_session():
        """The test session."""
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)


async def _export(session, **fields) -> BandExport:
    """An export of a new band."""
    fanfare = FanfareFactory()
    session.add(fanfare)
    await session.flush()
    export = BandExport(fanfare_id=fanfare.id, **fields)
    session.add(export)
    await session.commit()
    return export


async def test_the_actor_prepares_the_export(async_session, _task_session):
    """The worker builds the archive of the export it is given."""
    export = await _export(async_session)

    await tasks.prepare_band_export_impl(str(export.id))

    await async_session.refresh(export)
    assert export.status is BandExportStatus.READY


async def test_the_daily_job_deletes_the_archives_past_their_days(
    async_session, _task_session, caplog
):
    """The job deletes the archives past their days and says how many."""
    past = datetime.now(UTC) - timedelta(days=1)
    export = await _export(
        async_session,
        status=BandExportStatus.READY,
        filename=private_files.sync.save(b"zip", "band-exports/a/a.zip"),
        expires_at=past,
    )

    with caplog.at_level(logging.INFO):
        await tasks.purge_band_exports_impl()

    await async_session.refresh(export)
    assert export.status is BandExportStatus.EXPIRED
    assert "Deleted 1 band export archives" in caplog.text


async def test_the_daily_job_is_quiet_with_nothing_to_delete(
    async_session, _task_session, caplog
):
    """Nothing to delete, nothing logged."""
    with caplog.at_level(logging.INFO):
        await tasks.purge_band_exports_impl()

    assert "band export" not in caplog.text


def test_an_export_is_queued_on_its_own_queue(monkeypatch):
    """The export goes to the queue a test run can work alone."""
    sent = []
    monkeypatch.setattr(tasks.prepare_band_export, "send", sent.append)
    export = BandExport()

    assert tasks.queue_band_export(export.id)
    assert sent == [str(export.id)]
    assert tasks.prepare_band_export.queue_name == "band_exports"


def test_an_unreachable_broker_is_reported(monkeypatch, caplog):
    """The broker refuses: the caller hears it, and it is logged."""

    def refuse(_message):
        """The broker is down."""
        raise ConnectionError

    monkeypatch.setattr(tasks.prepare_band_export, "send", refuse)

    assert not tasks.queue_band_export(BandExport().id)
    assert "Failed to enqueue band export" in caplog.text
