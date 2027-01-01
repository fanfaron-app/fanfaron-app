import asyncio
import json
import logging
from collections.abc import Callable, Collection
from functools import cache
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx2
import requests
from google.auth.transport.requests import Request
from google.oauth2 import service_account
from pydantic import BaseModel, Field, HttpUrl, ValidationError
from pywebpush import WebPushException, webpush
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.formatting import Amount
from fanfaron.i18n import SUPPORTED_LOCALES, Localized, Msg, Plural, Verbatim
from fanfaron.models import (
    Attendance,
    AttendanceStatus,
    Expense,
    Fanfare,
    Musician,
    MusicianRole,
    PushSubscription,
    PushTransport,
    User,
)
from fanfaron.services.activity import plain_excerpt
from fanfaron.services.event_mentions import EventMention
from fanfaron.services.expense_categories import NO_CATEGORY, expense_label
from fanfaron.services.notification_kinds import (
    ANNOUNCEMENT_CREATED,
    ATTENDANCE_SET,
    BOARD_INVITATION,
    COVER_ENDING,
    COVER_READ_ONLY,
    DELETION_CANCELLED,
    DELETION_REQUESTED,
    EVENT_CANCELLED,
    EVENT_CONFIRMED,
    EVENT_CREATED,
    EVENT_DELETED,
    EVENT_RESTORED,
    EXPENSE_SUBMITTED,
    EXPENSES_SETTLED,
    LINE_UP_CHANGE,
    MUSICIAN_LEFT,
    ROLE_CHANGED,
    NotificationKind,
)
from fanfaron.services.roster import (
    band_access_clauses,
    board_clauses,
    on_roster_clauses,
)
from fanfaron.services.storage import absolute_url, logo_url

logger = logging.getLogger(__name__)

PUSH_TIMEOUT = 10.0
"""Seconds to wait for a push service before moving on to the next device."""

WEB_PUSH_TTL = 4 * 7 * 24 * 3600
"""Seconds a push service keeps a notification for a browser that is offline.

Four weeks, as FCM does by default for the Android app. Without it, pywebpush
sends a TTL of 0: per RFC 8030 §5.2, the service then drops the notification
if the browser is not connected at that moment."""


# ---------------------------------------------------------------------------
# FCM credentials (lazy-loaded singleton)
# ---------------------------------------------------------------------------

FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


@cache
def _load_fcm_credentials(account_json: str) -> tuple[Any, str]:
    """The FCM service account and its project, read once per process."""
    info = json.loads(account_json)
    if not isinstance(info, dict):
        raise ValueError("The FCM service account is not a JSON object")

    credentials = service_account.Credentials.from_service_account_info(  # type: ignore[no-untyped-call]
        info, scopes=[FCM_SCOPE]
    )
    return credentials, info["project_id"]


def _get_fcm_credentials() -> tuple[Any, str] | None:
    """The FCM credentials, or None when they are not set or cannot be read.

    A failure is not cached: the next push tries again.
    """
    if not settings.fcm_service_account_json:
        return None

    try:
        return _load_fcm_credentials(settings.fcm_service_account_json)
    except ValueError, KeyError:
        logger.exception("Failed to load FCM credentials")
        return None


async def send_fcm(
    token: str,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
    *,
    image: str | None = None,
) -> bool:
    """Send a push notification via FCM HTTP v1 API. Returns False on stale token.

    ``image`` is the URL of a picture. Android shows it as a thumbnail, and in
    full size once the notification is expanded.
    """
    creds_result = _get_fcm_credentials()
    if creds_result is None:
        logger.debug("FCM not configured, skipping")
        return True

    creds, project_id = creds_result

    # The refresh is a blocking HTTP call: run it off the event loop.
    if not creds.valid:
        await asyncio.to_thread(creds.refresh, Request())

    message: dict[str, Any] = {
        "message": {
            "token": token,
            "notification": {"title": title, "body": body},
        }
    }
    if image:
        message["message"]["notification"]["image"] = image

    if data:
        message["message"]["data"] = data

    url = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"

    try:
        async with httpx2.AsyncClient() as client:
            response = await client.post(
                url,
                json=message,
                headers={"Authorization": f"Bearer {creds.token}"},
                timeout=PUSH_TIMEOUT,
            )
    except httpx2.TransportError as exc:
        logger.warning("FCM send failed (%s)", type(exc).__name__)
        return True

    if response.status_code == 404:
        logger.info("FCM token stale (404), marking for removal: %s…", token[:20])
        return False

    if response.status_code >= 400:
        logger.warning("FCM send failed (%d): %s", response.status_code, response.text)

    return True


