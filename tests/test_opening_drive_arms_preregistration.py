"""``docs/research/opening-drive-arms-preregistration-2026-11-22.md`` against the code and the files it describes.

A pre-registration makes a later result readable only if nothing it fixed can move afterwards. The note fixes the two rule files by
sha256, the family size, the floors and the test; this file reads each of those back from the repository, so a file or a constant that
changes after the note makes the build fail. Every test is named after a mistake the note could make.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from tbot.research import od_arms
from tbot.shadow_learning.rules import stats
from tbot.shadow_learning.rules.adapters import JUDGING_TIER

ROOT = Path(__file__).resolve().parent.parent
NOTE = ROOT / "docs" / "research" / "opening-drive-arms-preregistration-2026-11-22.md"
FENCE = re.compile(r"```json\n(.*?)\n```", re.S)


def _text() -> str:
    return NOTE.read_text(encoding="utf-8")


def _flat() -> str:
    """The note with every run of white space (a line break inside a sentence) as one space."""
    return re.sub(r"\s+", " ", _text())


def _fixed() -> dict:
    blocks = [json.loads(m.group(1)) for m in FENCE.finditer(_text())]
    assert len(blocks) == 1, "the note holds one machine-readable block"
    return blocks[0]


def test_the_preregistration_was_changed_after_registration():
    """Each rule file the note fixes has the sha256 the note says. Change a file, or the note's number, and this fails."""
    files = _fixed()["files"]
    assert sorted(files) == ["rules/seed/opening_drive@adx20.json", "rules/seed/opening_drive@base.json"]
    for relative, digest in files.items():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), relative
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == digest, (
            f"{relative} changed after the pre-registration was written: a changed file is a new pre-registration "
            "with a new trial")


def test_the_fixed_numbers_of_the_note_were_not_the_readers():
    fixed = _fixed()
    assert fixed["control"] == od_arms.CONTROL_ID
    assert tuple(fixed["arms"]) == od_arms.ARM_IDS
    assert fixed["family_k"] == od_arms.FAMILY_K == len(fixed["arms"]) == 2
    assert fixed["tier"] == JUDGING_TIER == "webull_chain"
    assert fixed["min_paired_sessions"] == od_arms.MIN_PAIRED_SESSIONS == 30
    assert fixed["min_arm_lots"] == od_arms.MIN_ARM_LOTS == 30
    assert fixed["holm_alpha"] == od_arms.HOLM_ALPHA == 0.05
    assert fixed["resamples"] == od_arms.RESAMPLES == stats.S6_RESAMPLES
    assert fixed["seed_prefix"] == od_arms.SEED_PREFIX and fixed["seed_bytes"] == 4
    assert fixed["kill_paired_sessions"] == od_arms.KILL_PAIRED_SESSIONS == 60
    assert fixed["inactive_lots"] == od_arms.INACTIVE_LOTS == 15


def test_the_family_the_note_counted_was_not_the_family_it_listed():
    """Every family size the prose says is the family's: one wrong ``K =`` beside the right one is a family of two sizes."""
    text = _flat()
    stated = [int(n) for n in re.findall(r"\*\*K = (\d+)\*\*", text)]
    assert stated and set(stated) == {od_arms.FAMILY_K}, stated
    assert "A third arm is a **new pre-registration with a new trial**" in text
    assert "puts-only" in text and "has not decided it" in text, "the puts-only arm is not in the family"


def test_the_seed_of_the_bootstrap_said_eight_bytes_in_the_note():
    text = _flat()
    assert "first **4** bytes" in text and "first 8 bytes" not in text.replace("The brief said 8 bytes", "")
    assert "2**32" in text


def test_the_pass_rule_of_the_note_was_not_the_readers():
    """The five parts of the note, in its order, are the five tests of the reader, and the kill rules are named."""
    text = _text()
    section = text[text.index("## 5a. The pass rule (all five)"):text.index("## 5b. The kill rules")]
    parts = re.findall(r"^\d\. (.+)$", section, re.M)
    assert len(parts) == 5
    tests = list(od_arms._pass_tests(od_arms.ArmResult("a", "c", "t", registered=True)))
    assert len(tests) == 5
    assert "At least 30 paired judged sessions and at least 30 closed lots" in parts[0]
    assert "Holm-adjusted p is at most 0.05" in parts[1]
    assert "own mean net per judged session is above 0" in parts[2]
    assert "paired_s" in parts[3] and "paired_r" in parts[3]
    assert "Leave-one-session-out" in parts[4]
    kills = text[text.index("## 5b. The kill rules"):text.index("## 6. What stays fixed")]
    for letter in "abcd":
        assert f"- ({letter})" in kills
    assert "Under 30 paired sessions every figure reads \"insufficient\"" in kills


def test_the_zero_net_rule_was_not_in_the_note():
    text = _flat()
    assert "counts as 0.00 for that rule" in text and "Dropping that session would hide the arm's cost" in text
    assert "A session that is not judged for both is out for both" in text


def test_the_operators_words_were_misquoted():
    text = _flat()
    for words in (
        '13:04:53 ET: "do it in shqdow only do research on how we can enhace the rules make sure you make no mistakes. '
        'do you any on this?"',
        '13:07:08 ET: "make sure you look at previous chnages what you made for this opening drive, and depending on it make '
        'changes to this. you go it right i want to make it work good"',
        '13:29:44 ET: "that shoukld work"',
    ):
        assert words in text, words
    assert "He has **not** decided: running the nightly loop, registering any rule, or a puts-only arm" in text


def test_the_note_registered_something_or_claimed_an_edge():
    text = _flat()
    assert "This note **registers nothing**" in text and "No arm has run" in text
    assert "No edge." in text and "95% that no arm passes" in text
    assert "A pass is a hypothesis of kind S" in text and "SUPPORTED" not in text.replace("never SUPPORTED", "")


def test_the_note_cited_sources_a_reader_of_the_commit_cannot_open():
    text = _flat()
    assert "git-ignored and local" in text and "cannot open them" in text
    assert len(re.findall(r"`[0-9a-f]{64}`", text)) == 2          # the two sources; the rule files and the inverse hash are in the block
    sources = re.findall(r"\| `docs/audit/research/[a-z0-9-]+\.md` \([a-z ]+\) \| `([0-9a-f]{64})` \|", text)
    assert len(sources) == 2 and len(set(sources)) == 2


def test_the_adx_exception_was_not_said_to_be_a_new_data_tier():
    text = _flat()
    assert "an **exception**" in text and "not a new tier" in text
    assert "15 and 25 are **not tested**" in text and "From 09:31 to 09:35 the gate reads the previous session's last value" in text
