import re
from pathlib import Path

from fanfaron.errors import ErrorCode

FRONTEND_ERRORS = Path(__file__).parents[2] / "frontend" / "src" / "lib" / "errors.ts"


def test_every_error_code_has_a_client_message():
    """The client lists the same codes, so none reaches the user untranslated."""
    source = FRONTEND_ERRORS.read_text()
    table = source.split("const MESSAGES = {", 1)[1].split("} satisfies", 1)[0]
    client_codes = set(re.findall(r"^    (\w+):", table, re.MULTILINE))

    assert client_codes == {code.value for code in ErrorCode}
