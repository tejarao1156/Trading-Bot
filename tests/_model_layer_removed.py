"""D12 (25 Nov 2026): what the removal of the model layer took out, as an explicit list.

CLAUDE.md is append-only: its older entries still name the files, tests and constants of the model layer,
and the meta tests that check those names against the tree must not fail on a removal made on purpose.
``tests/fixtures/removed_with_the_model_layer.json`` holds every file deleted and every test function
removed since ``af6915bf`` (the live head before the removal), written from git by one script run at the
end of the build. A name that is not on the list and is missing from the tree still fails the test, so a
typo or a rename elsewhere is still caught.
"""
from __future__ import annotations

import json
import pathlib

_DATA = json.loads((pathlib.Path(__file__).parent / "fixtures" / "removed_with_the_model_layer.json").read_text())
BASE = _DATA["base"]
FILES: frozenset[str] = frozenset(_DATA["files"])
TESTS: frozenset[str] = frozenset(_DATA["tests"])
FOLDERS = ("src/tbot/llm/", "src/tbot/agents/")


def removed_path(path: str) -> bool:
    """True when ``path`` was deleted with the model layer (a listed file, or anything under its two folders)."""
    return path in FILES or path.startswith(FOLDERS)


def removed_test(name: str) -> bool:
    return name in TESTS
