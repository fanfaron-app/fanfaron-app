"""The demo band shows its festival as a group of events."""

from datetime import UTC, datetime

from sqlmodel import col, select

from fanfaron.demo.content import TEXTS
from fanfaron.models import Event, EventGroup
from fanfaron.services.demo import build_demo
from tests.factories import UserFactory

NOW = datetime(2026, 12, 2, 12, tzinfo=UTC)


async def test_the_demo_festival_is_a_group_of_three_events(async_session):
    """The festival is one group: the parade, the concert and the serenade."""
    owner = UserFactory(locale="fr", timezone="Europe/Paris")
    async_session.add(owner)
    await async_session.commit()
    demo = await build_demo(async_session, owner, NOW)
    await async_session.commit()

    groups = await async_session.execute(
        select(EventGroup).where(col(EventGroup.fanfare_id) == demo.fanfare.id)
    )
    group = groups.scalars().one()
    events = await async_session.execute(
        select(Event.name)
        .where(col(Event.group_id) == group.id)
        .order_by(col(Event.start_date))
    )
    texts = TEXTS["fr"]
    assert group.name == texts.festival
    assert list(events.scalars()) == [
        texts.festival_parade,
        texts.festival_concert,
        texts.festival_serenade,
    ]
