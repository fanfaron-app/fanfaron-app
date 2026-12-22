"""Inviting someone into a band by email or phone, or a member onto its board.

Shared by the board's invite form, which invites members or board members, and
by the backoffice, which invites a new band's board.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import status
from redis.asyncio import Redis
from sqlalchemy import exists, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.orm.attributes import set_committed_value
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.database import affected_rows
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.formatting import Day
from fanfaron.i18n import DEFAULT_LOCALE, Msg
from fanfaron.models import (
    Fanfare,
    Invitation,
    InvitationKind,
    InvitationOutcome,
    Musician,
    MusicianRole,
    User,
)
from fanfaron.schemas import DocModel
from fanfaron.services.email import Mail, localize_texts, render_html, send_email
from fanfaron.services.notifications import recipient_timezone
from fanfaron.services.rate_limit import (
    check_invite_quota,
    classify_sms_number,
    raise_if_phone_unusable,
    record_invite,
)
from fanfaron.services.sms import send_sms
from fanfaron.services.visibility import inviter_name

Channel = Literal["email", "sms"]

EXPIRED_SHOWN = timedelta(days=30)
"""How long the board still sees an invitation once it expired."""

_MAIL_SUBJECT = Msg("Invitation to join {band}")
_BOARD_MAIL_SUBJECT = Msg("Invitation to join the board of {band}")
_INTRO = Msg("You've been invited to join {band} on Fanfaron.")
_BOARD_INTRO = Msg("You've been invited to join the board of {band} on Fanfaron.")
_MAIL_TEXT = {
    "greeting": Msg("Hello,"),
    "validity": Msg("The invitation is valid until {day}."),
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
# TRANSLATORS: a text message. Use only letters of the GSM 7-bit alphabet
# (no á, í, ó, ú, ã, õ, ê, ç…): a single other letter halves its length and
# doubles its cost.
_BOARD_SMS = Msg("You've been invited to join the board of {band} on Fanfaron. {url}")


@dataclass(frozen=True)
class SentInvitation:
    """What an invite made, and how its invitee was told about it."""

    invitation: Invitation | None
    """The invitation waiting for an answer. None when the account this call
    created joined the band at once."""
    member: Musician | None
    """The membership of an account that joined at once, else None."""
    sent_by: Channel | None
    """None when the invitation was made without notifying anyone."""


class BoardInvitationResponse(DocModel):
    """An invitation onto the board that a member has not answered yet."""

    id: UUID
    """The invitation, to withdraw it."""
    invited_at: datetime
    invited_by_name: str | None
    """Who sent it. Null when the account is gone or nameless."""
    expires_at: datetime
    """When it lapses."""


def board_invitation_response(
    invitation: Invitation | None,
) -> BoardInvitationResponse | None:
    """How the API shows an invitation onto the board, with its sender loaded.
    None for no invitation."""
    if invitation is None:
        return None

    return BoardInvitationResponse(
        id=invitation.id,
        invited_at=invitation.created_at,
        invited_by_name=inviter_name(invitation.invited_by),
        expires_at=invitation.expires_at,
    )


def lapse_moment(start: datetime, role: MusicianRole, zone: ZoneInfo) -> datetime:
    """When an invitation to this role made at `start` lapses: at the end of
    its last day in `zone`, so that "valid until" that day holds all day."""
    last_day = (start + lifetime(role)).astimezone(zone).date()
    end = datetime.combine(last_day, time.max, tzinfo=zone)
    return end.astimezone(UTC)


def invitation_zone(inviter: User | None) -> ZoneInfo:
    """The time zone an invitation's days are counted in: the inviter's, the
    invitee's being unknown, or the default one."""
    if inviter is None:
        return ZoneInfo(settings.default_user_timezone)

    return recipient_timezone(inviter)


def lifetime(role: MusicianRole) -> timedelta:
    """How long an invitation to this role waits for an answer."""
    days = (
        settings.board_invitation_ttl_days
        if role == MusicianRole.BOARD
        else settings.invitation_ttl_days
    )
    return timedelta(days=days)


