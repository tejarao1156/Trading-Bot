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

from tests._model_layer_removed import exists_or_removed, import_unless_removed, removed_test

# G0 of the 5 Dec 2026 removal (plan R-F (2)): the rule loop's modules are imported lazily, inside the test that reads them, and skip only when they are on the removed-names list.

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **The rule loop's replay applies R7 to a `long_term` rule as the live engine does"
OLD_ENTRY = "- **No loss-triggered halt on paper, and R7 off for `long_term` buys (PAPER-LOSS-HALTS-OFF,"
NEXT_ENTRY = "- **The Sell button sells within seconds"
POINTER_4 = '*Amended 24 Nov 2026 (REPLAY-R7; the entry "The rule loop\'s replay applies R7" below in this section).*'
POINTER_5 = '*Amended 24 Nov 2026 (REPLAY-R7; the entry "The rule loop\'s replay applies R7" in section 4).*'
BASE = "20529576"
ORDER_AT = "a2c4e104"
"""The commit the stated revert order is applied at: this test's own last edit before the 5 Dec 2026 removal (plan X13). It is pinned and not found
with ``git log -1``, because the removal edits this file and a found anchor would move with every edit (``tests/test_the_entry_tests_pin_their_revert_anchors.py``)."""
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
    replay = import_unless_removed("tbot.shadow_learning.rules.research.replay")
    interpret = import_unless_removed("tbot.shadow_learning.rules.interpret")
    assert hasattr(replay, "_r7_is_off_for") and hasattr(interpret, "GATE_TABLES") and hasattr(interpret.Plan, "order_tag")
    paths = set(re.findall(r"`((?:src|tests|scripts|docs|rules)/[A-Za-z0-9_@./-]+\.[a-z]+)`", entry))
    assert len(paths) >= 8, paths
    missing = sorted(p for p in paths if not exists_or_removed(ROOT, p) and not p.startswith("docs/audit/"))
    assert not missing, f"the entry names files that are not on the tree: {missing}"
    corpus = "\n".join((ROOT / f).read_text() for f in TEST_FILES if (ROOT / f).exists() or not exists_or_removed(ROOT, f))   # a listed test file that is on the removed-names list is not read
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", entry))
    assert len(names) >= 15, names
    absent = sorted(n for n in names if f"def {n}(" not in corpus and not removed_test(n))
    assert not absent, f"the entry names tests that no listed file defines: {absent}"


def test_the_entry_said_the_nightly_float_was_changed():
    """Q2: the float of the nightly (5,000 against the live 2,000) is NOT changed by this build. The entry says it is left for him."""
    entry = _entry()
    assert "5,000" in entry and "2,000" in entry and "NOT changed" in entry
    assert "must join BEFORE" in entry and "first nightly run" in entry


VERDICT_FACTS = ("VERIFIED WITH NOTES", "Wed 25 Nov 2026", "about 03:10 ET", "as the coordinator read it", "157,248 cells",
                 "0 differences", "35 mutants killed", "13 by the differential alone", "48 golden-file tests",
                 "8 registered rule hashes unchanged")
"""What the entry may say about the independent verifier's verdict, as the coordinator relayed it (25 Nov 2026, about 03:10 ET). A text that
says VERIFIED must carry every one of them; a text that claims a verdict with none of them (a verdict that is not there) fails."""


def _verdict_is_backed(text: str) -> bool:
    """True when ``text`` claims no verdict, or claims one with every fact of ``VERDICT_FACTS``."""
    if "VERIFIED" not in text:
        return True
    return all(words in text for words in VERDICT_FACTS)


def _claims() -> str:
    return _entry().split("**Not claimed.**")[1].split("**Not locked")[0]


def test_the_entry_said_the_review_had_not_run_or_that_the_verifier_had():
    """The review has run (MERGE AFTER FIXES) and its findings are fixed. The independent verifier's verdict is in (VERIFIED WITH NOTES, as the
    coordinator read it, with its figures), and the full suite runs once on the frozen join head, not on this branch. The old sentences
    ("the verifier has not yet", "the full suite has not been run on the exact commit") are gone: they were true on 25 Nov 2026 before 03:10 ET."""
    entry, claims = _entry(), _claims()
    assert "adversarial review has run" in claims and "MERGE AFTER FIXES" in claims
    for words in VERDICT_FACTS:
        assert words in claims, words
    assert "the full suite runs once on the frozen join head, not on this branch" in claims
    assert "the verifier has not yet" not in entry and "has not been run on the exact commit" not in entry
    assert "have not" not in claims, "an old sentence says the review has not run"


