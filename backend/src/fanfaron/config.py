import os
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from fanfaron.i18n import Locale

_BACKEND_DIR = Path(__file__).resolve().parent.parent.parent

# Two directories, mirroring the two buckets production uses, rather than one
# for both. They are equally readable here — dev has no signature to check — so
# the split buys exactly one thing, and it is the thing that matters: a route
# that stores or serves a file through the wrong facade puts it in the wrong
# directory, where a test can see it. With a single directory that mistake is
# invisible locally and shows up only once deployed.
#
# The e2e workers each point them at a folder of their own, so their files stay
# out of the dev server's folders and go away with the run.
UPLOADS_DIR = Path(os.environ.get("UPLOADS_DIR", _BACKEND_DIR / "uploads"))
PRIVATE_UPLOADS_DIR = Path(
    os.environ.get("PRIVATE_UPLOADS_DIR", _BACKEND_DIR / "private-uploads")
)
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
PRIVATE_UPLOADS_DIR.mkdir(parents=True, exist_ok=True)


class Settings(BaseSettings):
    """Application settings."""

    model_config = SettingsConfigDict(
        # The tests run as the CI does: the developer's .env stays out of them.
        env_file=() if "PYTEST_VERSION" in os.environ else ("../.env", ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # App
    app_url: str = "https://fanfaron.app"
    debug: bool = False
    # In debug, mails are not sent. When this folder is set, their HTML version
    # is written there, to open in a browser. Off by default, so the e2e runs
    # do not fill a folder nobody reads.
    mail_preview_dir: Path | None = None
    log_level: str = ""
    # Log every SQL statement (the `sqlalchemy.engine` logger). Kept apart from
    # `debug`, which also drives fakeredis, mocked emails and cookie security.
    sql_echo: bool = False
    # The commit the image was built from, which /api/health and the Sentry
    # release report. Set by the Containerfile; empty outside an image.
    fanfaron_version: str = ""
    # Set by the test suite to use an in-memory Dramatiq broker.
    testing: bool = False
    # Maintenance kill-switch: when true, the API answers 503 on every route
    # except health checks and the admin (recovery access). The SPA detects the
    # X-Maintenance response header and shows a maintenance screen.
    maintenance_mode: bool = False
    # The oldest build of the app the API still serves: the timestamp of the
    # first build that works with it. An older app gets 426 and asks the user to
    # update. Empty serves every build. Raise it only when the API drops
    # something old apps still use.
    min_client_build: int | None = None
    # Whether any account may found a band before billing starts. When false,
    # only the accounts the operator flagged in the backoffice may, and the
    # operator can create a band for its board there. Creation opens to everyone
    # on the billing launch day anyway. Open by default so dev and the e2e suite
    # need nothing.
    band_creation_open: bool = True
    # The day billing starts. From then on a band is free for six months, then
    # read-only unless it has cover. Empty keeps every band covered, so dev, the
    # e2e suite and a deployment that has not launched billing see no change.
    billing_launch_date: date | None = None

    # CORS: cross-origin callers allowed to hit the API. The web app is served
    # same-origin (behind one domain) so needs no entry; these cover the
    # Capacitor mobile app (Android: https://localhost, iOS: capacitor://localhost).
    cors_origins: list[str] = ["https://localhost", "capacitor://localhost"]

    # Reverse-proxy IPs allowed to set X-Real-IP (the real client for OTP rate
    # limiting). Empty in dev (direct connections); set to nginx's address in prod.
    trusted_proxies: list[str] = []

    # Sentry error tracking. An empty DSN disables it (dev/test).
    sentry_dsn: str = ""
    sentry_environment: str = ""
    sentry_traces_sample_rate: float = 0.0

    # Database
    database_url: str = f"sqlite+aiosqlite:///{_BACKEND_DIR}/fanfaron.db"
    migration_lock_timeout: str = "5s"
    """How long a migration waits for a table lock on PostgreSQL. An ALTER waits
    for the transactions that use its table, and every query on that table then
    waits behind it. So give up after a few seconds rather than block the app.
    The migration fails, its transaction rolls back, and the deploy tries again.
    A migration in an `autocommit_block` stays applied, so it must be safe to
    run twice (`ADD VALUE IF NOT EXISTS`)."""

    # Activity feed: entries older than this are purged (by a scheduled job).
    activity_retention_days: int = 365

    # Grace period between a band asking to be deleted and being deleted for
    # good (by a scheduled job). The date the members are shown comes from here.
    fanfare_deletion_grace_days: int = 30

    # How many days the board can restore an event it deleted, before a
    # scheduled job erases it. The app announces the same number
    # (`EVENT_RESTORE_DAYS` in the frontend).
    event_restore_days: int = 7

    # Debounce window before a queued event state-change notification is emitted.
    event_notification_debounce_seconds: int = 30

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # SMTP
    smtp_host: str = "localhost"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = "noreply@fanfaron.app"
    contact_email: str = "contact@fanfaron.app"
    """Where people write to the team. Moderation notices are answered there."""

    # Push - FCM (Android/iOS)
    fcm_service_account_json: str = ""

    # Push - Web Push (VAPID)
    vapid_private_key: str = ""
    vapid_public_key: str = ""
    vapid_claim_email: str = "mailto:admin@fanfaron.app"

    # Phone
    default_phone_country: str = "FR"

    # Language of the texts sent to an account that has no language yet: one
    # created before the app saved it, until its owner opens the app again.
    default_user_locale: Locale = "fr"

    # Time zone of the dates sent to an account that has none yet, for the same
    # reason as the language above.
    default_user_timezone: str = "Europe/Paris"

    # OTP
    otp_ttl_minutes: int = 5
    otp_length: int = 6

    # OTP rate limiting (Redis-backed)
    otp_resend_base_cooldown_seconds: int = 30
    otp_resend_max_cooldown_seconds: int = 900
    otp_backoff_window_seconds: int = 3600
    otp_max_per_hour_email: int = 10
    otp_max_per_day_email: int = 30
    otp_max_per_hour_sms: int = 5
    otp_max_per_day_sms: int = 10
    otp_max_per_hour_ip: int = 30
    otp_verify_max_attempts: int = 5
    otp_verify_max_per_hour_ip: int = 30
    """Failed verifications one address may make in an hour, whatever the
    identifier. Bounds the attempts the per-identifier budget deliberately
    ignores, so guessing at an identifier with no code in flight is not free."""

    # Thumbnails
    thumbnail_render_cpu_seconds: int = 10
    """Processor time a single page render may use before its process is
    stopped. A legitimate engraved page draws in well under a second, and
    encoding the tallest one allowed (4 megapixels) measured 1.5 s; a page whose
    content stream was built to be slow measured 13.7 s. Processor time, not wall
    clock: a band uploading its whole library at once queues hundreds of renders,
    and on a busy machine a normal page waits longer than that for its turn."""
    thumbnail_render_timeout_seconds: float = 540.0
    """Wall clock after which a render that has not answered is killed anyway.
    Only a guard for a child that is stuck rather than working: the processor
    budget above is what bounds a hostile document. Generous because under the
    worker's CPU quota a render can be working and still slow, and under
    Dramatiq's own ten-minute limit on a message, which would retry it."""
    thumbnail_render_memory_mb: int = 1024
    """Address space a render may map. Sixfold headroom over the worst measured
    render, so a document has to be trying to reach it."""

    # Personal data exports per user per day. Low enough to have no abuse value,
    # high enough that a legitimate retry never hits it.
    export_max_per_day: int = 10

    # Invitations. The band caps let a whole fanfare be onboarded in one sitting;
    # the per-identifier one is what stops a single person from being invited
    # over and over — cancelling an invitation deletes it, so nothing else would
    # keep the same number from being notified again.
    invite_max_per_hour_fanfare: int = 30
    invite_max_per_day_fanfare: int = 100
    invite_max_per_day_identifier: int = 3

    # Demo bands. Each build makes a whole band, copies of the scores
    # included, so builds are capped. One left alone this many days is deleted.
    demo_builds_max_per_day: int = 5
    demo_lifetime_days: int = 30

    # The getting started card shows for this many days after a band is created.
    # Past that it no longer guides anyone, and a step the band never takes
    # would otherwise keep it around for good.
    getting_started_lifetime_days: int = 60

    # SMS delivery kill-switch: set to false to stop all SMS sends immediately
    # (OTP login by phone then returns 503). Emails keep working.
    sms_enabled: bool = True

    # Anti-pumping (SMS only): countries whose numbers may receive an SMS, as
    # ISO 3166-1 alpha-2 region codes. Resolved per-number via phonenumbers
    # (not prefix matching), so shared calling codes (+1, +44) disambiguate.
    # Widen to match the provider's reach, e.g. ["FR", "BE", "CH", "LU", "MC"].
    sms_allowed_regions: list[str] = ["FR"]
    # Circuit breaker on the provider bill, so it covers every SMS the app sends
    # rather than the login ones only. Consequence accepted: pumping invitations
    # can exhaust it and leave phone logins on 503 — emails keep working.
    sms_global_max_per_hour: int = 100
    sms_global_max_per_day: int = 500

    # SMS Retriever (Android)
    # 11-character hash from SmsRetriever.getAppSignature()
    sms_app_hash: str = ""

    # OVH SMS API. An empty application key falls back to mock mode (like SMTP).
    # Credentials come from an OVH API application + a consumer key (secrets).
    ovh_sms_endpoint: str = "https://eu.api.ovh.com/1.0"
    ovh_application_key: str = ""
    ovh_application_secret: str = ""
    ovh_consumer_key: str = ""
    ovh_sms_service_name: str = ""
    # Declared alphanumeric sender ID (OADC): <=11 alphanumeric chars, no
    # digits-only sender, registered with OVH (AF2M charter compliance).
    sms_sender: str = "FanfaronApp"

    # Mollie. A test key starts with "test_", a live key with "live_".
    mollie_api_key: str = ""
    mollie_api_url: str = "https://api.mollie.com"
    """In development, the fake Mollie at /fake-mollie on the backend."""
    fake_mollie_store: Path | None = None
    """Where the fake Mollie keeps its data, when not the default file. Each
    e2e worker has its own."""
    mollie_dashboard_url: str = ""
    """The organization's page on Mollie's dashboard, such as
    https://my.mollie.com/dashboard/org_123456. The backoffice links
    payments and customers there. Empty shows no link."""

    # Session
    session_ttl_days: int = 30

    # Invitation links: shareable join links expire after this many days.
    invitation_link_ttl_days: int = 7

    # Invitations sent to a person lapse after this many days, a board seat
    # sooner: a board needs its answer faster.
    invitation_ttl_days: int = 30
    board_invitation_ttl_days: int = 14

    # Uploads
    max_attachment_size: int = 10_485_760  # 10 MB
    # What a band may store in all: its parts and every attachment.
    band_storage_quota: int = 5 * 1024**3  # 5 GiB

    # Storage: "local" (dev/test — files on disk under UPLOADS_DIR) or "s3"
    # (prod — S3-compatible object storage, e.g. Garage).
    storage_backend: str = "local"
    # S3/Garage settings, used only when storage_backend == "s3".
    s3_endpoint_url: str = ""  # host WITHOUT protocol, e.g. "garage.internal:3900"
    s3_use_ssl: bool = True
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_public_bucket: str = ""
    s3_public_domain: str = ""  # served by nginx, e.g. "media.fanfaron.app"
    s3_private_bucket: str = ""
    # Host a browser reaches the S3 API on, for signing private-file URLs. A
    # signature covers the host it was made for, so a URL signed against
    # `s3_endpoint_url` — a container name on the pod network — is unusable
    # anywhere else. Empty outside production, where the endpoint is reachable.
    s3_signing_domain: str = ""  # e.g. "s3.fanfaron.app"

    # App secret (used for HMAC signatures)
    secret_key: str = "changeme"

    @field_validator("app_url")
    @classmethod
    def _app_url_has_a_host(cls, value: str) -> str:
        """Refuse an app URL without a scheme and a host."""
        if not urlsplit(value).hostname:
            raise ValueError("app_url needs a scheme and a host: https://fanfaron.app")

        return value

    @field_validator("min_client_build", mode="before")
    @classmethod
    def _no_minimum_when_empty(cls, value: object) -> object:
        """Read an empty MIN_CLIENT_BUILD as no minimum, as the docs say."""
        return None if value == "" else value

    @property
    def app_host(self) -> str:
        """The app's host name, as people see it in links and SMS."""
        return urlsplit(self.app_url).hostname or ""


settings = Settings()
