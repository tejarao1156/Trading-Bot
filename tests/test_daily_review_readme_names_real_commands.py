"""W3-REVIEW (21 Nov 2026): the README is the tracked pickup of the daily review ("store all rules in this git ... so that it picks
up when i say so", 19:42:31 ET). The skill file is git-ignored (`.claude/`) and cannot be tested; the README can.

Named after the mistakes: a command the README named that does not exist (a component built, tested and never called is not a
feature), and the false sentence that the recorder writes a session's last snapshots only at the next restart.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = (ROOT / "docs" / "rules-daily" / "README.md").read_text(encoding="utf-8")
REVIEW = (ROOT / "scripts" / "daily_rule_review.py").read_text(encoding="utf-8")
APPLIER = (ROOT / "scripts" / "apply_shadow_step.py").read_text(encoding="utf-8")
NIGHTLY = (ROOT / "src" / "tbot" / "shadow_learning" / "rules" / "research" / "nightly.py").read_text(encoding="utf-8")


def test_the_readme_named_a_command_that_does_not_exist():
    for command, source, flags in (("scripts/daily_rule_review.py", REVIEW, ("--date", "--export-to", "--no-propose")),
                                   ("scripts/apply_shadow_step.py", APPLIER, ("--dry-run",))):
        assert command in README, command
        assert (ROOT / command).is_file(), command
        for flag in flags:
            assert f'"{flag}"' in source, f"{command} has no {flag}"
    assert "--date" in README and "--export-to docs/rules-daily" in README and "--dry-run" in README


def test_the_readme_said_the_last_snapshots_reach_disk_only_at_the_next_restart():
    assert "Correction of 21 Nov 2026 (measured)" in README
    assert "until the build makes the bot write them at the close" not in README
    assert "Only the\n   COMPACTION" in README or "COMPACTION of parts" in README
    assert "Corrected 21 Nov 2026" in NIGHTLY and "NOT written late" in NIGHTLY


def test_the_readme_kept_the_rules_he_decided():
    for words in ("19:23:24", "19:32:37", "19:40:04", "19:42:31", "19:44:20", "Not stopping it", "never reverses",
                  "no lever", "plan line 68", "day not final"):
        assert words in README, words
    assert "`off` action" in README, "the removal of the off action is said"
