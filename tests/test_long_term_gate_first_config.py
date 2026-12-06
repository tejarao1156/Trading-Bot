"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17): the switch ``long_term_gate_first_shadow_enabled``: default,
prod pin, rollback row and boot line. Every test is named after the mistake it prevents.

Paper default True (record only ships ON); ``LONG_TERM_GATE_FIRST_PINNED`` holds a prod profile (or any
real-money venue's credentials) at False, judged with ``is not False``, at every door; the rollback is one row
to SET and ``standing_rollback_rows`` keeps it. A plain boolean: no ``BOUNDS`` entry, no ``FORMATS`` entry.
"""
from __future__ import annotations

import ast
import logging
import os
import pathlib

import pytest
import respx

from tbot.app import build
from tbot.config import (
    DEFAULTS,
    LONG_TERM_GATE_FIRST_PINNED,
    LONG_TERM_GATE_FIRST_ROLLBACK,
    LONG_TERM_PINNED,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_entry_boot import report_long_term_gate_first
from tbot.storage.config_table import BOUNDS, FORMATS, validate_overlay

GF = "long_term_gate_first_shadow_enabled"
PROD = {"TBOT_PROFILE": "prod"}
APP = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot" / "app.py"
REAL_MONEY = ({"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
              {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"},
              dict(PROD))


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_gate_first_shadow_ships_on_for_paper_and_is_pinned_off_on_prod():
    assert DEFAULTS[GF] is True
    assert load_config(env={})[GF] is True
    assert LONG_TERM_GATE_FIRST_PINNED == {GF: False}
    assert LONG_TERM_GATE_FIRST_ROLLBACK == {GF: False}
    assert GF not in PROD_PINNED, "PROD_PINNED is held to an exact equality by its own test"
    assert GF not in LONG_TERM_PINNED, "LONG_TERM_PINNED holds long_term_enabled OFF; not this"


@pytest.mark.parametrize("asked", [True, "true", 1, 1.0, "on", None, ""])
def test_a_prod_profile_wrote_the_gate_first_record(asked):
    """The record is paper only: a prod profile holds it at exactly False, judged with `is not False`, at
    every door."""
    paper = load_config(env={})
    assert enforce_profile({**paper, GF: asked}, dict(PROD))[GF] is False, asked
    for env in REAL_MONEY:
        cfg = load_config(env=env)
        assert cfg[GF] is False, env
        assert load_config(env={**env, "TBOT_LONG_TERM_GATE_FIRST_SHADOW_ENABLED": "true"})[GF] is False, env
        assert enforce_profile({**cfg, GF: asked}, dict(env))[GF] is False, (env, asked)


def test_a_paper_profile_left_the_gate_first_rollback_row_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, GF: False}, {})[GF] is False
    assert load_config(env={"TBOT_LONG_TERM_GATE_FIRST_SHADOW_ENABLED": "false"})[GF] is False
    assert enforce_profile({**paper, GF: True}, {})[GF] is True, "paper keeps the record ON"


def test_the_gate_first_rollback_row_was_cleared_by_a_bare_config_sync_apply():
    assert GF in standing_rollback_rows(DEFAULTS, {GF: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_gate_first_rollback_value_did_not_fool_the_rollback_check(row):
    assert GF not in standing_rollback_rows(DEFAULTS, {GF: row})


def test_the_settings_table_accepted_a_gate_first_row_the_reader_could_not_use():
    config = load_config(env={})
    assert GF not in BOUNDS and GF not in FORMATS
    for good in (True, False):
        accepted, complaints = validate_overlay({GF: good}, dict(config))
        assert accepted == {GF: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({GF: bad}, dict(config))
        assert GF not in accepted, bad


def test_a_garbled_gate_first_environment_line_switched_the_record():
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_GATE_FIRST_SHADOW_ENABLED": "nonsense"})


# ------------------------------------------------------------------------------- the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_long_term_gate_first(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    assert f"{GF}={config.get(GF)!r}" in returned[0], returned[0]
    return returned[0]


def test_the_boot_names_the_gate_first_record_and_says_the_live_picker_is_unchanged(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert on.startswith("long_term: gate-first record ON"), on
    assert "records only" in on and "live picker is unchanged" in on, on
    assert f"set {GF} to false and restart" in on, on
    caplog.clear()
    prod = enforce_profile(dict(config), dict(PROD))
    off = _line(prod, dict(config), {}, PROD, caplog)
    assert off.startswith("long_term: gate-first record OFF"), off
    assert "pinned to False by the prod profile" in off, off


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_the_boot_never_reported_the_gate_first_shadow():
    names = [n.func.id for n in ast.walk(_build_function())
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "report_long_term_gate_first" in names, "app.build never calls the gate-first boot report"


def test_the_boot_log_said_nothing_about_the_gate_first_record(tmp_path, capsys):
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    gf = [m for m in lines if f"{GF}=" in m and "gate-first record ON" in m]
    assert len(gf) == 1, gf
