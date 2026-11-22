"""LONG-TERM-ONE-SIDE (wave 3, row 18): the switch ``long_term_one_side_only`` (R22): default, prod pin,
rollback row and boot line. Every test is named after the mistake it prevents.

Paper default True; ``LONG_TERM_ONE_SIDE_PINNED`` holds a prod profile (or any real-money venue's credentials)
at True, judged with ``is not True``, at every door (the rule only refuses, so it holds on EVERY profile); the
rollback is one row to SET, and ``standing_rollback_rows`` keeps it. A plain boolean: no ``BOUNDS`` entry, no
``FORMATS`` entry, no mode table.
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
    LONG_TERM_ONE_SIDE_PINNED,
    LONG_TERM_ONE_SIDE_ROLLBACK,
    LONG_TERM_PINNED,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_entry_boot import report_long_term_one_side
from tbot.storage.config_table import BOUNDS, FORMATS, validate_overlay

ONE = "long_term_one_side_only"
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


def test_the_one_side_switch_ships_on_for_paper():
    assert DEFAULTS[ONE] is True
    assert load_config(env={})[ONE] is True


def test_the_pin_and_the_rollback_are_the_frozen_contract_and_in_no_other_pin_dict():
    assert LONG_TERM_ONE_SIDE_PINNED == {ONE: True}
    assert LONG_TERM_ONE_SIDE_ROLLBACK == {ONE: False}
    assert ONE not in PROD_PINNED, "PROD_PINNED is held to an exact equality by its own test"
    assert ONE not in LONG_TERM_PINNED, "LONG_TERM_PINNED holds long_term_enabled OFF; not this"


@pytest.mark.parametrize("asked", [False, "false", 0, 0.0, None, "", 1, "true"])
def test_a_prod_profile_ran_with_the_one_side_rule_off(asked):
    """A row, a TBOT line, a mistyped profile and real-money credentials all leave a prod profile at
    exactly True, judged with `is not True`."""
    paper = load_config(env={})
    assert enforce_profile({**paper, ONE: asked}, dict(PROD))[ONE] is True, asked
    for env in REAL_MONEY:
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[ONE] is True, env
        assert load_config(env={**env, "TBOT_LONG_TERM_ONE_SIDE_ONLY": "false"})[ONE] is True, env
        assert enforce_profile({**cfg, ONE: asked}, dict(env))[ONE] is True, (env, asked)


def test_a_paper_profile_left_the_rollback_row_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, ONE: False}, {})[ONE] is False
    assert load_config(env={"TBOT_LONG_TERM_ONE_SIDE_ONLY": "false"})[ONE] is False


def test_the_one_side_rollback_row_was_cleared_by_a_bare_config_sync_apply():
    """The built-in default (True) IS the paper decision, so deleting a False row re-seeds True under the
    operator's rollback: the row is kept, not cleared."""
    assert ONE in standing_rollback_rows(DEFAULTS, {ONE: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_rollback_value_did_not_fool_the_rollback_check(row):
    assert ONE not in standing_rollback_rows(DEFAULTS, {ONE: row})


def test_the_settings_table_accepted_a_row_the_reader_could_not_use():
    """A bool key is type-checked against `DEFAULTS`: no BOUNDS entry, no FORMATS entry."""
    config = load_config(env={})
    assert ONE not in BOUNDS and ONE not in FORMATS
    for good in (True, False):
        accepted, complaints = validate_overlay({ONE: good}, dict(config))
        assert accepted == {ONE: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({ONE: bad}, dict(config))
        assert ONE not in accepted, bad


def test_a_garbled_environment_line_switched_the_rule_off():
    """A TBOT line that is not a boolean REFUSES to boot, never a silent default either way."""
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_ONE_SIDE_ONLY": "nonsense"})


# ------------------------------------------------------------------------------- the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_long_term_one_side(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    assert f"{ONE}={config.get(ONE)!r}" in returned[0], returned[0]
    return returned[0]


def test_the_boot_names_the_one_side_rule_its_value_and_its_source(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert on.startswith("long_term: one side ON"), on
    assert f"{ONE}=True [default]" in on and "R22" in on, on
    assert "only refuses" in on and f"set {ONE} to false and restart" in on, on
    caplog.clear()
    off = _line({**config, ONE: False}, dict(config), {ONE: False}, {}, caplog)
    assert off.startswith("long_term: one side OFF"), off
    assert "settings row" in off and f"{ONE}=False" in off, off


def test_the_boot_said_a_prod_profile_overruled_the_one_side_row(caplog):
    built_in = load_config(env={})
    prod = enforce_profile({**built_in, ONE: False}, dict(PROD))
    line = _line(prod, {**built_in, ONE: False}, {ONE: False}, PROD, caplog)
    assert "pinned to True by the prod profile" in line, line


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_the_boot_never_reported_the_one_side_rule():
    names = [n.func.id for n in ast.walk(_build_function())
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "report_long_term_one_side" in names, "app.build never calls the one-side boot report"


def test_the_boot_log_said_nothing_about_the_one_side_rule(tmp_path, capsys):
    """Start the real application (dry run, no network) and read what it logged."""
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    one = [m for m in lines if f"{ONE}=" in m and "one side ON" in m]
    assert len(one) == 1, one
