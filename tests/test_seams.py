"""Which modules may not know each other.

`ingest` reads logs and `fort_views` answers questions about a whole fort. They
were one file of 2,466 lines in which neither half used the other, and one
convenient import would quietly make them one again.
"""

import ast

import pytest

from luahost import REPO


def imported_by(source):
    """Every module name an import statement mentions, wherever it stands."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(part for alias in node.names for part in alias.name.split("."))
        elif isinstance(node, ast.ImportFrom):
            names.update((node.module or "").split("."))
            names.update(alias.name for alias in node.names)
    return names


@pytest.mark.parametrize("module, other", [("ingest", "fort_views"),
                                           ("fort_views", "ingest")])
def test_reading_logs_and_answering_about_a_fort_stay_apart(module, other):
    assert other not in imported_by((REPO / "analysis" / f"{module}.py").read_text("utf-8"))


def test_nothing_reaches_into_the_private_half_of_fort_views():
    """Seven modules did, before the split."""
    reached = [f"{path.name}: {alias.name}"
               for folder in ("analysis", "bard")
               for path in (REPO / folder).glob("*.py")
               for node in ast.walk(ast.parse(path.read_text("utf-8")))
               if isinstance(node, ast.ImportFrom)
               and (node.module or "").split(".")[-1] == "fort_views"
               for alias in node.names if alias.name.startswith("_")]
    assert reached == []
