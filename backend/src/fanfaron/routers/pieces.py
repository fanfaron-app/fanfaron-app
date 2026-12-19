import hashlib
import json
import secrets
import time
from base64 import b64decode, b64encode
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Annotated, Any, NamedTuple
from uuid import UUID, uuid7

from fastapi import (
    APIRouter,
    Depends,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    UploadFile,
    status,
)
from pydantic import BeforeValidator, Field, ValidationError, model_validator
from sqlalchemy import delete, exists, func, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    HeldTopic,
    Instrument,
    InstrumentKind,
    Musician,
    Part,
    PartInstrumentLink,
    Piece,
    PieceArranger,
    PieceAttachment,
    Setlist,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    EmptyFormFields,
    RequestModel,
    require_feature,
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.activity import record_piece_added
from fanfaron.services.attachments import AttachmentResponse, read_valid_files
from fanfaron.services.held_notifications import hold, hold_change, release
from fanfaron.services.search import title_matches
from fanfaron.services.storage import private_files, window_start
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.thumbnails import remove as remove_thumbnail
from fanfaron.services.thumbnails import thumbnail_url
from fanfaron.services.visibility import visible_avatar, visible_name
from fanfaron.tasks import (
    schedule_held,
    schedule_thumbnail,
)

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["pieces"],
    dependencies=[Depends(require_feature("partitions"))],
)

ALLOWED_PART_TYPES = {"application/pdf"}
MAX_PARTS_PER_PIECE = 40
MAX_ATTACHMENTS_PER_PIECE = 20
MAX_ARRANGERS_PER_PIECE = 20


class PartMeta(DocModel):
    instrument_ids: list[UUID] = Field(default_factory=list)
    """Instruments this part is written for (at least one, with `instrument_kinds`)."""

    instrument_kinds: list[InstrumentKind] = Field(default_factory=list)
    """Catalog instruments the band does not play, such as the conductor. Each
    is added to the band off its line-up if it is not there yet."""

    label: str | None = Field(default=None, max_length=200)
    """Optional label to tell parts of the same instrument apart."""


class PartUpdate(PartMeta):
    id: UUID
    """ID of the existing part to update."""


class ArrangerMeta(DocModel):
    musician_id: UUID | None = Field(default=None)
    """The band member credited, when the arranger is one of them."""

    name: str | None = Field(default=None, max_length=200)
    """Written-down name, for an arranger who is not in the band."""

    @model_validator(mode="after")
    def _member_xor_name(self) -> "ArrangerMeta":
        """Reject an entry that is neither, or both."""
        self.name = (self.name or "").strip() or None
        if (self.musician_id is None) == (self.name is None):
            raise ValueError("an arranger is either a member or a name")
        return self


def _parse_meta_list(
    raw: str, model: type[DocModel], detail: str = "Invalid part metadata"
) -> list[Any]:
    """Parse a JSON array from a multipart form field into validated models."""
    try:
        items = json.loads(raw)
        if not isinstance(items, list):
            raise ValueError("expected a list")
        return [model.model_validate(item) for item in items]
    except (json.JSONDecodeError, ValidationError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        ) from exc


async def _build_arrangers(
    session: AsyncSession, fanfare_id: UUID, piece_id: UUID, raw: str
) -> list[PieceArranger]:
    """Parse the credited arrangers, keeping the order they were entered in.

    Repeats are dropped rather than rejected: the same person twice is a slip of
    the form, not something worth failing a whole upload over.
    """
    metas = _parse_meta_list(raw, ArrangerMeta, "Invalid arranger data")
    if len(metas) > MAX_ARRANGERS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ARRANGERS,
            detail=f"Maximum {MAX_ARRANGERS_PER_PIECE} arrangers per piece",
            params={"max": MAX_ARRANGERS_PER_PIECE},
        )

    musician_ids = {meta.musician_id for meta in metas if meta.musician_id}
    if musician_ids:
        # A member of this band, past or present: a credit is read off a
        # profile. Answering 404 rather than naming the reason keeps it from
        # saying whether the line exists.
        known = await session.execute(
            select(Musician.id).where(
                col(Musician.id).in_(musician_ids),
                Musician.fanfare_id == fanfare_id,
            )
        )
        if set(known.scalars().all()) != musician_ids:
            raise ApiError(
                status_code=status.HTTP_404_NOT_FOUND,
                code=ErrorCode.NOT_FOUND,
                detail="Musician not found",
            )

    arrangers: list[PieceArranger] = []
    seen: set[str] = set()
    for meta in metas:
        key = str(meta.musician_id) if meta.musician_id else f"name:{meta.name}"
        if key in seen:
            continue
        seen.add(key)
        arrangers.append(
            PieceArranger(
                piece_id=piece_id,
                position=len(arrangers),
                musician_id=meta.musician_id,
                name=meta.name,
            )
        )
    return arrangers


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
    """A piece, as `_serialize_piece` sends it."""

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


