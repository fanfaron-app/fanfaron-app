"""Refuse a state-changing request a browser was talked into making elsewhere.

The session cookie is an ambient credential: the browser attaches it to any
request bound for this host, whoever wrote the page that asked for it. What
normally keeps that safe is ``SameSite=Lax``, and it is not enough here —
``Lax`` is computed on the *site*, so anything under ``fanfaron.app`` counts as
us. A page on the media domain, on staging, or on any subdomain added later is
therefore in a position to spend the visitor's session, and the media domain
serves files the public uploads.

So the browser is asked where the request came from. ``Sec-Fetch-Site`` is its
own account of that, unforgeable by a page, and present in every browser since
2023; when it is missing the ``Origin`` is compared against the host being
addressed, which is what the pre-2023 defence was. The accept list is the one
Go's ``http.CrossOriginProtection`` settled on: same origin, or a navigation the
person made themselves. Note that ``same-site`` is *refused* — that value is
precisely the sibling-subdomain case, and the whole reason this exists.

Requests carrying a bearer token are left alone: a token has to be read out of
storage and put on the request on purpose, which a cross-origin page cannot do.
The native app authenticates that way, so it never meets this check.

The backoffice is the exception to all of the above, because it is authenticated
by the reverse proxy's OIDC gate rather than by a session of ours: the credential
test finds nothing there to protect, and SQLAdmin carries no token of its own. Yet
the gate's cookie is every bit as ambient — oauth2-proxy is configured with no
``SameSite`` at all, so browsers apply their ``Lax`` default, which stops a
cross-site POST but neither one from a sibling subdomain nor Chrome's two-minute
``Lax+POST`` window. What stops the media subdomain from serving a page that could
do it is ``services/filetype``, which exists to prevent something else entirely.
Nothing legitimate writes here from another origin, so the requirement is
same-origin whatever authenticated the request.
"""

from urllib.parse import urlparse

from fastapi import Request

from fanfaron.config import settings
from fanfaron.services.session import SESSION_COOKIE

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})

# "none" is a request nobody's page initiated — a typed URL, a bookmark. It
# cannot be provoked from another site, so it is not forgery.
TRUSTED_FETCH_SITES = frozenset({"same-origin", "none"})

# Matched as a path segment, not as a prefix: `/administration` is somebody
# else's route, and gating it here would be an accident either way round.
BACKOFFICE_PATH = "/admin"


def _rides_an_ambient_credential(request: Request) -> bool:
    """Whether this request is authenticated by something the browser attached."""
    if request.headers.get("authorization", "").startswith("Bearer "):
        return False

    return SESSION_COOKIE in request.cookies


def _addresses_the_backoffice(request: Request) -> bool:
    """Whether this request is bound for SQLAdmin, gate-authenticated or not."""
    path = request.url.path
    return path == BACKOFFICE_PATH or path.startswith(f"{BACKOFFICE_PATH}/")


def _origin_matches_host(request: Request) -> bool:
    """Fallback for a client that sends no fetch metadata."""
    origin = request.headers.get("origin")
    if not origin:
        return False

    if origin in settings.cors_origins:
        return True

    return urlparse(origin).netloc == request.headers.get("host")


def is_cross_site_write(request: Request) -> bool:
    """Whether to refuse this request as forged."""
    if request.method in SAFE_METHODS:
        return False

    if not _addresses_the_backoffice(request) and not _rides_an_ambient_credential(
        request
    ):
        return False

    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        return fetch_site not in TRUSTED_FETCH_SITES

    return not _origin_matches_host(request)
