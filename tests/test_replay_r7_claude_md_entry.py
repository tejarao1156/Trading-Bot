"""The CLAUDE.md entry of R7 in the rule loop's replay (REPLAY-R7, 24 Nov 2026), held to the code and to the files it names.

The entry is "The rule loop's replay applies R7 to a `long_term` rule as the live engine does", in section 4 right after
PAPER-LOSS-HALTS-OFF, with a dated pointer at the end of that entry and one in section 5 after the LEARNING-LOOP entry. These tests read
text. They keep the old sentence of 18 Nov as the record, they tie every claim about a function, a file, a test and a commit to the tree, and
they APPLY the stated rollback order in a throwaway clone (skipped when git cannot do it).

He gave no words about this fix. The entry says so, and so does a test: it quotes none of his messages as his words about R7 in the replay.
Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import os
import pathlib
import re
import shutil
import subprocess

import pytest

from tbot.shadow_learning.rules import interpret
from tbot.shadow_learning.rules.research import replay

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The rule loop's replay applies R7 to a `long_term` rule as the live engine does"
OLD_ENTRY = "- **No loss-triggered halt on paper, and R7 off for `long_term` buys (PAPER-LOSS-HALTS-OFF,"
NEXT_ENTRY = "- **The Sell button sells within seconds"
POINTER_4 = '*Amended 24 Nov 2026 (REPLAY-R7; the entry "The rule loop\'s replay applies R7" below in this section).*'
POINTER_5 = '*Amended 24 Nov 2026 (REPLAY-R7; the entry "The rule loop\'s replay applies R7" in section 4).*'
BASE = "20529576"
TEST_FILES = ("tests/test_the_replay_refused_a_long_term_buy_by_r7_that_the_live_engine_allows.py",
              "tests/test_replay_r7_claude_md_entry.py")
OLD_SENTENCE = ("the Strategy Lab, the replays and the nightly rule loop never set it, so they keep R7")


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    after = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:after])


# ---------------------------------------------------------------------------------------------- where it is filed
def test_the_entry_was_filed_in_the_wrong_place_or_a_pointer_is_missing():
    at = CLAUDE.index
    assert at(OLD_ENTRY) < at(POINTER_4) < at(LEAD) < at(NEXT_ENTRY)
    assert at(POINTER_4) < CLAUDE.find("\n- **", at(OLD_ENTRY) + 1), "the pointer sits inside the old entry, not after it"
    learning_loop = at("- **The nightly learning loop and the Apply gate (LEARNING-LOOP, 17 Nov 2026)")
    assert learning_loop < at(POINTER_5) < at("- **Learning-loop decisions D4 and D5")


def test_the_old_sentence_of_18_nov_was_rewritten_instead_of_amended():
    """The sentence is the record of what was decided on 18 Nov and a test pins it. The amendment names it and does not replace it."""
    old_entry = _flat(CLAUDE[CLAUDE.index(OLD_ENTRY):CLAUDE.index(POINTER_4)])
    assert old_entry.count(OLD_SENTENCE) == 1, "the pinned sentence was edited or lost in the entry of 18 Nov"
    entry = _entry()
    assert "never set it, so they keep R7" in entry, "the entry does not quote the old sentence it amends"
    assert "stays as the record" in entry


# ---------------------------------------------------------------------------------------------- the claims
def test_the_entry_left_out_a_part_of_the_file_style():
    entry = _entry()
    for text in ("**What changes.**", "**Not claimed.**", "**Rollback.**", "Files: `", "Tests: `", "Tests named after the mistake",
                 "**Not locked to paper in code, said plainly.**", "**His words.**", "**Defaults taken for the five open questions",
                 "confident: yes", "hindsight", "in-sample"):
        assert text in entry, text


def test_the_entry_said_he_had_given_words_about_this_fix():
    """He gave no words about R7 in the replay. The one sentence of his that the entry quotes is the one the 18 Nov entry holds, and it is
    quoted whole and said to be about the paper bot."""
    entry = _entry()
    assert "He has given no words about this fix" in entry
    sentence = "I've told you in paper trading we don't need to write all these rules, but maybe for the real money we can have these rules."
    assert f'"{sentence}"' in entry
    assert sentence in _flat(CLAUDE[CLAUDE.index(OLD_ENTRY):CLAUDE.index(POINTER_4)]), "the sentence is not in the entry it is said to come from"
    assert "about the paper bot, not about the replay" in entry


def test_the_entry_promised_profit_or_an_edge():
    entry = _entry().lower()
    for bad in ("guarantee", "will make money", "proves an edge", "profitable strategy"):
        assert bad not in entry, bad
    assert "any edge" in entry


def test_the_entry_named_a_function_a_file_or_a_test_that_does_not_exist():
    entry = _entry()
    for name in ("_r7_is_off_for", "paper_r7_off", "tier_from_mode", "GATE_TABLES", "not_as_live", "Engine._rule_context",
                 "Engine._r7_off_candidate"):
        assert re.search(r"`[^`]*" + re.escape(name) + r"[^`]*`", entry), f"the entry does not name {name}"
    assert hasattr(replay, "_r7_is_off_for") and hasattr(interpret, "GATE_TABLES") and hasattr(interpret.Plan, "order_tag")
    paths = set(re.findall(r"`((?:src|tests|scripts|docs|rules)/[A-Za-z0-9_@./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 8, paths
    missing = sorted(p for p in paths if not (ROOT / p).exists() and not p.startswith("docs/audit/"))
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES)
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 15, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus)
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_entry_said_the_nightly_float_was_changed():
    """Q2: the float of the nightly (5,000 against the live 2,000) is NOT changed by this build. The entry says it is left for him."""
    entry = _entry()
    assert "5,000" in entry and "2,000" in entry and "NOT changed" in entry
    assert "must join BEFORE" in entry and "first nightly run" in entry


def test_the_entry_said_the_review_had_not_run_or_that_the_verifier_had():
    """The review has run (MERGE AFTER FIXES) and its findings are fixed; the verifier and the full suite have not run. The entry says so."""
    entry = _entry()
    assert "adversarial review has run" in entry and "MERGE AFTER FIXES" in entry
    assert "the verifier has not yet" in entry and "the full suite has not been run on the exact commit" in entry
    assert "have not" not in entry.split("**Not claimed.**")[1].split("**Not locked")[0], "an old sentence says the review has not run"


def test_a_sha_of_the_order_that_is_not_a_commit_was_skipped():
    """S2: the stated order must name commits that exist whenever there is a ``.git``. Read from the test's own source: no ``skip`` on a missing sha."""
    source = pathlib.Path(__file__).read_text()
    body = source[source.rindex("def test_the_stated_revert_order_did_not_apply"):]    # the real one: the last
    assert 'pytest.skip(f"{sha} is not a commit' not in body
    assert "assert have.returncode == 0" in body


