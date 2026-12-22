"""Parts carry their own size

Revision ID: 2eb886435b2c
Revises: b6d24f80e153
Create Date: 2026-08-18

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "2eb886435b2c"
down_revision: str | None = "b6d24f80e153"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # The server default is what makes this run at all: PostgreSQL refuses to
    # add a NOT NULL column to a table that already has rows without one, and
    # every deployed part is such a row. It is dropped again straight away so
    # the column matches the model, which defaults in Python — leaving it would
    # be a difference `alembic check` cannot see and nobody would remember.
    #
    # Zero is not the real size of anything. It is what the manifest used to
    # report for a file the object store could not find, so it keeps meaning
    # "unknown" until scripts/backfill_part_sizes.py has run.
    with op.batch_alter_table("part", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("size", sa.Integer(), nullable=False, server_default="0")
        )

    with op.batch_alter_table("part", schema=None) as batch_op:
        batch_op.alter_column("size", server_default=None)


def downgrade() -> None:
    with op.batch_alter_table("part", schema=None) as batch_op:
        batch_op.drop_column("size")