def invitation_mail(
    fanfare_name: str, locale: str, *, board: bool, valid_until: date
) -> Mail:
    """The mail that invites someone into a band, or onto its board, in the
    given language."""
    subject = (_BOARD_MAIL_SUBJECT if board else _MAIL_SUBJECT).render(
        locale, band=fanfare_name
    )
    text = localize_texts(
        {**_MAIL_TEXT, "intro": _BOARD_INTRO if board else _INTRO},
        locale,
        band=fanfare_name,
        day=Day(valid_until, weekday=False, year=True),
    )
    url = settings.app_url
    body = (
        f"{text['greeting']}\n\n{text['intro']} {text['validity']}\n\n"
        f"{text['action']} {url}\n"
    )
    html = render_html(
        "invitation.html",
        locale=locale,
        subject=subject,
        preheader=text["preview"],
        text=text,
        url=url,
    )
    return Mail(subject, body, html)


async def _send_invitation_mail(
    to: str, fanfare_name: str, locale: str, *, board: bool, valid_until: date
) -> bool:
    """Mail an invitation to an address."""
    mail = invitation_mail(fanfare_name, locale, board=board, valid_until=valid_until)
    return await send_email(to, mail.subject, mail.text, mail.html)


async def send_invitation(
    identifier: str,
    target_user: User | None,
    fanfare_name: str,
    redis: Redis,
    locale: str = DEFAULT_LOCALE,
    *,
    board: bool,
    valid_until: date,
) -> Channel | None:
    """Notify an invitee on the identifier they were invited with.

    Returns the channel the invitation went out on, or None if none worked.

    The channel follows the identifier rather than preferring the phone: doing
    the opposite sent an SMS to anyone who happened to have a number on file,
    even for a mail invitation and even where `sms_enabled` is off. An SMS the
    channel guard refuses falls back to the account's address, so a band in a
    blocked region can still invite rather than being told to try again.

    The text is in the inviter's language: the invitee's is not known yet. The
    mail says until when the invitation holds. The SMS stays short.
    """
    if "@" in identifier:
        sent = await _send_invitation_mail(
            identifier, fanfare_name, locale, board=board, valid_until=valid_until
        )
        return "email" if sent else None

    sms = _BOARD_SMS if board else _SMS
    message = sms.render(locale, band=fanfare_name, url=settings.app_url)
    if await send_sms(identifier, message, redis):
        return "sms"

    fallback = target_user.email if target_user else None
    if fallback and await _send_invitation_mail(
        fallback, fanfare_name, locale, board=board, valid_until=valid_until
    ):
        return "email"

    return None


async def invite(
    session: AsyncSession,
    redis: Redis,
    fanfare: Fanfare,
    identifier: str,
    role: MusicianRole = MusicianRole.MEMBER,
    *,
    invited_by: User | None = None,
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
    ignored: the invitee names themselves. A board seat always waits for an
    answer, so it cannot go with `notify` off.

    The invitation lapses after a while, sooner for a board seat. One that
    lapsed and still waits for the hourly sweep is closed here, so the person
    can be invited again at once.

    A former member gets an invitation that points at their old membership: it
    keeps their past, and their departure, until they accept.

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

    if role == MusicianRole.BOARD and not notify:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.BOARD_NEEDS_CONSENT,
            detail="A board seat needs the person's consent: notify them",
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

    former = None
    if target_user:
        existing = (
            await session.execute(
                select(Musician).where(
                    Musician.user_id == target_user.id,
                    Musician.fanfare_id == fanfare.id,
                )
            )
        ).scalar_one_or_none()
        # Someone already invited gets the same answer as a member: the
        # invitation is there, and sending it again is what the quotas are for.
        waiting = await pending_invitation(session, fanfare.id, target_user.id)
        if (existing and existing.left_at is None) or waiting:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.ALREADY_MEMBER,
                detail="Already a musician of this fanfare",
            )

        former = existing

    # Sign-in sends a code by SMS, so an account with only a phone that cannot
    # get one could never be entered. An account with an address can still
    # sign in by mail, and gets the invitation there.
    if not is_email and not (target_user and target_user.email):
        raise_if_phone_unusable(classify_sms_number(identifier))

    zone = invitation_zone(invited_by)
    expires_at = lapse_moment(datetime.now(UTC), role, zone)
    valid_until = expires_at.astimezone(zone).date()
    sent_by: Channel | None = None
    if notify:
        # Notified before anything is written, so a refused channel leaves no
        # invitation nobody was told about — the same reasoning that has
        # send_email report failure instead of pretending a mail went out.
        sent_by = await send_invitation(
            identifier,
            target_user,
            fanfare.name,
            redis,
            locale,
            board=role == MusicianRole.BOARD,
            valid_until=valid_until,
        )
        if sent_by is None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.UNREACHABLE_CONTACT,
                detail="Could not reach that address or phone number",
            )

    if quota_band or quota_invitee:
        await record_invite(redis, quota_band, quota_invitee)

    if target_user is None:
        target_user = User(
            name="" if notify else name,
            email=identifier if is_email else None,
            phone=identifier if not is_email else None,
        )
        session.add(target_user)
        await session.commit()
        await session.refresh(target_user)
        if not notify:
            member = Musician(user_id=target_user.id, fanfare_id=fanfare.id, role=role)
            session.add(member)
            await session.commit()
            return SentInvitation(invitation=None, member=member, sent_by=None)

    else:
        # A lapsed invitation the sweep has not closed yet would block the new
        # one. Closed only now, after the network call above, so its row is not
        # locked while the provider answers.
        await expire_invitations(session, fanfare_id=fanfare.id, user_id=target_user.id)

    invitation = Invitation(
        fanfare_id=fanfare.id,
        user_id=target_user.id,
        musician_id=former.id if former else None,
        identifier=identifier,
        role=role,
        invited_by_id=invited_by.id if invited_by else None,
        expires_at=expires_at,
    )
    session.add(invitation)
    try:
        await session.commit()
    except IntegrityError:
        # Another request invited them in between: the band takes one waiting
        # invitation per account.
        await session.rollback()
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.ALREADY_MEMBER,
            detail="Already a musician of this fanfare",
        ) from None

    return SentInvitation(invitation=invitation, member=None, sent_by=sent_by)


