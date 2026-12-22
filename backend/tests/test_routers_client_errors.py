import json
from types import SimpleNamespace

import httpx2
import pytest
from httpx2 import AsyncClient

import fanfaron.routers.client_errors as client_errors
from fanfaron.config import settings

DSN = "https://abc123@bugs.example.org/14"


def _report(dsn: object = DSN) -> bytes:
    """A report as the browser SDK writes it: a header line, then items."""
    header = json.dumps({"event_id": "e1", "dsn": dsn})
    return f'{header}\n{{"type":"event"}}\n{{"message":"boom"}}\n'.encode()


@pytest.fixture
def tracker(monkeypatch):
    """An error tracker that records what it receives."""
    received: list[httpx2.Request] = []
    answer = {"status": 200, "headers": {}}

    def handle(request: httpx2.Request) -> httpx2.Response:
        """Answer like the tracker would."""
        received.append(request)
        if answer["status"] is None:
            raise httpx2.ConnectError("down", request=request)

        return httpx2.Response(answer["status"], headers=answer["headers"])

    def make_client(**kwargs):
        """A client whose requests reach the fake tracker."""
        return httpx2.AsyncClient(transport=httpx2.MockTransport(handle), **kwargs)

    monkeypatch.setattr(
        client_errors,
        "httpx2",
        SimpleNamespace(AsyncClient=make_client, HTTPError=httpx2.HTTPError),
    )
    monkeypatch.setattr(settings, "sentry_dsn", DSN)
    return SimpleNamespace(received=received, answer=answer)


@pytest.mark.asyncio
async def test_forwards_a_report_to_the_project(client: AsyncClient, tracker):
    """A report for our project reaches the tracker unchanged."""
    response = await client.post("/api/client-errors", content=_report())

    assert response.status_code == 200
    [sent] = tracker.received
    assert str(sent.url) == "https://bugs.example.org/api/14/envelope/"
    assert sent.headers["content-type"] == "application/x-sentry-envelope"
    assert sent.content == _report()


@pytest.mark.asyncio
async def test_keeps_the_path_of_a_tracker_under_a_prefix(
    client: AsyncClient, tracker, monkeypatch
):
    """A tracker served under a path keeps that path."""
    dsn = "https://abc123@example.org:8443/glitchtip/14"
    monkeypatch.setattr(settings, "sentry_dsn", dsn)

    await client.post("/api/client-errors", content=_report(dsn))

    assert (
        str(tracker.received[0].url)
        == "https://example.org:8443/glitchtip/api/14/envelope/"
    )


@pytest.mark.asyncio
async def test_passes_on_the_tracker_rate_limits(client: AsyncClient, tracker):
    """The SDK learns that it has to wait, as it would from the tracker."""
    tracker.answer["status"] = 429
    tracker.answer["headers"] = {"Retry-After": "60", "X-Other": "no"}

    response = await client.post("/api/client-errors", content=_report())

    assert response.status_code == 429
    assert response.headers["retry-after"] == "60"
    assert "x-other" not in response.headers


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        _report("https://abc123@evil.example.com/14"),
        _report("https://abc123@bugs.example.org/15"),
        _report("https://abc123@bugs.example.org:8443/14"),
        _report("https://abc123@bugs.example.org:99999/14"),
        _report("https://abc123@[broken/14"),
        _report(None),
        _report(42),
        b"[1, 2]\n",
        b"not json\n",
        b"[" * 200_000,
    ],
)
async def test_refuses_a_report_for_another_project(client: AsyncClient, tracker, body):
    """Nobody can use the route to reach another host or project, and a
    broken report gets a plain refusal."""
    response = await client.post("/api/client-errors", content=body)

    assert response.status_code == 400
    assert tracker.received == []


@pytest.mark.asyncio
async def test_forwards_a_report_signed_with_an_older_key(client: AsyncClient, tracker):
    """A browser keeps the key it started with, even after a rotation."""
    response = await client.post(
        "/api/client-errors", content=_report("https://older@bugs.example.org/14")
    )

    assert response.status_code == 200
    assert len(tracker.received) == 1


@pytest.mark.asyncio
async def test_refuses_a_report_too_large(client: AsyncClient, tracker):
    """A report has a size limit."""
    body = _report() + b"x" * client_errors.MAX_REPORT_BYTES

    response = await client.post("/api/client-errors", content=body)

    assert response.status_code == 413
    assert tracker.received == []


@pytest.mark.asyncio
@pytest.mark.parametrize("dsn", ["", "not a dsn", "https://abc123@bugs.example.org"])
async def test_answers_404_when_error_tracking_is_off(
    client: AsyncClient, tracker, monkeypatch, dsn
):
    """Without a project, there is nothing to forward to."""
    monkeypatch.setattr(settings, "sentry_dsn", dsn)

    response = await client.post("/api/client-errors", content=_report())

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_answers_502_when_the_tracker_is_down(client: AsyncClient, tracker):
    """A tracker that does not answer gives a gateway error."""
    tracker.answer["status"] = None

    response = await client.post("/api/client-errors", content=_report())

    assert response.status_code == 502