def _serialize_part(part: Part) -> PartResponse:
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


def _serialize_attachment(attachment: PieceAttachment) -> AttachmentResponse:
    """Serialize a piece-level attachment.

    Sends the same shape as `services.attachments.serialize_attachment`, which
    `PieceAttachment` would satisfy: the two are worth merging, separately.
    """
    return AttachmentResponse(
        id=attachment.id,
        filename=private_files.url(attachment.filename),
        thumbnail_url=thumbnail_url(attachment.filename, attachment.content_type),
        original_name=attachment.original_name,
        content_type=attachment.content_type,
        created_at=attachment.created_at,
    )


def _serialize_arranger(arranger: PieceArranger) -> ArrangerResponse:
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


def _serialize_piece(piece: Piece, can_edit: bool) -> PieceResponse:
    """Serialize a piece with its parts and arrangers."""
    return PieceResponse(
        id=piece.id,
        title=piece.title,
        composer=piece.composer,
        share_code=piece.share_code,
        arrangers=[_serialize_arranger(a) for a in piece.arrangers],
        can_edit=can_edit,
        notes=piece.notes,
        duration_seconds=piece.duration_seconds,
        is_active=piece.is_active,
        parts=[_serialize_part(p) for p in piece.parts],
        attachments=[_serialize_attachment(a) for a in piece.attachments],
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


def _manifest_file(part: Part) -> ManifestFileResponse:
    """A part's offline URL, stored size and instruments."""
    return ManifestFileResponse(
        url=private_files.url(part.filename),
        size=part.size,
        instrument_ids=sorted(i.id for i in part.instruments),
    )


def _piece_query() -> SelectOfScalar[Piece]:
    """Build a base query with eager-loaded relationships."""
    return select(Piece).options(
        selectinload(Piece.parts).selectinload(Part.instruments),
        selectinload(Piece.attachments),
        selectinload(Piece.arrangers)
        .selectinload(PieceArranger.musician)
        .selectinload(Musician.user),
    )


def _can_edit(musician: Musician, piece: Piece) -> bool:
    """The board, and the members credited as its arrangers, may edit a piece
    and delete it. Anyone may add one."""
    return musician.is_board or any(
        arranger.musician_id == musician.id for arranger in piece.arrangers
    )


def _encode_piece_cursor(title: str, piece_id: UUID) -> str:
    """Encode a cursor from piece sort fields (title, id)."""
    return b64encode(json.dumps([title, str(piece_id)]).encode()).decode()


def _decode_piece_cursor(cursor: str) -> tuple[str, UUID]:
    """Decode a cursor into piece sort fields."""
    try:
        title, id_str = json.loads(b64decode(cursor))
        return str(title), UUID(id_str)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid cursor",
        ) from exc


def _search_conditions(
    fanfare_id: UUID, search: str | None, active: bool | None = None
) -> list[Any]:
    """WHERE conditions scoping pieces to the fanfare, a search and a state."""
    conditions: list[Any] = [Piece.fanfare_id == fanfare_id]
    if search:
        conditions.append(title_matches(search))
    if active is not None:
        conditions.append(Piece.is_active == active)
    return conditions


async def _load_fanfare_instruments(
    session: DbSession, fanfare_id: UUID
) -> dict[UUID, Instrument]:
    """Return the fanfare instruments keyed by id."""
    result = await session.execute(
        select(Instrument).where(Instrument.fanfare_id == fanfare_id)
    )
    return {i.id: i for i in result.scalars().all()}


