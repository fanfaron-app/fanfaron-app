"""Pass the browser's error reports on to the error tracker.

Content blockers drop the reports a browser sends to an error tracker.
EasyPrivacy, on by default in uBlock Origin, blocks every URL that holds
`?sentry_key=`, whatever the host. So the browser SDK sends its reports to this
route instead (its `tunnel` option), and the backend forwards them.

Per the Sentry docs ("Tunneling"), the route forwards only the body, and only
for the backend's own project, to that project's host. Otherwise anybody could
use it to send requests to any host.
"""

import json

import httpx2
from fastapi import APIRouter, Request, Response
from sentry_sdk.consts import EndpointType
from sentry_sdk.utils import BadDsn, Dsn

from fanfaron.config import settings

router = APIRouter(tags=["errors"])

# An error report is a few kilobytes. This leaves room for long breadcrumbs.
MAX_REPORT_BYTES = 1024 * 1024

_TRACKER_TIMEOUT = 10.0

# What the tracker says about its rate limits. The SDK reads these and waits.
RATE_LIMIT_HEADERS = ("Retry-After", "X-Sentry-Rate-Limits")


def _parse_dsn(value: object) -> Dsn | None:
    """A DSN, or None if the value is not one."""
    if not isinstance(value, str):
        return None

    try:
        return Dsn(value)
    except BadDsn, ValueError:
        return None


def _project(dsn: Dsn) -> tuple[str, str, str, str]:
    """What tells a project apart: its host and its id.

    The public key is left out. A browser that started with the key from before
    a rotation keeps it for the whole session, and its reports still belong here.
    """
    return dsn.scheme, dsn.netloc, dsn.path, dsn.project_id


async def _read_report(request: Request) -> bytes | None:
    """The request body, or None once it goes past the size limit."""
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_REPORT_BYTES:
            return None

    return bytes(body)


def _report_dsn(body: bytes) -> Dsn | None:
    """The DSN in the first line of a report, or None."""
    first_line = body.split(b"\n", 1)[0]
    try:
        header = json.loads(first_line)
    except ValueError, RecursionError:
        return None

    return _parse_dsn(header.get("dsn")) if isinstance(header, dict) else None


@router.post(
    "/api/client-errors",
    summary="Forward an error report from the browser",
    status_code=200,
    responses={
        400: {"description": "Not a report for this project"},
        404: {"description": "Error tracking is off"},
        413: {"description": "Report too large"},
        502: {"description": "The error tracker did not answer"},
    },
)
async def forward_client_errors(request: Request) -> Response:
    """Forward a report from the browser SDK to the backend's own project.

    The answer carries the tracker's status and rate limit headers, so the SDK
    backs off as it would when talking to the tracker itself.
    """
    own = _parse_dsn(settings.sentry_dsn)
    if own is None:
        return Response(status_code=404)

    body = await _read_report(request)
    if body is None:
        return Response(status_code=413)

    reported = _report_dsn(body)
    if reported is None or _project(reported) != _project(own):
        return Response(status_code=400)

    try:
        async with httpx2.AsyncClient(timeout=_TRACKER_TIMEOUT) as client:
            answer = await client.post(
                own.to_auth().get_api_url(EndpointType.ENVELOPE),
                content=body,
                headers={"Content-Type": "application/x-sentry-envelope"},
            )
    except httpx2.HTTPError:
        return Response(status_code=502)

    return Response(
        status_code=answer.status_code,
        headers={
            name: answer.headers[name]
            for name in RATE_LIMIT_HEADERS
            if name in answer.headers
        },
    )
