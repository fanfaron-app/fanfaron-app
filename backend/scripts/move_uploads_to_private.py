#!/usr/bin/env python
"""Move every band-uploaded file from the public bucket to the private one.

Sheet music, posters, running orders and their thumbnails used to be readable by
anyone holding the URL, for as long as the object existed. They are served with
a signature now, which only the private bucket checks — an object left in the
public one stays reachable without one, so moving them is what makes the change
real rather than cosmetic.

What stays public: avatars and logos. They have to render without a signature,
they are the least of what a band holds, and every page shows them.

Safe to run again at any time: a file already in the private bucket, or absent
from the public one, is skipped. Nothing is deleted from the public bucket until
its copy has been written and read back at the right size, so an interrupted run
leaves objects duplicated rather than lost.
"""

import asyncio

from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import async_session, engine
from fanfaron.models import (
    AnnouncementAttachment,
    EventAttachment,
    Part,
    PieceAttachment,
)
from fanfaron.services.storage import private_files, public_files
from fanfaron.services.thumbnails import thumbnail_name

# Expense receipts are missing on purpose: they were private all along.
SOURCES = (Part, PieceAttachment, EventAttachment, AnnouncementAttachment)


async def _stored_names(session: AsyncSession) -> list[str]:
    """Every band-uploaded filename, each followed by its thumbnail's."""
    names: list[str] = []
    for model in SOURCES:
        rows = await session.execute(select(model.filename))  # type: ignore[call-overload,attr-defined]
        for filename in rows.scalars().all():
            names.append(filename)
            names.append(thumbnail_name(filename))
    return names


def _move(name: str) -> str:
    """Move one object, reporting what happened to it.

    One object must never end the run. Seven thousand of them go through here
    and the bucket has had years to collect a surprise — an object whose stored
    checksum no longer matches its bytes is the one already met. Aborting on it
    leaves the move half done with no list of what is left, and re-running walks
    straight back into the same object; carrying on and naming it at the end
    turns it into a line to look at rather than a stuck migration.
    """
    try:
        size = public_files.sync.size(name)
    except FileNotFoundError:
        # Already moved, or a thumbnail that was never drawn.
        return "skipped"

    try:
        with public_files.sync.open(name) as handle:
            content = handle.read()
        private_files.sync.save(content, name)
        # Read the copy back before dropping the original: `save` returning is
        # not proof a bucket kept the bytes, and this is the only copy there is.
        stored = private_files.sync.size(name)
    except BotoCoreError, ClientError:
        return "failed"

    if stored != size:
        return "mismatch"
    public_files.sync.delete(name)
    return "moved"


async def main() -> None:
    """Move every object, one at a time, and report the tally."""
    async with async_session() as session:
        names = await _stored_names(session)

    tally = {"moved": 0, "skipped": 0, "mismatch": 0, "failed": 0}
    left: list[str] = []
    for done, name in enumerate(names, start=1):
        outcome = _move(name)
        tally[outcome] += 1
        if outcome in ("mismatch", "failed"):
            left.append(name)
        if done % 100 == 0:
            print(f"  {done}/{len(names)}")

    print(
        f"done: {tally['moved']} moved, {tally['skipped']} skipped, "
        f"{tally['mismatch']} mismatched, {tally['failed']} unreadable"
    )
    # Named at the end rather than as they happen: the progress lines scroll a
    # terminal for several minutes, and a list that has to be scrolled back to
    # is a list nobody acts on. These are still in the public bucket.
    for name in left:
        print(f"  left in place: {name}")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
