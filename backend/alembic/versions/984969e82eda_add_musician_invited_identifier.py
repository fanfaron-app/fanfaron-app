"""add musician invited identifier

Revision ID: 984969e82eda
Revises: 1755af41eb8a
Create Date: 2026-08-14 15:51:47.700823

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "984969e82eda"
down_revision: str | None = "1755af41eb8a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Left null on existing rows on purpose: the column means "the identifier
    # the board typed in", and for an invitation sent before this migration
    # nothing recorded which of the account's two identifiers that was. Filling
    # it from the account would be inventing the answer.
    with op.batch_alter_table("musician") as batch_op:
        batch_op.add_column(
            sa.Column(
                "invited_identifier",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_column("invited_identifier")
