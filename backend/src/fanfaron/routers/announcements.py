import secrets
from base64 import b64decode, b64encode
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from pydantic import Field
from sqlalchemy import tuple_
from sqlalchemy.orm import selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    AnnouncementReadReceipt,
    HeldTopic,
    Musician,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    BoardMember,
    CurrentUser,
    DbSession,
    RequestModel,
    SuccessResponse,
    allowed_when_read_only,
    require_board,
    require_feature,
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.activity import (
    record_announcement_published,
)
from fanfaron.services.attachments import (
    ALLOWED_ATTACHMENT_TYPES,
    MAX_ATTACHMENTS,
    AttachmentResponse,
    read_valid_files,
    serialize_attachment,
)
from fanfaron.services.held_notifications import hold
from fanfaron.services.roster import has_left
from fanfaron.services.storage import private_files
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.thumbnails import remove as remove_thumbnail
from fanfaron.services.visibility import visible_identity, visible_name
from fanfaron.tasks import schedule_held, schedule_thumbnail

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["announcements"],
    dependencies=[Depends(require_feature("announcements"))],
)


class Direction(StrEnum):
    older = "older"
    newer = "newer"


class AnnouncementForm(RequestModel):
    """What a client sends to publish an announcement.

    Fields and attachments in one model, because they arrive in one multipart
    body and are checked against each other — the attachment limit counts what
    is being added.
    """

    content: str = Field(min_length=1)
    """Markdown body. An announcement with nothing in it is not one."""

    title: str | None = Field(default=None, max_length=200)
    """Optional heading — many announcements are a sentence and need none."""

    files: list[UploadFile] = Field(default_factory=list)
    """Attachments to add."""


class AnnouncementUpdateForm(AnnouncementForm):
    """What a client sends to edit one: the same, plus what to drop and reorder."""

    remove_attachment_ids: list[UUID] = Field(default_factory=list)
    """Attachments to detach and delete."""

    attachment_order: list[str] = Field(default_factory=list)
    """Every attachment id in its new order, kept and freshly added alike."""


class AnnouncementSummaryResponse(DocModel):
    """An announcement, in one band or across them.

    The author's contact fields are what a given reader is allowed to see, not
    what the account holds: they are null unless the sharing flags say
    otherwise, which is why they are optional here.
    """

    id: UUID
    title: str | None
    """Optional — an announcement is its body, and many have no heading."""

    content: str
    author_name: str
    author_avatar: str | None
    author_email: str | None
    author_phone: str | None
    created_at: datetime


class AnnouncementResponse(AnnouncementSummaryResponse):
    """An announcement of the band, as `_serialize_announcement` sends it."""

    share_code: str
    """The code of its short link."""
    author_musician_id: UUID
    author_has_left: bool
    """No longer in the band: their contact details are no longer served."""

    attachments: list[AttachmentResponse]


class AnnouncementListResponse(DocModel):
    """One page of announcements, newest first unless asked otherwise."""

    items: list[AnnouncementResponse]
    next_cursor: str | None
    """The cursor for the page after this one, or null at the end."""


def _serialize_announcement(
    announcement: Announcement, *, viewer_is_board: bool, viewer_user_id: UUID
) -> AnnouncementResponse:
    """Serialize an announcement with author info and attachments. The author's
    contact fields are filtered for non-board viewers per their sharing flags."""
    author = announcement.author
    name = visible_name(author)
    author_email, author_phone, avatar = (
        visible_identity(
            author, viewer_is_board=viewer_is_board, viewer_user_id=viewer_user_id
        )
        if author is not None
        else (None, None, None)
    )
    return AnnouncementResponse(
        id=announcement.id,
        title=announcement.title,
        content=announcement.content,
        share_code=announcement.share_code,
        author_musician_id=announcement.author_id,
        author_has_left=author is None or has_left(author),
        author_name=name,
        author_avatar=avatar,
        author_email=author_email,
        author_phone=author_phone,
        attachments=[
            serialize_attachment(a)
            for a in sorted(announcement.attachments, key=lambda a: a.position)
        ],
        created_at=announcement.created_at,
    )


