"""drop the unused activitytargettype enum

Revision ID: dacfc0febbed
Revises: bb075b432cd4
Create Date: 2026-11-05 23:35:56.065638

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "dacfc0febbed"
down_revision: str | None = "bb075b432cd4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# The `target_type` column went away and left its enum type behind. Found by
# alembic-postgresql-enum, which reports a type no column uses. A no-op on
# SQLite, where an enum is a VARCHAR.
TARGET_TYPE = sa.Enum(
    "EVENT", "PIECE", "ANNOUNCEMENT", "EXPENSE", "MUSICIAN", name="activitytargettype"
)


def upgrade() -> None:
    """Drop the type."""
    TARGET_TYPE.drop(op.get_bind(), checkfirst=True)


def downgrade() -> None:
    """Create the type again."""
    TARGET_TYPE.create(op.get_bind(), checkfirst=True)
