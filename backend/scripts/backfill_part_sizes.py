#!/usr/bin/env python
"""Fill in the stored size of parts uploaded before the column existed.

Uploads record their own size, so this exists for the rows that were already
there when they started doing so. Safe to run again at any time: a part that
already has a size is left alone, and one whose object the store cannot find is
reported and left at zero — which is what the manifest reported for it before
this column, so nothing gets worse by skipping it.
"""

import asyncio

from sqlmodel import select

from fanfaron.database import async_session, engine
from fanfaron.models import Part
from fanfaron.services.storage import private_files


async def main() -> None:
    """Give every sizeless part the size of the object it names."""
    async with async_session() as session:
        rows = await session.execute(select(Part).where(Part.size == 0))  # type: ignore[arg-type]
        parts = list(rows.scalars().all())

        print(f"{len(parts)} parts without a size")

        missing = 0
        for done, part in enumerate(parts, start=1):
            try:
                part.size = private_files.sync.size(part.filename)
            except FileNotFoundError:
                missing += 1
                print(f"  no object for {part.filename}")
            if done % 100 == 0:
                print(f"  {done}/{len(parts)}")

        await session.commit()

    print(f"done: {len(parts) - missing} sized, {missing} without an object")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
