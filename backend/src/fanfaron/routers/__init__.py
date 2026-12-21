from fanfaron.routers.activity import router as activity_router
from fanfaron.routers.aggregate import router as aggregate_router
from fanfaron.routers.announcements import router as announcements_router
from fanfaron.routers.auth import router as auth_router
from fanfaron.routers.band import router as fanfare_band_router
from fanfaron.routers.band_export import router as band_export_router
from fanfaron.routers.band_invitations import router as band_invitations_router
from fanfaron.routers.billing import prices_router as billing_prices_router
from fanfaron.routers.billing import router as billing_router
from fanfaron.routers.billing import webhook_router as billing_webhook_router
from fanfaron.routers.calendar import fanfare_calendar_router
from fanfaron.routers.calendar import router as calendar_router
from fanfaron.routers.client_errors import router as client_errors_router
from fanfaron.routers.demo import router as demo_router
from fanfaron.routers.event_groups import router as event_groups_router
from fanfaron.routers.events import router as events_router
from fanfaron.routers.expense_categories import router as expense_categories_router
from fanfaron.routers.expenses import router as expenses_router
from fanfaron.routers.fanfares import router as fanfares_router
from fanfaron.routers.getting_started import router as getting_started_router
from fanfaron.routers.instruments import router as instruments_router
from fanfaron.routers.invitations import router as invitations_router
from fanfaron.routers.link_preview import router as link_preview_router
from fanfaron.routers.musicians import router as musicians_router
from fanfaron.routers.notifications import (
    notification_prefs_router,
    push_router,
)
from fanfaron.routers.pieces import router as pieces_router
from fanfaron.routers.profile import router as profile_router
from fanfaron.routers.reports import router as reports_router
from fanfaron.routers.setlists import router as setlists_router
from fanfaron.routers.share_links import router as share_links_router

__all__ = [
    "activity_router",
    "announcements_router",
    "aggregate_router",
    "auth_router",
    "band_export_router",
    "band_invitations_router",
    "billing_prices_router",
    "billing_router",
    "billing_webhook_router",
    "calendar_router",
    "client_errors_router",
    "demo_router",
    "fanfare_calendar_router",
    "event_groups_router",
    "events_router",
    "fanfare_band_router",
    "expense_categories_router",
    "expenses_router",
    "fanfares_router",
    "getting_started_router",
    "instruments_router",
    "invitations_router",
    "link_preview_router",
    "musicians_router",
    "notification_prefs_router",
    "pieces_router",
    "profile_router",
    "push_router",
    "reports_router",
    "setlists_router",
    "share_links_router",
]
