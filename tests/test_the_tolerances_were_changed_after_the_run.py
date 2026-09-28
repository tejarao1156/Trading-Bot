"""`tolerances.json` is pre-registered: committed before the first
validation run, with its hash written into every report (design §7).
Editing it after a run started -- for instance, to make a run that failed
V1 pass by loosening `min_pass_rate` -- must void that run, never let it
silently look validated against the new, weaker number.

`validate.assert_tolerances_unchanged` is the guard: it recomputes the
hash of the file on disk and compares it against the hash a run recorded
when it started (`Tolerances.source_hash`, from `load_tolerances`). This
test proves the mistake it catches: load once, edit the file (loosen
`V1_level_match.min_pass_rate` from 0.95 to 0.10, the kind of edit that
would turn a real failing run into an apparent pass), then confirm the
recorded hash no longer matches and `assert_tolerances_unchanged` raises.
"""

from __future__ import annotations

import json
import shutil

import pytest

from research.controlled_replay import validate as v

TOLERANCES_PATH = "research/controlled_replay/tolerances.json"


def test_the_tolerances_were_changed_after_the_run(tmp_path):
    working_copy = tmp_path / "tolerances.json"
    shutil.copy(TOLERANCES_PATH, working_copy)

    tolerances = v.load_tolerances(working_copy)
    recorded_hash = tolerances.source_hash

    # No edit yet: the run's recorded hash still matches the file on disk.
    v.assert_tolerances_unchanged(working_copy, recorded_hash)

    # Now loosen the check that would have failed a real run.
    payload = json.loads(working_copy.read_text())
    payload["V1_level_match"]["min_pass_rate"] = 0.10
    working_copy.write_text(json.dumps(payload))

    with pytest.raises(v.TolerancesChangedAfterRun, match="changed after the run"):
        v.assert_tolerances_unchanged(working_copy, recorded_hash)


def test_an_edit_that_round_trips_to_the_same_json_value_still_counts_as_changed(tmp_path):
    """Guards against a hash implementation that re-serialises the parsed
    JSON before hashing (which would miss a whitespace-only or key-order
    edit) instead of hashing the file's own bytes."""
    path = tmp_path / "tolerances.json"
    path.write_text('{"gating_checks": ["V1_level_match"], "V1_level_match": {"min_pass_rate": 0.95}}')
    recorded_hash = v.tolerances_hash(path)

    # Same JSON value, different bytes (reordered keys, extra whitespace).
    path.write_text('{"V1_level_match": {"min_pass_rate": 0.95},  "gating_checks": ["V1_level_match"]}')

    with pytest.raises(v.TolerancesChangedAfterRun):
        v.assert_tolerances_unchanged(path, recorded_hash)
