"""D12 (25 Nov 2026): what the removal of the model layer took out, as an explicit list.

CLAUDE.md is append-only: its older entries still name the files, tests and constants of the model layer,
and the meta tests that check those names against the tree must not fail on a removal made on purpose.
``tests/fixtures/removed_with_the_model_layer.json`` holds every file deleted and every test function
removed since ``af6915bf`` (the live head before the removal), written from git by one script run at the
end of the build. A name that is not on the list and is missing from the tree still fails the test, so a
typo or a rename elsewhere is still caught.

S1 (25 Nov 2026) adds a second list, ``tests/fixtures/removed_with_the_market_lane.json``, for the SPY and QQQ market lane that the operator
removed on the evening of 25 Nov 2026, after D12 had gone live (its module and four test files, and the hand-run ETF probe with its test file, since
``58cd44ec``). P1 (26 Nov 2026) adds a third list, ``tests/fixtures/removed_with_pyth.json``, for the Pyth standby price source (its two test files and the
Pyth tests inside three others, since ``b1c52a8e``). The three lists are merged here, so every meta test that reads ``removed_path`` and
``removed_test`` tolerates all three removals; ``tests/test_pyth_is_gone.py`` pins that nothing on the third list is still on the tree.
``tests/test_spy_and_qqq_are_gone.py`` pins that nothing on the second list is still on the tree. The module keeps its name, and seven test files
import it: the five CLAUDE.md entry tests that check the names an old entry cites (``test_capability_level_claude_md_entry.py``,
``test_learning_loop_claude_md_entry.py``, ``test_night_21_nov_claude_md_entries.py``, ``test_operator_set_rows_claude_md_entry.py`` and
``test_state_archive_claude_md_entry.py``), ``test_spy_and_qqq_are_gone.py`` and ``test_pyth_is_gone.py``.
"""
from __future__ import annotations

import json
import pathlib

_FIXTURES = pathlib.Path(__file__).parent / "fixtures"
_DATA = json.loads((_FIXTURES / "removed_with_the_model_layer.json").read_text())
_MARKET = json.loads((_FIXTURES / "removed_with_the_market_lane.json").read_text())
_PYTH = json.loads((_FIXTURES / "removed_with_pyth.json").read_text())
BASE = _DATA["base"]
FILES: frozenset[str] = frozenset(_DATA["files"]) | frozenset(_MARKET["files"]) | frozenset(_PYTH["files"])
TESTS: frozenset[str] = frozenset(_DATA["tests"]) | frozenset(_MARKET["tests"]) | frozenset(_PYTH["tests"])
FOLDERS = ("src/tbot/llm/", "src/tbot/agents/")


def removed_path(path: str) -> bool:
    """True when ``path`` was deleted with the model layer (a listed file, or anything under its two folders)."""
    return path in FILES or path.startswith(FOLDERS)


def removed_test(name: str) -> bool:
    return name in TESTS
