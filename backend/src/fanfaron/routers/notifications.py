from fastapi import APIRouter, HTTPException, status
from pydantic import Field, model_validator
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.models import (
    NotificationPreference,
    NotificationPreferenceRead,
    PushSubscription,
    PushTransport,
)
from fanfaron.routers.dependencies import (
    BandMusician,
    CurrentUser,
    DbSession,
    RequestModel,
    allowed_when_read_only,
)
from fanfaron.schemas import DocModel
from fanfaron.services.notifications import validate_web_push_token

# ---------------------------------------------------------------------------
# Push subscription router (/api/push)
# ---------------------------------------------------------------------------

push_router = APIRouter(prefix="/api/push", tags=["push"])


class PushSubscriptionStateResponse(DocModel):
    """What became of a push registration."""

    status: str
    """`subscribed` or `unsubscribed`."""


class VapidKeyResponse(DocModel):
    """The public key a browser needs to register for web push."""

    vapid_public_key: str


class SubscribeRequest(RequestModel):
    transport: PushTransport
    """Push transport type (FCM or WEB_PUSH)."""

    token: str = Field(min_length=1)
    """Device token (FCM) or JSON-serialized Web Push subscription."""

    @model_validator(mode="after")
    def check_web_push_endpoint(self) -> "SubscribeRequest":
        """Refuse an endpoint the server has no business posting to.

        An FCM token is opaque and never becomes a URL, so only the Web Push
        shape needs looking at — and it has to be looked at here, because what
        is accepted now is what a background task will fetch later.
        """
        if self.transport == PushTransport.WEB_PUSH:
            validate_web_push_token(self.token)
        return self


@push_router.post("/subscribe", summary="Register push subscription")
async def subscribe(
    body: SubscribeRequest,
    user: CurrentUser,
    session: DbSession,
) -> PushSubscriptionStateResponse:
    """Register or update a push notification subscription (upsert by token)."""
    result = await session.execute(
        select(PushSubscription).where(PushSubscription.token == body.token)
    )
    existing = result.scalar_one_or_none()

    if existing:
        # A token identifies a device, not a person: the same phone or browser
        # profile hands out the same one to whoever logs in next. So the last
        # login wins, deliberately. Refusing to hand the row over would leave
        # the previous owner's notifications being pushed to a device somebody
        # else is now holding — the leak this looks like it would prevent.
        existing.user_id = user.id
        existing.transport = body.transport
        session.add(existing)
    else:
        sub = PushSubscription(
            user_id=user.id,
            transport=body.transport,
            token=body.token,
        )
        session.add(sub)

    await session.commit()
    return PushSubscriptionStateResponse(status="subscribed")


class UnsubscribeRequest(RequestModel):
    token: str = Field(min_length=1)
    """Device token to unregister."""


@push_router.delete("/subscribe", summary="Unregister push subscription")
async def unsubscribe(
    body: UnsubscribeRequest,
    user: CurrentUser,
    session: DbSession,
) -> PushSubscriptionStateResponse:
    """Remove a push notification subscription."""
    result = await session.execute(
        select(PushSubscription).where(
            PushSubscription.token == body.token,
            PushSubscription.user_id == user.id,
        )
    )
    existing = result.scalar_one_or_none()

    if existing:
        await session.delete(existing)
        await session.commit()

    return PushSubscriptionStateResponse(status="unsubscribed")


@push_router.get("/vapid-key", summary="Get VAPID public key")
async def get_vapid_key(_user: CurrentUser) -> VapidKeyResponse:
    """Return the VAPID public key for Web Push subscription."""
    if not settings.vapid_public_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="VAPID key not configured",
        )
    return VapidKeyResponse(vapid_public_key=settings.vapid_public_key)


# ---------------------------------------------------------------------------
# Notification preferences router (/api/fanfare/{slug})
# ---------------------------------------------------------------------------

notification_prefs_router = APIRouter(
    prefix="/api/fanfare/{slug}", tags=["notifications"]
)


class NotificationPreferenceUpdateRequest(RequestModel):
    events: bool | None = None
    """Receive event notifications."""

    announcements: bool | None = None
    """Receive announcement notifications."""

    expenses: bool | None = None
    """Receive expense notifications."""

    management: bool | None = None
    """Receive management notifications."""


@notification_prefs_router.get(
    "/notification-preferences",
    summary="Get notification preferences",
)
async def get_notification_preferences(
    musician: BandMusician,
    session: DbSession,
) -> NotificationPreferenceRead:
    """Get notification preferences for the current musician in this fanfare."""
    result = await session.execute(
        select(NotificationPreference).where(
            NotificationPreference.musician_id == musician.id
        )
    )
    pref = result.scalar_one_or_none()

    if pref:
        return NotificationPreferenceRead(
            events=pref.events,
            announcements=pref.announcements,
            expenses=pref.expenses,
            management=pref.management,
        )

    return NotificationPreferenceRead()


@notification_prefs_router.patch(
    "/notification-preferences",
    summary="Update notification preferences",
)
@allowed_when_read_only
async def update_notification_preferences(
    body: NotificationPreferenceUpdateRequest,
    musician: BandMusician,
    session: DbSession,
) -> NotificationPreferenceRead:
    """Update notification preferences (creates row on first update)."""
    result = await session.execute(
        select(NotificationPreference).where(
            NotificationPreference.musician_id == musician.id
        )
    )
    pref = result.scalar_one_or_none()

    update_data = body.model_dump(exclude_unset=True)

    if pref:
        for field, value in update_data.items():
            setattr(pref, field, value)
        session.add(pref)
    else:
        pref = NotificationPreference(
            musician_id=musician.id,
            **update_data,
        )
        session.add(pref)

    await session.commit()
    await session.refresh(pref)

    return NotificationPreferenceRead(
        events=pref.events,
        announcements=pref.announcements,
        expenses=pref.expenses,
        management=pref.management,
    )
