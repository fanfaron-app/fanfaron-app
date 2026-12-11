#!/usr/bin/env python
"""Seed the E2E test database with predictable data."""

import asyncio
from datetime import UTC, date, datetime

from fanfaron.database import async_session
from fanfaron.models import (
    BandCover,
    CoverSource,
    Fanfare,
    Instrument,
    InstrumentKind,
    Musician,
    MusicianRole,
    Price,
    Rhythm,
    User,
    generate_slug,
)

FANFARE_NAME = "Test Fanfare"
FANFARE_B_NAME = "Band B"

INSTRUMENTS = [
    InstrumentKind.TRUMPET,
    InstrumentKind.TROMBONE,
    InstrumentKind.TUBA,
    InstrumentKind.DRUMS,
]


async def seed_e2e() -> None:
    """Seed the E2E database."""
    from fanfaron.database import engine, rebuild_schema

    async with engine.begin() as conn:
        await conn.run_sync(rebuild_schema)

    async with async_session() as session:
        # The prices billing.feature subscribes at.
        session.add_all(
            [
                Price(
                    rhythm=Rhythm.MONTHLY,
                    amount_cents=1000,
                    effective_on=date(2020, 1, 1),
                ),
                Price(
                    rhythm=Rhythm.YEARLY,
                    amount_cents=10000,
                    effective_on=date(2020, 1, 1),
                ),
            ]
        )
        fanfare = Fanfare(
            name=FANFARE_NAME,
            slug=generate_slug(FANFARE_NAME),
        )
        session.add(fanfare)
        await session.commit()
        await session.refresh(fanfare)

        print(f"Created fanfare: {fanfare.name}")
        print(f"  Slug: {fanfare.slug}")

        # Create instruments
        instruments: dict[str, Instrument] = {}
        for position, kind in enumerate(INSTRUMENTS):
            instrument = Instrument(
                kind=kind.value, fanfare_id=fanfare.id, position=position
            )
            session.add(instrument)
            await session.commit()
            await session.refresh(instrument)
            instruments[kind.value] = instrument

        # Create an existing user with membership
        existing_user = User(
            name="Existing User",
            email="existing@example.com",
            phone="+33612345678",
        )
        session.add(existing_user)
        await session.commit()
        await session.refresh(existing_user)

        musician = Musician(
            user_id=existing_user.id,
            fanfare_id=fanfare.id,
            primary_instrument_id=instruments[InstrumentKind.TRUMPET.value].id,
            role=MusicianRole.BOARD,
            is_pending=False,
        )
        session.add(musician)
        await session.commit()

        print(f"Created existing user: {existing_user.email}")

        # Create Band B (for conflict-detection tests)
        fanfare_b = Fanfare(
            name=FANFARE_B_NAME,
            slug=generate_slug(FANFARE_B_NAME),
        )
        session.add(fanfare_b)
        await session.commit()
        await session.refresh(fanfare_b)

        print(f"Created fanfare: {fanfare_b.name}")
        print(f"  Slug: {fanfare_b.slug}")

        instruments_b: dict[str, Instrument] = {}
        for position, kind in enumerate(INSTRUMENTS):
            inst = Instrument(
                kind=kind.value, fanfare_id=fanfare_b.id, position=position
            )
            session.add(inst)
            await session.commit()
            await session.refresh(inst)
            instruments_b[kind.value] = inst

        musician_b = Musician(
            user_id=existing_user.id,
            fanfare_id=fanfare_b.id,
            primary_instrument_id=instruments_b[InstrumentKind.TRUMPET.value].id,
            role=MusicianRole.MEMBER,
            is_pending=False,
        )
        session.add(musician_b)
        await session.commit()

        print(f"Added existing user to {fanfare_b.name}")

        # The suite runs with billing launched. Both bands have cover with no
        # end, so they behave as before: a scenario about a band without cover
        # takes it back.
        for band in (fanfare, fanfare_b):
            session.add(
                BandCover(
                    fanfare_id=band.id,
                    source=CoverSource.GIFT,
                    starts_at=datetime(2020, 1, 1, tzinfo=UTC),
                )
            )
        await session.commit()

    from fanfaron.database import engine

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(seed_e2e())
