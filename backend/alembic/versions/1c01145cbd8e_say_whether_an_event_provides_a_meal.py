"""say whether an event provides a meal

Revision ID: 1c01145cbd8e
Revises: 0b151b582efe
Create Date: 2026-12-10 18:10:00.000000

Most events have no meal: the meal count and the diet a musician gives only
show on those that have one. Every existing event starts without one; the
board turns it on where there is a meal.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1c01145cbd8e"
down_revision: str | Sequence[str] | None = "0b151b582efe"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the meal flag, off for every event."""
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column(
                "meal_provided",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )


def downgrade() -> None:
    """Drop the meal flag."""
    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("meal_provided")
