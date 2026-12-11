"""The app sends the versions of the texts it showed: they must be the
server's, or every subscription is refused."""

import re
from pathlib import Path

from fanfaron.services.billing import MANDATE_TEXT_VERSION, SALES_TERMS_VERSION

FRONTEND_BILLING = (
    Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "billing.ts"
)


def _constant(name: str) -> str:
    """A string constant of the app's billing module."""
    found = re.search(
        rf"export const {name} = '([^']+)';", FRONTEND_BILLING.read_text()
    )
    assert found is not None, name
    return found.group(1)


def test_the_app_shows_the_current_texts():
    """The sales terms and the mandate text the app shows are the server's."""
    assert _constant("SALES_TERMS_VERSION") == SALES_TERMS_VERSION
    assert _constant("MANDATE_TEXT_VERSION") == MANDATE_TEXT_VERSION
