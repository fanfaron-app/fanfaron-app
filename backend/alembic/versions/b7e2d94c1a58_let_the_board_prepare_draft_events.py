"""let the board prepare draft events

Revision ID: b7e2d94c1a58
Revises: a3d7c1f0b264
Create Date: 2027-01-01

Only the board sees a draft, until it publishes it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e2d94c1a58"
down_revision: str | None = "a3d7c1f0b264"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_draft", sa.Boolean(), server_default=sa.false(), nullable=False
            )
        )


def downgrade() -> None:
    # Without the column, the whole band would see the drafts.
    op.execute("DELETE FROM event WHERE is_draft")
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.drop_column("is_draft")
