from uuid import uuid4

import fakeredis.aioredis
import pytest

from fanfaron.services.session import (
    SESSION_PREFIX,
    create_session,
    delete_session,
    generate_session_id,
    get_session_user_id,
    refresh_session,
)


def test_generate_session_id_format():
    """A session id is a 43-character string."""
    session_id = generate_session_id()
    assert isinstance(session_id, str)
    assert len(session_id) == 43  # urlsafe base64 of 32 bytes


def test_generate_session_id_unique():
    """Each new session id is different."""
    ids = [generate_session_id() for _ in range(100)]
    assert len(set(ids)) == 100


@pytest.fixture
async def redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.mark.asyncio
async def test_create_session(redis):
    """A new session is stored in Redis with the user's id."""
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    assert session_id is not None
    key = f"{SESSION_PREFIX}{session_id}"
    stored = await redis.get(key)
    assert stored.decode() == str(user_id)


@pytest.mark.asyncio
async def test_get_session_user_id_valid(redis):
    """A known session returns its user's id."""
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    retrieved = await get_session_user_id(redis, session_id)
    assert retrieved == user_id


@pytest.mark.asyncio
async def test_get_session_user_id_invalid(redis):
    """An unknown session returns no user."""
    retrieved = await get_session_user_id(redis, "nonexistent")
    assert retrieved is None


@pytest.mark.asyncio
async def test_delete_session(redis):
    """A deleted session no longer returns its user."""
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    result = await delete_session(redis, session_id)
    assert result is True

    retrieved = await get_session_user_id(redis, session_id)
    assert retrieved is None


@pytest.mark.asyncio
async def test_delete_session_nonexistent(redis):
    """Deleting an unknown session reports that nothing was deleted."""
    result = await delete_session(redis, "nonexistent")
    assert result is False


@pytest.mark.asyncio
async def test_refresh_session(redis):
    """Refreshing a known session reports success."""
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    result = await refresh_session(redis, session_id)
    assert result is True


@pytest.mark.asyncio
async def test_refresh_session_nonexistent(redis):
    """Refreshing an unknown session reports failure."""
    result = await refresh_session(redis, "nonexistent")
    assert result is False