def _announcement_stmt(announcement_id: UUID) -> SelectOfScalar[Announcement]:
    """Build a query for one announcement with author and attachments loaded."""
    return (
        select(Announcement)
        .where(Announcement.id == announcement_id)
        .options(
            selectinload(Announcement.author).selectinload(Musician.user),
            selectinload(Announcement.attachments),
        )
    )


async def _save_attachments(
    session: DbSession,
    announcement_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
) -> list[AnnouncementAttachment]:
    """Write validated files to disk and add attachment rows to the session."""
    created: list[AnnouncementAttachment] = []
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
        filename = f"announcement-{announcement_id}-{secrets.token_hex(4)}{ext}"
        private_files.save(data, filename)
        schedule_thumbnail(filename, ctype)
        attachment = AnnouncementAttachment(
            announcement_id=announcement_id,
            filename=filename,
            original_name=original_name or "attachment",
            content_type=ctype,
            size=len(data),
        )
        session.add(attachment)
        created.append(attachment)
    return created


def _resolve_order_token(
    token: str,
    kept_by_id: dict[str, AnnouncementAttachment],
    created: list[AnnouncementAttachment],
) -> AnnouncementAttachment | None:
    """Map an ordering token to an attachment, or None if it matches none.

    Existing attachments are referenced by their UUID; newly uploaded files by
    ``new:<index>`` where the index points into the freshly created list.
    """
    if token.startswith("new:"):
        index = token.removeprefix("new:")
        if not index.isdigit() or int(index) >= len(created):
            return None
        return created[int(index)]
    return kept_by_id.get(token)


def _apply_attachment_order(
    order_tokens: list[str],
    kept: list[AnnouncementAttachment],
    created: list[AnnouncementAttachment],
) -> None:
    """Assign positions to attachments following the requested order.

    Any attachment not referenced by the tokens keeps a stable slot at the end.
    """
    kept_by_id = {str(a.id): a for a in kept}
    ordered: list[AnnouncementAttachment] = []
    seen: set[UUID] = set()
    for token in order_tokens:
        attachment = _resolve_order_token(token, kept_by_id, created)
        if attachment is not None and attachment.id not in seen:
            ordered.append(attachment)
            seen.add(attachment.id)
    for attachment in [*kept, *created]:
        if attachment.id not in seen:
            ordered.append(attachment)
            seen.add(attachment.id)
    for position, attachment in enumerate(ordered):
        attachment.position = position


def _encode_announcement_cursor(created_at: datetime, announcement_id: UUID) -> str:
    """Encode a cursor from announcement sort fields."""
    return b64encode(f"{created_at.isoformat()}|{announcement_id}".encode()).decode()


