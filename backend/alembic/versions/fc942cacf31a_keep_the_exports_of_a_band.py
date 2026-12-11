"""keep the exports of a band

Revision ID: fc942cacf31a
Revises: d7f2b9e4a1c3
Create Date: 2026-12-08 19:24:55.120657

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fc942cacf31a"
down_revision: str | None = "d7f2b9e4a1c3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A new type: create_table creates it on PostgreSQL; on SQLite it is a VARCHAR.
band_export_status = sa.Enum(
    "PREPARING", "READY", "FAILED", "EXPIRED", name="bandexportstatus"
)


def upgrade() -> None:
    op.create_table(
        "band_export",
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("status", band_export_status, nullable=False),
        sa.Column("filename", sa.String(), nullable=True),
        sa.Column("size", sa.BigInteger(), nullable=True),
        sa.Column("ready_at", sa.DateTime(), nullable=True),
        sa.Column("expires_at", sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["requested_by_user_id"], ["user.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_band_export_fanfare_id", "band_export", ["fanfare_id"])
    op.create_index(
        "ix_band_export_requested_by_user_id", "band_export", ["requested_by_user_id"]
    )


def downgrade() -> None:
    op.drop_index("ix_band_export_requested_by_user_id", table_name="band_export")
    op.drop_index("ix_band_export_fanfare_id", table_name="band_export")
    op.drop_table("band_export")
    band_export_status.drop(op.get_bind(), checkfirst=True)
