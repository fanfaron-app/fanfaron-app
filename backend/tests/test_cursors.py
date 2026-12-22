from base64 import b64encode
from datetime import UTC, datetime
from uuid import UUID

import pytest
from fastapi import HTTPException

from fanfaron.cursors import (
    decode_id_cursor,
    decode_index_cursor,
    decode_time_cursor,
    decode_title_cursor,
    encode_index_cursor,
    encode_time_cursor,
    encode_title_cursor,
)

ROW_ID = UUID("0193f2a4-1c2d-7e3f-8a9b-0c1d2e3f4a5b")


def _b64(text: str) -> str:
    """Base64 of a text, as a cursor is written."""
    return b64encode(text.encode()).decode()


def test_time_cursor_round_trip():
    """A time cursor reads back as the date and id it was made from."""
    at = datetime(2027, 3, 14, 20, 30, tzinfo=UTC)
    assert decode_time_cursor(encode_time_cursor(at, ROW_ID)) == (at, ROW_ID)


def test_title_cursor_round_trip():
    """A title cursor reads back as the title and id, separators included."""
    title = 'Les "copains" | d’abord'
    assert decode_title_cursor(encode_title_cursor(title, ROW_ID)) == (title, ROW_ID)


def test_index_cursor_round_trip():
    """An index cursor reads back as its position."""
    assert decode_index_cursor(encode_index_cursor(40)) == 40


def test_id_cursor_is_the_id():
    """An id cursor is the id itself."""
    assert decode_id_cursor(str(ROW_ID)) == ROW_ID


@pytest.mark.parametrize(
    ("decode", "cursor"),
    [
        (decode_time_cursor, "not base64!"),
        (decode_time_cursor, _b64("no separator")),
        (decode_time_cursor, _b64(f"not a date|{ROW_ID}")),
        (decode_time_cursor, b64encode(b"\xff\xfe").decode()),
        (decode_title_cursor, _b64("not json")),
        (decode_title_cursor, _b64("42")),
        (decode_title_cursor, _b64('["only one"]')),
        (decode_title_cursor, _b64('["title", 42]')),
        (decode_title_cursor, _b64("[" * 100_000)),
        (decode_index_cursor, _b64("forty")),
        (decode_id_cursor, "not an id"),
    ],
)
def test_unreadable_cursor_is_a_400(decode, cursor):
    """A cursor the server did not write is refused with a 400."""
    with pytest.raises(HTTPException) as caught:
        decode(cursor)

    assert caught.value.status_code == 400
    assert caught.value.detail == "Invalid cursor"
