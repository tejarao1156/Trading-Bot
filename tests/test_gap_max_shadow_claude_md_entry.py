"""The CLAUDE.md entry of the practice copy of his new exit and of his custom sell price (GAP-MAX-SHADOW, 7 Dec 2026), held to the code, to the transcript
and to git.

The entry sits in section 5, right after the evening comparison (W3) and before the what-if re-grade, where no older entry test reads across it. One paragraph
at the top of the file (the rollback order) belongs to it. These tests read text, so each says what it protects, and each is named after the mistake it
prevents.

His words are compared with the session transcript of 6 Dec 2026 when it is on this machine (``TBOT_TRANSCRIPT_GM``, or the file of session ``55d982db``
under the home folder taken from the password database, because the guarded runner points ``HOME`` at a scratch folder); otherwise that test skips. The
revert order is applied at the commit that LAST edited this file (never at HEAD). A test that edits this file later moves the anchor: pin it with a constant
then (the ``ORDER_AT`` pattern).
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
BASE = "d83b5766"
"""The go-live head of the F2 gate, which the practice copy was joined onto. The revert order leaves exactly this tree."""
ORDER_AT = "d8fd691d"
"""The commit the stated revert order is applied at: this test's own last edit at the F2 go-live head (7 Dec 2026, G1 of the removal, plan X13). Pinned and not found with ``git log -1``: a later edit of this file would move a found anchor."""
THIS = "tests/test_gap_max_shadow_claude_md_entry.py"
TRANSCRIPT_NAME = "55d982db-e68e-4765-b261-c38b7ce86505.jsonl"
PROJECT = "-Users-tejaraognadra-Documents-GitHub-https--github-com-tejarao1156-Trading-Bot-git"
DAY = "2026-12-06"

START = "- **The practice copy of his new exit and of his custom sell price"
PREV = "- **The evening comparison: his target in paper days"
NEXT = "- **The what-if re-grade: each graded what-if row replayed through the live exit"
TOP_START = "**Rollback order of the practice copy (Mon 7 Dec 2026, GAP-MAX-SHADOW).**"
F2_TOP = "**Rollback order of the F2 gate (Mon 7 Dec 2026, LONG-TERM-F2-GATE).**"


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
    """Section 5, after the evening comparison and before the what-if re-grade (the evening-arms test holds the order lock < evening < what-if, and an
    entry filed inside a span an older test reads as its own breaks that test)."""
    assert ENTRY, "the entry is missing"
    s5, s6 = CLAUDE.index("\n## 5. Learning integrity"), CLAUDE.index("\n## 6. Failure and resilience")
    at = CLAUDE.index(START)
    assert s5 < CLAUDE.index(PREV) < at < CLAUDE.index(NEXT) < s6
    assert CLAUDE.find("\n- **", at + 1) == CLAUDE.index(NEXT) - 1, "the next top-level bullet after the entry is not the what-if re-grade"
    assert CLAUDE.find("\n- **", CLAUDE.index(PREV) + 1) == at - 1, "the entry does not follow the evening comparison"


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    """The entry ends at the next top-level bullet; nothing of the next entry is in it, and its lead names it once."""
    assert ENTRY.count("\n- **") == 0 and ENTRY.count("(GAP-MAX-SHADOW, 7 Dec 2026)") == 1
    assert "The what-if re-grade: each graded" not in ENTRY and "his target in paper days" not in ENTRY


# ---------------------------------------------------------------------------------------------- his words
def _transcript() -> pathlib.Path | None:
    named = os.environ.get("TBOT_TRANSCRIPT_GM")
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
    """Every double-quoted span of the His-words paragraph is a message of his or a dialog answer of his found at the Eastern time written before it (a
    paraphrase in quotation marks reached this file as his words more than once). The bot's question and option texts are described, never quoted."""
    from tests.test_long_term_stop_10_claude_md_entry import _dialog_in_transcript
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript

    pairs = _timed_quotes(_paragraph("**His words"))
    assert len(pairs) == 7, pairs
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


# ---------------------------------------------------------------------------------------------- the entry against the tree
def test_the_entry_named_a_test_that_does_not_exist():
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    assert len(names) >= 40
    found: set[str] = set()
    for path in (ROOT / "tests").rglob("test_*.py"):
        found.update(re.findall(r"^def (test_[a-z0-9_]+)\(", path.read_text(), re.M))
    assert not names - found, sorted(names - found)


def test_the_entry_named_a_file_that_does_not_exist():
    """Every file of the repository the entry names exists (the two research reports under `docs/audit/` are git-ignored, and the entry says so)."""
    paths = set(re.findall(r"`((?:src|tests|scripts|docs/rules-daily)/[^`\s]+)`", ENTRY))
    assert len(paths) >= 18
    missing = [p for p in paths if not (ROOT / p).exists()]
    assert not missing, missing


