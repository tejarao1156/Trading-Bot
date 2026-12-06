"""The CLAUDE.md entry of what the daily review learns from trades (DR-LEARN, 22 Nov 2026), held to his words and to the code.

The entry is "The daily review learns from trades", in section 5 after the DR-MONEY entry, with a dated pointer at the end of the W3-REVIEW entry
and another at the end of the DR-MONEY entry. These tests read text. They keep an edit from turning a quotation into a paraphrase, and they tie
every claim about a constant, a function, a file, a test and a rollback to the tree.

* The operator's words are compared with the session transcript (the same reader as `tests/test_night_21_nov_claude_md_entries.py`). The check
  is skipped when the transcript is not on this machine.
* The rollback order is APPLIED, in a throwaway shared clone of this repository checked out at ``LIVE_HEAD`` (see below; skipped when git cannot do it).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import practice_splits as ps
from tbot.research import rule_review as rr
from tests._model_layer_removed import (
    exists_or_removed,
    import_if_present,
    read_unless_removed,
    removed_path,
    removed_test,
)
from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
pf = import_if_present("tbot.research.promotion_freeze")
"""The freeze module is read lazily (plan R-F (2)): ``None`` when a removal took it out and the removed-names list names it; a module that is missing and not on the list still raises."""


def _readme() -> str:
    """The daily review's README, read lazily: the calling test skips when a removal took the file out and the removed-names list names it."""
    return read_unless_removed(ROOT, "docs/rules-daily/README.md")


LEAD = "- **The daily review learns from trades: every trade is looked at"
POINTER_REVIEW = '*Amended 22 Nov 2026 (DR-LEARN; the entry "The daily review learns from trades" below in this section).* A no-trade day'
POINTER_MONEY = '*Amended 22 Nov 2026 (DR-LEARN; the entry "The daily review learns from trades" below in this section).* A tightening step'
MONEY_HEAD = "56a5c850"
LIVE_HEAD = "c349e90f"
"""The head the entry's revert order was written for and tried on (the wave-4 go-live record, 23 Nov 2026). F13 (24 Nov 2026) edits
lines of ``rule_review.py``, ``rule_review_record.py`` and ``eod_review.py`` that the order reverts (and F8 and F5 of the same wave edit
``eod_review.py`` and ``scripts/daily_rule_review.py``), so on a later head the order conflicts: a later build comes out FIRST, as the rollback paragraphs at the top of CLAUDE.md say. The order is therefore applied
to this head, not to whatever HEAD is (the same rule as the wave-3 harness, which applies its orders to ``04a39e66``)."""
TEST_FILES = ("tests/test_review_practice_splits.py", "tests/test_review_trade_book.py", "tests/test_review_decide_order.py",
              "tests/test_review_why_no_trade.py", "tests/test_review_promotion_freeze.py", "tests/test_review_paper_proposals.py",
              "tests/test_review_learns_mutants.py", "tests/test_review_learns_fix_round1.py", "tests/test_review_learns_claude_md_entry.py")

# His whole messages, with the Eastern time of each (copied from the session transcript on 22 Nov 2026). The last one is a bare
# "advice on all": the message as sent ends with a stray quote mark, which a transcript match ignores (`words in text`).
QUOTES = {
    "first": ("what do you suggest on 6 it have to best and optimized to decrease wrong trades yyou look at previous trades and chanegs adn "
              "do based on it. main goal it to make it better", "2026-11-22 14:02:51"),
    "second": ("yes, if no trades it have to look why no trades and try enhcing how and better we can do", "2026-11-22 14:04:48"),
    "third": ("all the trades have to be looked by every day eod", "2026-11-22 14:07:37"),
    "fourth": ("this rule applies to all stargtegies", "2026-11-22 14:07:58"),
    "fifth": ("1. we asked to ignore 5 min check right we went on with 7 to 8 per min. and yes", "2026-11-22 14:13:07"),
    "sixth": ("advice on all", "2026-11-22 14:27:47"),
    # fix round 1 (23 Nov 2026): the standing rule the review's first finding (SHOULD-FIX-0) is about
    "seventh": ("dont make any changes doreclty tell me what changes you are planning to make once i apoiorve go ahead", "2026-11-22 23:40:52"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after])


def _pointer(lead: str) -> str:
    begin = CLAUDE.index(lead)
    end = CLAUDE.index("\n\n", begin)
    return _flat(CLAUDE[begin:end])


