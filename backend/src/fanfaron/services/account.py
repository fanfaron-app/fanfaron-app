"""Permanent account closure: anonymize the user, keeping authored content."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import delete, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.models import (
    ClientVersion,
    Fanfare,
    Invitation,
    InvitationLink,
    InvitationOutcome,
    Musician,
    MusicianRole,
    OTPCode,
    PushSubscription,
    User,
)
from fanfaron.services import billing_notices
from fanfaron.services.billing import end_for_payer_deletion
from fanfaron.services.deletion import BandFiles, delete_band_rows
from fanfaron.services.demo import demo_of
from fanfaron.services.departure import drop_upcoming_answers, recheck_line_ups
from fanfaron.services.invitations import close_invitation
from fanfaron.services.roster import board_clauses
from fanfaron.services.session import delete_user_sessions
from fanfaron.services.storage import public_files
from fanfaron.services.visibility import ANONYMIZED_NAME


def _active_board_filter(fanfare_id: UUID) -> tuple[Any, ...]:
    """Filter matching the active board members of a fanfare (mirrors leave)."""
    return (
        col(Musician.fanfare_id) == fanfare_id,
        *board_clauses(),
    )


async def sole_board_bands(session: AsyncSession, user_id: UUID) -> list[str]:
    """Names of bands where the user is the only active board member."""
    result = await session.execute(
        select(Fanfare)
        .join(Musician, col(Musician.fanfare_id) == col(Fanfare.id))
        .where(
            col(Musician.user_id) == user_id,
            *board_clauses(),
            # A demo band goes with the account that owns it.
            col(Fanfare.demo_owner_id).is_(None),
        )
    )

    blockers: list[str] = []
    for fanfare in result.scalars().all():
        count = await session.execute(
            select(func.count())
            .select_from(Musician)
            .where(*_active_board_filter(fanfare.id))
        )
        if count.scalar_one() <= 1:
            blockers.append(fanfare.name)
    return blockers


async def close_account(session: AsyncSession, redis: Redis, user: User) -> None:
    """Anonymize the user and sever memberships, and delete their demo band.
    Caller checks blockers first."""
    now = datetime.now(UTC)

    demo = await demo_of(session, user.id)
    demo_files = await delete_band_rows(session, demo) if demo else BandFiles()

    # Sever memberships but keep the rows: expenses, announcements, organizers
    # and attendances reference the musician, so deleting it would orphan them.
    musicians = (
        (
            await session.execute(
                select(Musician).where(col(Musician.user_id) == user.id)
            )
        )
        .scalars()
        .all()
    )
    for musician in musicians:
        musician.role = MusicianRole.MEMBER
        if musician.left_at is None:
            musician.left_at = now
        musician.updated_at = now
        session.add(musician)
    dropped = await drop_upcoming_answers(session, (m.id for m in musicians), now)

    # The invitations still waiting are declined. None of them keeps the
    # address or number it was sent to.
    invitations = (
        (
            await session.execute(
                select(Invitation).where(col(Invitation.user_id) == user.id)
            )
        )
        .scalars()
        .all()
    )
    for invitation in invitations:
        if invitation.is_pending:
            close_invitation(invitation, InvitationOutcome.DECLINED)
        invitation.identifier = None
        session.add(invitation)

    # Drop the user's devices, the versions of the app they ran and any
    # invitation links they issued.
    await session.execute(
        delete(PushSubscription).where(col(PushSubscription.user_id) == user.id)
    )
    await session.execute(
        delete(ClientVersion).where(col(ClientVersion.user_id) == user.id)
    )
    await session.execute(
        delete(InvitationLink).where(col(InvitationLink.created_by) == user.id)
    )

    # Purge OTP codes for the identities we are about to clear.
    identifiers = [i for i in (user.email, user.phone) if i]
    if identifiers:
        await session.execute(
            delete(OTPCode).where(col(OTPCode.identifier).in_(identifiers))
        )

    # The subscriptions this person pays end with the period paid.
    await end_for_payer_deletion(session, user, now)

    # Strip personal data, keeping the row as an anonymous tombstone.
    if user.avatar:
        public_files.delete(user.avatar)
    user.name = ANONYMIZED_NAME
    user.email = None
    user.phone = None
    user.avatar = None
    user.garment_cut = None
    user.garment_size = None
    user.diet = None
    session.add(user)

    await session.commit()
    demo_files.delete()
    recheck_line_ups(dropped)
    await delete_user_sessions(redis, user.id)
    await billing_notices.follow(session, now)
