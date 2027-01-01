import re
import secrets
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from typing import Any, ClassVar
from uuid import UUID
from zoneinfo import ZoneInfo

from babel import Locale as BabelLocale
from babel.support import Translations
from email_validator import EmailNotValidError, validate_email
from fastapi import FastAPI
from markupsafe import Markup
from redis.asyncio import Redis
from sqladmin import Admin, BaseView, ModelView, action, expose
from sqladmin import i18n as sqladmin_i18n
from sqladmin.authentication import login_required
from sqladmin.exceptions import ModelValidationError
from sqladmin.fields import TimezoneAwareDateTimeField
from sqladmin.formatters import BASE_FORMATTERS
from sqladmin.forms import ModelConverter, converts
from sqladmin.i18n import I18nConfig, gettext, lazy_gettext, ngettext
from sqladmin.models import ModelViewMeta
from sqlalchemy import Select, String, cast, false, func, inspect, or_
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.orm import (
    ColumnProperty,
    InstrumentedAttribute,
    Mapper,
    Session,
    selectinload,
)
from sqlalchemy.orm.interfaces import ORMOption
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.staticfiles import StaticFiles
from wtforms import IntegerField

from fanfaron.admin_format import (
    day,
    day_and_time,
    days_ago,
    days_left,
    euros,
    file_size,
    long_day,
    percent,
)
from fanfaron.admin_labels import COLUMN_LABELS
from fanfaron.backoffice_text import BackofficeError
from fanfaron.config import settings
from fanfaron.database import async_session
from fanfaron.hidden_events import WITH_HIDDEN_EVENTS
from fanfaron.i18n import LOCALES_DIR, SUPPORTED_LOCALES, negotiate_locale
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    Attendance,
    BandCover,
    BillingProfile,
    ClientVersion,
    CoverSource,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    Expense,
    ExpenseAttachment,
    Fanfare,
    Instrument,
    Invitation,
    Invoice,
    Mandate,
    Musician,
    OTPCode,
    Part,
    Payment,
    Piece,
    PieceAttachment,
    Pupitre,
    Rhythm,
    Setlist,
    Subscription,
    SubscriptionAmount,
    TermsAcceptance,
    User,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import billing_notices
from fanfaron.services.adoption import DEFAULT_PERIOD, PERIODS, adoption_page
from fanfaron.services.backoffice import (
    BUILDS_SHOWN,
    adoption,
    band_covers,
    bandless_accounts,
    bands_being_deleted,
    billing_alerts,
    is_quiet,
    new_bands_with_steps_left,
    search,
    seen_builds,
    waiting_board_invitations,
)
from fanfaron.services.bands import (
    BoardContactsError,
    BoardInvitations,
    creation_open_to_all,
    found_band_for_board,
    invite_board,
    parse_board_contacts,
)
from fanfaron.services.billing import (
    GRACE,
    PriceError,
    announce_price,
    end_for_band_deletion,
    overview,
    price_list,
    remove_price,
    schedule_price,
)
from fanfaron.services.client_version import Client, is_outdated
from fanfaron.services.cover import (
    CoverError,
    active_covers,
    cover_from,
    free_period_end,
    launched,
    offer_months,
    offer_without_end,
    revoke,
)
from fanfaron.services.deletion import purge_fanfare
from fanfaron.services.email import Mail, send_mail
from fanfaron.services.event_deletion import delete_event_rows
from fanfaron.services.identifier import InvalidIdentifierError, normalize_identifier
from fanfaron.services.mail_samples import SAMPLES
from fanfaron.services.moderation import (
    lift_suspension,
    remove_avatar,
    remove_logo,
    suspend_account,
    suspension_impact,
)
from fanfaron.services.moderation_notices import (
    Decision,
    Ground,
    Measure,
    Origin,
    board_members,
    send_notice,
)
from fanfaron.services.notification_kinds import (
    KINDS,
    NotificationCategory,
    NotificationKind,
)
from fanfaron.services.notification_samples import BAND as SAMPLE_BAND
from fanfaron.services.notification_samples import SAMPLES as NOTIFICATION_SAMPLES
from fanfaron.services.notifications import recipient_locale, render_body
from fanfaron.services.pieces import delete_piece_rows, drop_unused_other_instruments
from fanfaron.services.search import holds
from fanfaron.services.storage import private_files
from fanfaron.services.storage_quota import (
    GIB,
    band_quota,
    band_storage,
    storage_overview,
)
from fanfaron.services.thumbnails import delete_private_files
from fanfaron.team_time import PARIS

TEMPLATES_DIR = Path(__file__).parent / "admin_templates"
BRAND_DIR = Path(__file__).parent / "admin_static"
"""The app icon, a copy of the frontend's: the backend serves it in dev too."""
ICON_URL = "/admin/brand/icon.svg"
FORM_TOKEN_TTL_SECONDS = 24 * 3600
ADMIN_DOMAIN = "admin"
"""The catalog of the backoffice texts, next to the app's."""
ADMIN_LOCALES = ("fr",)
"""The languages the backoffice texts are translated into."""


# Columns only the app or a backoffice action writes, which no form shows:
# secrets, the state of a change waiting to be notified, when someone last saw
# or closed something, who was invited and when a claim was settled, files
# stored under a generated name, the demo's bookkeeping, and a suspension.
APP_ONLY_COLUMNS = (
    "created_at",
    "updated_at",
    "calendar_token",
    "public_calendar_token",
    "notified_complete",
    "last_activity_seen_at",
    "getting_started_closed_at",
    "decided_at",
    "avatar",
    "logo",
    "demo_fanfare_id",
    "demo_opened_at",
    "suspended_at",
    "suspension_reason",
)
# Set when the row is created, then shared in links that must keep working.
FIXED_AFTER_CREATION = ("slug",)


def add_backoffice_translations() -> None:
    """Add the backoffice's own texts to sqladmin's catalogs.

    sqladmin only reads its own catalogs. Merging ours into them is a stopgap
    until it can take catalogs from the app.
    """
    for locale in ADMIN_LOCALES:
        ours = Translations.load(LOCALES_DIR, [locale], domain=ADMIN_DOMAIN)
        theirs = sqladmin_i18n.translations[locale]
        if not (isinstance(ours, Translations) and isinstance(theirs, Translations)):
            raise RuntimeError(
                f"No compiled backoffice translations for {locale}: "
                "run `just i18n-compile`"
            )

        theirs.merge(ours)


class BackofficeConverter(ModelConverter):
    """Form fields that show and read the app's datetimes at Paris time."""

    # WTForms has no type hints, which makes sqladmin's decorator untyped.
    @converts("fanfaron.models.types.TZDateTime")  # type: ignore[untyped-decorator]
    def conv_tz_datetime(  # sqladmin passes each argument by name
        self,
        model: type,  # noqa: ARG002
        prop: ColumnProperty[Any],  # noqa: ARG002
        kwargs: dict[str, Any],
    ) -> Any:
        """A datetime typed and shown at Paris time, stored in UTC."""
        return TimezoneAwareDateTimeField(display_timezone=PARIS, **kwargs)

    @converts("Float")  # type: ignore[untyped-decorator]
    def conv_float(
        self, model: type, prop: ColumnProperty[Any], kwargs: dict[str, Any]
    ) -> Any:
        """A float, as sqladmin shows any number. Since SQLAlchemy 2.1, Float is
        no longer a Numeric, the type sqladmin looks for."""
        return self.conv_decimal(model, prop, kwargs)


