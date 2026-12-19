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
    # The server default stays: the API still running during the deploy, or an
    # older one after a rollback, inserts attachments without a size. Zero means
    # "unknown" until scripts/backfill_attachment_sizes.py has run.
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column("size", sa.Integer(), nullable=False, server_default="0")
            )


def downgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column("size")
