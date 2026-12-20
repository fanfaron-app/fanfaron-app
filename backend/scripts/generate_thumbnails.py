#!/usr/bin/env python
"""Draw the thumbnails of stored files that have none.

Uploads queue their own thumbnail, so this exists for the files that were
already there when they started doing so — an import, a restored backup, a
bucket that lost its derived objects. Safe to run again at any time: a file
whose thumbnail is already stored is skipped, and one that cannot be rendered
is reported rather than retried forever.
"""

import asyncio

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import async_session, engine
from fanfaron.models import (
    AnnouncementAttachment,
    EventAttachment,
    Part,
    PieceAttachment,
)
from fanfaron.services import thumbnails
from fanfaron.services.storage import private_files

# Every model holding a band-uploaded file that a tile can show. Parts are always
# PDFs; the attachment tables hold whatever was uploaded, which the content
# type sorts out.
SOURCES = (Part, PieceAttachment, EventAttachment, AnnouncementAttachment)


def _has_thumbnail(filename: str) -> bool:
    """Whether this file's thumbnail is already stored."""
    try:
        private_files.sync.size(thumbnails.thumbnail_name(filename))
    except FileNotFoundError:
        return False
    return True


async def _collect(session: AsyncSession) -> list[str]:
    """Filenames of every stored file a thumbnail could be drawn from."""
    names: list[str] = []
    for model in SOURCES:
        rows = await session.execute(select(model.filename, model.content_type))  # type: ignore[call-overload,attr-defined]
        names.extend(
            filename
            for filename, content_type in rows
            if thumbnails.is_thumbnailable(content_type)
        )
    return names


async def main() -> None:
    """Render the missing thumbnails, one file at a time."""
    async with async_session() as session:
        filenames = await _collect(session)

    todo = [name for name in filenames if not _has_thumbnail(name)]
    print(f"{len(filenames)} files, {len(todo)} without a thumbnail")

    failed = 0
    for done, filename in enumerate(todo, start=1):
        thumbnails.generate(filename)
        if not _has_thumbnail(filename):
            failed += 1
            print(f"  could not render {filename}")
        if done % 100 == 0:
            print(f"  {done}/{len(todo)}")

    print(f"done: {len(todo) - failed} drawn, {failed} failed")
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
