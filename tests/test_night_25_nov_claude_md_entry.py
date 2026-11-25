"""NIGHT-BUILD 24-25 NOV 2026: the CLAUDE.md paragraph of the night build says what is true.

The paragraph is the record of what the night joined, in what order, and how to take it out. Each test is named after the
mistake it prevents. Git history is not in every export of the repository (a ``git archive`` has none): a test that needs
it skips there.
"""
from __future__ import annotations

import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
TEXT = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
HEADER = "**Rollback order of the night build 24-25 Nov 2026, and his words for it.**"
BASE = "20529576"
LAST_BEFORE_THE_STEP = "d6a63a4e"  # the last join fix; the CLAUDE.md step sits on top of it
NOT_MERGES = ("43bdd09a", "6ddf5613", "408b5b96", "d6a63a4e")
ITEMS = (
    "(1) OPERATOR-SET-ROWS", "(2) LONG-TERM-SESSION-END-STALE", "(3) LONG-TERM-STOP-COUNT", "(4) REPLAY-R7",
    "(5) DECISION-ROWS", "(6) STALL-TRACER-OFF", "(7) HALF-DAY-REHEARSAL", "(8) CAPABILITY-LEVEL-SRC",
    "(9) CACHE-BOOT-WARNING", "(10) DAILY-INVARIANTS", "(11) HOST-CLOCK-ALARM", "(12) WHATIF-REGRADE",
    "(13) MONEY-FIGURES",
)


def _block() -> str:
    start = TEXT.index(HEADER)
    end = TEXT.index("\n---\n", start)
    return TEXT[start:end]


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=60)


def _need_history() -> None:
    probe = _git("cat-file", "-e", f"{BASE}^{{commit}}")
    if probe.returncode != 0:
        pytest.skip("no git history in this export (the night build's commits are not here)")


def test_the_night_paragraph_was_missing_or_written_twice():
    assert TEXT.count(HEADER) == 1
    block = _block()
    for needle in ("**What the night shipped, said plainly", "**What the night did not do, said plainly.**",
                   "**What waits for the market, said plainly.**", "**Rollback order of the night build.**"):
        assert needle in block, needle


def test_the_night_items_were_listed_out_of_order_or_not_all_of_them():
    block = _block()
    at = [block.index(item) for item in ITEMS]
    assert at == sorted(at), "the items are not listed in their numbered order"


def test_a_commit_the_night_paragraph_names_does_not_exist():
    _need_history()
    named = sorted(set(re.findall(r"`([0-9a-f]{8})`", _block())))
    assert BASE in named and LAST_BEFORE_THE_STEP in named
    missing = [c for c in named if _git("cat-file", "-e", f"{c}^{{commit}}").returncode != 0]
    assert missing == [], f"commits named in the night paragraph that git does not know: {missing}"


def test_the_first_parent_count_the_paragraph_gives_was_not_the_real_one():
    _need_history()
    listed = _git("rev-list", "--first-parent", f"{BASE}..{LAST_BEFORE_THE_STEP}")
    assert listed.returncode == 0, listed.stderr
    commits = listed.stdout.split()
    assert f"({len(commits)} commits:" in _block(), f"the paragraph does not say {len(commits)} commits"
    for sha in NOT_MERGES:
        parents = _git("rev-list", "--parents", "-n1", sha).stdout.split()
        assert len(parents) == 2, f"{sha} is a merge, the paragraph says it is not"
    merges = [c for c in commits if len(_git("rev-list", "--parents", "-n1", c).stdout.split()) == 3]
    assert len(merges) == len(commits) - len(NOT_MERGES) == 14


def test_the_rollback_text_trusted_a_list_of_no_merges_commits():
    block = _block()
    assert "`git revert --no-commit -m 1`" in block
    assert "A list of `--no-merges` commits does NOT apply here" in block
    assert "git rev-list --first-parent 20529576..d6a63a4e" in block


def test_the_night_paragraph_used_a_long_dash():
    assert "—" not in _block()
