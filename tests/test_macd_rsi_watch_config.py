"""MACD/RSI pages (19 Oct 2026): the configuration of the record-only SPY/QQQ watcher.

The watcher places no order, but it sends requests on the data key, and the rule it records has
shown no measured edge. These tests hold the configuration side: every number has a bound at both
doors, the watcher is OFF on a prod profile at every door, the one row back is kept by the sync
tool, the Switches page says what the switch is, a per-symbol dial of zero means "the same as
TSLA", and every key has a reader in ``src``. Each is named after the mistake it prevents and was
proved red by reinstating that mistake.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import math
import os
from pathlib import Path

import pytest

import tbot
from tbot.app import build
from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    MACD_RSI_RANGES,
    MACD_RSI_WATCH_PINNED,
    MACD_RSI_WATCH_RANGES,
    MACD_RSI_WATCH_ROLLBACK,
    PROD_PINNED,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.shadow_learning.compute import macd_rsi as real_core
from tbot.shadow_learning.compute import macd_rsi_watch as mw
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS, validate_overlay
from tbot.web import api as api_mod
from tests.test_quick_profit_fix_rollback import _Rows, _Table

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}
SWITCH = "macd_rsi_watch_enabled"
PREFIXES = ("macd_rsi_watch_", "macd_rsi_spy_", "macd_rsi_qqq_")
KEYS = sorted(k for k in DEFAULTS if k.startswith(PREFIXES))
NUMERIC = sorted(k for k in KEYS if k != SWITCH)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    """This machine's own TBOT_ variables must not decide what a test reads."""
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


def test_the_keys_this_change_declared_are_the_ones_the_tests_below_cover():
    """A key added later with no row in these tests would be the mistake all over again."""
    dials = ("rsi_low", "rsi_high", "rsi_exit", "adx_flat", "first_signal_min", "last_signal_min")
    expected = sorted(["macd_rsi_watch_enabled", "macd_rsi_watch_target_bp",
                       "macd_rsi_watch_stop_bp", "macd_rsi_watch_cooloff_min",
                       *[f"macd_rsi_{s}_{d}" for s in ("spy", "qqq") for d in dials]])
    assert expected == KEYS, KEYS
    assert DEFAULTS[SWITCH] is True
    assert [k for k in KEYS if isinstance(DEFAULTS[k], bool)] == [SWITCH]
    assert all(type(DEFAULTS[k]) is float for k in NUMERIC)
    assert (DEFAULTS["macd_rsi_watch_target_bp"], DEFAULTS["macd_rsi_watch_stop_bp"],
            DEFAULTS["macd_rsi_watch_cooloff_min"]) == (15.0, 15.0, 15.0)
    # SPY and QQQ default to TSLA's profile: every per-symbol dial is the "same as TSLA" zero
    assert all(DEFAULTS[k] == 0.0 for k in NUMERIC if k.startswith(("macd_rsi_spy_", "macd_rsi_qqq_")))
    assert sorted(MACD_RSI_WATCH_RANGES) == NUMERIC


# ------------------------------------------------------------------------------------ bounds
def test_a_bound_was_missing_for_a_watch_key():
    for key in NUMERIC:
        assert key in BOUNDS, f"{key} has no settings-row bound"
        low, high = BOUNDS[key]
        assert low <= DEFAULTS[key] <= high, (key, DEFAULTS[key], BOUNDS[key])
        assert BOUNDS[key] == MACD_RSI_WATCH_RANGES[key] == ENV_RANGES[key], (
            f"{key}: the two doors were given different bounds")
    # a per-symbol dial runs from the "same as TSLA" zero to the top of TSLA's own dial range
    for key in NUMERIC:
        for sym in ("spy", "qqq"):
            if key.startswith(f"macd_rsi_{sym}_"):
                base = "macd_rsi_" + key[len(f"macd_rsi_{sym}_"):]
                assert MACD_RSI_WATCH_RANGES[key] == (0.0, MACD_RSI_RANGES[base][1]), key
    assert MACD_RSI_WATCH_RANGES["macd_rsi_watch_target_bp"] == (5.0, 100.0)
    assert MACD_RSI_WATCH_RANGES["macd_rsi_watch_cooloff_min"][0] == 0.0


