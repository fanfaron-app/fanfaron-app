import secrets
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol, TypedDict
from uuid import UUID

from fastapi import HTTPException, UploadFile, status

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models.attachment import AttachmentBase
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.storage import private_files
from fanfaron.services.thumbnails import thumbnail_url
from fanfaron.tasks import schedule_thumbnail

ALLOWED_ATTACHMENT_TYPES = frozenset(
    {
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
)
RECEIPT_TYPES = frozenset(
    {"image/jpeg", "image/png", "image/webp", "image/gif", "application/pdf"}
)


@dataclass(frozen=True)
class AttachmentPolicy:
    """What one kind of owner accepts, and how its files are stored."""

    allowed: frozenset[str] | None
    """The types it accepts, sniffed from the bytes. None accepts any type."""

    max_count: int
    max_edge: int
    """The longest side an image is shrunk to."""

    quality: int = images.DEFAULT_QUALITY
    thumbnails: bool = True

    def check_count(self, kept: int, incoming: int) -> None:
        """Refuse more files than the owner may hold."""
        if kept + incoming <= self.max_count:
            return

        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {self.max_count} attachments",
            params={"max": self.max_count},
        )

    async def read(self, files: list[UploadFile]) -> list[tuple[str, bytes, str]]:
        """Validate uploads against this policy's types."""
        return await read_valid_files(files, self.allowed)


ANNOUNCEMENT_FILES = AttachmentPolicy(
    ALLOWED_ATTACHMENT_TYPES, max_count=10, max_edge=images.ATTACHMENT_MAX_EDGE
)
EVENT_FILES = AttachmentPolicy(
    ALLOWED_ATTACHMENT_TYPES, max_count=10, max_edge=images.ATTACHMENT_MAX_EDGE
)
GROUP_FILES = AttachmentPolicy(
    ALLOWED_ATTACHMENT_TYPES, max_count=10, max_edge=images.ATTACHMENT_MAX_EDGE
)
# A receipt must stay legible: larger and sharper, and no thumbnail is drawn.
RECEIPT_FILES = AttachmentPolicy(
    RECEIPT_TYPES,
    max_count=10,
    max_edge=images.RECEIPT_MAX_EDGE,
    quality=images.RECEIPT_QUALITY,
    thumbnails=False,
)
# Deliberately the one upload with no list of accepted types: a band keeps all
# sorts of things beside a piece of music, and none of it is any of our
# business. What makes that safe is that the stored name is derived from the
# bytes, so anything unrecognised lands as a `.bin` nobody's browser will run.
PIECE_FILES = AttachmentPolicy(None, max_count=20, max_edge=images.ATTACHMENT_MAX_EDGE)


class FileColumns(TypedDict):
    """The columns of a stored file, ready for an attachment row."""

    filename: str
    original_name: str
    content_type: str
    size: int


async def store_files(
    policy: AttachmentPolicy, file_contents: list[tuple[str, bytes, str]], prefix: str
) -> list[FileColumns]:
    """Shrink the images, then write every file under `prefix`."""
    # Every refusal first, then every write. `downscale` answers a decompression
    # bomb with a 400, and raising it mid-pass left the files already written in
    # the bucket with no row that names them: 26 MB a request, invisible to every
    # script here, since all of them start from the rows. Writing before the
    # commit is deliberate — see the note on deletion in `delete_event`, which is
    # the same rule seen from the other side — so what had to change is the
    # interleaving, not the order.
    prepared = [
        (name, *await images.downscale(content, ctype, policy.max_edge, policy.quality))
        for name, content, ctype in file_contents
    ]
    stored: list[FileColumns] = []
    for original_name, data, ctype in prepared:
        filename = f"{prefix}-{secrets.token_hex(4)}{filetype.extension_for(ctype)}"
        await private_files.save(data, filename)
        if policy.thumbnails:
            schedule_thumbnail(filename, ctype)

        stored.append(
            FileColumns(
                filename=filename,
                original_name=original_name or "attachment",
                content_type=ctype,
                size=len(data),
            )
        )

    return stored


class Ordered(Protocol):
    """An attachment that has a place in its owner's list."""

    id: UUID
    position: int


def apply_order(attachments: Sequence[Ordered], ids: list[UUID]) -> None:
    """Number the attachments in the order of `ids`, which must list them all."""
    by_id = {attachment.id: attachment for attachment in attachments}
    if set(ids) != set(by_id):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="attachment_ids must contain exactly all attachment IDs",
        )

    for position, attachment_id in enumerate(ids):
        by_id[attachment_id].position = position


async def read_valid_files(
    files: list[UploadFile],
    allowed: Collection[str] | None,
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
    att: AttachmentBase, *, with_thumbnail: bool = True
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
