"""drop the expense columns kept for the previous release

Revision ID: 667708fc9c43
Revises: 37684dfa5e8b
Create Date: 2026-11-21 17:38:27.152805

The model stopped reading the description and the refusal reason of a claim
one release ago. The columns stayed so that the backend still running during
the deploy could read them. Every deployed backend now does without them.

Their data is already elsewhere or gone. Descriptions were cleared by
57ffff147d7e. Refusal reasons were copied to the board note by c9807e5e6f1c.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "667708fc9c43"
down_revision: str | None = "37684dfa5e8b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Drop the two columns."""
    with op.batch_alter_table("expense") as batch_op:
        batch_op.drop_column("description")
        batch_op.drop_column("refusal_reason")


def downgrade() -> None:
    """Add the two columns back, empty."""
    with op.batch_alter_table("expense") as batch_op:
        batch_op.add_column(
            sa.Column("refusal_reason", sa.String(length=2000), nullable=True)
        )
        batch_op.add_column(
            sa.Column("description", sa.String(length=500), nullable=True)
        )
