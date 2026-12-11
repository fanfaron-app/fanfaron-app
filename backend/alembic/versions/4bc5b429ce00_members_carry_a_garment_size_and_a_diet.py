"""members carry a garment size and a diet

Revision ID: 4bc5b429ce00
Revises: 9c2d5b71ae03
Create Date: 2026-09-19 19:25:59.253112

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4bc5b429ce00"
down_revision: str | None = "9c2d5b71ae03"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# The three new columns, with the enum type each one is declared as. Named here
# because the types have to be created before the columns and dropped after
# them: PostgreSQL's ALTER TABLE ADD COLUMN does not create the type the way
# CREATE TABLE does, so autogenerate's output alone fails with
# `type "garmentcut" does not exist` — measured against postgres 17, not guessed.
# All three calls are no-ops on SQLite, where an enum is a VARCHAR.
COLUMNS: tuple[tuple[str, sa.Enum], ...] = (
    ("garment_cut", sa.Enum("UNISEX", "FITTED", name="garmentcut")),
    (
        "garment_size",
        sa.Enum("XS", "S", "M", "L", "XL", "XXL", "XXXL", name="garmentsize"),
    ),
    ("diet", sa.Enum("OMNIVORE", "VEGETARIAN", "VEGAN", name="diet")),
)


def upgrade() -> None:
    bind = op.get_bind()
    for _, enum in COLUMNS:
        enum.create(bind, checkfirst=True)

    with op.batch_alter_table("user") as batch_op:
        for name, enum in COLUMNS:
            batch_op.add_column(sa.Column(name, enum, nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user") as batch_op:
        for name, _ in reversed(COLUMNS):
            batch_op.drop_column(name)

    bind = op.get_bind()
    for _, enum in COLUMNS:
        enum.drop(bind, checkfirst=True)
