import hashlib
import time
from collections.abc import Iterable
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
    status,
)
from sqlalchemy import func, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.cursors import decode_title_cursor, encode_title_cursor
from fanfaron.database import get_or_404
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    HeldTopic,
    Part,
    PartInstrumentLink,
    Piece,
    PieceAttachment,
    Setlist,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    EmptyFormFields,
    require_feature,
)
from fanfaron.routers.piece_schemas import (
    ManifestPieceResponse,
    ManifestResponse,
    PieceDetailResponse,
    PieceEditForm,
    PieceForm,
    PieceListResponse,
    PieceResponse,
    PieceSummaryResponse,
    SetlistContextResponse,
    manifest_file,
    serialize_piece,
)
from fanfaron.services.activity import record_piece_added
from fanfaron.services.attachments import (
    PIECE_FILES,
)
from fanfaron.services.held_notifications import hold, hold_change, release
from fanfaron.services.pieces import (
    PartMeta,
    PartUpdate,
    add_instrument_kinds,
    build_arrangers,
    build_parts,
    can_edit_piece,
    check_limits,
    drop_unused_other_instruments,
    load_instruments,
    parse_meta_list,
    piece_query,
    read_part_files,
    resolve_instruments,
    save_attachments,
)
from fanfaron.services.search import title_matches
from fanfaron.services.storage import window_start
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.thumbnails import delete_private_files
from fanfaron.tasks import (
    schedule_held,
)

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["pieces"],
    dependencies=[Depends(require_feature("partitions"))],
)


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


def _check_known(ids: Iterable[UUID], known: Iterable[UUID], what: str) -> None:
    """Answer 404 when an id is not one of the piece's parts or attachments."""
    if not set(ids).issubset(known):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail=f"{what} not found",
        )


async def _drop(
    session: DbSession, rows: Iterable[Part | PieceAttachment], ids: set[UUID]
) -> list[str]:
    """Delete the rows whose id is listed, and return their file names."""
    dropped = [row for row in rows if row.id in ids]
    for row in dropped:
        await session.delete(row)

    return [row.filename for row in dropped]


