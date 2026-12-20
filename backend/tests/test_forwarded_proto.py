import asyncio

from fanfaron.main import ForwardedProtoMiddleware


def _run(scope: dict) -> dict:
    """Run the middleware over a scope and return the scope the inner app saw."""
    seen: dict = {}

    async def inner(s, receive, send):
        seen["scope"] = s

    asyncio.run(ForwardedProtoMiddleware(inner)(scope, None, None))
    return seen["scope"]


def test_forwarded_proto_overrides_scheme():
    """An X-Forwarded-Proto header sets the scheme the app sees."""
    scope = {
        "type": "http",
        "scheme": "http",
        "headers": [(b"x-forwarded-proto", b"https")],
    }
    assert _run(scope)["scheme"] == "https"


def test_forwarded_proto_absent_keeps_scheme():
    """Without the header, the scheme stays as it came."""
    scope = {"type": "http", "scheme": "http", "headers": []}
    assert _run(scope)["scheme"] == "http"


def test_forwarded_proto_takes_first_value():
    """A header with several values sets the scheme from the first one."""
    scope = {
        "type": "http",
        "scheme": "http",
        "headers": [(b"x-forwarded-proto", b"https, http")],
    }
    assert _run(scope)["scheme"] == "https"


def test_forwarded_proto_skips_non_http_scope():
    """A scope that is not HTTP passes through untouched."""
    scope = {"type": "lifespan"}
    assert _run(scope) == {"type": "lifespan"}
