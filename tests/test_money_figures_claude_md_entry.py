"""The CLAUDE.md entry of the money figures and the Kill-3 report (MONEY-FIGURES, plan row 30, 25 Nov 2026), held to his words and to the code.

The entry is "Money figures: n and a standard error beside every total ...", in section 5 after the "Texts of wave 5" entry, with a dated
pointer at the end of the DR-MONEY entry. These tests read text. They keep an edit from turning a quotation into a paraphrase, and they
tie every claim about a constant, a function, a file, a test and a rollback to the tree.

**Join-safe by design** (other items' entries land beside this one at the join): the entry's text ends at the first following top-level
bullet, never at a named next entry; the revert order is applied at the commit that last edited THIS test file, not at HEAD; a commit of
the order that is missing FAILS when ``.git`` exists (the test skips only when there is no git at all, as in a ``git archive`` export).

* The operator's words are compared with the session transcript (skipped when it is not on this machine).
* The rollback order is APPLIED, in a throwaway shared clone.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import eod_review as er
from tbot.research import pnl_summary as ps
from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **Money figures: n and a standard error beside every total"
POINTER = "*Amended 25 Nov 2026 (MONEY-FIGURES;"
BASE = "20529576"
THIS_TEST = "tests/test_money_figures_claude_md_entry.py"
ORDER_AT = "470f318c"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
TEST_FILES = ("tests/test_pnl_summary.py", "tests/test_money_totals_carry_n_and_se.py", "tests/test_money_totals_on_the_page.py",
              "tests/test_money_figures_review.py", "tests/test_money_figures_rule_review.py", "tests/test_kill3_line.py",
              "tests/test_the_money_summary_cannot_reach_a_decision.py", "tests/test_money_figures_fix_round.py", THIS_TEST)

# His whole messages, with the Eastern time of each (copied from the session transcript on 25 Nov 2026).
QUOTES = {
    "research": ("If not, can you do a deep research on this? And once you're done with this particular research on how do I fix this, "
                 "just make and build the file, build status file, and add all these caps into that. All these caps into that in a box, "
                 "and order it by importance until tomorrow morning. By tomorrow morning, we have to fix most of the important issues, "
                 "something like trading issues. So that we have to make it profitable", "2026-11-24 22:17:29"),
    "list": ("So from the list which I gave you, you just have have 26. That's it. I see there are 112 or 115, right?",
             "2026-11-24 23:41:21"),
    "morning": ("Okay, can you try completing by tomorrow morning and can you do that by tomorrow morning? So once I plug in, you can run "
                "on full agent, so that by morning you can validate, verify and everything, and can get it done by tomorrow morning "
                "before the market opens.", "2026-11-24 23:45:44"),
    "go": ("start at full scale", "2026-11-25 01:43:02"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    """The entry's text: from its heading to the first following top-level bullet (not to a named entry: others land beside it)."""
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after if after != -1 else len(CLAUDE)])


def _pointer() -> str:
    begin = CLAUDE.index(POINTER)
    end = CLAUDE.index("\n", begin)
    return _flat(CLAUDE[begin:end])


