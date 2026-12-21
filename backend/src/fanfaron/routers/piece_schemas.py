"""Requests and responses of the piece routes."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import UploadFile
from pydantic import BeforeValidator, Field

from fanfaron.models import Part, Piece, PieceArranger
from fanfaron.routers.dependencies import RequestModel
from fanfaron.schemas import DocModel
from fanfaron.services.attachments import AttachmentResponse, serialize_attachment
from fanfaron.services.storage import private_files
from fanfaron.services.thumbnails import thumbnail_url
from fanfaron.services.visibility import visible_avatar, visible_name

# A piece's notes are read in full on every phone, with the piece.
NOTES_MAX = 5000

DURATION_MAX = 99 * 60 + 59


def _blank_to_none(value: object) -> object:
    """Read an empty form field as no value."""
    return None if value == "" else value


# A duration in whole seconds. An empty form field reads as none.
DurationSeconds = Annotated[
    Annotated[int, Field(gt=0, le=DURATION_MAX)] | None,
    BeforeValidator(_blank_to_none),
]


class PieceForm(RequestModel):
    """What a client sends to add a piece: its identity and its parts.

    `parts_meta` and `arrangers` travel as JSON strings rather than as nested
    models — a multipart body is flat, and there is no way to interleave a
    structured list with the files it describes. They are parsed against
    `PartMeta` and `ArrangerMeta` on the way in, so the shape is still checked.
    """

    title: str = Field(max_length=200)
    composer: str | None = Field(default=None, max_length=200)

    parts_meta: str
    """JSON list of `PartMeta`, one entry per file, in the same order."""

    arrangers: str = Field(default="[]")
    """JSON list of `ArrangerMeta`."""

    notes: str | None = Field(default=None, max_length=NOTES_MAX)
    """What the band notes about the piece. Empty or absent: none."""

    duration_seconds: DurationSeconds = None
    """How long the band plays it, in seconds. Empty or absent: unknown."""

    files: list[UploadFile] = Field(default_factory=list)
    """The parts themselves. A piece needs at least one."""

    attachments: list[UploadFile] = Field(default_factory=list)
    """Download-only extras — a full score, a recording."""


class PieceEditForm(RequestModel):
    """What a client sends to edit one.

    `arrangers` is optional here where it is not on creation: leaving it out
    keeps the credits as they are, and sending it replaces the whole list,
    because their order is part of what is being edited.
    """

    title: str | None = Field(default=None, max_length=200)
    """The title, or absent to keep it."""

    composer: str | None = Field(default=None, max_length=200)
    """The composer. Absent removes it, unless `partial` is set."""

    partial: bool = Field(default=False)
    """Whether a title or composer left out stays as it is. An app that saves
    each field on its own sets it, so an untouched field never overwrites
    someone else's change; an empty composer then removes it. Older clients
    send the whole form, where a missing composer means none."""

    remove_part_ids: list[UUID] = Field(default_factory=list)
    part_updates: str = Field(default="[]")
    """JSON list of `PartUpdate` — relabelling or reassigning existing parts."""

    new_parts_meta: str = Field(default="[]")
    """JSON list of `PartMeta`, one entry per newly uploaded file."""

    arrangers: str | None = Field(default=None)
    """JSON list of `ArrangerMeta`, or absent to leave the credits alone."""

    is_active: bool | None = Field(default=None)
    """Whether the band still plays it, or absent to leave it as it is."""

    notes: str | None = Field(default=None, max_length=NOTES_MAX)
    """The notes, or absent to leave them as they are, partial or not: older
    clients know nothing of them. Empty removes them."""

    duration_seconds: DurationSeconds = None
    """How long the band plays it, in seconds. Absent leaves it as it is, as
    older clients know nothing of it. Empty removes it."""

    files: list[UploadFile] = Field(default_factory=list)
    """Parts to add."""

    remove_attachment_ids: list[UUID] = Field(default_factory=list)
    attachments: list[UploadFile] = Field(default_factory=list)
    """Extras to add."""


class PartResponse(AttachmentResponse):
    """A part: an attachment written for one or more desks."""

    label: str | None
    """What the band calls this voice, when the file name is not it."""

    instrument_ids: list[UUID]


class ArrangerResponse(DocModel):
    """A credit, either a member of the band or a name written down."""

    musician_id: UUID | None
    """Null when the arranger is not in the band — the name is then all there
    is, and it is stored rather than read off a profile."""

    name: str
    avatar: str | None


class PieceResponse(DocModel):
    """A piece, as `serialize_piece` sends it."""

    id: UUID
    title: str
    composer: str | None
    share_code: str
    """The code of its short link."""
    arrangers: list[ArrangerResponse]
    can_edit: bool
    """Whether this reader may change the piece — the server decides."""
    notes: str | None
    """What the band notes about the piece, written in Markdown."""

    duration_seconds: int | None
    """How long the band plays it, in seconds. Null when nobody has said."""

    is_active: bool
    """False once the band no longer plays it."""

    parts: list[PartResponse]
    attachments: list[AttachmentResponse]
    created_at: datetime
    updated_at: datetime


class PieceSummaryResponse(DocModel):
    """A piece as the library list shows it: enough to draw a row, no files."""

    id: UUID
    title: str
    composer: str | None
    part_count: int
    """How many parts are written for the band, all desks together."""

    is_active: bool


class PieceListResponse(DocModel):
    """One page of the library, alphabetically."""

    items: list[PieceSummaryResponse]
    next_cursor: str | None


class ManifestPieceResponse(DocModel):
    """One piece's files, for a client filling its offline cache."""

    id: UUID
    is_active: bool
    """An app keeps the parts of archived pieces only when asked to."""

    updated_at: datetime
    """Moves with any change to the piece, so an app knows to refresh the
    piece list it keeps offline."""

    files: list["ManifestFileResponse"]