async def pending_invitation(
    session: AsyncSession, fanfare_id: UUID, user_id: UUID
) -> Invitation | None:
    """The invitation into this band still waiting for this account's answer.
    None once it lapsed, even before the sweep closes it."""
    result = await session.execute(
        select(Invitation).where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.user_id == user_id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
        )
    )
    return result.scalar_one_or_none()


async def change_offered_role(
    session: AsyncSession, invitation: Invitation, role: MusicianRole, by: User
) -> None:
    """Offer another role in a pending invitation, on behalf of `by`. Not
    committed.

    A board seat waits for an answer for less time: an invitation that becomes
    one keeps its date, unless the board's delay ends sooner. A 400 when the
    invitation was answered, or lapsed, in between.
    """
    now = datetime.now(UTC)
    values: dict[str, Any] = {"role": role, "updated_at": now}
    if role == MusicianRole.BOARD:
        values["expires_at"] = min(
            invitation.expires_at, lapse_moment(now, role, invitation_zone(by))
        )

    result = await session.execute(
        update(Invitation)
        .where(
            col(Invitation.id) == invitation.id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > now,
        )
        .values(**values)
    )
    if affected_rows(result) == 0:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.NOT_PENDING_INVITATION,
            detail="Not a pending invitation",
        )

    for field, value in values.items():
        set_committed_value(invitation, field, value)


async def band_has_board(session: AsyncSession, fanfare_id: UUID) -> bool:
    """Whether someone sits on the band's board."""
    result = await session.execute(
        select(Musician.id)
        .where(
            Musician.fanfare_id == fanfare_id,
            Musician.role == MusicianRole.BOARD,
            col(Musician.left_at).is_(None),
        )
        .limit(1)
    )
    return result.scalar_one_or_none() is not None


async def invite_to_board(
    session: AsyncSession, musician: Musician, by: User
) -> tuple[Invitation, bool]:
    """Invite a member onto the band's board, on behalf of `by`. Not committed.

    The member stays where they are until they accept. An invitation already
    waiting is the one returned, with False: asking twice changes nothing.
    """
    await expire_invitations(
        session, fanfare_id=musician.fanfare_id, user_id=musician.user_id
    )
    waiting = await pending_invitation(session, musician.fanfare_id, musician.user_id)
    if waiting is not None:
        return waiting, False

    invitation = Invitation(
        kind=InvitationKind.BOARD,
        fanfare_id=musician.fanfare_id,
        user_id=musician.user_id,
        musician_id=musician.id,
        role=MusicianRole.BOARD,
        invited_by_id=by.id,
        expires_at=lapse_moment(
            datetime.now(UTC), MusicianRole.BOARD, invitation_zone(by)
        ),
    )
    try:
        async with session.begin_nested():
            session.add(invitation)
    except IntegrityError:
        # Another request invited them in between: theirs stands.
        waiting = await pending_invitation(
            session, musician.fanfare_id, musician.user_id
        )
        assert waiting is not None  # the conflict was a pending invitation
        return waiting, False

    return invitation, True


