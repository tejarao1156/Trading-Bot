"""The CLAUDE.md entry of the money verdict and the profit lock (DR-MONEY, 22 Nov 2026), held to his words and to the code.

The entry is "The daily review judges a step by money too, and leaves a strategy in profit alone", in section 5 after the W3-REVIEW
entry, with a dated pointer at the end of the W3-REVIEW entry. These tests read text. They keep an edit from turning a quotation into a
paraphrase, and they tie every claim about a constant, a function, a file, a test and a rollback to the tree.

* The operator's words are compared with the session transcript (the JSONL of this session; the same reader as
  `tests/test_night_21_nov_claude_md_entries.py`). The check is skipped when the transcript is not on this machine.
* The rollback order is APPLIED, in a throwaway shared clone of this repository checked out at HEAD (skipped when git cannot do it).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

from tbot.research import rule_review as rr
from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
README = (ROOT / "docs" / "rules-daily" / "README.md").read_text()
LEAD = "- **The daily review judges a step by money too, and leaves a strategy in profit alone"
POINTER = '*Amended 22 Nov 2026 (DR-MONEY; the entry "The daily review judges a step by money too" below in this section).*'
BASE = "973d15e3"
MONEY_HEAD = "56a5c850"
"""The last commit of the money build. The revert order below is applied here, not at HEAD: the daily review's next entry (DR-LEARN, 22 Nov
2026) is built on top of it and edits the same files, so a revert of the money commits at a later head is not a revert to `BASE` any more."""
TEST_FILES = ("tests/test_daily_review_money_sample.py", "tests/test_daily_review_money_verdict.py",
              "tests/test_daily_review_profit_lock.py", "tests/test_daily_review_money_script.py",
              "tests/test_daily_review_money_fix_round.py", "tests/test_daily_review_money_claude_md_entry.py")

# His whole messages, with the Eastern time of each (copied from the session transcript on 22 Nov 2026).
QUOTES = {
    "first": ("what do you think it is good and do you take the previous chnages into consifderation aswell so that you understand "
              "what chanegs you made previously depeling on it and you can check how market performed if that st=rategy is working or "
              "not if working good else if not worked and you already made that change and it didnt work you can try in a diffeent "
              "way. and if a rule is working and making money never mess it.", "2026-11-22 11:55:47"),
    "second": ("that looks good. if i am good with this you do a research and u will be 100% sure befor eyou make any build right. "
               "same with all features?", "2026-11-22 12:00:48"),
    "third": ("add this to rules this has to work for all features", "2026-11-22 12:03:10"),
}


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after])


def _pointer() -> str:
    begin = CLAUDE.index(POINTER)
    end = CLAUDE.index("\n\n", begin)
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
    assert "22 Nov 2026, 11:55:47 ET" in entry
    first = QUOTES["first"][0]
    stretch = first[first.index("you can check how market performed"):]
    assert stretch in first and stretch in _flat(README), "README rule 4 quotes the working part of his first message, whole"
    assert "if a rule is working and making money never mess it." in _flat(README)
    assert "Not stopping it" in README, "his 21 Nov words stay"


def test_the_entry_left_out_the_readings_or_a_section_of_the_file_style():
    entry = _entry()
    for text in ("**Readings, said plainly.**", "**Not claimed.**", "**Rollback.**", "Files: `", "Tests: `", "Tests named after the mistake",
                 "**Shadow only; not locked to paper in code, said plainly.**", "**What the real data says",
                 "**Three defaults for his word"):
        assert text in entry, text
    assert "confident: yes" in entry, "the research rule was followed and the entry says so"


def test_the_entry_promised_profit():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "profitable strategy", "proves an edge"):
        assert bad not in entry, bad
    assert "any edge" in entry and "that a money verdict is a finding" in entry, "the Not claimed paragraph says both"


# ---------------------------------------------------------------------------------------------- the code
def test_the_entry_named_a_constant_a_function_or_a_default_the_code_does_not_have():
    entry = _entry()
    for name in ("MONEY_WINDOW_SESSIONS", "PROFIT_LOCK_COVERS_LOOSEN", "PROFIT_LOCK_MIN_TRADES", "MONEY_TERMINAL", "MONEY_FAILED",
                 "EXPERIMENT_SIGNALS", "DayMoney", "day_money", "window_money", "money_text", "judge_money", "profit_lock",
                 "ProfitLock", "_failed_in_window"):
        assert f"`{name}`" in entry, f"the entry does not name {name}"
        assert hasattr(rr, name), f"the code has no {name}"
    assert "`DayPractice.money`" in entry and "money" in {f for f in rr.DayPractice.__dataclass_fields__}
    assert rr.MONEY_WINDOW_SESSIONS == 5 and "(5)" in entry
    assert rr.PROFIT_LOCK_COVERS_LOOSEN is False and "`PROFIT_LOCK_COVERS_LOOSEN` is False" in entry
    assert rr.PROFIT_LOCK_MIN_TRADES == 1
    assert {"money_ok", "money_lost"} == set(rr.MONEY_TERMINAL) and {"money_lost"} == set(rr.MONEY_FAILED)
    assert not (rr.MONEY_TERMINAL & rr.TERMINAL), "the old reader must skip every money word"
    for word in ("`money_ok`", "`money_lost`", "`pending`", "`insufficient`", "`expired`"):
        assert word in entry


def test_the_entry_named_a_file_or_a_test_that_does_not_exist():
    entry = _entry() + " " + _pointer()
    paths = set(re.findall(r"`((?:src|tests|scripts|docs|hunks)/[A-Za-z0-9_./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 10, paths
    missing = sorted(p for p in paths if not (ROOT / p).exists() and not p.startswith("docs/audit/"))
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES)
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 20, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus)
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_readme_named_a_constant_the_code_does_not_have():
    for name in ("MONEY_WINDOW_SESSIONS", "PROFIT_LOCK_COVERS_LOOSEN"):
        assert f"`{name}`" in README and hasattr(rr, name)
    for words in ("`money_ok`", "`money_lost`", "never undoes a step", "The profit lock", "11:55:47 ET", "never read as `money_ok`"):
        assert words in README, words
    skill = (ROOT / "hunks" / "daily-review-SKILL.md").read_text()
    assert "money_lost" in skill and "Profit lock" in skill and "Not stopping it" in skill


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_filed_in_the_wrong_place_or_the_pointer_is_missing():
    at = CLAUDE.index
    review = "- **The daily review process: a change ledger, a 10-day look-back"
    assert at(review) < at(POINTER) < at(LEAD) < at("- **opening_drive lock: a path judged at 30 windows") < at("## 6. Failure and resilience")
    assert at(POINTER) < CLAUDE.find("\n- **", at(review) + 1), "the pointer sits inside the W3-REVIEW entry, not after it"
    pointer = _pointer()
    for words in ("TWO verdicts", "never rewritten", "`money_ok` or `money_lost`", "profit lock", "Not stopping it", "stays as the record"):
        assert words in pointer, words


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway clone at the money head (`MONEY_HEAD`): it applies with no conflict, and the four files it names are the text of the
    live head (`973d15e3`) afterwards; the new test files are gone."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 6, shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    head = _git(ROOT, "rev-parse", f"{MONEY_HEAD}^{{commit}}")
    if head.returncode != 0:
        pytest.skip(f"the money head {MONEY_HEAD} is not a commit here (a rebased history): the order is not applied")
    for sha in (BASE, *shas):
        if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            pytest.skip(f"{sha} is not a commit in this repository")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    if made.returncode != 0:
        pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
    if _git(clone, "checkout", "--detach", "-q", head.stdout.strip()).returncode != 0:
        pytest.skip(f"could not check out {MONEY_HEAD} in the clone")
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    for path in ("src/tbot/research/rule_review.py", "src/tbot/research/rule_review_record.py", "scripts/daily_rule_review.py",
                 "docs/rules-daily/README.md", "hunks/daily-review-SKILL.md", "tests/test_learn_rich_shadow.py",
                 "tests/test_daily_rule_review_rules.py", "tests/test_daily_review_fix_round.py"):
        same = _git(clone, "diff", "--quiet", BASE, "--", path)
        assert same.returncode == 0, f"{path} is not the text of {BASE} after the revert order"
    for path in TEST_FILES[:-1]:
        assert not (clone / path).exists(), f"{path} is still there after the revert order"


# ---------------------------------------------------------------------------------------------- fix round 1 (review of 22 Nov 2026)
def test_the_texts_said_no_better_when_the_code_says_worse():
    """N-1. The operator was told "did worse than before". The code is `after < before` per trade: an equal loss is not worse. Every
    text that states the rule says "worse than"."""
    skill = (ROOT / "hunks" / "daily-review-SKILL.md").read_text()
    sources = "\n".join((ROOT / p).read_text() for p in ("src/tbot/research/rule_review.py", "src/tbot/research/rule_review_record.py",
                                                        "scripts/daily_rule_review.py", "tests/test_daily_review_money_verdict.py"))
    for name, text in (("README", README), ("skill", skill), ("the entry", _entry()), ("the code", sources)):
        assert "no better" not in text, f"{name} still says 'no better'"
    assert "worse per trade than the trades before it" in _flat(README)
    assert "worse per trade than before" in _entry() and "an equal loss" in _entry()


def test_the_texts_said_the_last_ten_when_the_lock_reads_the_clean_sessions():
    """N-4. The lock and the money verdict read the CLEAN sessions of the last 10, and the day file says how many. README, the skill
    and the entry say it, not "the last 10 sessions"."""
    skill = (ROOT / "hunks" / "daily-review-SKILL.md").read_text()
    for name, text in (("README", _flat(README)), ("skill", _flat(skill)), ("the entry", _entry())):
        assert "clean sessions of its last 10" in text, name
    assert "in profit over its last 10 sessions" not in _flat(README) and "in profit over its last 10 sessions" not in _entry()


def test_the_entry_printed_the_two_figures_as_if_they_were_stable():
    """The review: -$371 and -$62 are arithmetic, not stable figures. The entry gives them with their fragility."""
    entry = _entry()
    for words in ("-$371", "-$62", "one regime", "9 to 20 Nov", "7 flagged rows of 94", "$270", "-$3,077", "only the sign",
                  "cut the old-window rows, THEN sweep"):
        assert words in entry, words
    # Fix round 2 (VERIFY-1, note 3): the figure named two row sets. Both are stated, and the script's own figure is named.
    for words in ("94 rows, with the capability-level degraded windows left in", "91 rows, -$2,870",
                  "The day file prints the script's figure"):
        assert words in entry, words


def test_the_entry_left_out_a_fix_of_the_review():
    """F-2, F-3, N-3 and N-5, said in the entry."""
    entry = _entry()
    for words in ("every basis that has data", "raw rows", "the rule-6 losing streak reads the same money sample",
                  "no session of the look-back before it", "REVIEW-1"):
        assert words in entry, words
