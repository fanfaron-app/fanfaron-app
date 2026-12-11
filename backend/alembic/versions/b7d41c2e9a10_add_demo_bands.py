"""add demo bands

Revision ID: b7d41c2e9a10
Revises: dea820652b28
Create Date: 2026-12-02 18:00:00.000000

A demo band points to the account it was made for, and remembers when that
account last opened it. Its made-up musicians point back to it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "b7d41c2e9a10"
down_revision: str | None = "dea820652b28"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.add_column(sa.Column("demo_owner_id", sa.Uuid(), nullable=True))
        batch_op.add_column(
            sa.Column(
                "demo_opened_at",
                fanfaron.models.types.TZDateTime(),
                nullable=True,
            )
        )
        batch_op.create_index(
            batch_op.f("ix_fanfare_demo_owner_id"), ["demo_owner_id"], unique=True
        )
        batch_op.create_foreign_key(
            "fk_fanfare_demo_owner_id_user",
            "user",
            ["demo_owner_id"],
            ["id"],
            ondelete="CASCADE",
        )

    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.add_column(sa.Column("demo_fanfare_id", sa.Uuid(), nullable=True))
        batch_op.create_index(
            batch_op.f("ix_user_demo_fanfare_id"), ["demo_fanfare_id"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_user_demo_fanfare_id"))
        batch_op.drop_column("demo_fanfare_id")

    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.drop_constraint("fk_fanfare_demo_owner_id_user", type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_fanfare_demo_owner_id"))
        batch_op.drop_column("demo_opened_at")
        batch_op.drop_column("demo_owner_id")
