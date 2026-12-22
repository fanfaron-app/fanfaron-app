"""Logging and error reporting, shared by the API, the worker and the scheduler.

Configuration lived in `main`, which only the API process imports: `dramatiq
fanfaron.tasks` and `periodiq fanfaron.tasks` ran with neither our log levels nor
Sentry. It belongs here instead, where every entry point can reach it.

The API owns its handlers. The worker does not: the Dramatiq CLI pipes the
records of its forked workers back to the parent process, so replacing its
handlers would interleave their output. There we set levels only.
"""

import json
import logging.config
import re
from collections.abc import Callable, Iterator
from contextlib import suppress
from functools import cache
from typing import TYPE_CHECKING, Any, cast

import sentry_sdk
from pydantic import BaseModel
from sentry_sdk.integrations.dramatiq import DramatiqIntegration
from sentry_sdk.integrations.logging import LoggingIntegration, ignore_logger_for_events

if TYPE_CHECKING:
    from sentry_sdk.types import DataCollectionUserOptions, Event, Hint, SpanJSON

from fanfaron.config import settings

# Third-party debug output nobody reads: aiosqlite alone emits some 65 lines per
# HTTP request, which buried the application's own logs in CI.
#
# The names are the ones the libraries log under, which follow their import
# names — httpx2 and httpcore2, not httpx and httpcore. Silencing the latter was
# silencing nothing: no such logger exists in this tree.
_THIRD_PARTY_LEVELS = {
    "aiosqlite": "WARNING",
    "asyncio": "WARNING",
    "httpcore2": "WARNING",
    "httpx2": "WARNING",
}


def app_log_level() -> str:
    """Level for our own loggers: explicit setting first, else debug mode."""
    if settings.log_level:
        return settings.log_level.upper()

    return "DEBUG" if settings.debug else "INFO"


def build_logging_config(*, with_handlers: bool) -> dict[str, Any]:
    """Build the dictConfig: per-logger levels, plus handlers when we own them."""
    level = app_log_level()
    loggers: dict[str, Any] = {
        name: {"level": lvl} for name, lvl in _THIRD_PARTY_LEVELS.items()
    }
    # SQL statements are opt-in and independent of `debug`, which also drives
    # fakeredis, mocked emails and non-secure cookies. `create_engine(echo=...)`
    # is a shorthand that installs its own handler, so drive the logger instead.
    loggers["sqlalchemy.engine"] = {"level": "INFO" if settings.sql_echo else "WARNING"}
    loggers["fanfaron"] = {"level": level}

    config: dict[str, Any] = {
        "version": 1,
        # granian configures its own loggers before importing the app, and the
        # Dramatiq CLI configures the root; neither should be dropped.
        "disable_existing_loggers": False,
        "loggers": loggers,
    }
    if with_handlers:
        config["formatters"] = {
            "default": {"format": "%(levelname)s %(name)s: %(message)s"}
        }
        config["handlers"] = {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "default",
                "stream": "ext://sys.stderr",
            }
        }
        config["root"] = {"handlers": ["console"], "level": level}

    return config


def configure_logging(*, with_handlers: bool = True) -> None:
    """Apply the logging configuration to the current process."""
    logging.config.dictConfig(build_logging_config(with_handlers=with_handlers))


SCRUBBED = "[Filtered]"

# The SDK collects a lot by default: local variables on every error event,
# request bodies, file paths, the user. Keeping the locals — they are what makes
# a stack trace worth reading — therefore means scrubbing them on purpose: by
# name (1), by frame (2) and by value (3), plus `model_repr` below for the
# fields a model prints when a name tells nothing.

# 1. Names whose value never leaves the process, wherever they appear in an
# event: frame locals, request bodies, nested dicts. Compared in lower case, and
# as whole keys, so `code` hides a login code without hiding `status_code`.
# Up to `remote_addr`, these are the two lists of the SDK 2 scrubber, which SDK
# 3 removed. Model instances are left out on purpose: they are handled by
# `model_repr` below, which keeps the class and the id rather than dropping the
# variable.
_DENYLIST = frozenset(
    name.lower()
    for name in (
        *("password", "passwd", "secret", "api_key", "apikey", "auth"),
        *("credentials", "mysql_pwd", "privatekey", "private_key", "token"),
        *("session", "csrftoken", "sessionid", "x_csrftoken", "set_cookie"),
        *("cookie", "authorization", "proxy-authorization", "x_api_key"),
        *("aiohttp_session", "connect.sid", "csrf_token", "csrf", "_csrf"),
        *("_csrf_token", "PHPSESSID", "_session", "symfony", "user_session"),
        *("_xsrf", "XSRF-TOKEN"),
        *("x_forwarded_for", "x_real_ip", "ip_address", "remote_addr"),
        *("code", "raw", "to_sign", "identifier", "iban"),
    )
)

