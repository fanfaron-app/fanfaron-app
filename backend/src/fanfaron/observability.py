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
from sentry_sdk.scrubber import DEFAULT_DENYLIST, EventScrubber

if TYPE_CHECKING:
    from sentry_sdk.types import Event, Hint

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

# `send_default_pii=False` is not the privacy switch it reads as: it drops
# cookies, the user context and the client IP, and nothing else. Local variables
# are attached to every error event by default, request bodies too, and the SDK
# stopped truncating values in 2.61. Keeping the locals — they are what makes a
# stack trace worth reading — therefore means scrubbing them on purpose: by name
# (1), by frame (2) and by value (3), plus `model_repr` below for the fields a
# model prints when a name tells nothing.

# 1. Names the SDK denylist does not know. It matches keys exactly, so these
# reach frame locals and JSON request bodies alike, but never what a value holds.
# Model instances are left out on purpose: they are handled by `model_repr`
# below, which keeps the class and the id rather than dropping the variable.
_EXTRA_DENYLIST = ["code", "raw", "to_sign", "identifier", "iban"]

# 2. Frames whose locals hold a credential or a login code under names far too
# common to deny globally: `body`, `message`, `headers`, `info`.
_SECRET_MODULES = (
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
    """Replace known secrets and contact details in one serialized string."""
    for secret in secret_values():
        text = text.replace(secret, SCRUBBED)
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
    primitive. Substring replacement therefore reaches what the name-based
    scrubber cannot: third-party frames, exception messages, log records.
    """
    payload = cast(dict[str, Any], event)
    _drop_secret_frame_locals(payload)
    return cast("Event", _map_strings(payload, redact))


def init_sentry() -> None:
    """Enable Sentry error tracking when a DSN is configured (prod/staging).

    Both integrations we rely on hook in by patching at creation time, so this
    must run before the FastAPI app is built and before the Dramatiq broker is.
    The FastAPI and Dramatiq integrations auto-enable.
    """
    if not settings.sentry_dsn:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment or None,
        release=settings.fanfaron_version or None,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        send_default_pii=False,
        event_scrubber=EventScrubber(
            denylist=DEFAULT_DENYLIST + _EXTRA_DENYLIST, recursive=True
        ),
        custom_repr=model_repr,
        # Transactions go through a hook of their own. None are sampled today,
        # and raising traces_sample_rate must not quietly bypass the scrubbing.
        before_send=scrub_event,
        before_send_transaction=scrub_event,
    )
