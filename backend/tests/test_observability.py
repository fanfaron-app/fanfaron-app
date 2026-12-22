import importlib.util
import json
import logging.config
from datetime import UTC, datetime

import dramatiq
import pytest
import sentry_sdk
from dramatiq.brokers.stub import StubBroker
from dramatiq.middleware import AsyncIO
from pydantic import BaseModel
from sentry_sdk.envelope import Envelope
from sentry_sdk.integrations.dramatiq import DramatiqIntegration
from sentry_sdk.integrations.logging import LoggingIntegration
from sentry_sdk.transport import Transport

from fanfaron import observability
from fanfaron.config import settings
from fanfaron.models import OTPCode, OTPPurpose, User
from fanfaron.observability import (
    SCRUBBED,
    app_log_level,
    build_logging_config,
    configure_logging,
    init_sentry,
    model_repr,
    redact,
    scrub_event,
    scrub_span,
    secret_values,
)


def test_app_log_level_prefers_the_explicit_setting(monkeypatch):
    """An explicit log level wins over debug mode."""
    monkeypatch.setattr(settings, "log_level", "warning")
    monkeypatch.setattr(settings, "debug", True)
    assert app_log_level() == "WARNING"


def test_app_log_level_follows_debug_when_unset(monkeypatch):
    """Without a log level, debug mode logs at DEBUG."""
    monkeypatch.setattr(settings, "log_level", "")
    monkeypatch.setattr(settings, "debug", True)
    assert app_log_level() == "DEBUG"


def test_app_log_level_defaults_to_info(monkeypatch):
    """Without a log level or debug mode, the app logs at INFO."""
    monkeypatch.setattr(settings, "log_level", "")
    monkeypatch.setattr(settings, "debug", False)
    assert app_log_level() == "INFO"


def test_third_party_loggers_are_quiet_even_in_debug(monkeypatch):
    """Debug mode must not turn driver chatter back on."""
    monkeypatch.setattr(settings, "log_level", "")
    monkeypatch.setattr(settings, "debug", True)
    config = build_logging_config(with_handlers=False)
    assert config["loggers"]["fanfaron"]["level"] == "DEBUG"
    assert config["loggers"]["aiosqlite"]["level"] == "WARNING"
    assert config["loggers"]["sqlalchemy.engine"]["level"] == "WARNING"


def test_third_party_logger_names_match_installed_modules():
    """A name nothing logs under silences nothing.

    The entries used to read httpx and httpcore while the installed packages
    were httpx2 and httpcore2, so the levels applied to loggers that never
    existed — quietly, since setting a level on an unused name is legal.
    """
    for name in observability._THIRD_PARTY_LEVELS:
        assert importlib.util.find_spec(name) is not None, name


def test_sql_echo_raises_the_engine_logger(monkeypatch):
    """SQL echo makes the SQLAlchemy engine log at INFO."""
    monkeypatch.setattr(settings, "sql_echo", True)
    config = build_logging_config(with_handlers=False)
    assert config["loggers"]["sqlalchemy.engine"]["level"] == "INFO"


def test_config_without_handlers_leaves_them_to_the_host(monkeypatch):
    """The Dramatiq CLI owns the worker's handlers; we only set levels."""
    monkeypatch.setattr(settings, "log_level", "info")
    config = build_logging_config(with_handlers=False)
    assert "handlers" not in config
    assert "root" not in config
    assert config["disable_existing_loggers"] is False


def test_config_with_handlers_owns_the_root_logger(monkeypatch):
    """With handlers, the root logger writes to stderr at the app's level."""
    monkeypatch.setattr(settings, "log_level", "info")
    config = build_logging_config(with_handlers=True)
    assert config["root"] == {"handlers": ["console"], "level": "INFO"}
    assert config["handlers"]["console"]["stream"] == "ext://sys.stderr"


def test_configure_logging_applies_the_config(monkeypatch):
    """Configuring logging applies the built config, with aiosqlite at WARNING."""
    captured: dict = {}
    monkeypatch.setattr(logging.config, "dictConfig", captured.update)
    configure_logging(with_handlers=False)
    assert captured["loggers"]["aiosqlite"]["level"] == "WARNING"


def test_init_sentry_noop_without_dsn(monkeypatch):
    """Without a DSN, Sentry is not started."""
    monkeypatch.setattr(settings, "sentry_dsn", "")
    called = False

    def _fake_init(**_kwargs):
        nonlocal called
        called = True

    monkeypatch.setattr(observability.sentry_sdk, "init", _fake_init)
    init_sentry()
    assert called is False