def _apply_fields(piece: Piece, body: PieceEditForm) -> None:
    """Copy the title, composer, notes and duration that the form sends."""
    if body.title is not None:
        piece.title = body.title

    if not body.partial or body.composer is not None:
        piece.composer = body.composer or None

    if body.notes is not None:
        piece.notes = body.notes.strip() or None

    if "duration_seconds" in body.model_fields_set:
        piece.duration_seconds = body.duration_seconds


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
        piece_query()
        .where(*_search_conditions(fanfare.id, search, active))
        .order_by(func.lower(col(Piece.title)).asc(), col(Piece.id).asc())
    )

    if cursor:
        cursor_title, cursor_id = decode_title_cursor(cursor)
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
        next_cursor = encode_title_cursor(last.title, last.id)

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
    # `max(piece.updated_at)` is doing more work than it looks: `edit_piece`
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
                files=[manifest_file(part) for part in piece.parts if keep(part)],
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
    piece = await get_or_404(
        session,
        piece_query().where(Piece.id == piece_id, Piece.fanfare_id == fanfare.id),
        "Piece",
    )

    if setlist is not None and pos is not None:
        neighbors = await _setlist_neighbors(session, fanfare.id, piece, setlist, pos)
        if neighbors is not None:
            return PieceDetailResponse(
                **serialize_piece(piece, can_edit_piece(musician, piece)).model_dump(),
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
        **serialize_piece(piece, can_edit_piece(musician, piece)).model_dump(),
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

    check_limits(len(body.files), len(body.attachments))

    metas = parse_meta_list(body.parts_meta, PartMeta)
    if len(metas) != len(body.files):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Each file must have matching part metadata",
        )

    piece_id = uuid7()
    credits = await build_arrangers(session, fanfare.id, piece_id, body.arrangers)
    instruments_by_id = await load_instruments(session, fanfare.id)
    await add_instrument_kinds(session, fanfare.id, metas, instruments_by_id)
    file_contents = await read_part_files(body.files)
    attachment_contents = await PIECE_FILES.read(body.attachments)
    await ensure_room(session, fanfare, received(file_contents, attachment_contents))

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

    for part in await build_parts(piece.id, file_contents, metas, instruments_by_id):
        session.add(part)

    await save_attachments(session, piece.id, attachment_contents)

    record_piece_added(session, piece=piece, actor_id=user.id)
    held = await hold(
        session, HeldTopic.PIECE_CREATED, piece.id, user.id, before=piece.is_active
    )
    await session.commit()
    await schedule_held(HeldTopic.PIECE_CREATED, piece.id, held)

    result = await session.execute(piece_query().where(Piece.id == piece.id))
    piece = result.scalar_one()
    return serialize_piece(piece, can_edit_piece(musician, piece))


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
    piece = await get_or_404(
        session,
        piece_query().where(Piece.id == piece_id, Piece.fanfare_id == fanfare.id),
        "Piece",
    )

    if not can_edit_piece(musician, piece):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    # Omitting the field leaves the credits alone; sending one replaces the whole
    # list, since the order is part of what is being edited.
    if body.arrangers is not None:
        piece.arrangers = await build_arrangers(
            session, fanfare.id, piece.id, body.arrangers
        )

    updates = parse_meta_list(body.part_updates, PartUpdate)
    new_metas = parse_meta_list(body.new_parts_meta, PartMeta)
    if len(new_metas) != len(body.files):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Each new file must have matching part metadata",
        )

    parts_by_id = {part.id: part for part in piece.parts}
    remove_ids = set(body.remove_part_ids)
    _check_known(remove_ids, parts_by_id, "Part")
    attachments_by_id = {a.id: a for a in piece.attachments}
    remove_att_ids = set(body.remove_attachment_ids)
    _check_known(remove_att_ids, attachments_by_id, "Attachment")

    remaining = len(piece.parts) - len(remove_ids) + len(body.files)
    if remaining < 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PART_REQUIRED,
            detail="A piece must keep at least one part",
        )

    check_limits(
        remaining,
        len(piece.attachments) - len(remove_att_ids) + len(body.attachments),
    )

    instruments_by_id = await load_instruments(session, fanfare.id)
    await add_instrument_kinds(
        session, fanfare.id, [*updates, *new_metas], instruments_by_id
    )
    _check_known(
        (update.id for update in updates), parts_by_id.keys() - remove_ids, "Part"
    )

    file_contents = await read_part_files(body.files)
    attachment_contents = await PIECE_FILES.read(body.attachments)
    await ensure_room(
        session,
        fanfare,
        received(file_contents, attachment_contents),
        freed=sum(parts_by_id[i].size for i in remove_ids)
        + sum(attachments_by_id[i].size for i in remove_att_ids),
    )

    dropped_files = [
        *await _drop(session, piece.parts, remove_ids),
        *await _drop(session, piece.attachments, remove_att_ids),
    ]

    for update in updates:
        part = parts_by_id[update.id]
        part.instruments = resolve_instruments(update.instrument_ids, instruments_by_id)
        part.label = update.label
        session.add(part)

    for part in await build_parts(
        piece.id, file_contents, new_metas, instruments_by_id
    ):
        session.add(part)

    await save_attachments(session, piece.id, attachment_contents)

    _apply_fields(piece, body)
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

    piece.updated_at = datetime.now(UTC)
    session.add(piece)
    await drop_unused_other_instruments(session, fanfare.id)
    await session.commit()
    await delete_private_files(dropped_files)

    result = await session.execute(
        piece_query()
        .where(Piece.id == piece.id)
        .execution_options(populate_existing=True)
    )
    piece = result.scalar_one()
    if held_state is not None:
        topic, change_id = held_state
        await schedule_held(topic, piece.id, change_id)

    return serialize_piece(piece, can_edit_piece(musician, piece))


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
    piece = await get_or_404(
        session,
        select(Piece)
        .where(Piece.id == piece_id, Piece.fanfare_id == fanfare.id)
        .options(
            selectinload(Piece.parts).selectinload(Part.instruments),
            selectinload(Piece.attachments),
            # Read by can_edit_piece: a lazy load cannot run on an async session.
            selectinload(Piece.arrangers),
        ),
        "Piece",
    )

    if not can_edit_piece(musician, piece):
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    files = [part.filename for part in piece.parts] + [
        attachment.filename for attachment in piece.attachments
    ]
    await session.delete(piece)
    await release(session, HeldTopic.PIECE_CREATED, piece.id)
    await release(session, HeldTopic.PIECE_STATE, piece.id)
    await drop_unused_other_instruments(session, fanfare.id)
    await session.commit()
    await delete_private_files(files)
