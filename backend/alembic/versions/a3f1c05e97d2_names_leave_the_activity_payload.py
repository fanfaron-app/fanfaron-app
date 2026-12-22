"""Names leave the activity payload

Revision ID: a3f1c05e97d2
Revises: c7a4e91b6d38
Create Date: 2026-08-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "a3f1c05e97d2"
down_revision: str | None = "c7a4e91b6d38"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The two keys the feed used to copy a name into. Dropping them from the code
# stops new rows from carrying one, and stops the API from serving one — which
# is exactly why the rows already written have to be rewritten here. Left
# alone, the personal data stays in the column while every screen looks fixed.
NAME_KEYS = ("actor_name", "member_name")


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        paths = ", ".join(f"'$.{key}'" for key in NAME_KEYS)
        op.execute(
            sa.text(f"UPDATE activity SET payload = json_remove(payload, {paths})")
        )
        return

    removals = " ".join(f"- '{key}'" for key in NAME_KEYS)
    op.execute(
        sa.text(f"UPDATE activity SET payload = (payload::jsonb {removals})::json")
    )


def downgrade() -> None:
    """Nothing to restore: the names were copies of rows that are still there."""