def test_a_verifier_verdict_was_claimed_that_the_text_does_not_hold():
    """The pin must still fail when a text claims a verdict that is not there: the word VERIFIED needs every fact (the date and hour, who read
    it, the differential, the mutants, the golden files, the hashes). Planted texts: the bare word, the word with half the facts, and the facts
    with the word dropped from a changed verdict."""
    assert _verdict_is_backed(_claims()) and "VERIFIED" in _claims()
    assert _verdict_is_backed("The verifier has not run yet.")
    assert not _verdict_is_backed("The independent verifier's verdict was VERIFIED.")
    assert not _verdict_is_backed("The independent verifier's verdict was VERIFIED WITH NOTES (Wed 25 Nov 2026, about 03:10 ET, as the coordinator "
                                  "read it): 35 mutants killed.")
    assert not _verdict_is_backed(_claims().replace("157,248 cells", "9 cells"))
    assert not _verdict_is_backed(_claims().replace("VERIFIED WITH NOTES", "VERIFIED").replace("as the coordinator read it", "as I read it"))


def test_the_entry_contradicted_itself_about_the_defaults_key_set():
    """What changes (5) said "a test pins the DEFAULTS key set" while Order and timing said the test does not pin the whole key set: the fix
    round removed that pin (a key added by another build must not turn it red). One account only."""
    entry = _entry()
    assert "a test pins the `DEFAULTS` key set" not in entry
    assert "does not pin the whole `DEFAULTS` key set" in entry
    assert "a test pins the registered hash of every seed under the sealed freeze fixture and that the predicate reads no other key" in entry


def test_the_entry_said_r21_binds_on_the_float():
    """Verifier note 4: R21 compares the open ``long_term`` cost with the fixed ``long_term_capital_dollars`` ($2,000), not with the float. R14
    and R15 are judged against the float. The entry and the label say so."""
    entry = _entry()
    assert "R14, R15 and R21 bind on" not in entry and "R21 bind" not in entry
    for words in ("R14 and R15 are judged against the float", "R21 against the fixed `long_term_capital_dollars`", "not comparable"):
        assert words in entry, words


def test_the_entry_hid_that_the_hash_table_goes_red_at_the_pin_step():
    """The 25 static hashes of ``test_a_replay_r7_change_moved_a_registered_rules_hash_or_the_freeze`` are taken under the sealed freeze fixture
    of 22 Nov. The planned pin step rewrites that fixture, and the test then goes red by design; the entry says to retire or re-pin it there."""
    entry = _entry()
    for words in ("test_a_replay_r7_change_moved_a_registered_rules_hash_or_the_freeze", "the 25 static hashes",
                  "will go red when the planned pin step rewrites", "tests/fixtures/od_arms_freeze_2026_11_22.json",
                  "retire or re-pin that table at the pin step"):
        assert words in entry, words


def test_the_entry_hid_that_it_reverses_a_documented_choice():
    entry = _entry()
    for words in ("reverses", "18 Nov", "PAPER-LOSS-HALTS-OFF", "bot-loaded", "restart"):
        assert words in entry, words


# ---------------------------------------------------------------------------------------------- the rollback order
TEST_PATH = "tests/test_replay_r7_claude_md_entry.py"
PATHS = ("src/tbot/shadow_learning/rules/research/replay.py", "src/tbot/shadow_learning/rules/interpret.py",
         "src/tbot/learning/paper_loss_halts_boot.py", "src/tbot/config.py", "src/tbot/risk/rules.py", "tests/test_paper_loss_halts_off.py",
         "docs/research/long-term-arms-preregistration-2026-11-24.md")


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | {"GIT_CEILING_DIRECTORIES": "/private/tmp"}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def _no_git() -> bool:
    return not (ROOT / ".git").exists() or shutil.which("git") is None


def _order_shas() -> list[str]:
    found = re.search(r"`git revert --no-commit ((?:[0-9a-f]{8} ?)+)`", _entry())
    assert found, "the entry states no `git revert --no-commit ...` order"
    shas = found.group(1).split()
    assert len(shas) >= 6, shas
    return shas


def _head_of_this_test(repo) -> str:
    """The pinned commit that last edited THIS test before the 5 Dec 2026 removal: the head for the scratch clone, never HEAD. At a join head other items have edited the files the
    order names (``config.py``), so applying the order at HEAD can never give the base text there (the join's trial merges showed it red)."""
    out = _git(repo, "log", "-1", "--no-merges", "--format=%H", ORDER_AT, "--", TEST_PATH)
    sha = out.stdout.strip()
    assert sha.startswith(ORDER_AT), f"{ORDER_AT} is not a commit that edited {TEST_PATH} (git log found {sha[:8]!r})"
    return sha


