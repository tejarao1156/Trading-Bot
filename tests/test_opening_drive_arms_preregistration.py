"""``docs/research/opening-drive-arms-preregistration-2026-11-22.md`` against the code and the files it describes.

A pre-registration makes a later result readable only if nothing it fixed can move afterwards. The note fixes the rule files by
sha256 and by a SEAL (the commit that made them final), the identity the reader expects (version, registered rule hash, blocks
hash), the two looks and their level, the family size and the floors; this file reads each of those back from the repository, so a
file or a number that changes after the note makes the build fail. Every test is named after a mistake the note could make.
"""
from __future__ import annotations

import hashlib
import json
import re
import subprocess
from pathlib import Path

import pytest

from tbot.research import od_arms
from tbot.shadow_learning.rules import intake, stats
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules.adapters import JUDGING_TIER
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tests._rule_loop_support import real_dead_families

ROOT = Path(__file__).resolve().parent.parent
NOTE = ROOT / "docs" / "research" / "opening-drive-arms-preregistration-2026-11-22.md"
FENCE = re.compile(r"```json\n(.*?)\n```", re.S)
FIXTURE = ROOT / "tests" / "fixtures" / "od_arms_freeze_2026_11_22.json"

SEAL_COMMIT = "SEAL-NOT-SET"
"""The commit that made the note and the rule files final. A file named under ``sealed`` in the note must equal its version in
this commit. Moving the seal is a visible edit of this line, in a commit of its own."""


def _text() -> str:
    return NOTE.read_text(encoding="utf-8")


def _flat() -> str:
    """The note with every run of white space (a line break inside a sentence) as one space."""
    return re.sub(r"\s+", " ", _text())


def _fixed() -> dict:
    blocks = [json.loads(m.group(1)) for m in FENCE.finditer(_text())]
    assert len(blocks) == 1, "the note holds one machine-readable block"
    return blocks[0]


# ----------------------------------------------------------------------------- the files and the seal
def test_the_preregistration_was_changed_after_registration():
    """Each file the note seals has the sha256 the note says. Change a file, or the note's number, and this fails."""
    sealed = _fixed()["sealed"]
    assert sorted(sealed) == ["rules/seed/opening_drive@adx20.json", "rules/seed/opening_drive@base.json",
                              "rules/versions/opening_drive@inverse.json", "tests/fixtures/od_arms_freeze_2026_11_22.json"]
    for relative, digest in sealed.items():
        assert re.fullmatch(r"[0-9a-f]{64}", digest), relative
        assert hashlib.sha256((ROOT / relative).read_bytes()).hexdigest() == digest, (
            f"{relative} changed after the pre-registration was written: a changed file is a new pre-registration "
            "with a new trial")


def _git(*args: str, cwd: Path = ROOT) -> bytes | None:
    try:
        run = subprocess.run(["git", *args], capture_output=True, cwd=str(cwd), timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return run.stdout if run.returncode == 0 else None


def sealed_differences(seal: str, files: list[str], root: Path) -> list[str]:
    """The files whose bytes at ``root`` differ from their bytes in the commit ``seal`` (a file missing from either side differs)."""
    out = []
    for relative in files:
        sealed = _git("show", f"{seal}:{relative}", cwd=root)
        path = root / relative
        if sealed is None or not path.is_file() or path.read_bytes() != sealed:
            out.append(relative)
    return out


def test_a_sealed_file_changed_after_the_seal():
    """S5 of the review: the sha256 in the note is a text pin, and a commit that edits a file, the note and the reader's constants
    together passes every text pin. The seal is a commit: the sealed files must equal their version in it."""
    if _git("rev-parse", "--git-dir") is None:
        pytest.skip("no git history here (an export): the seal cannot be read")
    if SEAL_COMMIT == "SEAL-NOT-SET":
        pytest.skip("the seal is set in the next commit")
    kind = _git("cat-file", "-t", SEAL_COMMIT)
    assert kind is not None and kind.strip() == b"commit", (
        f"the seal commit {SEAL_COMMIT} is not in this history (a rebase or a squash?): the seal must be set again, in a commit "
        "of its own")
    files = [*sorted(_fixed()["sealed"]), "docs/research/opening-drive-arms-preregistration-2026-11-22.md"]
    assert sealed_differences(SEAL_COMMIT, files, ROOT) == []


def test_a_coordinated_edit_of_a_file_and_the_note_passed_the_seal(tmp_path):
    """The check itself, on a scratch repository: a file, the note and a constant edited together in ONE commit after the seal
    are found; only a second commit that moves the seal makes them agree."""
    repo = tmp_path / "repo"
    repo.mkdir()

    def git(*args):
        run = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], cwd=str(repo),
                             capture_output=True, text=True, check=True, timeout=60)
        return run.stdout.strip()

    git("init", "-q")
    (repo / "rule.json").write_text('{"value": 20}\n')
    (repo / "note.md").write_text("pinned value 20\n")
    git("add", ".")
    git("commit", "-q", "-m", "the rule and its note")
    seal = git("rev-parse", "HEAD")
    assert sealed_differences(seal, ["rule.json", "note.md"], repo) == []
    (repo / "rule.json").write_text('{"value": 25}\n')                  # a coordinated edit: the rule, the note, the pin
    (repo / "note.md").write_text("pinned value 25\n")
    git("commit", "-q", "-am", "edit the rule, the note and the constant together")
    assert sealed_differences(seal, ["rule.json", "note.md"], repo) == ["rule.json", "note.md"]
    new_seal = git("rev-parse", "HEAD")                                 # only a visible second commit moves the seal
    assert sealed_differences(new_seal, ["rule.json", "note.md"], repo) == []
    assert new_seal != seal
    (repo / "rule.json").unlink()
    assert sealed_differences(new_seal, ["rule.json"], repo) == ["rule.json"], "a missing file differs"