async def _add_instrument_kinds(
    session: DbSession,
    fanfare_id: UUID,
    metas: Sequence[PartMeta],
    instruments_by_id: dict[UUID, Instrument],
) -> None:
    """Turn each part's `instrument_kinds` into instrument ids.

    A kind the band has no instrument for gets one, off the line-up: it carries
    sheet music only. New instruments land in `instruments_by_id`.
    """
    by_kind = {i.kind: i for i in instruments_by_id.values()}
    for meta in metas:
        for kind in meta.instrument_kinds:
            instrument = by_kind.get(kind.value)
            if instrument is None:
                instrument = Instrument(
                    fanfare_id=fanfare_id,
                    kind=kind.value,
                    position=len(by_kind),
                    on_line_up=False,
                )
                session.add(instrument)
                await session.flush()
                by_kind[kind.value] = instrument
                instruments_by_id[instrument.id] = instrument
            if instrument.id not in meta.instrument_ids:
                meta.instrument_ids.append(instrument.id)


async def _drop_unused_other_instruments(session: DbSession, fanfare_id: UUID) -> None:
    """Delete the instruments off the line-up that no part is written for any
    more: they were only there for their sheet music."""
    await session.flush()
    await session.execute(
        delete(Instrument).where(
            col(Instrument.fanfare_id) == fanfare_id,
            col(Instrument.on_line_up).is_(False),
            ~exists().where(
                col(PartInstrumentLink.instrument_id) == col(Instrument.id)
            ),
        )
    )


async def _read_valid_files(
    files: list[UploadFile],
) -> list[tuple[str, bytes, str]]:
    """Validate uploaded PDF files (type and size) and return them with bytes."""
    return await read_valid_files(files, ALLOWED_PART_TYPES, ErrorCode.PDF_REQUIRED)


def _resolve_instruments(
    instrument_ids: list[UUID], instruments_by_id: dict[UUID, Instrument]
) -> list[Instrument]:
    """Map instrument ids to instruments, requiring at least one valid id."""
    if not instrument_ids:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PART_NEEDS_INSTRUMENT,
            detail="Each part must target at least one instrument",
        )
    resolved: list[Instrument] = []
    for instrument_id in instrument_ids:
        instrument = instruments_by_id.get(instrument_id)
        if instrument is None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.INVALID_INSTRUMENT,
                detail="Unknown instrument",
            )
        resolved.append(instrument)
    return resolved


def _build_parts(
    piece_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
    metas: list[PartMeta],
    instruments_by_id: dict[UUID, Instrument],
) -> list[Part]:
    """Write files to disk and build Part rows linked to their instruments.

    Every refusal comes first, then every write: an instrument id that belongs to
    another band answers 400, and resolving them in the same pass as the writes
    left the files before it in the bucket with no row to name them.
    """
    resolved = [
        _resolve_instruments(meta.instrument_ids, instruments_by_id) for meta in metas
    ]
    parts: list[Part] = []
    for (original_name, content, content_type), meta, instruments in zip(
        file_contents, metas, resolved, strict=True
    ):
        filename = f"piece-{piece_id}-{secrets.token_hex(4)}{filetype.extension_for(content_type)}"
        private_files.save(content, filename)
        schedule_thumbnail(filename, content_type)
        parts.append(
            Part(
                piece_id=piece_id,
                filename=filename,
                original_name=original_name or "part.pdf",
                content_type=content_type,
                size=len(content),
                label=meta.label,
                instruments=instruments,
            )
        )
    return parts


async def _read_valid_attachments(
    files: list[UploadFile],
) -> list[tuple[str, bytes, str]]:
    """Validate attachment files (size only) and return them with their bytes.

    Deliberately the one upload with no list of accepted types: a band keeps all
    sorts of things beside a piece of music, and none of it is any of our
    business. What used to make that safe was a list of extensions to refuse;
    what makes it safe now is that the stored name is derived from the bytes, so
    anything unrecognised lands as a ``.bin`` nobody's browser will run.
    """
    return await read_valid_files(files, allowed=None)


