"""Inviting someone into a band by email or phone.

Shared by the board's invite form, which invites members, and by the
backoffice, which invites a new band's board.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from fastapi import status
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import DEFAULT_LOCALE, Msg
from fanfaron.models import Fanfare, Musician, MusicianRole, User
from fanfaron.services.email import Mail, localize_texts, render_html, send_email
from fanfaron.services.rate_limit import (
    check_invite_quota,
    classify_sms_number,
    raise_if_phone_unusable,
    record_invite,
)
from fanfaron.services.sms import send_sms

Channel = Literal["email", "sms"]

_MAIL_SUBJECT = Msg("Invitation to join {band}")
_MAIL_TEXT = {
    "greeting": Msg("Hello,"),
    "intro": Msg("You've been invited to join {band} on Fanfaron."),
    "action": Msg("Open the app to accept:"),
    "button": Msg("Open the app"),
    "preview": Msg("Open the app to accept the invitation."),
    "link": Msg("Or copy this link into your browser:"),
    "footer": Msg("You get this email because a band invited this address on"),
}

# TRANSLATORS: a text message. Use only letters of the GSM 7-bit alphabet
# (no á, í, ó, ú, ã, õ, ê, ç…): a single other letter halves its length and
# doubles its cost.
_SMS = Msg("You've been invited to join {band} on Fanfaron. {url}")


@dataclass(frozen=True)
class SentInvitation:
    """A new membership, and how its invitee was told about it."""

    musician: Musician
    sent_by: Channel | None
    """None when the invitation was made without notifying anyone."""


def invitation_mail(fanfare_name: str, locale: str) -> Mail:
    """The mail that invites someone into a band, in the given language."""
    subject = _MAIL_SUBJECT.render(locale, band=fanfare_name)
    text = localize_texts(_MAIL_TEXT, locale, band=fanfare_name)
    url = settings.app_url
    body = f"{text['greeting']}\n\n{text['intro']}\n\n{text['action']} {url}\n"
    html = render_html(
        "invitation.html",
        locale=locale,
        subject=subject,
        preheader=text["preview"],
        text=text,
        url=url,
    )
    return Mail(subject, body, html)


async def _send_invitation_mail(to: str, fanfare_name: str, locale: str) -> bool:
    """Mail an invitation to an address."""
    mail = invitation_mail(fanfare_name, locale)
    return await send_email(to, mail.subject, mail.text, mail.html)


async def send_invitation(
    identifier: str,
    target_user: User | None,
    fanfare_name: str,
    redis: Redis,
    locale: str = DEFAULT_LOCALE,
) -> Channel | None:
    """Notify an invitee on the identifier they were invited with.

    Returns the channel the invitation went out on, or None if none worked.

    The channel follows the identifier rather than preferring the phone: doing
    the opposite sent an SMS to anyone who happened to have a number on file,
    even for a mail invitation and even where `sms_enabled` is off. An SMS the
    channel guard refuses falls back to the account's address, so a band in a
    blocked region can still invite rather than being told to try again.

    The text is in the inviter's language: the invitee's is not known yet.
    """
    if "@" in identifier:
        sent = await _send_invitation_mail(identifier, fanfare_name, locale)
        return "email" if sent else None

    message = _SMS.render(locale, band=fanfare_name, url=settings.app_url)
    if await send_sms(identifier, message, redis):
        return "sms"

    fallback = target_user.email if target_user else None
    if fallback and await _send_invitation_mail(fallback, fanfare_name, locale):
        return "email"
    return None


async def invite(
    session: AsyncSession,
    redis: Redis,
    fanfare: Fanfare,
    identifier: str,
    role: MusicianRole = MusicianRole.MEMBER,
    *,
    locale: str = DEFAULT_LOCALE,
    notify: bool = True,
    name: str = "",
    unlimited: bool = False,
) -> SentInvitation:
    """Invite someone into a band with a role, creating their account if needed.

    The identifier must already be normalized. Commits. A phone number that
    cannot get the sign-in SMS (a landline, or a region SMS do not reach) is
    refused with a 400, unless the account it belongs to has an address.

    With `notify` off, nobody is told, and an account this call creates joins
    the band at once under `name`. An account that already existed still has
    to accept: otherwise a board could put anyone into its band, and read their
    shared contact details, without their consent. With `notify` on, `name` is
    ignored: the invitee names themselves.

    The band quota applies even when nobody is told. The answer differs for a
    new account and an existing one, so without a limit a board could test any
    number of identifiers. `unlimited` lifts it. The per-invitee quota only
    counts invitations that notify someone, and nothing lifts it: it protects
    the person invited, whoever invites them.
    """
    if fanfare.is_demo:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.DEMO_BAND,
            detail="A demo band takes no new members",
        )
    quota_band = None if unlimited else fanfare.id
    quota_invitee = identifier if notify else None
    if quota_band or quota_invitee:
        retry_after = await check_invite_quota(redis, quota_band, quota_invitee)
        if retry_after is not None:
            raise ApiError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code=ErrorCode.TOO_MANY_INVITATIONS,
                detail="Too many invitations",
                headers={"Retry-After": str(retry_after)},
            )

    is_email = "@" in identifier
    field = User.email if is_email else User.phone
    target_user = (
        await session.execute(select(User).where(field == identifier))
    ).scalar_one_or_none()

    existing = None
    if target_user:
        existing = (
            await session.execute(
                select(Musician).where(
                    Musician.user_id == target_user.id,
                    Musician.fanfare_id == fanfare.id,
                )
            )
        ).scalar_one_or_none()
        if existing and existing.left_at is None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.ALREADY_MEMBER,
                detail="Already a musician of this fanfare",
            )

    # Sign-in sends a code by SMS, so an account with only a phone that cannot
    # get one could never be entered. An account with an address can still
    # sign in by mail, and gets the invitation there.
    if not is_email and not (target_user and target_user.email):
        raise_if_phone_unusable(classify_sms_number(identifier))

    sent_by: Channel | None = None
    if notify:
        # Notified before anything is written, so a refused channel leaves no
        # invitation nobody was told about — the same reasoning that has
        # send_email report failure instead of pretending a mail went out.
        sent_by = await send_invitation(
            identifier, target_user, fanfare.name, redis, locale
        )
        if sent_by is None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.UNREACHABLE_CONTACT,
                detail="Could not reach that address or phone number",
            )
    if quota_band or quota_invitee:
        await record_invite(redis, quota_band, quota_invitee)

    created = target_user is None
    if target_user is None:
        target_user = User(
            name="" if notify else name,
            email=identifier if is_email else None,
            phone=identifier if not is_email else None,
        )
        session.add(target_user)
        await session.commit()
        await session.refresh(target_user)

    if existing:
        existing.left_at = None
        musician = existing
    else:
        musician = Musician(user_id=target_user.id, fanfare_id=fanfare.id)

    musician.role = role
    musician.is_pending = notify or not created
    musician.invited_identifier = identifier
    musician.invited_at = datetime.now(UTC)
    session.add(musician)
    await session.commit()
    return SentInvitation(musician, sent_by)
