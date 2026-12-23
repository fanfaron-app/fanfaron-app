"""The notice the team sends when it acts on a content or an account.

Per the Digital Services Act (Regulation (EU) 2022/2065, art. 17), the person
gets the reasons of the measure no later than when it starts: what was done,
why, on which ground, after a report or not, and how to contest it. A band's
board, which manages its band, sends nothing of the kind.

The notice goes by e-mail, or by SMS to an account with a phone only. Each
reader gets it in their language. The reason stays as the operator wrote it.
"""

import logging
from collections.abc import Awaitable, Sequence
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.formatting import Day
from fanfaron.i18n import Msg, Param
from fanfaron.models import Musician, User
from fanfaron.services.email import Mail, localize_texts, render_html, send_mail
from fanfaron.services.notifications import recipient_locale
from fanfaron.services.roster import board_clauses
from fanfaron.services.sms import send_sms

logger = logging.getLogger(__name__)


class Measure(StrEnum):
    """What the team did."""

    SUSPENSION = "suspension"
    AVATAR = "avatar"
    LOGO = "logo"
    CONTENT_REMOVED = "content_removed"
    CONTENT_CHANGED = "content_changed"


class Ground(StrEnum):
    """What the measure rests on."""

    TERMS = "terms"
    LAW = "law"


class Origin(StrEnum):
    """What led the team to look."""

    REPORT = "report"
    OWN_CHECK = "own_check"


CONTENT_MEASURES = (Measure.CONTENT_REMOVED, Measure.CONTENT_CHANGED)


@dataclass(frozen=True)
class Decision:
    """A measure and its reasons, as the notice tells them."""

    measure: Measure
    day: date
    reason: str
    ground: Ground
    origin: Origin
    law: str = ""
    """The law broken, with the ground `LAW`."""
    notifier: str = ""
    """Who reported, when the person needs it to contest, such as a rights
    holder."""
    band: str | None = None
    """The band of the logo or of the content."""
    content: str = ""
    """The content removed or changed, in the operator's words."""
    to_board: bool = False
    """Sent to the band's board: for a logo, or for a content when nobody
    knows who added it."""


class Channel(StrEnum):
    """How a notice reached a person, or would have."""

    EMAIL = "email"
    SMS = "sms"
    NONE = "none"


@dataclass(frozen=True)
class Delivery:
    """The notice sent to one person, and whether it left."""

    name: str
    channel: Channel
    contact: str
    locale: str
    sent: bool
    text: str
    """The notice as text, for the operator to send by hand when it failed."""


TERMS_ANCHOR = "moderation"
"""The id of the terms' section on moderation."""

