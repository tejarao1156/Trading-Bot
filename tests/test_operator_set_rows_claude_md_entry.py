"""The CLAUDE.md entry of OPERATOR-SET-ROWS (24 Nov 2026), and its dated pointer, held to the code.

The entry says what the operator said, what was read into it, what was wrong (with the numbers), what changes and what does not,
that the list is not locked to paper in code, what is not claimed, the way back and the files. These tests read text, so each says
what it protects. Each test is named after the mistake it prevents.

* His words are compared with the session transcript when it is on this machine (the repository's pattern,
  ``tests/test_night_21_nov_claude_md_entries.py``); otherwise that test is skipped.
* The rollback order is applied in a throwaway shared clone at the head of the code commits (``CODE_HEAD``); skipped when git cannot do it.
"""
from __future__ import annotations

import mmap
import os
import pathlib
import re
import subprocess

import pytest

import tbot.config as cfg
from tests._model_layer_removed import removed_path

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
BASE = "20529576"
"""The live ``base_tsla`` this build started from (wave 5 live). The seven commits of the order revert to exactly this tree."""
CODE_HEAD = "9d1e232c"
"""The newest commit of the order: the head the entry's revert order was written for and tried on. The commit of fix round 1's text (and
this test) comes after it and is not in the order; the first text of the entry (``dab5eb03``) is in it."""
START = "- **The operator's own settings rows stand through a bare `config_sync --apply`"
END = "- **Account state is recomputed for every candidate, never once per tick.**"
POINTER = "*Amended 24 Nov 2026 (OPERATOR-SET-ROWS;"


def _flat(text: str) -> str:
    return " ".join(text.split())


ENTRY = _flat(CLAUDE[CLAUDE.index(START):CLAUDE.index(END)])
TEST_FILE = (ROOT / "tests" / "test_operator_set_rows.py").read_text()


def test_the_operators_words_were_paraphrased_inside_quote_marks():
    """His words are quoted exactly, each with its time: 03:04:26 ET the 15% stop and "I'm good with what all you suggested.", and
    22:17:29 ET the order of the night. The readings are said plainly, and the DEFAULTS taken for the brief's open questions are named
    as the coordinator's, not his."""
    assert "03:04:26 ET" in ENTRY and "\"Maybe let's have the stop loss of 15%, not 20%.\"" in ENTRY
    assert "\"I'm good with what all you suggested.\"" in ENTRY
    assert "22:17:29 ET" in ENTRY and "\"If not, can you do a deep research on this?\"" in ENTRY
    assert "Readings, said plainly" in ENTRY and "He named no list, no code and no row of this build" in ENTRY
    assert "DEFAULTS, not with words of his" in ENTRY


