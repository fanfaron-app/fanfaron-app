import unicodedata
from collections.abc import AsyncGenerator
from pathlib import Path
from typing import Any, cast

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi import status
from sqlalchemy import (
    Connection,
    CursorResult,
    MetaData,
    Result,
    event,
    inspect,
)
from sqlalchemy.engine import Engine
from sqlalchemy.engine.interfaces import DBAPIConnection
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import ConnectionPoolEntry
from sqlmodel import SQLModel
from sqlmodel.sql.expression import SelectOfScalar

# Imported for their side effects: the first hides the deleted events from
# every session. The models fill SQLModel.metadata, which create_all reads.
import fanfaron.deleted_events  # noqa: F401
import fanfaron.models  # noqa: F401
from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "alembic.ini"

# Statement logging is driven by the `sqlalchemy.engine` logger level, set from
# `settings.sql_echo` in `fanfaron.observability`.
engine = create_async_engine(settings.database_url)


def affected_rows(result: Result[Any]) -> int:
    """How many rows an UPDATE or a DELETE changed."""
    # The session is typed to return a plain Result. An UPDATE or a DELETE
    # returns a CursorResult, which has the row count.
    return cast("CursorResult[Any]", result).rowcount


async def get_or_404[T](session: AsyncSession, stmt: SelectOfScalar[T], what: str) -> T:
    """The one row the statement selects, or a 404 that says what was not found."""
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail=f"{what} not found",
        )

    return row


def _sqlite_unaccent(value: str | None) -> str | None:
    """Strip accents from a string (SQLite custom function)."""
    if value is None:
        return None

    nfkd = unicodedata.normalize("NFKD", value)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


@event.listens_for(Engine, "connect")
def _configure_sqlite(
    dbapi_conn: DBAPIConnection, _connection_record: ConnectionPoolEntry
) -> None:
    """Set up SQLite connections (no-op for other backends).

    Foreign keys are opt-in per connection in SQLite and enforced always in
    PostgreSQL, so without the pragma dev and the test suites are the only
    places where a dangling row goes unnoticed — and the deletion cascades the
    schema now relies on would run in production alone.
    """
    if not hasattr(dbapi_conn, "create_function"):
        return

    dbapi_conn.create_function("unaccent", 1, _sqlite_unaccent)
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.close()


async_session = async_sessionmaker(
    engine,
    class_=AsyncSession,
    expire_on_commit=False,
)


def migrations() -> ScriptDirectory:
    """The migrations that come with the code."""
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI)))


def rebuild_schema(connection: Connection) -> None:
    """Drop every table, then create the models' tables, marked as migrated.

    For the seed scripts: their database holds nothing worth keeping. Tables
    the models no longer have are dropped too.
    """
    existing = MetaData()
    existing.reflect(connection)
    existing.drop_all(connection)
    SQLModel.metadata.create_all(connection)
    MigrationContext.configure(connection).stamp(migrations(), "heads")


def prepare_sqlite_schema(connection: Connection) -> None:
    """Create the tables of an empty database, or check that the database is
    at the latest migration.

    An empty database gets its tables from the models and is marked as
    migrated (Alembic cookbook, "Building an Up to Date Database from
    Scratch"). Any other database must be migrated with `just migrate`. If
    its missing tables were created here, Alembic could not upgrade it later.
    """
    if not inspect(connection).get_table_names():
        rebuild_schema(connection)
        return

    current = set(MigrationContext.configure(connection).get_current_heads())
    expected = set(migrations().get_heads())
    if current == expected:
        return

    advice = (
        "Run `just migrate`."
        if current
        else "It was built without migrations: delete it, or rebuild it with "
        "`just db-reset` or `just db-reset-e2e`."
    )
    raise RuntimeError(
        f"The database is at migration {', '.join(sorted(current)) or 'none'}. "
        f"The code expects {', '.join(sorted(expected))}. {advice}"
    )


async def init_db() -> None:  # pragma: no cover
    """Prepare a SQLite database for the dev and e2e servers.

    In production (PostgreSQL) the schema is owned by Alembic
    (`alembic upgrade head` at deploy time).
    """
    if not settings.database_url.startswith("sqlite"):
        return

    async with engine.begin() as conn:
        await conn.run_sync(prepare_sqlite_schema)


async def get_session() -> AsyncGenerator[AsyncSession]:  # pragma: no cover
    """Dependency for getting async session."""
    async with async_session() as session:
        yield session