# ---------------------------------------------------------------------------
# Web Push sender
# ---------------------------------------------------------------------------

# The endpoint of a Web Push subscription is chosen by whoever calls /subscribe,
# and the server POSTs to it later — so an unchecked one turns this app into an
# HTTP client aimed wherever the caller likes, internal addresses included. The
# hosts that can legitimately appear are a closed set, one per browser vendor.
# Pinning the name rather than the resolved address is what makes it airtight:
# there is no address left to re-resolve between the check and the request.
WEB_PUSH_HOSTS = frozenset(
    {
        "updates.push.services.mozilla.com",  # Firefox
        "fcm.googleapis.com",  # Chrome, Edge, and every other Chromium
        "web.push.apple.com",  # Safari
    }
)
# Legacy Edge hands out one host per region, so this family is matched by suffix.
WEB_PUSH_HOST_SUFFIXES = (".notify.windows.com",)


class _WebPushKeys(BaseModel):
    p256dh: str = Field(min_length=1)
    auth: str = Field(min_length=1)


class _WebPushSubscription(BaseModel):
    endpoint: HttpUrl
    keys: _WebPushKeys


def _host_is_a_push_service(host: str) -> bool:
    """Whether a hostname belongs to a browser's push service."""
    host = host.lower()
    return host in WEB_PUSH_HOSTS or host.endswith(WEB_PUSH_HOST_SUFFIXES)


def validate_web_push_token(token: str) -> None:
    """Check a Web Push subscription before the server ever posts to it.

    Raises ValueError, which Pydantic turns into a 422 on the subscribe route.
    """
    try:
        subscription = _WebPushSubscription.model_validate_json(token)
    except ValidationError as exc:
        raise ValueError("Malformed Web Push subscription") from exc

    endpoint = subscription.endpoint
    if endpoint.scheme != "https":
        raise ValueError("Web Push endpoint must use HTTPS")

    if not _host_is_a_push_service(endpoint.host or ""):
        raise ValueError("Unknown Web Push service")


async def send_web_push(
    subscription_json: str,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
    *,
    icon: str | None = None,
) -> bool:
    """Send a Web Push notification. Returns False on expired subscription.

    ``icon`` is the URL of the picture shown next to the text. Without it the
    service worker shows the app icon.
    """
    if not settings.vapid_private_key:
        logger.debug("VAPID not configured, skipping Web Push")
        return True

    # Checked again on the way out, not only at subscribe time: a row stored
    # before the endpoint was ever validated must not be posted to either.
    # Dropping it is the honest answer — nothing will ever make it deliverable.
    try:
        validate_web_push_token(subscription_json)
    except ValueError as exc:
        logger.warning("Dropping unusable Web Push subscription: %s", exc)
        return False

    content = {"title": title, "body": body} | ({"icon": icon} if icon else {})
    payload = json.dumps((data or {}) | content)
    subscription_info = json.loads(subscription_json)

    try:
        # pywebpush is synchronous, so the whole round trip would otherwise
        # block the event loop once per subscriber, in series.
        await asyncio.to_thread(
            webpush,
            subscription_info=subscription_info,
            data=payload,
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_claim_email},
            ttl=WEB_PUSH_TTL,
            timeout=PUSH_TIMEOUT,
        )
        return True
    except requests.RequestException as exc:
        logger.warning("Web Push send failed (%s)", type(exc).__name__)
        return True
    except WebPushException as e:
        # Only the status code: the exception's own message carries the body the
        # remote returned, which has no business landing in our logs.
        status_code = getattr(getattr(e, "response", None), "status_code", None)
        if status_code in (404, 410):
            logger.info("Web Push subscription expired (%d)", status_code)
            return False

        logger.warning("Web Push send failed (status %s)", status_code)
        return True


# ---------------------------------------------------------------------------
# Dispatch logic
# ---------------------------------------------------------------------------


def _band_logo(fanfare: Fanfare) -> str | None:
    """Absolute URL of the band's logo, or None when the band has none.

    The phone downloads the picture itself, so a path on this site is not enough.
    """
    url = logo_url(fanfare.logo)
    return absolute_url(url) if url else None


type Body = Localized | Callable[[str, ZoneInfo], str]
"""A notification's text: the same for every reader of a language, or written
for each reader's language and time zone, as a date is."""


