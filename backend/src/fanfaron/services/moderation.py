"""Suspending an account, and removing the picture an account or a band shows."""

from dataclasses import dataclass
from datetime import UTC, datetime

from redis.asyncio import Redis
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.models import (
    Fanfare,
    PushSubscription,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.services.account import sole_board_bands
from fanfaron.services.logos import delete_logo_files
from fanfaron.services.session import delete_user_sessions
from fanfaron.services.storage import public_files


@dataclass(frozen=True)
class SuspensionImpact:
    """The bands a suspension leaves without someone to act for them."""

    sole_board: list[str]
    """The bands where the account is the only board member."""
    paid_for: list[str]
    """The bands whose subscription the account pays."""


async def suspension_impact(session: AsyncSession, user: User) -> SuspensionImpact:
    """The bands that need the account to be managed or paid for."""
    paid = await session.execute(
        select(Subscription.band_name).where(
            col(Subscription.payer_user_id) == user.id,
            col(Subscription.status) != SubscriptionStatus.ENDED,
        )
    )
    return SuspensionImpact(
        sole_board=await sole_board_bands(session, user.id),
        paid_for=list(paid.scalars()),
    )


async def suspend_account(
    session: AsyncSession, redis: Redis, user: User, reason: str
) -> None:
    """Sign the account out everywhere and keep it from signing in again.

    Its devices stop getting notifications. Its bands keep it as a member.
    """
    user.suspended_at = datetime.now(UTC)
    user.suspension_reason = reason
    session.add(user)
    await session.execute(
        delete(PushSubscription).where(col(PushSubscription.user_id) == user.id)
    )
    await session.commit()
    await delete_user_sessions(redis, user.id)


async def lift_suspension(session: AsyncSession, user: User) -> None:
    """Let the account sign in again."""
    user.suspended_at = None
    user.suspension_reason = None
    session.add(user)
    await session.commit()


async def remove_avatar(session: AsyncSession, user: User) -> None:
    """Remove the account's photo, then its file once that is committed."""
    previous = user.avatar
    user.avatar = None
    session.add(user)
    await session.commit()
    if previous:
        await public_files.delete(previous)


async def remove_logo(session: AsyncSession, fanfare: Fanfare) -> None:
    """Remove the band's logo, then its files once that is committed."""
    previous = fanfare.logo
    fanfare.logo = None
    fanfare.updated_at = datetime.now(UTC)
    session.add(fanfare)
    await session.commit()
    await delete_logo_files(previous)
