"""Self-service export of a user's personal data (GDPR articles 15 and 20).

The mirror of :mod:`fanfaron.services.account`: whatever closing an account
erases or detaches from the user is what this hands back. Deliberately narrow
on two points. Files stay out — they remain downloadable from the application
and only their names are listed — and so does every other member's personal
data, so an export can never become a way around the per-band contact
visibility rules. Values are raw rather than localized: a portability export is
meant for a machine to read back, not for display.
"""

from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.hidden_events import WITH_DELETED_EVENTS
from fanfaron.models import (
    Activity,
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    BandExport,
    ClientVersion,
    Event,
    EventGroupOrganizer,
    EventOrganizer,
    Expense,
    Fanfare,
    Invitation,
    InvitationLink,
    Mandate,
    Musician,
    Payment,
    Piece,
    PieceArranger,
    PushSubscription,
    Subscription,
    SubscriptionAmount,
    TermsAcceptance,
    User,
)
from fanfaron.services.storage import avatar_url

# 2: the invitations received moved out of the memberships, into their own list.
EXPORT_VERSION = 2

# Stated in the file itself: since the export ships as bare JSON, this is the
# only place the reader learns what was left out and why.
EXPORT_NOTES = [
    "This file holds the personal data Fanfaron stores about you.",
    "Files are not included. Avatars, attachments and sheet music stay"
    " downloadable from the application; this export lists their names.",
    "Personal data about other members is not included, even where the"
    " application shows it to you.",
    "Push and invitation tokens are listed by date only: their values are live"
    " credentials and have no place in a downloaded file.",
    "Billing lists what you did for a band: terms you accepted, mandates you"
    " signed, payments you made. The rest of the band's billing records stays"
    " with the band.",
]


def _iso(value: date | datetime | None) -> str | None:
    """Serialize a date or a datetime, tolerating a missing value."""
    return value.isoformat() if value else None


def _event(event: Event) -> dict[str, Any]:
    """Identify an event without saying anything about who else was there."""
    return {
        "name": event.name,
        "type": event.event_type,
        "start_date": _iso(event.start_date),
        "end_date": _iso(event.end_date),
        "all_day": event.all_day,
        "location": event.location,
    }


def _attendance(attendance: Attendance) -> dict[str, Any]:
    """One answer the user gave to an event."""
    alternate = attendance.alternate_instrument
    return {
        "event": _event(attendance.event),
        "answer": attendance.status.value,
        "comment": attendance.comment,
        "alternate_instrument": alternate.kind if alternate else None,
        "answered_at": _iso(attendance.created_at),
        "updated_at": _iso(attendance.updated_at),
    }


def _expense(expense: Expense) -> dict[str, Any]:
    """One expense claim the user filed."""
    return {
        "event": _event(expense.event) if expense.event else None,
        "spent_on": _iso(expense.spent_on),
        "category": expense.category.name if expense.category else None,
        "amount_cents": expense.amount,
        "comment": expense.comment,
        "status": expense.status.value,
        "reimbursed_amount_cents": expense.reimbursed_amount,
        "board_note": expense.board_note,
        "decided_at": _iso(expense.decided_at),
        "receipts": [item.original_name for item in expense.attachments],
        "created_at": _iso(expense.created_at),
        "updated_at": _iso(expense.updated_at),
    }


def _announcement(announcement: Announcement) -> dict[str, Any]:
    """One announcement the user wrote."""
    return {
        "title": announcement.title,
        "content": announcement.content,
        "attachments": [item.original_name for item in announcement.attachments],
        "created_at": _iso(announcement.created_at),
        "updated_at": _iso(announcement.updated_at),
    }


def _membership(musician: Musician) -> dict[str, Any]:
    """The user's standing in one band."""
    instrument = musician.primary_instrument
    return {
        "role": musician.role.value,
        "primary_instrument": instrument.kind if instrument else None,
        "joined_at": _iso(musician.created_at),
        "left_at": _iso(musician.left_at),
        "shares_email": musician.share_email,
        "shares_phone": musician.share_phone,
    }


def _invitation(invitation: Invitation) -> dict[str, Any]:
    """One invitation the user received, and its answer."""
    return {
        "band": {"name": invitation.fanfare.name, "slug": invitation.fanfare.slug},
        "kind": invitation.kind.value,
        "role": invitation.role.value,
        "sent_to": invitation.identifier,
        "invited_at": _iso(invitation.created_at),
        "expires_at": _iso(invitation.expires_at),
        "answered_at": _iso(invitation.resolved_at),
        "outcome": invitation.outcome.value if invitation.outcome else None,
    }


