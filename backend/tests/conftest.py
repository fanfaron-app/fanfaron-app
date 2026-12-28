import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import fakeredis.aioredis
import httpx
import pytest
from httpx2 import ASGITransport, AsyncClient, MockTransport, Response
from mollie.utils import BackoffStrategy, RetryConfig
from pytest_postgresql import factories
from pytest_postgresql.janitor import DatabaseJanitor
from sqlalchemy import URL, create_engine, event, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import ORMExecuteState
from sqlmodel import SQLModel

# Must be set before importing the app so the Dramatiq broker starts in stub mode.
os.environ.setdefault("TESTING", "true")

# Same timing, and a path nothing can open on purpose. The application engine is
# built at import time from this setting, and whatever escapes the session
# fixture below reaches it: a test that read through SQLAdmin once passed here
# and failed everywhere else, because a development database happened to sit
# where the default points. Anything readable would make that silent again, so
# the failure has to come from the address itself.
os.environ["DATABASE_URL"] = (
    "sqlite+aiosqlite:////nonexistent/tests-go-through-the-session-fixture.db"
)

from fastapi_storages import FileSystemStorage  # noqa: E402

from fanfaron import fake_mollie, tasks  # noqa: E402
from fanfaron.admin import add_backoffice_translations  # noqa: E402
from fanfaron.config import settings  # noqa: E402
from fanfaron.database import get_session  # noqa: E402
from fanfaron.main import app  # noqa: E402
from fanfaron.routers.dependencies import get_redis  # noqa: E402
from fanfaron.services import mollie as mollie_mod  # noqa: E402
from fanfaron.services import storage as storage_mod  # noqa: E402
from fanfaron.services.held_notifications import run_held_check  # noqa: E402


@pytest.fixture(autouse=True)
def storage_dirs(tmp_path, monkeypatch):
    """Isolate file storage to per-test temp directories, one per store.

    Rebinds both facades onto temp FileSystemStorages so tests never touch the
    real uploads directories. Two directories rather than one: sharing one made
    a route that stores or serves a file through the wrong facade look exactly
    like a correct one, which is a mistake nothing catches before production.
    """
    public = tmp_path / "public"
    private = tmp_path / "private"
    public.mkdir()
    private.mkdir()
    monkeypatch.setattr(
        storage_mod.public_files.sync, "_backend", FileSystemStorage(path=str(public))
    )
    monkeypatch.setattr(
        storage_mod.private_files.sync, "_backend", FileSystemStorage(path=str(private))
    )
    return SimpleNamespace(public=public, private=private)


@pytest.fixture
def storage_dir(storage_dirs):
    """The public store's directory, for filesystem assertions."""
    return storage_dirs.public


@pytest.fixture
def private_storage_dir(storage_dirs):
    """The private store's directory, for filesystem assertions."""
    return storage_dirs.private


@pytest.fixture
def failing_commit(async_session, db_session_maker, monkeypatch):
    """Make the next commits fail, as when the database goes away. Call it
    once the test has set up its rows.

    It reaches the test's session and the sessions the requests open.
    `arm(error)` fails with another error.
    """

    def arm(error: Exception | None = None) -> None:
        """Replace the commit of the sessions with one that fails."""
        raised = error or RuntimeError("database went away")

        async def fail(*_args) -> None:
            """Fail the commit."""
            raise raised

        failing = type("FailingSession", (AsyncSession,), {"commit": fail})
        monkeypatch.setattr(async_session, "commit", fail)
        monkeypatch.setattr(db_session_maker, "class_", failing)

    return arm


@pytest.fixture
async def client() -> AsyncClient:
    """Async test client.

    Carries the fetch-metadata header a browser puts on a same-origin request,
    because that is what these tests stand in for. A write reaching the API
    without it is refused as forged — `services/csrf.py` has its own tests for
    the refusal.
    """
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        yield ac


