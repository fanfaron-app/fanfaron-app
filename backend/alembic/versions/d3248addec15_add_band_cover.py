"""record the cover offered to a band after its free months

Revision ID: d3248addec15
Revises: 5dd493d682c7
Create Date: 2026-11-18 16:13:14.120282

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d3248addec15"
down_revision: str | None = "5dd493d682c7"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A new type: create_table creates it on PostgreSQL; on SQLite it is a VARCHAR.
cover_source = sa.Enum("GIFT", name="coversource")


def upgrade() -> None:
    op.create_table(
        "band_cover",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("source", cover_source, nullable=False),
        sa.Column("starts_at", sa.DateTime(), nullable=False),
        sa.Column("ends_at", sa.DateTime(), nullable=True),
        sa.Column("note", sa.String(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_band_cover_fanfare_id"), "band_cover", ["fanfare_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_band_cover_fanfare_id"), table_name="band_cover")
    op.drop_table("band_cover")
    cover_source.drop(op.get_bind(), checkfirst=True)
