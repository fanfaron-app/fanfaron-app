"""give events, pieces and setlists a share code

Revision ID: 97c9baedf3fc
Revises: 667708fc9c43
Create Date: 2026-11-23 06:58:24.745755

"""

import secrets
import string
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "97c9baedf3fc"
down_revision: str | None = "667708fc9c43"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = ("event", "piece", "setlist")

# A copy of the app's generator, so that this migration keeps working if the
# app changes its own.
_ALPHABET = string.ascii_letters + string.digits


def _new_code() -> str:
    """A random code of 8 letters and digits."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


def upgrade() -> None:
    """Give every event, piece and setlist the code of its short link."""
    connection = op.get_bind()
    for table in TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(
                sa.Column(
                    "share_code",
                    sqlmodel.sql.sqltypes.AutoString(length=16),
                    nullable=True,
                )
            )

        rows = sa.table(table, sa.column("id", sa.Uuid()), sa.column("share_code"))
        ids = connection.execute(sa.select(rows.c.id)).scalars().all()
        # 62⁸ codes: two rows drawing the same one is too unlikely to retry.
        if ids:
            connection.execute(
                rows.update()
                .where(rows.c.id == sa.bindparam("row_id"))
                .values(share_code=sa.bindparam("code")),
                [{"row_id": row_id, "code": _new_code()} for row_id in ids],
            )

        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(
                "share_code",
                existing_type=sqlmodel.sql.sqltypes.AutoString(length=16),
                nullable=False,
            )
            batch_op.create_index(
                batch_op.f(f"ix_{table}_share_code"), ["share_code"], unique=True
            )


def downgrade() -> None:
    """Drop the codes of the short links."""
    for table in reversed(TABLES):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_index(batch_op.f(f"ix_{table}_share_code"))
            batch_op.drop_column("share_code")
