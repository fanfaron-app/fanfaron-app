"""The amount a band chose to pay for each period, more than the price to
support the app. Read by the billing and by its e-mails."""

from datetime import date
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.models import SubscriptionAmount


async def choice_on(
    session: AsyncSession, subscription_id: UUID, day: date
) -> SubscriptionAmount | None:
    """The choice a period that starts on `day` pays: the latest one made among
    those in effect by then."""
    result = await session.execute(
        select(SubscriptionAmount)
        .where(
            SubscriptionAmount.subscription_id == subscription_id,
            col(SubscriptionAmount.effective_on) <= day,
        )
        .order_by(
            col(SubscriptionAmount.set_at).desc(), col(SubscriptionAmount.id).desc()
        )
        .limit(1)
    )
    return result.scalars().first()


async def latest_choice(
    session: AsyncSession, subscription_id: UUID
) -> SubscriptionAmount | None:
    """The last choice made, in effect or still to come."""
    result = await session.execute(
        select(SubscriptionAmount)
        .where(SubscriptionAmount.subscription_id == subscription_id)
        .order_by(
            col(SubscriptionAmount.set_at).desc(), col(SubscriptionAmount.id).desc()
        )
        .limit(1)
    )
    return result.scalars().first()


def amount_of(price_cents: int, choice: SubscriptionAmount | None) -> int:
    """What a period pays: the amount chosen, and at least the price."""
    if choice is None or choice.total_cents is None:
        return price_cents

    return max(price_cents, choice.total_cents)
