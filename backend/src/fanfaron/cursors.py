"""Pagination cursors: where the next page of a list starts.

A cursor is opaque to the client. A cursor the server cannot read gets a 400.
"""

import json
from base64 import b64decode, b64encode
from datetime import datetime
from typing import NoReturn
from uuid import UUID

from fastapi import HTTPException, status


def _invalid(exc: Exception) -> NoReturn:
    """Refuse a cursor the server did not write."""
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid cursor"
    ) from exc


def encode_time_cursor(at: datetime, row_id: UUID) -> str:
    """A cursor after a row of a list sorted by a date, then by id."""
    return b64encode(f"{at.isoformat()}|{row_id}".encode()).decode()


def decode_time_cursor(cursor: str) -> tuple[datetime, UUID]:
    """The date and id a time cursor points after."""
    try:
        date_str, id_str = b64decode(cursor).decode().split("|", 1)
        return datetime.fromisoformat(date_str), UUID(id_str)
    except ValueError as exc:
        _invalid(exc)


def encode_title_cursor(title: str, row_id: UUID) -> str:
    """A cursor after a row of a list sorted by title, then by id."""
    return b64encode(json.dumps([title, str(row_id)]).encode()).decode()


def decode_title_cursor(cursor: str) -> tuple[str, UUID]:
    """The title and id a title cursor points after."""
    try:
        title, id_str = json.loads(b64decode(cursor))
        return str(title), UUID(str(id_str))
    # Deeply nested JSON runs out of stack: a RecursionError.
    except (ValueError, TypeError, RecursionError) as exc:
        _invalid(exc)


def encode_index_cursor(index: int) -> str:
    """A cursor at a position in a list."""
    return b64encode(str(index).encode()).decode()


def decode_index_cursor(cursor: str) -> int:
    """The position an index cursor points at."""
    try:
        return int(b64decode(cursor).decode())
    except ValueError as exc:
        _invalid(exc)


def decode_id_cursor(cursor: str) -> UUID:
    """The id an id cursor points after. The id is the cursor itself."""
    try:
        return UUID(cursor)
    except ValueError as exc:
        _invalid(exc)