def _decode_announcement_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode a cursor into announcement sort fields."""
    try:
        decoded = b64decode(cursor).decode()
        date_str, id_str = decoded.split("|", 1)
        return datetime.fromisoformat(date_str), UUID(id_str)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid cursor",
        ) from exc


@router.get(
    "/announcements",
    summary="List announcements",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_announcements(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
    around_id: Annotated[UUID | None, Query()] = None,
    direction: Annotated[Direction, Query()] = Direction.older,
) -> AnnouncementListResponse:
    """List announcements for the fanfare with cursor-based pagination.

    Supports two modes:
    - Standard cursor pagination (default): pass `cursor` for next page.
    - Neighbor lookup: pass `around_id` with `direction` to get announcements
      older or newer than the given announcement.
    """
    base_filter = Announcement.fanfare_id == fanfare.id

    is_newer = direction == Direction.newer

    if is_newer:
        stmt = (
            select(Announcement)
            .where(base_filter)
            .order_by(col(Announcement.created_at).asc(), col(Announcement.id).asc())
        )
    else:
        stmt = (
            select(Announcement)
            .where(base_filter)
            .order_by(col(Announcement.created_at).desc(), col(Announcement.id).desc())
        )

    ann_tuple = tuple_(col(Announcement.created_at), col(Announcement.id))

    if around_id:
        ref_result = await session.execute(
            select(Announcement.created_at, Announcement.id).where(
                Announcement.id == around_id, base_filter
            )
        )
        ref = ref_result.one_or_none()
        if not ref:
            return AnnouncementListResponse(items=[], next_cursor=None)
        ref_tuple = (ref[0], ref[1])
        if is_newer:
            stmt = stmt.where(ann_tuple > ref_tuple)
        else:
            stmt = stmt.where(ann_tuple < ref_tuple)
    elif cursor:
        cursor_date, cursor_id = _decode_announcement_cursor(cursor)
        cursor_tuple = (cursor_date, cursor_id)
        ann_tuple = tuple_(col(Announcement.created_at), col(Announcement.id))
        if is_newer:
            stmt = stmt.where(ann_tuple > cursor_tuple)
        else:
            stmt = stmt.where(ann_tuple < cursor_tuple)

    stmt = stmt.limit(limit + 1).options(
        selectinload(Announcement.author).selectinload(Musician.user),
        selectinload(Announcement.attachments),
    )

    result = await session.execute(stmt)
    all_announcements = list(result.scalars().all())

    has_more = len(all_announcements) > limit
    announcements = all_announcements[:limit]

    # For newer direction, results come in ASC order; reverse to keep newest-first
    if is_newer:
        announcements.reverse()

    next_cursor = None
    if has_more and announcements:
        last = announcements[-1] if not is_newer else announcements[0]
        next_cursor = _encode_announcement_cursor(last.created_at, last.id)

    return AnnouncementListResponse(
        items=[
            _serialize_announcement(
                a, viewer_is_board=musician.is_board, viewer_user_id=user.id
            )
            for a in announcements
        ],
        next_cursor=next_cursor,
    )


@router.get(
    "/announcements/{announcement_id}",
    summary="Get announcement",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Announcement not found"},
    },
)
async def get_announcement(
    announcement_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> AnnouncementResponse:
    """Get a single announcement."""
    result = await session.execute(
        _announcement_stmt(announcement_id).where(Announcement.fanfare_id == fanfare.id)
    )
    announcement = result.scalar_one_or_none()
    if not announcement:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Announcement not found",
        )

    return _serialize_announcement(
        announcement, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.post(
    "/announcements",
    summary="Create announcement",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
)
async def create_announcement(
    body: Annotated[AnnouncementForm, Form(media_type="multipart/form-data")],
    fanfare: BandFanfare,
    musician: BoardMember,
    user: CurrentUser,
    session: DbSession,
) -> AnnouncementResponse:
    """Create a new announcement with optional attachments (board members only)."""
    if len(body.files) > MAX_ATTACHMENTS:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS} attachments",
            params={"max": MAX_ATTACHMENTS},
        )

    file_contents = await read_valid_files(body.files, ALLOWED_ATTACHMENT_TYPES)
    await ensure_room(session, fanfare.id, received(file_contents))

    announcement = Announcement(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title=body.title or None,
        content=body.content,
    )
    session.add(announcement)
    await session.flush()

    created = await _save_attachments(session, announcement.id, file_contents)
    for position, attachment in enumerate(created):
        attachment.position = position

    record_announcement_published(
        session,
        announcement=announcement,
        actor_id=user.id,
    )
    held = await hold(session, HeldTopic.ANNOUNCEMENT_CREATED, announcement.id, user.id)
    await session.commit()
    await schedule_held(HeldTopic.ANNOUNCEMENT_CREATED, announcement.id, held)

    result = await session.execute(_announcement_stmt(announcement.id))
    announcement = result.scalar_one()

    return _serialize_announcement(
        announcement, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.patch(
    "/announcements/{announcement_id}",
    summary="Update announcement",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Announcement not found"},
    },
)
async def update_announcement(
    announcement_id: UUID,
    body: Annotated[AnnouncementUpdateForm, Form(media_type="multipart/form-data")],
    fanfare: BandFanfare,
    musician: BoardMember,
    user: CurrentUser,
    session: DbSession,
) -> AnnouncementResponse:
    """Update an announcement and its attachments (board members only)."""
    result = await session.execute(
        _announcement_stmt(announcement_id).where(Announcement.fanfare_id == fanfare.id)
    )
    announcement = result.scalar_one_or_none()
    if not announcement:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Announcement not found",
        )

    # Attachments: enforce the per-announcement limit, then apply removals/additions.
    remove_ids = set(body.remove_attachment_ids)
    kept = sorted(
        (a for a in announcement.attachments if a.id not in remove_ids),
        key=lambda a: a.position,
    )
    if len(kept) + len(body.files) > MAX_ATTACHMENTS:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS} attachments",
            params={"max": MAX_ATTACHMENTS},
        )
    file_contents = await read_valid_files(body.files, ALLOWED_ATTACHMENT_TYPES)
    await ensure_room(
        session,
        fanfare.id,
        received(file_contents),
        freed=sum(a.size for a in announcement.attachments if a.id in remove_ids),
    )

    for att in announcement.attachments:
        if att.id in remove_ids:
            private_files.delete(att.filename)
            remove_thumbnail(att.filename)
            await session.delete(att)

    created = await _save_attachments(session, announcement.id, file_contents)
    _apply_attachment_order(body.attachment_order, kept, created)

    announcement.title = body.title or None
    announcement.content = body.content
    announcement.updated_at = datetime.now(UTC)
    session.add(announcement)
    await session.commit()

    result = await session.execute(
        _announcement_stmt(announcement.id).execution_options(populate_existing=True)
    )
    announcement = result.scalar_one()

    return _serialize_announcement(
        announcement, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.delete(
    "/announcements/{announcement_id}",
    summary="Delete announcement",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Announcement not found"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_announcement(
    announcement_id: UUID,
    fanfare: BandFanfare,
    session: DbSession,
) -> None:
    """Delete an announcement (board members only)."""
    result = await session.execute(
        select(Announcement)
        .where(
            Announcement.id == announcement_id, Announcement.fanfare_id == fanfare.id
        )
        .options(selectinload(Announcement.attachments))
    )
    announcement = result.scalar_one_or_none()
    if not announcement:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Announcement not found",
        )

    for att in announcement.attachments:
        private_files.delete(att.filename)
        remove_thumbnail(att.filename)

    await session.delete(announcement)
    await session.commit()


@router.post(
    "/announcements/mark-read",
    summary="Mark all announcements as read",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
@allowed_when_read_only
async def mark_announcements_read(
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> SuccessResponse:
    """Create read receipts for all unread announcements in this fanfare."""
    # Get all announcement IDs for this fanfare
    ann_result = await session.execute(
        select(Announcement.id).where(Announcement.fanfare_id == fanfare.id)
    )
    announcement_ids = [row[0] for row in ann_result.all()]

    if not announcement_ids:
        return SuccessResponse(success=True)

    # Get already-read announcement IDs
    read_result = await session.execute(
        select(AnnouncementReadReceipt.announcement_id).where(
            col(AnnouncementReadReceipt.announcement_id).in_(announcement_ids),
            AnnouncementReadReceipt.musician_id == musician.id,
        )
    )
    already_read = {row[0] for row in read_result.all()}

    # Create receipts for unread ones
    for ann_id in announcement_ids:
        if ann_id not in already_read:
            session.add(
                AnnouncementReadReceipt(
                    announcement_id=ann_id,
                    musician_id=musician.id,
                )
            )

    await session.commit()
    return SuccessResponse(success=True)
