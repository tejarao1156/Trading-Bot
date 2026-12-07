"""The CLAUDE.md entry of the Tesla chart (TSLA-CHART: Part S, Part P1 and Part P2, 7 Dec 2026), held to the code, to the transcript and to git.

The entry sits in section 7, after the entry of the web layer of the removed strategies (the last of the layout C entries) and before section 8. One paragraph at
the top of the file (the rollback order) and two dated notes (the layout C group 1 entry and LONG-TERM-F2-GATE) belong to it. These tests read text, so each
says what it protects, and each is named after the mistake it prevents.

His words are compared with the session transcript when it is on this machine (``TBOT_TRANSCRIPT_CHART``, or the file of session ``55d982db`` under the home
folder taken from the password database, because the guarded runner points ``HOME`` at a scratch folder); otherwise that test skips. The revert order is
applied at the commit that LAST edited this file, in a throwaway shared clone, never at HEAD.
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
INDEX = (ROOT / "src" / "tbot" / "web" / "static" / "index.html").read_text(encoding="utf-8")
BASE = "53eb019f"
"""The join head Part P2 was built on (G1, Part S and Part P1 joined). The first part of the revert order leaves exactly this tree."""
MERGES = ("53eb019f", "cc13941c")
"""The merge of Part P1 and the merge of Part S into the G1 head. ``git revert -m 1`` of both leaves the tree of ``G1_HEAD``."""
G1_HEAD = "101ca415"
THIS = "tests/test_tsla_chart_claude_md_entry.py"
TRANSCRIPT_NAME = "55d982db-e68e-4765-b261-c38b7ce86505.jsonl"
PROJECT = "-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git"
DAYS = {"16:21:02": "2026-12-06", "11:05:13": "2026-12-07", "11:13:37": "2026-12-07"}

START = "- **The Tesla chart: TSLA's price, MACD and RSI for every bar"
PREV = "- **The web layer of the removed strategies is gone"
TOP_START = "**Rollback order of the Tesla chart (Mon 7 Dec 2026, TSLA-CHART).**"
PRACTICE_TOP = "**Rollback order of the practice copy (Mon 7 Dec 2026, GAP-MAX-SHADOW).**"
LAYOUT_START = "- **One page in two columns: the held lots and the money line first"
F2_START = "- **long_term buys only when his 1, 5 and 15-minute rule passes"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _bounds(lead: str) -> tuple[int, int]:
    begin = CLAUDE.index(lead)
    after = CLAUDE.find("\n- **", begin + 1)
    heading = CLAUDE.find("\n## ", begin + 1)
    return begin, min(x for x in (after, heading, len(CLAUDE)) if x != -1)


ENTRY = CLAUDE[slice(*_bounds(START))] if START in CLAUDE else ""


def _paragraph(head: str) -> str:
    at = ENTRY.index(head)
    end = ENTRY.find("\n\n", at)
    return ENTRY[at:end if end != -1 else len(ENTRY)]


def _top() -> str:
    at = CLAUDE.index(TOP_START)
    return CLAUDE[at:CLAUDE.index("\n", at)]


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_written_in_the_wrong_section():
    """Section 7, after the entry of the web layer of the removed strategies and before section 8; the entry follows that entry directly."""
    assert ENTRY, "the entry is missing"
    s7, s8 = CLAUDE.index("\n## 7. Interface"), CLAUDE.index("\n## 8. Honesty")
    at = CLAUDE.index(START)
    assert s7 < CLAUDE.index(LAYOUT_START) < CLAUDE.index(PREV) < at < s8
    assert CLAUDE.find("\n- **", CLAUDE.index(PREV) + 1) == at - 1, "the entry does not follow the web layer entry directly"
    assert CLAUDE.find("\n- **", at + 1) == -1 or CLAUDE.find("\n- **", at + 1) > s8


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    assert ENTRY.count("\n- **") == 0 and ENTRY.count("(TSLA-CHART: Part S, the server, Part P1, the drawing, and Part P2, the wiring; 7 Dec 2026)") == 1
    assert "The web layer of the removed strategies is gone" not in ENTRY


def test_the_entry_was_filed_but_the_dated_notes_were_not():
    """The two amended entries carry a dated note that names this entry, each at its own end (the next top-level bullet follows it directly)."""
    layout_end = _bounds(LAYOUT_START)[1]
    note = CLAUDE[:layout_end].rsplit("\n  *Amended 7 Dec 2026 (the Tesla chart", 1)[-1]
    assert "TEN sections" in note and "30 routes" in note and "`sec-chart`" in note, note[:300]
    assert CLAUDE[layout_end:layout_end + len(PREV) + 1] == "\n" + PREV
    f2_end = _bounds(F2_START)[1]
    f2note = CLAUDE[:f2_end].rsplit("\n  *Amended 7 Dec 2026 (the Tesla chart", 1)[-1]
    assert "`timeframe_series`" in f2note and "_publish_minute_tape" in f2note and "the rule's decision is not changed" in f2note, f2note[:300]
    assert CLAUDE.count("*Amended 7 Dec 2026 (the Tesla chart") == 2


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    named = os.environ.get("TBOT_TRANSCRIPT_CHART") or os.environ.get("TBOT_TRANSCRIPT")
    if named and pathlib.Path(named).is_file():
        return pathlib.Path(named)
    home = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
    path = home / ".claude" / "projects" / PROJECT / TRANSCRIPT_NAME
    return path if path.is_file() else None


def _timed_quotes(text: str) -> list[tuple[str, str]]:
    out, last = [], None
    for m in re.finditer(r'(\d\d:\d\d:\d\d) ET|"([^"]+)"', text):
        if m.group(1):
            last = m.group(1)
        else:
            out.append((m.group(2), last))
    return out


def test_a_quotation_of_his_is_not_in_the_transcript():
    """Every double-quoted span of the His-words paragraph is a message of his found at the Eastern time written before it (a paraphrase in quotation marks
    reached this file as his words more than once)."""
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    pairs = _timed_quotes(_paragraph("**His words"))
    assert len(pairs) == 3, pairs
    assert all(t in DAYS for _, t in pairs), pairs
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript of 6 and 7 Dec 2026 is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for words, time in pairs:
            if not _found_in_transcript(mm, words, f"{DAYS[time]} {time}"):
                wrong.append((time, words[:70]))
    assert not wrong, f"not his words at the stated Eastern time: {wrong}"


def test_the_entry_said_a_reading_was_his_word():
    flat = _flat(ENTRY)
    assert "**Readings, said plainly" in flat and "for him to correct" in flat
    assert flat.index("**His words") < flat.index("**Readings, said plainly")
    assert "It names no key and no number" in flat


# ---------------------------------------------------------------------------------------------- the entry against the tree
def test_the_entry_named_a_test_that_does_not_exist():
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(names) >= 40
    found: set[str] = set()
    for path in (ROOT / "tests").rglob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    assert not names - found, sorted(names - found)


def test_the_entry_named_a_file_that_does_not_exist():
    """Every file of the repository the entry names exists (the research brief and the plan are under `docs/audit/` and the home folder: local only, and the entry says so)."""
    paths = set(re.findall(r"`((?:src|tests|scripts)/[^`\s]+)`", ENTRY))
    assert len(paths) >= 20
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert not missing, missing


def test_the_entry_stated_a_number_the_page_does_not_hold():
    """The page has ten sections, ten switch names, reads 30 routes at a poll, and the route and the section the entry names are there."""
    flat = _flat(ENTRY)
    assert INDEX.count('<details class="sec"') == 10 and "ten of ten" in flat and "TEN sections" in _flat(CLAUDE)
    names = re.search(r'const TSLA_NAMES=\[([^\]]+)\]', INDEX).group(1)
    assert len(re.findall(r'"([^"]+)"', names)) == 10 and "the timeframes 1, 5, 10, 15, 30" in flat
    assert "the page now reads 30 routes at each poll, where it read 29" in flat
    assert 'const TSLA_PATH="/api/paper_trading/tsla_chart"' in INDEX and "`GET /api/tsla_chart`" in flat
    assert "REFRESH_STALE_S=20" in INDEX.replace(" ", "") and "not renewed for 20 s" in flat
    assert "SLOW_EVERY_MS=60000" in INDEX.replace(" ", "") and "once a minute while it is shut" in flat
    assert 'data-tab="tsla=15c" href="#tsla=15c"' in flat and "`tslaLinkHtml`" in flat


def test_the_entry_called_a_page_that_changes_the_lock_a_page_that_does_not():
    """The entry says no control, form, input or listener was added; the page's one link template for the switch is there once."""
    flat = _flat(ENTRY)
    assert "adds no control, form, input or listener to the page" in flat
    assert INDEX.count('<a class="tcl${on?" on":""}" data-tab=') == 1


