"""give announcements a share code

Revision ID: d5008d6d4b88
Revises: 97c9baedf3fc
Create Date: 2026-11-23

"""

import secrets
import string
from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d5008d6d4b88"
down_revision: str | None = "97c9baedf3fc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A copy of the app's generator, so that this migration keeps working if the
# app changes its own.
_ALPHABET = string.ascii_letters + string.digits


def _new_code() -> str:
    """A random code of 8 letters and digits."""
    return "".join(secrets.choice(_ALPHABET) for _ in range(8))


def upgrade() -> None:
    """Give every announcement the code of its short link."""
    connection = op.get_bind()
    with op.batch_alter_table("announcement", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "share_code", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=True
            )
        )

    rows = sa.table("announcement", sa.column("id", sa.Uuid()), sa.column("share_code"))
    ids = connection.execute(sa.select(rows.c.id)).scalars().all()
    # 62⁸ codes: two rows drawing the same one is too unlikely to retry.
    if ids:
        connection.execute(
            rows.update()
            .where(rows.c.id == sa.bindparam("row_id"))
            .values(share_code=sa.bindparam("code")),
            [{"row_id": row_id, "code": _new_code()} for row_id in ids],
        )

    with op.batch_alter_table("announcement", schema=None) as batch_op:
        batch_op.alter_column(
            "share_code",
            existing_type=sqlmodel.sql.sqltypes.AutoString(length=16),
            nullable=False,
        )
        batch_op.create_index(
            batch_op.f("ix_announcement_share_code"), ["share_code"], unique=True
        )


def downgrade() -> None:
    """Drop the codes of the short links to announcements."""
    with op.batch_alter_table("announcement", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_announcement_share_code"))
        batch_op.drop_column("share_code")
