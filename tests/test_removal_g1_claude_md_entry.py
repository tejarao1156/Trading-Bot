"""The CLAUDE.md entry of the removal group G1 (7 Dec 2026): "The web layer of the removed strategies is gone ..." (section 7) and the rollback paragraph at the top.

Mistakes guarded: an entry filed outside section 7; a quotation of his that is not in the session transcript at its Eastern time (a paraphrase in quotation marks
reached this file as his words more than once); a test or a file named in the entry that does not exist; a stated revert order that does not apply, or that
leaves a tree other than ``d8fd691d``. With no ``.git`` (an export) the git half skips; with no transcript the quotation half skips.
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
THIS = "tests/test_removal_g1_claude_md_entry.py"
BASE = "d8fd691d"
"""The practice-copy head G1 was joined onto (the live ``base_tsla`` of 7 Dec 2026). The revert order leaves exactly this tree."""
TRANSCRIPT_NAME = "55d982db-e68e-4765-b261-c38b7ce86505.jsonl"
PROJECT = "-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git"
START = "- **The web layer of the removed strategies is gone: 14 routes"
END = "\n## 8. Honesty"
TOP = "**Rollback order of the removal group G1 (Mon 7 Dec 2026).**"
HIS_WORDS = (("2026-12-05 19:29:14", "Right now we have multiple things, right? So I wanted to save all the current rules"),
             ("2026-12-05 20:29:32", "Once you're 100% sure and you found all the gaps, what you can do is you can start removing everything."),
             ("2026-12-07 10:09:47", "i see no ui changes"),
             ("2026-12-07 10:11:52", "cna you do it now and push them"))
"""Each is a message of his, found whole in the transcript at its Eastern time; the dialog answer below is a tool result."""
DIALOG = ("2026-12-07 10:56:40", "Removal first, then dashboard")


def _entry() -> str:
    a = CLAUDE.index(START)
    return CLAUDE[a:CLAUDE.index(END, a)]


def _top() -> str:
    a = CLAUDE.index(TOP)
    return CLAUDE[a:CLAUDE.index("\n", a)]


def _transcript() -> pathlib.Path | None:
    named = os.environ.get("TBOT_TRANSCRIPT")
    if named and pathlib.Path(named).is_file():
        return pathlib.Path(named)
    home = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
    path = home / ".claude" / "projects" / PROJECT / TRANSCRIPT_NAME
    return path if path.is_file() else None


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def test_the_removal_g1_entry_was_written_in_the_wrong_section():
    """It sits in section 7 (the dashboard), after the layout C entries and before section 8; the rollback paragraph is at the top of the file, after the
    practice copy's."""
    s7 = CLAUDE.index("\n## 7. Interface")
    s8 = CLAUDE.index(END)
    assert s7 < CLAUDE.index(START) < s8
    assert CLAUDE.count(START) == 1 and CLAUDE.count(TOP) == 1
    assert CLAUDE.index("**Rollback order of the practice copy (Mon 7 Dec 2026, GAP-MAX-SHADOW).**") < CLAUDE.index(TOP) < s7
    entry = _entry()
    for words in ("His words (Eastern time", "Readings, said plainly", "What changes.", "What does not change, said plainly", "Not claimed.",
                  "Not locked to paper in code, said plainly", "Rollback.", "Deployment.", "The fix round and U2"):
        assert words in entry, words
    assert "`git rev-list --first-parent d8fd691d..<the head>`" in _top() and "tree of `d8fd691d`" in _top()


def test_a_quotation_of_his_in_the_removal_entry_is_not_in_the_transcript():
    """Every quotation of his in the entry is whole and found at its stated Eastern time (a message he typed, or his dialog answer)."""
    from tests.test_long_term_stop_10_claude_md_entry import _dialog_in_transcript
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    entry = _entry()
    for _stamp, words in (*HIS_WORDS, DIALOG):
        assert words in entry, f"the entry does not hold the quotation {words!r}"
    for time in ("19:29:14", "20:29:32", "10:09:47", "10:11:52", "10:56:40"):
        assert f"{time} ET" in entry, time
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in HIS_WORDS:
            if not _found_in_transcript(mm, words, stamp):
                wrong.append((stamp, words[:60]))
        if not _dialog_in_transcript(mm, DIALOG[1], DIALOG[0], "answer"):
            wrong.append(DIALOG)
    assert not wrong, f"not his words at the stated Eastern time: {wrong}"
    # the two long messages are quoted whole: their last words are in the entry
    assert "Okay." in entry.split('19:29:14 ET: "')[1].split('" 20:29:32')[0][-8:]
    assert entry.split('20:29:32 ET: "')[1].split('" Mon 7 Dec')[0].endswith("all the things that need to be done.")


def test_the_removal_entry_named_a_test_that_does_not_exist():
    entry = _entry()
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 25
    found: set[str] = set()
    for path in (ROOT / "tests").rglob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    assert not names - found, sorted(names - found)
    files = set(re.findall(r"`((?:tests|src|scripts)/[A-Za-z0-9_./-]+\.[a-z]+)`", entry))
    gone = sorted(f for f in files if not (ROOT / f).exists())
    assert not gone, gone


def test_the_stated_removal_g1_revert_order_did_not_apply():
    """In a throwaway shared clone at the commit that last edited this test: ``git revert --no-commit -m 1`` of every commit that ``git rev-list --first-parent
    d8fd691d..<that commit>`` lists, newest first, applies clean and leaves exactly the tree of ``d8fd691d``. With git and no base commit it FAILS; with no
    ``.git`` (an export) it skips."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    assert _git(ROOT, "rev-parse", "--verify", BASE + "^{commit}").returncode == 0, f"{BASE} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", "--", THIS).stdout.strip()
    assert last, "this test has no commit yet"
    order = _git(ROOT, "rev-list", "--first-parent", f"{BASE}..{last}").stdout.split()
    assert len(order) >= 5, order
    with tempfile.TemporaryDirectory(prefix="g1-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in order:
            done = _git(clone, "revert", "--no-commit", "-m", "1", commit)
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the base"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == ""


def test_the_transcript_reader_dropped_a_message_with_a_pdf_attached():
    """His 5 Dec 19:29:14 ET message carries a PDF beside its text (a ``document`` item). The reader of the quotation tests returned None for any list with
    an item that is not text, so the quotation was "not found". Only ``document`` and ``image`` items are skipped; a tool result is still no message."""
    from tests.test_night_21_nov_claude_md_entries import _text_of

    assert _text_of([{"type": "document", "source": {}}, {"type": "text", "text": "Right now we have"}]) == "Right now we have"
    assert _text_of([{"type": "image"}, {"type": "text", "text": "a"}, {"type": "text", "text": "b"}]) == "a\nb"
    assert _text_of([{"type": "document"}]) is None
    assert _text_of([{"type": "tool_result", "content": "x"}, {"type": "text", "text": "a"}]) is None


def test_the_removal_entry_had_no_gates_paragraph_with_its_mutants():
    """The entry says which gates ran and what each mutant of the fix round was killed by, and says that the F2 red cannot be shown on the merge head."""
    entry = _entry()
    assert "**Gates, said plainly (fix round 1, 7 Dec 2026" in entry
    for mutant in ("M15", "M16", "M18", "M19", "M20", "O1", "O2", "O3", "O4", "O5"):
        assert mutant in entry, mutant
    assert "cannot be shown red on the merge head" in entry
    assert "10 of 10 killed" in entry
