"""drop the upcoming answers of members who left

Revision ID: a3f9c1d7e2b4
Revises: e7c31a9f5b20
Create Date: 2026-11-19 18:00:00.000000

Leaving a band now deletes the member's answers to the events still to come.
This applies the rule to the members who left before it existed. Their answers
to past events stay. The deleted answers cannot come back, so there is no
downgrade of the data.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a3f9c1d7e2b4"
down_revision: str | None = "e7c31a9f5b20"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

event = sa.table(
    "event",
    sa.column("id"),
    sa.column("start_date", sa.DateTime()),
    sa.column("end_date", sa.DateTime()),
    sa.column("all_day", sa.Boolean()),
)
musician = sa.table("musician", sa.column("id"), sa.column("left_at", sa.DateTime()))
answers = [
    sa.table(name, sa.column("event_id"), sa.column("musician_id"))
    for name in ("attendance", "attendance_notice")
]


def upgrade() -> None:
    # Dates are stored as naive UTC. "Upcoming" is the app's rule: not started
    # yet, or an all-day event whose last day is not over.
    now = datetime.now(UTC).replace(tzinfo=None)
    last_day = sa.func.coalesce(event.c.end_date, event.c.start_date)
    upcoming = sa.select(event.c.id).where(
        sa.or_(
            event.c.start_date >= now,
            sa.and_(event.c.all_day, last_day > now - timedelta(days=1)),
        )
    )
    left = sa.select(musician.c.id).where(musician.c.left_at.is_not(None))
    for table in answers:
        op.execute(
            table.delete().where(
                table.c.musician_id.in_(left), table.c.event_id.in_(upcoming)
            )
        )


def downgrade() -> None:
    """Nothing to undo: the deleted answers are gone."""
