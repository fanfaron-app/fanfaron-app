from sqlmodel import SQLModel
from sqlmodel.ext.asyncio.session import AsyncSession

from tests.factories import FanfareFactory

# Rows the application updates after insertion, so their table carries
# `updated_at`. Kept here rather than derived from the code because no static
# reading can resolve which model a mutated variable holds — the three forms in
# use are `x.field =`, `setattr(x, field, value)` and `by_id[key].field =`.
MUTATED = {
    "billing_notice",
    "announcement",
    "announcement_attachment",
    "attendance",
    "attendance_notice",
    "band_cover",
    "band_export",
    "billing_profile",
    "client_version",
    "daily_usage",
    "event",
    "event_attachment",
    "event_group",
    "event_group_attachment",
    "event_group_organizer",
    "event_organizer",
    "event_setlist",
    "expense",
    "expense_category",
    "fanfare",
    "instrument",
    "invitation",
    "mandate",
    "musician",
    "notificationpreference",
    "part",
    "pending_notification",
    "invoice",
    "payment",
    "piece",
    "price",
    "pupitre",
    "pushsubscription",
    "setlist",
    "setlist_item",
    "subscription",
    "user",
}

# Rows only ever inserted and deleted. `activity` is an append-only log,
# `announcement_read_receipt` and `part_instrument` record that a pair exists,
# `piece_arranger` and the two attachment tables are rebuilt wholesale rather
# than edited, an invitation link or a one-time code is spent, not changed, and
# accepted sales terms and an amount chosen are a record of what was agreed.
INSERT_ONLY = {
    "activity",
    "announcement_read_receipt",
    "cover_reminder",
    "expense_attachment",
    "invitationlink",
    "otp_code",
    "part_instrument",
    "piece_arranger",
    "piece_attachment",
    "subscription_amount",
    "terms_acceptance",
}


async def test_updated_at_moves_when_a_field_changes(async_session: AsyncSession):
    """A real change bumps `updated_at` without the handler asking."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    await async_session.refresh(fanfare)
    before = fanfare.updated_at

    fanfare.name = "Something else"
    await async_session.commit()
    await async_session.refresh(fanfare)

    assert fanfare.updated_at > before


async def test_updated_at_stays_when_a_field_is_rewritten_unchanged(
    async_session: AsyncSession,
):
    """Rewriting the same value emits no UPDATE, so nothing is claimed to change."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    await async_session.refresh(fanfare)
    before = fanfare.updated_at

    fanfare.name = fanfare.name
    await async_session.commit()
    await async_session.refresh(fanfare)

    assert fanfare.updated_at == before


def test_every_table_has_decided_whether_its_rows_change():
    """No table escapes the question, so a new model has to answer it."""
    tables = set(SQLModel.metadata.tables)
    assert tables == MUTATED | INSERT_ONLY
    assert not MUTATED & INSERT_ONLY


def test_only_mutated_tables_carry_updated_at():
    """`updated_at` exists exactly where something updates the row."""
    carrying = {
        name
        for name, table in SQLModel.metadata.tables.items()
        if "updated_at" in table.c
    }
    assert carrying == MUTATED