def render_body(body: Body, locale: str, tz: ZoneInfo) -> str:
    """A notification's text for one reader."""
    return body(locale, tz) if callable(body) else body.render(locale)


def _about_event(template: Msg, event: EventMention) -> Body:
    """A text about an event, with the event's day in the reader's time
    zone."""
    return lambda locale, tz: template.render(locale, event=event.render(locale, tz))


def _with_note(text: Localized, note: str) -> Body:
    """A text followed by a note a member wrote, which reads the same in every
    language."""
    return lambda locale, _tz: f"{text.render(locale)} · {note}"


def recipient_locale(user: User) -> str:
    """The language of the texts sent to a user: theirs, or the default one
    while it is unknown or no longer supported."""
    if user.locale in SUPPORTED_LOCALES:
        return user.locale

    return settings.default_user_locale


def recipient_timezone(user: User) -> ZoneInfo:
    """The time zone of the dates sent to a user: theirs, or the default one
    while the app has not reported it, or once the time zone database no
    longer knows it."""
    if user.timezone:
        try:
            return ZoneInfo(user.timezone)
        except ZoneInfoNotFoundError, ValueError:
            logger.warning("Unknown time zone %r, using the default", user.timezone)

    return ZoneInfo(settings.default_user_timezone)


def notification_data(band: Fanfare, page: str | None) -> dict[str, str] | None:
    """What a notification carries for the app: the page of the band a tap
    opens, when it has one."""
    return {"link": f"/fanfare/{band.slug}/{page}"} if page else None


async def notify_musicians(
    session: AsyncSession,
    musician_ids: list[UUID],
    kind: NotificationKind,
    body: Body,
    page: str | None = None,
    exclude_user_ids: Collection[UUID] = (),
) -> None:
    """Send push notifications to a list of musicians, respecting preferences.

    The users excluded are those who made the change: they know of it.

    `page` is where a tap leads, within the band, such as "events/<id>" (see
    `notification_data`). Without it, a tap opens the app.

    Each notification shows the musician's band: its name before the title, and
    its logo as the picture. It is written in the user's language. A user gets
    one notification per subscription, for the last of their musicians read:
    callers pass musicians of a single band.
    """
    if not musician_ids:
        return

    try:
        # Load musicians with preferences
        result = await session.execute(
            select(Musician)
            .where(col(Musician.id).in_(musician_ids))
            .options(
                selectinload(Musician.notification_preference),
                selectinload(Musician.fanfare),
                selectinload(Musician.user),
            )
        )
        musicians = result.scalars().all()

        # Eligible users, each with the band the notification is about, and the
        # language and time zone to write it in
        recipients: dict[UUID, tuple[Fanfare, str, ZoneInfo]] = {}
        for musician in musicians:
            if musician.user_id in exclude_user_ids:
                continue

            # Nothing a demo band does reaches anyone's phone.
            if musician.fanfare.is_demo:
                continue

            pref = musician.notification_preference
            if pref and not getattr(pref, kind.category.value, True):
                continue

            recipients[musician.user_id] = (
                musician.fanfare,
                recipient_locale(musician.user),
                recipient_timezone(musician.user),
            )

        if not recipients:
            return

        # Bulk-load all subscriptions for target users
        sub_result = await session.execute(
            select(PushSubscription).where(
                col(PushSubscription.user_id).in_(list(recipients))
            )
        )
        subscriptions = sub_result.scalars().all()

        stale_subscription_ids: list[UUID] = []

        # Texts, logo and link, built once per band, language and time zone
        # rather than once per device
        shown = {
            (band.id, locale, tz): (
                f"{band.name} · {kind.title.render(locale)}",
                render_body(body, locale, tz),
                _band_logo(band),
                notification_data(band, page),
            )
            for band, locale, tz in recipients.values()
        }

        for sub in subscriptions:
            band, locale, tz = recipients[sub.user_id]
            band_title, text, logo, data = shown[band.id, locale, tz]
            if sub.transport == PushTransport.FCM:
                success = await send_fcm(sub.token, band_title, text, data, image=logo)
            else:
                success = await send_web_push(
                    sub.token, band_title, text, data, icon=logo
                )

            if not success:
                stale_subscription_ids.append(sub.id)

        # Clean up stale subscriptions
        if stale_subscription_ids:
            for sub_id in stale_subscription_ids:
                stale_sub = await session.get(PushSubscription, sub_id)
                if stale_sub:
                    await session.delete(stale_sub)

            await session.commit()

    except Exception:
        logger.exception("Failed to send notifications")


