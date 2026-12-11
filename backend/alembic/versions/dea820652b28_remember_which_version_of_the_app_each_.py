"""remember which version of the app each user runs

Revision ID: dea820652b28
Revises: d5008d6d4b88
Create Date: 2026-11-24 17:23:18.251211

One row per user, platform and build of the app, with when it was first and
last seen. It tells when no active user runs an old version any more.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "dea820652b28"
down_revision: str | None = "d5008d6d4b88"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "client_version",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "platform", sqlmodel.sql.sqltypes.AutoString(length=16), nullable=False
        ),
        sa.Column("build", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=False),
        sa.Column(
            "native_build", sqlmodel.sql.sqltypes.AutoString(length=32), nullable=True
        ),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id", "platform", "build"),
    )


def downgrade() -> None:
    op.drop_table("client_version")
