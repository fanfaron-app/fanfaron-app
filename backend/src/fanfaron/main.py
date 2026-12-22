from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from redis.asyncio import Redis
from sqlalchemy import text
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import ASGIApp, Receive, Scope, Send

from fanfaron import fake_mollie
from fanfaron.admin import add_backoffice_translations, setup_admin
from fanfaron.config import PRIVATE_UPLOADS_DIR, UPLOADS_DIR, settings
from fanfaron.database import engine, init_db
from fanfaron.errors import ApiError, ErrorCode, api_error_handler
from fanfaron.observability import configure_logging, init_sentry
from fanfaron.routers import (
    activity_router,
    aggregate_router,
    announcements_router,
    auth_router,
    band_export_router,
    band_invitations_router,
    billing_prices_router,
    billing_router,
    billing_webhook_router,
    calendar_router,
    client_errors_router,
    demo_router,
    event_groups_router,
    events_router,
    expense_categories_router,
    expenses_router,
    fanfare_band_router,
    fanfare_calendar_router,
    fanfares_router,
    getting_started_router,
    instruments_router,
    invitations_router,
    link_preview_router,
    musicians_router,
    notification_prefs_router,
    pieces_router,
    profile_router,
    push_router,
    reports_router,
    setlists_router,
    share_links_router,
)
from fanfaron.routers.dependencies import DbSession, RedisConn
from fanfaron.schemas import DocModel
from fanfaron.services.client_version import (
    client_from_headers,
    is_outdated,
    tag_client,
)
from fanfaron.services.cover import launched
from fanfaron.services.csrf import is_cross_site_write

configure_logging()
# Must run before the FastAPI app is created so the integration hooks in.
init_sentry()


@asynccontextmanager
async def lifespan(
    _app: FastAPI,
) -> AsyncGenerator[dict[str, Redis]]:  # pragma: no cover
    """Set up the database and the backoffice translations, and open the Redis
    client the requests share.

    Always a real client. Dev and the e2e suite point `redis_url` at the
    fakeredis TCP server (`scripts/fake_redis_server.py`) rather than swapping in
    an in-process fake here: a fake built per process puts the API's sessions
    somewhere the worker cannot see and loses them on every reload.
    """
    add_backoffice_translations()
    await init_db()
    redis = Redis.from_url(settings.redis_url)
    try:
        yield {"redis": redis}
    finally:
        await redis.aclose()


TAGS_METADATA = [
    {
        "name": "auth",
        "description": "Authentication via OTP (email/SMS). Handles login, registration, and session management.",
    },
    {
        "name": "fanfares",
        "description": "Fanfare creation and management.",
    },
    {
        "name": "events",
        "description": "Event management, attendance, and event types.",
    },
    {
        "name": "instruments",
        "description": "Instrument and formation management.",
    },
    {
        "name": "musicians",
        "description": "Musician management and invitations.",
    },
    {
        "name": "profile",
        "description": "User profile management.",
    },
    {
        "name": "announcements",
        "description": "Announcement management for fanfare boards.",
    },
    {
        "name": "expenses",
        "description": "Expense claim submission and reimbursement management.",
    },
    {
        "name": "pieces",
        "description": "Shared sheet music library and instrument parts.",
    },
    {
        "name": "setlists",
        "description": "Reusable ordered setlists attached to events.",
    },
    {
        "name": "calendar",
        "description": "ICS calendar feeds for external calendar apps.",
    },
    {
        "name": "push",
        "description": "Push notification subscription management.",
    },
    {
        "name": "notifications",
        "description": "Notification preference management.",
    },
    {
        "name": "billing",
        "description": "A band's subscription, paid through Mollie, and Mollie's webhook.",
    },
    {
        "name": "health",
        "description": "Health check endpoints.",
    },
    {
        "name": "config",
        "description": "Public runtime configuration read by the frontend.",
    },
]


class ForwardedProtoMiddleware:
    """Honour X-Forwarded-Proto from nginx so the app knows it is served over
    HTTPS (SQLAdmin / url_for build absolute https URLs). Granian has no
    proxy-header support; the app is only reachable through the reverse proxy
    (loopback publish), so the header is trusted."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Use the scheme nginx received, then pass the request on."""
        if scope["type"] in ("http", "websocket"):
            for name, value in scope["headers"]:
                if name == b"x-forwarded-proto":
                    scope = dict(scope)
                    scope["scheme"] = value.decode("latin1").split(",")[0].strip()
                    break

        await self.app(scope, receive, send)


