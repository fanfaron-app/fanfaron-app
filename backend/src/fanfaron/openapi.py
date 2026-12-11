"""The OpenAPI spec of the API, as committed in backend/openapi.json.

The CI compares it with the spec of the deployed version. A change that would
break an installed older client fails the build.
"""

import json

from fanfaron.main import app


def render_openapi() -> str:
    """Return the OpenAPI spec as JSON, formatted like openapi.json."""
    return json.dumps(app.openapi(), indent=2, ensure_ascii=False) + "\n"
