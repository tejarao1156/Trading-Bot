"""The two copies of Step 0's settings are one file (G0 fix round 1, part c; the review of G0 asked for it).

The removal keeps two byte-identical copies of the 194 settings rows that Step 0 took on 5 Dec 2026:

* ``docs/rules-snapshot/2026-12-05/settings.json`` (G0a: the saved rules, the record of what the bot ran with), and
* ``tests/fixtures/removal_differential_settings_2026_12_05.json`` (G0b: the differential test, the end-to-end check and X15 load these rows
  through the real settings loader).

Both stay. If one drifts, the differential test would run on rows that the snapshot does not hold, and the golden (made on the other) would not
say so. Test named after the mistake: ``test_the_two_settings_copies_differed``.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "docs" / "rules-snapshot" / "2026-12-05" / "settings.json"
FIXTURE = ROOT / "tests" / "fixtures" / "removal_differential_settings_2026_12_05.json"


def test_the_two_settings_copies_differed():
    assert SNAPSHOT.is_file(), f"{SNAPSHOT} is missing: the snapshot of Step 0 stays (G0a)"
    assert FIXTURE.is_file(), f"{FIXTURE} is missing: the differential test's settings stay (G0b)"
    a, b = SNAPSHOT.read_bytes(), FIXTURE.read_bytes()
    assert a == b, f"the two copies of Step 0's settings are not byte-identical ({len(a)} and {len(b)} bytes)"


def test_the_settings_copy_holds_the_194_rows_of_step_0():
    rows = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(rows, dict) and len(rows) == 194, len(rows) if isinstance(rows, dict) else type(rows)
