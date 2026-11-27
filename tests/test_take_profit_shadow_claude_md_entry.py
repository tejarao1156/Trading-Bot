"""The CLAUDE.md entry of the offline take-profit shadow (TAKE-PROFIT-SHADOW, option A, 26 Nov 2026), held to his words, to the tree and to git.

The entry is "The offline take-profit shadow: seven take-profit rules graded each evening on the same entries ...", in section 5, after the what-if
re-grade's entry. These tests read text. They keep an edit from turning a quotation into a paraphrase and tie every claim about a constant, a file, a test
and a rollback to the tree.

* His words are compared with the session transcript (the same reader as `tests/test_night_21_nov_claude_md_entries.py`); skipped when the transcript is
  not on this machine.
* **The entry's text range ends at the first top-level bullet after its heading** (`"\\n- **"`), never at a fixed next heading: other items' entries land
  beside this one at the join.
* **The rollback order is applied at the commit that last edited THIS test** (found from this file's own history, never `HEAD`): at a join head other
  items' commits edit the lines this branch wrote, so an order for this item's commits cannot leave the tree equal to the base there. That commit is
  reverted first, as the entry says, then every commit the entry names. Where `.git` exists a named sha that is not a commit FAILS (a squash or a rebase makes
  the shas vanish, and a skip would hide it); with no git (an export) the test skips.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import take_profit_shadow as tps
from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The offline take-profit shadow: seven take-profit rules graded each evening on the same entries"
WHATIF_LEAD = "- **The what-if re-grade: each graded what-if row replayed through the live exit of its strategy"
BASE = "1590431c"
"""The live head the build started from (`base_tsla` at 26 Nov 2026 after the P1 fix round): the tree is equal to it after the order."""
THIS = "tests/test_take_profit_shadow_claude_md_entry.py"
TEST_FILES = ("tests/test_take_profit_shadow_rules.py", "tests/test_take_profit_shadow_trail.py", "tests/test_take_profit_shadow_walk.py",
              "tests/test_take_profit_shadow_decision.py", "tests/test_take_profit_shadow_review.py",
              "tests/test_take_profit_shadow_cannot_reach_the_live_desk.py", THIS, "tests/_take_profit_shadow_support.py")

QUOTES = {
    "research": ("do you do a details research on this and once good add the build file and plan for it. once confirm we can start i will give go",
                 "2026-11-25 12:02:07"),
    "all_items": ("can you get done all items as the agents get freed? all waiting items by tmw mng open", "2026-11-26 20:28:32"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after if after != -1 else len(CLAUDE)])


def _whatif_entry() -> str:
    begin = CLAUDE.index(WHATIF_LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after if after != -1 else len(CLAUDE)])


ENTRY = _entry()


# ---------------------------------------------------------------------------------------------- his words
def test_a_quotation_of_his_is_not_in_the_transcript():
    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wrong = []
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for name, (words, stamp) in QUOTES.items():
            if not _found_in_transcript(mm, words, stamp):
                wrong.append(name)
    assert not wrong, f"not in the transcript at the stated Eastern time: {wrong}"


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    for name, (words, stamp) in QUOTES.items():
        assert f'"{words}"' in ENTRY, f"{name} is not quoted exactly in the entry"
        assert stamp.split(" ")[1] + " ET" in ENTRY, f"{stamp} is missing from the entry"
    assert "That is a reading, not his sentence about A" in ENTRY, "the go on A is the coordinator's reading, and the entry says so"


# ---------------------------------------------------------------------------------------------- the style of the file
def test_the_entry_left_out_a_section_of_the_file_style():
    for text in ("**The operator's words", "**Readings, said plainly", "**Why.**", "**What changes.**", "**Not claimed.**",
                 "**Not locked to paper in code, said plainly.**", "**Rollback.**", "**Deployment.**", "**Four things.**", "Files: `", "Tests: `",
                 "Tests named after the mistake", "**What the real data says", "**The decision rule, fixed before any session it judges.**",
                 "confident: yes"):
        assert text in ENTRY, text
    for label in ("hindsight", "in sample", "modelled fees", "not a finding"):
        assert label in ENTRY, f"every figure is labelled: {label}"


def test_the_entry_promised_profit():
    low = ENTRY.lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "is safer than"):
        assert bad not in low, bad
    assert "Any edge" in ENTRY, "the Not claimed paragraph says it"


def test_the_entry_was_filed_in_the_wrong_place():
    assert (CLAUDE.index("## 5. Learning integrity") < CLAUDE.index(WHATIF_LEAD) < CLAUDE.index(LEAD) < CLAUDE.index("## 6. Failure and resilience")), (
        "section 5, after the what-if re-grade's entry")


def test_a_neighbouring_entry_was_read_as_part_of_this_one():
    assert "\n- **" not in CLAUDE[CLAUDE.index(LEAD):CLAUDE.index(LEAD) + len(ENTRY)], "the entry range runs to the next bullet"
    assert "What the what-if re-grade" not in ENTRY


def test_the_grader_entry_had_no_pointer_to_the_new_keyword():
    """The what-if entry carries a dated pointer: `grade_row` gained `extra_rung`, the label stays `wl2`, and the shadow writes no grade into that store."""
    whatif = _whatif_entry()
    assert "Amended 26 Nov 2026 (TAKE-PROFIT-SHADOW, option A" in whatif
    for needle in ("`extra_rung=None`", "`wl2`", "ValueError", "the shadow writes no grade into the store"):
        assert needle in whatif, needle
    assert "test_the_extra_rung_changed_a_wl2_grade" in whatif


# ---------------------------------------------------------------------------------------------- the code
def test_the_entry_named_a_constant_or_a_function_the_code_does_not_have():
    for name in ("target_for", "TrailRung", "walk_lot", "grade_candidate", "day_type", "build_day", "to_json", "bootstrap_bound", "decision",
                 "render_lines", "day_section", "rule_dials"):
        assert f"`{name}`" in ENTRY, name
        assert hasattr(tps, name), name
    assert tps.FAMILY in ENTRY and tps.TRAIL_REASON in ENTRY
    assert "0.6744897501960817" in ENTRY and tps.REACH_QUANTILE == 0.6744897501960817


def test_the_entry_stated_a_number_the_code_does_not_hold():
    """The numbers of the rule are the module's: 15 sessions, 5 and 5, 10,000 resamples, the 0.5 cut, the 30-minute spacing, the 180 s start gap."""
    assert (tps.MIN_SESSIONS, tps.MIN_TREND, tps.MIN_CHOPPY, tps.BOOTSTRAP_N, tps.DAY_TYPE_CUT, tps.THIN_GAP_MIN) == (15, 5, 5, 10000, 0.5, 30.0)
    for text in ("at least 15 counted sessions", "10,000", "`abs(close - open) >= 0.5 x (high - low)`", "every 30 minutes", "more than 180 s after the fill",
                 "first 4 bytes of `sha256(family|rule)`", "`clamp(4 x s, 0.10, 0.30)`", "`clamp(0.15 x sqrt(m / 330), 0.06, 0.15)`", "Fri 27 Nov 2026"):
        assert text in ENTRY, text
    assert tps.COUNTED_FROM.isoformat() == "2026-11-27"
    assert [r.id for r in tps.RULES][1:] == ["spread_x4", "time_left", "reachable", "fixed_10", "fixed_20", "trail_after_15"]
    assert "6 rules against one control; the bound is not corrected for the 6." in ENTRY