# ------------------------------------------------------------------------------- the registered pins
def _freeze() -> FrozenConfig:
    return FrozenConfig.from_record(json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_the_pinned_registered_hash_was_not_the_one_the_tool_computes():
    """S5: the registered rule hash the reader expects is computed from the exact files that will be registered, under the freeze of
    22 Nov (the fixture). A file edited without the pin gives another hash."""
    registered = _fixed()["registered"]
    assert set(registered) == {od_arms.CONTROL_ID, *od_arms.ARM_IDS}
    freeze, dead = _freeze(), real_dead_families()
    for rule_id, relative in od_arms.RULE_FILES.items():
        rule = sc.validate_rule(intake.read_rule_file(ROOT / relative), frozen=freeze, dead_families=dead)
        assert isinstance(rule, sc.Rule), (rule_id, getattr(rule, "reason", ""))
        pin = registered[rule_id]
        assert rule.rule_hash == pin["rule_hash"], rule_id
        assert od_arms.blocks_sha256(rule.data) == pin["blocks_sha256"], rule_id
        assert rule.version == pin["version"], rule_id


def test_the_pins_of_the_note_were_not_the_readers():
    registered = _fixed()["registered"]
    assert set(od_arms.PREREGISTERED) == set(registered)
    for rule_id, pin in registered.items():
        want = od_arms.PREREGISTERED[rule_id]
        assert (want.version, want.rule_hash, want.blocks_sha256) == (pin["version"], pin["rule_hash"], pin["blocks_sha256"]), rule_id
    assert od_arms.PREREGISTERED["opening_drive@inverse"].version == 2, "the fade arm is the NEW version"
    fade = json.loads((ROOT / od_arms.RULE_FILES["opening_drive@inverse"]).read_text())
    assert fade["parent"] == _fixed()["fade_version_1_registered_rule_hash"] and fade["version"] == 2


def test_the_fixed_numbers_of_the_note_were_not_the_readers():
    fixed = _fixed()
    assert fixed["control"] == od_arms.CONTROL_ID
    assert tuple(fixed["arms"]) == od_arms.ARM_IDS
    assert fixed["family_k"] == od_arms.FAMILY_K == len(fixed["arms"]) == 2
    assert fixed["tier"] == JUDGING_TIER == "webull_chain"
    assert tuple(fixed["looks"]) == od_arms.LOOK_SESSIONS == (30, 60)
    assert fixed["look_alpha"] == od_arms.LOOK_ALPHA == 0.025
    assert fixed["min_arm_lots"] == od_arms.MIN_ARM_LOTS == 30
    assert fixed["resamples"] == od_arms.RESAMPLES == stats.S6_RESAMPLES
    assert fixed["seed_prefix"] == od_arms.SEED_PREFIX and fixed["seed_bytes"] == 4
    assert fixed["inactive_lots"] == od_arms.INACTIVE_LOTS == 15


# ---------------------------------------------------------------------------------- the words of the note
def test_the_family_the_note_counted_was_not_the_family_it_listed():
    """Every family size the prose says is the family's: one wrong ``K =`` beside the right one is a family of two sizes."""
    text = _flat()
    stated = [int(n) for n in re.findall(r"\*\*K = (\d+)\*\*", text)]
    assert stated and set(stated) == {od_arms.FAMILY_K}, stated
    assert "A third arm is a **new pre-registration with a new trial**" in text
    assert "puts-only" in text and "has not decided it" in text, "the puts-only arm is not in the family"
    assert "K would be 1" in text, "the fall-back for a tool that refuses a new version is said"


def test_the_seed_of_the_bootstrap_said_eight_bytes_in_the_note():
    text = _flat()
    assert "first **4** bytes" in text and "first 8 bytes" not in text.replace("The brief said 8 bytes", "")
    assert "2**32" in text and "plus the look (30 or 60)" in text and "There is no other seed" in text


def test_the_note_read_the_rule_every_night():
    """S1 of the review: the first design read the pass rule on every night from the 30th session on. The note says exactly two
    looks, the level at each, what the reader prints between them, what (c) is judged on, and the simulated error."""
    text = _flat()
    assert "exactly two looks, the 30th and the 60th paired judged session" in text
    assert "The level is 0.025 at each look" in text and "Holm over the K arms at that look" in text
    assert "between looks: not judged" in text and "After the 60th session the later sessions are not read for a verdict" in text
    assert "(c) **Judged at the looks only, from the state at that look.**" in text
    assert "An arm that passed at look 1 is not stopped for \"no pass\"" in text
    assert "about 0.043 for the two looks together" in text and "about 0.14" in text and "about 0.07 (one arm)" in text


def test_the_pass_rule_of_the_note_was_not_the_readers():
    """The five parts of the note, in its order, are the five tests of the reader, and the kill rules are named."""
    text = _text()
    section = text[text.index("A pass at a look needs all five:"):text.index("## 5b. The kill rules")]
    parts = re.findall(r"^\d\. (.+)$", section, re.M)
    assert len(parts) == 5
    tests = list(od_arms._pass_tests(od_arms.LookResult(look=30, paired=30)))
    assert len(tests) == 5
    assert "At least 30 paired judged sessions and at least 30 closed lots" in parts[0]
    assert "Holm-adjusted p is at most 0.025 at this look" in parts[1] and "0.025 at this look" in tests[1]
    assert "own mean net per judged session is above 0" in parts[2]
    assert "paired_s" in parts[3] and "paired_r" in parts[3]
    assert "Leave-one-session-out" in parts[4]
    kills = text[text.index("## 5b. The kill rules"):text.index("## 6. What stays fixed")]
    for letter in "abcd":
        assert f"- ({letter})" in kills


def test_the_zero_net_rule_was_not_in_the_note():
    text = _flat()
    assert "counts as 0.00 for that rule" in text and "Dropping that session would hide the arm's cost" in text
    assert "A session that is not judged for both is out for both" in text
    assert "carried net of the loop's D5 rule" in text and "`modelled_net` and `stale_marks` are not read" in text


def test_the_note_gave_the_wrong_freeze_story():
    """S2: one freeze for the three rules, the fade arm a NEW version, the reader refusing the old one, the pins checked before
    registering."""
    text = _flat()
    assert "version 2 of the fade arm are registered together, in one sitting, under one freeze" in text
    assert "refuses version 1" in text and "Before registering, check the pins" in text
    assert "was tried on a scratch COPY of the live registry on 22 Nov" in text
    assert "Registered on Monday evening, the first paired session is **Tue 24 Nov 2026**" in text
    assert "**Thu 7 Jan 2027**" in text and "**Mon 22 Feb 2027**" in text


def test_the_note_hid_that_the_first_fire_reads_yesterday():
    text = _flat()
    assert "From 09:31 to 09:35 the gate reads the previous session's last value" in text
    assert "only 6 are at or before 09:35 ET" in text and "a filter plus an entry delay" in text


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
    assert "A pass at look 1 or at look 2 is a pass. It is a hypothesis of kind S" in text
    assert "SUPPORTED" not in text.replace("never SUPPORTED", "")


def test_the_note_cited_sources_a_reader_of_the_commit_cannot_open():
    text = _flat()
    assert "git-ignored and local" in text and "cannot open them" in text
    assert len(re.findall(r"`[0-9a-f]{64}`", text)) == 2          # the two sources; the rest are in the block
    sources = re.findall(r"\| `docs/audit/research/[a-z0-9-]+\.md` \([a-z ]+\) \| `([0-9a-f]{64})` \|", text)
    assert len(sources) == 2 and len(set(sources)) == 2


def test_the_adx_exception_was_not_said_to_be_a_new_data_tier():
    text = _flat()
    assert "an **exception**" in text and "not a new tier" in text
    assert "15 and 25 are **not tested**" in text
