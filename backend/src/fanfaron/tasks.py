"""Dramatiq broker configuration and background actors.

Actors are declared async and bridged to a sync worker by Dramatiq's AsyncIO
middleware. Under tests an in-memory StubBroker is used so nothing touches Redis;
the real work lives in `evaluate_event_notification_impl`, a plain coroutine that
is unit-tested directly.
"""

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import dramatiq
from dramatiq.broker import Broker
from dramatiq.brokers.redis import RedisBroker
from dramatiq.brokers.stub import StubBroker
from dramatiq.middleware import AsyncIO
from periodiq import PeriodiqMiddleware, cron
from redis.asyncio import Redis

from fanfaron.config import settings
from fanfaron.database import async_session
from fanfaron.i18n import check_catalogs
from fanfaron.models import HeldTopic
from fanfaron.observability import configure_logging, init_sentry
from fanfaron.services import thumbnails
from fanfaron.services.activity import purge_old_activities, record_held_events
from fanfaron.services.adoption import record_daily_usage
from fanfaron.services.band_export import prepare_export, purge_exports
from fanfaron.services.billing import run_billing
from fanfaron.services.cover_reminders import run_cover_reminders
from fanfaron.services.deletion import purge_due_fanfares
from fanfaron.services.demo import purge_stale_demos
from fanfaron.services.event_mentions import MentionArgs, mention_from_args
from fanfaron.services.event_notifications import (
    run_attendance_check,
    run_event_notification_check,
    run_event_status_check,
)
from fanfaron.services.held_notifications import run_held_check
from fanfaron.services.invitations import (
    expire_invitations,
    forget_expired_identifiers,
)
from fanfaron.services.member_notifications import run_role_check
from fanfaron.services.notifications import (
    notify_event_deleted,
    notify_expense_processed,
    notify_musician_left,
)
from fanfaron.services.otp import purge_expired_otps

logger = logging.getLogger(__name__)

# The `dramatiq` and `periodiq` CLIs load this module, not `main`, so this is
# where the worker and the scheduler get their observability. Handlers are left
# to the Dramatiq CLI, and Sentry must be initialised before the broker exists:
# its (auto-enabled) integration hooks in when the broker is created.
configure_logging(with_handlers=False)
init_sentry()


def _build_broker() -> Broker:
    """In-memory stub broker under tests, Redis-backed broker otherwise."""
    if settings.testing:
        return StubBroker()
    # The API and the worker both start here, and both write translated texts.
    check_catalogs()
    return RedisBroker(url=settings.redis_url)  # type: ignore[no-untyped-call]


broker = _build_broker()
broker.add_middleware(AsyncIO())
broker.add_middleware(PeriodiqMiddleware())
dramatiq.set_broker(broker)


async def evaluate_event_notification_impl(event_id: str) -> None:
    """Open a session and re-evaluate one event's debounced state change."""
    async with async_session() as session:
        await run_event_notification_check(session, UUID(event_id))


evaluate_event_notification = dramatiq.actor(evaluate_event_notification_impl)


# Kept for one release, with the columns they read: the checks queued before
# the held notifications still run. New changes go through `schedule_held`.
async def evaluate_event_status_impl(
    event_id: str, change_id: str, actor_user_id: str
) -> None:
    """Open a session and announce an event's status once its edits settle."""
    async with async_session() as session:
        await run_event_status_check(
            session, UUID(event_id), UUID(change_id), UUID(actor_user_id)
        )


evaluate_event_status = dramatiq.actor(evaluate_event_status_impl)


async def evaluate_attendance_impl(
    event_id: str, musician_id: str, change_id: str, actor_user_id: str
) -> None:
    """Open a session and tell a musician the board changed their answer."""
    async with async_session() as session:
        await run_attendance_check(
            session,
            UUID(event_id),
            UUID(musician_id),
            UUID(change_id),
            UUID(actor_user_id),
        )


evaluate_attendance = dramatiq.actor(evaluate_attendance_impl)


async def evaluate_role_impl(
    musician_id: str, change_id: str, actor_user_id: str, origin: str
) -> None:
    """Open a session and announce a role change once its edits settle.

    `origin` is "self" when the member changed their own role, "board" when
    the board did, even to their own seat.
    """
    async with async_session() as session:
        await run_role_check(
            session,
            UUID(musician_id),
            UUID(change_id),
            UUID(actor_user_id),
            by_self=origin == "self",
        )


evaluate_role = dramatiq.actor(evaluate_role_impl)


def schedule_debounced(actor: dramatiq.Actor[..., None], *args: str) -> None:
    """Queue a check to run once a burst of edits has settled.

    Best-effort: a broker hiccup must never fail the user's request.
    """
    try:
        actor.send_with_options(
            args=args, delay=settings.event_notification_debounce_seconds * 1000
        )
    except Exception:
        logger.warning("Failed to enqueue %s%s", actor.actor_name, args, exc_info=True)