def _apply_order(work, repo, head, shas) -> tuple[list[str], bool]:
    """Apply ``shas`` in a ``git clone --shared`` scratch clone of ``repo`` checked out at ``head``. Returns the paths of ``PATHS`` that differ
    from ``BASE`` afterwards, and whether the new test file is gone. Every sha (and ``BASE``) must be in the history of ``head``: with a ``.git``
    a squash, a rebase or a wrong sha FAILS here (it never skips)."""
    work.mkdir(parents=True, exist_ok=True)
    for sha in (BASE, *shas):
        have = _git(repo, "merge-base", "--is-ancestor", sha, head)
        assert have.returncode == 0, (
            f"{sha} is not in the history of {head[:8]}, and there is a .git: a squash, a rebase or a wrong sha in the stated order")
    clone = work / "clone"
    made = _git(work, "clone", "--shared", "--no-checkout", "-q", str(repo), str(clone))
    assert made.returncode == 0, f"git clone --shared failed: {made.stderr.strip()[:200]}"
    checked = _git(clone, "checkout", "--detach", "-q", head)
    assert checked.returncode == 0, f"could not check out {head[:8]} in the clone: {checked.stderr.strip()[:200]}"
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    differing = [path for path in PATHS if _git(clone, "diff", "--quiet", BASE, "--", path).returncode != 0]
    return differing, not (clone / TEST_FILES[0]).exists()


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The order is applied in a ``git clone --shared`` scratch clone checked out at the commit that last edited this test (not at HEAD), with
    ``GIT_CEILING_DIRECTORIES`` set: it applies with no conflict, the seven files it names are the text of the base (``20529576``) afterwards,
    and the new test file of the fix is gone. A sha of the order that is not in the history FAILS when there is a ``.git``."""
    shas = _order_shas()
    if _no_git():
        pytest.skip("no git here at all (an export, or no git binary): the order cannot be applied")
    differing, gone = _apply_order(tmp_path, ROOT, _head_of_this_test(ROOT), shas)
    assert differing == [], f"not the text of {BASE} after the revert order: {differing}"
    assert gone, "the new test file is still there after the revert order"


def _plant(tmp_path, shas):
    """A scratch repo at the commit that last edited this test, plus a fake LATER commit that edits ``config.py`` (a later item at a join)."""
    real = _head_of_this_test(ROOT)
    repo = tmp_path / "join"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(repo))
    assert made.returncode == 0, made.stderr
    assert _git(repo, "checkout", "--detach", "-q", real).returncode == 0
    config = repo / "src" / "tbot" / "config.py"
    config.write_text(config.read_text() + "\n# a later item's edit, planted by the test\n")
    committed = _git(repo, "-c", "user.name=planted", "-c", "user.email=planted@example.invalid", "commit", "-q", "-a", "-m",
                     "planted: a later item edits config.py")
    assert committed.returncode == 0, committed.stderr
    return real, repo, _git(repo, "rev-parse", "HEAD").stdout.strip()


def test_the_order_was_applied_at_head_and_a_later_item_turned_it_red(tmp_path):
    """The join-blocking defect: the order was applied at HEAD, and at a join head other items have edited the files it names. A planted later
    commit that edits ``config.py`` proves the test does not look at HEAD: at that HEAD the order leaves ``config.py`` different from the base
    (the control, what went red at every join head), while at the commit that last edited this test the order gives the base text."""
    if _no_git():
        pytest.skip("no git here at all")
    shas = _order_shas()
    real, repo, planted = _plant(tmp_path, shas)
    assert planted != real
    at_head, _ = _apply_order(tmp_path / "at-head", repo, planted, shas)
    assert at_head == ["src/tbot/config.py"], f"the control: the planted later commit should make config.py differ at HEAD, not {at_head}"
    assert _head_of_this_test(repo) == real, "the commit that last edited this test is not the planted HEAD"
    differing, gone = _apply_order(tmp_path / "at-last-edit", repo, _head_of_this_test(repo), shas)
    assert differing == [] and gone, differing


def test_a_sha_of_the_order_that_is_not_in_the_history_was_skipped(tmp_path):
    """S2, kept with the new head: a sha that is not a commit, or that is a commit but is not in the history of the head (planted later), FAILS
    when there is a ``.git`` (it used to skip). Only a missing ``.git`` skips."""
    if _no_git():
        pytest.skip("no git here at all")
    shas = _order_shas()
    real, repo, planted = _plant(tmp_path, shas)
    with pytest.raises(AssertionError, match="is not in the history"):
        _apply_order(tmp_path / "wrong", repo, real, ["deadbeef", *shas[1:]])
    with pytest.raises(AssertionError, match="is not in the history"):
        _apply_order(tmp_path / "later", repo, real, [planted[:8], *shas])
    source = pathlib.Path(__file__).read_text()
    assert "pytest.skip(f\"{sha} is not a commit" not in source
