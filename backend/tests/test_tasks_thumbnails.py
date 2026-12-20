import io

import pypdfium2 as pdfium

from fanfaron import tasks
from fanfaron.services.storage import private_files


def _pdf() -> bytes:
    """A real one-page PDF."""
    doc = pdfium.PdfDocument.new()
    doc.new_page(200, 300)
    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def test_generate_thumbnail_impl_draws_the_thumbnail(private_storage_dir):
    """The task draws the thumbnail of a stored PDF next to it."""
    private_files.sync.save(_pdf(), "piece-abc.pdf")

    tasks.generate_thumbnail_impl("piece-abc.pdf")

    assert (private_storage_dir / "piece-abc.pdf.thumb.webp").exists()


def test_schedule_thumbnail_queues_a_pdf(monkeypatch):
    """A PDF is queued for a thumbnail."""
    sent = []
    monkeypatch.setattr(
        tasks.generate_thumbnail, "send", lambda filename: sent.append(filename)
    )

    tasks.schedule_thumbnail("piece-abc.pdf", "application/pdf")

    assert sent == ["piece-abc.pdf"]


def test_schedule_thumbnail_leaves_alone_what_it_cannot_draw(monkeypatch):
    """A file that is not a PDF is not queued."""
    sent = []
    monkeypatch.setattr(
        tasks.generate_thumbnail, "send", lambda filename: sent.append(filename)
    )

    tasks.schedule_thumbnail("poster.png", "image/png")

    assert sent == []


def test_schedule_thumbnail_survives_an_unreachable_broker(monkeypatch, caplog):
    """When the broker is down, the failure is logged and nothing is raised."""

    def explode(filename):
        raise RuntimeError("broker down")

    monkeypatch.setattr(tasks.generate_thumbnail, "send", explode)

    tasks.schedule_thumbnail("piece-abc.pdf", "application/pdf")

    assert "Failed to enqueue thumbnail" in caplog.text