@pytest.fixture
def fake_redis():
    """An in-memory Redis of its own for the test."""
    return fakeredis.aioredis.FakeRedis()


def _read_through(session: AsyncSession, monkeypatch) -> None:
    """Make the session's reads go to the database.

    The requests write through sessions of their own, and the test's session
    keeps the rows it loaded before, with their old values. A row a read
    returns, or `get` finds, is reloaded instead, so an assertion after a
    request sees what the request stored.
    """

    def reload(state: ORMExecuteState) -> None:
        """Reload the rows a select returns."""
        if state.is_select:
            state.update_execution_options(populate_existing=True)

    event.listen(session.sync_session, "do_orm_execute", reload)
    monkeypatch.setattr(session, "get", partial(session.get, populate_existing=True))


@pytest.fixture
async def api_client(
    async_session, db_session_maker, fake_redis, monkeypatch
) -> AsyncClient:
    """A client of the app, on the test database and the fake Redis.

    Each request gets its own database session, as in production, so a route
    that forgets to commit loses its changes here too. It sends the same
    fetch-metadata header as `client`.
    """

    async def override_session():
        """A session of its own for the request, as in production.

        The test's session commits first. This shows its rows to the request,
        and on PostgreSQL it releases the locks the request would wait for.
        `AsyncSession.commit` is called directly, so a `failing_commit` set
        for the request does not fail this step.
        """
        await AsyncSession.commit(async_session)

        async with db_session_maker() as session:
            yield session

    async def override_redis():
        """The test Redis."""
        return fake_redis

    monkeypatch.setitem(app.dependency_overrides, get_session, override_session)
    monkeypatch.setitem(app.dependency_overrides, get_redis, override_redis)
    _read_through(async_session, monkeypatch)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        yield ac


@pytest.fixture(autouse=True, scope="session")
def backoffice_translations():
    """Add the backoffice translations, as the app's start does: the test
    clients do not run it."""
    add_backoffice_translations()


@pytest.fixture(autouse=True)
def billing_mails(monkeypatch):
    """Keep the billing e-mails and text messages a test sends, in the order
    sent, rather than sending them."""
    sent: list[SimpleNamespace] = []

    async def keep_mail(to, subject, body, html=None):
        """Keep the e-mail."""
        sent.append(SimpleNamespace(to=to, subject=subject, text=body, html=html))
        return True

    async def keep_sms(to, message, _redis):
        """Keep the text message."""
        sent.append(SimpleNamespace(to=to, subject=None, text=message, html=None))
        return True

    monkeypatch.setattr("fanfaron.services.billing_notices.send_email", keep_mail)
    monkeypatch.setattr("fanfaron.services.billing_notices.send_sms", keep_sms)
    return sent


@pytest.fixture(autouse=True)
def no_real_mollie(monkeypatch):
    """Fail a test that would reach Mollie without the fake."""

    def refuse(request: httpx.Request) -> httpx.Response:
        """Stop the request."""
        raise AssertionError(f"A test reached Mollie without the fake: {request.url}")

    monkeypatch.setattr(mollie_mod, "_transport", httpx.MockTransport(refuse))


@pytest.fixture(autouse=True)
def quick_mollie_retries(monkeypatch):
    """Try failed Mollie calls again for 0.1 s rather than 7.5 s, every 1 ms."""
    quick = RetryConfig("backoff", BackoffStrategy(1, 1, 1, 100, jitter_ms=0), True)
    monkeypatch.setattr(mollie_mod, "_RETRIES", quick)


@pytest.fixture
def mollie_webhooks() -> list[str]:
    """The payment ids the fake Mollie sent to the webhook."""
    return []


@pytest.fixture
def mollie_app(mollie_webhooks):
    """A fresh fake Mollie. Its data is in `.state.fake.data`. The webhook
    calls are recorded, not sent."""

    def record(request):
        """Keep the payment id the fake sent."""
        mollie_webhooks.append(request.content.decode().removeprefix("id="))
        return Response(200)

    return fake_mollie.create_app(webhooks=MockTransport(record))


