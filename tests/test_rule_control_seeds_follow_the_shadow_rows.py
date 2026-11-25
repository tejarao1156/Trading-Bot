"""A control seed is the strategy as the freeze runs it, and the freeze holds the live shadow rows
(L3-1, 21 Nov 2026).

The mistake: ``rules/seed/macd_rsi@base.json`` was copied from the code defaults (cooloff 15, 10
entries a day) while the operator's 18 Nov 14:19 ET shadow rows run 0 and 15. ``rule_loop.py
validate`` therefore refused the control (the J22 finding of ROW47), and nothing in the repository
said which row had moved. The truth source for "what the live shadow rows are" is
``tbot.config.ACKNOWLEDGED_SHADOW_ROWS``: the repository already asks that every ``config_sync
--set`` of one of those keys edits that list in the same change. A control seed that disagrees with
the strategy under those rows fails here, and the message names the rule field and the row behind it.

Not claimed: that the list is complete. A live row that nobody acknowledged is invisible to this
test; ``rule_loop.py validate`` against the real settings cache is the check that sees it.
"""
from __future__ import annotations

import json
import pathlib
from collections.abc import Mapping
from typing import Any

import pytest

from tbot.config import ACKNOWLEDGED_SHADOW_ROWS
from tbot.shadow_learning.rules import bases, intake
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tests._rule_loop_support import (
    PRE_21_NOV_SEEDS,
    acknowledged_rows,
    frozen_for_tests,
    live_seed_rows,
    real_dead_families,
    seed_rule,
)
from tests._rule_replay_support import make_frozen, make_rule

SEED_DIR = pathlib.Path(__file__).resolve().parents[1] / "rules" / "seed"
SEEDS = {p.stem: json.loads(p.read_text()) for p in sorted(SEED_DIR.glob("*.json"))}
CONTROLS = {name: raw for name, raw in SEEDS.items() if raw["status_wanted"] == "control"}

ROW_BEHIND_FIELD = {
    # base_blocks / _short_exit / _instrument: which setting each rule field is written from
    ("macd_rsi", "risk.cooloff_minutes"): "macd_rsi_cooloff_min",
    ("macd_rsi", "risk.entries_per_day"): "macd_rsi_max_fires_per_day",
    ("macd_rsi", "instrument.dte_min"): "macd_rsi_min_dte",
    ("macd_rsi", "exit.stop_fraction"): "stop_fraction",
    ("macd_rsi", "exit.max_hold_minutes"): "max_hold_hours",
    ("long_term", "exit.stop_fraction"): "long_term_stop_fraction (a trial row of 24 Nov 2026: OPERATOR_SET_ROWS)",
}