def test_a_quotation_of_his_in_the_entry_is_not_in_the_transcript():
    """Each quotation is in a message of his at the time given (the entry and the list share the 03:04:26 ET words)."""
    from tests.test_night_21_nov_claude_md_entries import _found_in_transcript, _transcript

    path = _transcript()
    if path is None:
        pytest.skip("the session transcript is not on this machine")
    wanted = {"2026-11-24 03:04:26": ("Maybe let's have the stop loss of 15%, not 20%.", "I'm good with what all you suggested."),
              "2026-11-24 22:17:29": ("If not, can you do a deep research on this?",)}
    with open(path, "rb") as handle, mmap.mmap(handle.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        for stamp, words in wanted.items():
            for text in words:
                assert _found_in_transcript(mm, text, stamp), f"{text!r} is not his message of {stamp} ET"


def test_the_entry_said_the_list_was_locked_to_paper_when_it_is_not():
    """The list is a module constant and is profile-blind. The entry says so, names the one guard that is built, and does not claim a pin."""
    assert "Not locked to paper in code, said plainly" in ENTRY
    assert "profile-blind on purpose" in ENTRY and "no setting, no `TBOT_*` variable and no pin" in ENTRY
    assert "test_the_operator_list_kept_a_prod_pinned_key_without_saying_so" in ENTRY
    source = pathlib.Path(cfg.__file__).read_text()
    assert "OPERATOR_SET_ROWS" in source
    for pinned in (cfg.PROD_PINNED, cfg.LONG_TERM_PINNED):
        assert "long_term_stop_fraction" not in pinned, "a prod pin now names the key: the entry's claim is stale"


def test_the_entry_named_a_number_or_a_value_the_code_does_not_have():
    """Each value the entry states is the one in the code. The entry's own text is the record of 24 Nov 2026 (the 15% and its
    03:05:51 ET write); since his answer of Thu 26 Nov 2026, 20:40:38 ET (LONG-TERM-STOP-10) the list holds 0.10, and a dated
    amendment at the end of the entry says so. The first form of this test asserted the code held 0.15: that was the mistake of
    keeping a number in a test that the operator can move (26 Nov 2026)."""
    assert cfg.OPERATOR_SET_ROWS["long_term_stop_fraction"][0] == 0.10
    assert cfg.DEFAULTS["long_term_stop_fraction"] == 0.20
    assert "`long_term_stop_fraction` 0.15" in ENTRY and "stays 0.20" in ENTRY
    assert "267 lines on 24 Nov 2026, from 06:02:58 to 15:28:59 ET" in ENTRY
    assert "188 rows" in ENTRY and "11 rows that differ from `DEFAULTS`" in ENTRY
    reason = cfg.OPERATOR_SET_ROWS["long_term_stop_fraction"][1]
    assert "20:40:38 ET" in reason and "Fri 27 Nov 2026" in reason
    assert "03:05:51 ET" in ENTRY and "Fri 27 Nov 2026" in ENTRY
    assert "*Amended 26 Nov 2026 (LONG-TERM-STOP-10" in ENTRY, "the dated amendment of the 10% row is missing from the entry"


def test_the_entry_hid_what_each_decision_of_friday_does():
    assert "What each decision of Fri 27 Nov 2026 does with the list" in ENTRY
    for words in ("Keep: one change that moves 0.15 into `DEFAULTS` and deletes the entry",
                  "Revert: `config_sync --set long_term_stop_fraction=0.2`",
                  "re-base the `long_term@base` control seed before the next registration",
                  "The entry never expires by date"):
        assert words in ENTRY, words


def test_the_entry_called_deleting_the_entry_a_rollback():
    """Deleting the entry on its own is not a rollback: the row is warned about again, a bare --apply deletes it, and the rule-loop
    tests that read ``trial_rows()`` fail. The entry says the clean rollback is the commit revert and what an on-purpose removal needs."""
    assert "The clean rollback is the commit revert" in ENTRY
    assert "Do not delete the entry from `OPERATOR_SET_ROWS` on its own" in ENTRY
    assert "`trial_rows()` in `tests/_rule_loop_support.py` reads the production list" in ENTRY
    assert "goes with the seed re-base" in ENTRY
    assert "Delete the entry from `OPERATOR_SET_ROWS` (the row is then warned about as before)" not in ENTRY


def test_the_entry_said_the_protection_ends_on_friday():
    """It does not: after the review date the row stays protected until he decides, and the 267 daily lines stop."""
    assert "The protection does not expire on Fri 27 Nov 2026, and nothing nags after it" in ENTRY
    assert "with only the once-per-boot INFO line, until he decides" in ENTRY
    assert "drops from 267 a day to 0 for this key" in ENTRY
    assert "`rules/seed/NOTES.md`" in ENTRY


def test_the_entry_named_a_test_the_file_does_not_define():
    """Every test the entry lists is defined, and every test of the new file is listed."""
    named = set(re.findall(r"`(test_[a-z0-9_]+)`", ENTRY))
    defined = set(re.findall(r"^def (test_[a-z0-9_]+)\(", TEST_FILE, flags=re.MULTILINE))
    entry_test = set(re.findall(r"^def (test_[a-z0-9_]+)\(",
                                (ROOT / "tests" / "test_operator_set_rows_claude_md_entry.py").read_text(), flags=re.MULTILINE))
    assert len(defined) >= 18, defined
    assert not sorted(named - defined - entry_test), f"named and not defined: {sorted(named - defined - entry_test)}"
    assert not sorted(defined - named), f"defined and not named in the entry: {sorted(defined - named)}"


def test_the_entry_named_a_file_that_does_not_exist():
    for path in re.findall(r"`((?:src|tests|docs|scripts)/[A-Za-z0-9_./-]+\.(?:py|md))`", ENTRY):
        if path.startswith("docs/audit/") or path == "docs/PLAN-2026-11-24-NIGHT-BUILD.md" \
                or path == "docs/research/fixes-to-be-done-2026-11-24.md":
            continue                                  # git-ignored or not yet joined: local files of the night
        # D12 (25 Nov 2026): a file removed with the model layer (for example `tests/test_strategy_rulebooks.py`) is on the list.
        assert ((ROOT / path).is_file() or path == "tests/test_operator_set_rows_claude_md_entry.py"
                or removed_path(path)), path


def test_the_pointer_in_the_stop_entry_was_not_dated_or_was_missing():
    """LONG-TERM-STOP-15 says a bare `--apply` would delete the row. One dated pointer there says it holds for another value only; the
    entry sits after the entries of wave 5 and before the account-state rule."""
    assert CLAUDE.count(POINTER) == 1, CLAUDE.count(POINTER)
    at = CLAUDE.index
    stop = "*Amended 24 Nov 2026 (LONG-TERM-STOP-15, paper account only)"
    floor = "*Amended 24 Nov 2026 (wave 5, LONG-TERM-PROFIT-FLOOR"
    assert at(stop) < at(POINTER) < at(floor)
    pointer = _flat(CLAUDE[at(POINTER):at(floor)])
    assert "holds only for a row at another value" in pointer and "stays as the record" in pointer
    assert "config_sync --set long_term_stop_fraction=0.2" in pointer
    assert at("- **One give-back record and one trend record for each `long_term` lot") < at(START) < at(END)


def _clean_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


def _git(cwd, *args, timeout=300):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout, env=_clean_env())