_SUBJECT = {
    Measure.SUSPENSION: Msg("Your Fanfaron account is suspended"),
    Measure.AVATAR: Msg("We removed the photo of your Fanfaron account"),
    Measure.LOGO: Msg("We removed the logo of {band}"),
    Measure.CONTENT_REMOVED: Msg("We removed a content from Fanfaron"),
    Measure.CONTENT_CHANGED: Msg("We changed a content on Fanfaron"),
}
_INTRO = {
    Measure.SUSPENSION: Msg(
        "On {date}, the Fanfaron team suspended your account. You can no longer "
        "sign in, and your devices no longer get notifications. You stay a "
        "member of your bands, and what you wrote stays."
    ),
    Measure.AVATAR: Msg(
        "On {date}, the Fanfaron team removed the photo of your account."
    ),
    Measure.LOGO: Msg("On {date}, the Fanfaron team removed the logo of {band}."),
    Measure.CONTENT_REMOVED: Msg("On {date}, the Fanfaron team removed this content:"),
    Measure.CONTENT_CHANGED: Msg("On {date}, the Fanfaron team changed this content:"),
}
_INTRO_IN_BAND = {
    Measure.CONTENT_REMOVED: Msg(
        "On {date}, the Fanfaron team removed this content from {band}:"
    ),
    Measure.CONTENT_CHANGED: Msg(
        "On {date}, the Fanfaron team changed this content in {band}:"
    ),
}
_MEASURE = {
    Measure.SUSPENSION: Msg("Account suspended"),
    Measure.AVATAR: Msg("Photo removed"),
    Measure.LOGO: Msg("Logo removed"),
    Measure.CONTENT_REMOVED: Msg("Content removed"),
    Measure.CONTENT_CHANGED: Msg("Content changed"),
}
_UNTIL_FURTHER_NOTICE = Msg("Until further notice")
_FINAL = Msg("Final")
_REPORT = Msg("A report")
_REPORT_FROM = Msg("A report from {notifier}")
_OWN_CHECK = Msg("Our own check")
_BREAKS_TERMS = Msg("This breaks the terms of use.")
_BREAKS_LAW = Msg("This is against the law: {law}.")
_TEXT = {
    "greeting": Msg("Hello,"),
    "measure": Msg("Measure"),
    "duration": Msg("Duration"),
    "origin": Msg("Origin"),
    "decided": Msg("Decided by"),
    "person": Msg("A person, with no automated tool"),
    "why": Msg("Why"),
    "terms_link": Msg("Read the terms of use"),
    "disagree": Msg("If you disagree"),
    "reply": Msg(
        "Reply to this e-mail and tell us why. A person will read your answer "
        "and review the decision."
    ),
    "redress": Msg(
        "You can also complain to Arcom, the French regulator of online "
        "services, or take the matter to court."
    ),
    "footer": Msg(
        "You get this email because the Fanfaron team took a decision about "
        "your account on"
    ),
}
_BOARD_LINE = Msg(
    "We write to you as a board member of {band}: we do not know who added it."
)
# The same text as the billing notices, already translated.
_BOARD_FOOTER = Msg("You get this email because you sit on the board of {band} on")
_FACT_LINE = Msg("{label}: {value}")
_TERMS_LINE = Msg("The terms of use: {url}")

# TRANSLATORS: a part of a text message, in the GSM 7-bit alphabet where
# possible.
_SMS_TERMS = Msg("against the terms of use")
# TRANSLATORS: a part of a text message, in the GSM 7-bit alphabet where
# possible.
_SMS_LAW = Msg("against the law: {law}")
# TRANSLATORS: a text message, in the GSM 7-bit alphabet where possible.
# {ground} is "against the terms of use" or "against the law: …".
_SMS = {
    Measure.SUSPENSION: Msg(
        "Fanfaron: your account is suspended since {date}. Why: {reason} "
        "({ground}). A person decided. To contest, write to {contact}. Your "
        "rights: {url}"
    ),
    Measure.AVATAR: Msg(
        "Fanfaron: we removed the photo of your account on {date}. Why: "
        "{reason} ({ground}). A person decided. To contest, write to "
        "{contact}. Your rights: {url}"
    ),
    Measure.LOGO: Msg(
        "Fanfaron: we removed the logo of {band} on {date}. Why: {reason} "
        "({ground}). A person decided. To contest, write to {contact}. Your "
        "rights: {url}"
    ),
    Measure.CONTENT_REMOVED: Msg(
        "Fanfaron: we removed this content on {date}: {content}. Why: {reason} "
        "({ground}). A person decided. To contest, write to {contact}. Your "
        "rights: {url}"
    ),
    Measure.CONTENT_CHANGED: Msg(
        "Fanfaron: we changed this content on {date}: {content}. Why: {reason} "
        "({ground}). A person decided. To contest, write to {contact}. Your "
        "rights: {url}"
    ),
}


def terms_url() -> str:
    """The terms' section on moderation."""
    return f"{settings.app_url}/terms#{TERMS_ANCHOR}"


def _values(decision: Decision) -> dict[str, Param]:
    """The values the texts of a notice put in."""
    return {
        "date": Day(decision.day, weekday=False, year=True),
        "band": decision.band or "",
        "notifier": decision.notifier,
        "law": decision.law,
    }


def _intro(decision: Decision) -> Msg:
    """The first paragraph, which says what was done."""
    if decision.band and decision.measure in _INTRO_IN_BAND:
        return _INTRO_IN_BAND[decision.measure]

    return _INTRO[decision.measure]


def _origin(decision: Decision) -> Msg:
    """What led the team to look, in a few words."""
    if decision.origin is Origin.OWN_CHECK:
        return _OWN_CHECK

    return _REPORT_FROM if decision.notifier else _REPORT


