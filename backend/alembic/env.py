import asyncio
from logging.config import fileConfig

# Imported for its side effect. With it, autogenerate and `alembic check` compare
# the values of each PostgreSQL enum type with the models. Alembic alone does not.
import alembic_postgresql_enum  # noqa: F401
from alembic import context
from sqlalchemy import Column, make_url, pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config
from sqlalchemy.schema import SchemaItem
from sqlmodel import SQLModel

from fanfaron.config import settings
from fanfaron.models import (  # noqa: F401
    Attendance,
    Event,
    EventType,
    Fanfare,
    Instrument,
    Musician,
    OTPCode,
    Part,
    Piece,
    Pupitre,
    User,
)

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = SQLModel.metadata

# Columns the models no longer declare but the database keeps for one release.
# The deploy migrates before it restarts the backend, so the backend still
# running reads them, and so would a rollback. To remove a column, take it out
# of the model and list it here. The next release drops it and takes it out of
# this set. Empty when no removal is under way.
KEPT_FOR_THE_PREVIOUS_RELEASE: set[tuple[str, str]] = {
    ("event", "status_before_change"),
    ("event", "status_change_id"),
    ("musician", "role_before_change"),
    ("musician", "role_change_id"),
}

# How long a migration waits for a table lock on PostgreSQL. An ALTER waits for
# the transactions that use its table, and every query on that table then waits
# behind it. So give up after a few seconds rather than block the app. The
# migration fails, its transaction rolls back, and the deploy tries again. A
# migration in an `autocommit_block` stays applied, so it must be safe to run
# twice (`ADD VALUE IF NOT EXISTS`).
LOCK_TIMEOUT = "5s"


def include_object(
    obj: SchemaItem,
    name: str | None,
    type_: str,
    reflected: bool,
    compare_to: SchemaItem | None,
) -> bool:
    """Leave out of autogenerate the columns kept for the previous release."""
    if (
        type_ == "column"
        and isinstance(obj, Column)
        and reflected
        and compare_to is None
    ):
        return (obj.table.name, name) not in KEPT_FOR_THE_PREVIOUS_RELEASE
    return True


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode."""
    url = settings.database_url
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_object=include_object,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    """Run the migrations on that connection, in one transaction."""
    # Autogenerate ALTERs as batch operations: SQLite, which dev runs on, has no
    # ALTER COLUMN and needs the table recreated. Batch is a no-op elsewhere —
    # PostgreSQL still gets plain ALTERs — so migrations stay portable whichever
    # backend they were generated against.
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=True,
        include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Run migrations in 'online' mode with async engine."""
    configuration = config.get_section(config.config_ini_section, {})
    configuration["sqlalchemy.url"] = settings.database_url
    # Set on the connection, not in the transaction: a migration that commits on
    # its own (`autocommit_block`) ends the transaction, and the ones after it
    # still need the timeout. `server_settings` is an asyncpg option.
    connect_args = {}
    if make_url(settings.database_url).get_backend_name() == "postgresql":
        connect_args = {"server_settings": {"lock_timeout": LOCK_TIMEOUT}}
    connectable = async_engine_from_config(
        configuration,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=connect_args,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