def test_the_watch_reader_and_the_settings_row_bounded_a_dial_differently():
    """``shadow_learning.compute.macd_rsi_watch`` locks its own three dials. If that drifts from the range the
    settings row and the environment line are held to, a value is legal by one road and silently
    replaced on the other."""
    pairs = {"target_bp": "macd_rsi_watch_target_bp", "stop_bp": "macd_rsi_watch_stop_bp",
             "cooloff_min": "macd_rsi_watch_cooloff_min"}
    assert set(mw._BOUNDS) == set(pairs)
    for name, key in pairs.items():
        assert tuple(mw._BOUNDS[name]) == tuple(MACD_RSI_WATCH_RANGES[key]), name
    assert (
        DEFAULTS["macd_rsi_watch_target_bp"], DEFAULTS["macd_rsi_watch_stop_bp"],
        DEFAULTS["macd_rsi_watch_cooloff_min"]) == (mw.DEFAULT_TARGET_BP, mw.DEFAULT_STOP_BP, mw.DEFAULT_COOLOFF_MIN)


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("key", NUMERIC)
def test_an_out_of_range_watch_number_was_obeyed(door, key, caplog):
    low, high = MACD_RSI_WATCH_RANGES[key]
    tried = [v for v in (low - 1.0, high + 1.0, -5.0, float("nan"), float("inf"), 1000.0 + high)
             if not low <= v <= high]
    assert tried, key
    for value in tried:
        if door == "environment":
            with caplog.at_level(logging.ERROR, logger="tbot.config"):
                cfg = load_config(env={f"TBOT_{key.upper()}": str(value)})
            assert cfg[key] == DEFAULTS[key], f"{key}={value} was obeyed"
        else:
            accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
            assert key not in accepted, f"a row of {value} was accepted for {key}"
            assert complaints and key in complaints[0]


@pytest.mark.parametrize("key", NUMERIC)
def test_a_watch_number_inside_its_bounds_was_refused(key):
    low, high = MACD_RSI_WATCH_RANGES[key]
    for value in (low, high, DEFAULTS[key]):
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert accepted == {key: value} and not complaints, (key, value, complaints)
        assert load_config(env={f"TBOT_{key.upper()}": str(value)})[key] == value


# ------------------------------------------------------------------------------- paper only
@pytest.mark.parametrize("asked", [True, False])
def test_the_watcher_was_not_pinned_off_with_real_money_credentials(asked):
    """A prod profile -- ``TBOT_PROFILE=prod``, a mistyped profile, or any real-money venue's
    credentials, which force it -- runs the switch OFF through all THREE doors (the loader, a
    settings row and the application's own boot), whatever a row or a line says."""
    assert MACD_RSI_WATCH_PINNED == {SWITCH: False}
    assert set(MACD_RSI_WATCH_PINNED).isdisjoint(PROD_PINNED)
    for env in (dict(PROD), {"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"},
                {"TBOT_PROFILE": "paper", "IBKR_ACCOUNT": "set"}, {"TBOT_PROFILE": "production"}):
        cfg = load_config(env=env)
        assert cfg["profile"] == "prod" and cfg[SWITCH] is False, env
        line = {**env, "TBOT_MACD_RSI_WATCH_ENABLED": str(asked).lower()}
        assert load_config(env=line)[SWITCH] is False, line
    paper = load_config(env={})
    merged = apply_overlay(paper, {SWITCH: asked}, env=dict(PROD))
    assert merged["profile"] == "prod" and merged[SWITCH] is False
    for odd in (1, 0, "true", "false", 1.0):
        assert enforce_profile({**paper, SWITCH: odd}, dict(PROD))[SWITCH] is False, odd


def test_a_prod_host_booted_with_the_watcher_on(tmp_path):
    """Through the boot, not the function: the configuration the application is BUILT with."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                 "TBOT_MACD_RSI_WATCH_ENABLED": "true"})
    try:
        assert app.config["profile"] == "prod" and app.config[SWITCH] is False
        assert app.macd_rsi_watcher is None or app.macd_rsi_watcher.run_cycle is not None
    finally:
        app.close()


def test_the_paper_account_kept_the_watcher_it_was_given():
    paper = load_config(env={})
    assert paper["profile"] == "paper" and paper[SWITCH] is True
    assert apply_overlay(paper, {SWITCH: False}, env={})[SWITCH] is False
    assert load_config(env={"TBOT_MACD_RSI_WATCH_ENABLED": "false"})[SWITCH] is False
    assert apply_overlay(paper, {"macd_rsi_watch_target_bp": 25.0}, env={})[
        "macd_rsi_watch_target_bp"] == 25.0


# ---------------------------------------------------------------------------------- the way back
def test_a_watch_rollback_row_was_cleared_by_a_bare_config_sync(capsys):
    """The built-in default (ON) IS the paper decision, so the way back is a ROW at False, and a
    bare ``config_sync --apply`` deletes every row that disagrees with the default, which would
    re-seed ON and silently undo the rollback."""
    assert MACD_RSI_WATCH_ROLLBACK == {SWITCH: False}
    config = load_config(env={})
    rows = {SWITCH: False}
    assert SWITCH in standing_rollback_rows(config, rows)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text
    assert SWITCH not in standing_rollback_rows(config, {SWITCH: 0})      # judged with `is`


# -------------------------------------------------------------------- per-symbol profiles
def test_a_zero_per_symbol_dial_did_not_mean_the_same_as_tsla():
    """The default is 0.0 = "use TSLA's dial". SPY and QQQ must equal TSLA's profile until a
    per-symbol value says otherwise, and a change to TSLA's dial must reach them."""
    cfg = load_config(env={})
    tsla = real_core.profile_from_config(cfg, "TSLA")
    for sym in ("SPY", "QQQ"):
        p = mw.profile_for(sym, cfg)
        assert p.symbol == sym
        for field in ("rsi_low", "rsi_high", "rsi_exit", "adx_flat", "window_start_min",
                      "window_end_min", "max_fires_per_day"):
            assert getattr(p, field) == getattr(tsla, field), (sym, field)
    moved = {**cfg, "macd_rsi_rsi_low": 25.0}
    assert mw.profile_for("SPY", moved).rsi_low == 25.0, "TSLA's dial did not reach SPY"


