"""Work to do after a change is committed, such as the billing e-mails.

During a request, this work runs after the response. The person does not wait
for the mail server. In a job or in the backoffice, it runs at once. If the
server restarts before the work runs, the daily job sends the notices again.
"""

import logging
from collections.abc import Awaitable, Callable

from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

Work = Callable[[], Awaitable[None]]

_DEFERRED = "follow_ups"
"""The key of the deferred work in a request's `session.info`."""


def defer(session: AsyncSession) -> None:
    """Keep the work of this session for after the response."""
    session.info[_DEFERRED] = []


async def run_or_defer(session: AsyncSession, work: Work) -> None:
    """Run the work now, or after the response when the session defers it."""
    deferred: list[Work] | None = session.info.get(_DEFERRED)
    if deferred is None:
        await work()
        return

    deferred.append(work)


async def run_deferred(session: AsyncSession) -> None:
    """Run the deferred work of a request in order. Log a failure and go on
    with the next work.

    The reads of the response leave a transaction open on the request's
    session. It is committed first, so the connection goes back to the pool.
    Each work opens a session of its own.
    """
    deferred: list[Work] = session.info.pop(_DEFERRED, [])
    await session.commit()
    for work in deferred:
        try:
            await work()
        except Exception:
            logger.exception("Follow-up work failed")