@pytest.fixture
def mollie_fake(monkeypatch, mollie_app) -> AsyncClient:
    """Point the Mollie facade to the fake Mollie, and return a client for the
    fake's pages."""
    monkeypatch.setattr(mollie_mod, "_transport", httpx.ASGITransport(app=mollie_app))
    monkeypatch.setattr(settings, "mollie_api_url", "http://fake")
    monkeypatch.setattr(settings, "mollie_api_key", "test_key")
    return AsyncClient(transport=ASGITransport(app=mollie_app), base_url="http://fake")


# The databases a test that touches one runs against. SQLite is the default:
# it is quick and needs no server. PostgreSQL is what production runs. With
# `--db postgresql`, each worker starts a throwaway server with `pg_ctl`.
DATABASES = ("sqlite", "postgresql")


def pytest_configure(config):
    """Compile the server's translations, as the build does. Only once: the
    xdist workers start after this, and would race to write the same files."""
    if hasattr(config, "workerinput"):
        return

    subprocess.run(
        [sys.executable, "-m", "babel.messages.frontend", "-q", "compile"],
        cwd=Path(__file__).parent.parent,
        check=True,
    )


# Tests that take seconds each, the slowest first. They start first, so that
# they do not end the run on one worker while the others wait.
SLOW_FIRST = ("test_migrations.py", "test_entry_points.py")


def pytest_collection_modifyitems(items):
    """Move the slow tests to the front, one per xdist worker.

    xdist's load scheduler hands each worker a first chunk of consecutive tests,
    a quarter of its share. One slow test at the head of each chunk spreads them
    over the workers.
    """
    workers = int(os.environ.get("PYTEST_XDIST_WORKER_COUNT", "1"))
    if workers < 2:
        return

    slow = sorted(
        (item for item in items if item.path.name in SLOW_FIRST),
        key=lambda item: SLOW_FIRST.index(item.path.name),
    )
    rest = [item for item in items if item.path.name not in SLOW_FIRST]
    chunk = max(len(items) // workers // 4, 1)
    ordered = []
    for item in slow:
        ordered += [item, *rest[: chunk - 1]]
        rest = rest[chunk - 1 :]

    items[:] = ordered + rest


def pytest_addoption(parser):
    """Add the --db option."""
    parser.addoption(
        "--db",
        action="append",
        default=[],
        choices=DATABASES,
        help="database to run the tests against, repeatable (default: sqlite)",
    )


def pytest_generate_tests(metafunc):
    """Run every test that uses a database once per database asked for."""
    databases = metafunc.config.getoption("db") or ["sqlite"]
    for fixture in ("db_url", "empty_db_url"):
        if fixture in metafunc.fixturenames:
            metafunc.parametrize(fixture, databases, indirect=True)


def _load_schema(host, port, user, dbname, password, **_options):
    """Build the schema once per worker, in the template database.

    The schema comes from the models, as for SQLite. The migrations have a test
    of their own. The search needs the `unaccent` extension.
    """
    url = URL.create(
        "postgresql+psycopg",
        username=user,
        password=password or None,
        host=host,
        port=port,
        database=dbname,
    )
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent"))
        SQLModel.metadata.create_all(conn)

    engine.dispose()


postgresql_proc = factories.postgresql_proc(load=[_load_schema])


@contextmanager
def _postgresql_database(request, *, with_schema: bool) -> Iterator[str]:
    """Create a database for one test, drop it after, and give its URL.

    With the schema, it is a copy of the template database, which is quick.
    """
    proc = request.getfixturevalue("postgresql_proc")
    dbname = f"test_{uuid4().hex[:12]}"
    janitor = DatabaseJanitor(
        user=proc.user,
        host=proc.host,
        port=proc.port,
        dbname=dbname,
        template_dbname=proc.template_dbname if with_schema else None,
        password=proc.password,
    )
    with janitor:
        yield URL.create(
            "postgresql+asyncpg",
            username=proc.user,
            password=proc.password or None,
            host=proc.host,
            port=proc.port,
            database=dbname,
        ).render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def sqlite_template(tmp_path_factory) -> Path:
    """A SQLite file with the schema, built once per worker.

    Each test gets a copy, which is much quicker than building the schema.
    """
    path = tmp_path_factory.mktemp("sqlite") / "template.db"
    engine = create_engine(f"sqlite:///{path}")
    SQLModel.metadata.create_all(engine)
    engine.dispose()
    return path


@pytest.fixture
def db_url(request, tmp_path) -> Iterator[str]:
    """The database URL of a new database with the schema, for one test."""
    if request.param == "sqlite":
        path = tmp_path / "test.db"
        shutil.copyfile(request.getfixturevalue("sqlite_template"), path)
        yield f"sqlite+aiosqlite:///{path}"
        return

    with _postgresql_database(request, with_schema=True) as url:
        yield url


@pytest.fixture
def empty_db_url(request, tmp_path) -> Iterator[str]:
    """The database URL of a new database with no schema, for the migrations."""
    if request.param == "sqlite":
        yield f"sqlite+aiosqlite:///{tmp_path / 'migrations.db'}"
        return

    with _postgresql_database(request, with_schema=False) as url:
        yield url


@pytest.fixture
async def db_engine(db_url):
    """An engine on the test's database."""
    engine = create_async_engine(db_url)
    yield engine
    await engine.dispose()


@pytest.fixture
def db_session_maker(db_engine):
    """Sessions on the test's database."""
    return async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)