def test_the_commits_named_in_the_entry_exist():
    """Every 8-hex-digit commit in the rollback sentence is in this repository's history (skipped in an export: no history)."""
    block = ENTRY[ENTRY.index("**Rollback.**"):ENTRY.index("**Deployment.**")]
    hashes = re.findall(r"`([0-9a-f]{8})`", block) + re.findall(r"`((?:[0-9a-f]{8} ?)+)`", block)
    shas = sorted({h for chunk in hashes for h in chunk.split()})
    assert len(shas) >= 3, block
    if _git(ROOT, "rev-parse", "--git-dir").returncode != 0:
        pytest.skip("no git history here (an export): the commits cannot be looked up")
    for sha in shas:
        if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            pytest.skip(f"{sha} is not a commit of this repository (a squash or a rebase moved it)")


def test_the_stated_revert_order_did_not_apply(tmp_path):
    """The seven commits revert, newest first (the first text of the entry among them), with no conflict, in a throwaway clone at ``CODE_HEAD``, and the tree is exactly the
    live base ``20529576`` afterwards. The order in the entry is the one tried."""
    found = re.search(r"newest first: .*? then `((?:[0-9a-f]{8} ?)+)` \(`dab5eb03` is the commit of the first text", ENTRY)
    assert found, "the entry states no order of seven commits"
    shas = found.group(1).split()
    assert shas == ["9d1e232c", "71bc1883", "dab5eb03", "b4e33a1c", "d6186896", "c601e854", "818f10a9"], shas
    if not (ROOT / ".git").exists():
        pytest.skip("not a git checkout (no .git)")
    for sha in (BASE, CODE_HEAD, *shas):
        if _git(ROOT, "cat-file", "-e", f"{sha}^{{commit}}").returncode != 0:
            pytest.skip(f"{sha} is not a commit in this repository")
    clone = tmp_path / "clone"
    made = _git(tmp_path, "clone", "--shared", "--no-checkout", "-q", str(ROOT), str(clone))
    if made.returncode != 0:
        pytest.skip(f"git clone --shared failed: {made.stderr.strip()[:120]}")
    if _git(clone, "checkout", "--detach", "-q", CODE_HEAD).returncode != 0:
        pytest.skip(f"could not check out {CODE_HEAD} in the clone")
    done = _git(clone, "revert", "--no-commit", *shas)
    assert done.returncode == 0, f"git revert --no-commit {' '.join(shas)} failed: {done.stdout[-200:]} {done.stderr[-200:]}"
    same = _git(clone, "diff", "--quiet", BASE, "--")
    assert same.returncode == 0, f"the tree after the revert order is not the tree of {BASE}"
