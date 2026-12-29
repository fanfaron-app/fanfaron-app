"""The app's API routes, with the dependencies each one resolves."""

from collections.abc import Callable, Iterator
from typing import Any, NamedTuple

from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from fanfaron.main import app


class Route(NamedTuple):
    """One method of one API path."""

    method: str
    path: str
    """The path after `/api`, e.g. `/fanfare/{slug}/events`."""

    dependencies: frozenset[Callable[..., Any]]
    """Every dependency the route resolves, at any depth."""


def _calls(dependant: Dependant) -> Iterator[Callable[..., Any]]:
    """The dependencies of a route or a dependency, at any depth."""
    for sub in dependant.dependencies:
        if sub.call is not None:
            yield sub.call

        yield from _calls(sub)


def _api_routes(routes) -> Iterator[APIRoute]:
    """The API routes, those of included routers too."""
    for route in routes:
        # FastAPI 0.168 keeps an included router as one entry of `app.routes`.
        if type(route).__name__ == "_IncludedRouter":
            yield from route.effective_route_contexts()
        elif isinstance(route, APIRoute):
            yield route


def api_routes() -> list[Route]:
    """Every method of every `/api` path, sorted."""
    found = {
        Route(
            method, route.path.removeprefix("/api"), frozenset(_calls(route.dependant))
        )
        for route in _api_routes(app.routes)
        if route.path.startswith("/api/")
        for method in route.methods
        if method != "HEAD"
    }
    return sorted(found)