async def withdraw_board_invitation(session: AsyncSession, musician: Musician) -> None:
    """Withdraw the invitation onto the board a member still has, if any. Not
    committed. For a member who leaves, or steps off the line-up. Like any
    withdrawn invitation, it loses the identifier it may have kept from the
    invitation into the band."""
    now = datetime.now(UTC)
    await session.execute(
        update(Invitation)
        .where(
            col(Invitation.fanfare_id) == musician.fanfare_id,
            col(Invitation.user_id) == musician.user_id,
            col(Invitation.kind) == InvitationKind.BOARD,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > now,
        )
        .values(
            resolved_at=now,
            outcome=InvitationOutcome.WITHDRAWN,
            identifier=None,
            updated_at=now,
        )
    )


async def expire_invitations(
    session: AsyncSession,
    *,
    fanfare_id: UUID | None = None,
    user_id: UUID | None = None,
) -> None:
    """Close the invitations past their date, all of them or one person's in
    one band. Not committed. They keep their identifier: the board still sees
    them for a while, under it."""
    now = datetime.now(UTC)
    stmt = (
        update(Invitation)
        .where(
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) <= now,
        )
        .values(
            resolved_at=Invitation.expires_at,
            outcome=InvitationOutcome.EXPIRED,
            updated_at=now,
        )
    )
    if fanfare_id is not None:
        stmt = stmt.where(col(Invitation.fanfare_id) == fanfare_id)

    if user_id is not None:
        stmt = stmt.where(col(Invitation.user_id) == user_id)

    await session.execute(stmt)


async def forget_expired_identifiers(session: AsyncSession) -> None:
    """Clear the identifier of the invitations the board no longer sees. Not
    committed."""
    cutoff = datetime.now(UTC) - EXPIRED_SHOWN
    await session.execute(
        update(Invitation)
        .where(
            col(Invitation.outcome) == InvitationOutcome.EXPIRED,
            col(Invitation.identifier).is_not(None),
            col(Invitation.expires_at) <= cutoff,
        )
        .values(identifier=None, updated_at=datetime.now(UTC))
    )


async def join_band(
    session: AsyncSession,
    invitation: Invitation,
    instrument_id: UUID | None = None,
    role: MusicianRole | None = None,
) -> Musician:
    """Turn an invitation into a membership with the role it offers, or the
    role given. Flushed, not committed: the caller records the arrival in the
    same commit.

    A former member gets their old membership back, with their past. A member
    invited onto the board takes their seat. The instrument, when given,
    replaces the one they had. A 404 when another request answered the
    invitation first.
    """
    await _answer(session, invitation, InvitationOutcome.ACCEPTED)
    musician = await _membership(session, invitation)
    musician.left_at = None
    musician.role = role or invitation.role
    if instrument_id is not None:
        musician.primary_instrument_id = instrument_id

    session.add(musician)
    await session.flush()
    return musician


async def join_as_member(
    session: AsyncSession, invitation: Invitation, instrument_id: UUID | None
) -> Musician:
    """Bring someone invited onto the board into the band as a member, and keep
    the board waiting for their answer. Flushed, not committed.

    For an app that joins through the band's link without asking about the
    board: the invitation becomes one onto the board, with the same date. A
    404 when another request answered the invitation first.
    """
    musician = await _membership(session, invitation)
    musician.left_at = None
    musician.role = MusicianRole.MEMBER
    if instrument_id is not None:
        musician.primary_instrument_id = instrument_id

    session.add(musician)
    await session.flush()
    now = datetime.now(UTC)
    values: dict[str, Any] = {
        "kind": InvitationKind.BOARD,
        "musician_id": musician.id,
        "updated_at": now,
    }
    result = await session.execute(
        update(Invitation)
        .where(
            col(Invitation.id) == invitation.id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > now,
        )
        .values(**values)
    )
    if affected_rows(result) == 0:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No pending invitation found",
        )

    for field, value in values.items():
        set_committed_value(invitation, field, value)

    return musician