def test_the_entry_stated_a_constant_the_code_does_not_hold():
    """The versions, the families, the looks, the floor, the alpha and the bounds the entry states are the module's own (a constant that moved and a text
    that did not is how a reader learns a wrong rule)."""
    from tbot.research import evening_arms as ea
    from tbot.research import gap_max_shadow as gm

    flat = _flat(ENTRY)
    for words in (f"`gm_version()` `{gm.gm_version()}`", f"tag `{gm.RULE_TAG}`", f"`tp_version()` `{gm.tp_version()}`", f"tag `{gm.TP_TAG}`",
                  f"`arms_version()` is still `{ea.arms_version()}`", f"starts `{gm.REASON_PREFIX}`"):
        assert words in flat, words
    assert gm.FAMILY == ("GM_ALL", "GM_5") and gm.TP_FAMILY == ("TG_HG5", "TG_BOTH5")
    assert all(f"`{n}`" in flat for n in gm.FAMILY + gm.TP_FAMILY + gm.DESCRIPTIVE)
    assert gm.LOOKS == (30, 60) and "the first 30 and the first 60 windows" in flat
    assert gm.MIN_CLEAN_SESSIONS == 15 and "at least 15 clean sessions" in flat
    assert gm.ALPHA == 0.025 and "one-sided alpha 0.025" in flat
    assert gm.FRESH_AGE_S == 30.0 and "`FRESH_AGE_S` 30 s" in flat
    assert gm.TOUCH_MAX_GAP_S == 15.0 and "`TOUCH_MAX_GAP_S` (15 s)" in flat
    assert gm.PARITY_TOLERANCE == 1e-9 and "`PARITY_TOLERANCE` 1e-9" in flat
    assert gm.FIRST_COUNTED_DAY.isoformat() == "2026-12-07" and "Mon 7 Dec 2026 (`FIRST_COUNTED_DAY`)" in flat
    assert gm.TP_MAPS["UP"] == (0.10, 0.15, 0.20) and "10%, 15% and 20% for the low, middle and high tercile" in flat
    assert (gm.BOTH_HIGH_T, gm.BOTH_LOW_T, gm.CONTROL_T) == (0.20, 0.10, 0.15)
    assert (gm.TP_T_MIN, gm.TP_T_MAX) == (0.05, 0.30) and "outside 0.05 to 0.30 is refused" in flat


def test_the_entry_said_the_live_sell_rules_changed():
    """The practice copy changes no live exit: the entry says so, the built-in take-profit is still 15% and the operator's stop and floor rows are still on the
    list at 10% and 5%, and the bot loads none of the module (a practice rule that reached the live exit would be a paper change without his yes)."""
    from tbot import config

    flat = _flat(ENTRY)
    assert "**The live sell rules of `long_term` do not change:**" in flat
    assert "needs the evidence (30 lots, about mid-March to early April 2027) and his yes" in flat
    assert config.DEFAULTS["long_term_take_profit_fraction"] == 0.15
    assert config.OPERATOR_SET_ROWS["long_term_stop_fraction"][0] == 0.10
    assert config.OPERATOR_SET_ROWS["long_term_profit_floor_level"][0] == 0.05
    for words in ("not bot-loaded", "It is NOT loaded by the bot", "no restart", "**Not locked to paper in code, said plainly.**"):
        assert words in flat, words
    assert "paper account only, and enforced" not in flat


def test_a_placeholder_was_left_in_the_entry():
    for text in (ENTRY, _top()):
        for mark in ("[VERIFIER]", "[TBD", "TODO", "XXX", "<fill"):
            assert mark not in text, mark


# ---------------------------------------------------------------------------------------------- the rollback order
def test_the_top_of_the_file_had_no_rollback_paragraph_for_the_practice_copy():
    """The top paragraph takes the practice copy out FIRST, by the first-parent list with ``-m 1``, and says that the F2 order applies after it; it sits
    after the F2 gate's paragraph and before section 1."""
    assert TOP_START in CLAUDE
    assert CLAUDE.index(F2_TOP) < CLAUDE.index(TOP_START) < CLAUDE.index("\n## 1. Time and dates")
    top = _top()
    for words in ("take it out first", "`git revert --no-commit -m 1`", "`git rev-list --first-parent d83b5766..<the head>`", "newest first",
                  "the tree of `d83b5766`", "`tests/test_gap_max_shadow_claude_md_entry.py`", "the paragraph above (the F2 gate) applies as written",
                  "no restart"):
        assert words in top, words


def _git(cwd: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository: this machine's home folder
    is itself a git repository."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=600, env=env)


def test_the_stated_revert_order_did_not_apply():
    """In a throwaway shared clone at the commit that last edited this test: ``git revert --no-commit -m 1`` of every commit that ``git rev-list
    --first-parent d83b5766..<that commit>`` lists, newest first, applies clean and leaves exactly the tree of ``d83b5766``. With git and no base commit it
    FAILS (a missing commit is not a skip); with no ``.git`` (an export) it skips."""
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    assert _git(ROOT, "rev-parse", "--verify", BASE + "^{commit}").returncode == 0, f"{BASE} is not a commit here"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS).stdout.strip()
    assert last.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited this test"
    order = _git(ROOT, "rev-list", "--first-parent", f"{BASE}..{last}").stdout.split()
    assert len(order) >= 2, order
    with tempfile.TemporaryDirectory(prefix="gm-order-") as tmp:
        clone = pathlib.Path(tmp) / "clone"
        assert _git(ROOT, "clone", "--shared", "--no-checkout", "--quiet", str(ROOT), str(clone)).returncode == 0
        assert _git(clone, "checkout", "--quiet", last).returncode == 0
        for commit in order:
            done = _git(clone, "revert", "--no-commit", "-m", "1", commit)
            assert done.returncode == 0, f"{commit[:8]}: {done.stdout[-300:]}{done.stderr[-300:]}"
        assert _git(clone, "diff", "--stat", BASE).stdout.strip() == "", "the tree is not the tree of the base"
        assert _git(clone, "diff", "--cached", "--stat", BASE).stdout.strip() == ""