async def evaluate_held_impl(topic: str, subject_id: str, change_id: str) -> None:
    """Open a session and send a held notification once its change settles."""
    async with async_session() as session:
        await run_held_check(
            session, HeldTopic(topic), UUID(subject_id), UUID(change_id)
        )


evaluate_held = dramatiq.actor(evaluate_held_impl)


async def _queue(
    actor: dramatiq.Actor[..., None],
    impl: Callable[..., Awaitable[None]],
    *args: str | int | bool | list[str] | MentionArgs | None,
    delay: int | None = None,
) -> None:
    """Queue a notification once the change is committed.

    If the broker cannot take it, `impl` runs at once: the notification goes
    out now rather than not at all. It opens its own session, so a rollback
    there leaves the request's objects alone.
    """
    try:
        actor.send_with_options(args=args, delay=delay)
    except Exception:
        logger.warning(
            "Failed to enqueue %s, sending it now", actor.actor_name, exc_info=True
        )
        await impl(*args)


async def schedule_held(topic: HeldTopic, subject_id: UUID, change_id: UUID) -> None:
    """Queue the check of a held notification, for once its wait is over."""
    await _queue(
        evaluate_held,
        evaluate_held_impl,
        topic.value,
        str(subject_id),
        str(change_id),
        delay=settings.event_notification_debounce_seconds * 1000,
    )


async def _send_soon(
    actor: dramatiq.Actor[..., None],
    impl: Callable[..., Awaitable[None]],
    *args: str | int | bool | list[str] | MentionArgs | None,
) -> None:
    """Queue a notification that cannot be undone, to go out at once but
    after the request."""
    await _queue(actor, impl, *args)


async def send_expenses_settled_impl(
    musician_id: str, count: int, total: int, note: str | None
) -> None:
    """Tell a musician the board settled their claims."""
    async with async_session() as session:
        await notify_expense_processed(session, UUID(musician_id), count, total, note)


send_expenses_settled_task = dramatiq.actor(send_expenses_settled_impl)


async def send_expenses_settled(
    musician_id: UUID, count: int, total: int, note: str | None
) -> None:
    """Tell a musician, after the request, that the board settled their
    claims."""
    await _send_soon(
        send_expenses_settled_task,
        send_expenses_settled_impl,
        str(musician_id),
        count,
        total,
        note,
    )


async def send_musician_left_impl(
    fanfare_id: str, name: str, actor_user_id: str
) -> None:
    """Tell the board a musician left the band."""
    async with async_session() as session:
        await notify_musician_left(session, UUID(fanfare_id), name, UUID(actor_user_id))


send_musician_left_task = dramatiq.actor(send_musician_left_impl)


async def send_musician_left(fanfare_id: UUID, name: str, actor_user_id: UUID) -> None:
    """Tell the board, after the request, that a musician left the band."""
    await _send_soon(
        send_musician_left_task,
        send_musician_left_impl,
        str(fanfare_id),
        name,
        str(actor_user_id),
    )


async def send_event_deleted_impl(
    fanfare_id: str,
    present_musician_ids: list[str],
    mention: MentionArgs,
    actor_user_id: str,
    board: bool,
) -> None:
    """Tell who answered present, and the board with `board`, that an event
    was deleted."""
    async with async_session() as session:
        await notify_event_deleted(
            session,
            UUID(fanfare_id),
            [UUID(musician_id) for musician_id in present_musician_ids],
            mention_from_args(mention),
            UUID(actor_user_id),
            board=board,
        )


send_event_deleted_task = dramatiq.actor(send_event_deleted_impl)


async def send_event_deleted(
    fanfare_id: UUID,
    present_musician_ids: list[UUID],
    mention: MentionArgs,
    actor_user_id: UUID,
    *,
    board: bool,
) -> None:
    """Tell who answered present, and the board with `board`, after the
    request, that an event was deleted. The event is gone by then: the
    mention carries what the text needs."""
    await _send_soon(
        send_event_deleted_task,
        send_event_deleted_impl,
        str(fanfare_id),
        [str(musician_id) for musician_id in present_musician_ids],
        mention,
        str(actor_user_id),
        board,
    )


def generate_thumbnail_impl(filename: str) -> None:
    """Draw and store the thumbnail of one stored file."""
    thumbnails.generate(filename)


# Declared sync, unlike the actors above: rendering a page is processor work
# with nothing to await, and a coroutine would hold the worker's loop for the
# whole of it.
generate_thumbnail = dramatiq.actor(generate_thumbnail_impl)


def schedule_thumbnail(filename: str, content_type: str | None) -> None:
    """Queue the thumbnail of a freshly stored file, if it is one we can draw.

    Best-effort, as everywhere a request enqueues work: a broker hiccup costs
    the file's tile an icon until it is uploaded again, never the upload itself.
    """
    if not thumbnails.is_thumbnailable(content_type):
        return
    try:
        generate_thumbnail.send(filename)
    except Exception:
        logger.warning("Failed to enqueue thumbnail for %s", filename, exc_info=True)


