"""let the board mark a setlist the band no longer plays as inactive

Revision ID: 5dd493d682c7
Revises: e5b8d1f3a7c2
Create Date: 2026-11-18 07:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5dd493d682c7"
down_revision: str | None = "e5b8d1f3a7c2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("setlist") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_active",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("setlist") as batch_op:
        batch_op.drop_column("is_active")
