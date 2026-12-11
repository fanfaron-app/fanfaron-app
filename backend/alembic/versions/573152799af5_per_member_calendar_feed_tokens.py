"""per-member calendar feed tokens

Revision ID: 573152799af5
Revises: 48d15e500968
Create Date: 2026-08-10 09:01:54.284445

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

from fanfaron.models.base import new_calendar_token

# revision identifiers, used by Alembic.
revision: str = "573152799af5"
down_revision: str | None = "48d15e500968"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _add_token_column(table: str) -> None:
    """Add a unique, non-null calendar token to an existing table.

    In three steps because the column is unique: it cannot be added non-null
    with a server default, since every row would then share one value and the
    unique index would refuse to build. So each row gets its own token first.
    """
    quoted = f'"{table}"'
    with op.batch_alter_table(table) as batch_op:
        batch_op.add_column(
            sa.Column(
                "calendar_token", sqlmodel.sql.sqltypes.AutoString(), nullable=True
            )
        )

    connection = op.get_bind()
    ids = connection.execute(sa.text(f"SELECT id FROM {quoted}")).scalars().all()
    for row_id in ids:
        connection.execute(
            sa.text(
                f"UPDATE {quoted} SET calendar_token = :token WHERE id = :row_id"  # noqa: S608
            ),
            {"token": new_calendar_token(), "row_id": row_id},
        )

    with op.batch_alter_table(table) as batch_op:
        batch_op.alter_column(
            "calendar_token",
            existing_type=sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        )
        batch_op.create_index(
            f"ix_{table}_calendar_token", ["calendar_token"], unique=True
        )


def upgrade() -> None:
    _add_token_column("musician")
    _add_token_column("user")


def downgrade() -> None:
    for table in ("user", "musician"):
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_index(f"ix_{table}_calendar_token")
            batch_op.drop_column("calendar_token")