# ---------------------------------------------------------------------------------------------- his words
def test_a_quotation_of_his_is_not_in_the_transcript():
    """Each message is a whole message of his, at the time given. A paraphrase inside quote marks reached this file as his words more than
    once (RULES-6)."""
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
    assert "22 Nov 2026, 14:02:51 ET" in entry
    assert "stray quote mark" in entry, "the sixth message is a bare 'advice on all' that ends with a stray quote mark: the entry says so"
    for words in ("4, 6 and 7", "never mess it", "Not stopping it"):
        assert words in entry or words in _flat(_readme()), words
    assert "Not stopping it" in _readme() and "if a rule is working and making money never mess it" in _flat(_readme())


def test_the_entry_left_out_the_readings_or_a_section_of_the_file_style():
    entry = _entry()
    for text in ("**Readings, said plainly", "**Not claimed.**", "**Rollback.**", "Files: `", "Tests: `", "Tests named after the mistake",
                 "**Shadow only; not locked to paper in code, said plainly.**", "**What the real data says", "**What the verifiers found.**",
                 "**What changes.**"):
        assert text in entry, text
    assert "confident: yes" in entry and "Phase 1" in entry, "the research rule was followed and the entry says so"
    assert "`confident: no`" in entry and "NOT built" in entry, "Phase 2 is not built and the entry says so"


def test_the_entry_promised_profit():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge", "is safer than"):
        assert bad not in entry, bad
    assert "any edge" in entry and "more profitable" in entry, "the Not claimed paragraph says both"
    assert "fewer wrong trades on the recorded evidence" in entry


