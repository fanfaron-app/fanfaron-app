#!/usr/bin/env python
"""Seed the demo band of the store screenshots, in one language.

It wipes the database first: point DATABASE_URL at a database of its own, as
`just seed-demo` does. The band is the one `fanfaron.services.demo` builds for
an account, turned into an ordinary band: the screenshots show no demo banner,
and every musician has an address, a phone number and a picture.

The demo account is the first musician, a trumpet player on the board, with
the address demo@example.com.
"""

import argparse
import asyncio
import json
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.database import async_session, engine, rebuild_schema
from fanfaron.demo.content import TEXTS, Texts
from fanfaron.models import (
    Diet,
    Event,
    EventType,
    Fanfare,
    GarmentCut,
    GarmentSize,
    Instrument,
    InstrumentKind,
    MusicianRole,
    User,
    generate_slug,
)
from fanfaron.services import thumbnails
from fanfaron.services.bands import add_band
from fanfaron.services.demo import (
    FICTION_PHONES,
    HUGO,
    OLD_TUNES,
    ROSA,
    add_event,
    build_demo,
    draw_avatar,
    join,
)
from fanfaron.services.storage import private_files, public_files

SOURCES = Path(__file__).parent / "demo"
ZONE = ZoneInfo("Europe/Paris")
DEMO_EMAIL = "demo@example.com"
K = InstrumentKind


async def add_rival(
    session: AsyncSession,
    texts: Texts,
    users: list[User],
    locale: str,
    street_party: Event,
) -> str:
    """A second band whose concert clashes with the street party. Returns the
    concert's id."""
    other = await add_band(
        session,
        Fanfare(name=texts.other_band, slug=generate_slug(texts.other_band)),
        [K.TRUMPET, K.TROMBONE, K.SOUSAPHONE, K.DRUMS],
        locale,
    )
    rows = await session.execute(
        select(Instrument).where(col(Instrument.fanfare_id) == other.id)
    )
    instruments = {InstrumentKind(i.kind): i for i in rows.scalars()}
    harbour = (SOURCES / "harbour.png").read_bytes()
    other.logo = public_files.save(harbour, "logo-demo-harbour.png")
    for index, kind in ((0, K.TRUMPET), (HUGO, K.TRUMPET), (ROSA, K.SOUSAPHONE)):
        join(session, other, users[index], instruments[kind], MusicianRole.MEMBER)
    start = street_party.start_date + timedelta(hours=2)
    concert = add_event(
        session,
        other,
        texts.concert,
        EventType.CONTRACT,
        start,
        start + timedelta(hours=3),
        location=texts.concert_place,
    )
    await session.flush()
    return str(concert.id)


async def seed(locale: str, conflict: bool) -> dict[str, str]:
    """Fill an empty database with the demo band in one language.

    Returns what the screenshots open: the band's slug and the ids of the
    street party, of the first tune and of the setlist of old tunes.
    """
    texts = TEXTS[locale]
    # The same faces at every run, and in every language.
    random.seed("demo")
    async with async_session() as session:
        owner = User(
            name=texts.musicians[0],
            email=DEMO_EMAIL,
            phone=f"{FICTION_PHONES}0000",
            avatar=draw_avatar("owner"),
            garment_cut=GarmentCut.UNISEX,
            garment_size=GarmentSize.M,
            diet=Diet.OMNIVORE,
            locale=locale,
            timezone=str(ZONE),
        )
        session.add(owner)
        await session.flush()
        demo = await build_demo(session, owner, datetime.now(UTC))

        # An ordinary band, whose musicians all show their details.
        demo.fanfare.demo_owner_id = None
        demo.fanfare.demo_opened_at = None
        demo.fanfare.tagline = texts.tagline
        # The phones are cleared first: a new number may still be held by
        # another musician, and the numbers are unique.
        for user in demo.users[1:]:
            user.phone = None
        await session.flush()
        for index, user in enumerate(demo.users[1:], start=1):
            user.demo_fanfare_id = None
            user.email = f"musician{index}@example.com"
            user.phone = f"{FICTION_PHONES}{index:04d}"
            user.avatar = user.avatar or draw_avatar(f"extra-{index}")

        shown = {
            "slug": demo.fanfare.slug,
            "street_party": str(demo.street_party.id),
            "piece": str(demo.pieces[OLD_TUNES[0]].id),
            "setlist": str(demo.setlists[0].id),
            "announcement": str(demo.announcements[0].id),
            "musician": str(demo.musicians[HUGO].id),
        }
        if conflict:
            shown["concert"] = await add_rival(
                session, texts, demo.users, locale, demo.street_party
            )
        await session.commit()

    for name in demo.files.private:
        # Same content, same name, same thumbnail: drawing it again would only
        # cost time.
        try:
            private_files.size(thumbnails.thumbnail_name(name))
        except FileNotFoundError:
            thumbnails.generate(name)
    return shown


async def main() -> None:
    """Rebuild the database and seed the demo band."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--locale", choices=sorted(TEXTS), default="fr")
    parser.add_argument(
        "--no-conflict",
        action="store_true",
        help="leave out the second band, whose concert clashes with the street party",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        help="write what the screenshots open to this JSON file",
    )
    args = parser.parse_args()
    if not os.environ.get("DATABASE_URL"):
        sys.exit("Set DATABASE_URL: this wipes the database. `just seed-demo` does it.")

    async with engine.begin() as connection:
        await connection.run_sync(rebuild_schema)
    shown = await seed(args.locale, conflict=not args.no_conflict)
    await engine.dispose()
    if args.manifest:
        args.manifest.write_text(json.dumps(shown))
    print(f"Demo band seeded in {args.locale}; sign in as {DEMO_EMAIL}.")


if __name__ == "__main__":
    asyncio.run(main())