def test_init_sentry_with_dsn(monkeypatch):
    """With a DSN, Sentry starts with the environment and release, and without user
    info."""
    monkeypatch.setattr(settings, "sentry_dsn", "https://x@o1.ingest.sentry.io/1")
    monkeypatch.setattr(settings, "sentry_environment", "production")
    monkeypatch.setattr(settings, "fanfaron_version", "b42fe1e7")
    captured: dict = {}
    monkeypatch.setattr(
        observability.sentry_sdk, "init", lambda **kw: captured.update(kw)
    )
    init_sentry()
    assert captured["dsn"].startswith("https://")
    assert captured["environment"] == "production"
    assert captured["release"] == "b42fe1e7"
    assert captured["data_collection"]["user_info"] is False


def test_init_sentry_installs_every_scrubbing_layer(monkeypatch):
    """The SDK collects more than we send: each layer narrows it."""
    monkeypatch.setattr(settings, "sentry_dsn", "https://x@o1.ingest.sentry.io/1")
    captured: dict = {}
    monkeypatch.setattr(
        observability.sentry_sdk, "init", lambda **kw: captured.update(kw)
    )
    init_sentry()
    collection = captured["data_collection"]
    # Outgoing bodies would carry an SMS: a phone number and a login code.
    assert collection["http_bodies"] == ["incoming_request"]
    assert collection["queues"] is False
    assert collection["database_query_data"] is False
    assert collection["stack_frame_variables"] == {"mode": "denylist"}
    assert collection["cookies"] == {"mode": "off"}
    assert captured["attach_stacktrace"] is False
    # SDK 3 enables neither: logged errors and failed tasks would be lost.
    assert [type(i) for i in captured["integrations"]] == [
        LoggingIntegration,
        DramatiqIntegration,
    ]
    assert captured["custom_repr"] is model_repr
    # A span goes through a hook of its own, and none is sampled today.
    assert captured["before_send"] is scrub_event
    assert captured["before_send_span"] is scrub_span


@pytest.fixture(autouse=True)
def _clear_secret_cache():
    """The secret list is cached, and these tests move the settings it reads."""
    secret_values.cache_clear()
    yield
    secret_values.cache_clear()


def test_model_repr_hides_every_field():
    """A `User` local is how an email and a calendar token reach a stack frame."""
    user = User(name="Jean", email="jean@example.org", phone="+33612345678")
    rendered = model_repr(user)
    assert rendered == f"<User id={user.id}>"
    assert user.email not in rendered
    assert user.calendar_token not in rendered


def test_model_repr_of_a_model_without_an_id():
    """A model without an id shows only its class name in Sentry."""

    class Payload(BaseModel):
        secret_field: str

    assert model_repr(Payload(secret_field="x")) == "<Payload>"


def test_model_repr_leaves_other_objects_to_sentry():
    """Objects that are not models keep the Sentry default."""
    assert model_repr({"a": 1}) is None


def test_secret_values_extracts_the_parsed_fcm_private_key(monkeypatch):
    """Parsing turns the literal \\n into newlines, so the setting no longer matches."""
    account = {"project_id": "p", "private_key": "-----BEGIN-----\nkeymaterial\n"}
    monkeypatch.setattr(settings, "fcm_service_account_json", json.dumps(account))
    assert account["private_key"] in secret_values()


def test_secret_values_tolerates_a_service_account_it_cannot_parse(monkeypatch):
    """A service account path that is not JSON does not hide the other secrets."""
    monkeypatch.setattr(settings, "fcm_service_account_json", "/etc/fcm.json")
    monkeypatch.setattr(settings, "smtp_password", "hunter2hunter2")
    assert "hunter2hunter2" in secret_values()


def test_secret_values_ignores_unset_and_tiny_settings(monkeypatch):
    """Empty and very short settings are not treated as secrets."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    monkeypatch.setattr(settings, "secret_key", "short")
    assert secret_values() == ()


def test_redact_replaces_secrets_and_contact_details(monkeypatch):
    """Redacting hides secrets, e-mails and phone numbers."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    monkeypatch.setattr(settings, "ovh_application_secret", "ovhsecretvalue")
    text = "POST by jean@example.org (+33612345678) with ovhsecretvalue"
    assert redact(text) == f"POST by {SCRUBBED} ({SCRUBBED}) with {SCRUBBED}"


def test_redact_hides_the_token_of_an_invitation_link():
    """Redacting hides the token of an invitation link and keeps the rest."""
    text = (
        "GET /api/invitations/link/Tok_1-x/redeem https://fanfaron.app/join/Tok_1-x?a=1"
    )
    assert redact(text) == (
        f"GET /api/invitations/link/{SCRUBBED}/redeem "
        f"https://fanfaron.app/join/{SCRUBBED}?a=1"
    )


