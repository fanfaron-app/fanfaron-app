"""add fanfare playability toggle

Revision ID: f04626e9ad04
Revises: 718fc3a6d78a
Create Date: 2026-08-06 22:33:52.852472

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f04626e9ad04"
down_revision: str | None = "718fc3a6d78a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.add_column(
            sa.Column(
                "playability_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.drop_column("playability_enabled")
