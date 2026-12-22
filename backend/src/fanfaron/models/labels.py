"""How a row reads in the backoffice.

A label may show a related row, such as a musician's name, which lives on the
account. It reads it only when the query already loaded it: an async session
cannot load it on the spot. The backoffice loads what each label lists in
`LABEL_RELATIONS`.
"""

from typing import Any

from sqlalchemy import inspect
from sqlalchemy.orm import NO_VALUE

SEPARATOR = " · "


def loaded(row: Any, *path: str) -> Any:
    """The row at the end of the path, or None when a step is not loaded."""
    for relation in path:
        if row is None:
            return None

        value = inspect(row).attrs[relation].loaded_value
        row = None if value is NO_VALUE else value

    return row


def name_of(row: Any) -> str | None:
    """The name of a row, such as an account, when the row is there."""
    return None if row is None else row.name


def join(*parts: object) -> str:
    """The parts that are there, one after the other."""
    texts = (str(part) for part in parts if part is not None)
    return SEPARATOR.join(text for text in texts if text)
