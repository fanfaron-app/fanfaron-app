"""The backend links only to the pages listed in `data/app-paths.txt`.

The frontend checks that each listed page exists. Together, the two tests keep
the links in e-mails, notifications and exports working when a page moves.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

from fanfaron.services.share_links import SHARE_LETTERS

SOURCES = Path(__file__).parent.parent / "src" / "fanfaron"
LISTED = Path(__file__).parent / "data" / "app-paths.txt"

# The sections of a band, where a notification's page starts.
BAND_SECTIONS = re.compile(
    r"(events|announcements|expenses|partitions|activity|settings)/"
)
SHORT_LINK = re.compile(r"/(\w)/\{code\}")


def _render(node: ast.expr) -> tuple[str, list[str]]:
    """The text of a string, with `{}` for each value put in, and those values."""
    if isinstance(node, ast.Constant):
        return str(node.value), []

    assert isinstance(node, ast.JoinedStr)
    text, values = "", []
    for part in node.values:
        if isinstance(part, ast.FormattedValue):
            text += "{}"
            values.append(ast.unparse(part.value))
        else:
            text += str(ast.literal_eval(part))

    return text, values


def _sets_page(node: ast.AST) -> bool:
    """Whether a node passes `page=…` or assigns `page = …`."""
    if isinstance(node, ast.keyword):
        return node.arg == "page"

    return isinstance(node, ast.Assign) and any(
        isinstance(target, ast.Name) and target.id == "page" for target in node.targets
    )


def _band_pages(tree: ast.Module) -> Iterator[ast.expr]:
    """The strings given as the page a notification opens."""
    for node in ast.walk(tree):
        if _sets_page(node):
            assert isinstance(node, ast.keyword | ast.Assign)
            yield from _strings(node.value)


def _strings(node: ast.expr) -> Iterator[ast.expr]:
    """The strings an expression can take, through `a if c else b`."""
    if isinstance(node, ast.IfExp):
        yield from _strings(node.body)
        yield from _strings(node.orelse)
    elif isinstance(node, ast.JoinedStr) or (
        isinstance(node, ast.Constant) and isinstance(node.value, str)
    ):
        yield node


def _link(node: ast.expr, band_page: bool) -> str | None:
    """The page a string links to, with `{}` for each value, or None."""
    text, values = _render(node)
    if values[:1] == ["settings.app_url"] and text.startswith("{}/"):
        path = text.removeprefix("{}").split("#")[0]
        if path.startswith("/api/") or path == "/{}":
            return None
    elif text.startswith("/fanfare/{}/"):
        path = text
    elif band_page or (isinstance(node, ast.JoinedStr) and BAND_SECTIONS.match(text)):
        path = f"/fanfare/{{}}/{text}"
    else:
        return None

    # `/fanfare/{}/{}` puts a page together: its parts are checked where they
    # are written.
    if path.startswith("/fanfare/{}/") and set(path.split("/")[3:]) == {"{}"}:
        return None

    return path


def _built_links() -> dict[str, list[str]]:
    """Each page the backend links to, with where each link is written."""
    found: dict[str, list[str]] = {}
    for source in sorted(SOURCES.rglob("*.py")):
        tree = ast.parse(source.read_text())
        pages = {id(node) for node in _band_pages(tree)}
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr | ast.Constant):
                continue

            if isinstance(node, ast.Constant) and id(node) not in pages:
                continue

            link = _link(node, id(node) in pages)
            if link is not None:
                where = f"{source.relative_to(SOURCES)}:{node.lineno}"
                found.setdefault(link, []).append(where)

    return found


def _listed() -> list[str]:
    """The pages listed in the file, comments left out."""
    lines = LISTED.read_text().splitlines()
    return [line for line in lines if line and not line.startswith("#")]


def test_the_backend_links_only_to_listed_pages():
    """Each page the backend links to is listed, and each listed page is
    still linked to."""
    listed = {
        re.sub(r"\{\w+\}", "{}", line)
        for line in _listed()
        if not SHORT_LINK.fullmatch(line)
    }
    built = _built_links()

    assert {link: built[link] for link in built.keys() - listed} == {}
    assert listed - built.keys() == set()


def test_the_listed_short_links_are_the_backends():
    """The file lists one short link per letter the backend knows."""
    letters = {
        match.group(1) for line in _listed() if (match := SHORT_LINK.fullmatch(line))
    }

    assert letters == SHARE_LETTERS.keys()
