"""The CLAUDE.md entry of the daily invariants (DAILY-INVARIANTS, 25 Nov 2026), held to the code and to the tree.

The entry is "Three of the register's invariants as daily checks of the end-of-day review", in section 5 beside the review entries. These
tests read text. They tie every claim about a file, a test, a constant and a rollback to the tree, and they keep a quotation of his from being
invented: **no message of his names these invariants**, so the entry quotes none and says so.

* The entry's text ends at the FIRST following top-level bullet, never at a fixed next heading: other items' entries land beside this one at
  the join.
* The rollback order is APPLIED, in a throwaway shared clone checked out at the commit that LAST edited this test (never HEAD: a later
  build may edit the files the order reverts). With no ``.git`` here (an export) the test skips; with ``.git`` a sha that is missing is a
  FAILURE, so a rebase or a squash that renames a commit is found, not skipped.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import daily_invariants as di

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
THIS = "tests/test_daily_invariants_claude_md_entry.py"
LEAD = "- **Three of the register's invariants as daily checks of the end-of-day review: INV-01, INV-03 and INV-04"
BASE = "20529576"
"""The head this build was made from (the wave-5 go-live record): ``src``, ``scripts`` and ``tests`` equal it after the revert order."""
NEW_FILES = ("src/tbot/research/daily_invariants.py", "tests/_daily_invariants_support.py",
             "tests/test_daily_invariants_held_lot_bid.py", "tests/test_daily_invariants_stop_sales.py",
             "tests/test_daily_invariants_entry_orders.py", "tests/test_a_broken_invariant_left_no_line_in_the_daily_record.py",
             "tests/test_daily_invariants_cannot_reach_the_live_desk.py", THIS)
TEST_FILES = tuple(f for f in NEW_FILES if f.startswith("tests/test_"))


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(text: str = CLAUDE) -> str:
    """From the entry's heading to the FIRST following top-level bullet (or the end of the file), flattened."""
    begin = text.index(LEAD)
    after = text.find("\n- **", begin + 1)
    return _flat(text[begin:after if after != -1 else len(text)])


def _paragraph(name: str) -> str:
    entry = _entry()
    start = entry.index(name)
    end = entry.find("**", start + len(name) + 2)
    return entry[start:end if end != -1 else len(entry)]


# ---------------------------------------------------------------------------------------------------------- where it sits
def test_the_entry_was_filed_outside_section_5_or_twice():
    assert CLAUDE.count(LEAD) == 1
    assert CLAUDE.index("## 5. Learning integrity") < CLAUDE.index(LEAD) < CLAUDE.index("## 6. Failure and resilience")
    assert CLAUDE.index("- **Texts of wave 5:") < CLAUDE.index(LEAD), "it sits after the wave-5 review entries"


def test_the_entry_range_was_cut_at_a_fixed_heading():
    """The text of the entry ends at the first following top-level bullet: a bullet that lands beside it at the join (planted here, right after
    the entry) ends the range, and nothing of it is read as this entry's."""
    entry = _entry()
    assert "opening_drive lock: a path judged at 30 windows" not in entry
    assert "**Rollback.**" in entry and "Tests named after the mistake" in entry, "the whole entry is inside the range"
    marker = "\n- **opening_drive lock: a path judged at 30 windows"
    assert CLAUDE.count(marker) == 1
    planted = CLAUDE.replace(marker, "\n- **An entry of another item that lands beside this one at the join.** Its own words.\n" + marker, 1)
    assert _entry(planted) == entry, "a following bullet changed the range"
    assert "lands beside" not in _entry(planted)


def test_the_entry_left_out_a_part_of_the_file_style():
    entry = _entry()
    for text in ("**His words for this feature.**", "**Readings, said plainly", "**What changes.**", "**INV-01.**", "**INV-03.**", "**INV-04.**",
                 "**Not claimed.**", "**Not locked to paper in code, said plainly.**", "**Rollback.**", "Files: `", "Tests: `",
                 "Tests named after the mistake", "**What the real ledger says (hindsight", "**Four statements of the register",
                 "**Gates still to run (the coordinator's):**"):
        assert text in entry, text
    assert "confident: yes" in entry and "tests written first" in entry
    assert "34 planted defects" in entry and "Not the full suite." in entry, "the entry says what was run and what was not"
    assert "record only" in entry and "not locked to paper in code" in entry


# ------------------------------------------------------------------------------------------------------------- his words
def test_a_quotation_of_his_was_invented_for_a_feature_he_gave_no_words_on():
    """No message of his names the invariants (the transcript was searched): the entry says so and presents no quoted sentence as his."""
    entry = _entry()
    assert "None. No message of his in the session transcript names" in entry
    assert "His words (Eastern time" not in entry, "that heading introduces words copied from the transcript: there are none here"
    assert "the coordinator's defaults" in entry and "none is his word" in entry
    for number in range(1, 8):
        assert f"({number})" in entry, f"reading ({number}) is missing"


