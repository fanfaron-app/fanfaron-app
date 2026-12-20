"""Thumbnails for stored PDF files.

A grid of file tiles used to rasterise its thumbnails in the browser, which
meant downloading every document in full — 8.8 MB and three seconds for a
twelve-part piece, plus one pdf.js worker per tile — to fill squares barely a
hundred pixels wide. The raster is produced once here instead, when the file is
stored, and served afterwards as a small immutable image.

Nothing records where a thumbnail is: it lives beside its source under a name
derived from it, so no column, no migration and nothing in the schema has to be
kept in sync with it, and a client finding none falls back to a generic icon.
The convention stays here, and `thumbnail_url` below is the only way out of this
module — the client used to spell it out a second time and could not once the
URL carried a signature.
"""

import contextlib
import io
import logging
import math
import multiprocessing
import resource
from collections.abc import Iterable
from multiprocessing.connection import Connection
from multiprocessing.context import ForkServerContext
from typing import NamedTuple

import pypdfium2 as pdfium

from fanfaron.config import settings
from fanfaron.services import images
from fanfaron.services.storage import private_files

logger = logging.getLogger(__name__)

THUMBNAIL_SUFFIX = ".thumb.webp"

# Rendered width in pixels. Tiles are laid out from a 7rem minimum and stretch
# with the pane they sit in, so ~150px is the widest one gets, and the browser
# rasteriser this replaces capped itself at twice the tile — a sheet of music at
# three times buys nothing you can see. The height follows the page and the tile
# crops it: storing the crop would freeze today's square tile into the file.
THUMBNAIL_WIDTH = 320

# Pixels the rendered page may hold. The width above is what the tile wants,
# but the height follows the page, and a page's extent is its /MediaBox — which
# is to say, an upload: `[0 0 5 200000]` fits in 223 bytes and asks pdfium for
# a gigapixel and a half, allocated in C before any exception here could speak.
# Bounding the area is what keeps 320 pixels of width from meaning gigabytes.
# Four megapixels is fourfold headroom over the tallest poster anyone files: a
# ten-to-one page renders inside a single one.
MAX_THUMBNAIL_PIXELS = 4_000_000

# Only PDFs are rendered here. Images are already downscaled on upload and are
# shown directly; anything else has no first page to speak of.
THUMBNAILABLE_TYPES = {"application/pdf"}


def is_thumbnailable(content_type: str | None) -> bool:
    """Whether a stored file is one this module can draw."""
    return content_type in THUMBNAILABLE_TYPES


def thumbnail_name(filename: str) -> str:
    """Storage key of a file's thumbnail, derived from the file's own."""
    return f"{filename}{THUMBNAIL_SUFFIX}"


def thumbnail_url(filename: str, content_type: str | None) -> str | None:
    """Browser-facing URL of a file's thumbnail, or None when it can never have one.

    The client used to build this itself by appending the suffix to the file's
    own URL. That worked while the URL was a plain name and stopped working the
    moment it carried a signature, which covers the key: appending anything to
    it voids it. So the URL is issued here, where the naming convention already
    lives, and the type test comes with it rather than being restated in the
    grid that draws the tiles.

    A URL is issued for a file whose thumbnail is not drawn yet, or turned out
    to be undrawable — both answer 404, which is what the client falls back from
    to a generic icon, and what it did before for exactly the same cases.
    """
    if not is_thumbnailable(content_type):
        return None
    return private_files.url(thumbnail_name(filename))


_RENDER_CONTEXT: ForkServerContext | None = None


def _render_context() -> ForkServerContext:
    """The process context renders happen in, started on first use.

    Forkserver rather than fork: the caller is a Dramatiq worker with threads of
    its own, and forking one of those is what Python warns about. Rather than
    spawn: the server pays for the imports once, which measured ~10 ms per render
    afterwards against 66 ms for the first one. Started lazily because the API
    imports this module for `thumbnail_url` and never draws anything.
    """
    global _RENDER_CONTEXT
    if _RENDER_CONTEXT is None:
        context: ForkServerContext = multiprocessing.get_context("forkserver")
        context.set_forkserver_preload(["pypdfium2", "PIL.Image"])
        _RENDER_CONTEXT = context
    return _RENDER_CONTEXT


class RenderLimits(NamedTuple):
    """What one render may use, passed from the worker to the child."""

    memory_mb: int
    cpu_seconds: int


def _limit_resources(limits: RenderLimits) -> None:
    """Cap the address space and the processor time of the calling process.

    Past the soft processor limit the kernel sends SIGXCPU, which ends the
    process; the hard limit one second later is SIGKILL, for a process that
    would ignore the first. No core file: SIGXCPU would otherwise dump one for
    every hostile page.
    """
    memory = limits.memory_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    cpu = limits.cpu_seconds
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))


