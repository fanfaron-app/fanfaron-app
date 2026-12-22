import logging
import re
from datetime import UTC, datetime
from typing import NamedTuple
from uuid import UUID

import sentry_sdk
from redis.asyncio import Redis
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import Headers

from fanfaron.models import ClientVersion

PLATFORMS = frozenset({"android", "ios", "pwa", "web"})
"""What the app says it runs on. Anything else reads as other."""


# A build is a timestamp or a version code: short, and plain enough to show
# in the backoffice as it came.
_BUILD = re.compile(r"[0-9A-Za-z._+-]{1,32}")

# How long a user, platform and build stay recorded before the next request
# writes `updated_at` again.
RECORD_EVERY_SECONDS = 6 * 60 * 60

logger = logging.getLogger(__name__)


class Client(NamedTuple):
    """The version of the app that sent a request."""

    platform: str
    build: str
    native_build: str | None


UNKNOWN_CLIENT = Client(platform="unknown", build="unknown", native_build=None)
"""A client that does not say which version it is: one from before the
headers, or anything else that calls the API."""


def _build(value: str | None) -> str | None:
    """The build as sent, or None when it is missing or malformed."""
    if value is None or not _BUILD.fullmatch(value):
        return None

    return value


def client_from_headers(headers: Headers) -> Client | None:
    """The version of the app that sent the request. None for a client from
    before the headers, or for anything that does not send them."""
    build = _build(headers.get("x-client-build"))
    if build is None:
        return None

    platform = headers.get("x-client-platform", "")
    return Client(
        platform=platform if platform in PLATFORMS else "other",
        build=build,
        native_build=_build(headers.get("x-client-native")),
    )


def is_outdated(client: Client | None, minimum: int | None) -> bool:
    """Whether the app is older than the oldest build the API still serves.
    An app that does not send a numeric build is never outdated."""
    if client is None or minimum is None or not client.build.isdigit():
        return False

    return int(client.build) < minimum


def tag_client(client: Client | None) -> None:
    """Tag the errors of the request with the version of the app."""
    if client is None:
        return

    sentry_sdk.set_tag("client.platform", client.platform)
    sentry_sdk.set_tag("client.build", client.build)
    if client.native_build is not None:
        sentry_sdk.set_tag("client.native_build", client.native_build)


async def record_client_version(
    session: AsyncSession, redis: Redis, user_id: UUID, client: Client
) -> None:
    """Remember which build the user runs on this platform, and when.

    Written at most once every few hours for the same build, so that reading
    the API does not write to the database on each request. The upsert is not
    an ORM update, so it sets `updated_at` itself.

    It runs before the route, on the session of the request. It commits only a
    session with nothing pending, and a failed write does not fail the request.
    """
    key = (
        f"client-version:{user_id}:{client.platform}:"
        f"{client.build}:{client.native_build or ''}"
    )
    if await redis.exists(key):
        return

    if session.new or session.dirty or session.deleted:
        return

    insert = (
        postgresql_insert
        if session.get_bind().dialect.name == "postgresql"
        else sqlite_insert
    )
    now = datetime.now(UTC)
    values = {"native_build": client.native_build, "updated_at": now}
    try:
        # A savepoint, so that a failure leaves the request's own transaction
        # and the objects it loaded as they were.
        async with session.begin_nested():
            await session.execute(
                insert(ClientVersion)
                .values(
                    user_id=user_id,
                    platform=client.platform,
                    build=client.build,
                    created_at=now,
                    **values,
                )
                .on_conflict_do_update(
                    index_elements=["user_id", "platform", "build"], set_=values
                )
            )

        await session.commit()
    except SQLAlchemyError:
        logger.exception("Could not record the version of the app")
        return

    await redis.set(key, 1, ex=RECORD_EVERY_SECONDS)
