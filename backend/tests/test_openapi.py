from pathlib import Path

from fanfaron.openapi import render_openapi

SPEC_PATH = Path(__file__).resolve().parents[1] / "openapi.json"


def test_the_committed_openapi_description_is_current():
    """The CI compares this file between versions, so it must match the code.
    To update it, run `just openapi`."""
    assert SPEC_PATH.read_text(encoding="utf-8") == render_openapi(), (
        "Run `just openapi`."
    )