# 2. Frames whose locals hold a credential or a login code under names far too
# common to deny globally: `body`, `message`, `headers`, `info`. Dramatiq's own
# frames hold the failed task's message and arguments, names included.
_SECRET_MODULES = (
    "dramatiq.actor",
    "dramatiq.asyncio",
    "dramatiq.worker",
    "fanfaron.services.email",
    "fanfaron.services.notifications",
    "fanfaron.services.otp",
    "fanfaron.services.sms",
)

# 3. Values, wherever they surface — including the frames of httpx2, aiosmtplib
# and google.oauth2, which carry our credentials under names of their own.
_SECRET_SETTINGS = (
    "fcm_service_account_json",
    "ovh_application_key",
    "ovh_application_secret",
    "ovh_consumer_key",
    "s3_access_key",
    "s3_secret_key",
    "secret_key",
    "sentry_dsn",
    "smtp_password",
    "vapid_private_key",
)
_MIN_SECRET_LENGTH = 8

_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
# Identifiers are normalized to E.164 before they are stored (services.identifier).
_PHONE_RE = re.compile(r"\+\d{8,15}")
# Secrets carried in a path: an invitation link, and a calendar feed. Each one
# lets whoever reads it in, and no name can deny it. The same patterns as
# PATH_SECRETS in the frontend's sentry-scrub.ts.
_PATH_SECRETS = (
    (re.compile(r"/(join|link)/[^/?#\s\"']+"), rf"/\g<1>/{SCRUBBED}"),
    (re.compile(r"/[^/?#\s\"']+((?:/confirmed)?\.ics)\b"), rf"/{SCRUBBED}\g<1>"),
)


def model_repr(value: object) -> str | None:
    """Render a model as its class and id, never as its fields.

    `repr` on a Pydantic model prints every loaded field, which is how a `User`
    local puts a name, an email, a phone number and a calendar token into a stack
    frame under a variable named `user`. No denylist can reach that.
    """
    if not isinstance(value, BaseModel):
        return None

    # __dict__ rather than getattr: on a detached SQLAlchemy instance the
    # attribute would emit a lazy load, from inside the serializer.
    identifier = value.__dict__.get("id")
    if identifier is None:
        return f"<{type(value).__name__}>"

    return f"<{type(value).__name__} id={identifier}>"


@cache
def secret_values() -> tuple[str, ...]:
    """Configured secrets, as the exact strings that must never be sent."""
    values = {getattr(settings, name) for name in _SECRET_SETTINGS}
    # The FCM private key stops being a substring of the setting once the JSON is
    # parsed: its literal \n become real newlines.
    with suppress(ValueError, TypeError, KeyError):
        values.add(json.loads(settings.fcm_service_account_json)["private_key"])

    return tuple(v for v in values if len(v) >= _MIN_SECRET_LENGTH)


def redact(text: str) -> str:
    """Replace known secrets, path secrets and contact details in one
    serialized string."""
    for secret in secret_values():
        text = text.replace(secret, SCRUBBED)

    for pattern, replacement in _PATH_SECRETS:
        text = pattern.sub(replacement, text)

    return _PHONE_RE.sub(SCRUBBED, _EMAIL_RE.sub(SCRUBBED, text))


def _iter_frames(event: dict[str, Any]) -> Iterator[dict[str, Any]]:
    """Every stack frame of an event, whichever interface carries it."""
    for interface in ("exception", "threads"):
        for value in (event.get(interface) or {}).get("values") or []:
            yield from (value.get("stacktrace") or {}).get("frames") or []


def _drop_secret_frame_locals(event: dict[str, Any]) -> None:
    """Strip the locals of frames whose module handles a credential or a code."""
    for frame in _iter_frames(event):
        if frame.get("module") in _SECRET_MODULES:
            frame.pop("vars", None)


