"""The CLAUDE.md entry of the F2 gate (LONG-TERM-F2-GATE, 6-7 Dec 2026), held to the code, to the transcript and to git.

The entry sits in section 4 after LONG-TERM-STOP-2READINGS. Five dated notes in older entries and one paragraph at the top of the file (the rollback order)
belong to it. These tests read text, so each says what it protects, and each is named after the mistake it prevents.

His words are compared with the session transcript of 6 Dec 2026 when it is on this machine (``TBOT_TRANSCRIPT_F2``, or the file of session
``55d982db`` under the home folder taken from the password database, because the guarded runner points ``HOME`` at a scratch folder); otherwise that test
skips. The revert order is applied at the commit that LAST edited this file (never at HEAD): that commit is the go-live head, which holds the entry, the
order and the go-live values of the change row. A test that edits this file later moves the anchor: pin it with a constant then (the ``ORDER_AT`` pattern).
"""
from __future__ import annotations

import mmap
import os
import pathlib
import pwd
import re
import subprocess
import tempfile

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
BASE = "34d2eecf"
"""The live ``base_tsla`` the build started from (the lean join of 29 Nov 2026). The revert order leaves exactly this tree."""
ORDER_AT = "d83b5766"
"""The commit the stated revert order is applied at: this test's own last edit at the F2 go-live head (7 Dec 2026, G1 of the removal, plan X13). Pinned and not found with ``git log -1``: a later edit of this file would move a found anchor."""
THIS = "tests/test_long_term_f2_gate_claude_md_entry.py"
TRANSCRIPT_NAME = "55d982db-e68e-4765-b261-c38b7ce86505.jsonl"
PROJECT = "-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git"

START = "- **long_term buys only when his 1, 5 and 15-minute rule passes: the F2 gate in front of long_term's own buy"
END = "\n- **The operator's own settings rows stand through a bare `config_sync --apply`"
PREV = "- **One give-back record and one trend record for each `long_term` lot"
TOP_START = "**Rollback order of the F2 gate (Mon 7 Dec 2026, LONG-TERM-F2-GATE).**"
NOTE = "*Amended 7 Dec 2026 (LONG-TERM-F2-GATE"
DAY = "2026-12-06"


def _flat(text: str) -> str:
    return " ".join(text.split())


ENTRY = CLAUDE[CLAUDE.index(START):CLAUDE.index(END, CLAUDE.index(START))] if START in CLAUDE else ""


def _paragraph(head: str) -> str:
    at = ENTRY.index(head)
    end = ENTRY.find("\n\n", at)
    return ENTRY[at:end if end != -1 else len(ENTRY)]


def test_the_entry_was_written_in_the_wrong_section():
    """Section 4, right after the per-lot shadow records and before the operator's own settings rows (7 Dec 2026: it first stood right after the
    stop's second reading, inside the span `tests/test_monday_rules_claude_md_entry.py` reads as that entry, and two of its tests failed)."""
    assert ENTRY, "the entry is missing"
    s4, s5 = CLAUDE.index("\n## 4. Risk and money"), CLAUDE.index("\n## 5. Learning integrity")
    at = CLAUDE.index(START)
    assert s4 < at < s5, "the entry is not in section 4"
    prev = CLAUDE.index(PREV)
    assert prev < at and "\n- **" not in CLAUDE[CLAUDE.index("\n", prev):at], "the entry does not follow LONG-TERM-SHADOW-PER-LOT"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry ends at the next top-level bullet; nothing of the next entry is in it, and its lead names it once."""
    assert ENTRY.count("\n- **") == 0 and ENTRY.count("(LONG-TERM-F2-GATE, 6-7 Dec 2026)") == 1
    assert "The operator's own settings rows stand through a bare" not in ENTRY


def _transcript() -> pathlib.Path | None:
    named = os.environ.get("TBOT_TRANSCRIPT_F2")
    if named and pathlib.Path(named).is_file():
        return pathlib.Path(named)
    home = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
    path = home / ".claude" / "projects" / PROJECT / TRANSCRIPT_NAME
    return path if path.is_file() else None


def _timed_quotes(text: str) -> list[tuple[str, str]]:
    """Each double-quoted span of ``text`` with the last ``HH:MM:SS ET`` time written before it."""
    out, last = [], None
    for m in re.finditer(r'(\d\d:\d\d:\d\d) ET|"([^"]+)"', text):
        if m.group(1):
            last = m.group(1)
        else:
            out.append((m.group(2), last))
    return out


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every double-quoted span of the His-words paragraph, and of the R17 note, is a message of his or a dialog answer of his found at the Eastern time
    written before it (a paraphrase in quotation marks reached this file as his words more than once)."""
    from tests.test_long_term_stop_10_claude_md_entry import _dialog_in_transcript
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    head = _paragraph("**His words")
    pairs = _timed_quotes(head)
    note_at = CLAUDE.index(NOTE + "; the entry of that name in section 4)")
    pairs += _timed_quotes(CLAUDE[note_at:CLAUDE.index("\n", note_at)].replace('"there should be no blocking override" at 19:32:13 ET',
                                                                                  '19:32:13 ET "there should be no blocking override"')
                           .replace('"Yes, no blocking" at 19:33:01 ET', '19:33:01 ET "Yes, no blocking"'))
    assert len(pairs) >= 20, pairs
    assert all(t for _, t in pairs), [q for q, t in pairs if not t]
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript of 6 Dec 2026 is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for words, time in pairs:
            stamp = f"{DAY} {time}"
            if not (_found_in_transcript(mm, words, stamp) or _dialog_in_transcript(mm, words, stamp, "answer")):
                wrong.append((time, words[:70]))
    assert not wrong, f"not his words at the stated Eastern time: {wrong}"


