"""Smallest real file of each type the app accepts.

Uploads are identified by their bytes now, so a test can no longer hand the API
``b"x"`` under a content type of its choosing and expect it stored. These are
the genuine article, kept minimal — a one-pixel image, a header and nothing
else — so that what a test exercises is the route, not the codec.
"""

import io
import struct
import zlib
from pathlib import Path

from PIL import Image


def _pillow(fmt: str) -> bytes:
    """One opaque pixel, encoded by Pillow."""
    buffer = io.BytesIO()
    Image.new("RGB", (1, 1), (120, 80, 40)).save(buffer, format=fmt)
    return buffer.getvalue()


PNG = _pillow("PNG")
JPEG = _pillow("JPEG")
WEBP = _pillow("WEBP")
GIF = _pillow("GIF")


def png_claiming(width: int, height: int) -> bytes:
    """A PNG whose IHDR announces a size its pixels never reach.

    What decides an image's fate is read from that header, so a decompression
    bomb needs no payload to be one — which is the point of it: sixty-nine bytes
    stand in for the gigabyte the genuine article would cost to carry around.
    """
    ihdr = struct.pack(">II", width, height) + PNG[24:29]
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return PNG[:16] + ihdr + crc + PNG[33:]


# 56 megapixels: past the ceiling, and inside the band where Pillow's own limit
# does no more than warn.
PNG_BOMB = png_claiming(8000, 7000)

# Where the first frame starts: the fixed header, then the global colour table,
# whose length is encoded in the low three bits of the packed field.
_GIF_FRAME = 13 + 3 * 2 ** ((GIF[10] & 0x07) + 1)


def gif_claiming(width: int, height: int, *, in_frame: bool = False) -> bytes:
    """A GIF announcing a size its pixels never reach.

    A GIF states its size twice, for the logical screen and again for each
    frame, and Pillow reports whichever is larger. ``in_frame`` writes it in the
    second place — the one a cap that reads only the screen would walk past.
    """
    out = bytearray(GIF)
    offset = _GIF_FRAME + 5 if in_frame else 6
    out[offset : offset + 4] = struct.pack("<HH", width, height)
    return bytes(out)


PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj\n<< /Type /Catalog >>\nendobj\n"
    b"trailer\n<< /Root 1 0 R >>\n"
    b"%%EOF\n"
)

# An ID3 tag, which is how a tagged MP3 opens.
MP3 = b"ID3\x03\x00\x00\x00\x00\x00\x00" + b"\x00" * 32

# RIFF containers name their form four bytes in; the two differ by that alone.
WAV = b"RIFF" + (36).to_bytes(4, "little") + b"WAVEfmt " + b"\x00" * 16

OGG = b"OggS\x00\x02" + b"\x00" * 24

# `ftyp` at offset 4, then the brand — this one an iTunes audio file.
M4A = (32).to_bytes(4, "big") + b"ftypM4A " + b"\x00" * 20

# A raw AAC frame: eleven sync bits, then an empty layer field, which is what
# tells it apart from the MP3 frame that opens the same way.
AAC = b"\xff\xf1\x50\x80\x00\x1f\xfc" + b"\x00" * 16

# The EBML header a WebM opens on.
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 20

# Nothing in particular: what an upload no signature matches looks like.
UNKNOWN = b"nothing recognisable in here at all"

# A page that would run script if a browser were ever talked into rendering it.
HTML = b"<html><body><script>alert(document.domain)</script></body></html>"

# The other half of the same trick, and the one people forget.
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def stored(directory: Path) -> list[str]:
    """The names of the files in a store's directory."""
    return sorted(path.name for path in directory.iterdir())
