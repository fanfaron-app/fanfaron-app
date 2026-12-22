"""record whether the band was complete

Revision ID: b8e4d2a6c0f3
Revises: a7c3e5f1b9d2
Create Date: 2026-11-07 15:30:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b8e4d2a6c0f3"
down_revision: str | None = "a7c3e5f1b9d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Whether some desk of the event's band has fewer answers among `statuses`
# than it requires. It mirrors `compute_playability`: an answer counts for
# its alternate instrument, else for the musician's primary instrument.
_SHORT_DESK = """
    EXISTS (
        SELECT 1 FROM pupitre p
        WHERE p.fanfare_id = event.fanfare_id
        AND p.minimum_required > (
            SELECT count(*) FROM attendance a
            JOIN musician m ON m.id = a.musician_id
            WHERE a.event_id = event.id
            AND a.status IN ({statuses})
            AND COALESCE(a.alternate_instrument_id, m.primary_instrument_id)
                = p.instrument_id
        )
    )
"""


def upgrade() -> None:
    # The old flag counted "maybe" answers as filling a desk. Recompute the
    # state from the answers, with only "present" answers counting.
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column(
                "notified_complete",
                sa.Boolean(),
                server_default=sa.true(),
                nullable=False,
            )
        )
        batch_op.drop_column("notified_unplayable")

    short = _SHORT_DESK.format(statuses="'PRESENT'")
    op.execute(f"UPDATE event SET notified_complete = NOT {short}")


def downgrade() -> None:
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column(
                "notified_unplayable",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )
        batch_op.drop_column("notified_complete")

    short = _SHORT_DESK.format(statuses="'PRESENT', 'MAYBE'")
    op.execute(f"UPDATE event SET notified_unplayable = {short}")
