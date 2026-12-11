"""keep sheet music for instruments off the line-up

Revision ID: 7e3a9c1d2b40
Revises: 1c01145cbd8e
Create Date: 2026-12-11 01:30:00.000000

A band can hold parts for an instrument it does not play, the conductor's
score first. Such an instrument stays off the line-up: no section, no
minimum, no musician. Every existing instrument is on the line-up.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "7e3a9c1d2b40"
down_revision: str | Sequence[str] | None = "1c01145cbd8e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the line-up flag, on for every instrument."""
    with op.batch_alter_table("instrument") as batch_op:
        batch_op.add_column(
            sa.Column(
                "on_line_up",
                sa.Boolean(),
                server_default=sa.true(),
                nullable=False,
            )
        )


def downgrade() -> None:
    """Drop the instruments off the line-up, then the flag."""
    op.execute("DELETE FROM instrument WHERE NOT on_line_up")
    with op.batch_alter_table("instrument") as batch_op:
        batch_op.drop_column("on_line_up")