def test_the_entry_hid_that_it_reverses_a_documented_choice():
    entry = _entry()
    for words in ("reverses", "18 Nov", "PAPER-LOSS-HALTS-OFF", "bot-loaded", "restart"):
        assert words in entry, words


# ---------------------------------------------------------------------------------------------- the rollback order
def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_CEILING_DIRECTORIES": "/private/tmp"}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a throwaway clone at HEAD: it applies with no conflict, and the code files it names are the text of the
    base (``20529576``) afterwards; the new test file of the fix is gone."""
    entry = _entry()
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", entry)
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 4, shas
    if not (ROOT / ".git").exists() or shutil.which("git") is None:
        pytest.skip("no git here at all (an export, or no git binary): the order cannot be applied")
    for sha in (BASE, *shas):
        have = _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}")
        assert have.returncode == 0, (
            f"{sha} is not a commit of this repository, and there is a .git: a squash, a rebase or a wrong sha in the stated order "
            "(a skip here let that pass silently, review S2)")
    head = _git(ROOT, "rev-parse", "HEAD")
    if head.returncode != 0:
        pytest.skip("no HEAD")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    if made.returncode != 0:
        pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
    if _git(clone, "checkout", "--detach", "-q", head.stdout.strip()).returncode != 0:
        pytest.skip("could not check out HEAD in the clone")
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    for path in ("src/tbot/shadow_learning/rules/research/replay.py", "src/tbot/shadow_learning/rules/interpret.py",
                 "src/tbot/learning/paper_loss_halts_boot.py", "src/tbot/config.py", "src/tbot/risk/rules.py", "tests/test_paper_loss_halts_off.py",
                 "docs/research/long-term-arms-preregistration-2026-11-24.md"):
        same = _git(clone, "diff", "--quiet", BASE, "--", path)
        assert same.returncode == 0, f"{path} is not the text of {BASE} after the revert order"
    assert not (clone / TEST_FILES[0]).exists(), "the new test file is still there after the revert order"