# ---------------------------------------------------------------------------------------------- the code
def test_the_entry_named_a_constant_a_function_or_a_default_the_code_does_not_have():
    entry = _entry()
    for module, names in (
            (ps, ("SPLITS", "evaluate_splits", "tighten_test", "loosen_test", "stream_test", "replay_macd_bars", "ZONE_STEPS",
                  "MIN_SIDE_WINDOWS", "MIN_SIDE_SESSIONS", "T_STAR", "UNDERLYING_COST_BP", "evaluate_long_term", "replay_exit", "LotInput",
                  "paper_step", "LONG_TERM_BREAK")),
            (rr, ("decide", "_evidence_candidate", "_is_split_tighten", "_money_window", "judge_changes", "judge_money", "split_windows",
                  "PAPER_PROPOSAL_KEYS", "PAPER_HELD_KEYS", "PaperProposal", "paper_proposals", "PROFIT_LOCK_COVERS_LOOSEN", "Condition")),
            *(((pf, ("read_freeze", "Freeze")),) if pf is not None else ())):
        for name in names:
            assert re.search(rf"`(?:[A-Za-z_]+\.)*{re.escape(name)}(?:\.[A-Za-z_]+)?`", entry), f"the entry does not name {name}"
            assert hasattr(module, name), f"the code has no {name}"
    assert (ps.MIN_SIDE_WINDOWS, ps.MIN_SIDE_SESSIONS, ps.T_STAR, ps.UNDERLYING_COST_BP, ps.ZONE_STEPS) == (5, 3, 2.0, 18.0, 3)
    for text in ("(5 and 3)", "at least 5 independent windows", "at least 3 sessions", "at least 2.0", "`UNDERLYING_COST_BP` (18)", "three steps"):
        assert text in entry, text
    assert [s.sid for s in ps.SPLITS if not s.proposal_only] == [f"S{i}" for i in range(1, 10)]
    assert set(rr.PAPER_PROPOSAL_KEYS) == {"long_term_stop_fraction", "long_term_target_dte"}
    for key in rr.PAPER_PROPOSAL_KEYS:
        assert f"`{key}`" in entry
    assert "`shadow_auto_promotion_enabled`" in entry and "`scripts/review_freeze.py`" in entry
    assert pf is not None or removed_path("src/tbot/research/promotion_freeze.py"), "the freeze module is gone and is not on the removed-names list"


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry() + " " + _pointer(POINTER_REVIEW) + " " + _pointer(POINTER_MONEY)
    paths = set(re.findall(r"`((?:src|tests|scripts|docs|hunks)/[A-Za-z0-9_./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 15, paths
    missing = sorted(p for p in paths if not exists_or_removed(ROOT, p) and not p.startswith("docs/audit/"))
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES if (ROOT / f).exists() or not removed_path(f))
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 35, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus and not removed_test(n))
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_readme_named_a_rule_or_a_command_that_is_not_there():
    flat = _flat(_readme())
    for words in ("Amended 22 Nov 2026 (DR-LEARN", "reach is at least one", "5 independent", "Welch t is at least 2.0", "FIXED list of splits",
                  "9. **Every trade is looked at", "10. **Frozen for promotion", "scripts/review_freeze.py", "FREEZE BROKEN",
                  "`long_term_stop_fraction` and `long_term_target_dte`", "14:07:37", "14:13:07"):
        assert words in flat, words
    if (ROOT / "scripts" / "review_freeze.py").is_file():
        source = (ROOT / "scripts" / "review_freeze.py").read_text()
        for flag in ("--words", "--apply", "--data-dir"):
            assert f'"{flag}"' in source, flag
    else:
        assert removed_path("scripts/review_freeze.py"), "scripts/review_freeze.py is gone and is not on the removed-names list"
    if (ROOT / "hunks" / "daily-review-SKILL.md").is_file():
        skill = (ROOT / "hunks" / "daily-review-SKILL.md").read_text()
        for words in ("Every trade and why no trade", "The fixed split list", "Frozen for promotion", "review_freeze.py", "reach >= 1"):
            assert words in skill, words
    else:
        assert removed_path("hunks/daily-review-SKILL.md"), "hunks/daily-review-SKILL.md is gone and is not on the removed-names list"


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_filed_in_the_wrong_place_or_a_pointer_is_missing():
    at = CLAUDE.index
    review = "- **The daily review process: a change ledger, a 10-day look-back"
    money = "- **The daily review judges a step by money too, and leaves a strategy in profit alone"
    assert at(review) < at(POINTER_REVIEW) < at(money) < at(POINTER_MONEY) < at(LEAD)
    assert at(LEAD) < at("- **opening_drive lock: a path judged at 30 windows") < at("## 6. Failure and resilience")
    assert at(POINTER_REVIEW) < CLAUDE.find("\n- **", at(review) + 1), "the pointer sits inside the W3-REVIEW entry, not after it"
    assert at(POINTER_MONEY) < CLAUDE.find("\n- **", at(money) + 1), "the pointer sits inside the DR-MONEY entry, not after it"
    for words, pointer in (("a no-trade day", _pointer(POINTER_REVIEW)), ("window of 5 clean sessions", _pointer(POINTER_MONEY))):
        assert words.lower() in pointer.lower(), words
        assert "stays as the record" in pointer, pointer


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway clone at ``LIVE_HEAD`` (see there): it applies with no conflict, the files it names are the text of the money head
    (`56a5c850`, the head of the money branch after its fix round 2) afterwards, and the new files are gone (the entry test itself is in the entry's own commit, which is not in the order)."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 7, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    head = _git(ROOT, "rev-parse", LIVE_HEAD)
    if head.returncode != 0:
        pytest.skip(f"git cannot read {LIVE_HEAD} here")
    for sha in (MONEY_HEAD, *shas):
        if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            pytest.skip(f"{sha} is not a commit in this repository")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    if made.returncode != 0:
        pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
    if _git(clone, "checkout", "--detach", "-q", head.stdout.strip()).returncode != 0:
        pytest.skip(f"could not check out {LIVE_HEAD} in the clone")
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    for path in ("src/tbot/research/rule_review.py", "src/tbot/research/rule_review_record.py", "src/tbot/research/eod_review.py",
                 "scripts/daily_rule_review.py", "scripts/apply_shadow_step.py", "docs/rules-daily/README.md", "hunks/daily-review-SKILL.md",
                 "tests/test_daily_rule_review_rules.py", "tests/test_daily_review_fix_round.py",
                 "tests/test_daily_review_money_claude_md_entry.py", "src/tbot/ops/change_ledger.py", "tests/test_apply_shadow_step.py"):
        same = _git(clone, "diff", "--quiet", MONEY_HEAD, "--", path)
        assert same.returncode == 0, f"{path} is not the text of {MONEY_HEAD} after the revert order"
    for path in (*TEST_FILES[:-1], "src/tbot/research/practice_splits.py", "src/tbot/research/trade_book.py",
                 "src/tbot/research/promotion_freeze.py", "scripts/review_freeze.py", "scripts/approve_shadow_steps.py"):
        assert not (clone / path).exists(), f"{path} is still there after the revert order"
