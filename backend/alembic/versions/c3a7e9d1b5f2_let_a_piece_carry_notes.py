"""let a piece carry notes

Revision ID: c3a7e9d1b5f2
Revises: 57935a728be5
Create Date: 2026-11-09 11:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3a7e9d1b5f2"
down_revision: str | None = "57935a728be5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the piece's notes, empty for the pieces already there."""
    op.add_column(
        "piece",
        sa.Column("notes", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    )


def downgrade() -> None:
    """Drop the piece's notes."""
    op.drop_column("piece", "notes")