def test_the_entry_called_the_chart_a_decision():
    flat = _flat(ENTRY)
    for words in ("display only", "changes no decision", "It says nothing about what will happen", "**Not claimed.** Any edge or any decision from the chart",
                  "**Not locked to paper in code, said plainly.**"):
        assert words in flat, words
    assert "paper account only, and enforced" not in flat


def test_the_entry_hid_that_the_dashboard_grammar_must_take_over_the_switch():
    """The switch uses the first plan's key `tsla`; when the dashboard of the address grammar (U1) joins, it must move onto the grammar's key `tf`. The entry
    and the research brief say so, and the page's own comment says so."""
    flat = _flat(ENTRY)
    assert "must move onto that grammar's key `tf`" in flat and "U1" in flat
    assert "this key moves onto its `tf` key" in INDEX


def test_a_placeholder_was_left_in_the_entry():
    for text in (ENTRY, _top()):
        for mark in ("@@", "[VERIFIER]", "[TBD", "TODO", "XXX", "<fill"):
            assert mark not in text, mark


def test_the_gates_paragraph_claimed_a_gate_nobody_ran():
    """Said plainly: the adversarial review, the independent verifier and the full suite on the exact commit are the coordinator's, and the entry says so."""
    flat = _flat(_paragraph("**Gates, said plainly."))
    for words in ("Tests first", "red on", "mutants", "Not run by the builder"):
        assert words in flat, words
    assert "VERIFIED" not in flat.upper().replace("NOT VERIFIED", "")


