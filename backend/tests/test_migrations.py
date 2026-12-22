import os
import subprocess
import sys
import time
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parents[1]


def _run_alembic(database_url: str, *args: str) -> subprocess.CompletedProcess:
    """Run an Alembic command on that database.

    Alembic runs in a separate process. Its environment starts its own event
    loop and reads the database URL from the settings. The test process
    already has both.
    """
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=BACKEND,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _alembic(database_url: str, *args: str) -> str:
    """Run an Alembic command that must succeed, and return what it printed."""
    result = _run_alembic(database_url, *args)
    assert result.returncode == 0, result.stderr
    return result.stdout + result.stderr


def test_migrations_build_the_models_and_undo_cleanly(empty_db_url):
    """Upgrade to head matches the models. Downgrade to base undoes it all.

    A failed deployment relies on the downgrade. No other test runs it.
    """
    _alembic(empty_db_url, "upgrade", "head")
    assert "No new upgrade operations detected" in _alembic(empty_db_url, "check")

    _alembic(empty_db_url, "downgrade", "base")
    _alembic(empty_db_url, "upgrade", "head")
    assert "No new upgrade operations detected" in _alembic(empty_db_url, "check")


def test_a_migration_gives_up_on_a_busy_table(empty_db_url):
    """On PostgreSQL, a migration that cannot lock its table fails within
    seconds, so the deploy can try again later.

    The timeout must outlive a migration that commits on its own: e5b8d1f3a7c2
    adds an enum value in an autocommit block, then 5dd493d682c7 alters
    `setlist`, which is busy here.
    """
    if empty_db_url.startswith("sqlite"):
        pytest.skip("SQLite has no lock timeout")

    _alembic(empty_db_url, "upgrade", "d4a7c2e9b1f3")

    engine = create_engine(empty_db_url.replace("+asyncpg", "+psycopg"))
    try:
        with engine.connect() as busy:
            busy.execute(text("LOCK TABLE setlist IN ACCESS SHARE MODE"))
            start = time.monotonic()
            result = _run_alembic(empty_db_url, "upgrade", "5dd493d682c7")
            waited = time.monotonic() - start
    finally:
        engine.dispose()

    assert result.returncode != 0
    assert "lock timeout" in result.stderr
    assert waited < 30
    assert "5dd493d682c7" not in _alembic(empty_db_url, "current")
    _alembic(empty_db_url, "upgrade", "head")
