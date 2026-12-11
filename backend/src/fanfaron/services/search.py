"""Search through texts, accents and case aside."""

from typing import Any

from sqlalchemy import func
from sqlmodel import col

from fanfaron.models import Piece


def holds(column: Any, search: str) -> Any:
    """Match the rows whose column holds the search, accents and case aside.

    `%` and `_` are searched as themselves, not as wildcards.
    """
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return func.unaccent(column).ilike(func.unaccent(f"%{escaped}%"), escape="\\")


def title_matches(search: str) -> Any:
    """Match the pieces whose title holds the search, accents and case aside."""
    return holds(col(Piece.title), search)
