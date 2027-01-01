"""Hiding the deleted events and the drafts from every query.

A deleted event stays in the database while the board can restore it. A draft
waits there until the board publishes it. Every SELECT leaves both out: on its
own, in a join, in a subquery or through a relationship. The few queries that
need them ask for them, with `.execution_options(**WITH_DRAFT_EVENTS)` for
instance.

An UPDATE or a DELETE still reaches the hidden events. So does a query on a
table that refers to events, such as the answers, when it does not go through
`Event`.
"""

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from fanfaron.models import Event, Musician

_DELETED = "with_deleted_events"
_DRAFTS = "with_draft_events"

WITH_DELETED_EVENTS: dict[str, Any] = {_DELETED: True}
"""The execution option of a query that finds the deleted events too, except
the deleted drafts."""

WITH_DRAFT_EVENTS: dict[str, Any] = {_DRAFTS: True}
"""The execution option of a query that finds the drafts too."""

WITH_HIDDEN_EVENTS: dict[str, Any] = {**WITH_DELETED_EVENTS, **WITH_DRAFT_EVENTS}
"""The execution option of a query that finds every event. As the `info` of a
session, it applies to all its queries."""

_NOT_DELETED = with_loader_criteria(
    Event, lambda cls: cls.deleted_at.is_(None), include_aliases=True
)
_PUBLISHED = with_loader_criteria(
    Event, lambda cls: cls.is_draft.is_(False), include_aliases=True
)


def drafts_for(musician: Musician) -> dict[str, Any]:
    """The execution option of a query made for a musician: the board finds
    the drafts."""
    return WITH_DRAFT_EVENTS if musician.is_board else {}


@event.listens_for(Session, "do_orm_execute")
def _hide_events(state: ORMExecuteState) -> None:
    """Leave the hidden events out of a SELECT that does not ask for them.

    The option of a query follows to the relationships it loads, and a column
    loaded late belongs to an event already found.
    """
    if not state.is_select or state.is_column_load or state.is_relationship_load:
        return

    for option, criteria in ((_DELETED, _NOT_DELETED), (_DRAFTS, _PUBLISHED)):
        if not state.execution_options.get(option) and not state.session.info.get(
            option
        ):
            state.statement = state.statement.options(criteria)