async def _membership(session: AsyncSession, invitation: Invitation) -> Musician:
    """The membership an invitation leads to: the one it points at, else the
    account's old one in the band, else a new one, not added yet."""
    musician = None
    if invitation.musician_id is not None:
        musician = await session.get(Musician, invitation.musician_id)

    if musician is None:
        # One membership per account and band: an old one the invitation does
        # not point at, such as one two merged accounts left, comes back too.
        musician = (
            await session.execute(
                select(Musician).where(
                    Musician.user_id == invitation.user_id,
                    Musician.fanfare_id == invitation.fanfare_id,
                )
            )
        ).scalar_one_or_none()

    if musician is None:
        musician = Musician(
            user_id=invitation.user_id, fanfare_id=invitation.fanfare_id
        )

    return musician


async def answer_invitation(
    session: AsyncSession, invitation: Invitation, outcome: InvitationOutcome
) -> None:
    """Decline or withdraw an invitation. Not committed. A 404 when another
    request answered it first."""
    await _answer(session, invitation, outcome)


def close_invitation(invitation: Invitation, outcome: InvitationOutcome) -> None:
    """Close an invitation that was declined or withdrawn, within a larger
    change of the account. The identifier goes: nothing joined, so nothing
    needs to know who it reached."""
    invitation.resolved_at = datetime.now(UTC)
    invitation.outcome = outcome
    invitation.identifier = None


async def _answer(
    session: AsyncSession, invitation: Invitation, outcome: InvitationOutcome
) -> None:
    """Record the answer to an invitation, unless another request did first.

    The update only applies to an invitation still waiting, so of two requests
    at once, one wins and the other gets a 404. So does an invitation past its
    date that the sweep has not closed yet. A declined or withdrawn invitation
    loses its identifier.
    """
    now = datetime.now(UTC)
    values: dict[str, Any] = {"resolved_at": now, "outcome": outcome, "updated_at": now}
    if outcome != InvitationOutcome.ACCEPTED:
        values["identifier"] = None

    result = await session.execute(
        update(Invitation)
        .where(
            col(Invitation.id) == invitation.id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > now,
        )
        .values(**values)
    )
    if affected_rows(result) == 0:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No pending invitation found",
        )

    for field, value in values.items():
        set_committed_value(invitation, field, value)


async def pending_band_invitations(
    session: AsyncSession, fanfare_id: UUID
) -> list[Invitation]:
    """The band's invitations into it waiting for an answer, the oldest first.
    The members invited onto the board are already on the roster."""
    result = await session.execute(
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BAND,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
        )
        .options(selectinload(Invitation.invited_by))
        .order_by(col(Invitation.created_at))
    )
    return list(result.scalars().all())


async def pending_board_invitations(
    session: AsyncSession, fanfare_id: UUID, musician_id: UUID | None = None
) -> dict[UUID, Invitation]:
    """The invitations onto the board waiting for an answer, by member. Only
    the given member's, when one is given."""
    stmt = (
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BOARD,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
        )
        .options(selectinload(Invitation.invited_by))
    )
    if musician_id is not None:
        stmt = stmt.where(Invitation.musician_id == musician_id)

    result = await session.execute(stmt)
    return {
        i.musician_id: i for i in result.scalars().all() if i.musician_id is not None
    }


async def lapsed_band_invitations(
    session: AsyncSession, fanfare_id: UUID
) -> list[Invitation]:
    """The band's invitations that lapsed lately, the oldest first. One whose
    person, or identifier, was invited again since, or whose person is in the
    band now, is left out."""
    now = datetime.now(UTC)
    later = aliased(Invitation)
    result = await session.execute(
        select(Invitation)
        .where(
            Invitation.fanfare_id == fanfare_id,
            Invitation.kind == InvitationKind.BAND,
            or_(
                col(Invitation.outcome) == InvitationOutcome.EXPIRED,
                col(Invitation.resolved_at).is_(None),
            ),
            col(Invitation.expires_at) <= now,
            col(Invitation.expires_at) > now - EXPIRED_SHOWN,
            col(Invitation.identifier).is_not(None),
            ~exists().where(
                col(later.fanfare_id) == col(Invitation.fanfare_id),
                or_(
                    col(later.user_id) == col(Invitation.user_id),
                    col(later.identifier) == col(Invitation.identifier),
                ),
                col(later.created_at) > col(Invitation.created_at),
            ),
            ~exists().where(
                col(Musician.fanfare_id) == col(Invitation.fanfare_id),
                col(Musician.user_id) == col(Invitation.user_id),
                col(Musician.left_at).is_(None),
            ),
        )
        .options(selectinload(Invitation.invited_by))
        .order_by(col(Invitation.created_at))
    )
    return list(result.scalars().all())
