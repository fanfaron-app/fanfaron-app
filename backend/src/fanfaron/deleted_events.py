"""Hiding the deleted events from every query.

A deleted event stays in the database while the board can restore it. Every
SELECT leaves it out: on its own, in a join, in a subquery or through a
relationship. The few queries that need it ask for it, with
`.execution_options(**WITH_DELETED_EVENTS)`.

An UPDATE or a DELETE still reaches the deleted events. So does a query on a
table that refers to events, such as the answers, when it does not go through
`Event`.
"""

from typing import Any

from sqlalchemy import event
from sqlalchemy.orm import ORMExecuteState, Session, with_loader_criteria

from fanfaron.models import Event

_OPTION = "with_deleted_events"

WITH_DELETED_EVENTS: dict[str, Any] = {_OPTION: True}
"""The execution option of a query that finds the deleted events too. As the
`info` of a session, it applies to all its queries."""

_LIVE = with_loader_criteria(
    Event, lambda cls: cls.deleted_at.is_(None), include_aliases=True
)


@event.listens_for(Session, "do_orm_execute")
def _hide_deleted_events(state: ORMExecuteState) -> None:
    """Leave the deleted events out of a SELECT that does not ask for them.

    The option of a query follows to the relationships it loads, and a column
    loaded late belongs to an event already found.
    """
    if (
        state.is_select
        and not state.is_column_load
        and not state.is_relationship_load
        and not state.execution_options.get(_OPTION)
        and not state.session.info.get(_OPTION)
    ):
        state.statement = state.statement.options(_LIVE)