async def _save_attachments(
    session: DbSession,
    piece_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
) -> None:
    """Write attachment files to disk and add PieceAttachment rows."""
    # Every refusal first, then every write. `downscale` answers a decompression
    # bomb with a 400, and raising it mid-pass left the files already written in
    # the bucket with no row that names them: 26 MB a request, invisible to every
    # script here, since all of them start from the rows. Writing before the
    # commit is deliberate — see the note on deletion in `delete_event`, which is
    # the same rule seen from the other side — so what had to change is the
    # interleaving, not the order.
    prepared: list[tuple[str, bytes, str]] = []
    for original_name, content, content_type in file_contents:
        data, ctype = await images.downscale(
            content, content_type, images.ATTACHMENT_MAX_EDGE
        )
        prepared.append((original_name, data, ctype))

    for original_name, data, ctype in prepared:
        ext = filetype.extension_for(ctype)
        filename = f"piece-{piece_id}-att-{secrets.token_hex(4)}{ext}"
        private_files.save(data, filename)
        schedule_thumbnail(filename, ctype)
        session.add(
            PieceAttachment(
                piece_id=piece_id,
                filename=filename,
                original_name=original_name or "attachment",
                content_type=ctype,
                size=len(data),
            )
        )


@router.get(
    "/pieces",
    summary="List sheet music pieces",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_pieces(
    fanfare: BandFanfare,
    session: DbSession,
    search: Annotated[str | None, Query()] = None,
    active: Annotated[bool | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> PieceListResponse:
    """List the fanfare's pieces alphabetically with cursor pagination.

    `active` keeps only the pieces the band plays, or only the archived ones.
    Left out, both come.
    """
    stmt = (
        _piece_query()
        .where(*_search_conditions(fanfare.id, search, active))
        .order_by(func.lower(col(Piece.title)).asc(), col(Piece.id).asc())
    )

    if cursor:
        cursor_title, cursor_id = _decode_piece_cursor(cursor)
        piece_tuple = tuple_(func.lower(col(Piece.title)), col(Piece.id))
        cursor_tuple = (cursor_title.lower(), cursor_id)
        stmt = stmt.where(piece_tuple > cursor_tuple)

    stmt = stmt.limit(limit + 1)

    result = await session.execute(stmt)
    all_pieces = list(result.scalars().all())

    has_more = len(all_pieces) > limit
    pieces = all_pieces[:limit]

    next_cursor = None
    if has_more and pieces:
        last = pieces[-1]
        next_cursor = _encode_piece_cursor(last.title, last.id)

    return PieceListResponse(
        items=[
            PieceSummaryResponse(
                id=piece.id,
                title=piece.title,
                composer=piece.composer,
                part_count=len(piece.parts),
                is_active=piece.is_active,
            )
            for piece in pieces
        ],
        next_cursor=next_cursor,
    )


def _names_this_entity(if_none_match: str, etag: str) -> bool:
    """Whether a client's `If-None-Match` covers the tag we would send."""
    # The `W/` prefix has to come off before comparing: nginx rewrites an ETag as
    # weak whenever it gzips the response, and the client sends back exactly what
    # it was given. Comparing the strings as they arrive would therefore miss
    # every revalidation in production, while passing anywhere gzip is off.
    offered = {candidate.strip() for candidate in if_none_match.split(",")}
    return "*" in offered or etag in {c.removeprefix("W/") for c in offered}


# Raise it when the manifest gains a field: a copy cached without it is then
# not revalidated with a 304.
_MANIFEST_SHAPE = "2"


async def _manifest_validator(
    session: AsyncSession, fanfare_id: UUID, instruments: list[UUID] | None
) -> str:
    """Fingerprint everything the manifest can show, without building it."""
    # Counts as well as timestamps, because a deletion moves no timestamp: the
    # row that carried it is gone. And the link count is what catches a deleted
    # instrument, whose rows leave `part_instrument` by cascade without touching
    # any piece — the one change to a filtered manifest that nothing else here
    # would see.
    #
    # `max(piece.updated_at)` is doing more work than it looks: `update_piece`
    # stamps the piece after removing, reassigning, relabelling and adding its
    # parts, so it stands for the whole aggregate rather than the piece's own two
    # columns.
    scope = Piece.fanfare_id == fanfare_id
    # Five columns in one statement, assembled as a list because `select()` has
    # typed overloads only up to four.
    fingerprint: list[Any] = [
        select(func.count()).select_from(Piece).where(scope).scalar_subquery(),
        select(func.max(Piece.updated_at)).where(scope).scalar_subquery(),
        select(func.count())
        .select_from(Part)
        .join(Piece, col(Part.piece_id) == col(Piece.id))
        .where(scope)
        .scalar_subquery(),
        select(func.max(Part.updated_at))
        .select_from(Part)
        .join(Piece, col(Part.piece_id) == col(Piece.id))
        .where(scope)
        .scalar_subquery(),
        select(func.count())
        .select_from(PartInstrumentLink)
        .join(Part, col(PartInstrumentLink.part_id) == col(Part.id))
        .join(Piece, col(Part.piece_id) == col(Piece.id))
        .where(scope)
        .scalar_subquery(),
    ]
    row = (await session.execute(select(*fingerprint))).one()

    # The signature window, because every URL in the body carries a signature
    # made as of its start: the body is stable byte for byte inside a window and
    # entirely different across one, whether or not anything was edited.
    #
    # And the desks, because they decide which parts are listed at all. The URL
    # already keys the browser's cache, so this only guards against a validator
    # arriving with a request it was not made for.
    desks = ",".join(sorted(str(i) for i in instruments)) if instruments else "all"
    material = "|".join(
        [
            *(str(value) for value in row),
            str(window_start(time.time())),
            desks,
            _MANIFEST_SHAPE,
        ]
    )
    return hashlib.sha256(material.encode()).hexdigest()[:32]


@router.get(
    "/pieces/manifest",
    summary="List all part files for offline sync",
    # Spelled out here, against the convention of describing a response by its
    # return annotation: answering 304 forces a union with `Response`, which
    # FastAPI cannot turn into a schema. `response_model=None` would be the other
    # way out and would leave the body undocumented.
    response_model=ManifestResponse,
    responses={
        304: {"description": "Unchanged since the client's copy"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def pieces_manifest(
    fanfare: BandFanfare,
    session: DbSession,
    response: Response,
    instruments: Annotated[list[UUID] | None, Query()] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> ManifestResponse | Response:
    """List each piece's part files (with size) so the app can keep it offline.

    `instruments` narrows the files down to the parts written for those
    instruments — a whole band's library is about nine times the one desk a
    musician plays. Every piece stays listed even when none of its parts match,
    so the app can still cache its metadata and open it offline.

    Answers 304 when the client's copy is current. A whole library is 40 kB
    gzipped and is asked for again on every foreground resume and every
    reconnection, which is exactly when the network is worst.
    """
    etag = f'"{await _manifest_validator(session, fanfare.id, instruments)}"'
    # `no-cache` means "hold it, but ask before reusing it" — the browser keeps
    # the body and revalidates on its own, so nothing in the app has to know a
    # 304 happened. `private` because every URL in there is a signed credential,
    # which no shared cache may keep.
    caching = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if if_none_match is not None and _names_this_entity(if_none_match, etag):
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=caching)

    response.headers.update(caching)
    result = await session.execute(
        select(Piece)
        .options(selectinload(Piece.parts).selectinload(Part.instruments))
        .where(Piece.fanfare_id == fanfare.id)
    )
    pieces = result.scalars().all()
    wanted = set(instruments) if instruments else None

    def keep(part: Part) -> bool:
        return wanted is None or any(i.id in wanted for i in part.instruments)

    return ManifestResponse(
        pieces=[
            ManifestPieceResponse(
                id=piece.id,
                is_active=piece.is_active,
                updated_at=piece.updated_at,
                files=[_manifest_file(part) for part in piece.parts if keep(part)],
            )
            for piece in pieces
        ]
    )


class SetlistNeighbors(NamedTuple):
    """A tune's neighbours inside a setlist, and where it sits in it."""

    previous_id: UUID | None
    next_id: UUID | None
    setlist: SetlistContextResponse


async def _setlist_neighbors(
    session: AsyncSession,
    fanfare_id: UUID,
    piece: Piece,
    setlist_id: UUID,
    pos: int,
) -> SetlistNeighbors | None:
    """Neighbors of a piece within a setlist by display index; None if invalid."""
    result = await session.execute(
        select(Setlist)
        .options(selectinload(Setlist.items))
        .where(Setlist.id == setlist_id)
        .execution_options(populate_existing=True)
    )
    setlist = result.scalar_one_or_none()
    if not setlist or setlist.fanfare_id != fanfare_id:
        return None

    items = sorted(setlist.items, key=lambda item: item.position)
    if pos < 0 or pos >= len(items) or items[pos].piece_id != piece.id:
        return None

    previous_id = items[pos - 1].piece_id if pos > 0 else None
    next_id = items[pos + 1].piece_id if pos < len(items) - 1 else None
    return SetlistNeighbors(
        previous_id=previous_id,
        next_id=next_id,
        setlist=SetlistContextResponse(
            id=setlist.id,
            name=setlist.name,
            share_code=setlist.share_code,
            position=pos,
            size=len(items),
        ),
    )


@router.get(
    "/pieces/{piece_id}",
    summary="Get piece detail",
    response_model=PieceDetailResponse,
    # `setlist` is absent, not null, when the tune was not opened from one —
    # which is the contract the callers already read and the tests already
    # assert. A default would have made it always present; excluding what the
    # serializer did not set keeps the two apart. Every other field is required,
    # so nothing else can be dropped by this.
    response_model_exclude_unset=True,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Piece not found"},
    },
)
async def get_piece(
    piece_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    search: Annotated[str | None, Query()] = None,
    setlist: Annotated[UUID | None, Query()] = None,
    pos: Annotated[int | None, Query()] = None,
) -> PieceDetailResponse:
    """Get a piece with its parts and neighbors (library or setlist order)."""
    result = await session.execute(_piece_query().where(Piece.id == piece_id))
    piece = result.scalar_one_or_none()

    if not piece or piece.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Piece not found",
        )

    if setlist is not None and pos is not None:
        neighbors = await _setlist_neighbors(session, fanfare.id, piece, setlist, pos)
        if neighbors is not None:
            return PieceDetailResponse(
                **_serialize_piece(piece, _can_edit(musician, piece)).model_dump(),
                previous_id=neighbors.previous_id,
                next_id=neighbors.next_id,
                setlist=neighbors.setlist,
            )

    # The neighbours share the piece's state, as the list does: the active
    # pieces by default, the archived ones in the archives.
    conditions = _search_conditions(fanfare.id, search, piece.is_active)
    piece_tuple = tuple_(func.lower(col(Piece.title)), col(Piece.id))
    ref_tuple = (piece.title.lower(), piece.id)

    prev_result = await session.execute(
        select(Piece.id)
        .where(*conditions, piece_tuple < ref_tuple)
        .order_by(func.lower(col(Piece.title)).desc(), col(Piece.id).desc())
        .limit(1)
    )
    previous_id = prev_result.scalar_one_or_none()

    next_result = await session.execute(
        select(Piece.id)
        .where(*conditions, piece_tuple > ref_tuple)
        .order_by(func.lower(col(Piece.title)).asc(), col(Piece.id).asc())
        .limit(1)
    )
    next_id = next_result.scalar_one_or_none()

    # `setlist` is deliberately not passed: leaving it unset is what keeps it
    # absent rather than null under `response_model_exclude_unset`, which is the
    # contract the callers read. Passing None here would send `"setlist": null`.
    return PieceDetailResponse(
        **_serialize_piece(piece, _can_edit(musician, piece)).model_dump(),
        previous_id=previous_id,
        next_id=next_id,
    )


@router.post(
    "/pieces",
    summary="Add a piece with its parts",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        400: {"description": "Invalid data"},
    },
)
async def create_piece(
    body: Annotated[PieceForm, Form(media_type="multipart/form-data")],
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> PieceResponse:
    """Create a piece with its parts and optional download-only attachments."""
    if not body.files:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PART_REQUIRED,
            detail="At least one part is required",
        )
    if len(body.files) > MAX_PARTS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_PARTS,
            detail=f"Maximum {MAX_PARTS_PER_PIECE} parts per piece",
            params={"max": MAX_PARTS_PER_PIECE},
        )
    if len(body.attachments) > MAX_ATTACHMENTS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS_PER_PIECE} attachments per piece",
            params={"max": MAX_ATTACHMENTS_PER_PIECE},
        )

    metas = _parse_meta_list(body.parts_meta, PartMeta)
    if len(metas) != len(body.files):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Each file must have matching part metadata",
        )

    piece_id = uuid7()
    credits = await _build_arrangers(session, fanfare.id, piece_id, body.arrangers)
    instruments_by_id = await _load_fanfare_instruments(session, fanfare.id)
    await _add_instrument_kinds(session, fanfare.id, metas, instruments_by_id)
    file_contents = await _read_valid_files(body.files)
    attachment_contents = await _read_valid_attachments(body.attachments)
    await ensure_room(session, fanfare.id, received(file_contents, attachment_contents))

    piece = Piece(
        id=piece_id,
        fanfare_id=fanfare.id,
        title=body.title,
        composer=body.composer,
        notes=(body.notes or "").strip() or None,
        duration_seconds=body.duration_seconds,
        arrangers=credits,
    )
    session.add(piece)
    await session.flush()

    for part in _build_parts(piece.id, file_contents, metas, instruments_by_id):
        session.add(part)
    await _save_attachments(session, piece.id, attachment_contents)

    record_piece_added(session, piece=piece, actor_id=user.id)
    held = await hold(
        session, HeldTopic.PIECE_CREATED, piece.id, user.id, before=piece.is_active
    )
    await session.commit()
    await schedule_held(HeldTopic.PIECE_CREATED, piece.id, held)

    result = await session.execute(_piece_query().where(Piece.id == piece.id))
    piece = result.scalar_one()
    return _serialize_piece(piece, _can_edit(musician, piece))


