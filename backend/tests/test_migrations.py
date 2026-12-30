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


def test_a_migration_gives_up_on_a_busy_table(empty_db_url, monkeypatch):
    """On PostgreSQL, a migration that cannot lock its table fails within
    seconds, so the deploy can try again later.

    The timeout must outlive a migration that commits on its own: e5b8d1f3a7c2
    adds an enum value in an autocommit block, then 5dd493d682c7 alters
    `setlist`, which is busy here.
    """
    if empty_db_url.startswith("sqlite"):
        pytest.skip("SQLite has no lock timeout")

    _alembic(empty_db_url, "upgrade", "d4a7c2e9b1f3")
    # Short, so the test does not wait the 5 s the deploy does.
    monkeypatch.setenv("MIGRATION_LOCK_TIMEOUT", "100ms")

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


def test_dropping_the_not_answered_rows_keeps_the_answers(empty_db_url):
    """c4e1a7d93b25 deletes the attendance rows stored as NOT_ANSWERED, and
    only them. PostgreSQL stores the status as an enum: a wrong literal would
    fail the deployment or delete nothing."""
    if empty_db_url.startswith("sqlite"):
        pytest.skip("The status is an enum on PostgreSQL only")

    _alembic(empty_db_url, "upgrade", "adc23c0bb365")
    engine = create_engine(empty_db_url.replace("+asyncpg", "+psycopg"))
    try:
        with engine.begin() as connection:
            for statement in (
                "INSERT INTO fanfare (id, name, slug, public_calendar_token,"
                " created_at, updated_at) VALUES"
                " ('00000000-0000-0000-0000-000000000001', 'Band', 'band',"
                " 'band-token', now(), now())",
                'INSERT INTO "user" (id, name, calendar_token, created_at,'
                " updated_at) VALUES"
                " ('00000000-0000-0000-0000-000000000002', 'Ann', 'user-token',"
                " now(), now())",
                "INSERT INTO musician (id, user_id, fanfare_id, role,"
                " calendar_token, created_at, updated_at) VALUES"
                " ('00000000-0000-0000-0000-000000000003',"
                " '00000000-0000-0000-0000-000000000002',"
                " '00000000-0000-0000-0000-000000000001', 'MEMBER',"
                " 'musician-token', now(), now())",
                "INSERT INTO event (id, fanfare_id, start_date, share_code,"
                " confirmation_status, notified_complete, created_at, updated_at)"
                " SELECT ('00000000-0000-0000-0000-00000000001' || n)::uuid,"
                " '00000000-0000-0000-0000-000000000001', now(), 'code' || n,"
                " 'PENDING', false, now(), now() FROM generate_series(1, 2) AS n",
                "INSERT INTO attendance (id, event_id, musician_id, status,"
                " created_at, updated_at) VALUES"
                " ('00000000-0000-0000-0000-000000000021',"
                " '00000000-0000-0000-0000-000000000011',"
                " '00000000-0000-0000-0000-000000000003', 'NOT_ANSWERED',"
                " now(), now()),"
                " ('00000000-0000-0000-0000-000000000022',"
                " '00000000-0000-0000-0000-000000000012',"
                " '00000000-0000-0000-0000-000000000003', 'PRESENT', now(), now())",
            ):
                connection.execute(text(statement))

        _alembic(empty_db_url, "upgrade", "c4e1a7d93b25")

        with engine.connect() as connection:
            left = connection.execute(text("SELECT status FROM attendance")).all()
    finally:
        engine.dispose()

    assert [status for (status,) in left] == ["PRESENT"]
