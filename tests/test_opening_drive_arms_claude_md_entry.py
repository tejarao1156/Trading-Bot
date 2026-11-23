"""The CLAUDE.md entry of the opening-drive shadow arms (DRIVE-ARMS, 22 Nov 2026), held to this file's own convention.

CLAUDE.md says every dated override entry carries the operator's words, the readings, the pin or the reason there is none, the
rollback, the deployment order and a "not claimed" line, and that a quotation of his must be his words and not a paraphrase. These
tests read the entry back. Each is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
LEAD = "- **Opening-drive shadow arms: the drive's own ADX as a rule feature"


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry() -> str:
    begin = CLAUDE.index(LEAD)
    nxt = CLAUDE.find("\n- **", begin + 1)
    return _flat(CLAUDE[begin:nxt])


def test_the_entry_was_not_in_section_5_after_the_learning_loop_entries():
    section_5 = CLAUDE.index("## 5. Learning integrity")
    section_6 = CLAUDE.index("## 6. Failure and resilience")
    assert section_5 < CLAUDE.index(LEAD) < section_6
    assert CLAUDE.index("- **Learning-loop decisions D4 and D5") < CLAUDE.index(LEAD)
    assert CLAUDE.count(LEAD) == 1


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    text = _entry()
    for words in (
        '13:04:53 ET: "do it in shqdow only do research on how we can enhace the rules make sure you make no mistakes. '
        'do you any on this?"',
        '13:07:08 ET: "make sure you look at previous chnages what you made for this opening drive, and depending on it make '
        'changes to this. you go it right i want to make it work good"',
        '13:29:44 ET: "that shoukld work"',
    ):
        assert words in text, words
    assert "not re-checked against the session transcript by this build" in text


def test_the_entry_left_out_his_words_the_readings_or_what_he_has_not_decided():
    text = _entry()
    for needle in ("Readings, said plainly", "It is a reading", "He has **not** decided",
                   "running the nightly loop, registering any rule, or a puts-only arm",
                   "registers nothing", "no puts-only arm"):
        assert needle in text, needle


def test_the_entry_left_out_a_part_the_file_demands():
    text = _entry()
    for needle in ("Shadow only", "Not locked to paper in code, said plainly", "Not claimed", "Rollback", "Files:",
                   "Tests named after the mistake", "Nothing to clear at deployment", "RULE_LOOP_PINNED",
                   "His words are still needed for"):
        assert needle in text, needle


def test_the_entry_promised_profit_or_an_edge():
    text = _entry()
    assert "Any edge." in text and "A pass, if it ever comes, is a hypothesis of kind S" in text
    assert "4%" in text and "about 95% that no arm passes" in text
    assert not re.search(r"\b(will|should) (make|earn|profit)", text)


def test_the_entry_named_the_wrong_evidence_for_the_feature():
    text = _entry()
    assert "451 of 451 rows, maximum difference 0.0" in text
    assert "from 09:31 to 09:35 the feature is the previous session's last ADX value" in text
    assert "It is NOT `adx5`" in text and "unknown until 09:36" in text
    assert "the first 8 bytes of a hash" in text and "the reader takes 4" in text


def test_the_entry_dropped_a_candidate_without_saying_which_change_it_repeats():
    text = _entry()
    for needle in ("a larger move threshold", "a later start", "the chart-gate veto", "fewer fires",
                   "0.30% was the live value 14 Sep to 13 Oct", "FRIDAY-MODE", "13 Oct 2026 bundle changed eight things"):
        assert needle in text, needle


def _named_paths(text: str) -> set[str]:
    return {p for p in re.findall(r"`((?:src|tests|scripts|rules|docs)/[A-Za-z0-9_@./-]+)`", text)}


def test_the_entry_named_a_file_that_does_not_exist():
    paths = _named_paths(_entry())
    assert len(paths) >= 18, paths
    missing = sorted(p for p in paths if not (ROOT / p).exists())
    assert missing == [], missing


def test_the_entry_named_a_test_that_does_not_exist():
    text = _entry()
    names = set(re.findall(r"`(test_[a-z0-9_]+)`", text))
    assert len(names) >= 14
    haystack = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "tests").glob("test_*.py"))
    missing = sorted(n for n in names if f"def {n}(" not in haystack)
    assert missing == [], missing


def _git(*args: str) -> str | None:
    try:
        run = subprocess.run(["git", *args], capture_output=True, text=True, cwd=str(ROOT), timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout if run.returncode == 0 else None


def test_the_rollback_named_a_commit_that_is_not_in_the_history():
    text = _entry()
    assert "@@COMMITS@@" not in text, "the commit list was never filled in"
    section = text[text.index("**Rollback.**"):text.index("Files:")]
    hashes = re.findall(r"`([0-9a-f]{8})`", section)
    assert len(hashes) >= 4, section
    if _git("rev-parse", "--git-dir") is None:
        return                                                   # an export without history: nothing to check
    for sha in hashes:
        assert _git("cat-file", "-t", sha) is not None, f"{sha} is not a commit of this repository"


def test_the_entry_left_out_what_the_fix_round_changed():
    """The review of 22 Nov found five things to fix and one blocking. The entry says what each fix is and what is still not
    claimed."""
    text = _entry()
    for needle in ("Fix round 1 (22 Nov 2026", "B1 (blocking)", "scripts/validate_requirements.py --dead` exits 0",
                   "exactly two looks, the 30th and the 60th paired judged session", "0.025 at each look",
                   "between looks: not judged", "NEW version 2 of the fade arm", "one freeze", "UNCHECKED FREEZE",
                   "`od_arms.PREREGISTERED`", "meta.schema_version", "the four surviving mutants", "a SEAL (a commit",
                   "Tue 24 Nov", "Thu 7 Jan 2027", "Mon 22 Feb 2027", "**Not claimed:** that the pinned hashes will equal"):
        assert needle in text, needle