def test_the_entry_said_the_shadow_changes_a_decision():
    for needle in ("changes no order, no limit, no setting, no risk rule and no stored grade", "not bot-loaded",
                   "No restart", "nothing that decides reads what it writes"):
        assert needle in ENTRY, needle


def test_the_entry_called_the_module_free_of_the_engine():
    """The module imports the review at the top and the review loads the engine: the entry must not say it imports no engine."""
    assert "so \"imports no engine\" is NOT claimed for it" in ENTRY


def test_the_entry_left_out_the_dependency_on_the_stop_pair_table():
    for needle in ("F14", "`merged_path`", "sunset after Fri 27 Nov", "test_the_shadow_lost_the_stop_pair_path_it_depends_on"):
        assert needle in ENTRY, needle


def test_the_entry_did_not_say_nobody_runs_the_review():
    assert "it is NOT in the evening routine today" in ENTRY and "if nobody runs it after a close the shadow writes nothing" in ENTRY


# ---------------------------------------------------------------------------------------------- files and tests
def test_the_entry_named_a_file_that_does_not_exist():
    block = ENTRY[ENTRY.index("Files: `"):]
    paths = set(re.findall(r"`((?:src|scripts|tests)/[A-Za-z0-9_./-]+)`", block))
    assert len(paths) >= 9, paths
    for path in sorted(paths):
        assert (ROOT / path).is_file(), f"the entry names {path}, which does not exist"
    for path in re.findall(r"`((?:src|scripts|tests)/[A-Za-z0-9_./-]+\.py)`", ENTRY):
        assert (ROOT / path).is_file(), f"the entry names {path}, which does not exist"


