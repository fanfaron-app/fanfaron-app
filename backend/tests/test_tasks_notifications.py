import json
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import AsyncMock, patch
from uuid import uuid7
from zoneinfo import ZoneInfo

import pytest

from fanfaron import tasks
from fanfaron.models import EventGroup
from fanfaron.models.base import EventType
from fanfaron.services.event_mentions import (
    event_mention,
    mention_args,
    mention_from_args,
)
from tests.factories import EventFactory

PARIS = ZoneInfo("Europe/Paris")


@pytest.fixture
def _task_session(async_session, monkeypatch):
    """Make the actors open the test session."""

    @asynccontextmanager
    async def fake_session():
        """The test session."""
        yield async_session

    monkeypatch.setattr("fanfaron.tasks.async_session", fake_session)
    return async_session


@pytest.mark.parametrize(
    ("name", "event_type", "group"),
    [
        ("Gig", None, None),
        (None, EventType.REHEARSAL.value, "Dunkirk carnival"),
        ("  ", None, None),
    ],
)
def test_a_mention_reads_the_same_once_the_event_is_gone(name, event_type, group):
    """A task writes the deleted event's label and day as the request would."""
    event = EventFactory(
        name=name,
        event_type=event_type,
        start_date=datetime(2099, 6, 1, 22, 30, tzinfo=UTC),
    )
    if group:
        event.group = EventGroup(fanfare_id=event.fanfare_id, name=group)

    sent = mention_from_args(json.loads(json.dumps(mention_args(event))))

    for locale in ("en", "fr"):
        assert sent.render(locale, PARIS) == event_mention(event).render(locale, PARIS)


@pytest.mark.parametrize(
    ("send", "actor", "args", "queued"),
    [
        (
            tasks.send_expenses_settled,
            tasks.send_expenses_settled_task,
            ("musician", 2, 1200, None),
            ("musician", 2, 1200, None),
        ),
        (
            tasks.send_musician_left,
            tasks.send_musician_left_task,
            ("fanfare", "John", "actor"),
            ("fanfare", "John", "actor"),
        ),
    ],
)
async def test_a_change_that_cannot_be_undone_is_queued_without_delay(
    monkeypatch, send, actor, args, queued
):
    """The notification goes to the worker at once, with plain values."""
    ids = {name: uuid7() for name in ("musician", "fanfare", "actor")}
    sent = []
    monkeypatch.setattr(actor, "send_with_options", lambda **kw: sent.append(kw))

    await send(*(ids.get(arg, arg) for arg in args))

    expected = tuple(str(ids[arg]) if arg in ids else arg for arg in queued)
    assert sent == [{"args": expected, "delay": None}]


async def test_a_deleted_event_is_queued_with_what_its_text_needs(monkeypatch):
    """The event is gone when the worker runs: its label and day go along."""
    sent = []
    monkeypatch.setattr(
        tasks.send_event_deleted_task,
        "send_with_options",
        lambda **kw: sent.append(kw),
    )
    fanfare_id, present_id, actor_id = uuid7(), uuid7(), uuid7()
    mention = mention_args(EventFactory(name="Gig"))

    await tasks.send_event_deleted(
        fanfare_id, [present_id], mention, actor_id, board=False
    )

    assert sent == [
        {
            "args": (str(fanfare_id), [str(present_id)], mention, str(actor_id), False),
            "delay": None,
        }
    ]


async def test_the_settlement_actor_tells_the_musician(_task_session):
    """The worker sends the settlement it was given."""
    musician_id = uuid7()

    with patch.object(tasks, "notify_expense_processed", new_callable=AsyncMock) as n:
        await tasks.send_expenses_settled_impl(str(musician_id), 1, 500, "Train")

    n.assert_awaited_once_with(_task_session, musician_id, 1, 500, "Train")


async def test_the_departure_actor_tells_the_board(_task_session):
    """The worker tells the board who left."""
    fanfare_id, actor_id = uuid7(), uuid7()

    with patch.object(tasks, "notify_musician_left", new_callable=AsyncMock) as n:
        await tasks.send_musician_left_impl(str(fanfare_id), "John", str(actor_id))

    n.assert_awaited_once_with(_task_session, fanfare_id, "John", actor_id)


async def test_the_deletion_actor_names_the_event_it_was_given(_task_session):
    """The worker writes the deleted event from the mention it was given."""
    fanfare_id, present_id, actor_id = uuid7(), uuid7(), uuid7()
    event = EventFactory(name="Gig")

    with patch.object(tasks, "notify_event_deleted", new_callable=AsyncMock) as n:
        await tasks.send_event_deleted_impl(
            str(fanfare_id),
            [str(present_id)],
            mention_args(event),
            str(actor_id),
            True,
        )

    session, fanfare, present, mention, actor = n.await_args.args
    assert (session, fanfare, present, actor) == (
        _task_session,
        fanfare_id,
        [present_id],
        actor_id,
    )
    assert mention == event_mention(event)
    assert n.await_args.kwargs == {"board": True}


async def test_without_a_broker_a_departure_goes_out_at_once(
    _task_session, monkeypatch, caplog
):
    """A notification the broker refuses is sent now rather than lost."""

    def explode(**kwargs):
        raise RuntimeError("broker down")

    monkeypatch.setattr(tasks.send_musician_left_task, "send_with_options", explode)
    fanfare_id, actor_id = uuid7(), uuid7()

    with patch.object(tasks, "notify_musician_left", new_callable=AsyncMock) as n:
        await tasks.send_musician_left(fanfare_id, "John", actor_id)

    n.assert_awaited_once_with(_task_session, fanfare_id, "John", actor_id)
    assert "sending it now" in caplog.text