def _child(content: bytes, connection: Connection, limits: RenderLimits) -> None:
    """Draw in a child process and hand the bytes back, or nothing at all.

    Empty means undrawable, which is what the caller turns into None. Catching
    everything is the point: this process exists so that whatever pdfium does
    with a hostile document stays inside it.
    """
    try:
        try:
            _limit_resources(limits)
        except ValueError, OSError:
            # A limit above the one the process inherited. Drawing without the
            # bounds would defeat this process, so nothing is drawn, but say so:
            # otherwise every file just gets an icon.
            logger.warning("Could not limit a thumbnail render: %s", limits)
            raise
        connection.send_bytes(_draw(content) or b"")
    except BaseException:  # noqa: BLE001
        # The parent may already be gone, which is not this process's problem.
        with contextlib.suppress(OSError):
            connection.send_bytes(b"")
    finally:
        connection.close()


def render(content: bytes) -> bytes | None:
    """First page of a PDF as a WebP thumbnail, or None when it cannot be drawn.

    Drawn in a child process with a processor budget. What a page costs is set
    by its content stream, and neither the tile's width nor the pixel ceiling
    below bound that: 18 KiB of full-page fills measured 13.7 s of
    uninterruptible C for a tile of 145 kilopixels, and five megabytes of the
    same would be an hour. Nothing in pdfium can be asked to stop, so the only
    way to bound it is to be able to kill it — and 60 files fit in one request.

    The budget is processor time, not a clock: a clock also counted the time a
    render spent waiting for the processor, and importing a whole library made
    most of its pages wait past it.

    Never raises: a document pdfium chokes on, or one that runs out of its
    budget, costs its tile an icon and that is the whole of it.
    """
    context = _render_context()
    receiver, sender = context.Pipe(duplex=False)
    limits = RenderLimits(
        memory_mb=settings.thumbnail_render_memory_mb,
        cpu_seconds=settings.thumbnail_render_cpu_seconds,
    )
    process = context.Process(
        target=_child, args=(content, sender, limits), daemon=True
    )
    process.start()
    # The parent's copy of the sending end has to go, or nothing ever reaches EOF
    # when the child dies.
    sender.close()
    try:
        if not receiver.poll(settings.thumbnail_render_timeout_seconds):
            logger.warning(
                "Thumbnail render exceeded %ss, killed",
                settings.thumbnail_render_timeout_seconds,
            )
            return None
        thumbnail = receiver.recv_bytes()
    except EOFError, OSError:
        # Ended without a word, or in the middle of one (a large thumbnail is
        # sent in two writes): out of processor time, or crashed.
        logger.warning("Thumbnail render stopped without an answer")
        return None
    finally:
        receiver.close()
        process.kill()
        process.join()
    return thumbnail or None


def _draw(content: bytes) -> bytes | None:
    """Rasterise the first page, or None when the document cannot be read.

    Runs in the child process. `MemoryError` sits among the rest because a
    failure here must not abort the message: a file that will never render would
    otherwise come back through the broker's dead-worker detection, which does
    not count it as a retry.
    """
    try:
        pdf = pdfium.PdfDocument(content)
        try:
            page = pdf[0]
            width, height = page.get_size()
            scale = min(
                THUMBNAIL_WIDTH / width,
                math.sqrt(MAX_THUMBNAIL_PIXELS / (width * height)),
            )
            image = page.render(scale=scale).to_pil()
        finally:
            pdf.close()
        buffer = io.BytesIO()
        image.convert("RGB").save(
            buffer, format="WEBP", quality=images.DEFAULT_QUALITY, method=6
        )
    except (
        pdfium.PdfiumError,
        OSError,
        ValueError,
        IndexError,
        ZeroDivisionError,
        MemoryError,
    ):
        return None
    return buffer.getvalue()


def generate(filename: str) -> None:
    """Draw and store the thumbnail of an already-stored PDF."""
    try:
        with private_files.open(filename) as handle:
            content = handle.read()
    except FileNotFoundError, OSError:
        return
    thumbnail = render(content)
    if thumbnail is None:
        return
    private_files.save(thumbnail, thumbnail_name(filename))


def remove(filename: str) -> None:
    """Delete a file's thumbnail, if it has one."""
    private_files.delete(thumbnail_name(filename))


def delete_private_files(filenames: Iterable[str]) -> None:
    """Delete private files and their thumbnails. Call it after the commit: a
    row pointing at a file already gone breaks a page."""
    for filename in filenames:
        private_files.delete(filename)
        remove(filename)