def test_the_entry_named_a_test_that_does_not_exist():
    block = ENTRY[ENTRY.index("Tests named after the mistake:"):]
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", block))
    assert len(names) >= 40, len(names)
    defined = "".join((ROOT / path).read_text() for path in TEST_FILES)
    for test in sorted(names):
        assert f"def {test}(" in defined, f"the entry names {test}, which no test file defines"


def test_the_entry_missed_a_test_the_files_define_for_the_main_mistakes():
    block = ENTRY[ENTRY.index("Tests named after the mistake:"):]
    for must in ("test_a_rule_was_added_or_changed_after_the_family_was_fixed", "test_the_real_lot_replay_had_no_profit_floor",
                 "test_a_session_after_a_control_change_was_pooled_with_the_sessions_before_it", "test_the_bootstrap_resampled_entries_not_sessions",
                 "test_the_extra_rung_changed_a_wl2_grade", "test_a_fault_in_the_shadow_took_the_report_down",
                 "test_the_day_type_was_an_input_of_a_rule", "test_the_shadow_monkeypatched_a_live_function"):
        assert must in block, must


# ---------------------------------------------------------------------------------------------- git
def _git(cwd: pathlib.Path, *args: str, ceiling: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    """A git command with no inherited ``GIT_*`` variable and ``GIT_CEILING_DIRECTORIES`` set to the folder above the repository (or the scratch clone):
    this machine's home folder is itself a git repository, and a command that cannot find its own repository must not walk up into that one."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(ceiling if ceiling is not None else ROOT.parent)
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=300, env=env)


def _not_commits(shas: list[str]) -> list[str]:
    return [sha for sha in shas if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0]


def test_a_named_sha_that_is_not_a_commit_was_skipped_not_failed():
    if not (ROOT / ".git").exists():
        pytest.skip("no git history here (an export)")
    assert _not_commits(["deadbeef"]) == ["deadbeef"]
    assert _not_commits([BASE]) == []


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order the entry states is applied at the commit that LAST EDITED THIS TEST (the entry's own commit): that commit is reverted first, then every commit the
    entry names, newest first; the whole tree is then the text of the base. A named sha that is not a commit FAILS when `.git` exists."""
    orders = re.findall(r"git revert --no-commit ((?:[0-9a-f]{8} ?)+)", ENTRY)
    assert orders == [], "the order is written as prose with the entry's own commit first, then a list"
    listed = re.findall(r"then `((?:[0-9a-f]{8} ?)+)` \(newest first", ENTRY)
    assert len(listed) == 1, ENTRY[-3000:]
    commits = listed[0].split()
    assert len(commits) >= 6, commits
    if not (ROOT / ".git").exists():
        pytest.skip("no git history here (an export): the commits cannot be looked up")
    log = _git(ROOT, "log", "-1", "--no-merges", "--format=%H", "--", THIS)
    item_head = log.stdout.strip()
    assert log.returncode == 0 and item_head, f"this test file has no history in this repository: {log.stderr.strip()[:200]}"
    missing = _not_commits([BASE, *commits])
    assert not missing, f"the entry names {missing}, which are not commits of this repository"
    sorted_commits = [c for c in _git(ROOT, "rev-list", "--no-merges", f"{BASE}..{item_head}").stdout.split() if c[:8] in commits]
    assert [c[:8] for c in sorted_commits] == commits, "the order is not newest first, or it leaves out a commit of the build"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone), ceiling=tmp_path)
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", item_head, ceiling=tmp_path).returncode == 0, "cannot check out the entry's commit"
    done = _git(clone, "revert", "--no-commit", item_head, *commits, ceiling=tmp_path)
    assert done.returncode == 0, f"git revert --no-commit {item_head} {' '.join(commits)} failed: {done.stdout[-200:]} {done.stderr[-300:]}"
    same = _git(clone, "diff", "--quiet", BASE, ceiling=tmp_path)
    assert same.returncode == 0, f"the tree is not the text of {BASE}: {_git(clone, 'diff', '--stat', BASE, ceiling=tmp_path).stdout[-400:]}"


def test_the_order_test_was_tried_at_head_and_not_at_the_commit_that_last_edited_the_test():
    text = pathlib.Path(__file__).read_text()
    assert '"log", "-1", "--no-merges", "--format=%H", "--", THIS' in text
    assert 'checkout", "--detach", "-q", item_head' in text and "checkout\", \"--detach\", \"-q\", \"HEAD\"" not in text