def test_the_entry_named_a_test_that_does_not_exist():
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(names) >= 40
    found: set[str] = set()
    for path in (ROOT / "tests").rglob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    assert not names - found, sorted(names - found)


def test_the_entry_named_a_file_that_does_not_exist():
    """Every file of the repository the entry names exists (the `docs/` files it names are local and git-ignored or not committed, and it says so)."""
    paths = set(re.findall(r"`((?:src|tests|scripts)/[^`\s]+)`", ENTRY))
    assert len(paths) >= 30
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert not missing, missing


def test_the_entry_stated_a_number_the_code_does_not_hold():
    from tbot.paper_trading.compute import long_term_entry_gate as gate
    from tbot.paper_trading.compute import multi_tf_rule as rule

    flat = _flat(ENTRY)
    assert rule.MOVE_THRESHOLD == 0.0015 and "at least 0.15%" in flat
    assert rule.ENTRY_AFTER_OPEN_MIN == 20 and "(`ENTRY_AFTER_OPEN_MIN` 20)" in flat
    assert rule.CUT_BEFORE_CLOSE_MIN == 30 and "`CUT_BEFORE_CLOSE_MIN`" in flat
    assert rule.STALE_S == 120.0 and "at most 120 s old (`STALE_S`)" in flat
    assert rule.RULE_TIMEFRAMES == (1, 5, 15) and rule.PRIOR_SESSIONS == 20 and rule.MAX_MISSING_MINUTES == 10
    assert rule.RULE_VERSION == "F2-v1" and "`RULE_VERSION` is `F2-v1`" in flat
    assert rule.D5A_VARIANT == "F2-d" and "`D5A_VARIANT` `F2-d`" in flat
    assert gate.EARLY_RETRY_S == 300.0 and "(`EARLY_RETRY_S` 300)" in flat
    assert gate.EARLY_RETRY_MAX_PER_DAY == 12 and "at most 12 extra fetches" in flat
    assert gate.PRIOR_RETRY_S == 300.0 and gate.PRIOR_RETRY_MAX_PER_DAY == 6 and "at most 6 times a day" in flat
    assert gate.MAX_BUYS_PER_DAY == 1 and gate.NOTE_PREFIX == "F2 gate: " and gate.FAILED_PREFIX == "F2 GATE FAILED"
    assert gate.GATE_MULTI_TF == "multi_tf" and gate.GATE_LEGACY_1M == "legacy_1m" and gate.ENTRY_GATE_KEY == "long_term_entry_gate"


def test_the_entry_stated_order_sites_the_code_does_not_have():
    """``broker.submit(`` 3 and ``OrderIntent(`` 2 in ``engine.py``, 0 and 4 in ``app.py``: the gate added no order site."""
    engine = (ROOT / "src/tbot/engine.py").read_text()
    app = (ROOT / "src/tbot/app.py").read_text()
    assert (engine.count("broker.submit("), engine.count("OrderIntent("), app.count("broker.submit("), app.count("OrderIntent(")) == (3, 2, 0, 4)
    assert "`broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`" in ENTRY


def test_a_placeholder_was_left_in_the_entry():
    for text in (ENTRY, CLAUDE[CLAUDE.index(TOP_START):CLAUDE.index("\n", CLAUDE.index(TOP_START))]):
        for mark in ("[FILL", "[VERIFIER", "TODO", "TBD", "XXX"):
            assert mark not in text, mark


