from unittest.mock import MagicMock
from uuid import uuid7

import pytest
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from fanfaron.database import (
    _configure_sqlite,
    _sqlite_unaccent,
    migrations,
    prepare_sqlite_schema,
    rebuild_schema,
)
from tests.factories import MusicianFactory


def test_sqlite_unaccent_none():
    """Returns None when input is None."""
    assert _sqlite_unaccent(None) is None


def test_sqlite_unaccent_strips_accents():
    """Strips accents from accented characters."""
    assert _sqlite_unaccent("éàü") == "eau"


def test_configure_sqlite_non_sqlite():
    """No-op when connection lacks create_function (non-SQLite backend)."""
    conn = MagicMock(spec=[])
    _configure_sqlite(conn, None)


def test_configure_sqlite_turns_foreign_keys_on():
    """SQLite ignores foreign keys until each connection asks for them."""
    conn = MagicMock(spec=["create_function", "cursor"])
    _configure_sqlite(conn, None)
    conn.cursor.return_value.execute.assert_called_once_with("PRAGMA foreign_keys=ON")


async def test_foreign_keys_are_enforced(async_session):
    """A row pointing at nothing is refused, on SQLite as on PostgreSQL.

    SQLite only checks once the pragma reaches the connection.
    """
    async_session.add(MusicianFactory(fanfare_id=uuid7(), user_id=uuid7()))

    with pytest.raises(IntegrityError):
        await async_session.commit()


HEAD = migrations().get_current_head()


@pytest.fixture
def sqlite_engine(tmp_path):
    """A SQLite database in a file of its own, empty at first."""
    engine = create_engine(f"sqlite:///{tmp_path / 'dev.db'}")
    yield engine
    engine.dispose()


def _version(engine) -> set[str]:
    """The migrations the database is marked at."""
    with engine.connect() as connection:
        return set(MigrationContext.configure(connection).get_current_heads())


def test_an_empty_database_gets_the_tables_at_the_latest_migration(sqlite_engine):
    """A new dev database needs no `just migrate`."""
    with sqlite_engine.begin() as connection:
        prepare_sqlite_schema(connection)

    assert "fanfare" in inspect(sqlite_engine).get_table_names()
    assert _version(sqlite_engine) == {HEAD}


def test_a_database_at_the_latest_migration_is_left_alone(sqlite_engine):
    """Starting twice changes nothing."""
    with sqlite_engine.begin() as connection:
        prepare_sqlite_schema(connection)
        connection.execute(text("CREATE TABLE kept (id TEXT)"))

    with sqlite_engine.begin() as connection:
        prepare_sqlite_schema(connection)

    assert "kept" in inspect(sqlite_engine).get_table_names()
    assert _version(sqlite_engine) == {HEAD}


@pytest.mark.parametrize(
    ("version", "advice"),
    [("old", r"at migration old\..*just migrate"), (None, r"none\..*db-reset")],
)
def test_a_database_behind_the_code_must_be_migrated(sqlite_engine, version, advice):
    """Without a version, it was built from the models and can only be rebuilt."""
    with sqlite_engine.begin() as connection:
        prepare_sqlite_schema(connection)
        connection.execute(text("DROP TABLE expense_category"))
        connection.execute(text("DELETE FROM alembic_version"))
        if version:
            connection.execute(
                text("INSERT INTO alembic_version VALUES (:v)"), {"v": version}
            )

    with (
        sqlite_engine.begin() as connection,
        pytest.raises(RuntimeError, match=advice),
    ):
        prepare_sqlite_schema(connection)

    assert "expense_category" not in inspect(sqlite_engine).get_table_names()


def test_a_seed_rebuilds_any_database_at_the_latest_migration(sqlite_engine):
    """Data, a version left behind and tables the models no longer have all go."""
    with sqlite_engine.begin() as connection:
        connection.execute(text("CREATE TABLE gone (id TEXT)"))
        connection.execute(text("CREATE TABLE alembic_version (version_num TEXT)"))
        connection.execute(text("INSERT INTO alembic_version VALUES ('old')"))

    with sqlite_engine.begin() as connection:
        rebuild_schema(connection)

    tables = inspect(sqlite_engine).get_table_names()
    assert "gone" not in tables
    assert "fanfare" in tables
    assert _version(sqlite_engine) == {HEAD}
