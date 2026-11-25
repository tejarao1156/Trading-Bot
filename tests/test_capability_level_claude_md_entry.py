"""The CAPABILITY-LEVEL-SRC entry of CLAUDE.md (25 Nov 2026), held to the code and to the repository.

The entry says what F1 and F3 change, what F2 is NOT, and which commits take them out. Each claim that can
go stale is checked here, so the entry fails the build instead of lying quietly. They read text, so each says
what it protects. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import os
import pathlib
import re
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
LEAD = "- **A news feed that nobody could read held the capability level at L3 for 46 days"
START = CLAUDE.index(LEAD)
ENTRY = " ".join(CLAUDE[START:CLAUDE.index("\n## 7. Interface", START)].split())
COMMITS = ("34e3f403", "0bddb8bd")


def _src(rel: str) -> str:
    return (ROOT / rel).read_text()


def test_the_entry_was_written_in_the_wrong_section():
    """The brief puts it in section 6 (the ladder), after the learning archive and before the interface."""
    assert CLAUDE.index("## 6. Failure and resilience") < START < CLAUDE.index("## 7. Interface")
    assert CLAUDE.index("- **Learning archive: a locked, versioned copy") < START


def test_the_entry_said_f2_was_not_built_after_f2_was_built():
    """F2 needs his word. The entry says it is not built; if its key or its field appears in the code, the
    entry's "Not built" paragraph is stale and must be rewritten with the new facts."""
    assert "**F2 of the same research brief is NOT built**" in ENTRY
    assert "F2 of the brief is not built" in ENTRY
    for rel in ("src/tbot/config.py", "src/tbot/ops/health.py", "src/tbot/app.py",
                "src/tbot/storage/config_table.py", "src/tbot/web/api.py"):
        text = _src(rel)
        for name in ("capability_ignores_idle_news_feeds", "counts_toward_level", "not_counted_because"):
            assert name not in text, f"{rel} names {name}: F2 was built, so the entry is stale"


def test_the_entry_named_a_test_that_does_not_exist():
    """Every test name in the entry's last sentence is a real test function of this change."""
    tail = ENTRY[ENTRY.index("Tests named after the mistake:"):]
    names = re.findall(r"`(test_[a-z0-9_]+)`", tail)
    assert len(names) == 13, names
    bodies = " ".join((ROOT / "tests" / n).read_text() for n in (
        "test_a_dead_news_feed_capped_every_strategy_at_l3_for_seven_weeks.py",
        "test_a_signal_reading_never_said_the_level_it_was_made_at.py"))
    for name in names:
        assert f"def {name}(" in bodies, f"{name} is not a test of this change"
    files = ENTRY[ENTRY.rindex("Files:"):]
    listed = re.findall(r"`((?:tests|src)/[A-Za-z0-9_/]+\.py)`", files)
    assert len(listed) == 5, listed
    for rel in listed:
        assert (ROOT / rel).exists(), rel


def test_the_entry_named_a_commit_that_does_not_exist():
    """The rollback order names F3 and F1 by commit. A squash or a rebase makes these hashes vanish; then the
    order in the entry must be written again and tried again on a scratch clone. Skipped where there is no
    git history (an export of the tree)."""
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(ROOT.parent)}
    probe = subprocess.run(["git", "rev-parse", "--git-dir"], cwd=ROOT, env=env, capture_output=True, text=True)
    if probe.returncode != 0:
        pytest.skip("no git history here")
    for h in COMMITS:
        assert h in ENTRY, f"the entry no longer names {h}"
        found = subprocess.run(["git", "cat-file", "-e", f"{h}^{{commit}}"], cwd=ROOT, env=env,
                               capture_output=True, text=True)
        assert found.returncode == 0, f"the entry names {h} and this repository has no such commit"


def test_the_entry_said_the_operator_spoke_about_the_ladder():
    """No message of his names the capability level. The entry says so, and quotes nothing as his."""
    assert "**The operator's words.** None." in ENTRY
    words = ENTRY[ENTRY.index("**The operator's words.**"):ENTRY.index("**What was wrong.**")]
    assert "the coordinator's statement, not a message of his" in words


def test_the_entry_claimed_a_lock_to_paper_the_code_does_not_have():
    """The entry says plainly the change is not locked to paper in code, and that no key was added. Hold it to
    the code: no pin, no setting and no profile test names the spec or the recorder."""
    assert "**Not locked to paper in code, said plainly.**" in ENTRY
    assert "no `DEFAULTS` key was added" in ENTRY
    config = _src("src/tbot/config.py")
    assert "globe_newswire" not in config and "_level_label" not in config


def test_the_market_lane_sentence_was_left_overstating_what_l3_does():
    """The F16 entry said a dead record-only lane "would have shrunk real trades". L3 shrinks no order. The
    brief asked for a dated pointer, once, and the entry carries it."""
    assert "so a dead record-only lane would have shrunk real trades" in CLAUDE      # the old sentence stays
    pointer = CLAUDE[CLAUDE.index("*Amended 25 Nov 2026 (CAPABILITY-LEVEL-SRC;"):]
    pointer = " ".join(pointer[:pointer.index("\n- **Loop timing")].split())
    assert "overstates what L3 does" in pointer and "L3 shrinks no order today" in pointer
    assert "The text above stays as the record of 24 Nov." in pointer
    assert CLAUDE.index("*Amended 25 Nov 2026 (CAPABILITY-LEVEL-SRC;") < CLAUDE.index("- **Loop timing, 20 Nov 2026")
