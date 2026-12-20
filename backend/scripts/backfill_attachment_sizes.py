#!/usr/bin/env python
"""Fill in the stored size of attachments uploaded before the column existed.

The band's storage quota counts these sizes. Uploads record their own, so this
is for the rows already there. Safe to run again: an attachment that has a size
is left alone, and one whose object the store cannot find is reported and left
at zero.
"""

import asyncio
from typing import cast

from sqlmodel import select

from fanfaron.database import async_session, engine
from fanfaron.models import (
    AnnouncementAttachment,
    EventAttachment,
    EventGroupAttachment,
    ExpenseAttachment,
    PieceAttachment,
)
from fanfaron.services.storage import private_files

type Attachment = (
    PieceAttachment
    | EventAttachment
    | EventGroupAttachment
    | AnnouncementAttachment
    | ExpenseAttachment
)

MODELS: tuple[type[Attachment], ...] = (
    PieceAttachment,
    EventAttachment,
    EventGroupAttachment,
    AnnouncementAttachment,
    ExpenseAttachment,
)


async def main() -> None:
    """Give every sizeless attachment the size of the object it names."""
    async with async_session() as session:
        for model in MODELS:
            rows = await session.execute(select(model).where(model.size == 0))
            attachments = cast(list[Attachment], list(rows.scalars().all()))
            print(f"{model.__tablename__}: {len(attachments)} without a size")

            missing = 0
            for attachment in attachments:
                try:
                    attachment.size = private_files.sync.size(attachment.filename)
                except FileNotFoundError:
                    missing += 1
                    print(f"  no object for {attachment.filename}")

            await session.commit()
            print(f"  {len(attachments) - missing} sized, {missing} without an object")

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