# WTForms has no type hints, which makes its fields untyped classes.
class GigabytesField(IntegerField):  # type: ignore[misc]
    """A size typed in whole gigabytes and stored in bytes."""

    data: int | None

    def _value(self) -> str:
        """What was typed, or the size in gigabytes."""
        if self.raw_data:
            return str(self.raw_data[0])

        if self.data is None:
            return ""

        return str(self.data // GIB)

    def process_formdata(self, valuelist: list[Any]) -> None:
        """Read whole gigabytes, 1 or more, as bytes. A form without the field
        keeps the band's quota."""
        if not valuelist:
            return

        self.data = None
        try:
            gigabytes = int(valuelist[0])
        except ValueError:
            raise ValueError(gettext("Type a whole number of GB, 1 or more.")) from None

        if gigabytes < 1:
            raise ValueError(gettext("Type a whole number of GB, 1 or more."))

        self.data = gigabytes * GIB


def _as_uuid(term: str) -> UUID | None:
    """The id a search term gives, if it is one."""
    try:
        return UUID(term.strip())
    except ValueError:
        return None


class _BackofficeViewMeta(ModelViewMeta):
    """Add the id to the searchable columns of a list whose rows have one, once
    sqladmin has set the list's model. A list with no other searchable column
    gets a search box for it."""

    def __new__(
        mcs, name: str, bases: tuple[type, ...], attrs: dict[str, Any], **kwargs: Any
    ) -> type[ModelView]:
        cls: type[ModelView] = super().__new__(mcs, name, bases, attrs, **kwargs)
        identifier = getattr(kwargs.get("model"), "id", None)
        if identifier is not None:
            cls.column_searchable_list = [*cls.column_searchable_list, identifier]

        return cls


class BackofficeView(ModelView, metaclass=_BackofficeViewMeta):
    """A list of the backoffice, with readable column labels. Its search ignores
    accents and case, and finds a row by its id."""

    form_converter = BackofficeConverter
    # The lists and the details show a datetime at Paris time, as the forms.
    column_type_formatters = BASE_FORMATTERS | {datetime: day_and_time}

    def __init_subclass__(cls) -> None:
        """Add the shared column labels, the view's own taking precedence, and
        leave the app-only columns out of the forms."""
        super().__init_subclass__()
        cls.form_excluded_columns = [*cls.form_excluded_columns, *APP_ONLY_COLUMNS]
        shared: dict[str | InstrumentedAttribute[Any], str] = dict(
            COLUMN_LABELS.items()
        )
        cls.column_labels = shared | cls.column_labels

    def search_query(self, stmt: Select[Any], term: str) -> Select[Any]:
        """The rows where a searchable column holds the term, or whose id is
        the term.

        Built as sqladmin builds it, with an accent-blind match: “eloi” finds
        Éloi. The id must be given whole.
        """
        expressions = []
        joined_paths: set[str] = set()
        identifier = _as_uuid(term)
        for field in self._search_fields:
            stmt, model = self._join_relationship_paths(stmt, field, joined_paths)
            attribute = getattr(model, field.split(".")[-1])
            if field != "id":
                expressions.append(holds(cast(attribute, String), term))
            elif identifier is not None:
                expressions.append(attribute == identifier)

        return stmt.filter(or_(false(), *expressions))

    def list_query(self, request: Request) -> Select[Any]:
        """The rows, with what the labels of the related rows they list show."""
        listed = [str(getattr(column, "key", column)) for column in self.column_list]
        return super().list_query(request).options(*self._label_loads(listed))

    def details_query(self, request: Request) -> Select[Any]:
        """The row, with what the labels of its related rows show."""
        mapper: Mapper[Any] = inspect(self.model)
        relations = list(mapper.relationships.keys())
        return super().details_query(request).options(*self._label_loads(relations))

    def _label_loads(self, names: Iterable[str]) -> list[Any]:
        """Load what the labels of the related rows read, for each relation."""
        mapper: Mapper[Any] = inspect(self.model)
        relationships = mapper.relationships
        loads = []
        for name in names:
            if name not in relationships:
                continue

            target = relationships[name].mapper.class_
            for path in getattr(target, "LABEL_RELATIONS", ()):
                load = selectinload(getattr(self.model, name))
                owner = target
                for step in path.split("."):
                    attribute = getattr(owner, step)
                    load = load.selectinload(attribute)
                    owner = attribute.property.mapper.class_

                loads.append(load)

        return loads


class FileOwnerView(BackofficeView):
    """A list whose rows own stored files. Deleting a row deletes its files
    too, once the deletion is committed. A row that is itself a file owns it."""

    # What delete_rows reads, loaded with the row.
    delete_options: ClassVar[Sequence[ORMOption]] = ()

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the row, without committing. Returns its private files."""
        await session.delete(row)
        return [row.filename]

    async def delete_model(self, _request: Request, pk: Any) -> None:
        """Delete the row, then its files once that is committed. A row
        pointing at a file already gone breaks a page."""
        async with self.session_maker() as session:
            row = await session.get(self.model, UUID(pk), options=self.delete_options)
            files = await self.delete_rows(session, row)
            await session.commit()

        await delete_private_files(files)


# The relations a form offers are searched as one types. A plain select would
# load the whole table, and its labels cannot load what they show: sqladmin
# runs a bare `select(model)` for it (see backend/UPSTREAM.md). Forms offer only
# the relations whose labels are clear without their own relations. Demo bands
# and their made-up accounts are left out of the results, as everywhere else in
# the backoffice. The saved value is not checked against them.
SEARCH_BANDS = {
    "fields": ("name", "slug"),
    "order_by": "name",
    "where": col(Fanfare.demo_owner_id).is_(None),
}
SEARCH_ACCOUNTS = {
    "fields": ("name", "email", "phone"),
    "order_by": "name",
    "where": col(User.demo_fanfare_id).is_(None),
}


def own_columns(model: type) -> list[str]:
    """The fields of an edit form: the row's own columns, no relation, and
    nothing fixed once the row exists.

    What ties a row to a band, an event or an account is set when the row is
    created. Moving it would leave its other relations behind, such as the
    instrument of a pupitre in the old band.
    """
    mapper: Mapper[Any] = inspect(model)
    return [
        column.key
        for column in mapper.column_attrs
        if column.key not in FIXED_AFTER_CREATION
    ]


class UserAdmin(BackofficeView, model=User):
    column_list = [
        User.id,
        User.name,
        User.email,
        User.phone,
        User.can_create_bands,
        User.can_bulk_invite,
        User.suspended_at,
        User.created_at,
    ]
    column_searchable_list = [User.name, User.email, User.phone]
    column_sortable_list = [User.id, User.name, User.suspended_at, User.created_at]
    column_default_sort = [(User.created_at, True)]
    form_excluded_columns = [User.musicians, User.push_subscriptions]
    form_widget_args = {"email": {"type": "email"}, "phone": {"type": "tel"}}
    can_create = True
    can_edit = True
    form_edit_rules = own_columns(User)
    # Closing an account in the app keeps the bands' announcements and claims.
    can_delete = False
    can_view_details = True
    name = lazy_gettext("User")
    name_plural = lazy_gettext("Users")
    icon = "fa-solid fa-users"
    category = lazy_gettext("Accounts")

    async def on_model_change(
        self,
        data: dict[str, Any],
        model: User,
        _is_created: bool,
        _request: Request,
        _session: Session | AsyncSession | None = None,
    ) -> None:
        """Stores the email and the phone as the app does, so the person can
        sign in with them. An empty field stores nothing. A value left as it
        was is kept, such as the made-up address of a demo musician."""
        for key, message in (
            ("email", gettext("This email address is not valid.")),
            ("phone", gettext("This phone number is not valid.")),
        ):
            if key not in data or data[key] == getattr(model, key):
                continue

            value = (data[key] or "").strip()
            if not value:
                data[key] = None
                continue

            # normalize_identifier tells the two apart by the "@".
            if ("@" in value) != (key == "email"):
                raise ModelValidationError(**{key: message})

            try:
                data[key] = normalize_identifier(value)
            except InvalidIdentifierError:
                raise ModelValidationError(**{key: message}) from None

    # The made-up musicians of demo bands are left out: 15 per demo would bury
    # the real accounts. The list's total is counted on this query too.
    def list_query(self, request: Request) -> Select[Any]:
        """The accounts of real people."""
        return super().list_query(request).where(col(User.demo_fanfare_id).is_(None))

    def count_query(self, request: Request) -> Select[Any]:
        """How many accounts of real people there are."""
        return super().count_query(request).where(col(User.demo_fanfare_id).is_(None))

    @action(
        name="remove-avatar", label=lazy_gettext("Remove the photo"), add_in_list=False
    )
    async def remove_avatar_action(self, request: Request) -> Response:
        """Open the form that asks for the reasons."""
        return _to_moderation(request, "avatar", user=request.query_params["pks"])

    @action(name="suspend", label=lazy_gettext("Suspend"), add_in_list=False)
    async def suspend_action(self, request: Request) -> Response:
        """Open the form that asks for the reasons."""
        return _to_moderation(request, "suspension", user=request.query_params["pks"])

    @action(
        name="moderation-notice",
        label=lazy_gettext("Send a moderation notice"),
        add_in_list=False,
    )
    async def notice_action(self, request: Request) -> Response:
        """Open the form that tells the person of a content removed or
        changed."""
        return _to_moderation(request, "content", user=request.query_params["pks"])

    @action(
        name="lift-suspension",
        label=lazy_gettext("Lift the suspension"),
        confirmation_message=lazy_gettext(
            "Lift the suspension? The person can sign in again."
        ),
        add_in_list=False,
        method="POST",
    )
    async def lift_suspension_action(self, request: Request) -> Response:
        """Let the account sign in again."""
        async with self.session_maker() as session:
            user = await session.get_one(User, UUID(request.query_params["pks"]))
            await lift_suspension(session, user)

        return _back_to_details(request, self.identity)


def _to_moderation(request: Request, measure: str, **target: str) -> Response:
    """To the moderation form of that measure, for an account or a band."""
    url = request.url_for("admin:view-moderation")
    return RedirectResponse(
        url.include_query_params(measure=measure, **target), status_code=303
    )


def _back_to_details(request: Request, identity: str) -> Response:
    """Back to the page of the row an action was run on."""
    url = request.url_for(
        "admin:details", identity=identity, pk=request.query_params["pks"]
    )
    return RedirectResponse(url, status_code=303)


def _real_bands() -> SelectOfScalar[Fanfare]:
    """The bands an operator acts on, by name: demo bands left out."""
    return (
        select(Fanfare)
        .where(col(Fanfare.demo_owner_id).is_(None))
        .order_by(Fanfare.name)
    )


def _storage_quota(model: Fanfare, _attribute: str) -> str:
    """The band's quota, saying when it is the one every band has."""
    if model.storage_quota is None:
        return gettext("%(size)s, as every band") % {
            "size": file_size(band_quota(model))
        }

    return file_size(model.storage_quota)


class FanfareAdmin(BackofficeView, model=Fanfare):
    column_list = [
        Fanfare.id,
        Fanfare.name,
        Fanfare.tagline,
        Fanfare.logo,
        Fanfare.slug,
        Fanfare.created_at,
        Fanfare.demo_owner_id,
    ]
    column_searchable_list = [Fanfare.name, Fanfare.slug, Fanfare.tagline]
    column_sortable_list = [Fanfare.id, Fanfare.name, Fanfare.created_at]
    column_default_sort = [(Fanfare.created_at, True)]
    form_excluded_columns = [
        "musicians",
        "instruments",
        "pupitres",
        "events",
        "announcements",
        "created_at",
        "updated_at",
    ]
    form_overrides = {"storage_quota": GigabytesField}
    form_args = {
        "storage_quota": {
            "description": lazy_gettext(
                "In GB. Leave empty for the quota every band has."
            )
        }
    }
    form_widget_args = {"storage_quota": {"min": 1, "step": 1}}
    column_formatters_detail = {Fanfare.storage_quota: _storage_quota}
    details_template = "sqladmin/fanfare_details.html"
    can_create = True
    can_edit = True
    form_edit_rules = own_columns(Fanfare)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Fanfare")
    name_plural = lazy_gettext("Fanfares")
    icon = "fa-solid fa-music"
    category = lazy_gettext("Bands")

    async def details_context(self, request: Request) -> dict[str, Any]:
        """What the band stores, against its quota."""
        async with async_session() as session:
            fanfare = await session.get_one(Fanfare, UUID(request.path_params["pk"]))
            storage = await band_storage(session, fanfare)

        return {"storage": storage, "file_size": file_size, "percent": percent}

    async def delete_model(self, _request: Request, pk: Any) -> None:
        """Purge the band as its scheduled deletion does: its rows, its files,
        its logo and the second band of a demo. Its subscription ends first, as
        when the board asks for the deletion."""
        async with self.session_maker() as session:
            fanfare = await session.get_one(Fanfare, UUID(pk))
            await end_for_band_deletion(session, fanfare, datetime.now(UTC))
            await purge_fanfare(session, fanfare)

    @action(
        name="remove-logo", label=lazy_gettext("Remove the logo"), add_in_list=False
    )
    async def remove_logo_action(self, request: Request) -> Response:
        """Open the form that asks for the reasons."""
        return _to_moderation(request, "logo", fanfare=request.query_params["pks"])

    @action(
        name="moderation-notice",
        label=lazy_gettext("Send a moderation notice"),
        add_in_list=False,
    )
    async def notice_action(self, request: Request) -> Response:
        """Open the form that tells the board of a content removed or
        changed."""
        return _to_moderation(request, "content", fanfare=request.query_params["pks"])


class MusicianAdmin(BackofficeView, model=Musician):
    column_list = [
        Musician.id,
        Musician.user,
        Musician.fanfare,
        Musician.role,
        Musician.primary_instrument,
        Musician.created_at,
    ]
    column_searchable_list = []
    column_sortable_list = [
        Musician.id,
        Musician.role,
        Musician.created_at,
    ]
    column_default_sort = [(Musician.created_at, True)]
    form_excluded_columns = [
        Musician.attendances,
        Musician.primary_instrument,
        Musician.event_organizers,
        Musician.announcements,
        Musician.notification_preference,
        Musician.announcement_read_receipts,
        Musician.expenses,
    ]
    form_ajax_refs = {"user": SEARCH_ACCOUNTS, "fanfare": SEARCH_BANDS}
    can_create = True
    can_edit = True
    form_edit_rules = own_columns(Musician)
    # Leaving a band in the app keeps the musician's announcements and claims.
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Musician")
    name_plural = lazy_gettext("Musicians")
    icon = "fa-solid fa-user"
    category = lazy_gettext("Bands")


class InvitationAdmin(BackofficeView, model=Invitation):
    """Read only: an invitation is answered in the app, by the person invited."""

    column_list = [
        Invitation.fanfare,
        Invitation.identifier,
        Invitation.kind,
        Invitation.role,
        Invitation.invited_by,
        Invitation.created_at,
        Invitation.expires_at,
        Invitation.resolved_at,
        Invitation.outcome,
    ]
    column_labels = {Invitation.created_at: "Invited"}
    column_sortable_list = [
        Invitation.role,
        Invitation.created_at,
        Invitation.expires_at,
        Invitation.resolved_at,
        Invitation.outcome,
    ]
    column_default_sort = [(Invitation.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Invitation")
    name_plural = lazy_gettext("Invitations")
    icon = "fa-solid fa-envelope-open-text"
    category = lazy_gettext("Bands")


class InstrumentAdmin(BackofficeView, model=Instrument):
    column_list = [
        Instrument.id,
        Instrument.kind,
        Instrument.fanfare,
        Instrument.created_at,
    ]
    column_searchable_list = [Instrument.kind]
    column_sortable_list = [Instrument.id, Instrument.kind, Instrument.created_at]
    column_default_sort = [(Instrument.kind, False)]
    form_excluded_columns = [Instrument.pupitres, Instrument.musicians]
    form_ajax_refs = {"fanfare": SEARCH_BANDS}
    can_create = True
    can_edit = True
    form_edit_rules = own_columns(Instrument)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Instrument")
    name_plural = lazy_gettext("Instruments")
    icon = "fa-solid fa-music"
    category = lazy_gettext("Bands")


class PupitreAdmin(BackofficeView, model=Pupitre):
    column_list = [
        Pupitre.id,
        Pupitre.fanfare,
        Pupitre.instrument,
        Pupitre.minimum_required,
        Pupitre.created_at,
    ]
    column_sortable_list = [Pupitre.id, Pupitre.minimum_required, Pupitre.created_at]
    column_default_sort = [(Pupitre.id, False)]
    form_excluded_columns = [Pupitre.fanfare, Pupitre.instrument]
    can_create = False
    can_edit = True
    form_edit_rules = own_columns(Pupitre)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Pupitre")
    name_plural = lazy_gettext("Pupitres")
    icon = "fa-solid fa-layer-group"
    category = lazy_gettext("Bands")


def _event_date(model: Event, attribute: str) -> str:
    """A date of an event: its day when it lasts all day, else its day and
    hour."""
    moment: datetime | None = getattr(model, attribute)
    if moment is None:
        return ""

    if model.all_day:
        return day(moment.date())

    return day_and_time(moment)


class EventAdmin(FileOwnerView, model=Event):
    column_list = [
        Event.id,
        Event.name,
        Event.event_type,
        Event.start_date,
        Event.all_day,
        Event.location,
        Event.fanfare,
        Event.is_draft,
        Event.deleted_at,
    ]
    column_searchable_list = [Event.name, Event.location]
    column_sortable_list = [
        Event.id,
        Event.name,
        Event.start_date,
        Event.created_at,
    ]
    column_default_sort = [(Event.start_date, True)]
    form_excluded_columns = [
        Event.attendances,
        Event.attachments,
        # The code is made with the row. Changing it breaks the links sent.
        Event.share_code,
        # The app deletes and restores an event with its claims and notices.
        Event.deleted_at,
        # The app publishes a draft, and tells the band.
        Event.is_draft,
        Event.organizers,
        Event.expenses,
        Event.setlist_links,
        # The app's event form puts an event in a group, and drops the group
        # it leaves empty.
        Event.group,
    ]
    form_ajax_refs = {"fanfare": SEARCH_BANDS}
    can_create = True
    can_edit = True
    form_edit_rules = own_columns(Event)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Event")
    name_plural = lazy_gettext("Events")
    icon = "fa-solid fa-calendar"
    category = lazy_gettext("Agenda")
    column_formatters = {Event.start_date: _event_date, Event.end_date: _event_date}
    column_formatters_detail = column_formatters

    async def on_model_change(
        self,
        data: dict[str, Any],
        _model: Event,
        _is_created: bool,
        _request: Request,
        _session: Session | AsyncSession | None = None,
    ) -> None:
        """An all-day event keeps the days typed. The app stores them at
        00:00 UTC, which the form shows as Paris time."""
        if not data.get("all_day"):
            return

        for key in ("start_date", "end_date"):
            if data.get(key) is not None:
                data[key] = datetime.combine(data[key].date(), time(), UTC)

    delete_options = (selectinload(Event.attachments), selectinload(Event.group))

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Erase the event at once, without its notices. Returns its files and
        those of the group it empties."""
        return await delete_event_rows(session, row)


class AttendanceAdmin(BackofficeView, model=Attendance):
    column_list = [
        Attendance.id,
        Attendance.event,
        Attendance.musician,
        Attendance.status,
        Attendance.alternate_instrument,
        Attendance.created_at,
    ]
    column_sortable_list = [
        Attendance.id,
        Attendance.status,
        Attendance.created_at,
    ]
    column_default_sort = [(Attendance.created_at, True)]
    form_excluded_columns = [
        Attendance.event,
        Attendance.musician,
        Attendance.alternate_instrument,
    ]
    can_create = False
    can_edit = True
    form_edit_rules = own_columns(Attendance)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Attendance")
    name_plural = lazy_gettext("Attendances")
    icon = "fa-solid fa-check-circle"
    category = lazy_gettext("Agenda")


class OTPCodeAdmin(BackofficeView, model=OTPCode):
    column_list = [
        OTPCode.id,
        OTPCode.identifier,
        OTPCode.code,
        OTPCode.purpose,
        OTPCode.expires_at,
        OTPCode.created_at,
    ]
    column_searchable_list = [OTPCode.identifier]
    column_sortable_list = [OTPCode.id, OTPCode.expires_at, OTPCode.created_at]
    column_default_sort = [(OTPCode.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("OTP Code")
    name_plural = lazy_gettext("OTP Codes")
    icon = "fa-solid fa-key"
    category = lazy_gettext("Accounts")


def build_date(build: str) -> str:
    """A web build as the date it was made, or as it came if it is no date."""
    if not build.isdigit():
        return build

    try:
        made = datetime.fromtimestamp(int(build) / 1000, UTC)
    except OverflowError, ValueError, OSError:
        return build

    return day_and_time(made)


def _build_date(model: ClientVersion, _attribute: str) -> str:
    """The build of a row of the list, as a date when it is one."""
    return build_date(model.build)


class ClientVersionAdmin(BackofficeView, model=ClientVersion):
    column_list = [
        ClientVersion.user,
        ClientVersion.platform,
        ClientVersion.build,
        ClientVersion.native_build,
        ClientVersion.created_at,
        ClientVersion.updated_at,
    ]
    column_labels = {
        ClientVersion.created_at: "First seen",
        ClientVersion.updated_at: "Last seen",
    }
    column_sortable_list = [
        ClientVersion.platform,
        ClientVersion.build,
        ClientVersion.updated_at,
    ]
    column_default_sort = [(ClientVersion.build, False)]
    column_formatters = {ClientVersion.build: _build_date}
    column_formatters_detail = {ClientVersion.build: _build_date}
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("App version")
    name_plural = lazy_gettext("App versions")
    icon = "fa-solid fa-mobile-screen"
    category = lazy_gettext("App")


class ExpenseAdmin(FileOwnerView, model=Expense):
    column_list = [
        Expense.id,
        Expense.amount,
        Expense.status,
        Expense.event,
        Expense.musician,
        Expense.created_at,
    ]
    column_searchable_list = [Expense.comment]
    column_sortable_list = [
        Expense.id,
        Expense.amount,
        Expense.status,
        Expense.created_at,
    ]
    column_default_sort = [(Expense.created_at, True)]
    form_excluded_columns = [
        Expense.attachments,
        Expense.event,
        Expense.category,
        Expense.musician,
    ]
    can_create = False
    can_edit = True
    form_edit_rules = own_columns(Expense)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Expense")
    name_plural = lazy_gettext("Expenses")
    icon = "fa-solid fa-receipt"
    category = lazy_gettext("Expenses")
    delete_options = (selectinload(Expense.attachments),)

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the row, without committing. Returns its attachments."""
        await session.delete(row)
        return [attachment.filename for attachment in row.attachments]


class ExpenseAttachmentAdmin(FileOwnerView, model=ExpenseAttachment):
    column_list = [
        ExpenseAttachment.id,
        ExpenseAttachment.original_name,
        ExpenseAttachment.content_type,
        ExpenseAttachment.expense,
        ExpenseAttachment.created_at,
    ]
    column_sortable_list = [
        ExpenseAttachment.id,
        ExpenseAttachment.created_at,
    ]
    column_default_sort = [(ExpenseAttachment.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Expense Attachment")
    name_plural = lazy_gettext("Expense Attachments")
    icon = "fa-solid fa-paperclip"
    category = lazy_gettext("Expenses")


class AnnouncementAdmin(FileOwnerView, model=Announcement):
    column_list = [
        Announcement.id,
        Announcement.title,
        Announcement.fanfare,
        Announcement.author,
        Announcement.created_at,
    ]
    column_searchable_list = [Announcement.title, Announcement.content]
    column_sortable_list = [
        Announcement.id,
        Announcement.title,
        Announcement.created_at,
    ]
    column_default_sort = [(Announcement.created_at, True)]
    form_excluded_columns = [
        Announcement.read_receipts,
        Announcement.attachments,
        # The code is made with the row. Changing it breaks the links sent.
        Announcement.share_code,
        Announcement.fanfare,
        Announcement.author,
    ]
    can_create = False
    can_edit = True
    form_edit_rules = own_columns(Announcement)
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Announcement")
    name_plural = lazy_gettext("Announcements")
    icon = "fa-solid fa-bullhorn"
    category = lazy_gettext("Announcements")
    delete_options = (selectinload(Announcement.attachments),)

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the row, without committing. Returns its attachments."""
        await session.delete(row)
        return [attachment.filename for attachment in row.attachments]


class AnnouncementAttachmentAdmin(FileOwnerView, model=AnnouncementAttachment):
    column_list = [
        AnnouncementAttachment.id,
        AnnouncementAttachment.original_name,
        AnnouncementAttachment.content_type,
        AnnouncementAttachment.announcement,
        AnnouncementAttachment.created_at,
    ]
    column_sortable_list = [
        AnnouncementAttachment.id,
        AnnouncementAttachment.created_at,
    ]
    column_default_sort = [(AnnouncementAttachment.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Announcement Attachment")
    name_plural = lazy_gettext("Announcement Attachments")
    icon = "fa-solid fa-paperclip"
    category = lazy_gettext("Announcements")


class EventAttachmentAdmin(FileOwnerView, model=EventAttachment):
    column_list = [
        EventAttachment.id,
        EventAttachment.original_name,
        EventAttachment.content_type,
        EventAttachment.event,
        EventAttachment.created_at,
    ]
    column_sortable_list = [
        EventAttachment.id,
        EventAttachment.created_at,
    ]
    column_default_sort = [(EventAttachment.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Event Attachment")
    name_plural = lazy_gettext("Event Attachments")
    icon = "fa-solid fa-paperclip"
    category = lazy_gettext("Agenda")


class EventGroupAdmin(BackofficeView, model=EventGroup):
    column_list = [
        EventGroup.id,
        EventGroup.name,
        EventGroup.fanfare,
        EventGroup.created_at,
    ]
    column_searchable_list = [EventGroup.name]
    column_sortable_list = [EventGroup.id, EventGroup.name, EventGroup.created_at]
    column_default_sort = [(EventGroup.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Event Group")
    name_plural = lazy_gettext("Event Groups")
    icon = "fa-solid fa-layer-group"
    category = lazy_gettext("Agenda")


class EventGroupAttachmentAdmin(FileOwnerView, model=EventGroupAttachment):
    column_list = [
        EventGroupAttachment.id,
        EventGroupAttachment.original_name,
        EventGroupAttachment.content_type,
        EventGroupAttachment.group,
        EventGroupAttachment.created_at,
    ]
    column_sortable_list = [
        EventGroupAttachment.id,
        EventGroupAttachment.created_at,
    ]
    column_default_sort = [(EventGroupAttachment.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Event Group Attachment")
    name_plural = lazy_gettext("Event Group Attachments")
    icon = "fa-solid fa-paperclip"
    category = lazy_gettext("Agenda")


def _changed(piece: Piece) -> None:
    """Stamp a piece whose parts or attachments changed. The kept offline
    library sees a change by this stamp."""
    piece.updated_at = datetime.now(UTC)


class PieceAdmin(FileOwnerView, model=Piece):
    column_list = [
        Piece.id,
        Piece.title,
        Piece.composer,
        Piece.duration_seconds,
        Piece.is_active,
        Piece.fanfare,
        Piece.created_at,
    ]
    column_searchable_list = [Piece.title, Piece.composer]
    column_sortable_list = [Piece.id, Piece.title, Piece.created_at]
    column_default_sort = [(Piece.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    delete_options = (
        selectinload(Piece.parts).selectinload(Part.instruments),
        selectinload(Piece.attachments),
    )
    name = lazy_gettext("Piece")
    name_plural = lazy_gettext("Pieces")
    icon = "fa-solid fa-book-open"
    category = lazy_gettext("Repertoire")

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the piece as the app does, without its notices. Returns the
        files of its parts and attachments."""
        return await delete_piece_rows(session, row)


class PartAdmin(FileOwnerView, model=Part):
    column_list = [
        Part.id,
        Part.label,
        Part.original_name,
        Part.content_type,
        Part.piece,
        Part.created_at,
    ]
    column_searchable_list = [Part.label, Part.original_name]
    column_sortable_list = [Part.id, Part.created_at]
    column_default_sort = [(Part.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    delete_options = (selectinload(Part.instruments), selectinload(Part.piece))
    name = lazy_gettext("Part")
    name_plural = lazy_gettext("Parts")
    icon = "fa-solid fa-file-lines"
    category = lazy_gettext("Repertoire")

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the part, and the instruments off the line-up it was the last
        to be written for. Returns its file. A piece keeps at least one part,
        as in the app."""
        others = await session.scalar(
            select(func.count())
            .select_from(Part)
            .where(col(Part.piece_id) == row.piece_id, col(Part.id) != row.id)
        )
        if not others:
            raise FormError(
                str(gettext("This is the only part of its piece. Delete the piece."))
            )

        await session.delete(row)
        _changed(row.piece)
        await drop_unused_other_instruments(session, row.piece.fanfare_id)
        return [row.filename]


class PieceAttachmentAdmin(FileOwnerView, model=PieceAttachment):
    column_list = [
        PieceAttachment.id,
        PieceAttachment.original_name,
        PieceAttachment.content_type,
        PieceAttachment.piece,
        PieceAttachment.created_at,
    ]
    column_sortable_list = [PieceAttachment.id, PieceAttachment.created_at]
    column_default_sort = [(PieceAttachment.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    delete_options = (selectinload(PieceAttachment.piece),)
    name = lazy_gettext("Piece Attachment")
    name_plural = lazy_gettext("Piece Attachments")
    icon = "fa-solid fa-paperclip"
    category = lazy_gettext("Repertoire")

    async def delete_rows(self, session: AsyncSession, row: Any) -> list[str]:
        """Delete the attachment. Returns its file."""
        await session.delete(row)
        _changed(row.piece)
        return [row.filename]


class SetlistAdmin(BackofficeView, model=Setlist):
    column_list = [
        Setlist.id,
        Setlist.name,
        Setlist.is_active,
        Setlist.fanfare,
        Setlist.created_at,
    ]
    column_searchable_list = [Setlist.name]
    column_sortable_list = [Setlist.id, Setlist.name, Setlist.created_at]
    column_default_sort = [(Setlist.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = True
    can_view_details = True
    name = lazy_gettext("Setlist")
    name_plural = lazy_gettext("Setlists")
    icon = "fa-solid fa-list-ol"
    category = lazy_gettext("Repertoire")


def _euros(model: Any, attribute: str) -> str:
    """An amount in cents of a row, in euros."""
    return euros(getattr(model, attribute))


def _chosen_amount(model: Any, _attribute: str) -> str:
    """An amount chosen, in euros, or the price."""
    if model.total_cents is None:
        return gettext("The price")

    return euros(model.total_cents)


def _on_mollie(path: str) -> Callable[[Any, str], Markup | str | None]:
    """A formatter that links a Mollie id to its page on Mollie's dashboard,
    when the backoffice knows the organization's."""

    def link(model: Any, attribute: str) -> Markup | str | None:
        """The id, as a link when it can be one."""
        value: str | None = getattr(model, attribute)
        base = settings.mollie_dashboard_url.rstrip("/")
        if not value or not base:
            return value

        url = f"{base}/{path}/{value}"
        return Markup('<a href="{}" target="_blank" rel="noopener">{}</a>').format(
            url, value
        )

    return link


class SubscriptionAdmin(BackofficeView, model=Subscription):
    column_list = [
        Subscription.band_name,
        Subscription.status,
        Subscription.rhythm,
        Subscription.amount_cents,
        Subscription.next_due_on,
        Subscription.past_due_on,
        Subscription.cancelled_at,
        Subscription.payer,
        Subscription.created_at,
    ]
    column_searchable_list = [Subscription.band_name]
    column_sortable_list = [
        Subscription.band_name,
        Subscription.status,
        Subscription.next_due_on,
        Subscription.created_at,
    ]
    column_default_sort = [(Subscription.created_at, True)]
    column_formatters = {Subscription.amount_cents: _euros}
    column_formatters_detail = {Subscription.amount_cents: _euros}
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Subscription")
    name_plural = lazy_gettext("Subscriptions")
    icon = "fa-solid fa-rotate"
    category = lazy_gettext("Billing")


class SubscriptionAmountAdmin(BackofficeView, model=SubscriptionAmount):
    column_list = [
        SubscriptionAmount.subscription,
        SubscriptionAmount.total_cents,
        SubscriptionAmount.effective_on,
        SubscriptionAmount.set_by,
        SubscriptionAmount.set_at,
    ]
    column_sortable_list = [SubscriptionAmount.effective_on, SubscriptionAmount.set_at]
    column_default_sort = [(SubscriptionAmount.set_at, True)]
    column_formatters = {SubscriptionAmount.total_cents: _chosen_amount}
    column_formatters_detail = column_formatters
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Amount chosen")
    name_plural = lazy_gettext("Amounts chosen")
    icon = "fa-solid fa-hand-holding-heart"
    category = lazy_gettext("Billing")


class PaymentAdmin(BackofficeView, model=Payment):
    column_list = [
        Payment.band_name,
        Payment.kind,
        Payment.method,
        Payment.amount_cents,
        Payment.support_cents,
        Payment.status,
        Payment.period_start,
        Payment.paid_at,
        Payment.mollie_payment_id,
        Payment.created_at,
    ]
    column_searchable_list = [Payment.band_name, Payment.mollie_payment_id]
    column_sortable_list = [
        Payment.band_name,
        Payment.status,
        Payment.paid_at,
        Payment.created_at,
    ]
    column_default_sort = [(Payment.created_at, True)]
    column_formatters = {
        Payment.amount_cents: _euros,
        Payment.support_cents: _euros,
        Payment.mollie_payment_id: _on_mollie("payments"),
    }
    column_formatters_detail = column_formatters
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Payment")
    name_plural = lazy_gettext("Payments")
    icon = "fa-solid fa-euro-sign"
    category = lazy_gettext("Billing")


def _invoice_pdf(model: Any, _attribute: str) -> Markup | None:
    """A link to the PDF the app keeps, once it has it."""
    if not model.pdf_key:
        return None

    return Markup('<a href="{}" target="_blank" rel="noopener">PDF</a>').format(
        private_files.url(model.pdf_key)
    )


class InvoiceAdmin(BackofficeView, model=Invoice):
    column_list = [
        Invoice.number,
        Invoice.kind,
        Invoice.band_name,
        Invoice.amount_cents,
        Invoice.issued_at,
        Invoice.cancelled_at,
        Invoice.pdf_key,
    ]
    column_searchable_list = [Invoice.number, Invoice.band_name]
    column_sortable_list = [Invoice.number, Invoice.band_name, Invoice.issued_at]
    column_default_sort = [(Invoice.issued_at, True)]
    column_formatters = {Invoice.amount_cents: _euros, Invoice.pdf_key: _invoice_pdf}
    column_formatters_detail = column_formatters
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Invoice")
    name_plural = lazy_gettext("Invoices")
    icon = "fa-solid fa-file-invoice"
    category = lazy_gettext("Billing")


class MandateAdmin(BackofficeView, model=Mandate):
    column_list = [
        Mandate.fanfare,
        Mandate.method,
        Mandate.status,
        Mandate.card_last4,
        Mandate.iban_last4,
        Mandate.signed_by,
        Mandate.signed_at,
        Mandate.mollie_customer_id,
    ]
    column_searchable_list = [Mandate.holder_name, Mandate.mollie_mandate_id]
    column_sortable_list = [Mandate.status, Mandate.signed_at]
    column_default_sort = [(Mandate.signed_at, True)]
    # Mollie shows a customer's mandates on the customer's page.
    column_formatters = {Mandate.mollie_customer_id: _on_mollie("customers")}
    column_formatters_detail = column_formatters
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Mandate")
    name_plural = lazy_gettext("Mandates")
    icon = "fa-solid fa-file-signature"
    category = lazy_gettext("Billing")


class BillingProfileAdmin(BackofficeView, model=BillingProfile):
    column_list = [
        BillingProfile.fanfare,
        BillingProfile.name,
        BillingProfile.customer_kind,
        BillingProfile.city,
        BillingProfile.country,
        BillingProfile.mollie_customer_id,
    ]
    column_searchable_list = [BillingProfile.name, BillingProfile.city]
    column_sortable_list = [BillingProfile.name, BillingProfile.created_at]
    column_default_sort = [(BillingProfile.created_at, True)]
    column_formatters = {BillingProfile.mollie_customer_id: _on_mollie("customers")}
    column_formatters_detail = column_formatters
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Invoice address")
    name_plural = lazy_gettext("Invoice addresses")
    icon = "fa-solid fa-address-card"
    category = lazy_gettext("Billing")


class TermsAcceptanceAdmin(BackofficeView, model=TermsAcceptance):
    column_list = [
        TermsAcceptance.fanfare,
        TermsAcceptance.user,
        TermsAcceptance.terms_version,
        TermsAcceptance.immediate_start,
        TermsAcceptance.created_at,
    ]
    column_sortable_list = [TermsAcceptance.created_at]
    column_default_sort = [(TermsAcceptance.created_at, True)]
    can_create = False
    can_edit = False
    can_delete = False
    can_view_details = True
    name = lazy_gettext("Sales terms accepted")
    name_plural = lazy_gettext("Sales terms accepted")
    icon = "fa-solid fa-file-contract"
    category = lazy_gettext("Billing")


class FormError(ValueError):
    """A backoffice form that cannot be acted on, with the reason to show."""


def _error_text(error: Exception) -> str:
    """The reason a form was refused, in the backoffice's language."""
    if isinstance(error, BackofficeError):
        text = gettext(error.text)
        return text % error.values if error.values else text

    return str(error)


class FoundBandView(BaseView):
    """Create a band for its board, without the operator joining it."""

    name = lazy_gettext("Found a band")
    icon = "fa-solid fa-flag"
    category = lazy_gettext("Bands")

    @expose("/found-band", methods=["GET", "POST"])
    async def found_band(self, request: Request) -> Response:
        """Show the forms; on submit, create the band or invite to a board."""
        context: dict[str, Any] = {"title": self.name, "error": None, "result": None}
        async with async_session() as session:
            if request.method == "POST":
                form = await request.form()
                try:
                    redis = await get_redis(request)
                    await _consume_form_token(redis, form.get("token"))
                    context["result"] = await self._submit(
                        session,
                        redis,
                        form,
                        negotiate_locale(request.headers.get("accept-language")),
                    )
                except (FormError, BoardContactsError) as exc:
                    context["error"] = _error_text(exc)
                    # Kept only on error: a form filled back in after a success
                    # is one click away from founding the same band twice.
                    context["values"] = form

            bands = await session.execute(_real_bands())
            context["bands"] = list(bands.scalars())

        context["token"] = secrets.token_urlsafe(16)
        return await self.templates.TemplateResponse(
            request, "found_band.html", context
        )

    async def _submit(
        self, session: AsyncSession, redis: Redis, form: FormData, locale: str
    ) -> BoardInvitations:
        """Run the submitted form: a new band, or more board for an existing one.

        The invitations go out in the operator's language.
        """
        if form.get("action") == "invite":
            fanfare = await _chosen_band(session, form.get("fanfare_id"))
            contacts = parse_board_contacts(str(form.get("contacts", "")))
            return await invite_board(session, redis, fanfare, contacts, locale)

        name = str(form.get("name", "")).strip()
        if not name:
            raise FormError(gettext("Give the band a name."))

        contacts = parse_board_contacts(str(form.get("contacts", "")))
        return await found_band_for_board(
            session, redis, name=name, contacts=contacts, locale=locale
        )


async def _consume_form_token(redis: Redis, token: object) -> None:
    """Accept each rendered form once.

    Without it, reloading the result page sends the same POST again and founds
    a second band with the same board.
    """
    if not token or not await redis.set(
        f"admin:form:{token}", 1, nx=True, ex=FORM_TOKEN_TTL_SECONDS
    ):
        raise FormError(gettext("This form was already sent. Nothing was done again."))


@dataclass(frozen=True)
class _Moderated:
    """What a moderation page acts on, and who gets the notice."""

    measure: str
    """suspension, avatar, logo or content."""
    name: str
    """The account's or the band's name."""
    user: User | None
    fanfare: Fanfare | None
    recipients: list[User]
    back: str
    """The page of the account or the band."""
    done: str | None
    """Why there is nothing left to do, such as a photo already gone."""


_MODERATION_TITLES = {
    "suspension": lazy_gettext("Suspend %(name)s"),
    "avatar": lazy_gettext("Remove the photo of %(name)s"),
    "logo": lazy_gettext("Remove the logo of %(name)s"),
    "content": lazy_gettext("Send a moderation notice about %(name)s"),
}


class ModerationView(BaseView):
    """Suspend an account or remove a photo or a logo, or tell of a content
    removed or changed, and send the reasons to the people concerned. Reached
    from the account's or the band's page."""

    name = lazy_gettext("Moderation")
    category = lazy_gettext("Accounts")

    def is_visible(self, _request: Request) -> bool:
        """Left out of the menu: the form needs an account or a band."""
        return False

    @expose("/moderation", methods=["GET", "POST"], identity="moderation")
    async def moderation(self, request: Request) -> Response:
        """Show the form; on submit, act and send the notice, then say to whom
        it went."""
        async with async_session() as session:
            target = await _moderated(session, request)
            if target is None:
                return Response(status_code=404)

            context: dict[str, Any] = {
                "title": str(_MODERATION_TITLES[target.measure])
                % {"name": target.name},
                "target": target,
                "impact": None,
                "error": None,
                "values": {},
                "deliveries": None,
                "cleaned_up": True,
                "sample": _MODERATION_SAMPLES[target.measure],
                "locales": {code: _locale_name(code) for code in SUPPORTED_LOCALES},
                "recipient_locale": recipient_locale,
            }
            if target.measure == "suspension" and target.user is not None:
                context["impact"] = await suspension_impact(session, target.user)

            if request.method == "POST" and target.done is None:
                form = await request.form()
                context["values"] = form
                try:
                    decision = _decision(form, target)
                    redis = await get_redis(request)
                    await _consume_form_token(redis, form.get("token"))
                    context["cleaned_up"] = await _apply(
                        session, redis, target, decision.reason
                    )
                    context["deliveries"] = await send_notice(
                        decision, target.recipients, redis
                    )
                except FormError as exc:
                    context["error"] = _error_text(exc)

        context["token"] = secrets.token_urlsafe(16)
        return await self.templates.TemplateResponse(
            request, "moderation.html", context
        )


_MODERATION_SAMPLES = {
    "suspension": "moderation_suspension",
    "avatar": "moderation_avatar",
    "logo": "moderation_logo",
    "content": "moderation_content_removed",
}
"""The example mail of each page, in the list of mails."""


async def _moderated(session: AsyncSession, request: Request) -> _Moderated | None:
    """What the page acts on, from its address: an account, or a band for a
    logo or a content. None when there is none."""
    measure = request.query_params.get("measure", "")
    if measure not in _MODERATION_TITLES:
        return None

    if measure in ("logo", "content") and "fanfare" in request.query_params:
        fanfare = await _band(session, request.query_params["fanfare"])
        if fanfare is None:
            return None

        back = request.url_for("admin:details", identity="fanfare", pk=fanfare.id)
        done = (
            gettext("This band has no logo.")
            if measure == "logo" and not fanfare.logo
            else None
        )
        return _Moderated(
            measure,
            fanfare.name,
            None,
            fanfare,
            await board_members(session, fanfare.id),
            str(back),
            done,
        )

    if measure == "logo":
        return None

    user = await _account(session, request.query_params.get("user"))
    if user is None:
        return None

    done = None
    if measure == "suspension" and user.suspended_at:
        done = gettext("This account is suspended since %(day)s.") % {
            "day": day(user.suspended_at)
        }
    elif measure == "avatar" and not user.avatar:
        done = gettext("This account has no photo.")

    back = request.url_for("admin:details", identity="user", pk=user.id)
    return _Moderated(measure, user.name, user, None, [user], str(back), done)


def _decision(form: FormData, target: _Moderated) -> Decision:
    """The measure and its reasons, as filled in. A FormError names what is
    missing."""
    reason = str(form.get("reason", "")).strip()
    if not reason:
        raise FormError(gettext("Write the reason."))

    try:
        ground = Ground(str(form.get("ground", "")))
    except ValueError:
        raise FormError(gettext("Choose the ground.")) from None

    law = str(form.get("law", "")).strip() if ground is Ground.LAW else ""
    if ground is Ground.LAW and not law:
        raise FormError(gettext("Write which law."))

    try:
        origin = Origin(str(form.get("origin", "")))
    except ValueError:
        raise FormError(gettext("Choose the origin.")) from None

    measure = Measure(target.measure) if target.measure != "content" else None
    content = ""
    if measure is None:
        content = str(form.get("content", "")).strip()
        if not content:
            raise FormError(gettext("Describe the content."))

        measure = (
            Measure.CONTENT_CHANGED
            if form.get("change") == "changed"
            else Measure.CONTENT_REMOVED
        )

    notifier = str(form.get("notifier", "")).strip() if origin is Origin.REPORT else ""
    return Decision(
        measure=measure,
        day=datetime.now(PARIS).date(),
        reason=reason,
        ground=ground,
        origin=origin,
        law=law,
        notifier=notifier,
        band=target.fanfare.name if target.fanfare else None,
        content=content,
        to_board=target.fanfare is not None,
    )


async def _apply(
    session: AsyncSession, redis: Redis, target: _Moderated, reason: str
) -> bool:
    """Take the measure, and say whether its clean-up worked. A content was
    already removed or changed on its own page."""
    if target.measure == "suspension" and target.user is not None:
        return await suspend_account(session, redis, target.user, reason)

    if target.measure == "avatar" and target.user is not None:
        return await remove_avatar(session, target.user)

    if target.measure == "logo" and target.fanfare is not None:
        return await remove_logo(session, target.fanfare)

    return True


async def _band(session: AsyncSession, value: object) -> Fanfare | None:
    """The band a page is about, if the id is one."""
    try:
        return await session.get(Fanfare, UUID(str(value)))
    except ValueError:
        return None


async def _account(session: AsyncSession, value: object) -> User | None:
    """The account a page is about, if the id is one."""
    try:
        return await session.get(User, UUID(str(value)))
    except ValueError:
        return None


async def _chosen_band(session: AsyncSession, value: object) -> Fanfare:
    """The band picked in the form, or a FormError when there is none."""
    try:
        fanfare = await session.get(Fanfare, UUID(str(value)))
    except ValueError:
        fanfare = None

    if fanfare is None:
        raise FormError(gettext("Choose a band."))

    return fanfare


# A price in euros, below a million, with at most two decimals.
EUROS = re.compile(r"\d{1,6}(\.\d{1,2})?")

# The longest gift the form offers: three years, and no end beyond that.
MAX_OFFERED_MONTHS = 36


class BandCoverView(BaseView):
    """See a band's free months and cover, offer it time or take it back."""

    name = lazy_gettext("Band cover")
    icon = "fa-solid fa-gift"
    category = lazy_gettext("Billing")

    @expose("/band-cover", methods=["GET", "POST"])
    async def band_cover(self, request: Request) -> Response:
        """Show the band picker, then the chosen band's cover and its forms."""
        context: dict[str, Any] = {"title": self.name, "error": None, "message": None}
        chosen = request.query_params.get("fanfare_id")
        async with async_session() as session:
            if request.method == "POST":
                form = await request.form()
                chosen = str(form.get("fanfare_id", ""))
                try:
                    await _consume_form_token(
                        await get_redis(request), form.get("token")
                    )
                    fanfare = await _chosen_band(session, chosen)
                    context["message"] = await self._submit(session, fanfare, form)
                    await session.commit()
                except (FormError, CoverError) as exc:
                    await session.rollback()
                    context["error"] = _error_text(exc)

            bands = await session.execute(_real_bands())
            context["bands"] = list(bands.scalars())
            context["launched"] = settings.billing_launch_date is not None
            if chosen:
                context.update(await _cover_context(session, chosen))

        context["token"] = secrets.token_urlsafe(16)
        return await self.templates.TemplateResponse(
            request, "band_cover.html", context
        )

    async def _submit(
        self, session: AsyncSession, fanfare: Fanfare, form: FormData
    ) -> str:
        """Run the submitted form and say what was done."""
        now = datetime.now(UTC)
        note = str(form.get("note", "")).strip() or None
        action = form.get("action")
        if action == "offer":
            months = _offered_months(form.get("months"))
            gift = await offer_months(session, fanfare, months, note, now)
            assert gift.ends_at is not None  # a number of months has an end
            return ngettext(
                "Offered %(num)d month: cover until %(day)s.",
                "Offered %(num)d months: cover until %(day)s.",
                months,
            ) % {"num": months, "day": day(gift.ends_at)}

        if action == "without_end":
            await offer_without_end(session, fanfare, note, now)
            return gettext("Offered cover with no end.")

        if action == "revoke":
            cover = await _chosen_cover(session, fanfare, form.get("cover_id"))
            revoke(cover, now)
            return gettext("Cover taken back.")

        raise FormError(gettext("Unknown action."))


def _offered_months(value: object) -> int:
    """The number of months picked in the form, or a FormError."""
    try:
        months = int(str(value))
    except ValueError:
        months = 0

    if not 1 <= months <= MAX_OFFERED_MONTHS:
        raise FormError(
            gettext("Offer between 1 and %(most)d months.")
            % {"most": MAX_OFFERED_MONTHS}
        )

    return months


async def _chosen_cover(
    session: AsyncSession, fanfare: Fanfare, value: object
) -> BandCover:
    """The band's gift picked in the form, still running, or a FormError.

    A subscription or a year paid by transfer is not the team's to take back.
    """
    try:
        cover = await session.get(BandCover, UUID(str(value)))
    except ValueError:
        cover = None

    if (
        cover is None
        or cover.fanfare_id != fanfare.id
        or cover.source != CoverSource.GIFT
        or cover.revoked_at
    ):
        raise FormError(gettext("This cover is not there to take back."))

    return cover


async def _cover_context(session: AsyncSession, value: str) -> dict[str, Any]:
    """What the page shows of the chosen band: its state and its history."""
    try:
        fanfare = await session.get(Fanfare, UUID(value))
    except ValueError:
        fanfare = None

    if fanfare is None:
        return {}

    history = await session.execute(
        select(BandCover)
        .where(BandCover.fanfare_id == fanfare.id)
        .order_by(col(BandCover.starts_at))
    )
    now = datetime.now(UTC)
    return {
        "band": fanfare,
        "cover": cover_from(fanfare, await active_covers(session, fanfare), now),
        "free_end": free_period_end(fanfare),
        "history": list(history.scalars()),
        "billing": await overview(session, fanfare, now),
        "euros": euros,
    }


class PricesView(BaseView):
    """See the prices of a subscription, add one or remove one nobody was told
    of."""

    name = lazy_gettext("Prices")
    icon = "fa-solid fa-tag"
    category = lazy_gettext("Billing")

    @expose("/prices", methods=["GET", "POST"])
    async def prices(self, request: Request) -> Response:
        """Show the prices of each rhythm and the forms."""
        context: dict[str, Any] = {"title": self.name, "error": None, "message": None}
        now = datetime.now(UTC)
        async with async_session() as session:
            if request.method == "POST":
                form = await request.form()
                try:
                    await _consume_form_token(
                        await get_redis(request), form.get("token")
                    )
                    context["message"] = await self._submit(session, form, now)
                    await session.commit()
                    await billing_notices.follow(session, now)
                except (FormError, PriceError) as exc:
                    await session.rollback()
                    context["error"] = _error_text(exc)
                    context["values"] = form

            context["rows"] = await price_list(session, now)

        context["launch_day"] = settings.billing_launch_date
        context["launched"] = launched(now)
        context["token"] = secrets.token_urlsafe(16)
        context["euros"] = euros
        return await self.templates.TemplateResponse(request, "prices.html", context)

    async def _submit(
        self, session: AsyncSession, form: FormData, now: datetime
    ) -> str:
        """Run the submitted form and say what was done."""
        action = form.get("action")
        if action == "add":
            price = await schedule_price(
                session,
                _chosen_rhythm(form.get("rhythm")),
                _cents(form.get("amount")),
                _chosen_day(form.get("effective_on")),
                now,
            )
            return gettext("Price added: %(amount)s from %(day)s.") % {
                "amount": euros(price.amount_cents),
                "day": day(price.effective_on),
            }

        if action == "remove":
            await remove_price(session, _chosen_price(form), now)
            return gettext("Price removed.")

        if action == "announce":
            told = await announce_price(session, _chosen_price(form), now)
            return ngettext(
                "Price announced to %(num)d subscription.",
                "Price announced to %(num)d subscriptions.",
                told,
            ) % {"num": told}

        raise FormError(gettext("Unknown action."))


def _chosen_price(form: FormData) -> UUID:
    """The price picked in the form, or a FormError."""
    try:
        return UUID(str(form.get("price_id")))
    except ValueError:
        raise FormError(gettext("Choose a price.")) from None


def _chosen_rhythm(value: object) -> Rhythm:
    """The rhythm picked in the form, or a FormError."""
    try:
        return Rhythm(str(value))
    except ValueError:
        raise FormError(gettext("Choose monthly or yearly.")) from None


def _cents(value: object) -> int:
    """An amount typed in euros, such as 12 or 12,50, in cents."""
    text = str(value).strip().replace(",", ".")
    if not EUROS.fullmatch(text):
        raise FormError(gettext("Type the price in euros, such as 12 or 12.50."))

    return int(Decimal(text) * 100)


def _chosen_day(value: object) -> date:
    """The day picked in the form, or a FormError."""
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        raise FormError(gettext("Choose a day.")) from None


class AdoptionView(BaseView):
    """How the app spread and how it is used, week after week."""

    name = lazy_gettext("Adoption")
    icon = "fa-solid fa-chart-line"
    category = lazy_gettext("App")

    @expose("/adoption", methods=["GET"], identity="adoption")
    async def show(self, request: Request) -> Response:
        """The charts and counts over the period asked for."""
        period = request.query_params.get("period", DEFAULT_PERIOD)
        if period not in PERIODS:
            period = DEFAULT_PERIOD

        async with async_session() as session:
            page = await adoption_page(session, datetime.now(UTC), period)

        return await self.templates.TemplateResponse(
            request,
            "adoption.html",
            {
                "title": self.name,
                "subtitle": gettext("Real bands and accounts only"),
                "page": page,
                "period": period,
                "retention_days": settings.activity_retention_days,
                "periods": {
                    "3m": gettext("3 months"),
                    "6m": gettext("6 months"),
                    "12m": gettext("12 months"),
                    "all": gettext("All"),
                },
            },
        )


class MailsView(BaseView):
    """See each mail the app sends, with made-up values, and send one as a
    test."""

    name = lazy_gettext("Mails")
    icon = "fa-solid fa-envelope"
    category = lazy_gettext("App")

    @expose("/mails", methods=["GET", "POST"])
    async def mails(self, request: Request) -> Response:
        """Show the mail and language picked, and send it on submit."""
        source = await request.form() if request.method == "POST" else None
        values = source if source is not None else request.query_params
        chosen = str(values.get("mail", ""))
        mail_name = chosen if chosen in SAMPLES else next(iter(SAMPLES))
        chosen_locale = str(values.get("locale", ""))
        locale = chosen_locale if chosen_locale in SUPPORTED_LOCALES else "fr"
        mail = SAMPLES[mail_name](locale)
        context: dict[str, Any] = {
            "title": self.name,
            "error": None,
            "message": None,
            "mail_name": mail_name,
            "locale": locale,
            "mail": mail,
            "to": "",
        }
        if source is not None:
            context["to"] = str(source.get("to", "")).strip()
            try:
                await _consume_form_token(await get_redis(request), source.get("token"))
                context["message"] = await _send_sample(context["to"], mail)
            except FormError as exc:
                context["error"] = str(exc)

        context["labels"] = _mail_labels()
        context["label"] = context["labels"][mail_name]
        context["locales"] = {code: _locale_name(code) for code in SUPPORTED_LOCALES}
        context["language"] = context["locales"][locale]
        context["token"] = secrets.token_urlsafe(16)
        return await self.templates.TemplateResponse(request, "mails.html", context)


def _mail_labels() -> dict[str, str]:
    """The name of each mail, as the backoffice lists it."""
    labels = {
        "login_code": gettext("Login code"),
        "invitation": gettext("Invitation to a band"),
        "board_invitation": gettext("Invitation to a band's board"),
        "cover_month_left": gettext("Read-only in 30 days"),
        "cover_week_left": gettext("Read-only in 7 days"),
        "cover_read_only": gettext("Now read-only"),
        "subscribed": gettext("Subscription confirmed"),
        "means_changed": gettext("New way to pay"),
        "next_payment": gettext("Next payment, 7 days before"),
        "renewal": gettext("Yearly renewal, 45 days before"),
        "payment_failed": gettext("Payment failed"),
        "cancelled": gettext("Subscription cancelled"),
        "refunded": gettext("Subscription cancelled and refunded"),
        "new_price": gettext("New price"),
        "new_price_below_choice": gettext("New price, below the amount chosen"),
        "new_amount": gettext("New amount chosen by the band"),
        "invoice": gettext("Invoice, sent by Mollie"),
        "invoice_year": gettext("Invoice of a year paid by transfer, sent by Mollie"),
        "band_export": gettext("Band export ready"),
        "moderation_suspension": gettext("Moderation: account suspended"),
        "moderation_avatar": gettext("Moderation: photo removed"),
        "moderation_logo": gettext("Moderation: logo removed, to the board"),
        "moderation_content_removed": gettext(
            "Moderation: content removed against the law, to the board"
        ),
        "moderation_content_changed": gettext(
            "Moderation: content changed against the terms, to its author"
        ),
    }
    return labels


class NotificationsView(BaseView):
    """See each push notification the app sends: what triggers it, who gets
    it, and its text with made-up values."""

    name = lazy_gettext("Notifications")
    icon = "fa-solid fa-bell"
    category = lazy_gettext("App")

    @expose("/notifications", methods=["GET"])
    async def notifications(self, request: Request) -> Response:
        """List the notifications, and show the one and the language picked."""
        kind = KINDS.get(request.query_params.get("kind", ""))
        if kind is None:
            kind = next(iter(KINDS.values()))

        chosen_locale = request.query_params.get("locale", "")
        locale = chosen_locale if chosen_locale in SUPPORTED_LOCALES else "fr"
        tz = ZoneInfo(settings.default_user_timezone)
        sample = NOTIFICATION_SAMPLES[kind.name]
        return await self.templates.TemplateResponse(
            request,
            "notifications.html",
            {
                "title": self.name,
                "kinds": [_kind_row(each) for each in KINDS.values()],
                "kind": _kind_row(kind),
                "locale": locale,
                "locales": {code: _locale_name(code) for code in SUPPORTED_LOCALES},
                "shown_title": f"{SAMPLE_BAND} · {kind.title.render(locale)}",
                "shown_body": render_body(sample, locale, tz),
            },
        )


def _kind_row(kind: NotificationKind) -> dict[str, str | None]:
    """What the backoffice shows of a notification, in its language."""
    return {
        "name": kind.name,
        "label": gettext(kind.label),
        "trigger": gettext(kind.trigger),
        "recipients": gettext(kind.recipients),
        "muted_by": _muted_by(kind.category),
        "delay": gettext(kind.delay) if kind.delay else None,
    }


def _muted_by(category: NotificationCategory) -> str:
    """The toggle of the band settings that mutes a notification."""
    labels = {
        NotificationCategory.EVENTS: gettext("Events"),
        NotificationCategory.ANNOUNCEMENTS: gettext("Announcements"),
        NotificationCategory.EXPENSES: gettext("Expenses"),
        NotificationCategory.MANAGEMENT: gettext("Management"),
        NotificationCategory.PIECES: gettext("Pieces"),
        NotificationCategory.PERSONAL: gettext("None: always sent"),
    }
    return labels[category]


def _locale_name(code: str) -> str:
    """A language's name, in French: the backoffice exists in French only."""
    name = BabelLocale.parse(code, sep="-").get_display_name("fr") or code
    return name[:1].upper() + name[1:]


async def _send_sample(to: str, mail: Mail) -> str:
    """Send the made-up mail to the address typed, and say how it went."""
    try:
        address = validate_email(to, check_deliverability=False).normalized
    except EmailNotValidError:
        raise FormError(gettext("Type an e-mail address.")) from None

    if not await send_mail(address, mail):
        raise FormError(gettext("The mail could not be sent. See the logs."))

    if settings.debug:
        return gettext("Debug mode: the mail to %(address)s only went to the logs.") % {
            "address": address
        }

    return gettext("Mail sent to %(address)s.") % {"address": address}


class FanfaronAdmin(Admin):
    """The backoffice, with a home that shows what waits for the team."""

    @login_required
    async def index(self, request: Request) -> Response:
        """What waits for the team, how the app is used, and a search."""
        now = datetime.now(UTC)
        query = request.query_params.get("q", "").strip()
        async with async_session() as session:
            context: dict[str, Any] = {
                "title": gettext("Home"),
                "subtitle": long_day(now),
                "now": now,
                "query": query,
                "results": await search(session, query) if query else None,
                "invitations": await waiting_board_invitations(session, now),
                "new_bands": await new_bands_with_steps_left(session, now),
                "bandless": await bandless_accounts(session),
                "deleting": await bands_being_deleted(session),
                "covers": await band_covers(session, now),
                "billing": await billing_alerts(session, now),
                "adoption": await adoption(session, now),
                "builds": await seen_builds(session, now),
                "storage": await storage_overview(session),
            }

        context["more_builds"] = len(context["builds"]) - BUILDS_SHOWN
        context["builds"] = context["builds"][:BUILDS_SHOWN]
        minimum = settings.min_client_build
        context |= {
            "band_creation_open": creation_open_to_all(now),
            "card_lifetime_days": settings.getting_started_lifetime_days,
            "minimum_build": build_date(str(minimum)) if minimum else None,
            "outdated": lambda build: is_outdated(
                Client(build.platform, build.build, build.native_build), minimum
            ),
            "build_date": build_date,
            "days_ago": days_ago,
            "days_left": days_left,
            "is_quiet": is_quiet,
            "euros": euros,
            "file_size": file_size,
            "percent": percent,
            "grace": GRACE,
        }
        return await self.templates.TemplateResponse(
            request, "sqladmin/index.html", context
        )


def setup_admin(app: FastAPI, engine: AsyncEngine) -> Admin:
    """Setup SQLAdmin with all model views. The app's start adds the
    translations, once their catalogs are compiled."""
    admin = FanfaronAdmin(
        app,
        engine,
        # The lists show the deleted events and the drafts too.
        session_maker=async_sessionmaker(
            engine,
            class_=AsyncSession,
            info=WITH_HIDDEN_EVENTS,
        ),
        title="Fanfare Admin",
        templates_dir=str(TEMPLATES_DIR),
        logo_url=ICON_URL,
        logo_width=32,
        logo_height=32,
        favicon_url=ICON_URL,
        # sqladmin picks among its own languages, ours only exist in French: a
        # browser in German gets sqladmin's texts in German and ours in English.
        i18n_config=I18nConfig(),
    )
    admin.admin.mount("/brand", StaticFiles(directory=BRAND_DIR), name="brand")
    admin.templates.env.filters["day"] = day
    # The menu shows the groups in the order of their first view.
    admin.add_view(FanfareAdmin)
    admin.add_view(MusicianAdmin)
    admin.add_view(InvitationAdmin)
    admin.add_view(PupitreAdmin)
    admin.add_view(InstrumentAdmin)
    admin.add_base_view(FoundBandView)
    admin.add_view(EventAdmin)
    admin.add_view(AttendanceAdmin)
    admin.add_view(EventAttachmentAdmin)
    admin.add_view(EventGroupAdmin)
    admin.add_view(EventGroupAttachmentAdmin)
    admin.add_view(PieceAdmin)
    admin.add_view(PartAdmin)
    admin.add_view(PieceAttachmentAdmin)
    admin.add_view(SetlistAdmin)
    admin.add_view(AnnouncementAdmin)
    admin.add_view(AnnouncementAttachmentAdmin)
    admin.add_view(ExpenseAdmin)
    admin.add_view(ExpenseAttachmentAdmin)
    admin.add_base_view(BandCoverView)
    admin.add_view(SubscriptionAdmin)
    admin.add_view(SubscriptionAmountAdmin)
    admin.add_view(PaymentAdmin)
    admin.add_view(InvoiceAdmin)
    admin.add_view(MandateAdmin)
    admin.add_view(BillingProfileAdmin)
    admin.add_view(TermsAcceptanceAdmin)
    admin.add_base_view(PricesView)
    admin.add_view(UserAdmin)
    admin.add_base_view(ModerationView)
    admin.add_view(OTPCodeAdmin)
    admin.add_base_view(AdoptionView)
    admin.add_base_view(MailsView)
    admin.add_base_view(NotificationsView)
    admin.add_view(ClientVersionAdmin)
    return admin