def moderation_mail(decision: Decision, locale: str) -> Mail:
    """The e-mail of a notice, in the reader's language. Answers go to the
    team."""
    values = _values(decision)
    subject = _SUBJECT[decision.measure].render(locale, **values)
    text = localize_texts(_TEXT, locale)
    text["title"] = subject
    if decision.to_board:
        text["footer"] = _BOARD_FOOTER.render(locale, **values)

    duration = (
        _UNTIL_FURTHER_NOTICE if decision.measure is Measure.SUSPENSION else _FINAL
    )
    facts = [
        (text["measure"], _MEASURE[decision.measure].render(locale)),
        (text["duration"], duration.render(locale)),
        (text["origin"], _origin(decision).render(locale, **values)),
        (text["decided"], text["person"]),
    ]
    intro = _intro(decision).render(locale, **values)
    board_line = (
        _BOARD_LINE.render(locale, **values)
        if decision.to_board and decision.measure in CONTENT_MEASURES
        else None
    )
    ground = (
        _BREAKS_LAW.render(locale, **values)
        if decision.ground is Ground.LAW
        else _BREAKS_TERMS.render(locale)
    )
    url = terms_url()
    lines = [text["greeting"], subject, intro]
    if decision.content:
        lines.append(decision.content)

    if board_line:
        lines.append(board_line)

    lines += [
        "\n".join(
            _FACT_LINE.render(locale, label=label, value=value)
            for label, value in facts
        ),
        _FACT_LINE.render(locale, label=text["why"], value=decision.reason),
        ground,
        _TERMS_LINE.render(locale, url=url),
        text["disagree"],
        text["reply"],
        text["redress"],
    ]
    html = render_html(
        "moderation_notice.html",
        locale=locale,
        subject=subject,
        preheader=intro,
        text=text,
        intro=intro,
        content=decision.content,
        board_line=board_line,
        facts=facts,
        reason=decision.reason,
        ground=ground,
        url=url,
    )
    return Mail(
        subject, "\n\n".join(lines) + "\n", html, reply_to=settings.contact_email
    )


def moderation_sms(decision: Decision, locale: str) -> str:
    """The text message of a notice, in the reader's language."""
    values = _values(decision)
    ground = (
        _SMS_LAW.render(locale, **values)
        if decision.ground is Ground.LAW
        else _SMS_TERMS.render(locale)
    )
    return _SMS[decision.measure].render(
        locale,
        **values,
        reason=decision.reason,
        ground=ground,
        content=decision.content,
        contact=settings.contact_email,
        url=terms_url(),
    )


async def board_members(session: AsyncSession, fanfare_id: UUID) -> list[User]:
    """The accounts on the band's board now."""
    result = await session.execute(
        select(User)
        .join(Musician, col(Musician.user_id) == User.id)
        .where(Musician.fanfare_id == fanfare_id, *board_clauses())
        .order_by(User.name)
    )
    return list(result.scalars())


async def _sent(sending: Awaitable[bool], user: User) -> bool:
    """Whether the notice left. An error counts as a failure, so the operator
    still sees the text to send by hand."""
    try:
        return await sending
    except Exception:
        logger.exception("Could not send the moderation notice to %s", user.id)
        return False


async def send_notice(
    decision: Decision, recipients: Sequence[User], redis: Redis
) -> list[Delivery]:
    """Send the notice to each person: by e-mail, else by SMS. Says, for each,
    whether it left."""
    deliveries = []
    for user in recipients:
        locale = recipient_locale(user)
        if user.email:
            mail = moderation_mail(decision, locale)
            sent = await _sent(send_mail(user.email, mail), user)
            delivery = Delivery(
                user.name, Channel.EMAIL, user.email, locale, sent, mail.text
            )
        elif user.phone:
            message = moderation_sms(decision, locale)
            sent = await _sent(send_sms(user.phone, message, redis), user)
            delivery = Delivery(
                user.name, Channel.SMS, user.phone, locale, sent, message
            )
        else:
            text = moderation_mail(decision, locale).text
            delivery = Delivery(user.name, Channel.NONE, "", locale, False, text)

        deliveries.append(delivery)

    return deliveries
