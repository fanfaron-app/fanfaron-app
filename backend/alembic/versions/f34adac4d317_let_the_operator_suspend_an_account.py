"""let the operator suspend an account

Revision ID: f34adac4d317
Revises: c4e1a7d93b25
Create Date: 2026-12-22

The operator can suspend an account from the backoffice. A suspended account
cannot sign in. The reason is kept, to be sent to the person.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from fanfaron.models.types import TZDateTime

# revision identifiers, used by Alembic.
revision: str = "f34adac4d317"
down_revision: str | None = "c4e1a7d93b25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.add_column(sa.Column("suspended_at", TZDateTime(), nullable=True))
        batch_op.add_column(sa.Column("suspension_reason", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_column("suspension_reason")
        batch_op.drop_column("suspended_at")