def _flat(block: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in block.items():
        path = f"{prefix}{key}"
        if isinstance(value, Mapping):
            out.update(_flat(value, path + "."))
        else:
            out[path] = value
    return out


def moved_rows(rule_id: str, seed: Mapping[str, Any], config: Mapping[str, Any]) -> list[str]:
    """One line per field of the control that differs from the strategy as ``config`` runs it,
    with the row behind it when this table knows it."""
    want = vocab.CONTROL_RULE_IDS[rule_id]
    derived = bases.control_blocks(rule_id, want, bases.config_for(config))
    assert derived is not None, f"{rule_id} cannot be derived from this freeze"
    mine = {name: seed[name] for name in derived}
    have, wanted = _flat(mine), _flat(derived)
    out = []
    for path in sorted(set(have) | set(wanted)):
        if have.get(path) != wanted.get(path):
            row = ROW_BEHIND_FIELD.get((want, path), "see bases.base_blocks")
            out.append(f"{path}: the seed says {have.get(path)!r}, the strategy says "
                       f"{wanted.get(path)!r} (row: {row})")
    return out


def _config(tmp_path, rows: Mapping[str, Any] | None = None):
    return frozen_for_tests(tmp_path, {**live_seed_rows(), **(rows or {})})


@pytest.mark.parametrize("name", sorted(CONTROLS))
def test_a_control_seed_followed_the_shadow_rows(name, tmp_path):
    problems = moved_rows(name, CONTROLS[name], _config(tmp_path))
    assert not problems, (
        f"{name} is not the strategy as the live shadow rows run it: " + "; ".join(problems)
        + ". Move the seed in the same change as the row (tbot.config.ACKNOWLEDGED_SHADOW_ROWS).")


def test_the_macd_rsi_control_seed_was_refused_by_validate(tmp_path):
    """J22: the live seed validates under the live rows, and the old numbers are refused naming
    both fields."""
    frozen = _config(tmp_path)
    dead = real_dead_families()
    live = sc.validate_rule(intake.read_rule_file(SEED_DIR / "macd_rsi@base.json"), frozen=frozen,
                            dead_families=dead)
    assert isinstance(live, sc.Rule), getattr(live, "reason", "")
    old = sc.validate_rule(json.loads((PRE_21_NOV_SEEDS / "macd_rsi@base.json").read_text()),
                           frozen=frozen, dead_families=dead)
    assert isinstance(old, sc.Refusal)
    assert "cooloff_minutes" in old.reason and "entries_per_day" in old.reason


def test_a_shadow_tuning_step_made_a_control_seed_stale(tmp_path):
    """A daily step that moves ``macd_rsi_cooloff_min`` (a tighten step: the row is already at its
    loosest bound, 0) makes the seed stale, and the guard names the row."""
    seed = CONTROLS["macd_rsi@base"]
    assert not moved_rows("macd_rsi@base", seed, _config(tmp_path))
    stepped = moved_rows("macd_rsi@base", seed, _config(tmp_path, {"macd_rsi_cooloff_min": 3.0}))
    assert len(stepped) == 1 and "risk.cooloff_minutes" in stepped[0]
    assert "macd_rsi_cooloff_min" in stepped[0]
    entries = moved_rows("macd_rsi@base", seed, _config(tmp_path, {"macd_rsi_max_fires_per_day": 12}))
    assert len(entries) == 1 and "macd_rsi_max_fires_per_day" in entries[0]


def test_the_seed_files_all_validate(tmp_path):
    """Every seed in the folder validates under the live rows, whatever their number is."""
    frozen = _config(tmp_path)
    dead = real_dead_families()
    assert SEEDS, "the seed folder is empty"
    for name in sorted(SEEDS):
        out = sc.validate_rule(intake.read_rule_file(SEED_DIR / f"{name}.json"), frozen=frozen,
                               dead_families=dead)
        assert isinstance(out, sc.Rule), (name, getattr(out, "reason", ""))


def test_a_default_freeze_test_read_the_edited_macd_seed(tmp_path):
    """The loop's machinery tests freeze the shipped defaults (``make_frozen``). They read the
    macd_rsi control from the fixture copy of the pre-21-Nov seed, as three seeds were kept for
    the 18 Nov same-day rule, so editing the live seed does not break them."""
    fixture = json.loads((PRE_21_NOV_SEEDS / "macd_rsi@base.json").read_text())
    assert seed_rule("macd_rsi@base") == fixture
    rule = make_rule("macd_rsi@base", make_frozen())
    assert rule.rule_id == "macd_rsi@base" and rule.status_wanted == "control"
    assert rule.data["risk"]["cooloff_minutes"] == 15 and rule.data["risk"]["entries_per_day"] == 10


def test_the_fixture_seed_is_the_code_default_strategy():
    """The fixture is the DEFAULT-freeze truth: it equals the strategy under the shipped defaults."""
    fixture = json.loads((PRE_21_NOV_SEEDS / "macd_rsi@base.json").read_text())
    config = bases.config_for(make_frozen())
    derived = bases.control_blocks("macd_rsi@base", "macd_rsi", config)
    assert {name: fixture[name] for name in derived} == derived


def test_the_acknowledged_rows_were_not_what_the_freeze_ran(tmp_path):
    """The freeze of this test carries every acknowledged row, at exactly its value."""
    frozen = _config(tmp_path)
    for key, (value, _why) in ACKNOWLEDGED_SHADOW_ROWS.items():
        assert frozen[key] == value, key
    assert acknowledged_rows() == {k: v for k, (v, _w) in ACKNOWLEDGED_SHADOW_ROWS.items()}


def test_a_control_seed_was_not_one_of_the_controls_the_vocabulary_names():
    assert set(CONTROLS) == set(vocab.CONTROL_RULE_IDS)
