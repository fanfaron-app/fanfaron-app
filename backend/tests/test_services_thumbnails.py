import io
import multiprocessing
import time
from unittest.mock import patch

import pypdfium2 as pdfium
import pytest
from PIL import Image

from fanfaron.config import settings
from fanfaron.services import thumbnails
from fanfaron.services.storage import private_files
from tests import files


def _pdf(pages: int = 1, width: int = 200, height: int = 300) -> bytes:
    """A real PDF, built here so no binary fixture has to be carried around."""
    doc = pdfium.PdfDocument.new()
    for _ in range(pages):
        doc.new_page(width, height)

    buffer = io.BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


def test_thumbnail_name_derives_from_the_file_it_belongs_to():
    """The thumbnail name is the file name with a .thumb.webp suffix."""
    assert thumbnails.thumbnail_name("piece-abc.pdf") == "piece-abc.pdf.thumb.webp"


@pytest.mark.parametrize(
    ("content_type", "expected"),
    [
        ("application/pdf", True),
        ("image/png", False),
        ("audio/mpeg", False),
        (None, False),
    ],
)
def test_is_thumbnailable_only_accepts_pdfs(content_type, expected):
    """Only a PDF can get a thumbnail."""
    assert thumbnails.is_thumbnailable(content_type) is expected


def test_render_draws_the_first_page_at_the_thumbnail_width():
    """The thumbnail is a WebP of the first page, at the set width and page shape."""
    drawn = thumbnails.render(_pdf())

    assert drawn is not None
    image = Image.open(io.BytesIO(drawn))
    assert image.format == "WEBP"
    assert image.width == thumbnails.THUMBNAIL_WIDTH
    # The page is not cropped to the tile: its shape is kept and the tile crops.
    assert image.height == pytest.approx(thumbnails.THUMBNAIL_WIDTH * 300 / 200, abs=1)


def test_render_gives_up_on_something_that_is_not_a_pdf():
    """A file that only looks like a PDF gets no thumbnail."""
    assert thumbnails.render(b"%PDF-1.4\nnot really") is None


def test_render_gives_up_on_a_pdf_with_no_page():
    """A PDF with no page gets no thumbnail."""
    assert thumbnails.render(_pdf(pages=0)) is None


def test_render_bounds_the_bitmap_of_an_absurdly_shaped_page(monkeypatch):
    """A page's extent is its /MediaBox, which is to say an upload: 320 pixels
    of width must not mean an unbounded number of them down the page."""
    monkeypatch.setattr(thumbnails, "MAX_THUMBNAIL_PIXELS", 40_000)

    drawn = thumbnails._draw(_pdf(width=100, height=6400))

    assert drawn is not None
    image = Image.open(io.BytesIO(drawn))
    # Left to the width alone, this page would have asked for 320 by 20480.
    assert image.width * image.height <= 40_000
    assert image.width < thumbnails.THUMBNAIL_WIDTH


