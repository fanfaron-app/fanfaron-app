"""The team sets a band's storage quota

Revision ID: adc23c0bb365
Revises: 93a382d667a2
Create Date: 2026-12-19

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "adc23c0bb365"
down_revision: str | None = "93a382d667a2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.add_column(sa.Column("storage_quota", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.drop_column("storage_quota")