app = FastAPI(
    title="Fanfaron",
    description="API for managing brass bands (fanfares): musicians, events, and attendance.",
    version="1.0.0",
    lifespan=lifespan,
    openapi_tags=TAGS_METADATA,
    exception_handlers={ApiError: api_error_handler},
)

# The link preview is what a chat shows for a shared link: during maintenance it
# still answers, with the app's card, rather than a JSON 503 a chat would cache.
_MAINTENANCE_EXEMPT_PREFIXES = ("/api/health", "/admin", "/api/link-preview")


@app.middleware("http")
async def maintenance_gate(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    """Answer 503 on every route while maintenance mode is on.

    Health checks and the admin stay reachable (container/uptime probes and
    recovery access). Registered before CORS so CORS stays outermost and the
    SPA can read the X-Maintenance header cross-origin.
    """
    if settings.maintenance_mode and not request.url.path.startswith(
        _MAINTENANCE_EXEMPT_PREFIXES
    ):
        return JSONResponse(
            {"detail": "Service under maintenance"},
            status_code=503,
            headers={"Retry-After": "3600", "X-Maintenance": "1"},
        )

    return await call_next(request)


# An outdated app still reports its errors: they show what breaks in old builds.
_OUTDATED_EXEMPT_PREFIXES = (*_MAINTENANCE_EXEMPT_PREFIXES, "/api/client-errors")


@app.middleware("http")
async def client_version_gate(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    """Tag the errors of a request with the version of the app that sent it,
    and answer 426 to an app older than the oldest build the API still serves.

    Per RFC 9110 §15.5.22, a 426 must list a protocol in `Upgrade`. There is
    none here: the app reads the X-Client-Outdated marker and asks for an
    update.
    """
    client = client_from_headers(request.headers)
    tag_client(client)
    if is_outdated(client, settings.min_client_build) and not (
        request.url.path.startswith(_OUTDATED_EXEMPT_PREFIXES)
    ):
        return JSONResponse(
            {
                "detail": "This version of the app is no longer supported",
                "code": ErrorCode.CLIENT_OUTDATED,
            },
            status_code=426,
            headers={"X-Client-Outdated": "1"},
        )

    return await call_next(request)


@app.middleware("http")
async def cross_site_write_gate(
    request: Request, call_next: RequestResponseEndpoint
) -> Response:
    """Refuse a cookie-authenticated write that came from another origin.

    Inside CORS, like the maintenance gate above, so the refusal reaches the
    SPA as a readable response rather than an opaque CORS failure.
    """
    if is_cross_site_write(request):
        return JSONResponse({"detail": "Cross-site request"}, status_code=403)

    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    # `If-None-Match` is insurance rather than a known requirement. The offline
    # manifest is revalidated by the browser's own HTTP cache, and a cache adding
    # a conditional header below the fetch layer should not be subject to CORS at
    # all — but being wrong about that would make the manifest's 304 silently
    # dead on the packaged app, which is the platform whose users are on a train.
    # Allowing the header costs one word in a preflight answer that is already
    # being sent.
    allow_headers=[
        "Authorization",
        "Content-Type",
        "Accept-Language",
        "If-None-Match",
        # Which version of the app sent the request (`services/client_version`).
        "X-Client-Build",
        "X-Client-Platform",
        "X-Client-Native",
    ],
    # Retry-After is not a safelisted response header: without it here, the
    # app on a phone cannot tell how long a refused login has to wait.
    expose_headers=[
        "X-Maintenance",
        "X-Client-Outdated",
        "Retry-After",
        "X-Band-Read-Only",
        # The error relay passes on the tracker's rate limits to the app's SDK.
        "X-Sentry-Rate-Limits",
    ],
    # Only the mobile app ever reaches this middleware: the web app is served
    # from the API's own origin and never goes through CORS at all. And there,
    # `Authorization` is not a safelisted request header, so *every* GET is
    # preceded by a preflight — an extra round trip, on the one platform whose
    # users are on a train. Starlette defaults to ten minutes, and the browser
    # caches that answer per URL, so warming a library of a few hundred pieces
    # pays one OPTIONS per piece and pays them all again ten minutes later.
    # Two hours is Chromium's own ceiling for this header, so asking for a day
    # would only be asking for two hours in a longer word.
    max_age=7200,
)

# Outermost middleware: fix the scheme from X-Forwarded-Proto before anything
# reads it (added last → sits at the top of the stack).
app.add_middleware(ForwardedProtoMiddleware)

# Serves locally-stored files in dev. In production files live in S3 (Garage) and
# these routes stay unused (nothing is written under either directory).
#
# Two mounts for the two stores. Both are equally open here — a presigned URL is
# a Garage notion and there is nothing to check without it — so this is not the
# access boundary, it is the routing one: a file served through the wrong facade
# 404s locally instead of quietly working until it is deployed.
app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")
app.mount(
    "/private-uploads",
    StaticFiles(directory=PRIVATE_UPLOADS_DIR),
    name="private-uploads",
)

setup_admin(app, engine)
fake_mollie.mount(app)

app.include_router(auth_router)
app.include_router(aggregate_router)
app.include_router(activity_router)
app.include_router(profile_router)
app.include_router(calendar_router)
app.include_router(client_errors_router)
app.include_router(demo_router)
app.include_router(fanfare_calendar_router)
app.include_router(fanfares_router)
app.include_router(fanfare_band_router)
app.include_router(getting_started_router)
app.include_router(band_export_router)
app.include_router(billing_router)
app.include_router(billing_webhook_router)
app.include_router(billing_prices_router)
app.include_router(events_router)
app.include_router(event_groups_router)
app.include_router(instruments_router)
app.include_router(invitations_router)
app.include_router(link_preview_router)
app.include_router(musicians_router)
app.include_router(band_invitations_router)
app.include_router(announcements_router)
app.include_router(expense_categories_router)
app.include_router(expenses_router)
app.include_router(reports_router)
app.include_router(pieces_router)
app.include_router(setlists_router)
app.include_router(share_links_router)
app.include_router(push_router)
app.include_router(notification_prefs_router)


class PublicConfigResponse(DocModel):
    """What the SPA needs before anyone has signed in."""

    sms_enabled: bool
    """Whether a phone number can be used to sign in at all."""

    sms_allowed_regions: list[str]
    default_phone_country: str
    """The region a number written without an international prefix belongs to."""

    sentry_dsn: str | None = None
    """Where the browser reports its errors, the backend's own project. None
    turns error tracking off. A DSN only lets one send events to the project:
    any browser has to know it to report, so it cannot stay private."""

    sentry_environment: str | None = None
    """The environment the errors are filed under, the backend's own."""

    billing_launched: bool = False
    """Whether bands pay for their cover: the board then sees the
    subscription."""


class HealthResponse(DocModel):
    """Liveness answer."""

    status: str
    version: str | None
    """The commit the API was built from. Null outside a built image."""


@app.get("/api/config", tags=["config"], summary="Public runtime config")
async def public_config() -> PublicConfigResponse:
    """Settings the SPA reads at startup: SMS login, its allowed regions, the
    region of a phone number written without an international prefix, and where
    to report errors."""
    return PublicConfigResponse(
        sms_enabled=settings.sms_enabled,
        sms_allowed_regions=settings.sms_allowed_regions,
        default_phone_country=settings.default_phone_country,
        sentry_dsn=settings.sentry_dsn or None,
        sentry_environment=settings.sentry_environment or None,
        billing_launched=launched(datetime.now(UTC)),
    )


@app.get("/api/health", tags=["health"], summary="Health check")
async def health() -> HealthResponse:
    """Liveness: the API process is up."""
    return HealthResponse(status="ok", version=settings.fanfaron_version or None)


@app.get("/api/health/ready", tags=["health"], summary="Readiness check")
async def health_ready(session: DbSession, redis: RedisConn) -> JSONResponse:
    """Readiness: PostgreSQL and Redis are reachable (503 otherwise)."""
    try:
        await session.execute(text("SELECT 1"))
        await redis.ping()
    # Any failure means "not ready", even one nobody foresaw.
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "unavailable"}, status_code=503)

    return JSONResponse({"status": "ready"})