async def prepare_band_export_impl(export_id: str) -> None:
    """Build the archive of a band export and tell who asked for it."""
    async with async_session() as session:
        await prepare_export(session, UUID(export_id), datetime.now(UTC))


# Its own queue, so a test run can work it alone. Never retried: a failure is
# shown on the exports page, where the board asks again. A big band's archive
# takes a few minutes, more than Dramatiq's default limit of ten would allow on
# a slow day.
prepare_band_export = dramatiq.actor(
    queue_name="band_exports", max_retries=0, time_limit=30 * 60 * 1000
)(prepare_band_export_impl)


def queue_band_export(export_id: UUID) -> bool:
    """Queue the preparation of a band export. Returns False when the broker
    cannot take it."""
    try:
        prepare_band_export.send(str(export_id))
    except Exception:
        logger.warning("Failed to enqueue band export %s", export_id, exc_info=True)
        return False
    return True


async def purge_old_activities_impl() -> None:
    """Delete activity-feed entries past the retention window."""
    cutoff = datetime.now(UTC) - timedelta(days=settings.activity_retention_days)
    async with async_session() as session:
        await purge_old_activities(session, cutoff)
        await session.commit()


async def record_held_events_impl() -> None:
    """Add the confirmed events that are over to the activity feed."""
    async with async_session() as session:
        await record_held_events(session, datetime.now(UTC))
        await session.commit()


async def purge_expired_otps_impl() -> None:
    """Delete OTP codes whose expiry has passed."""
    async with async_session() as session:
        await purge_expired_otps(session)
        await session.commit()


async def purge_deleted_fanfares_impl() -> None:
    """Delete the bands whose grace period has run out."""
    async with async_session() as session:
        for slug in await purge_due_fanfares(session):
            logger.info("Deleted fanfare %s: grace period over", slug)


async def purge_stale_demos_impl() -> None:
    """Delete the demo bands nobody opened for too long."""
    async with async_session() as session:
        count = await purge_stale_demos(session, datetime.now(UTC))
    if count:
        logger.info("Deleted %d demo bands left alone", count)


async def purge_band_exports_impl() -> None:
    """Delete the band export archives past their days."""
    async with async_session() as session:
        count = await purge_exports(session, datetime.now(UTC))
    if count:
        logger.info("Deleted %d band export archives", count)


async def record_daily_usage_impl() -> None:
    """Count the accounts that used the app the day before."""
    async with async_session() as session:
        await record_daily_usage(session, datetime.now(UTC))


async def send_cover_reminders_impl() -> None:
    """Remind the boards whose band becomes read-only soon, or just has."""
    redis = Redis.from_url(settings.redis_url)
    try:
        async with async_session() as session:
            await run_cover_reminders(session, redis, datetime.now(UTC))
    finally:
        await redis.aclose()


async def expire_invitations_impl() -> None:
    """Close the invitations nobody answered in time, and forget whom the ones
    the board no longer sees were sent to."""
    async with async_session() as session:
        await expire_invitations(session)
        await forget_expired_identifiers(session)
        await session.commit()


async def run_billing_impl() -> None:
    """Charge the periods due and end the subscriptions whose time has come."""
    async with async_session() as session:
        await run_billing(session, datetime.now(UTC))


# Scheduled by the periodiq scheduler process; executed by the worker.
record_held_events_task = dramatiq.actor(periodic=cron("*/15 * * * *"))(
    record_held_events_impl
)
purge_old_activities_task = dramatiq.actor(periodic=cron("15 3 * * *"))(
    purge_old_activities_impl
)
purge_expired_otps_task = dramatiq.actor(periodic=cron("30 3 * * *"))(
    purge_expired_otps_impl
)
purge_deleted_fanfares_task = dramatiq.actor(periodic=cron("45 3 * * *"))(
    purge_deleted_fanfares_impl
)
purge_stale_demos_task = dramatiq.actor(periodic=cron("50 3 * * *"))(
    purge_stale_demos_impl
)
purge_band_exports_task = dramatiq.actor(periodic=cron("55 3 * * *"))(
    purge_band_exports_impl
)
# Hourly, so an invitation leaves the lists soon after it lapsed.
expire_invitations_task = dramatiq.actor(periodic=cron("5 * * * *"))(
    expire_invitations_impl
)
# Soon after midnight in Paris, winter or summer.
record_daily_usage_task = dramatiq.actor(periodic=cron("30 0 * * *"))(
    record_daily_usage_impl
)
# Early in the day in France, so the cover reminders after it see the
# subscriptions charged or ended that day.
run_billing_task = dramatiq.actor(periodic=cron("0 5 * * *"))(run_billing_impl)
# Morning in France, when a board member reads it.
send_cover_reminders_task = dramatiq.actor(periodic=cron("0 8 * * *"))(
    send_cover_reminders_impl
)
