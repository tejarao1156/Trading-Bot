"""The CLAUDE.md entry of STALL-TRACER-OFF (25 Nov 2026), held to the code and to the files it names.

The entry "The stall tracer hung the live loop, and it is off" sits in section 6 before the learning-archive entry, with a dated
pointer at the end of the W2-MONEY entry (item 6, M-6, N2b). These tests read text and apply the stated rollback in a throwaway
clone at the commit that last edited THIS file (never at HEAD: at a join head other items have edited ``src/tbot/app.py``).
He gave no words about this fix; the entry says so and quotes only the delegation words the coordinator read as his.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess

import pytest

import tbot.app as app_module

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The stall tracer hung the live loop, and it is off (STALL-TRACER-OFF, 25 Nov 2026)"
POINTER = '*Amended 25 Nov 2026 (STALL-TRACER-OFF; the entry "The stall tracer hung the live loop" in section 6).*'
W2_MONEY = "- **Paper sells AT the exact target and stop (LONG-TERM-EDGE and LADDER-EDGE)"
BASE = "20529576"
CODE_COMMIT = "72531b1a91fc1e4bdde83892239c28f3a58057f2"
DOC_COMMIT = "082659947fdf05f02610a99698f1a1561ec80831"
CODE_COMMITS = [DOC_COMMIT, CODE_COMMIT]
"""The two commits that changed `src/tbot/app.py`, newest first: the docstring correction after the verifier, then the code commit."""
THIS = "tests/test_stall_tracer_off_claude_md_entry.py"
ORDER_AT = "643c8f53"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
QUOTE = "i am sleeping auto intelligently approve items and complete by tmw mng"
TRANSCRIPT = pathlib.Path(os.environ.get("TBOT_TRANSCRIPT") or (
    pathlib.Path.home() / ".claude/projects/-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git/bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"))
"""The session transcript: ``TBOT_TRANSCRIPT`` when set (the guarded runner points HOME at a scratch folder, so the home default is not found there and
the quotation test skipped; plan X20 runs it with the variable set), else the home default."""


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    stops = [i for i in (CLAUDE.find("\n- **", begin + 1), CLAUDE.find("\n## ", begin + 1)) if i != -1]
    return _flat(CLAUDE[begin:min(stops)])


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def test_the_entry_was_filed_twice_or_not_at_all():
    assert CLAUDE.count(LEAD) == 1
    assert CLAUDE.count(POINTER) == 1
    assert CLAUDE.index(W2_MONEY) < CLAUDE.index(POINTER), "the pointer sits before the entry it amends"
    assert CLAUDE.index(POINTER) < CLAUDE.find("\n- **", CLAUDE.index(W2_MONEY) + 1), "the pointer sits outside the W2-MONEY entry"


def test_the_entry_says_what_the_code_does():
    entry = _entry()
    assert app_module.TAIL_TRACE_AFTER_S == 0.0
    for needle in ("TAIL_TRACE_AFTER_S", "`0.0` (off)", "_disarm_tail_tracer", "cancel_dump_traceback_later", "PyUnstable_InterpreterFrame_GetLine",
                   "loop stalled for 316s", "kickstart", "NOT recommended", "He gave no words about it", "Not locked to paper in code"):
        assert needle in entry, f"the entry does not say: {needle}"


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry()
    files = ["src/tbot/app.py", "tests/test_the_stall_tracer_wedged_the_live_loop.py", THIS, "tests/test_the_tail_stall_tracer.py",
             "docs/research/loop-stall-2026-11-25-0250-et.txt"]
    for rel in files:
        assert rel in entry, f"{rel} is not named in the entry"
        assert (ROOT / rel).exists(), f"{rel} does not exist"
    tests_text = (ROOT / "tests/test_the_stall_tracer_wedged_the_live_loop.py").read_text()
    for name in ("test_the_stall_tracer_shipped_on_and_wedged_the_live_loop", "test_a_cycle_with_the_shipped_default_asked_faulthandler_for_nothing",
                 "test_a_stuck_dump_thread_blocked_the_loop_in_the_cancel", "test_a_stuck_dump_thread_blocked_the_loop_in_the_arm"):
        assert f"def {name}(" in tests_text and name in entry


def test_the_quoted_words_are_his_and_were_typed_at_01_47_18_et():
    if not TRANSCRIPT.exists():
        pytest.skip("no session transcript here")
    found = None
    with TRANSCRIPT.open(encoding="utf-8", errors="replace") as fh:
        for line in fh:
            if QUOTE not in line or "queued_command" not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("type") == "attachment" and "human" in json.dumps(d.get("attachment", {})):
                found = d.get("timestamp")
                break
    assert found is not None, "his words were not found as a typed message in the transcript"
    assert found.startswith("2026-11-25T06:47:18"), found      # 01:47:18 ET (UTC-5)
    assert QUOTE in _entry() and "01:47:18 ET" in _entry()


def test_the_stated_revert_order_did_not_apply():
    """The code commit is reverted in a throwaway clone at the commit that last edited this test; ``src/tbot/app.py`` then
    equals the base text. A sha that is not in the history FAILS when there is a ``.git``; it skips only with no ``.git``."""
    if not (ROOT / ".git").exists() or shutil.which("git") is None:
        pytest.skip("no git here (an export): the order cannot be applied")
    for sha in CODE_COMMITS:
        have = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert have.returncode == 0, f"{sha} is not a commit of this repository (a squash or a rebase?)"
    base = _git(ROOT, "cat-file", "-e", f"{BASE}^{{commit}}")
    assert base.returncode == 0, f"{BASE} is not a commit of this repository"
    last = _git(ROOT, "log", "-1", "--no-merges", "--format=%H", ORDER_AT, "--", THIS)
    at = last.stdout.strip()
    assert last.returncode == 0 and at.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {THIS}"
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        clone = pathlib.Path(tmp) / "clone"
        made = _git(tmp, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
        assert made.returncode == 0, made.stderr[:200]
        assert _git(clone, "checkout", "--detach", "-q", at).returncode == 0
        done = _git(clone, "revert", "--no-commit", *CODE_COMMITS)
        assert done.returncode == 0, f"git revert --no-commit {' '.join(CODE_COMMITS)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
        same = _git(clone, "diff", "--quiet", BASE, "--", "src/tbot/app.py")
        assert same.returncode == 0, f"src/tbot/app.py is not the text of {BASE} after the revert"


def test_the_entry_gave_a_false_account_of_the_forced_restart():
    """The first text said the watchdog's forced restart starts a new loop thread that blocks in the arm, that the dashboard's threads queue
    behind the shared write lock, and that 14 of 15 dumps finished. The independent verifier read the code and the log: the watchdog only
    sets a flag (the supervisor calls run() on the same thread), the blocked call is the cancel, which waits while holding the GIL (so the
    watchdog is frozen too and cannot rescue the wedge), and 13 finished and 2 hung. The entry and the docstring say so."""
    entry = _entry()
    for false in ("starts a new loop thread that blocks in the arm", "queue behind the shared write lock", "14 finished", "the new loop thread wrote one line"):
        assert false not in entry, f"the entry still says: {false}"
    for needle in ("13 finished and 2 hung", "it only sets a flag", "cannot rescue this wedge", "holding the GIL", "04:41:17 ET"):
        assert needle in entry, f"the entry does not say: {needle}"
    doc = (ROOT / "src" / "tbot" / "app.py").read_text()
    assert "the new loop thread blocked in the next arm" not in doc and "the watchdog only sets a flag" in doc
