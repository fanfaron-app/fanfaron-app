"""settle claims with a note instead of refusing them

Revision ID: c9807e5e6f1c
Revises: 57ffff147d7e
Create Date: 2026-11-20 15:20:00.000000

The board no longer refuses a claim: it settles it, for nothing if need be, and
may leave the musician a note. A claim refused so far becomes settled at
nothing, its reason becoming the note. The band agreed: the claims in
production are tests.

The refusal_reason column stays for now. The deploy migrates before it restarts
the backend, so the backend still running reads it, and so would a rollback to
the previous image. A later release drops it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c9807e5e6f1c"
down_revision: str | None = "57ffff147d7e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "expense",
        sa.Column("board_note", sa.String(length=2000), nullable=True),
    )
    op.execute(
        sa.text(
            "UPDATE expense SET status = 'REIMBURSED', reimbursed_amount = 0, "
            "board_note = refusal_reason WHERE status = 'REFUSED'"
        )
    )


def downgrade() -> None:
    # The refused claims stay settled for nothing: which ones they were is lost.
    op.drop_column("expense", "board_note")
