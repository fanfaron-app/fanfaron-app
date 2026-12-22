"""Identify an upload by its bytes, and derive a safe name from that alone.

Nothing a client sends about a file can be believed: neither the ``Content-Type``
of the multipart part nor the filename. Both used to reach storage — the type
through an allow-list, the extension by being copied verbatim — and the storage
backend derives the object's ``Content-Type`` from the *name* it is stored
under. So a file announced as a PNG and called ``x.html`` was served back as
``text/html`` from the media domain, which shares the app's site: a stored XSS
one signup away, since uploading an avatar needs no membership.

Hence this module. The bytes decide what a file is, a closed table decides what
it is called, and the client's opinion is never consulted. Anything unrecognised
is named ``.bin``, so an extension the browser renders as a document cannot be
produced at all.

The signatures cover exactly the formats the app accepts. It is deliberately
not a general-purpose sniffer: a short list that is read in full beats a
dependency whose behaviour has to be taken on trust for a security decision.
"""

# Some containers hold either audio or video and cannot be told apart from a
# header — an MP4 and an M4A share it, and so do a WebM and a Matroska. They
# resolve to their audio type, which is what the app accepts; a browser handed a
# video under an audio type still plays its soundtrack. Nothing here can resolve
# to a type a browser renders as a document, which is the only property that
# matters.
_MP4_AUDIO_BRANDS = (b"M4A ", b"M4B ", b"mp42", b"isom")

# Offset, magic, type. Order is irrelevant here — no two entries can match the
# same bytes — but it matters for the special cases handled below.
_PREFIXES: tuple[tuple[int, bytes, str], ...] = (
    (0, b"\xff\xd8\xff", "image/jpeg"),
    (0, b"\x89PNG\r\n\x1a\n", "image/png"),
    (0, b"GIF87a", "image/gif"),
    (0, b"GIF89a", "image/gif"),
    (0, b"%PDF-", "application/pdf"),
    (0, b"OggS", "audio/ogg"),
    (0, b"\x1a\x45\xdf\xa3", "audio/webm"),
    (0, b"ID3", "audio/mpeg"),
    (0, b"ADIF", "audio/aac"),
)

# The one extension per type the app ever writes. Kept in step with what
# `mimetypes` maps back — see `services/storage.py`, which is where the object's
# stored Content-Type is decided.
EXTENSION_BY_TYPE = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "application/pdf": ".pdf",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/ogg": ".ogg",
    "audio/wav": ".wav",
    "audio/webm": ".weba",
}

FALLBACK_TYPE = "application/octet-stream"
FALLBACK_EXTENSION = ".bin"

# Longest name kept for display. Every other free-text column is capped in the
# request model that carries it; a filename arrives on an `UploadFile`, which no
# request model validates, so nothing capped this one — 4 kB names were accepted,
# and only Starlette's multipart header buffer stopped anything larger. Ten of
# those reached the database, and every JSON response, per request.
MAX_ORIGINAL_NAME = 255

# Characters that make a name read as something other than what it is. The
# bidirectional overrides and isolates reverse the tail of a string, so a name
# holding U+202E renders as `photo.exe` when it really ends in `gnp.exe`; the C0
# and C1 controls are simply invisible. Browsers replace these when they write a
# download to disk, but the attachment list is where the reader decides to click,
# and nothing was cleaning them there.
_DECEIVING = (
    *range(0x00, 0x20),
    *range(0x7F, 0xA0),
    0x200E,
    0x200F,
    *range(0x202A, 0x2030),
    *range(0x2066, 0x206A),
)
_DECEIVING_TABLE = dict.fromkeys(_DECEIVING, "_")


def safe_original_name(name: str | None) -> str:
    """The uploader's name for a file, kept displayable and bounded.

    Returns the empty string for a name that was empty or made only of what is
    stripped here, leaving each caller the default that suits what it stores. The
    extension is deliberately untouched: four of the five callers re-encode the
    bytes after this runs, so the type a name ought to agree with is only known
    there.
    """
    cleaned = (name or "").translate(_DECEIVING_TABLE).strip()
    return cleaned[:MAX_ORIGINAL_NAME]


def _riff_type(content: bytes) -> str | None:
    """Resolve a RIFF container, whose form is named four bytes further in."""
    form = content[8:12]
    if form == b"WEBP":
        return "image/webp"

    if form == b"WAVE":
        return "audio/wav"

    return None


def _mpeg_audio_type(content: bytes) -> str | None:
    """Tell a raw AAC stream from a raw MP3 one, which share a sync word.

    Both open on eleven set bits. The four that follow say which is which: AAC
    in an ADTS frame leaves the layer field empty, a value MPEG audio never
    uses, so it has to be tested first or every AAC file reads as an MP3.
    """
    if content[0] != 0xFF:
        return None

    if content[1] & 0xF6 == 0xF0:
        return "audio/aac"

    if content[1] & 0xE0 == 0xE0:
        return "audio/mpeg"

    return None


def sniff(content: bytes) -> str | None:
    """Content type the bytes actually are, or None if no signature matches."""
    if len(content) < 12:
        return None

    for offset, magic, content_type in _PREFIXES:
        if content[offset : offset + len(magic)] == magic:
            return content_type

    if content[:4] == b"RIFF":
        return _riff_type(content)

    if content[4:8] == b"ftyp" and content[8:12] in _MP4_AUDIO_BRANDS:
        return "audio/mp4"

    return _mpeg_audio_type(content)


def extension_for(content_type: str) -> str:
    """The single extension a stored file of that type is written under."""
    return EXTENSION_BY_TYPE.get(content_type, FALLBACK_EXTENSION)