def test_a_dated_note_was_missing_from_an_entry_it_amends():
    """One dated note inside each entry the build changes the meaning of. Not LONG-TERM-FIRST-ENTRY: R23 is unchanged, and a note at the end of that
    entry would sit inside the span `tests/test_monday_rules_claude_md_entry.py` reads as the entry (it requires the Files line last)."""
    spans = {
        "LONG-TERM": ("  *Long-term strategy, 2026-10-27 (LONG-TERM)", "  *Cap revert, 2026-10-27 (CAP-REVERT)"),
        "LONG-TERM-FIRES-10": ("  *Long-term fire cap widened, 2026-11-05 (LONG-TERM-FIRES-10)", "  *Give-back shadow, 2026-11-10"),
        "R17-EVERY-REPORT": ("- **R17 same-day for every Tesla report on paper", "\n- **One side: no opposite-side `long_term` lot"),
        "EVENING-ARMS": ("- **The evening comparison: his target in paper days", "\n  Files: `src/tbot/ops/build_id.py`"),
    }
    for name, (start, end) in spans.items():
        at = CLAUDE.index(start)
        block = CLAUDE[at:CLAUDE.index(end, at)]
        assert block.count(NOTE) == 1, f"the {name} entry has {block.count(NOTE)} notes of the F2 gate"
    fe = CLAUDE.index("- **No `long_term` buy in the first 20 minutes after the open (R23, LONG-TERM-FIRST-ENTRY")
    assert NOTE not in CLAUDE[fe:CLAUDE.index("\n- **The gate-first picker, in shadow", fe)]
    ea = CLAUDE.index("- **The evening comparison: his target in paper days")
    ea_block = CLAUDE[ea:CLAUDE.index("\n  Files: `src/tbot/ops/build_id.py`", ea)]
    assert "**The order above is applied at `34d2eecf`**" in ea_block and "`ORDER_AT`" in ea_block
    osr = CLAUDE.index("- **The operator's own settings rows stand through a bare `config_sync --apply`")
    assert "*Amended 6 Dec 2026 (G-W, the F2 entry gate; the list's third row).*" in CLAUDE[osr:CLAUDE.index("\n- **", osr + 5)]
    from tests.test_evening_arms_claude_md_entry import ORDER_AT

    assert ORDER_AT == BASE


def test_the_top_of_the_file_had_no_rollback_paragraph_for_the_f2_gate():
    """The top paragraph sets the row FIRST, then reverts the first-parent list with ``-m 1``, and names the rollback branch; it sits before section 1."""
    assert TOP_START in CLAUDE and CLAUDE.index(TOP_START) < CLAUDE.index("\n## 1. Time and dates")
    top = CLAUDE[CLAUDE.index(TOP_START):CLAUDE.index("\n", CLAUDE.index(TOP_START))]
    row, revert = top.index("--set long_term_enabled=false"), top.index("git revert --no-commit -m 1")
    assert row < revert, "the settings row must come first"
    for words in ("`git rev-list --first-parent 34d2eecf..<the go-live head>`", "newest first", "`ll/w9-rollback-1207`", "the tree of `34d2eecf`"):
        assert words in top, words


def test_the_entry_claimed_an_edge_or_a_lock_to_paper():
    flat = _flat(ENTRY)
    assert "**So no edge is shown: this is his decision on paper money, a hypothesis acted on by decision.**" in flat
    assert "**Not locked to paper in code, said plainly.**" in flat and "paper account only in effect; not locked to paper in code" in flat
    assert "paper account only, and enforced" not in flat
    assert "`legacy_1m` is NOT a rollback" in flat and "long_term_enabled=false`, then a fast-forward" in flat


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's home folder
    is itself a git repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def test_the_stated_revert_order_did_not_apply():
    """In a throwaway shared clone at the commit that last edited this test (the go-live head): ``git revert --no-commit -m 1`` of every commit that
    ``git rev-list --first-parent 34d2eecf..<that commit>`` lists, newest first, applies clean and leaves exactly the tree of ``34d2eecf``. With git and no
    base commit it FAILS (a missing commit is not a skip); with no ``.git`` (an export) it skips."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    assert _git(ROOT, "rev-parse", "--verify", BASE + "^{commit}").returncode == 0, f"{BASE} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS).stdout.strip()
    assert last.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited this test"
    order = _git(ROOT, "rev-list", "--first-parent", f"{BASE}..{last}").stdout.split()
    assert len(order) >= 20, order
    with tempfile.TemporaryDirectory(prefix="f2-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in order:
            done = _git(clone, "revert", "--no-commit", "-m", "1", commit)
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the base"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == ""
