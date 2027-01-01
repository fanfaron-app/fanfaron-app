"""let the board restore a deleted event

Revision ID: a3d7c1f0b264
Revises: f34adac4d317
Create Date: 2027-01-01

A deleted event stays for a few days, with the date of its deletion. The board
can restore it until then.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from fanfaron.models.types import TZDateTime

# revision identifiers, used by Alembic.
revision: str = "a3d7c1f0b264"
down_revision: str | None = "f34adac4d317"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.add_column(sa.Column("deleted_at", TZDateTime(), nullable=True))


def downgrade() -> None:
    # Without the column, a deleted event would be back in the agenda.
    op.execute("DELETE FROM event WHERE deleted_at IS NOT NULL")
    with op.batch_alter_table("event", schema=None) as batch_op:
        batch_op.drop_column("deleted_at")