def test_redact_hides_the_token_of_every_calendar_feed_url():
    """Redacting hides the token of every kind of calendar feed URL."""
    text = (
        "GET https://fanfaron.app/api/calendar/user/AbC_d-1.ics "
        "webcal://fanfaron.app/api/calendar/user/AbC_d-1/confirmed.ics "
        "/api/calendar/fanfare/XyZ9.ics?x=1 /api/calendar/public/Pub-2.ics"
    )
    assert redact(text) == (
        f"GET https://fanfaron.app/api/calendar/user/{SCRUBBED}.ics "
        f"webcal://fanfaron.app/api/calendar/user/{SCRUBBED}/confirmed.ics "
        f"/api/calendar/fanfare/{SCRUBBED}.ics?x=1 /api/calendar/public/{SCRUBBED}.ics"
    )


def _frame(module, **variables):
    return {"module": module, "vars": variables}


def _event_with_frames(*frames):
    return {"exception": {"values": [{"stacktrace": {"frames": list(frames)}}]}}


def test_scrub_event_drops_the_locals_of_credential_handling_modules():
    """`body`, `message` and `headers` are too common a name to deny globally."""
    event = _event_with_frames(
        _frame("fanfaron.services.sms", headers={"X-Ovh-Consumer": "ck"}),
        _frame("fanfaron.routers.events", event_count=3),
    )
    frames = scrub_event(event, {})["exception"]["values"][0]["stacktrace"]["frames"]
    assert "vars" not in frames[0]
    assert frames[1]["vars"] == {"event_count": 3}


def test_scrub_event_reaches_frames_carried_by_the_threads_interface():
    """Locals are also dropped from the frames of the threads part of an event."""
    event = {
        "threads": {
            "values": [
                {"stacktrace": {"frames": [_frame("fanfaron.services.otp", code="4")]}}
            ]
        }
    }
    frames = scrub_event(event, {})["threads"]["values"][0]["stacktrace"]["frames"]
    assert "vars" not in frames[0]


def test_scrub_event_survives_an_event_without_frames():
    """An event without frames comes out unchanged."""
    assert scrub_event({}, {}) == {}
    assert scrub_event({"exception": {"values": [{}]}}, {}) == {
        "exception": {"values": [{}]}
    }


def test_scrub_event_hides_denied_names_at_any_depth(monkeypatch):
    """SDK 3 filters the top-level locals only, and by substring."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    event = {
        "request": {"data": {"identifier": "x", "nested": {"Password": "p"}}},
        "extra": {"status_code": 403, "items": [{"code": "4839"}]},
    }
    scrubbed = scrub_event(event, {})
    assert scrubbed["request"]["data"] == {
        "identifier": SCRUBBED,
        "nested": {"Password": SCRUBBED},
    }
    assert scrubbed["extra"] == {"status_code": 403, "items": [{"code": SCRUBBED}]}


def test_scrub_span_hides_names_and_values(monkeypatch):
    """A span hides contact details in its name and sensitive attribute values."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    span = {
        "name": "GET /invite?to=jean@example.org",
        "attributes": {"token": "abcdef", "http.request.method": "GET"},
    }
    scrubbed = scrub_span(span, {})  # type: ignore[arg-type]
    assert scrubbed["name"] == f"GET /invite?to={SCRUBBED}"
    assert scrubbed["attributes"] == {
        "token": SCRUBBED,
        "http.request.method": "GET",
    }


def test_scrub_span_hides_names_inside_a_request_body(monkeypatch):
    """SDK 3 puts the body of a sampled request on its span as one JSON text."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    body = json.dumps({"identifier": "+33612345678", "code": "483920", "n": 2})
    span = {
        "name": "POST /api/auth/verify",
        "attributes": {
            "http.request.body.data": body,
            "note": "{not json",
            "count": 3,
        },
    }
    attributes = scrub_span(span, {})["attributes"]  # type: ignore[arg-type,typeddict-item]
    assert json.loads(attributes["http.request.body.data"]) == {
        "identifier": SCRUBBED,
        "code": SCRUBBED,
        "n": 2,
    }
    assert attributes["note"] == "{not json"
    assert attributes["count"] == 3


def test_scrub_event_walks_nested_structures_and_keeps_scalars(monkeypatch):
    """Scrubbing reaches nested lists and dicts, and keeps numbers and None."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    event = {
        "message": "hello jean@example.org",
        "extra": {"recipients": ["a@b.co"], "count": 2, "ok": None},
    }
    scrubbed = scrub_event(event, {})
    assert scrubbed["message"] == f"hello {SCRUBBED}"
    assert scrubbed["extra"] == {"recipients": [SCRUBBED], "count": 2, "ok": None}