@router.patch(
    "/pieces/{piece_id}",
    summary="Edit a piece",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not allowed"},
        404: {"description": "Piece not found"},
        400: {"description": "Invalid data"},
    },
)
async def edit_piece(
    piece_id: UUID,
    body: Annotated[PieceEditForm, Form(media_type="multipart/form-data")],
    empty: EmptyFormFields,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> PieceResponse:
    """Edit a piece: rename, reassign, remove/add parts and attachments."""
    body = body.with_empty_values(empty)
    result = await session.execute(_piece_query().where(Piece.id == piece_id))
    piece = result.scalar_one_or_none()

    if not piece or piece.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Piece not found",
        )

    if not _can_edit(musician, piece):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    # Omitting the field leaves the credits alone; sending one replaces the whole
    # list, since the order is part of what is being edited.
    if body.arrangers is not None:
        piece.arrangers = await _build_arrangers(
            session, fanfare.id, piece.id, body.arrangers
        )

    updates = _parse_meta_list(body.part_updates, PartUpdate)
    new_metas = _parse_meta_list(body.new_parts_meta, PartMeta)
    if len(new_metas) != len(body.files):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Each new file must have matching part metadata",
        )

    parts_by_id = {part.id: part for part in piece.parts}
    remove_ids = set(body.remove_part_ids)
    if not remove_ids.issubset(parts_by_id.keys()):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Part not found",
        )

    remaining = len(piece.parts) - len(remove_ids) + len(body.files)
    if remaining < 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PART_REQUIRED,
            detail="A piece must keep at least one part",
        )
    if remaining > MAX_PARTS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_PARTS,
            detail=f"Maximum {MAX_PARTS_PER_PIECE} parts per piece",
            params={"max": MAX_PARTS_PER_PIECE},
        )

    attachments_by_id = {a.id: a for a in piece.attachments}
    remove_att_ids = set(body.remove_attachment_ids)
    if not remove_att_ids.issubset(attachments_by_id.keys()):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Attachment not found",
        )
    remaining_attachments = (
        len(piece.attachments) - len(remove_att_ids) + len(body.attachments)
    )
    if remaining_attachments > MAX_ATTACHMENTS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS_PER_PIECE} attachments per piece",
            params={"max": MAX_ATTACHMENTS_PER_PIECE},
        )

    instruments_by_id = await _load_fanfare_instruments(session, fanfare.id)
    await _add_instrument_kinds(
        session, fanfare.id, [*updates, *new_metas], instruments_by_id
    )

    for update in updates:
        part = parts_by_id.get(update.id)
        if part is None or update.id in remove_ids:
            raise ApiError(
                status_code=status.HTTP_404_NOT_FOUND,
                code=ErrorCode.NOT_FOUND,
                detail="Part not found",
            )

    file_contents = await _read_valid_files(body.files)
    attachment_contents = await _read_valid_attachments(body.attachments)
    await ensure_room(
        session,
        fanfare.id,
        received(file_contents, attachment_contents),
        freed=sum(parts_by_id[i].size for i in remove_ids)
        + sum(attachments_by_id[i].size for i in remove_att_ids),
    )

    for part in piece.parts:
        if part.id in remove_ids:
            private_files.delete(part.filename)
            remove_thumbnail(part.filename)
            await session.delete(part)

    for attachment in piece.attachments:
        if attachment.id in remove_att_ids:
            private_files.delete(attachment.filename)
            remove_thumbnail(attachment.filename)
            await session.delete(attachment)

    for update in updates:
        part = parts_by_id[update.id]
        part.instruments = _resolve_instruments(
            update.instrument_ids, instruments_by_id
        )
        part.label = update.label
        session.add(part)

    for part in _build_parts(piece.id, file_contents, new_metas, instruments_by_id):
        session.add(part)
    await _save_attachments(session, piece.id, attachment_contents)

    if body.title is not None:
        piece.title = body.title
    if not body.partial or body.composer is not None:
        piece.composer = body.composer or None
    held_state = None
    if body.is_active is not None and body.is_active != piece.is_active:
        held_state = await hold_change(
            session,
            HeldTopic.PIECE_CREATED,
            HeldTopic.PIECE_STATE,
            piece.id,
            musician.user_id,
            piece.is_active,
        )
        piece.is_active = body.is_active
    if body.notes is not None:
        piece.notes = body.notes.strip() or None
    if "duration_seconds" in body.model_fields_set:
        piece.duration_seconds = body.duration_seconds
    piece.updated_at = datetime.now(UTC)
    session.add(piece)
    await _drop_unused_other_instruments(session, fanfare.id)
    await session.commit()

    result = await session.execute(
        _piece_query()
        .where(Piece.id == piece.id)
        .execution_options(populate_existing=True)
    )
    piece = result.scalar_one()
    if held_state is not None:
        topic, change_id = held_state
        await schedule_held(topic, piece.id, change_id)
    return _serialize_piece(piece, _can_edit(musician, piece))


@router.delete(
    "/pieces/{piece_id}",
    summary="Delete a piece",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not allowed"},
        404: {"description": "Piece not found"},
    },
)
async def delete_piece(
    piece_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete a piece and all its parts. Author or board only."""
    result = await session.execute(
        select(Piece)
        .where(Piece.id == piece_id)
        .options(
            selectinload(Piece.parts).selectinload(Part.instruments),
            selectinload(Piece.attachments),
            # Read by _can_edit: a lazy load cannot run on an async session.
            selectinload(Piece.arrangers),
        )
    )
    piece = result.scalar_one_or_none()

    if not piece or piece.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Piece not found",
        )

    if not _can_edit(musician, piece):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    for part in piece.parts:
        private_files.delete(part.filename)
        remove_thumbnail(part.filename)
    for attachment in piece.attachments:
        private_files.delete(attachment.filename)
        remove_thumbnail(attachment.filename)

    await session.delete(piece)
    await release(session, HeldTopic.PIECE_CREATED, piece.id)
    await release(session, HeldTopic.PIECE_STATE, piece.id)
    await _drop_unused_other_instruments(session, fanfare.id)
    await session.commit()
