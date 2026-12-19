"""Attachments carry their own size

Revision ID: 93a382d667a2
Revises: 4f98ee561a69
Create Date: 2026-12-19

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "93a382d667a2"
down_revision: str | None = "4f98ee561a69"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = (
    "piece_attachment",
    "event_attachment",
    "event_group_attachment",
    "announcement_attachment",
    "expense_attachment",
)


def upgrade() -> None:
    # As for part.size (2eb886435b2c): the server default lets PostgreSQL add a
    # NOT NULL column to tables that have rows, and is dropped straight away so
    # the column matches the model. Zero means "unknown" until
    # scripts/backfill_attachment_sizes.py has run.
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("size", sa.Integer(), nullable=False, server_default="0")
            )
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column("size", server_default=None)


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("size")
