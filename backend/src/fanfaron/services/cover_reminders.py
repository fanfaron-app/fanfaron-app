"""Tell the board before its band becomes read-only, and on the day it does.

A daily job. Each board member gets an e-mail about 30 days before the end of
the cover, 7 days before, and on the day the band becomes read-only. A board
member with no e-mail address gets an SMS instead. The board also gets a
neutral notification 7 days before and on the day. A journal keeps the job
from sending a reminder twice.
"""

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.formatting import Amount, Day
from fanfaron.i18n import Msg, Param
from fanfaron.models import (
    BandCover,
    CoverReminder,
    Fanfare,
    Musician,
    ReminderKind,
    User,
)
from fanfaron.services.billing import monthly_price
from fanfaron.services.cover import (
    CoverState,
    cover_from,
    covers_by_band,
    launched,
    read_only_since,
)
from fanfaron.services.email import Mail, localize_texts, render_html, send_email
from fanfaron.services.notifications import notify_cover_ending, recipient_locale
from fanfaron.services.roster import board_clauses
from fanfaron.services.sms import send_sms

logger = logging.getLogger(__name__)

BOARD_TIME_ZONE = ZoneInfo(settings.default_user_timezone)

MONTH_LEFT = timedelta(days=30)
WEEK_LEFT = timedelta(days=7)
# The reminder of the day is sent within this delay of the band turning
# read-only, so a job that was down still sends it, and a band that turned
# read-only long ago gets nothing new.
READ_ONLY_GRACE = timedelta(days=7)


def end_day(moment: datetime) -> Day:
    """The day a cover ends, such as "July 1, 2027", in each reader's language.

    The day in France, where the boards read it, rather than in UTC.
    """
    return Day(moment.astimezone(BOARD_TIME_ZONE).date(), weekday=False, year=True)


_SUBJECT = {
    ReminderKind.MONTH_LEFT: Msg("{band} becomes read-only on {date}"),
    ReminderKind.WEEK_LEFT: Msg("{band} becomes read-only on {date}"),
    ReminderKind.READ_ONLY: Msg("{band} is now read-only"),
}
# The title of an e-mail is its subject: the first paragraph only adds to it.
_UNLESS = Msg("This happens unless it subscribes before that day.")
_INTRO = {
    ReminderKind.MONTH_LEFT: _UNLESS,
    ReminderKind.WEEK_LEFT: _UNLESS,
    ReminderKind.READ_ONLY: Msg("It has had no subscription since {date}."),
}
_TEXT = {
    "greeting": Msg("Hello,"),
    "read_only": Msg(
        "A read-only band can still be read, sheet music included, "
        "offline too. But nobody can add or change an event, a piece or an "
        "announcement, nor answer an attendance, and its invitations are "
        "frozen."
    ),
    "price": Msg("{amount} a month for the whole band"),
    "terms": Msg(
        "By SEPA direct debit from the association's account, or by card. "
        "No commitment, cancel online. Invoice in the association's name."
    ),
    "button": Msg("Manage the subscription of {band}"),
    "action": Msg("To manage the subscription: {url}"),
    "link": Msg("Or open this link:"),
    "footer": Msg("You get this email because you sit on the board of {band} on"),
}
# TRANSLATORS: a text message. Use only letters of the GSM 7-bit alphabet
# where the language allows it: a single other letter, such as ç or ã,
# halves its length and doubles its cost.
_SMS_ENDING = Msg(
    "Fanfaron: without a subscription, {band} becomes read-only on "
    "{date}. Manage it: {url}"
)
# TRANSLATORS: a text message, in the GSM 7-bit alphabet where possible.
_SMS_READ_ONLY = Msg("Fanfaron: {band} is now read-only. To reopen it: {url}")
_SMS = {
    ReminderKind.MONTH_LEFT: _SMS_ENDING,
    ReminderKind.WEEK_LEFT: _SMS_ENDING,
    ReminderKind.READ_ONLY: _SMS_READ_ONLY,
}


@dataclass(frozen=True)
class Due:
    """A reminder to send: what it needs of the band, read once.

    Plain values rather than the band's row: a rollback after a failed send
    expires every loaded row, and reading one then would hit the database.
    """

    fanfare_id: UUID
    name: str
    slug: str
    end: datetime
    kind: ReminderKind
    price_cents: int | None = None
    """The monthly price today, None while none is set."""


def subscription_url(slug: str) -> str:
    """Where the board manages the band's subscription, on the website."""
    return f"{settings.app_url}/fanfare/{slug}/settings/subscription"


def cover_end(
    fanfare: Fanfare, covers: list[BandCover], now: datetime
) -> tuple[datetime | None, bool]:
    """The end of the cover the reminders are about, and whether it has passed.

    For a band still covered, when its cover runs out, or None when it has no
    end. For a read-only band, when it became so. `covers` holds every row,
    those taken back included.
    """
    active = [cover for cover in covers if cover.revoked_at is None]
    cover = cover_from(fanfare, active, now)
    if cover.state != CoverState.READ_ONLY:
        return cover.until, False
    return read_only_since(fanfare, covers, now), True


