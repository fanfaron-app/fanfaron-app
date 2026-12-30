from typing import Any, cast
from uuid import UUID

from redis.asyncio import Redis
from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute, Mapped
from sqlmodel import col, select

from fanfaron.models import (
    Activity,
    Announcement,
    AnnouncementReadReceipt,
    Attendance,
    BandExport,
    EventGroupOrganizer,
    EventOrganizer,
    Expense,
    Fanfare,
    Invitation,
    InvitationKind,
    InvitationLink,
    InvitationOutcome,
    Mandate,
    Musician,
    MusicianRole,
    NotificationPreference,
    Payment,
    PieceArranger,
    Subscription,
    SubscriptionAmount,
    TermsAcceptance,
    User,
)
from fanfaron.services.deletion import BandFiles, delete_band_rows
from fanfaron.services.demo import demo_of
from fanfaron.services.invitations import close_invitation, expire_invitations
from fanfaron.services.session import delete_user_sessions

ROLE_PRIORITY = {
    MusicianRole.BOARD: 2,
    MusicianRole.MEMBER: 1,
    MusicianRole.GUEST: 0,
}


def _best_role(a: MusicianRole, b: MusicianRole) -> MusicianRole:
    """Return the more privileged of two roles."""
    return a if ROLE_PRIORITY[a] >= ROLE_PRIORITY[b] else b


async def _hand_over(
    session: AsyncSession,
    owner: Mapped[Any],
    old_id: UUID,
    new_id: UUID,
    *,
    once_per: Mapped[Any] | None = None,
) -> None:
    """Give the rows of one owner to another.

    With `once_per`, the new owner keeps at most one row per value of that
    column: a row of the old owner for a value the new one already has is
    dropped.
    """
    column = cast("InstrumentedAttribute[Any]", owner)
    if once_per is not None:
        taken = select(once_per).where(column == new_id)
        await session.execute(
            delete(column.class_).where(column == old_id, once_per.in_(taken))
        )

    await session.execute(
        update(column.class_).where(column == old_id).values({column.key: new_id})
    )


async def _merge_invitations(
    session: AsyncSession, initiator_id: UUID, absorbed_id: UUID
) -> None:
    """Give the absorbed account's invitations to the account kept.

    One invitation waits per band, the kept account's first. One into a band
    the person is already a member of no longer applies, and is withdrawn, as
    is one onto a board the person sits on, or of a band they are not in. One
    that lapsed is closed first, so it cannot win over one still running.
    """
    for user_id in (initiator_id, absorbed_id):
        await expire_invitations(session, user_id=user_id)

    held = await session.execute(
        select(Musician).where(
            Musician.user_id == initiator_id,
            col(Musician.left_at).is_(None),
        )
    )
    roles = {m.fanfare_id: m.role for m in held.scalars()}
    pending = (
        (
            await session.execute(
                select(Invitation).where(
                    col(Invitation.user_id).in_([initiator_id, absorbed_id]),
                    col(Invitation.resolved_at).is_(None),
                )
            )
        )
        .scalars()
        .all()
    )
    waiting: set[UUID] = set()
    for invitation in sorted(pending, key=lambda i: i.user_id != initiator_id):
        role = roles.get(invitation.fanfare_id)
        stale = (
            role is not None
            if invitation.kind == InvitationKind.BAND
            else role in (None, MusicianRole.BOARD)
        )
        if stale or invitation.fanfare_id in waiting:
            close_invitation(invitation, InvitationOutcome.WITHDRAWN)
            session.add(invitation)
        else:
            waiting.add(invitation.fanfare_id)

    # Closed first: the band takes one waiting invitation per account.
    await session.flush()
    await _hand_over(session, col(Invitation.user_id), absorbed_id, initiator_id)