def test_a_per_symbol_dial_changed_the_other_symbol_or_took_an_illegal_value(caplog):
    cfg = {**load_config(env={}), "macd_rsi_spy_rsi_low": 22.0, "macd_rsi_qqq_adx_flat": 18.0}
    assert mw.profile_for("SPY", cfg).rsi_low == 22.0
    assert mw.profile_for("QQQ", cfg).rsi_low == 30.0, "SPY's dial leaked into QQQ"
    assert mw.profile_for("QQQ", cfg).adx_flat == 18.0 and mw.profile_for("SPY", cfg).adx_flat == 20.0
    # TSLA's profile is the base dials only: a stray per-symbol key never reaches it
    assert mw.profile_for("TSLA", cfg).rsi_low == 30.0
    # a value between zero and the bottom of TSLA's dial range is legal to store and ignored
    low_bound = MACD_RSI_RANGES["macd_rsi_rsi_low"][0]
    bad = {**load_config(env={}), "macd_rsi_spy_rsi_low": low_bound / 2}
    with caplog.at_level(logging.ERROR, logger="tbot.shadow_learning.compute.macd_rsi_watch"):
        assert mw.profile_for("SPY", bad).rsi_low == 30.0
    assert any("macd_rsi_spy_rsi_low" in r.getMessage() for r in caplog.records)
    for junk in (True, "22", None, float("nan"), float("inf")):
        assert mw.profile_for("SPY", {**load_config(env={}), "macd_rsi_spy_rsi_low": junk}
                              ).rsi_low == 30.0, junk
    assert validate_overlay({"macd_rsi_spy_rsi_low": low_bound / 2}, dict(DEFAULTS))[0], \
        "a value inside the stored range is legal at the row door"


# ---------------------------------------------------------------- visible, and read by someone
def test_the_switches_page_said_nothing_about_the_watcher():
    text = api_mod._SWITCH_WHAT.get(SWITCH, "")
    assert "record-only" in text and "places no order" in text
    assert "NOT a measured edge" in text and "prod profile" in text
    assert f"set the settings row {SWITCH} to false" in text
    assert not any(w in text.lower() for w in ("profitable", "makes money", "guaranteed"))
    now = dt.datetime(2026, 10, 19, 12, 0, tzinfo=dt.UTC)
    config = {**load_config(env={}), "data_dir": "/nonexistent-for-the-test"}
    body = api_mod._switches_payload(api_mod.DashboardState(config=config), now)
    row = {r["name"]: r for r in body["rows"] if r["kind"] == "config"}[SWITCH]
    assert row["state"] == "ON" and row["env"] == f"TBOT_{SWITCH.upper()}"
    assert "record-only" in row["what"] and "no description" not in row["what"].lower()


def test_a_watch_key_has_no_reader_in_src():
    """Built and never called is not a feature: every key is a string constant somewhere in
    ``src`` outside the two files that declare it."""
    declared = {SRC / "config.py", SRC / "storage" / "config_table.py"}
    seen: set[str] = set()
    for path in SRC.rglob("*.py"):
        if path in declared:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                    and node.value in KEYS:
                seen.add(node.value)
    assert sorted(set(KEYS) - seen) == [], f"keys nothing reads: {sorted(set(KEYS) - seen)}"
    assert math.isfinite(DEFAULTS["macd_rsi_watch_target_bp"])
