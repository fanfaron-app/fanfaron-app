"""Every process entry point must import on its own.

The test suite and the API both reach the code through `fanfaron.main`, which
loads `fanfaron.routers` first. The worker and the scheduler do not: `dramatiq
fanfaron.tasks` and `periodiq fanfaron.tasks` import `fanfaron.tasks` into a
fresh interpreter. A module that reaches into the router package for a base
class therefore closes an import loop that only those two processes ever walk —
once, with a green suite and full coverage on a worker that could not start.

Each case runs in a subprocess on purpose: an import that already succeeded in
this interpreter proves nothing about the order a different entry point takes.
"""

import subprocess
import sys

import pytest

# The worker's own entry point, plus the service modules that declare response
# models next to their serializers — the ones tempted to import from a router.
ENTRY_POINTS = [
    "fanfaron.tasks",
    "fanfaron.main",
    "fanfaron.services.activity",
    "fanfaron.services.attachments",
    "fanfaron.services.playability",
]


@pytest.mark.parametrize("module", ENTRY_POINTS)
def test_module_imports_in_a_fresh_interpreter(module):
    """A module must not need another one loaded first to be importable."""
    result = subprocess.run(
        [sys.executable, "-c", f"import {module}"],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, (
        f"{module} is not importable on its own:\n{result.stderr}"
    )