def test_a_statement_of_the_bot_was_called_his_error():
    paragraph = _paragraph("**Four statements of the register that the brief found wrong**")
    assert "none is an error of his" in paragraph and "findings of the brief" in paragraph
    for words in ("4 times in 4 sessions", "`open_source` is not a stored field", "holds on its first day", "INV-03 covers stops that were SENT"):
        assert words in paragraph, words


def test_the_entry_promised_profit():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "is safer than"):
        assert bad not in entry, bad
    assert "no edge, no profit" in entry and "makes the bot safer by itself" in entry


# --------------------------------------------------------------------------------------------------------------- the tree
def test_a_file_the_entry_names_does_not_exist():
    entry = _entry()
    named = set(re.findall(r"`((?:src|scripts|tests)/[A-Za-z0-9_./-]+\.(?:py|sql|html|json))`", entry))
    assert len(named) >= 8, named
    missing = sorted(p for p in named if not (ROOT / p).exists())
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    for path in NEW_FILES:
        assert (ROOT / path).exists(), path


def test_a_test_the_entry_names_does_not_exist():
    paragraph = _paragraph("Tests named after the mistake")
    names = re.findall(r"`(test_[a-z0-9_]+)`", paragraph)
    assert len(names) >= 30, len(names)
    source = "\n".join((ROOT / f).read_text(encoding="utf-8") for f in TEST_FILES)
    missing = [n for n in names if f"def {n}(" not in source]
    assert not missing, f"the entry names tests that do not exist: {missing}"


def test_the_entry_numbers_were_not_the_codes():
    """Every constant the entry states is the module's."""
    entry = _entry()
    assert di.STALE_RUN_CYCLES == 3 and "A run of 3 or more cycles in a row is BROKEN" in entry
    assert di.GAP_CYCLES * 60 == 150 and "more than 2.5 cycles (150 s)" in entry
    assert di.STOP_LATE_LIMIT_CYCLES == 2 and "more than 2 or never filled is BROKEN" in entry
    assert di.FRESH_AGE_S == 30.0 and "from 0 to 30 s inclusive" in entry
    assert dt.date(2026, 11, 19) == di.INV01_SCOPE_START and "from 19 Nov 2026" in entry
    assert di.OPEN_SOURCE_TEXT == "Webull 1-minute bar book, the 09:30 bar" and f'"{di.OPEN_SOURCE_TEXT}"' in entry
    assert "`why` 13 Nov 2026" in entry and "`quote_stamp` 21 Nov 2026 15:37:12" in entry and "`entry_record` 24 Nov 2026 07:03:24" in entry
    assert di.LIVE_FROM["why"] == dt.datetime(2026, 11, 13, 0, 0, tzinfo=di.ET)
    assert di.LIVE_FROM["quote_stamp"] == dt.datetime(2026, 11, 21, 15, 37, 12, tzinfo=di.ET)
    assert di.LIVE_FROM["entry_record"] == dt.datetime(2026, 11, 24, 7, 3, 24, tzinfo=di.ET)
    for prefix in di.LINE_PREFIXES:
        assert f"`{prefix}`" in entry, prefix


# ----------------------------------------------------------------------------------------------------------- the rollback
def _clean_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway shared clone checked out at the commit that LAST edited this test: clean, and ``src``, ``scripts``
    and ``tests`` equal the head this build was made from afterwards, with every new file gone. A sha that is missing fails when there is a
    ``.git`` (a rebase or a squash renamed it); with no ``.git`` (an export) the test skips."""
    rollback = _paragraph("**Rollback.**")
    order = rollback.split("`tests/test_daily_invariants_claude_md_entry.py` applies it")[0]
    assert order != rollback, "the entry no longer says that its test applies the order"
    stated = re.findall(r"`([0-9a-f]{8})`", order)          # only the order: later sentences name other commits (the base, `c349e90f`)
    assert stated == ["473bb5d8", "6157456e", "bbe5eeb7"], f"the entry names the guard commit, the test commit and the code commit, newest first: {stated}"
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    log = _git(ROOT, "log", "--format=%H", "--", THIS)
    assert log.returncode == 0, f"git cannot read the history of {THIS}: {log.stderr.strip()[:200]}"
    entry_commits = log.stdout.split()
    assert entry_commits, f"no commit has edited {THIS}: the entry and its test are not committed, or the history was rewritten"
    for sha in (BASE, *stated):
        found = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert found.returncode == 0, f"{sha} is not a commit in this repository (a rebase or a squash renamed it?)"
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    assert _git(clone, "checkout", "--detach", "-q", entry_commits[0]).returncode == 0, f"could not check out {entry_commits[0]} in the clone"
    done = _git(clone, "revert", "--no-commit", *entry_commits, *stated)
    assert done.returncode == 0, f"git revert --no-commit {' '.join([*entry_commits, *stated])} failed: {done.stdout[-300:]} {done.stderr[-300:]}"
    same = _git(clone, "diff", "--quiet", BASE, "--", "src", "scripts", "tests")
    assert same.returncode == 0, f"src, scripts and tests are not the text of {BASE} after the revert order"
    for path in NEW_FILES:
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
