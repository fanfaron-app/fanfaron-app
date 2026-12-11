"""arrangers replace the piece uploader

Revision ID: 48d15e500968
Revises: f04626e9ad04
Create Date: 2026-08-09 18:44:01.925146

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "48d15e500968"
down_revision: str | None = "f04626e9ad04"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "piece_arranger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("piece_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("musician_id", sa.Uuid(), nullable=True),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=True),
        sa.CheckConstraint(
            "(musician_id IS NULL) <> (name IS NULL)",
            name="ck_piece_arranger_member_xor_name",
        ),
        sa.ForeignKeyConstraint(["musician_id"], ["musician.id"]),
        sa.ForeignKeyConstraint(["piece_id"], ["piece.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("piece_arranger") as batch_op:
        batch_op.create_index("ix_piece_arranger_musician_id", ["musician_id"])
        batch_op.create_index("ix_piece_arranger_piece_id", ["piece_id"])

    # The foreign key goes with the column it lives on, so it needs no drop of
    # its own — and it has no name to drop it by under SQLite.
    with op.batch_alter_table("piece") as batch_op:
        batch_op.drop_index("ix_piece_created_by_musician_id")
        batch_op.drop_column("created_by_musician_id")


def downgrade() -> None:
    with op.batch_alter_table("piece") as batch_op:
        batch_op.add_column(
            sa.Column("created_by_musician_id", sa.Uuid(), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_piece_created_by_musician_id",
            "musician",
            ["created_by_musician_id"],
            ["id"],
        )
        batch_op.create_index(
            "ix_piece_created_by_musician_id", ["created_by_musician_id"]
        )

    with op.batch_alter_table("piece_arranger") as batch_op:
        batch_op.drop_index("ix_piece_arranger_piece_id")
        batch_op.drop_index("ix_piece_arranger_musician_id")

    op.drop_table("piece_arranger")
