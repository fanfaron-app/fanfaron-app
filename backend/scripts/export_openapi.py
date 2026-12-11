#!/usr/bin/env python
"""Write the OpenAPI description of the API to `openapi.json`.

Run after any change to a route or to what it reads or sends, then commit the
file. The tests fail while it is out of date.
"""

from pathlib import Path

from fanfaron.openapi import render_openapi

SPEC_PATH = Path(__file__).resolve().parents[1] / "openapi.json"

if __name__ == "__main__":
    SPEC_PATH.write_text(render_openapi(), encoding="utf-8")
    print(f"Wrote {SPEC_PATH}")
