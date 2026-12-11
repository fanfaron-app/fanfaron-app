"""The work that follows a change: now, or after the response."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.services import follow_ups


async def test_work_runs_at_once_outside_a_request(async_session: AsyncSession):
    """A job's session does not defer: the work is done when the call returns."""
    done: list[str] = []

    async def work() -> None:
        """Note the work."""
        done.append("work")

    await follow_ups.run_or_defer(async_session, work)
    assert done == ["work"]


async def test_deferred_work_runs_in_order_past_a_failure(
    async_session: AsyncSession, caplog
):
    """A failure is logged, and the next work still runs."""
    done: list[str] = []

    async def broken() -> None:
        """Fail."""
        raise RuntimeError("mail server down")

    async def work() -> None:
        """Note the work."""
        done.append("work")

    follow_ups.defer(async_session)
    await follow_ups.run_or_defer(async_session, broken)
    await follow_ups.run_or_defer(async_session, work)
    assert done == []

    with caplog.at_level(logging.ERROR, logger="fanfaron.services.follow_ups"):
        await follow_ups.run_deferred(async_session)

    assert done == ["work"]
    assert "Follow-up work failed" in caplog.text


async def test_the_session_defers_no_more_once_run(async_session: AsyncSession):
    """Work given to the session after the response runs at once."""
    done: list[str] = []

    async def work() -> None:
        """Note the work."""
        done.append("work")

    follow_ups.defer(async_session)
    await follow_ups.run_deferred(async_session)
    await follow_ups.run_or_defer(async_session, work)
    assert done == ["work"]
