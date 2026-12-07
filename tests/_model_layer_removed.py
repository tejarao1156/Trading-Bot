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
``tests/test_spy_and_qqq_are_gone.py`` pins that nothing on the second list is still on the tree. The module keeps its name. G0 of the 5 Dec 2026 removal (plan X11) adds a fourth list, ``tests/fixtures/removed_with_the_removal_of_5_dec_2026.json`` (``files``, ``tests`` and
``folders``, written from git by the group that deletes them; it starts empty), and the helpers ``exists_or_removed``, ``read_unless_removed``, ``import_unless_removed`` and
``import_if_present``: a kept test reads a removed file or imports a removed module lazily, and it skips (or leaves the check out) only when the name is on the list and the
file is absent. These test files import it: the CLAUDE.md entry tests that check the names an old entry cites (``test_capability_level_claude_md_entry.py``,
``test_decision_rows_claude_md_entry.py``, ``test_evening_20_nov_claude_md_entries.py``, ``test_half_day_rehearsal_claude_md_entry.py``, ``test_learning_loop_claude_md_entry.py``,
``test_long_term_stop_claude_md_entry.py``, ``test_night_21_nov_claude_md_entries.py``, ``test_operator_set_rows_claude_md_entry.py``, ``test_remove_spy_qqq_claude_md_entry.py``,
``test_replay_r7_claude_md_entry.py``, ``test_review_learns_claude_md_entry.py``, ``test_state_archive_claude_md_entry.py``, ``test_ui_layout_c_group1_claude_md_entry.py`` and
``test_ui_steps_1_and_2_claude_md_entry.py``), ``test_pyth_is_gone.py``, ``test_spy_and_qqq_are_gone.py`` and ``test_the_removed_names_list.py``. A test file that starts to import
it is added to this list (``tests/test_pyth_is_gone.py`` holds the list to the tree).
"""
from __future__ import annotations

import importlib
import json
import pathlib

import pytest

_FIXTURES = pathlib.Path(__file__).parent / "fixtures"
_DATA = json.loads((_FIXTURES / "removed_with_the_model_layer.json").read_text())
_MARKET = json.loads((_FIXTURES / "removed_with_the_market_lane.json").read_text())
_PYTH = json.loads((_FIXTURES / "removed_with_pyth.json").read_text())
_ONE_STRATEGY = json.loads((_FIXTURES / "removed_with_the_removal_of_5_dec_2026.json").read_text())
BASE = _DATA["base"]
FILES: frozenset[str] = (frozenset(_DATA["files"]) | frozenset(_MARKET["files"]) | frozenset(_PYTH["files"]) | frozenset(_ONE_STRATEGY["files"]))
TESTS: frozenset[str] = (frozenset(_DATA["tests"]) | frozenset(_MARKET["tests"]) | frozenset(_PYTH["tests"]) | frozenset(_ONE_STRATEGY["tests"]))
FOLDERS = ("src/tbot/llm/", "src/tbot/agents/", *_ONE_STRATEGY["folders"])


def removed_path(path: str) -> bool:
    """True when ``path`` was deleted by a removal (a listed file, or anything under a listed folder)."""
    return path in FILES or path.startswith(FOLDERS)


def removed_test(name: str) -> bool:
    return name in TESTS


def exists_or_removed(root: pathlib.Path, rel: str) -> bool:
    """True when ``rel`` is on the tree, or is absent and on the removed-names list. A path that is absent and NOT on the list stays False (a typo or a rename still fails)."""
    return (root / rel).exists() or removed_path(rel)


def read_unless_removed(root: pathlib.Path, rel: str) -> str:
    """The text of ``rel``; the calling test SKIPS when the file is absent and on the removed-names list (a kept test must pass on the rollback tree, where the file is
    back, and on the removal head, where it is gone). A file that is absent and not on the list raises ``FileNotFoundError``."""
    path = root / rel
    if path.exists():
        return path.read_text()
    if removed_path(rel):
        pytest.skip(f"{rel} was removed (it is on the removed-names list)")
    raise FileNotFoundError(rel)


def import_unless_removed(module: str):
    """Import ``module`` lazily; the calling test SKIPS when the module is missing and its file is on the removed-names list. A module that is missing and NOT on the list, and
    a present module whose own import fails, still raise: the skip is for the module asked for only."""
    try:
        return importlib.import_module(module)
    except ModuleNotFoundError as error:
        missing = error.name or ""
        if missing == module or module.startswith(missing + "."):
            base = "src/" + module.replace(".", "/")
            if removed_path(base + ".py") or removed_path(base + "/__init__.py") or removed_path(base + "/"):
                pytest.skip(f"{module} was removed (it is on the removed-names list)")
        raise


def import_if_present(module: str):
    """Import ``module`` lazily; ``None`` when it is missing and its file is on the removed-names list (the caller then leaves out the checks that need it and keeps the
    rest). A module that is missing and NOT on the list raises, as for ``import_unless_removed``."""
    try:
        return import_unless_removed(module)
    except pytest.skip.Exception:
        return None