# ---------------------------------------------------------------------------------------------- his words
def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each message is a whole message of his, at the time given. A paraphrase inside quote marks reached this file as his words
    more than once (RULES-6)."""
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
    entry = _entry()
    for name, (words, stamp) in QUOTES.items():
        assert f'"{words}"' in entry, f"{name} is not quoted exactly in the entry"
        assert stamp.split(" ")[1] + " ET" in entry, f"{stamp} is missing from the entry"
    assert "No message of his names E7, V5, INV-11 or Kill 3" in entry, "the entry no longer says he gave no words on the feature"


def test_the_entry_left_out_a_section_of_the_file_style():
    entry = _entry()
    for text in ("**The operator's words (Eastern time, copied from the session transcript", "**Readings, said plainly.**",
                 "**Not claimed.**", "**Rollback.**", "Files: `", "Tests: `", "Tests named after the mistake",
                 "**Not locked to paper in code, said plainly.**", "**What the real ledger says", "**The method, pinned",
                 "**Gates, said plainly.**", "**Deployment.**"):
        assert text in entry, text
    assert "confident: yes" in entry, "the research rule was followed and the entry says so"


def test_the_entry_promised_profit_or_a_verdict():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "kill 3 has fired"):
        assert bad not in entry, bad
    assert "any edge" in entry and "kill 3 has not fired" in entry, "the Not claimed paragraph and the real figure say both"


# ---------------------------------------------------------------------------------------------- the code
def test_the_entry_named_a_constant_a_function_or_a_number_the_code_does_not_have():
    entry = _entry()
    for name in ("kill3_lines", "KILL3_MIN_LOTS", "clustered_se", "summary_json", "StreamStats", "DayMoney", "window_money",
                 "money_text", "BasisFigure", "profit_lock", "judge_money", "LONG_TERM_BREAK"):
        assert name in entry, f"the entry does not name {name}"
    assert er.KILL3_MIN_LOTS == 60 and "(60)" in entry
    assert ps.TOO_FEW_SESSIONS == 10 and "Under 10 sessions" in entry
    assert ps.METHOD_WORDS == "one-sided 95%, t" and '"one-sided 95%, t"' in entry
    assert ps.FLOOR == 30 and "30" in entry
    assert callable(er.read_kill3_version) and hasattr(er.StreamStats, "independent_se") and hasattr(er.StreamStats, "independent_lower")
    # the fix round (25 Nov 2026): the method sentence is served once; the page's number for "too few sessions" is the leaf's
    assert "METHOD_SENTENCE" in entry and "summary_method" in entry and "SE_TOO_FEW_SESSIONS" in entry
    assert len(ps.METHOD_SENTENCE) == 155 and "155-character" in entry
    assert '"summary_method"' in (ROOT / "src" / "tbot" / "web" / "trades_view.py").read_text()
    assert re.search(r"const SE_TOO_FEW_SESSIONS\s*=\s*10;", (ROOT / "src" / "tbot" / "web" / "static" / "index.html").read_text())
    from tbot.research import rule_review as rr
    assert {"own_values", "what_if_values"} <= set(rr.DayMoney.__dataclass_fields__)
    assert [f for f in rr.BasisFigure.__dataclass_fields__] == ["n", "wins", "net", "raw_n", "raw_net"]


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry() + " " + _pointer()
    # `docs/` paths are not required on the tree: `docs/audit/` is local only, and the fixes file the entry cites is the operator's
    # working list, which the coordinator files separately.
    paths = set(re.findall(r"`((?:src|tests|scripts|hunks)/[A-Za-z0-9_./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 12, paths
    missing = sorted(p for p in paths if not (ROOT / p).exists())
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES)
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 20, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus)
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_entry_gave_the_fixes_files_bounds_for_the_39_lots():
    """The 39 lots' figures in the entry are the ones the leaf computes on the fixture (not the fixes file's -$28.10 and -$54.35)."""
    import json

    from tests.test_pnl_summary import FIXTURE, V2_START
    from tests.test_pnl_summary import _lots as lots

    rows = lots()
    s = ps.summarize([x["net"] for x in rows], session_keys=[x["day"] for x in rows])
    e = ps.summarize([x["net"] for x in rows if x["opened"] >= V2_START], session_keys=[x["day"] for x in rows if x["opened"] >= V2_START])
    entry = _entry()
    for words in (f"+${s.total:,.2f}", f"SE ${s.se:.2f}", f"-${abs(s.lower):.2f}", f"SE ${s.se_sessions:.2f}", f"-${abs(s.lower_sessions):.2f}",
                  f"-${abs(e.total):,.2f}", f"SE ${e.se:.2f}", f"-${abs(e.lower):.2f}", f"-${abs(e.lower_sessions):.2f}"):
        assert words in entry, words
    assert "-$28.10" in entry and "-$54.35" in entry and "1.690" in entry, "the entry no longer says where the old figures came from"
    assert json.loads(FIXTURE.read_text())["lots"], "the fixture of the 39 lots is empty"


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_filed_in_the_wrong_place_or_the_pointer_is_missing():
    at = CLAUDE.index
    assert at("- **The daily review judges a step by money too") < at(POINTER) < at(LEAD) < at("## 6. Failure and resilience")
    dr_money_end = CLAUDE.find("\n- **", at("- **The daily review judges a step by money too") + 1)
    assert at(POINTER) < dr_money_end, "the pointer sits inside the DR-MONEY entry, not after it"
    pointer = _pointer()
    for words in ("`money_text`", "standard error", "`BasisFigure`", "profit lock", "stays as the record"):
        assert words in pointer, words


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway shared clone at the commit that last edited THIS test (so it is the commit the entry
    describes, and other items merged beside it later do not move the check): no conflict, the new test files are gone, and every
    file the order changes is the text of the commit before the first of them (a file another item changed since is not compared).
    A commit of the order that is not in this repository FAILS when there is a ``.git``: it skips only with no git at all."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 5, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    missing = [sha for sha in (BASE, *shas) if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0]
    assert not missing, f"the order names commits that are not in this repository: {missing}"
    last = _git(ROOT, "log", "-1", "--format=%H", ORDER_AT, "--", THIS_TEST)
    assert last.returncode == 0, last.stderr[-200:]
    head = last.stdout.strip()
    assert head.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {THIS_TEST} (git log found {head[:8]!r})"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", head).returncode == 0, f"could not check out {head} in the clone"
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    before = f"{shas[-1]}^"                                                     # the commit before the oldest commit of the order
    touched = _git(ROOT, "diff", "--name-only", before, shas[0]).stdout.split()
    assert touched, "the order changes no file"
    moved_since = set(_git(ROOT, "diff", "--name-only", shas[0], head).stdout.split())
    for path in touched:
        if path in moved_since or path in ("CLAUDE.md", THIS_TEST):
            continue                                                            # another item or the docs commit changed it since
        same = _git(clone, "diff", "--quiet", before, "--", path)
        assert same.returncode == 0, f"{path} is not the text of {before} after the revert order"
    for path in TEST_FILES[:-1]:
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
    assert not (clone / "src" / "tbot" / "research" / "pnl_summary.py").exists()


def test_the_entry_said_the_page_was_never_looked_at_in_a_browser():
    """The review measured the header in the repo's Chromium and found three rows at 1440. The entry now says what was measured on the
    fix round (the same numbers as the base), and no longer says that the page was never looked at."""
    entry = _entry()
    assert "never looked at in a browser" not in entry
    for words in ("2 rows and 77 px on both", "3 rows and 108 px on both", "9 rows and 309 px on both", "15 tests"):
        assert words in entry, words