# ---------------------------------------------------------------------------
# Helper queries
# ---------------------------------------------------------------------------


async def _get_roster_musician_ids(
    session: AsyncSession, fanfare_id: UUID
) -> list[UUID]:
    """Get IDs of the musicians on a fanfare's line-up. Guests are left out:
    band-wide announcements are exactly what they opted out of."""
    result = await session.execute(
        select(Musician.id).where(
            Musician.fanfare_id == fanfare_id,
            *on_roster_clauses(),
        )
    )
    return list(result.scalars().all())


async def _get_attending_musician_ids(
    session: AsyncSession, event_id: UUID, statuses: list[AttendanceStatus]
) -> list[UUID]:
    """Get musician IDs with specific attendance statuses for an event.

    Guests are kept, unlike the two audiences around this one: they are brought
    in for a single event and an answer is exactly what makes the event theirs.
    Members who left are dropped, answer or not — an answer given last year is
    no reason to keep pushing to a phone that has left the band."""
    result = await session.execute(
        select(Attendance.musician_id)
        .join(Musician, col(Musician.id) == col(Attendance.musician_id))
        .where(
            Attendance.event_id == event_id,
            col(Attendance.status).in_(statuses),
            *band_access_clauses(),
        )
    )
    return list(result.scalars().all())


async def _get_board_musician_ids(
    session: AsyncSession, fanfare_id: UUID
) -> list[UUID]:
    """Get IDs of active board members in a fanfare."""
    result = await session.execute(
        select(Musician.id).where(
            Musician.fanfare_id == fanfare_id,
            *board_clauses(),
        )
    )
    return list(result.scalars().all())


async def _get_expected_musician_ids(
    session: AsyncSession, event_id: UUID, fanfare_id: UUID, *, board: bool = True
) -> list[UUID]:
    """Get IDs of the musicians who answered present to an event, and of the
    board with `board`."""
    present_ids = await _get_attending_musician_ids(
        session, event_id, [AttendanceStatus.PRESENT]
    )
    board_ids = await _get_board_musician_ids(session, fanfare_id) if board else []
    return list(set(present_ids) | set(board_ids))


# ---------------------------------------------------------------------------
# Convenience functions (one per trigger)
# ---------------------------------------------------------------------------


async def notify_event_created(
    session: AsyncSession,
    fanfare_id: UUID,
    event_id: UUID,
    event: EventMention,
    actor_user_id: UUID,
    also_knows: UUID | None = None,
) -> None:
    """Notify all active musicians that a new event was created.

    `also_knows` made a later change to it, such as putting it back: they are
    not told either.
    """
    musician_ids = await _get_roster_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        musician_ids,
        EVENT_CREATED,
        event.render,
        page=f"events/{event_id}",
        exclude_user_ids={actor_user_id, also_knows or actor_user_id},
    )


async def notify_event_cancelled(
    session: AsyncSession,
    event_id: UUID,
    event: EventMention,
    fanfare_id: UUID,
    actor_user_id: UUID,
    *,
    board: bool = True,
) -> None:
    """Notify PRESENT musicians + board that an event was cancelled.

    Without `board`, only the musicians who answered present: the others never
    heard of the event.
    """
    await notify_musicians(
        session,
        await _get_expected_musician_ids(session, event_id, fanfare_id, board=board),
        EVENT_CANCELLED,
        event.render,
        page=f"events/{event_id}",
        exclude_user_ids=(actor_user_id,),
    )


async def notify_event_confirmed(
    session: AsyncSession,
    event_id: UUID,
    event: EventMention,
    actor_user_id: UUID,
) -> None:
    """Notify PRESENT + MAYBE musicians that an event was confirmed."""
    attending_ids = await _get_attending_musician_ids(
        session, event_id, [AttendanceStatus.PRESENT, AttendanceStatus.MAYBE]
    )
    await notify_musicians(
        session,
        attending_ids,
        EVENT_CONFIRMED,
        event.render,
        page=f"events/{event_id}",
        exclude_user_ids=(actor_user_id,),
    )


async def notify_event_deleted(
    session: AsyncSession,
    event_id: UUID,
    event: EventMention,
    fanfare_id: UUID,
    actor_user_id: UUID,
    *,
    board: bool = True,
) -> None:
    """Notify PRESENT musicians that an event was deleted, and the board with
    `board`."""
    await notify_musicians(
        session,
        await _get_expected_musician_ids(session, event_id, fanfare_id, board=board),
        EVENT_DELETED,
        event.render,
        exclude_user_ids=(actor_user_id,),
    )