def _notification_preferences(musician: Musician) -> dict[str, bool] | None:
    """Stored notification choices, or None when the user never changed them."""
    preference = musician.notification_preference
    if preference is None:
        return None

    return {
        "events": preference.events,
        "announcements": preference.announcements,
        "expenses": preference.expenses,
        "management": preference.management,
        "pieces": preference.pieces,
    }


def _band_name(row: TermsAcceptance | Mandate) -> str | None:
    """The name of the band a billing row is for, or None once it is deleted."""
    return row.fanfare.name if row.fanfare else None


def _terms_acceptance(acceptance: TermsAcceptance) -> dict[str, Any]:
    """Sales terms the user accepted for a band."""
    return {
        "band": _band_name(acceptance),
        "terms_version": acceptance.terms_version,
        "immediate_start": acceptance.immediate_start,
        "ip": acceptance.ip,
        "accepted_at": _iso(acceptance.created_at),
    }


def _mandate(mandate: Mandate) -> dict[str, Any]:
    """A card or direct debit mandate the user signed for a band. The account
    holder may be someone else, so their name stays out."""
    return {
        "band": _band_name(mandate),
        "method": mandate.method.value,
        "status": mandate.status.value,
        "reference": mandate.reference,
        "iban_last4": mandate.iban_last4,
        "card_last4": mandate.card_last4,
        "card_expires_on": _iso(mandate.card_expires_on),
        "mandate_text_version": mandate.mandate_text_version,
        "ip": mandate.ip,
        "signed_at": _iso(mandate.signed_at),
        "revoked_at": _iso(mandate.revoked_at),
    }


def _payment(payment: Payment) -> dict[str, Any]:
    """A payment the user made for a band."""
    return {
        "band": payment.band_name,
        "kind": payment.kind.value,
        "method": payment.method.value,
        "amount_cents": payment.amount_cents,
        "support_cents": payment.support_cents,
        "period_start": _iso(payment.period_start),
        "period_end": _iso(payment.period_end),
        "status": payment.status.value,
        "failure_reason": payment.failure_reason,
        "created_at": _iso(payment.created_at),
        "paid_at": _iso(payment.paid_at),
        "failed_at": _iso(payment.failed_at),
        "refunded_at": _iso(payment.refunded_at),
        "charged_back_at": _iso(payment.charged_back_at),
    }


def _subscription(subscription: Subscription) -> dict[str, Any]:
    """A subscription the user pays for a band."""
    return {
        "band": subscription.band_name,
        "rhythm": subscription.rhythm.value,
        "amount_cents": subscription.amount_cents,
        "status": subscription.status.value,
        "next_due_on": _iso(subscription.next_due_on),
        "started_at": _iso(subscription.created_at),
        "cancelled_at": _iso(subscription.cancelled_at),
        "ended_at": _iso(subscription.ended_at),
    }


def _subscription_amount(amount: SubscriptionAmount) -> dict[str, Any]:
    """An amount the user set for a subscription. None means the price."""
    return {
        "band": amount.subscription.band_name if amount.subscription else None,
        "total_cents": amount.total_cents,
        "effective_on": _iso(amount.effective_on),
        "set_at": _iso(amount.set_at),
    }


async def _billing(session: AsyncSession, user: User) -> dict[str, Any]:
    """The billing records of what the user did for a band."""

    async def _all(statement: Any) -> list[Any]:
        """Run a query and return its rows."""
        return list((await session.execute(statement)).scalars().all())

    acceptances = await _all(
        select(TermsAcceptance)
        .where(col(TermsAcceptance.user_id) == user.id)
        .options(selectinload(TermsAcceptance.fanfare))
        .order_by(col(TermsAcceptance.created_at))
    )
    mandates = await _all(
        select(Mandate)
        .where(col(Mandate.signed_by_user_id) == user.id)
        .options(selectinload(Mandate.fanfare))
        .order_by(col(Mandate.signed_at))
    )
    payments = await _all(
        select(Payment)
        .where(col(Payment.initiated_by_user_id) == user.id)
        .order_by(col(Payment.created_at))
    )
    subscriptions = await _all(
        select(Subscription)
        .where(col(Subscription.payer_user_id) == user.id)
        .order_by(col(Subscription.created_at))
    )
    amounts = await _all(
        select(SubscriptionAmount)
        .where(col(SubscriptionAmount.set_by_user_id) == user.id)
        .options(selectinload(SubscriptionAmount.subscription))
        .order_by(col(SubscriptionAmount.set_at))
    )
    band_exports = (
        await session.execute(
            select(BandExport, Fanfare.name)
            .join(Fanfare, col(Fanfare.id) == col(BandExport.fanfare_id))
            .where(col(BandExport.requested_by_user_id) == user.id)
            .order_by(col(BandExport.created_at))
        )
    ).all()
    return {
        "terms_accepted": [_terms_acceptance(item) for item in acceptances],
        "mandates_signed": [_mandate(item) for item in mandates],
        "payments_made": [_payment(item) for item in payments],
        "subscriptions_paid": [_subscription(item) for item in subscriptions],
        "subscription_amounts_set": [_subscription_amount(item) for item in amounts],
        "band_exports_requested": [
            {
                "band": band,
                "status": item.status.value,
                "requested_at": _iso(item.created_at),
            }
            for item, band in band_exports
        ],
    }


