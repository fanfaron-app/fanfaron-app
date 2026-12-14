"""let a demo band have a second band

Revision ID: 2154044759bc
Revises: 8df50cfd3d2c
Create Date: 2026-12-14 17:11:29.635808

A second demo band points to the demo band it belongs to. It has the same
owner, so an account now has at most one demo band without a parent.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "2154044759bc"
down_revision: str | None = "8df50cfd3d2c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NO_PARENT = sa.text("demo_parent_id IS NULL")


def upgrade() -> None:
    """Add the parent of a second demo band, and keep one demo per account."""
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.add_column(sa.Column("demo_parent_id", sa.Uuid(), nullable=True))
        batch_op.drop_index(batch_op.f("ix_fanfare_demo_owner_id"))
        batch_op.create_index(
            batch_op.f("ix_fanfare_demo_owner_id"), ["demo_owner_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_fanfare_demo_parent_id"), ["demo_parent_id"], unique=True
        )
        batch_op.create_index(
            "uq_fanfare_demo_owner",
            ["demo_owner_id"],
            unique=True,
            postgresql_where=NO_PARENT,
            sqlite_where=NO_PARENT,
        )
        batch_op.create_foreign_key(
            "fk_fanfare_demo_parent_id_fanfare",
            "fanfare",
            ["demo_parent_id"],
            ["id"],
            ondelete="CASCADE",
        )


def downgrade() -> None:
    """Delete the second demo bands, then drop their parent. On PostgreSQL,
    the rows of each band go with it."""
    op.execute("DELETE FROM fanfare WHERE demo_parent_id IS NOT NULL")
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.drop_constraint(
            "fk_fanfare_demo_parent_id_fanfare", type_="foreignkey"
        )
        batch_op.drop_index("uq_fanfare_demo_owner")
        batch_op.drop_index(batch_op.f("ix_fanfare_demo_parent_id"))
        batch_op.drop_index(batch_op.f("ix_fanfare_demo_owner_id"))
        batch_op.create_index(
            batch_op.f("ix_fanfare_demo_owner_id"), ["demo_owner_id"], unique=True
        )
        batch_op.drop_column("demo_parent_id")