def reminder_due(
    read_only: bool, end: datetime | None, now: datetime
) -> ReminderKind | None:
    """The reminder to send now, if any: the most urgent one only.

    A job that missed the month reminder sends the week one, not both.
    """
    if end is None:
        return None
    if read_only:
        return ReminderKind.READ_ONLY if now - end < READ_ONLY_GRACE else None
    left = end - now
    if left <= WEEK_LEFT:
        return ReminderKind.WEEK_LEFT
    if left <= MONTH_LEFT:
        return ReminderKind.MONTH_LEFT
    return None


async def _board(session: AsyncSession, fanfare_id: UUID) -> list[tuple[UUID, User]]:
    """The band's board: each member's musician id, and account."""
    result = await session.execute(
        select(Musician.id, User)
        .join(User, col(Musician.user_id) == User.id)
        .where(Musician.fanfare_id == fanfare_id, *board_clauses())
    )
    return [(musician_id, user) for musician_id, user in result.all()]


def reminder_mail(due: Due, locale: str) -> Mail:
    """The reminder mail to one board member, in their language."""
    url = subscription_url(due.slug)
    values: dict[str, Param] = {
        "band": due.name,
        "date": end_day(due.end),
        "url": url,
        "amount": Amount(due.price_cents or 0),
    }
    subject = _SUBJECT[due.kind].render(locale, **values)
    text = localize_texts(_TEXT, locale, **values)
    text["title"] = subject
    text["intro"] = _INTRO[due.kind].render(locale, **values)
    if not due.price_cents:
        text["price"] = ""
    body = "\n\n".join(
        [
            text["greeting"],
            subject,
            text["intro"],
            text["read_only"],
            f"{text['price']}. {text['terms']}" if due.price_cents else text["terms"],
            text["action"],
        ]
    )
    html = render_html(
        "cover_reminder.html",
        locale=locale,
        subject=subject,
        preheader=text["intro"],
        text=text,
        url=url,
    )
    return Mail(subject, body + "\n", html)


async def _remind_by_email(to: str, due: Due, locale: str) -> bool:
    """Mail one board member the reminder, in their language."""
    mail = reminder_mail(due, locale)
    return await send_email(to, mail.subject, mail.text, mail.html)


async def _remind(session: AsyncSession, redis: Redis, due: Due) -> None:
    """Send one reminder to the whole board, by e-mail, SMS and notification."""
    board = await _board(session, due.fanfare_id)
    for _musician_id, user in board:
        locale = recipient_locale(user)
        if user.email:
            await _remind_by_email(user.email, due, locale)
        elif user.phone:
            message = _SMS[due.kind].render(
                locale,
                band=due.name,
                date=end_day(due.end),
                url=subscription_url(due.slug),
            )
            await send_sms(user.phone, message, redis)
    if due.kind != ReminderKind.MONTH_LEFT:
        await notify_cover_ending(
            session,
            [musician_id for musician_id, _user in board],
            due.name,
            end_day(due.end),
            read_only=due.kind == ReminderKind.READ_ONLY,
        )


async def _due(session: AsyncSession, now: datetime) -> list[Due]:
    """The reminders due now, one per band at most. A demo band is never
    billed."""
    result = await session.execute(
        select(Fanfare).where(
            col(Fanfare.deletion_requested_at).is_(None),
            col(Fanfare.demo_owner_id).is_(None),
        )
    )
    fanfares = list(result.scalars())
    covers = await covers_by_band(
        session, [fanfare.id for fanfare in fanfares], revoked=True
    )
    price_cents = await monthly_price(session, now)
    due = []
    for fanfare in fanfares:
        end, read_only = cover_end(fanfare, covers[fanfare.id], now)
        kind = reminder_due(read_only, end, now)
        if kind is not None and end is not None:
            due.append(
                Due(fanfare.id, fanfare.name, fanfare.slug, end, kind, price_cents)
            )
    return due


async def run_cover_reminders(
    session: AsyncSession, redis: Redis, now: datetime
) -> None:
    """Send the reminders due today, each band once per end of cover."""
    if not launched(now):
        return
    due = await _due(session, now)
    sent_rows = await session.execute(
        select(
            CoverReminder.fanfare_id, CoverReminder.cover_end, CoverReminder.kind
        ).where(col(CoverReminder.fanfare_id).in_([d.fanfare_id for d in due]))
    )
    sent = {tuple(row) for row in sent_rows}
    for reminder in due:
        if (reminder.fanfare_id, reminder.end, reminder.kind) in sent:
            continue
        # Recorded before sending: a reminder lost to a crash beats the whole
        # board getting it twice. A run that overlaps this one may have
        # recorded it first: then it is that run's to send.
        session.add(
            CoverReminder(
                fanfare_id=reminder.fanfare_id,
                cover_end=reminder.end,
                kind=reminder.kind,
            )
        )
        try:
            await session.commit()
        except IntegrityError:
            await session.rollback()
            continue
        try:
            await _remind(session, redis, reminder)
        except Exception:
            # The next bands still get theirs.
            await session.rollback()
            logger.exception(
                "Cover reminder %s failed for band %s",
                reminder.kind,
                reminder.fanfare_id,
            )
