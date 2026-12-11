"""record when an expense was decided

Revision ID: a8d4f2c6e1b3
Revises: c3a7e9d1b5f2
Create Date: 2026-11-09 22:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "a8d4f2c6e1b3"
down_revision: str | None = "c3a7e9d1b5f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the decision date, read from the feed for past decisions.

    Reimbursing or refusing an expense wrote an entry in the activity feed,
    with its date. When there is none, the last update stands in: the board
    can still edit a decided expense, so it may be a later edit.
    """
    op.add_column(
        "expense",
        sa.Column("decided_at", fanfaron.models.types.TZDateTime(), nullable=True),
    )
    op.execute(
        "UPDATE expense SET decided_at = COALESCE("
        "(SELECT MAX(activity.created_at) FROM activity"
        " WHERE activity.expense_id = expense.id"
        " AND activity.type IN ('EXPENSE_REIMBURSED', 'EXPENSE_REFUSED')),"
        " updated_at"
        ") WHERE status IN ('REIMBURSED', 'REFUSED')"
    )


def downgrade() -> None:
    """Drop the decision date."""
    op.drop_column("expense", "decided_at")
