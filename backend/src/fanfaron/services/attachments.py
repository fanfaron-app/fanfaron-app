from datetime import datetime
from typing import Protocol
from uuid import UUID

from fastapi import UploadFile, status

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.schemas import DocModel
from fanfaron.services import filetype
from fanfaron.services.storage import private_files
from fanfaron.services.thumbnails import thumbnail_url

ALLOWED_ATTACHMENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "application/pdf",
    "audio/mpeg",
    "audio/mp4",
    "audio/aac",
    "audio/ogg",
    "audio/wav",
    "audio/webm",
}
MAX_ATTACHMENTS = 10


class AttachmentLike(Protocol):
    """Structural type for a persisted attachment row."""

    id: UUID
    filename: str
    original_name: str
    content_type: str
    created_at: datetime


async def read_valid_files(
    files: list[UploadFile],
    allowed: set[str] | None,
    type_error: ErrorCode = ErrorCode.FILE_TYPE_NOT_ALLOWED,
) -> list[tuple[str, bytes, str]]:
    """Validate uploads and return each as ``(display name, bytes, real type)``.

    The type is read from the bytes, never from what the client announced, and
    it is the only thing downstream code is allowed to name a file after — see
    [`services/filetype`][fanfaron.services.filetype]. The uploader's own name
    comes back cleaned rather than raw, so that the one place every upload passes
    through is also the one that bounds it; an empty result means the name held
    nothing worth showing, and each caller supplies its own default.

    ``allowed`` restricts what may be stored, and ``None`` means anything goes,
    for the one upload meant to take whatever a band keeps beside a piece of
    music. It has no default on purpose: a caller has to say which it wants,
    rather than land on the permissive one by writing nothing.
    """
    file_contents: list[tuple[str, bytes, str]] = []
    for file in files:
        content = await file.read()
        name = filetype.safe_original_name(file.filename)
        if len(content) > settings.max_attachment_size:
            max_mb = settings.max_attachment_size / (1024 * 1024)
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                ErrorCode.FILE_TOO_LARGE,
                f"File {name} exceeds maximum size ({max_mb:.0f} MB)",
                params={"name": name, "max_mb": round(max_mb)},
            )
        content_type = filetype.sniff(content)
        if allowed is not None and content_type not in allowed:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                type_error,
                f"File {name} has a type that is not allowed: {content_type}",
                params={"name": name},
            )
        file_contents.append((name, content, content_type or filetype.FALLBACK_TYPE))
    return file_contents


class AttachmentResponse(DocModel):
    """One attachment, as `serialize_attachment` sends it.

    Declared beside the serializer rather than beside the table, and returned by
    it, so the two cannot drift apart without mypy saying so. The repository
    already holds a dozen `*Read` models written next to the tables and wired to
    nothing; every one of them now describes something the API stopped sending
    years ago, which is what happens to a shape nobody has to keep true.

    `created_at` is a real `datetime` now, which does turn `+00:00` into `Z` on
    the wire. That was held back for a long time as too large a change to make
    as a side effect, and it is being made here on purpose, across every route
    at once. Nothing reads these timestamps as text: no test compares one, and
    the clients parse them.
    """

    id: UUID
    """The attachment row's identifier."""

    filename: str
    """Signed URL of the file itself, good for a few hours."""

    thumbnail_url: str | None
    """Signed URL of the rendered first page, or null for a kind that never has
    one. A 404 on it means one is not drawn yet, or turned out undrawable."""

    original_name: str
    """The name the file was uploaded under, shown to the reader."""

    content_type: str
    """Sniffed from the bytes on upload, not taken from the upload's claim."""

    created_at: datetime


def serialize_attachment(
    att: AttachmentLike, *, with_thumbnail: bool = True
) -> AttachmentResponse:
    """Serialize an attachment row for the API. Without a thumbnail for the
    kinds of files that never get one drawn."""
    return AttachmentResponse(
        id=att.id,
        filename=private_files.url(att.filename),
        thumbnail_url=(
            thumbnail_url(att.filename, att.content_type) if with_thumbnail else None
        ),
        original_name=att.original_name,
        content_type=att.content_type,
        created_at=att.created_at,
    )