# ---------------------------------------------------------------------------------------------- the rollback order
def test_the_top_of_the_file_had_no_rollback_paragraph_for_the_chart():
    """After the practice copy's paragraph and before section 1; it says to take the chart out first, names both parts and both merges."""
    assert TOP_START in CLAUDE
    assert CLAUDE.index(PRACTICE_TOP) < CLAUDE.index(TOP_START) < CLAUDE.index("\n## 1. Time and dates")
    top = _top()
    for words in ("take it out first", "`git revert --no-commit -m 1`", "`git rev-list --first-parent 53eb019f..<the head>`", "newest first", "the tree of `53eb019f`",
                  "`git revert --no-commit -m 1 53eb019f cc13941c`", "the tree of `101ca415`", "`tests/test_tsla_chart_claude_md_entry.py`", "one restart while flat"):
        assert words in top, words


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's home folder is
    itself a git repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def _stated_order() -> list[str]:
    m = re.search(r"`git revert --no-commit -m 1 ((?:[0-9a-f]{8} ?)+)`", _paragraph("**Rollback.**"))
    assert m, "the rollback paragraph names no commit list"
    return m.group(1).split()


def _need_git():
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, G1_HEAD, *MERGES):
        assert _git(ROOT, "rev-parse", "--verify", sha + "^{commit}").returncode == 0, f"{sha} is not a commit here"


def test_the_stated_commit_list_was_not_the_branch():
    """Every commit that ``git rev-list --first-parent 53eb019f..<the commit that last edited this test>`` lists, except that commit, is in the stated list, newest
    first, and the list names nothing else; each named commit exists."""
    _need_git()
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    assert last, "this test is not committed"
    listed = _git(ROOT, "rev-list", "--first-parent", f"{BASE}..{last}").stdout.split()
    assert listed and listed[0] == last
    stated = _stated_order()
    assert [c[:8] for c in listed[1:]] == stated, (stated, [c[:8] for c in listed[1:]])


def test_the_stated_revert_order_did_not_apply():
    """In a throwaway shared clone at the commit that last edited this test: the commit itself, then the stated list, newest first, each ``git revert --no-commit -m 1`` (the merge of the G1 fix round is in the list; git accepts ``-m 1`` on a commit that is not a merge),
    applies clean and leaves exactly the tree of ``53eb019f``; then ``git revert --no-commit -m 1 53eb019f cc13941c`` applies clean and leaves exactly the tree
    of ``101ca415``. With git and a missing commit it FAILS (it does not skip); with no ``.git`` (an export) it skips."""
    _need_git()
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    order = [last, *_stated_order()]
    with tempfile.TemporaryDirectory(prefix="tsla-chart-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in order:
            done = _git(clone, "revert", "--no-commit", "-m", "1", commit)       # `-m 1` takes the first parent as the mainline; git accepts it on a commit that is not a merge
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the join head"
        assert _git(clone, "diff", "--stat", BASE).stdout.strip() == ""
        assert _git(clone, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "scratch: Part P2 out").returncode == 0
        for merge in MERGES:
            done = _git(clone, "revert", "--no-commit", "-m", "1", merge)
            assert done.returncode == 0, f"{merge[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--cached", "--stat", G1_HEAD).stdout.strip() == "", "the tree is not the tree of the G1 head"
