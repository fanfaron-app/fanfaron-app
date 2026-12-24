"""Pieces: the query that loads one, who may edit it, and the parts, credits
and files it is built from."""

import json
import secrets
from collections.abc import Sequence
from typing import Any
from uuid import UUID

from fastapi import HTTPException, UploadFile, status
from pydantic import Field, ValidationError, model_validator
from sqlalchemy import delete, exists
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
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype
from fanfaron.services.attachments import PIECE_FILES, read_valid_files, store_files
from fanfaron.services.held_notifications import release
from fanfaron.services.storage import private_files
from fanfaron.tasks import schedule_thumbnail

ALLOWED_PART_TYPES = {"application/pdf"}
MAX_PARTS_PER_PIECE = 40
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


def parse_meta_list(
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


async def build_arrangers(
    session: AsyncSession, fanfare_id: UUID, piece_id: UUID, raw: str
) -> list[PieceArranger]:
    """Parse the credited arrangers, keeping the order they were entered in.

    Repeats are dropped rather than rejected: the same person twice is a slip of
    the form, not something worth failing a whole upload over.
    """
    metas = parse_meta_list(raw, ArrangerMeta, "Invalid arranger data")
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


def piece_query() -> SelectOfScalar[Piece]:
    """Build a base query with eager-loaded relationships."""
    return select(Piece).options(
        selectinload(Piece.parts).selectinload(Part.instruments),
        selectinload(Piece.attachments),
        selectinload(Piece.arrangers)
        .selectinload(PieceArranger.musician)
        .selectinload(Musician.user),
    )


def can_edit_piece(musician: Musician, piece: Piece) -> bool:
    """The board, and the members credited as its arrangers, may edit a piece
    and delete it. Anyone may add one."""
    return musician.is_board or any(
        arranger.musician_id == musician.id for arranger in piece.arrangers
    )


async def load_instruments(
    session: AsyncSession, fanfare_id: UUID
) -> dict[UUID, Instrument]:
    """Return the fanfare instruments keyed by id."""
    result = await session.execute(
        select(Instrument).where(Instrument.fanfare_id == fanfare_id)
    )
    return {i.id: i for i in result.scalars().all()}


async def add_instrument_kinds(
    session: AsyncSession,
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


async def drop_unused_other_instruments(
    session: AsyncSession, fanfare_id: UUID
) -> None:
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


async def delete_piece_rows(session: AsyncSession, piece: Piece) -> list[str]:
    """Delete a piece, its parts and its attachments, without committing.
    Returns their files. The piece comes with its parts, their instruments and
    its attachments loaded."""
    files = [part.filename for part in piece.parts] + [
        attachment.filename for attachment in piece.attachments
    ]
    await session.delete(piece)
    await release(session, HeldTopic.PIECE_CREATED, piece.id)
    await release(session, HeldTopic.PIECE_STATE, piece.id)
    await drop_unused_other_instruments(session, piece.fanfare_id)
    return files


async def read_part_files(
    files: list[UploadFile],
) -> list[tuple[str, bytes, str]]:
    """Validate uploaded PDF files (type and size) and return them with bytes."""
    return await read_valid_files(files, ALLOWED_PART_TYPES, ErrorCode.PDF_REQUIRED)


def resolve_instruments(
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


async def build_parts(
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
        resolve_instruments(meta.instrument_ids, instruments_by_id) for meta in metas
    ]
    parts: list[Part] = []
    for (original_name, content, content_type), meta, instruments in zip(
        file_contents, metas, resolved, strict=True
    ):
        filename = f"piece-{piece_id}-{secrets.token_hex(4)}{filetype.extension_for(content_type)}"
        await private_files.save(content, filename)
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


async def save_attachments(
    session: AsyncSession,
    piece_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
) -> None:
    """Write attachment files to disk and add PieceAttachment rows."""
    stored = await store_files(PIECE_FILES, file_contents, f"piece-{piece_id}-att")
    session.add_all(PieceAttachment(piece_id=piece_id, **columns) for columns in stored)


def check_limits(parts: int, attachments: int) -> None:
    """Refuse a piece with too many parts or too many attachments."""
    if parts > MAX_PARTS_PER_PIECE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_PARTS,
            detail=f"Maximum {MAX_PARTS_PER_PIECE} parts per piece",
            params={"max": MAX_PARTS_PER_PIECE},
        )

    PIECE_FILES.check_count(0, attachments)
