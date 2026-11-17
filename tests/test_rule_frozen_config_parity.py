"""The frozen config must be what ``config_sync.apply_overlay`` gives (register R3a-F7).

The package may not import ``tbot.storage.config_sync`` (an isolation test forbids it), so it
carries its own copy of the chain: validate the cached rows, drop the keys the environment
sets, merge, clamp by profile, then judge the orderings again. This file, which MAY import
``config_sync``, runs both on the same inputs and demands equal results.
"""
from __future__ import annotations

import logging

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.shadow_learning.rules import frozen as fz
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import validate_overlay

CASES = {
    "no rows": ({}, {}),
    "a plain row": ({}, {"stop_fraction": 0.30}),
    "several rows": ({}, {"stop_fraction": 0.30, "max_trades_per_day": 7,
                          "long_term_max_fires_per_day": 4, "giveback_enabled": False}),
    "a row the environment also sets": ({"TBOT_STOP_FRACTION": "0.40"}, {"stop_fraction": 0.30}),
    "a refused row (out of bounds)": ({}, {"stop_fraction": 9.0, "max_trades_per_day": 7}),
    "a never-shared row": ({}, {"dry_run": False, "symbol": "SPY", "max_trades_per_day": 9}),
    "a host-only row": ({}, {"commission_per_contract": 0.65}),
    "an unknown row": ({}, {"no_such_setting": 1}),
    "a row naming the profile": ({}, {"profile": "prod"}),
    "prod over loose rows": ({"TBOT_PROFILE": "prod"},
                             {"drawdown_halt_fraction": 0.80, "max_concurrent_positions": 5,
                              "stop_fraction": 0.30}),
    "an unreadable profile reads as prod": ({"TBOT_PROFILE": "production"}, {"max_trades_per_day": 3}),
    "an ordering the environment broke": ({"TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN": "50"},
                                          {"opening_drive_first_entry_min": 20,
                                           "opening_drive_end_min": 40}),
    "an ordering the prod clamp broke": ({"TBOT_PROFILE": "prod"},
                                         {"opening_drive_first_entry_min": 30,
                                          "opening_drive_end_min": 40}),
    "a long-term mode row": ({}, {"long_term_mode": "shadow"}),
    "a whole-number float for an int key": ({}, {"max_trades_per_day": 7.0}),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_the_frozen_chain_differed_from_apply_overlay(name, tmp_path, caplog):
    env, rows = CASES[name]
    env = {**env, "TBOT_DATA_DIR": str(tmp_path)}      # keeps apply_overlay off the real disk
    base = load_config(env)
    accepted, _ = validate_overlay(dict(rows), base)
    with caplog.at_level(logging.CRITICAL):
        expected = apply_overlay(base, accepted, env=env)
    got = fz.resolve_config(env, rows).merged
    assert got == expected


def test_the_frozen_chain_differed_from_apply_overlay_when_there_are_no_rows(tmp_path):
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    assert fz.resolve_config(env, {}).merged == apply_overlay(load_config(env), {}, env=env)


def test_the_parity_cases_were_not_all_the_same_answer():
    """A parity test that compares equal defaults proves nothing: the cases must move values."""
    moved = 0
    for env, rows in CASES.values():
        merged = fz.resolve_config(env, rows).merged
        if any(merged.get(k) != DEFAULTS[k] for k in merged if k in DEFAULTS
               and k not in ("data_dir", "sqlite_path", "parquet_dir")):
            moved += 1
    assert moved >= 10