@pytest.fixture
async def async_session(db_session_maker):
    """A session on the test's database."""
    async with db_session_maker() as session:
        yield session


# The routers that hold notifications back until a change settles.
HELD_ROUTERS = (
    "announcements",
    "band",
    "band_invitations",
    "events",
    "expenses",
    "musicians",
    "pieces",
    "setlists",
)


@pytest.fixture
def debounced(monkeypatch):
    """Hold the checks a request queues for once its edits settle.

    `settle(session)` runs them in order through the worker's own entry points,
    as the worker would after the delay, on the session's database.
    """
    queued: list[tuple[str, tuple[str, ...]]] = []

    def capture(actor, *args: str) -> None:
        """Keep the check instead of sending it to the broker."""
        queued.append((actor.actor_name, args))

    async def capture_held(topic, subject_id, change_id) -> None:
        """Keep the check of a held notification, as the worker would get it."""
        args = (topic.value, str(subject_id), str(change_id))
        queued.append(("evaluate_held_impl", args))

    for module in ("fanfaron.routers.events", "fanfaron.services.departure"):
        monkeypatch.setattr(f"{module}.schedule_debounced", capture)

    for router in HELD_ROUTERS:
        monkeypatch.setattr(f"fanfaron.routers.{router}.schedule_held", capture_held)

    async def settle(session) -> None:
        """Run the checks held so far, as the worker would: once the given
        session has committed, each in a session of its own."""
        await session.commit()
        worker_sessions = async_sessionmaker(session.bind, expire_on_commit=False)
        monkeypatch.setattr(tasks, "async_session", worker_sessions)
        while queued:
            name, args = queued.pop(0)
            await getattr(tasks, name)(*args)

    return SimpleNamespace(queued=queued, settle=settle)


@pytest.fixture
def held_at_once(monkeypatch, db_session_maker):
    """Send held notifications at once, as if their wait were over."""

    async def at_once(topic, subject_id, change_id):
        """Run the check the wait would have queued, in a session of its own."""
        async with db_session_maker() as session:
            await run_held_check(session, topic, subject_id, change_id)

    for router in HELD_ROUTERS:
        monkeypatch.setattr(f"fanfaron.routers.{router}.schedule_held", at_once)