async def notify_event_restored(
    session: AsyncSession,
    event_id: UUID,
    event: EventMention,
    fanfare_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Notify PRESENT musicians + board, who heard of its deletion, that an
    event is back."""
    await notify_musicians(
        session,
        await _get_expected_musician_ids(session, event_id, fanfare_id),
        EVENT_RESTORED,
        event.render,
        page=f"events/{event_id}",
        exclude_user_ids=(actor_user_id,),
    )


async def notify_announcement_created(
    session: AsyncSession,
    fanfare_id: UUID,
    announcement_id: UUID,
    title_or_content: str,
    actor_user_id: UUID,
) -> None:
    """Notify all active musicians of a new announcement."""
    musician_ids = await _get_roster_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        musician_ids,
        ANNOUNCEMENT_CREATED,
        Verbatim(title_or_content),
        page=f"announcements/{announcement_id}",
        exclude_user_ids=(actor_user_id,),
    )


async def notify_library_change(
    session: AsyncSession,
    kind: NotificationKind,
    fanfare_id: UUID,
    page: str,
    name: str,
    actor_user_id: UUID,
    also_knows: UUID | None = None,
) -> None:
    """Tell the band about a change to its library: a new piece or setlist, or
    a piece archived or back from the archives. The text is its name, and a
    tap opens its `page`.

    `also_knows` made a later change to it, such as bringing a new piece back
    from the archives: they are not told either.
    """
    musician_ids = await _get_roster_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        musician_ids,
        kind,
        Verbatim(name),
        page=page,
        exclude_user_ids={actor_user_id, also_knows or actor_user_id},
    )


# The title starts with the band's name: the bodies do not repeat it.
_DELETION_REQUESTED_BODY = Msg("The band is scheduled for deletion")
_DELETION_CANCELLED_BODY = Msg("The deletion of the band has been cancelled")


async def notify_deletion_requested(
    session: AsyncSession,
    fanfare_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Notify all active musicians that fanfare deletion was requested."""
    musician_ids = await _get_roster_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        musician_ids,
        DELETION_REQUESTED,
        _DELETION_REQUESTED_BODY,
        exclude_user_ids=(actor_user_id,),
    )


async def notify_deletion_cancelled(
    session: AsyncSession,
    fanfare_id: UUID,
    actor_user_id: UUID,
) -> None:
    """Notify all active musicians that fanfare deletion was cancelled."""
    musician_ids = await _get_roster_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        musician_ids,
        DELETION_CANCELLED,
        _DELETION_CANCELLED_BODY,
        exclude_user_ids=(actor_user_id,),
    )


_ATTENDANCE_UPDATED_BODY = Msg(
    "Your attendance for {event} was updated by a board member"
)


async def notify_board_attendance_set(
    session: AsyncSession,
    target_musician_id: UUID,
    event_id: UUID,
    event: EventMention,
    actor_user_id: UUID,
) -> None:
    """Notify a musician that a board member set their attendance."""
    await notify_musicians(
        session,
        [target_musician_id],
        ATTENDANCE_SET,
        _about_event(_ATTENDANCE_UPDATED_BODY, event),
        page=f"events/{event_id}",
        exclude_user_ids=(actor_user_id,),
    )


_ROLE_MESSAGES = {
    MusicianRole.BOARD: Msg("You are now a board member"),
    MusicianRole.MEMBER: Msg("You are now a member"),
    MusicianRole.GUEST: Msg(
        "You are now a guest, and no longer notified of the band's activity"
    ),
}


async def notify_musician_role_changed(
    session: AsyncSession,
    target_musician_id: UUID,
    new_role: MusicianRole,
) -> None:
    """Notify a musician their role changed. One field, one notification: this
    covers what used to be promotion, demotion and status change."""
    await notify_musicians(
        session,
        [target_musician_id],
        ROLE_CHANGED,
        _ROLE_MESSAGES[new_role],
    )


_BOARD_INVITATION_BODY = Msg("{name} invites you to join the board")


async def notify_board_invitation(
    session: AsyncSession,
    target_musician_id: UUID,
    inviter_name: str,
    fanfare_slug: str,
) -> None:
    """Tell a member they are invited onto the board. A tap opens the
    invitation, where they answer it."""
    await notify_musicians(
        session,
        [target_musician_id],
        BOARD_INVITATION,
        _BOARD_INVITATION_BODY.bind(name=inviter_name),
        page=f"activity/invitation/{fanfare_slug}",
    )