def _deny_names(node: Any) -> Any:
    """Rebuild a serialized payload with the value of every denied key hidden."""
    if isinstance(node, dict):
        return {
            key: SCRUBBED
            if isinstance(key, str) and key.lower() in _DENYLIST
            else _deny_names(value)
            for key, value in node.items()
        }

    if isinstance(node, list):
        return [_deny_names(value) for value in node]

    return node


def _map_strings(node: Any, replace: Callable[[str], str]) -> Any:
    """Rebuild a serialized payload with every string passed through `replace`."""
    if isinstance(node, str):
        return replace(node)

    if isinstance(node, dict):
        return {key: _map_strings(value, replace) for key, value in node.items()}

    if isinstance(node, list):
        return [_map_strings(value, replace) for value in node]

    return node


def scrub_event(event: "Event", _hint: "Hint") -> "Event":
    """Last pass before an event leaves the process.

    Sentry serializes the payload before calling this, so every value here is a
    primitive. Substring replacement therefore reaches what names cannot:
    third-party frames, exception messages, log records.
    """
    payload = cast(dict[str, Any], event)
    _drop_secret_frame_locals(payload)
    return cast("Event", _map_strings(_deny_names(payload), redact))


def _deny_names_in_json(value: object) -> object:
    """A JSON text with the value of every denied key hidden. Anything else
    is returned as is."""
    if not isinstance(value, str) or not value.startswith(("{", "[")):
        return value

    try:
        parsed = json.loads(value)
    except ValueError:
        return value

    return json.dumps(_deny_names(parsed))


def scrub_span(span: "SpanJSON", _hint: "Hint") -> "SpanJSON":
    """The same pass for a span: its name and attributes can carry a value.

    A request body reaches a span as one JSON text, `http.request.body.data`,
    where the names are inside the string.
    """
    payload = cast(dict[str, Any], _deny_names(span))
    payload["attributes"] = {
        key: _deny_names_in_json(value)
        for key, value in (payload.get("attributes") or {}).items()
    }
    return cast("SpanJSON", _map_strings(payload, redact))


# What the SDK may collect. Its defaults include the user, the bodies of
# outgoing requests (an SMS to OVH carries a phone number and a login code), SQL
# parameters and Dramatiq messages. The header and query terms are the ones the
# SDK lists to match its former `send_default_pii=False`. SDK 2 sent no cookie.
_CLIENT_TERMS = ["forwarded", "-ip", "remote-", "via", "-user"]
DATA_COLLECTION: "DataCollectionUserOptions" = {
    "user_info": False,
    "http_bodies": ["incoming_request"],
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": {"mode": "denylist"},
    "http_headers": {"request": {"mode": "denylist", "terms": _CLIENT_TERMS}},
    "cookies": {"mode": "off"},
    "url_query_params": {"mode": "denylist", "terms": _CLIENT_TERMS},
}


# The logger a Dramatiq worker thread reports a failed message under.
_DRAMATIQ_WORKER_LOGGER = "dramatiq.worker.WorkerThread"


def init_sentry() -> None:
    """Enable Sentry error tracking when a DSN is configured (prod/staging).

    The FastAPI integration hooks in by patching at creation time, so this must
    run before the app is built. It auto-enables; the logging and Dramatiq ones
    do not. The Dramatiq one adds its middleware when a broker is created.
    """
    if not settings.sentry_dsn:
        return

    # A failed task is reported by the Dramatiq integration, under its actor's
    # name. The worker also logs it, with the task's arguments in the text:
    # that log would come first and take the event's place.
    ignore_logger_for_events(_DRAMATIQ_WORKER_LOGGER)
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment or None,
        release=settings.fanfaron_version or None,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        data_collection=DATA_COLLECTION,
        # SDK 3 attaches a stack trace, with its locals, to every message.
        attach_stacktrace=False,
        # Errors logged at ERROR become events, as SDK 2 did by default. The
        # records are not sent as Sentry logs: `level=None`.
        integrations=[
            LoggingIntegration(level=None, event_level=logging.ERROR),
            DramatiqIntegration(),
        ],
        custom_repr=model_repr,
        # Spans go through a hook of their own. None are sampled today, and
        # raising traces_sample_rate must not quietly bypass the scrubbing.
        before_send=scrub_event,
        before_send_span=scrub_span,
    )