class ManifestResponse(DocModel):
    """Every file a client needs to keep the library readable offline."""

    pieces: list[ManifestPieceResponse]


class SetlistContextResponse(DocModel):
    """Where a tune sits in the setlist it was opened from."""

    id: UUID
    name: str
    share_code: str
    """The code of the setlist's short link."""
    position: int
    size: int


class PieceDetailResponse(PieceResponse):
    """One piece, plus its neighbours in the order it was opened in.

    The neighbours follow the library's alphabet, or the setlist's own order
    when the tune was opened from one — which is also the only case where
    `setlist` is present.
    """

    previous_id: UUID | None
    next_id: UUID | None
    setlist: SetlistContextResponse | None = None


def serialize_part(part: Part) -> PartResponse:
    """Serialize a part with its instrument associations."""
    return PartResponse(
        id=part.id,
        filename=private_files.url(part.filename),
        thumbnail_url=thumbnail_url(part.filename, part.content_type),
        original_name=part.original_name,
        content_type=part.content_type,
        label=part.label,
        instrument_ids=[i.id for i in part.instruments],
        created_at=part.created_at,
    )


def serialize_arranger(arranger: PieceArranger) -> ArrangerResponse:
    """Serialize one credit, reading a member's name off their profile.

    The name is always a string, never null: a credited member stores no name of
    their own (the table's check constraint forbids it), so a profile with
    nothing to read — an account made by invitation, or somebody who never
    accepted — used to leave the field empty and fail `ArrangerResponse` for
    every reader of the piece, not just whoever entered the credit.
    """
    return ArrangerResponse(
        musician_id=arranger.musician_id,
        name=visible_name(arranger.musician) or arranger.name or "",
        avatar=visible_avatar(arranger.musician),
    )


def serialize_piece(piece: Piece, can_edit: bool) -> PieceResponse:
    """Serialize a piece with its parts and arrangers."""
    return PieceResponse(
        id=piece.id,
        title=piece.title,
        composer=piece.composer,
        share_code=piece.share_code,
        arrangers=[serialize_arranger(a) for a in piece.arrangers],
        can_edit=can_edit,
        notes=piece.notes,
        duration_seconds=piece.duration_seconds,
        is_active=piece.is_active,
        parts=[serialize_part(p) for p in piece.parts],
        attachments=[serialize_attachment(a) for a in piece.attachments],
        created_at=piece.created_at,
        updated_at=piece.updated_at,
    )


class ManifestFileResponse(DocModel):
    """One file the offline manifest tells a client to fetch."""

    url: str
    size: int
    """Stored size in bytes, so a client can budget before downloading."""

    instrument_ids: list[UUID]
    """The instruments the part is written for, so a client can show the
    download of each instrument."""


def manifest_file(part: Part) -> ManifestFileResponse:
    """A part's offline URL, stored size and instruments."""
    return ManifestFileResponse(
        url=private_files.url(part.filename),
        size=part.size,
        instrument_ids=sorted(i.id for i in part.instruments),
    )
