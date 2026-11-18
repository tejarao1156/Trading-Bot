"""The seed rules in ``rules/seed/`` (LEARNING-LOOP T1.2, plan T3.7).

Each is a file the schema can express, with its stated reason. They are NOT registered by
anyone yet: this test validates every one and registers them all into an empty store to
prove the nine controls, three candidates and five observed rules fit together (no
duplicate hash, no cap exceeded). The nine controls are the three strategy copies and the
``signal_desk@base`` control's six streams (the desk's three bar-only signals, each as itself and
as its ``_inverted`` mirror: the format names one signal per base, so one file a stream; G12).
``signal_desk@trendhold`` is three observed files for the same reason (L8a, T3.7). Not seeded: the
operator's own rule (set when he writes it) and candidates 5-7 (S3 fills them). The kill rules, the
S4-directly note and the left-out list are in ``tests/test_rule_seed_notes.py``.
"""
from __future__ import annotations

import json
import pathlib

import pytest

from tbot.shadow_learning.rules import intake, store
from tbot.shadow_learning.rules import schema as sc
from tests._rule_loop_support import NOW, frozen_for_tests, real_dead_families, write_trials

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
SEEDS = sorted(SEED_DIR.glob("*.json"))
DEAD = real_dead_families()


def test_the_seed_folder_holds_the_seventeen_files_the_schema_can_express():
    assert [p.stem for p in SEEDS] == sorted([
        "long_term@base", "opening_drive@base", "macd_rsi@base", "long_term@flat1540",
        "long_term@one_a_day", "long_term@trendhold", "opening_drive@trendhold",
        "macd_rsi@trendhold", "signal_desk_momentum@trendhold",
        "signal_desk_mean_reversion@trendhold", "signal_desk_macd_cross@trendhold",
        "signal_desk_momentum@base", "signal_desk_mean_reversion@base",
        "signal_desk_macd_cross@base", "signal_desk_momentum_inverted@base",
        "signal_desk_mean_reversion_inverted@base", "signal_desk_macd_cross_inverted@base"])


@pytest.mark.parametrize("path", SEEDS, ids=lambda p: p.stem)
def test_a_seed_rule_was_refused_by_the_validator(path, tmp_path):
    raw = intake.read_rule_file(path)
    assert isinstance(raw, dict), raw
    rule = sc.validate_rule(raw, frozen=frozen_for_tests(tmp_path), dead_families=DEAD)
    assert isinstance(rule, sc.Rule), getattr(rule, "reason", "")
    assert rule.rule_id == path.stem and rule.version == 1 and rule.data["parent"] is None
    assert rule.origin == "claude" and "frozen_config" not in raw


@pytest.mark.parametrize("path", SEEDS, ids=lambda p: p.stem)
def test_a_seed_rule_that_is_not_a_control_shipped_without_a_stated_reason(path):
    raw = json.loads(path.read_text())
    if raw["status_wanted"] == "control":
        assert raw["stated_reason"] is None
    else:
        assert raw["stated_reason"] and len(raw["stated_reason"]) > 40
    assert raw["hypothesis"] and not raw["hypothesis"].lower().startswith("todo")


def test_only_the_one_a_day_seed_names_a_paper_setting():
    named = {p.stem: json.loads(p.read_text())["paper_setting"] for p in SEEDS}
    assert named.pop("long_term@one_a_day") == {"key": "long_term_max_fires_per_day", "value": 1}
    assert all(v is None for v in named.values())


def test_the_seed_statuses_are_nine_controls_three_candidates_five_observed():
    from collections import Counter
    counts = Counter(json.loads(p.read_text())["status_wanted"] for p in SEEDS)
    assert counts == {"control": 9, "candidate": 3, "observed": 5}


def test_every_seed_registers_into_an_empty_store(tmp_path):
    root, trials = tmp_path / "rules", write_trials(tmp_path, 3)
    frozen = frozen_for_tests(tmp_path)
    for path in SEEDS:
        done = intake.submit_file(path, root=root, frozen=frozen, dead_families=DEAD,
                                  trials_json=trials, now=NOW)
        assert isinstance(done, store.Registration), (path.stem, getattr(done, "reason", ""))
    status = store.status(root, trials_json=trials)
    assert (status.candidates, status.observed, status.controls) == (3, 5, 9)
    assert status.trial_count.loop_trials == 8, "nine controls are not trials"
    assert status.problems == () and status.orphans == ()
    assert len(store.registered_rules(root)) == 17


def test_the_trendhold_seeds_hold_while_the_trend_holds():
    for name in ("long_term", "opening_drive", "macd_rsi"):
        raw = json.loads((SEED_DIR / f"{name}@trendhold.json").read_text())
        assert raw["exit"]["on_target"] == "hold_while(trend5_with_position == true)"
        assert any(r["kind"] == "target" for r in raw["exit"]["rungs"])


def test_the_flat_by_the_close_seed_is_flat_by_the_flatten_time():
    raw = json.loads((SEED_DIR / "long_term@flat1540.json").read_text())
    assert raw["exit"]["overnight"] is False and raw["exit"]["max_hold_minutes"] == 370