class _CaptureTransport(Transport):
    """Keeps events in memory rather than sending them anywhere."""

    def __init__(self, events: list) -> None:
        super().__init__()
        self.events = events

    def capture_envelope(self, envelope: Envelope) -> None:
        self.events.append(envelope.get_event())


@pytest.fixture
def sentry_events(monkeypatch):
    """A real client, configured exactly as init_sentry configures production.

    Integrations are left out: they patch frameworks globally, and none of them
    takes part in the scrubbing under test.
    """
    real_init = sentry_sdk.init
    captured: dict = {}
    monkeypatch.setattr(
        observability.sentry_sdk, "init", lambda **kw: captured.update(kw)
    )
    monkeypatch.setattr(settings, "sentry_dsn", "https://x@example.invalid/1")
    init_sentry()

    events: list = []
    real_init(
        **captured,
        transport=_CaptureTransport(events),
        # Framework integrations patch globally and take no part in the
        # scrubbing. The logging one comes from init_sentry: it carries events,
        # and the services rely on it.
        default_integrations=False,
        auto_enabling_integrations=False,
    )
    yield events
    real_init(dsn="")


def test_a_real_event_keeps_its_locals_and_carries_nothing_private(
    sentry_events, monkeypatch
):
    """End to end, through the SDK: serializer, scrubber, custom_repr and hook."""
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    monkeypatch.setattr(settings, "ovh_application_secret", "ovhsecretvalue")
    secret_values.cache_clear()

    user = User(name="Jean", email="jean@example.org", phone="+33612345678")
    otp = OTPCode(
        identifier=user.email,
        code="483920",
        purpose=OTPPurpose.LOGIN,
        expires_at=datetime.now(UTC),
    )
    signature = "ovhsecretvalue"
    code = otp.code
    try:
        raise RuntimeError(f"delivery failed for {user.email}")
    except RuntimeError:
        sentry_sdk.capture_exception()

    payload = json.dumps(sentry_events)
    assert user.email not in payload
    assert user.phone not in payload
    assert user.calendar_token not in payload
    assert code not in payload
    assert signature not in payload
    # The locals are still there — that is the point of scrubbing rather than
    # switching include_local_variables off.
    assert "<User id=" in payload
    assert "<OTPCode id=" in payload


def test_a_log_message_naming_a_recipient_is_scrubbed_too(sentry_events, monkeypatch):
    """The services log who a delivery failed for, and that message becomes the event.

    No SDK option reaches it, which is why the hook works on strings rather than
    on names — and why those log lines can stay useful in journald.
    """
    for name in observability._SECRET_SETTINGS:
        monkeypatch.setattr(settings, name, "")

    secret_values.cache_clear()
    logger = logging.getLogger("fanfaron.test")
    try:
        raise RuntimeError("smtp refused")
    except RuntimeError:
        logger.exception("Failed to send email to jean@example.org")

    payload = json.dumps(sentry_events)
    assert "jean@example.org" not in payload
    assert "Failed to send email to [Filtered]" in payload


def test_a_warning_does_not_become_an_event(sentry_events):
    """A warning log is not sent to Sentry as an event."""
    logging.getLogger("fanfaron.test").warning("Retrying the delivery")
    assert sentry_events == []


def test_a_failed_task_is_one_event_named_after_its_actor(sentry_events):
    """The worker logs a failed task with its arguments in the text. The
    integration's event takes the place of that log, and Dramatiq's own frames
    keep no locals: they hold the message and its arguments."""
    broker = StubBroker()
    broker.add_middleware(AsyncIO())
    broker.emit_after("process_boot")

    @dramatiq.actor(broker=broker, max_retries=0)
    async def notify_left(name: str) -> None:
        raise RuntimeError("push refused")

    notify_left.send("Jean Dupont")
    worker = dramatiq.Worker(broker, worker_timeout=50)
    worker.start()
    broker.join(notify_left.queue_name, fail_fast=False)
    worker.join()
    worker.stop()

    [event] = sentry_events
    assert event["exception"]["values"][0]["mechanism"]["type"] == "dramatiq"
    assert event["transaction"] == "notify_left"
    # The worker's log line, "Failed to process message notify_left('Jean
    # Dupont')", is not the event.
    assert "logentry" not in event
    frames = event["exception"]["values"][0]["stacktrace"]["frames"]
    dramatiq_frames = [f for f in frames if f["module"].startswith("dramatiq.")]
    assert {f["module"] for f in dramatiq_frames} >= {
        "dramatiq.worker",
        "dramatiq.actor",
        "dramatiq.asyncio",
    }
    assert "Jean Dupont" not in json.dumps(dramatiq_frames)
