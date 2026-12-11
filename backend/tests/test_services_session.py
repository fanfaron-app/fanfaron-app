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
    session_id = generate_session_id()
    assert isinstance(session_id, str)
    assert len(session_id) == 43  # urlsafe base64 of 32 bytes


def test_generate_session_id_unique():
    ids = [generate_session_id() for _ in range(100)]
    assert len(set(ids)) == 100


@pytest.fixture
async def redis():
    return fakeredis.aioredis.FakeRedis()


@pytest.mark.asyncio
async def test_create_session(redis):
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    assert session_id is not None
    key = f"{SESSION_PREFIX}{session_id}"
    stored = await redis.get(key)
    assert stored.decode() == str(user_id)


@pytest.mark.asyncio
async def test_get_session_user_id_valid(redis):
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    retrieved = await get_session_user_id(redis, session_id)
    assert retrieved == user_id


@pytest.mark.asyncio
async def test_get_session_user_id_invalid(redis):
    retrieved = await get_session_user_id(redis, "nonexistent")
    assert retrieved is None


@pytest.mark.asyncio
async def test_delete_session(redis):
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    result = await delete_session(redis, session_id)
    assert result is True

    retrieved = await get_session_user_id(redis, session_id)
    assert retrieved is None


@pytest.mark.asyncio
async def test_delete_session_nonexistent(redis):
    result = await delete_session(redis, "nonexistent")
    assert result is False


@pytest.mark.asyncio
async def test_refresh_session(redis):
    user_id = uuid4()
    session_id = await create_session(redis, user_id)

    result = await refresh_session(redis, session_id)
    assert result is True


@pytest.mark.asyncio
async def test_refresh_session_nonexistent(redis):
    result = await refresh_session(redis, "nonexistent")
    assert result is False