# TRANSLATORS: what the claim is for, such as "Travel", then its amount.
_EXPENSE_SUBMITTED_BODY = Msg("{description} — {amount}")
# The count is at least one.
_EXPENSES_SETTLED_BODY = Plural(
    "{count} expense settled — {total}", "{count} expenses settled — {total}"
)


async def notify_expense_submitted(
    session: AsyncSession,
    fanfare_id: UUID,
    expense: Expense,
    actor_user_id: UUID,
) -> None:
    """Notify board members that a new expense claim was submitted."""
    board_ids = await _get_board_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        board_ids,
        EXPENSE_SUBMITTED,
        _EXPENSE_SUBMITTED_BODY.bind(
            description=expense_label(expense) or NO_CATEGORY,
            amount=Amount(expense.amount),
        ),
        page=f"expenses/{expense.id}",
        exclude_user_ids=(actor_user_id,),
    )


def settlement(expenses: list[Expense]) -> tuple[int, int, str | None]:
    """How many claims of one musician the board settled, for how much in all,
    and the note to send with them.

    A single claim carries the board's note: it is often why the amount is
    what it is.
    """
    count = len(expenses)
    total = sum(e.reimbursed_amount or 0 for e in expenses)
    return count, total, expenses[0].board_note if count == 1 else None


async def notify_expense_processed(
    session: AsyncSession,
    musician_id: UUID,
    count: int,
    total: int,
    note: str | None,
) -> None:
    """Notify a musician that the board settled `count` claims, and for how
    much in all (see `settlement`)."""
    settled = _EXPENSES_SETTLED_BODY.bind(count=count, total=Amount(total))
    body = _with_note(settled, plain_excerpt(note, 120)) if note else settled
    # A board member's own claims are in the board's list, under their name.
    musician = await session.get(Musician, musician_id)
    page = (
        f"expenses/by-musician/{musician_id}"
        if musician is not None and musician.is_board
        else "expenses"
    )

    await notify_musicians(
        session,
        [musician_id],
        EXPENSES_SETTLED,
        body,
        page=page,
    )


_SELF_ROLE_MESSAGES = {
    MusicianRole.GUEST: Msg("{name} is now a guest"),
    MusicianRole.MEMBER: Msg("{name} is a member again"),
    MusicianRole.BOARD: Msg("{name} joined the board"),
}


async def notify_board_own_role_changed(
    session: AsyncSession,
    fanfare_id: UUID,
    musician_name: str,
    new_role: MusicianRole,
    actor_user_id: UUID,
) -> None:
    """Notify the board that a musician changed their own role, or accepted to
    join the board. Without this the board could plan a gig around someone who
    quietly left the line-up."""
    board_ids = await _get_board_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        board_ids,
        LINE_UP_CHANGE,
        _SELF_ROLE_MESSAGES[new_role].bind(name=musician_name),
        exclude_user_ids=(actor_user_id,),
    )


_MUSICIAN_LEFT_BODY = Msg("{name} has left the band")


async def notify_musician_left(
    session: AsyncSession,
    fanfare_id: UUID,
    musician_name: str,
    actor_user_id: UUID,
) -> None:
    """Notify board members that a musician left the band."""
    board_ids = await _get_board_musician_ids(session, fanfare_id)
    await notify_musicians(
        session,
        board_ids,
        MUSICIAN_LEFT,
        _MUSICIAN_LEFT_BODY.bind(name=musician_name),
        exclude_user_ids=(actor_user_id,),
    )


_COVER_ENDING_BODY = Msg(
    "{fanfare} becomes read-only on {date}. The details went to the board."
)
_COVER_READ_ONLY_BODY = Msg(
    "{fanfare} is now read-only. The details went to the board."
)


async def notify_cover_ending(
    session: AsyncSession,
    board_ids: list[UUID],
    fanfare_name: str,
    date: Localized,
    *,
    read_only: bool,
) -> None:
    """Tell the board the band becomes read-only on that date, or has become so.

    Neutral on purpose: the apps may not lead to a payment, so the notification
    states what happens and points to the message the board got, e-mail or SMS.
    """
    kind, body = (
        (COVER_READ_ONLY, _COVER_READ_ONLY_BODY)
        if read_only
        else (COVER_ENDING, _COVER_ENDING_BODY)
    )
    await notify_musicians(
        session,
        board_ids,
        kind,
        body.bind(fanfare=fanfare_name, date=date),
    )