def test_draw_gives_up_rather_than_have_the_message_come_back(monkeypatch):
    """Running out of memory has to end the message, not abort it.

    An aborted one comes back through the broker's dead-worker detection, which
    does not count it as a retry — so a file that will never render would be
    picked up again for as long as it takes to run out of memory again.
    """
    content = _pdf()

    def out_of_memory(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr(pdfium, "PdfDocument", out_of_memory)

    assert thumbnails._draw(content) is None


def test_render_kills_a_page_that_runs_past_the_clock():
    """The bound that page size cannot give: a clock, and a process to stop."""
    content = _pdf()

    with patch.object(settings, "thumbnail_render_timeout_seconds", 0.0):
        assert thumbnails.render(content) is None

    # The clock is the only thing that refused it.
    assert thumbnails.render(content) is not None


def _blow_up(content):
    """Stand-in draw that fails the way a hostile document would."""
    raise MemoryError


def _die_without_answering(content, connection, limits):
    """Stand-in child that hangs up. Module level so the child can unpickle it."""
    connection.close()


def _spin(content, connection, limits):
    """Stand-in child that burns processor time, as a hostile page does."""
    thumbnails._limit_resources(limits)
    while True:
        pass


def _echo_limits(content, connection, limits):
    """Stand-in child that answers with the limits it was given."""
    connection.send_bytes(f"{limits.memory_mb},{limits.cpu_seconds}".encode())
    connection.close()


def test_render_stops_a_page_that_runs_out_of_processor_time(monkeypatch):
    """The processor budget, not the clock, is what ends a hostile page."""
    monkeypatch.setattr(thumbnails, "_child", _spin)
    started = time.monotonic()

    with patch.object(settings, "thumbnail_render_cpu_seconds", 1):
        assert thumbnails.render(_pdf()) is None

    assert time.monotonic() - started < 10


def test_render_gives_the_child_the_configured_limits(monkeypatch):
    """What the settings say is what reaches the process that draws."""
    monkeypatch.setattr(thumbnails, "_child", _echo_limits)

    with (
        patch.object(settings, "thumbnail_render_memory_mb", 321),
        patch.object(settings, "thumbnail_render_cpu_seconds", 7),
    ):
        assert thumbnails.render(_pdf()) == b"321,7"


def test_child_refuses_to_draw_without_its_limits(monkeypatch, caplog):
    """A limit that cannot be set leaves an icon and a trace, not an
    unbounded render."""

    def refuse(_limits):
        """Stand-in for a limit above the inherited one."""
        raise ValueError("not allowed")

    monkeypatch.setattr(thumbnails, "_limit_resources", refuse)
    receiver, sender = multiprocessing.Pipe(duplex=False)

    thumbnails._child(_pdf(), sender, thumbnails.RenderLimits(7, 5))

    assert receiver.recv_bytes() == b""
    assert "Could not limit a thumbnail render" in caplog.text


def test_render_survives_a_child_that_dies_without_answering(monkeypatch):
    """A killed child is an icon, never an exception reaching the worker."""
    monkeypatch.setattr(thumbnails, "_child", _die_without_answering)

    assert thumbnails.render(_pdf()) is None


def test_child_hands_back_the_drawing(monkeypatch):
    """Called in-process: the child side is plain code, limits aside."""
    monkeypatch.setattr(thumbnails, "_limit_resources", lambda _limits: None)
    receiver, sender = multiprocessing.Pipe(duplex=False)

    thumbnails._child(_pdf(), sender, thumbnails.RenderLimits(7, 5))

    assert receiver.recv_bytes().startswith(b"RIFF")


def test_child_answers_nothing_when_the_drawing_blows_up(monkeypatch):
    """Whatever pdfium does with a hostile document stays inside the child."""
    monkeypatch.setattr(thumbnails, "_limit_resources", lambda _limits: None)
    monkeypatch.setattr(thumbnails, "_draw", _blow_up)
    receiver, sender = multiprocessing.Pipe(duplex=False)

    thumbnails._child(_pdf(), sender, thumbnails.RenderLimits(7, 5))

    assert receiver.recv_bytes() == b""


def test_child_says_nothing_to_a_closed_pipe(monkeypatch):
    """The parent may already be gone; that is not the child's problem."""
    monkeypatch.setattr(thumbnails, "_limit_resources", lambda _limits: None)
    monkeypatch.setattr(thumbnails, "_draw", _blow_up)
    _receiver, sender = multiprocessing.Pipe(duplex=False)
    sender.close()

    thumbnails._child(_pdf(), sender, thumbnails.RenderLimits(7, 5))


def test_limits_are_the_ones_given(monkeypatch):
    """Applied to the child alone, so a hostile render cannot outgrow them."""
    applied: dict[int, tuple[int, int]] = {}
    monkeypatch.setattr(
        thumbnails.resource,
        "setrlimit",
        lambda which, limits: applied.__setitem__(which, limits),
    )

    thumbnails._limit_resources(thumbnails.RenderLimits(memory_mb=7, cpu_seconds=3))

    assert applied == {
        thumbnails.resource.RLIMIT_CORE: (0, 0),
        thumbnails.resource.RLIMIT_AS: (7 * 1024 * 1024, 7 * 1024 * 1024),
        thumbnails.resource.RLIMIT_CPU: (3, 4),
    }


def test_the_render_context_is_reused(monkeypatch):
    """Forkserver pays for its imports once; a fresh one per render would not."""
    monkeypatch.setattr(thumbnails, "_RENDER_CONTEXT", None)

    first = thumbnails._render_context()

    assert thumbnails._render_context() is first


def test_generate_stores_the_thumbnail_beside_its_source(private_storage_dir):
    """The thumbnail is stored next to its source file."""
    private_files.sync.save(_pdf(), "piece-abc.pdf")

    thumbnails.generate("piece-abc.pdf")

    assert (private_storage_dir / "piece-abc.pdf.thumb.webp").exists()


def test_generate_ignores_a_source_that_is_not_stored(private_storage_dir):
    """A source file that is not stored gets no thumbnail."""
    thumbnails.generate("piece-gone.pdf")

    assert not (private_storage_dir / "piece-gone.pdf.thumb.webp").exists()


def test_generate_stores_nothing_for_a_file_it_cannot_draw(private_storage_dir):
    """A file that cannot be drawn gets no thumbnail."""
    private_files.sync.save(b"%PDF-1.4\nnot really", "piece-broken.pdf")

    thumbnails.generate("piece-broken.pdf")

    assert not (private_storage_dir / "piece-broken.pdf.thumb.webp").exists()


@pytest.mark.asyncio
async def test_deleting_a_file_deletes_its_thumbnail(private_storage_dir):
    """A file goes with its thumbnail, and the other files stay."""
    private_files.sync.save(_pdf(), "piece-abc.pdf")
    private_files.sync.save(_pdf(), "piece-def.pdf")
    thumbnails.generate("piece-abc.pdf")

    await thumbnails.delete_private_files(["piece-abc.pdf"])

    assert files.stored(private_storage_dir) == ["piece-def.pdf"]


@pytest.mark.asyncio
async def test_deleting_a_file_without_a_thumbnail(private_storage_dir):
    """A file that never had a thumbnail is deleted all the same."""
    private_files.sync.save(b"ID3", "piece-abc.mp3")

    await thumbnails.delete_private_files(["piece-abc.mp3"])

    assert files.stored(private_storage_dir) == []


def test_thumbnail_url_is_none_for_a_kind_that_never_has_one():
    """A recording gets an icon, and the API says so rather than the client.

    The grid used to decide this itself by testing the content type, which is a
    copy of the rule that has to be kept in step with the renderer.
    """
    assert thumbnails.thumbnail_url("piece-abc.mp3", "audio/mpeg") is None
    assert thumbnails.thumbnail_url("piece-abc.png", "image/png") is None
    assert thumbnails.thumbnail_url("piece-abc.bin", None) is None


def test_thumbnail_url_points_beside_the_source():
    """The URL is issued here because the client can no longer build it.

    It used to append the suffix to the file's own URL. A signature covers the
    key, so appending anything voids it — nothing would 404, it would be refused
    outright, and the tile would silently fall back to an icon for every PDF.
    """
    url = thumbnails.thumbnail_url("piece-abc.pdf", "application/pdf")

    assert url is not None
    assert url.endswith("piece-abc.pdf.thumb.webp")


def test_a_pdf_with_no_thumbnail_drawn_yet_still_gets_a_url():
    """Queued, or undrawable: both answer 404, which the client already handles.

    This is what the alternative — a column recording whether a thumbnail
    exists — would have bought, and it is not worth a migration across five
    tables plus a flag to keep in sync from a worker that knows only a filename.
    """
    assert thumbnails.thumbnail_url("piece-never-rendered.pdf", "application/pdf")
