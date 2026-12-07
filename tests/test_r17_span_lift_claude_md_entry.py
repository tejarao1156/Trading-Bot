"""The CLAUDE.md entry of the R17 spanning lift (R17-SPAN-LIFT, plan item L1, 7 Dec 2026), held to the code, to the transcripts and to git.

The entry sits in section 4, right after the R17-EVERY-REPORT entry and before the LONG-TERM-ONE-SIDE entry. One paragraph at the top of the file (the rollback
order) and three dated pointers (inside the R17-EVERY-REPORT, LONG-TERM and LONG-TERM-F2-GATE entries) belong to it. These tests read text, so each says what it
protects, and each is named after the mistake it prevents.

His words of 6 Dec 2026 are compared with the session transcript ``55d982db`` and the older words of 22 Nov 2026 with session ``bac5f3c9`` when they are on this
machine (``TBOT_TRANSCRIPT_R17`` names the first; the home folder is taken from the password database, because the guarded runner points ``HOME`` at a scratch
folder); otherwise that test skips. The revert order is applied at the commit that LAST edited this file (never at HEAD). A test that edits this file later
moves the anchor: pin it with a constant then (the ``ORDER_AT`` pattern). The last commit of the build edits this file on purpose, so that the commit that last edited it is the head the top paragraph names. This file types no date of the Tesla calendar (the January edit plants an in-place
confirmation of that row and runs every test module that types one).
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
BASE = "d8fd691d"
"""The live head the build started from. The revert order leaves exactly this tree."""
THIS = "tests/test_r17_span_lift_claude_md_entry.py"
PROJECT = "-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git"
SESSION_NOW = "55d982db-e68e-4765-b261-c38b7ce86505.jsonl"
SESSION_22_NOV = "bac5f3c9-f843-4f92-9562-e6d5652e3ae0.jsonl"
KEY = "long_term_r17_span_lift"

START = "- **R17's spanning half is lifted for a `long_term` buy that passed the F2 gate"
PREV = "- **R17 same-day for every Tesla report on paper"
NEXT = "- **One side: no opposite-side `long_term` lot while one is held"
TOP_START = "**Rollback order of the R17 spanning lift (Mon 7 Dec 2026, R17-SPAN-LIFT).**"
PRACTICE_TOP = "**Rollback order of the practice copy (Mon 7 Dec 2026, GAP-MAX-SHADOW).**"
POINTER = "*Amended 7 Dec 2026 (R17-SPAN-LIFT;"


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
    """Section 4, right after the R17-EVERY-REPORT entry (and its pointer) and before LONG-TERM-ONE-SIDE."""
    assert ENTRY, "the entry is missing"
    s4, s5 = CLAUDE.index("\n## 4. Risk and money"), CLAUDE.index("\n## 5. Learning integrity")
    at = CLAUDE.index(START)
    assert s4 < CLAUDE.index(PREV) < at < CLAUDE.index(NEXT) < s5
    assert CLAUDE.find("\n- **", at + 1) == CLAUDE.index(NEXT) - 1, "the next top-level bullet after the entry is not LONG-TERM-ONE-SIDE"
    assert CLAUDE.find("\n- **", CLAUDE.index(PREV) + 1) == at - 1, "the entry does not follow the R17-EVERY-REPORT entry"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    assert ENTRY.count("\n- **") == 0 and ENTRY.count("(R17-SPAN-LIFT, plan item L1, 7 Dec 2026)") == 1
    assert "One side: no opposite-side" not in ENTRY and "R17 same-day for every Tesla report" not in ENTRY


def test_a_dated_pointer_was_missing_from_an_entry_it_amends():
    """One dated pointer inside each of the three entries whose sentences the lift changes; none of them holds the F2 gate's own marker (the F2 entry test counts
    that marker once in each of those spans)."""
    spans = {
        "R17-EVERY-REPORT": (PREV, "\n- **R17's spanning half is lifted"),
        "LONG-TERM": ("  *Long-term strategy, 2026-10-27 (LONG-TERM)", "  *Cap revert, 2026-10-27 (CAP-REVERT)"),
        "LONG-TERM-F2-GATE": ("- **long_term buys only when his 1, 5 and 15-minute rule passes", "\n- **The operator's own settings rows stand"),
    }
    for name, (start, end) in spans.items():
        at = CLAUDE.index(start)
        block = CLAUDE[at:CLAUDE.index(end, at)]
        assert block.count(POINTER) == 1, f"the {name} entry has {block.count(POINTER)} pointers of the lift"
    assert CLAUDE.count(POINTER) == 3, CLAUDE.count(POINTER)
    for m in re.finditer(re.escape(POINTER), CLAUDE):
        line = CLAUDE[m.start():CLAUDE.index("\n", m.start())]
        assert "*Amended 7 Dec 2026 (LONG-TERM-F2-GATE" not in line, "a pointer of the lift carries the F2 gate's marker"


# ---------------------------------------------------------------------------------------------- his words
def _transcript(name: str) -> pathlib.Path | None:
    named = os.environ.get("TBOT_TRANSCRIPT_R17")
    if named and name == SESSION_NOW and pathlib.Path(named).is_file():
        return pathlib.Path(named)
    home = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
    path = home / ".claude" / "projects" / PROJECT / name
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
    """Every double-quoted span of the His-words paragraph is a message of his or a dialog answer of his found at the Eastern time written before it: the two
    answers of Sun 6 Dec 2026 in this session's transcript, and the whole message of Sun 22 Nov 2026 in the session that holds it. The bot's question and
    option texts are described, never quoted."""
    from tests.test_long_term_stop_10_claude_md_entry import _dialog_in_transcript
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    words_paragraph = _paragraph("**His words")
    assert "**Readings, said plainly" not in words_paragraph, "the readings run on in the paragraph of his words (a bot quotation would be read as his)"
    pairs = _timed_quotes(words_paragraph)
    assert [t for _, t in pairs] == ["19:32:13", "19:33:01", "13:42:54"], pairs
    days = ["2026-12-06", "2026-12-06", "2026-11-22"]
    names = [SESSION_NOW, SESSION_NOW, SESSION_22_NOV]
    assert pairs[2][0].startswith("we are not having overnight trades 1st") and pairs[2][0].endswith("it have to trade all year")
    wrong = []
    for (words, time), day, name in zip(pairs, days, names, strict=True):
        path = _transcript(name)
        if path is None:
            pytest.skip(f"the session transcript {name} is not on this machine")
        with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            stamp = f"{day} {time}"
            if not (_found_in_transcript(mm, words, stamp) or _dialog_in_transcript(mm, words, stamp, "answer")):
                wrong.append((stamp, words[:70]))
    assert not wrong, f"not his words at the stated Eastern time: {wrong}"


# ---------------------------------------------------------------------------------------------- the entry against the tree
def test_the_entry_named_a_test_that_does_not_exist():
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(names) >= 35
    found: set[str] = set()
    for path in (ROOT / "tests").rglob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    assert not names - found, sorted(names - found)


def test_the_entry_named_a_file_that_does_not_exist():
    """Every file of the repository the entry names exists (the brief under `~/tbot-wt` and the two older briefs under `docs/audit/` are not in the repository,
    and the entry says so)."""
    paths = set(re.findall(r"`((?:src|tests|scripts)/[^`\s]+)`", ENTRY))
    assert len(paths) >= 15
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert not missing, missing


def test_the_entry_stated_a_key_or_a_lock_the_code_does_not_hold():
    """The key, its default, its pin and its rollback row, as the entry states them."""
    from tbot import config

    flat = _flat(ENTRY)
    assert f"`{KEY}`" in flat and config.DEFAULTS[KEY] is True
    assert config.LONG_TERM_R17_SPAN_LIFT_PINNED == {KEY: False} and config.LONG_TERM_R17_SPAN_LIFT_ROLLBACK == {KEY: False}
    assert "`LONG_TERM_R17_SPAN_LIFT_PINNED`" in flat and "`LONG_TERM_R17_SPAN_LIFT_ROLLBACK`" in flat
    assert "`RuleContext.r17_span_lifted`" in flat and "`Engine._rule_context`" in flat and "`r17_span_lift_on`" in flat
    assert "**Not locked to paper in code, said plainly.**" in flat
    assert "`broker.submit(` and `OrderIntent(` are 3 and 2 in `engine.py` and 0 and 4 in `app.py`" in flat
    for words in ("The 14:00 ET report-day cut-off, the deliveries and FOMC windows, the refusal when the calendar cannot answer",
                  "calendar cliff is a separate item and is NOT fixed here:**"):
        assert words in flat, words


def test_a_placeholder_was_left_in_the_entry():
    for text in (ENTRY, _top()):
        for mark in ("[GATES]", "[VERIFIER", "[FILL", "TODO", "TBD", "XXX", "<fill"):
            assert mark not in text, mark


def test_the_entry_claimed_an_edge():
    flat = _flat(ENTRY)
    assert "Any edge or profit" in flat and "paper account only, and enforced" in flat
    assert "will make money" not in flat and "is profitable" not in flat


# ---------------------------------------------------------------------------------------------- the rollback order
def test_the_top_of_the_file_had_no_rollback_paragraph_for_the_lift():
    """After the practice copy's paragraph and before section 1; it says to take the lift out first, names the row, the list and the tree it leaves."""
    assert TOP_START in CLAUDE
    assert CLAUDE.index(PRACTICE_TOP) < CLAUDE.index(TOP_START) < CLAUDE.index("\n## 1. Time and dates")
    top = _top()
    for words in ("take it out first", f"--set {KEY}=false", "`git revert --no-commit ", "`git log -1 --format=%H -- tests/test_r17_span_lift_claude_md_entry.py`", "newest first",
                  "the tree of `d8fd691d`", "`tests/test_r17_span_lift_claude_md_entry.py`", "the paragraph above (the practice copy) applies as written"):
        assert words in top, words


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's home folder
    is itself a git repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def test_the_stated_revert_order_did_not_apply():
    """In a throwaway shared clone at the commit that last edited this test: ``git revert --no-commit`` of every commit that ``git rev-list --no-merges
    d8fd691d..<that commit>`` lists, newest first, applies clean and leaves exactly the tree of ``d8fd691d``. With git and no base commit it FAILS (a missing
    commit is not a skip); with no ``.git`` (an export) it skips."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    assert _git(ROOT, "rev-parse", "--verify", BASE + "^{commit}").returncode == 0, f"{BASE} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    assert last, "this test has no commit yet"
    order = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{last}").stdout.split()
    assert len(order) >= 5, order
    with tempfile.TemporaryDirectory(prefix="r17-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in order:
            done = _git(clone, "revert", "--no-commit", commit)
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the base"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == ""


def _stated_order(paragraph: str) -> list[str]:
    """The commits the paragraph names after ``git revert --no-commit``, in the order written (hex words of 8 characters)."""
    at = paragraph.find("`git revert --no-commit ")
    if at == -1:
        return []
    return re.findall(r"\b[0-9a-f]{8}\b", paragraph[at:paragraph.index("`", at + 1)])


def test_the_stated_order_left_a_commit_of_the_build_behind():
    """Review of 7 Dec 2026 (F1): the paragraphs said the head is the commit that last edited this test and told the reader to revert ``git rev-list
    --no-merges d8fd691d..<that commit>``. Two later commits did not edit this test, so applied at the branch head the order left a commit behind and stopped
    with a conflict. Now each paragraph names every commit before the commit that last edited this test (which goes first), newest first, and this test holds
    both lists equal to ``git rev-list --no-merges d8fd691d..<that commit>^`` and applies them, in a shared clone, at that commit. A commit missing from the
    list, one that does not exist and a list in the wrong order all fail. With no ``.git`` it skips."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    assert last, "this test has no commit yet"
    truth = _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{last}^").stdout.split()
    assert len(truth) >= 5, truth
    for name, paragraph in (("the top paragraph", _top()), ("the entry's Rollback paragraph", _paragraph("**Rollback.**"))):
        stated = _stated_order(paragraph)
        assert stated, f"{name} names no commit after `git revert --no-commit`"
        assert [t[:8] for t in truth] == stated, f"{name} does not list every commit of the build, newest first"
        assert "the commit that last edited `tests/test_r17_span_lift_claude_md_entry.py`" in paragraph, name
        assert "`git revert --no-commit -m 1 <the join merge>`" in paragraph, f"{name} does not say how to take out a `--no-ff` join"
    with tempfile.TemporaryDirectory(prefix="r17-order-all-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in [last, *_stated_order(_top())]:
            done = _git(clone, "revert", "--no-commit", commit)
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the base"