async def build_export(session: AsyncSession, user: User) -> dict[str, Any]:
    """Assemble every personal datum held about a user, ready to serialize."""
    memberships = (
        (
            await session.execute(
                select(Musician)
                .where(col(Musician.user_id) == user.id)
                .options(
                    selectinload(Musician.fanfare),
                    selectinload(Musician.primary_instrument),
                    selectinload(Musician.notification_preference),
                )
                .order_by(col(Musician.created_at))
            )
        )
        .scalars()
        .all()
    )
    musician_ids = [musician.id for musician in memberships]

    async def _by_musician(statement: Any, key: str) -> dict[UUID, list[Any]]:
        """Run a membership-scoped query and bucket its rows per membership."""
        rows = (await session.execute(statement)).scalars().all()
        grouped: dict[UUID, list[Any]] = defaultdict(list)
        for row in rows:
            grouped[getattr(row, key)].append(row)

        return grouped

    attendances = await _by_musician(
        select(Attendance)
        .where(col(Attendance.musician_id).in_(musician_ids))
        .options(
            selectinload(Attendance.event),
            selectinload(Attendance.alternate_instrument),
        )
        .order_by(col(Attendance.created_at))
        .execution_options(**WITH_DELETED_EVENTS),
        "musician_id",
    )
    organized = await _by_musician(
        select(EventOrganizer)
        # Joined to leave out the drafts: the board did not announce them yet.
        .join(Event, col(EventOrganizer.event_id) == col(Event.id))
        .where(col(EventOrganizer.musician_id).in_(musician_ids))
        .options(selectinload(EventOrganizer.event))
        .order_by(col(EventOrganizer.created_at))
        .execution_options(**WITH_DELETED_EVENTS),
        "musician_id",
    )
    organized_groups = await _by_musician(
        select(EventGroupOrganizer)
        .where(
            col(EventGroupOrganizer.musician_id).in_(musician_ids),
            # Not a group with only drafts, for the same reason.
            exists(
                select(Event.id).where(
                    col(Event.group_id) == col(EventGroupOrganizer.group_id)
                )
            ),
        )
        .options(selectinload(EventGroupOrganizer.group))
        .order_by(col(EventGroupOrganizer.created_at))
        .execution_options(**WITH_DELETED_EVENTS),
        "musician_id",
    )
    expenses = await _by_musician(
        select(Expense)
        .where(col(Expense.musician_id).in_(musician_ids))
        .options(
            selectinload(Expense.event),
            selectinload(Expense.attachments),
            selectinload(Expense.category),
        )
        .order_by(col(Expense.created_at))
        .execution_options(**WITH_DELETED_EVENTS),
        "musician_id",
    )
    announcements = await _by_musician(
        select(Announcement)
        .where(col(Announcement.author_id).in_(musician_ids))
        .options(selectinload(Announcement.attachments))
        .order_by(col(Announcement.created_at)),
        "author_id",
    )
    read_receipts = await _by_musician(
        select(AnnouncementReadReceipt)
        .where(col(AnnouncementReadReceipt.musician_id).in_(musician_ids))
        .options(selectinload(AnnouncementReadReceipt.announcement))
        .order_by(col(AnnouncementReadReceipt.read_at)),
        "musician_id",
    )
    # Joined only to keep the chronological order; the piece itself is loaded
    # separately, since a credit with no piece behind it would be a lie.
    arranged = await _by_musician(
        select(PieceArranger)
        .join(Piece, col(PieceArranger.piece_id) == col(Piece.id))
        .where(col(PieceArranger.musician_id).in_(musician_ids))
        .options(selectinload(PieceArranger.piece))
        .order_by(col(Piece.created_at)),
        "musician_id",
    )

    # Activities and invitation links hang off the user, not the membership,
    # so they are bucketed per band instead.
    activities: dict[UUID, list[Activity]] = defaultdict(list)
    activity_rows = (
        (
            await session.execute(
                select(Activity)
                .where(col(Activity.actor_id) == user.id)
                .order_by(col(Activity.created_at))
            )
        )
        .scalars()
        .all()
    )
    for activity in activity_rows:
        activities[activity.fanfare_id].append(activity)

    invitations: dict[UUID, list[InvitationLink]] = defaultdict(list)
    invitation_rows = (
        (
            await session.execute(
                select(InvitationLink)
                .where(col(InvitationLink.created_by) == user.id)
                .order_by(col(InvitationLink.created_at))
            )
        )
        .scalars()
        .all()
    )
    for invitation in invitation_rows:
        invitations[invitation.fanfare_id].append(invitation)

    received = (
        (
            await session.execute(
                select(Invitation)
                .where(col(Invitation.user_id) == user.id)
                .options(selectinload(Invitation.fanfare))
                .order_by(col(Invitation.created_at))
            )
        )
        .scalars()
        .all()
    )

    devices = (
        (
            await session.execute(
                select(PushSubscription)
                .where(col(PushSubscription.user_id) == user.id)
                .order_by(col(PushSubscription.created_at))
            )
        )
        .scalars()
        .all()
    )

    app_versions = (
        (
            await session.execute(
                select(ClientVersion)
                .where(col(ClientVersion.user_id) == user.id)
                .order_by(col(ClientVersion.platform))
            )
        )
        .scalars()
        .all()
    )

    return {
        "export_version": EXPORT_VERSION,
        "application": "Fanfaron",
        "generated_at": datetime.now(UTC).isoformat(),
        "notes": EXPORT_NOTES,
        "account": {
            "name": user.name,
            "email": user.email,
            "phone": user.phone,
            "avatar": avatar_url(user.avatar),
            "created_at": _iso(user.created_at),
            "garment_cut": user.garment_cut.value if user.garment_cut else None,
            "garment_size": user.garment_size.value if user.garment_size else None,
            "diet": user.diet.value if user.diet else None,
            "locale": user.locale,
            "devices": [
                {
                    "transport": device.transport.value,
                    "registered_at": _iso(device.created_at),
                }
                for device in devices
            ],
            "app_versions": [
                {
                    "platform": app.platform,
                    "build": app.build,
                    "native_build": app.native_build,
                    "first_seen_at": _iso(app.created_at),
                    "last_seen_at": _iso(app.updated_at),
                }
                for app in app_versions
            ],
        },
        "bands": [
            {
                "band": {
                    "name": musician.fanfare.name,
                    "slug": musician.fanfare.slug,
                },
                "membership": _membership(musician),
                "notification_preferences": _notification_preferences(musician),
                "attendances": [_attendance(item) for item in attendances[musician.id]],
                "organized_events": [
                    _event(item.event) for item in organized[musician.id]
                ],
                "organized_groups": [
                    {"name": item.group.name} for item in organized_groups[musician.id]
                ],
                "expenses": [_expense(item) for item in expenses[musician.id]],
                "announcements": [
                    _announcement(item) for item in announcements[musician.id]
                ],
                "announcements_read": [
                    {
                        "title": item.announcement.title,
                        "read_at": _iso(item.read_at),
                    }
                    for item in read_receipts[musician.id]
                ],
                "sheet_music_arranged": [
                    {
                        "title": item.piece.title,
                        "composer": item.piece.composer,
                        "added_at": _iso(item.piece.created_at),
                    }
                    for item in arranged[musician.id]
                ],
                "invitations_created": [
                    {
                        "created_at": _iso(item.created_at),
                        "expires_at": _iso(item.expires_at),
                    }
                    for item in invitations[musician.fanfare_id]
                ],
                "activity": [
                    {"type": item.type.value, "created_at": _iso(item.created_at)}
                    for item in activities[musician.fanfare_id]
                ],
            }
            for musician in memberships
        ],
        "invitations_received": [_invitation(item) for item in received],
        "billing": await _billing(session, user),
    }
