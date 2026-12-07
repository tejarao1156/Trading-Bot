"""G0 of the 5 Dec 2026 removal (plan X13): the 15 entry tests that applied their revert order at "the commit that last edited this test" now pin it.

The mistake this guards: a test that finds its anchor with ``git log -1 -- <this file>`` moves its anchor every time someone edits it. The removal
edits these tests (G0 pins them, later groups accept dated notes), so each edit would move the commit at which the stated revert order is applied,
and the order, written for the old commit, would conflict. Each test now holds ``ORDER_AT``: the commit that was its own last edit before the
removal. ``tests/test_daily_invariants_claude_md_entry.py`` reverts every commit that edited it, so it pins that whole list (``ENTRY_COMMITS``).

These checks read the source text of the 15 files and ask git. Where there is no ``.git`` (an export) the git half skips, as the entry tests do
(plan X20: run them from a ``git clone --shared``).
"""
from __future__ import annotations

import ast
import itertools
import os
import pathlib
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

PINS = {
    "tests/test_cache_boot_warning_claude_md_entry.py": "78eb0af8",
    "tests/test_decision_rows_claude_md_entry.py": "d52d08db",
    "tests/test_evening_arms_claude_md_entry.py": "34d2eecf",
    "tests/test_monday_rules_claude_md_entry.py": "18bdc9a3",
    "tests/test_more_tesla_warm_batches_claude_md_entry.py": "65937bf6",
    "tests/test_money_figures_claude_md_entry.py": "470f318c",
    "tests/test_reachable_range_claude_md_entry.py": "71abfab8",
    "tests/test_remove_pyth_claude_md_entry.py": "1590431c",
    "tests/test_remove_spy_qqq_claude_md_entry.py": "b1c52a8e",
    "tests/test_stall_tracer_off_claude_md_entry.py": "643c8f53",
    "tests/test_take_profit_shadow_claude_md_entry.py": "260e317a",
    "tests/test_night_quote_claude_md_entry.py": "d6f31c75",
    "tests/test_ui_layout_c_group1_claude_md_entry.py": "0fef1a6d",
    "tests/test_replay_r7_claude_md_entry.py": "a2c4e104",
    # 7 Dec 2026 (G1 fix round, F1): the two entry tests of the F2 go-live head; each pins its own last edit at d8fd691d.
    "tests/test_long_term_f2_gate_claude_md_entry.py": "d83b5766",
    "tests/test_gap_max_shadow_claude_md_entry.py": "d8fd691d",
}
"""The 14 tests with one anchor each; the value is the commit that last edited the test at ``34d2eecf``. Two more (F2 gate, practice copy) since 7 Dec 2026: their value is the commit that last edited them at ``d8fd691d``."""

INVARIANTS_TEST = "tests/test_daily_invariants_claude_md_entry.py"
INVARIANTS_COMMITS = ("acc15250", "c6aab11e", "39ec1905", "f830b35f", "f9581f57")
"""The 15th test reverts every commit that edited it, newest first; its list is pinned as a whole."""

ALL_TESTS = (*PINS, INVARIANTS_TEST)


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(*args):
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=120, env=_clean_env())


def _has_git() -> bool:
    return (ROOT / ".git").exists()


def _tree(path: str) -> ast.Module:
    return ast.parse((ROOT / path).read_text())


def _constants(call: ast.Call) -> list:
    return [a.value if isinstance(a, ast.Constant) else None for a in call.args]


def _root_log_calls(path: str):
    """Every ``_git(ROOT, "log", ...)`` call of the file, as the list of its constant arguments (None for a name)."""
    found = []
    for node in ast.walk(_tree(path)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_git" and node.args
                and isinstance(node.args[0], ast.Name) and node.args[0].id == "ROOT"):
            consts = _constants(node)[1:]
            if consts and consts[0] == "log":
                found.append(consts)
    return found


def _module_string(path: str, name: str):
    for node in _tree(path).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id == name:
            return ast.literal_eval(node.value)
    return None


@pytest.mark.parametrize("path", ALL_TESTS)
def test_an_entry_test_found_its_revert_anchor_by_asking_git_for_its_last_edit(path):
    """A ``git log ... --format=%H -- <file>`` on the repository, with no revision before the ``--``, names the newest edit of the file: after any later
    edit it names another commit, and the stated revert order no longer applies there. A revision before the ``--`` (the pin) is the cure."""
    bad = [c for c in _root_log_calls(path)
           if "--format=%H" in c and c.index("--format=%H") + 1 < len(c) and c[c.index("--format=%H") + 1] == "--"]
    assert not bad, f"{path} asks git for the last edit of a file with no pinned revision: {bad}"


@pytest.mark.parametrize("path,pin", sorted(PINS.items()))
def test_an_entry_test_lost_the_pin_of_its_revert_anchor(path, pin):
    """Each of the 14 tests holds ``ORDER_AT``, the plan's anchor, as a module constant."""
    assert _module_string(path, "ORDER_AT") == pin, f"{path} does not pin ORDER_AT = {pin!r}"


@pytest.mark.parametrize("path,pin", sorted(PINS.items()))
def test_a_pinned_anchor_is_not_a_commit_that_edited_the_test(path, pin):
    """The anchor must be a commit of this repository that edited the test (the last such commit on its own history)."""
    if not _has_git():
        pytest.skip("no .git here (an export): run this from a git clone --shared (plan X20)")
    probe = _git("cat-file", "-e", f"{pin}^{{commit}}")
    assert probe.returncode == 0, f"{pin} is not a commit of this repository: {probe.stderr.strip()[:200]}"
    last = _git("log", "-1", "--format=%H", pin, "--", path).stdout.strip()
    assert last.startswith(pin), f"{pin} is not a commit that edited {path} (the newest edit at or before it is {last[:8]})"
    assert _git("merge-base", "--is-ancestor", pin, "HEAD").returncode == 0, f"{pin} is not an ancestor of HEAD"


def test_the_daily_invariants_test_lost_the_pin_of_its_commit_list():
    """The 15th test reverts the commits that edited it; the list is pinned, newest first, and each is a commit that edited the file."""
    assert _module_string(INVARIANTS_TEST, "ENTRY_COMMITS") == INVARIANTS_COMMITS, "the commit list of the daily-invariants entry test is not pinned"
    if not _has_git():
        pytest.skip("no .git here (an export): run this from a git clone --shared (plan X20)")
    for sha in INVARIANTS_COMMITS:
        assert _git("cat-file", "-e", f"{sha}^{{commit}}").returncode == 0, f"{sha} is not a commit of this repository"
        assert _git("log", "-1", "--format=%H", sha, "--", INVARIANTS_TEST).stdout.strip().startswith(sha), f"{sha} did not edit {INVARIANTS_TEST}"
    for newer, older in itertools.pairwise(INVARIANTS_COMMITS):
        assert _git("merge-base", "--is-ancestor", older, newer).returncode == 0, f"{older} is not an ancestor of {newer}"


def test_the_pin_guard_can_fail():
    """A guard on the guard: the AST check above sees an unpinned call, so a planted one is found."""
    planted = ast.parse('x = _git(ROOT, "log", "-1", "--format=%H", "--", THIS)').body[0].value
    consts = _constants(planted)[1:]
    assert consts[consts.index("--format=%H") + 1] == "--"
    pinned = ast.parse('x = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS)').body[0].value
    consts = _constants(pinned)[1:]
    assert consts[consts.index("--format=%H") + 1] is None
