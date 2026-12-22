import secrets
from uuid import UUID

from fastapi import Response
from redis.asyncio import Redis

from fanfaron.config import settings

SESSION_PREFIX = "session:"
SESSION_TTL = settings.session_ttl_days * 24 * 60 * 60

# The `__Host-` prefix is a promise the browser enforces: the cookie must be
# Secure, carry no Domain, and sit at the root — which together mean no other
# host can write one under this name. Without it a page on any sibling
# subdomain (the media host, staging, anything added later) could set
# `session_id` for the parent domain, and the server has no way to tell that
# copy from the real one: it would simply see two, and take the attacker's.
# Nothing else about the cookie changes, so the only cost is the rename.
SESSION_COOKIE = "__Host-session_id"


def set_session_cookie(response: Response, session_id: str) -> None:
    """Attach the session cookie, with the attributes its name promises.

    ``secure`` is unconditional, unlike everywhere else in the app: the prefix
    requires it, and browsers exempt http://localhost from the HTTPS check, so
    development and the e2e run keep working on one code path rather than
    hardening only the environment nobody tests against.
    """
    response.set_cookie(
        key=SESSION_COOKIE,
        value=session_id,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
        max_age=SESSION_TTL,
    )


def clear_session_cookie(response: Response) -> None:
    """Remove the session cookie.

    The attributes have to match the ones it was set with, prefix rules
    included, or the browser refuses the deletion and keeps the cookie.
    """
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        secure=True,
        samesite="lax",
        path="/",
    )


def generate_session_id() -> str:
    """Generate a secure session ID."""
    return secrets.token_urlsafe(32)


async def create_session(redis: Redis, user_id: UUID) -> str:
    """Create a new session for the given user."""
    session_id = generate_session_id()
    key = f"{SESSION_PREFIX}{session_id}"
    await redis.set(key, str(user_id), ex=SESSION_TTL)
    return session_id


async def get_session_user_id(redis: Redis, session_id: str) -> UUID | None:
    """Get the user ID from a session."""
    key = f"{SESSION_PREFIX}{session_id}"
    user_id = await redis.get(key)
    if user_id:
        return UUID(user_id.decode())  # type: ignore[union-attr]

    return None


async def delete_session(redis: Redis, session_id: str) -> bool:
    """Delete a session."""
    key = f"{SESSION_PREFIX}{session_id}"
    result = await redis.delete(key)
    return int(result) > 0


async def refresh_session(redis: Redis, session_id: str) -> bool:
    """Refresh the TTL of a session."""
    key = f"{SESSION_PREFIX}{session_id}"
    result = await redis.expire(key, SESSION_TTL)
    return bool(result)


async def delete_user_sessions(redis: Redis, user_id: UUID) -> int:
    """Delete all sessions belonging to a user."""
    user_id_str = str(user_id)
    deleted = 0
    async for key in redis.scan_iter(f"{SESSION_PREFIX}*"):
        value = await redis.get(key)
        if value and value.decode() == user_id_str:  # type: ignore[union-attr]
            await redis.delete(key)
            deleted += 1

    return deleted