async def merge_users(
    session: AsyncSession,
    redis: Redis,
    initiator: User,
    absorbed: User,
) -> BandFiles:
    """Merge absorbed user into initiator, then delete absorbed. Returns the
    files of a band the merge deleted, for the caller to delete once the merge
    is committed."""
    # 1. User fields: initiator takes priority, fill blanks from absorbed
    if not initiator.name and absorbed.name:
        initiator.name = absorbed.name

    absorbed_avatar = absorbed.avatar
    if not initiator.avatar and absorbed_avatar:
        initiator.avatar = absorbed_avatar

    # Same rule for the garment, the diet and the language: one person across
    # both accounts, so an answer given on either is the answer. Dropping them
    # would silently unsubscribe somebody from the meal they had asked for.
    for field in ("garment_cut", "garment_size", "diet", "locale"):
        if getattr(initiator, field) is None:
            setattr(initiator, field, getattr(absorbed, field))

    # Rights granted by the operator belong to the person, whichever account
    # they were ticked on.
    initiator.can_create_bands |= absorbed.can_create_bands
    initiator.can_bulk_invite |= absorbed.can_bulk_invite

    session.add(initiator)

    # A demo band follows the person, with its second band, as long as they
    # keep only one.
    dropped = BandFiles()
    absorbed_demo = await demo_of(session, absorbed.id)
    if absorbed_demo is not None:
        if await demo_of(session, initiator.id) is None:
            await session.execute(
                update(Fanfare)
                .where(col(Fanfare.demo_owner_id) == absorbed.id)
                .values(demo_owner_id=initiator.id)
            )
        else:
            dropped = await delete_band_rows(session, absorbed_demo)

    # 2. Musicians: migrate or consolidate
    init_musicians = (
        (
            await session.execute(
                select(Musician).where(Musician.user_id == initiator.id)
            )
        )
        .scalars()
        .all()
    )
    abs_musicians = (
        (await session.execute(select(Musician).where(Musician.user_id == absorbed.id)))
        .scalars()
        .all()
    )

    init_by_fanfare: dict[UUID, Musician] = {m.fanfare_id: m for m in init_musicians}

    for abs_m in abs_musicians:
        init_m = init_by_fanfare.get(abs_m.fanfare_id)

        if init_m is None:
            # Different fanfare: just reassign
            abs_m.user_id = initiator.id
            session.add(abs_m)
        else:
            # Same fanfare: consolidate into initiator's musician
            init_m.role = _best_role(init_m.role, abs_m.role)

            # Everything the absorbed musician holds goes to the one kept. Where
            # both hold one for the same thing, the kept musician's wins. A
            # notice of a changed answer stays behind and goes with the
            # absorbed musician: the check that sends it looks for that
            # musician.
            for owner, once_per in (
                (col(Attendance.musician_id), col(Attendance.event_id)),
                (col(EventOrganizer.musician_id), col(EventOrganizer.event_id)),
                (
                    col(EventGroupOrganizer.musician_id),
                    col(EventGroupOrganizer.group_id),
                ),
                (col(PieceArranger.musician_id), col(PieceArranger.piece_id)),
                (
                    col(AnnouncementReadReceipt.musician_id),
                    col(AnnouncementReadReceipt.announcement_id),
                ),
                (col(Announcement.author_id), None),
                (col(Expense.musician_id), None),
                (col(Activity.musician_id), col(Activity.type)),
                (col(Invitation.musician_id), None),
            ):
                await _hand_over(session, owner, abs_m.id, init_m.id, once_per=once_per)

            # The kept musician's notification settings win. Without any, they
            # take the absorbed musician's, so a notification turned off there
            # stays off.
            kept_settings = await session.scalar(
                select(NotificationPreference.id).where(
                    col(NotificationPreference.musician_id) == init_m.id
                )
            )
            if kept_settings is None:
                await _hand_over(
                    session,
                    col(NotificationPreference.musician_id),
                    abs_m.id,
                    init_m.id,
                )

            session.add(init_m)

            # Flush to persist all child migrations before deleting the musician
            await session.flush()
            await session.refresh(abs_m)
            await session.delete(abs_m)

    await _merge_invitations(session, initiator.id, absorbed.id)

    # 3. What the absorbed user did, could alone read, or shared goes to the
    # account kept. Deleting them would anonymize the feed, hide a settled
    # claim from its owner and break invitation links already sent out. The
    # person who pays a subscription stays able to cancel it, and the proof of
    # what they signed keeps a name.
    for owner in (
        col(Activity.actor_id),
        col(Activity.visible_to_user_id),
        col(InvitationLink.created_by),
        col(Invitation.invited_by_id),
        col(Subscription.payer_user_id),
        col(Mandate.signed_by_user_id),
        col(TermsAcceptance.user_id),
        col(Payment.initiated_by_user_id),
        col(SubscriptionAmount.set_by_user_id),
        col(BandExport.requested_by_user_id),
    ):
        await _hand_over(session, owner, absorbed.id, initiator.id)

    # Flush musician changes so the DB no longer references the absorbed user
    await session.flush()

    # 4. Delete absorbed user's avatar file if not adopted by initiator
    if absorbed_avatar and initiator.avatar != absorbed_avatar:
        dropped.public.append(absorbed_avatar)

    # 5. Delete absorbed user — refresh first to clear stale relationship state
    await session.refresh(absorbed)
    await session.delete(absorbed)

    # 5. Invalidate absorbed user's sessions
    await delete_user_sessions(redis, absorbed.id)
    return dropped
