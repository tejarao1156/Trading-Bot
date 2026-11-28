"""LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the three keys, their ranges in all three doors, the prod pin, the rollback row,
the reader of the profile and the boot line. Every test is named after the mistake it prevents.

``long_term_profit_floor_enabled`` (paper default True), ``long_term_profit_floor_arm`` (0.10) and
``long_term_profit_floor_level`` (0.0). A prod profile (or any real-money venue's credentials) holds the switch at False at
every door, judged with ``is not False``; the rollback is one row to SET and ``standing_rollback_rows`` keeps it.
``long_term_stop_fraction`` is NOT touched here: DEFAULTS keeps 0.20 (the 15% is a settings row of 24 Nov 03:05:51 ET).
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
    ENV_RANGES,
    LONG_TERM_PINNED,
    LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED,
    LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK,
    LONG_TERM_PROFIT_FLOOR_PINNED,
    LONG_TERM_PROFIT_FLOOR_ROLLBACK,
    LONG_TERM_RANGES,
    PROD_PINNED,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_profit_floor_boot import report_long_term_profit_floor
from tbot.paper_trading.compute import long_term as lt
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import BOUNDS, FORMATS, NEVER_SHARED, RELATIONS, validate_overlay

ON = "long_term_profit_floor_enabled"
ARM = "long_term_profit_floor_arm"
LEVEL = "long_term_profit_floor_level"
PAUSE = "long_term_profit_floor_pause_min"
FLOOR_KEYS = (ON, ARM, LEVEL, PAUSE)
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


@pytest.fixture(autouse=True)
def _fresh_reader_memory():
    lt._REPORTED.clear()
    yield
    lt._REPORTED.clear()


def test_the_floor_ships_on_for_paper_with_the_operators_numbers_and_the_stop_default_is_unchanged():
    assert DEFAULTS[ON] is True
    assert DEFAULTS[ARM] == 0.10 and DEFAULTS[LEVEL] == 0.0
    assert LONG_TERM_PROFIT_FLOOR_PINNED == {ON: False}
    assert LONG_TERM_PROFIT_FLOOR_ROLLBACK == {ON: False}
    assert ON not in PROD_PINNED and ON not in LONG_TERM_PINNED
    cfg = load_config(env={})
    assert (cfg[ON], cfg[ARM], cfg[LEVEL]) == (True, 0.10, 0.0)
    assert DEFAULTS["long_term_stop_fraction"] == 0.20, "the 15% stop is a settings row; the default stays 0.20"


def test_the_floor_ranges_differ_between_the_three_doors():
    """The reader's own lock, the environment's and the settings table's are one range, declared once."""
    assert LONG_TERM_RANGES[ARM] == (0.03, 0.30) and LONG_TERM_RANGES[LEVEL] == (0.0, 0.10)
    for key in (ARM, LEVEL):
        assert BOUNDS[key] == LONG_TERM_RANGES[key] == lt._RANGES[key] == ENV_RANGES[key], key
    assert ON not in BOUNDS and ON not in FORMATS


@pytest.mark.parametrize("asked", [True, "true", 1, 1.0, "on", None, ""])
def test_a_prod_profile_ran_the_floor(asked):
    """A prod profile holds the switch at exactly False, judged with `is not False`, at every door: the row, the
    environment and `enforce_profile` called again after the settings table."""
    paper = load_config(env={})
    assert enforce_profile({**paper, ON: asked}, dict(PROD))[ON] is False, asked
    for env in REAL_MONEY:
        cfg = load_config(env=env)
        assert cfg[ON] is False, env
        assert load_config(env={**env, "TBOT_LONG_TERM_PROFIT_FLOOR_ENABLED": "true"})[ON] is False, env
        assert enforce_profile({**cfg, ON: asked}, dict(env))[ON] is False, (env, asked)


def test_a_real_money_venues_credentials_ran_the_floor():
    for env in ({"HOOD_USERNAME": "x", "HOOD_PASSWORD": "y"}, {"IBKR_ACCOUNT": "x"}):
        assert enforce_profile({**load_config(env={}), ON: True}, env)[ON] is False, env


def test_a_paper_profile_left_the_floor_rows_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, ON: False}, {})[ON] is False
    assert enforce_profile({**paper, ON: True}, {})[ON] is True
    assert load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_ENABLED": "false"})[ON] is False
    assert load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_ARM": "0.12"})[ARM] == 0.12
    assert load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_LEVEL": "0.05"})[LEVEL] == 0.05


def test_the_floor_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints():
    """A bare `config_sync --apply` deletes a row that equals nothing deliberate: the rollback row `False` must be kept,
    because the built-in default (True) would be re-seeded under it."""
    assert ON in standing_rollback_rows(DEFAULTS, {ON: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_floor_rollback_value_did_not_fool_the_rollback_check(row):
    assert ON not in standing_rollback_rows(DEFAULTS, {ON: row})


def test_the_settings_table_accepted_a_floor_row_the_reader_could_not_use():
    config = load_config(env={})
    for good in (True, False):
        accepted, complaints = validate_overlay({ON: good}, dict(config))
        assert accepted == {ON: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({ON: bad}, dict(config))
        assert ON not in accepted, bad
    # the two ends of each range, offered with the other half standing safely away (the level must stay below the arm)
    for key, other, (low, high) in ((ARM, {LEVEL: 0.0}, (0.03, 0.30)), (LEVEL, {ARM: 0.30}, (0.0, 0.10))):
        for edge in (low, high):
            accepted, complaints = validate_overlay({key: edge, **other}, dict(config))
            assert key in accepted, (key, edge, complaints)
        for bad in (low - 0.001, high + 0.001, float("nan"), True, "0.1"):
            accepted, _ = validate_overlay({key: bad, **other}, dict(config))
            assert key not in accepted, (key, bad)


def test_an_arm_at_or_below_the_level_was_accepted():
    """A level at or above the arm arms nothing it could sell at: the row is refused (the relation), whichever half moved,
    and the reader switches the floor OFF (with one ERROR) rather than guess."""
    assert (LEVEL, ARM, True) in {(lo, hi, strict) for lo, hi, strict, _ in RELATIONS}
    config = load_config(env={})
    accepted, complaints = validate_overlay({LEVEL: 0.10}, dict(config))        # the arm stands at 0.10
    assert LEVEL not in accepted and complaints
    accepted, complaints = validate_overlay({ARM: 0.03, LEVEL: 0.03}, dict(config))
    assert ARM not in accepted and LEVEL not in accepted and complaints
    accepted, _ = validate_overlay({ARM: 0.05, LEVEL: 0.02}, dict(config))
    assert accepted == {ARM: 0.05, LEVEL: 0.02}
    # the reader, for a hand-built configuration that got past every door
    for arm, level in ((0.05, 0.05), (0.05, 0.08)):
        assert lt.profit_floor_from_config({**load_config(env={}), ARM: arm, LEVEL: level})[0] is False, (arm, level)


def test_a_frozen_config_from_before_the_floor_turned_it_on(caplog):
    """A rule registered before this change froze every DEFAULTS key of that day: the three new keys are missing, and a
    frozen configuration RAISES on a missing key. The floor reads OFF there (a replay has no floor memory)."""
    old = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED and k not in FLOOR_KEYS}
    frozen = FrozenConfig(old)
    assert ON not in frozen
    with caplog.at_level(logging.ERROR):
        assert lt.profit_floor_from_config(frozen) == (False, 0.10, 0.0)
        assert lt.profile_from_config(frozen).profit_floor_enabled is False
    # 27 Nov 2026 (LONG-TERM-STOP-2READINGS): the shipped stop is 0.20 and the new hard line 0.15, so a frozen configuration of DEFAULTS makes the stop's own
    # reader say once, at ERROR, that the second reading switches itself off. That line is not about a floor key and is the stop rule's own test's subject.
    assert not [r for r in caplog.records if r.levelno >= logging.ERROR and "long_term_stop_hard_fraction" not in r.getMessage()], \
        "a missing key is not an error"


def test_a_floor_value_that_was_not_a_bool_or_a_number_was_read_as_the_nearest_thing(caplog):
    base = load_config(env={})
    with caplog.at_level(logging.ERROR):
        # not a bool: the shipped default (True) with one ERROR
        assert lt.profit_floor_from_config({**base, ON: "false"})[0] is True
        assert lt.profit_floor_from_config({**base, ON: "false"})[0] is True       # said once
        assert len([r for r in caplog.records if ON in r.getMessage()]) == 1
        caplog.clear()
        # out of range or not a number: the floor is OFF (unknown is not permission), one ERROR each
        for arm in (0.5, 0.01, float("nan"), True, "0.1", None):
            enabled, *_ = lt.profit_floor_from_config({**base, ARM: arm})
            assert enabled is False, arm
        for level in (0.5, -0.1, float("inf"), True, "0", None):
            enabled, *_ = lt.profit_floor_from_config({**base, LEVEL: level})
            assert enabled is False, level
        assert [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert lt.profit_floor_from_config({**base, ON: False})[0] is False
    assert lt.profit_floor_from_config(base) == (True, 0.10, 0.0)
    assert lt.profit_floor_from_config({**base, ARM: 0.12, LEVEL: 0.05}) == (True, 0.12, 0.05)
    prof = lt.profile_from_config({**base, ARM: 0.12, LEVEL: 0.05})
    assert (prof.profit_floor_enabled, prof.profit_floor_arm, prof.profit_floor_level) == (True, 0.12, 0.05)
    # a hand-built profile keeps the safe defaults: OFF, 10%, 0
    plain = lt.LongTermProfile(capital_dollars=1.0, max_cost_per_contract=1.0, min_dte=1, target_dte=2, max_dte=3,
                               take_profit_fraction=0.15, stop_fraction=0.2, max_hold_days=45, max_fires_per_day=1,
                               event_flatten_lead_days=3)
    assert (plain.profit_floor_enabled, plain.profit_floor_arm, plain.profit_floor_level) == (False, 0.10, 0.0)


def test_a_garbled_floor_environment_line_switched_the_floor():
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_ENABLED": "nonsense"})


# ------------------------------------------------------------------------------- the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        returned = report_long_term_profit_floor(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    assert f"{ON}={config.get(ON)!r}" in returned[0], returned[0]
    return returned[0]


def test_the_boot_said_the_floor_without_its_numbers_or_the_restart_forgetting(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert on.startswith("long_term profit floor: ON"), on
    assert "+10% of the price paid" in on and "+0% of the price paid" in on, on
    assert "target, stop and same-day sale are unchanged" in on, on
    assert "A restart forgets which lots were armed" in on, on
    assert f"set {ON} to false and restart" in on, on
    caplog.clear()
    prod = enforce_profile(dict(config), dict(PROD))
    off = _line(prod, dict(config), {}, PROD, caplog)
    assert off.startswith("long_term profit floor: OFF"), off
    assert "pinned to False by the prod profile" in off, off


def test_the_boot_line_named_a_floor_the_reader_would_switch_off(caplog):
    """A level at or above the arm leaves the reader OFF: the boot line must say OFF, not ON."""
    config = {**load_config(env={}), ARM: 0.05, LEVEL: 0.08}
    line = _line(config, dict(config), {}, {}, caplog)
    assert line.startswith("long_term profit floor: OFF"), line
    assert "not usable" in line and "level is not below the arm" in line, line


def test_the_boot_said_break_even_for_a_level_of_five_percent(caplog):
    """E2 (25 Nov 2026): the level is a settings row; at +5% the line says so and does not say break-even (that word is true at 0.0)."""
    config = {**load_config(env={}), LEVEL: 0.05}
    line = _line(config, dict(load_config(env={})), {LEVEL: 0.05}, {}, caplog)
    assert line.startswith("long_term profit floor: ON"), line
    assert "at or below +5% of the price paid" in line and "break-even" not in line, line
    assert f"{LEVEL}=0.05 [settings row" in line, line


def test_the_boot_off_line_said_the_floor_sells_at_the_price_paid(caplog):
    """E2 (25 Nov 2026): the OFF line said "a lot that was up and fell back to its price paid is not sold by this rule", which is
    the level 0.0. At another level that is false; the line names the level key and says nothing about the price paid."""
    config = {**load_config(env={}), ON: False, LEVEL: 0.05}
    line = _line(config, dict(load_config(env={})), {ON: False, LEVEL: 0.05}, {}, caplog)
    assert line.startswith("long_term profit floor: OFF."), line
    assert "fell back to its price paid" not in line, line
    assert LEVEL in line.split("Values and sources:")[0], line


def test_the_boot_report_raised_into_build(caplog):
    """A broken report must not stop the bot: a config that is not a mapping returns no line and logs the fault."""
    assert report_long_term_profit_floor(None, {}, {}, {}) == []   # type: ignore[arg-type]


def _build_function() -> ast.FunctionDef:
    tree = ast.parse(APP.read_text())
    return next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "build")


def test_the_boot_never_reported_the_floor():
    names = [n.func.id for n in ast.walk(_build_function())
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert "report_long_term_profit_floor" in names, "app.build never calls the profit-floor boot report"


def test_the_boot_log_said_nothing_about_the_profit_floor(tmp_path, capsys):
    with respx.mock(assert_all_called=False):
        a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        lines = capsys.readouterr().err.splitlines()
    finally:
        a.close()
    found = [m for m in lines if f"{ON}=" in m and "long_term profit floor: ON" in m]
    assert len(found) == 1, found


# ------------------------------------------------------------------------------- the switches page
def test_a_served_switch_had_no_description():
    from tbot.web.api import _SWITCH_WHAT

    assert ON in _SWITCH_WHAT, "the Switches page would say no description has been written"


def _switch_text(extra=None) -> str:
    """The floor's switch row as ``/api/switches`` serves it for a running configuration (the text is built from it)."""
    import datetime as dt

    from tbot.web import api as api_mod

    config = {**load_config(env={}), "data_dir": "/nonexistent-for-the-test", **(extra or {})}
    body = api_mod._switches_payload(api_mod.DashboardState(config=config), dt.datetime(2026, 11, 25, 12, 0, tzinfo=dt.UTC))
    return {r["name"]: r for r in body["rows"] if r["kind"] == "config"}[ON]["what"]


def test_the_floor_switch_text_was_not_simple_technical_english_or_not_true():
    import re

    from tbot.web.api import _SWITCH_WHAT

    text = _switch_text()
    assert ";" not in text and "—" not in text
    for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
        limit = 20 if sentence.startswith("To ") else 25
        assert len(sentence.split()) <= limit, (len(sentence.split()), sentence)
    assert "always sets this switch to OFF" in text, "the pin says False on a prod profile"
    assert f"settings row {ON} to false" in text and "restart" in text
    assert ARM in text and LEVEL in text and ARM in _SWITCH_WHAT[ON] and LEVEL in _SWITCH_WHAT[ON]
    for word in re.findall(r"\b[a-z]+(?:_[a-z0-9]+){2,}\b", text):
        assert word in DEFAULTS, f"the text names {word}, which is not a setting"
    # the numbers the text names are the ones the running configuration holds (here the defaults), and the default claim is true
    assert f"{ARM} ({DEFAULTS[ARM]:.0%})" in text and f"{LEVEL} ({DEFAULTS[LEVEL]:.0%})" in text
    assert f"{PAUSE} ({DEFAULTS[PAUSE]:.0f})" in text, "the pause and its number are named"
    assert "On is the paper default" in text and DEFAULTS[ON] is True


def test_the_switches_text_said_the_floor_sells_at_the_price_paid_at_a_level_of_five_percent():
    """E2 (25 Nov 2026): the text was one static sentence with the default level, "(0%)", so with the settings row 0.05 the Switches
    page said that the floor sells at the price paid while it sold at +5%. It is built from the running configuration now."""
    text = _switch_text({LEVEL: 0.05})
    assert f"{LEVEL} (5%)" in text and "(0%)" not in text, text
    assert f"{ARM} (10%)" in text, "the arm is read from the configuration too"
    text = _switch_text({ARM: 0.12, LEVEL: 0.075, PAUSE: 30.0})
    assert f"{ARM} (12%)" in text and f"{LEVEL} (7.5%)" in text and f"{PAUSE} (30)" in text, text
    unreadable = _switch_text({LEVEL: "five"})
    assert f"{LEVEL} (unreadable)" in unreadable, "a level it cannot read is said, never a typed default"


# ----------------------------------------------------------------------------- the pause key (fix round, 24 Nov 2026)
def test_the_pause_ships_at_the_reentry_window_and_is_a_number_in_all_three_doors():
    assert DEFAULTS[PAUSE] == 15.0
    assert LONG_TERM_RANGES[PAUSE] == (0.0, 60.0) == lt._RANGES[PAUSE] == BOUNDS[PAUSE] == ENV_RANGES[PAUSE]
    assert load_config(env={})[PAUSE] == 15.0
    assert load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_PAUSE_MIN": "30"})[PAUSE] == 30.0
    assert load_config(env={"TBOT_LONG_TERM_PROFIT_FLOOR_PAUSE_MIN": "0"})[PAUSE] == 0.0
    config = load_config(env={})
    for good in (0.0, 15.0, 60.0):
        accepted, complaints = validate_overlay({PAUSE: good}, dict(config))
        assert accepted == {PAUSE: good} and not complaints, (good, complaints)
    for bad in (-1.0, 61.0, float("nan"), True, "15", None):
        accepted, _ = validate_overlay({PAUSE: bad}, dict(config))
        assert PAUSE not in accepted, bad


@pytest.mark.parametrize("asked", [15.0, 30.0, 60.0, True, "15", None, 1])
def test_a_prod_profile_paused_long_term_after_a_floor_sale(asked):
    """Moot (``long_term`` and the floor are off on prod) but the pattern holds: a prod profile (or a real-money venue's credentials)
    runs the pause at 0 at every door, judged by exact equality, so a ``1`` or a string is replaced by the real number."""
    assert LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED == {PAUSE: 0.0}
    assert PAUSE not in PROD_PINNED
    paper = load_config(env={})
    assert enforce_profile({**paper, PAUSE: asked}, dict(PROD))[PAUSE] == 0.0, asked
    assert type(enforce_profile({**paper, PAUSE: asked}, dict(PROD))[PAUSE]) is float, asked
    for env in REAL_MONEY:
        assert load_config(env=env)[PAUSE] == 0.0, env
        assert load_config(env={**env, "TBOT_LONG_TERM_PROFIT_FLOOR_PAUSE_MIN": "30"})[PAUSE] == 0.0, env


def test_a_paper_profile_left_the_pause_alone():
    paper = load_config(env={})
    assert enforce_profile({**paper, PAUSE: 30.0}, {})[PAUSE] == 30.0


def test_the_pause_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints():
    """A bare `config_sync --apply` deletes a row equal to nothing deliberate: the row 0 (no pause) must be kept, because the built-in
    default (15) would be re-seeded under it. A row that is not the rollback value is not kept."""
    assert LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK == {PAUSE: 0.0}
    assert PAUSE in standing_rollback_rows(DEFAULTS, {PAUSE: 0.0})
    assert PAUSE in standing_rollback_rows(DEFAULTS, {PAUSE: 0})
    for row in (15.0, 30.0, True, False, "0", None):
        assert PAUSE not in standing_rollback_rows(DEFAULTS, {PAUSE: row}), row


def test_the_boot_line_did_not_name_the_pause(caplog):
    config = load_config(env={})
    on = _line(config, dict(config), {}, {}, caplog)
    assert "no new long_term entry (any contract, any side) for 15 trading minutes" in on, on
    assert f"{PAUSE}=15.0 [default]" in on, on
    assert "is not bought back for 15 trading minutes (reentry_after_profit_cooloff_minutes)" in on, on
    caplog.clear()
    off = _line({**config, PAUSE: 0.0}, dict(config), {}, {}, caplog)
    assert "no pause after a floor sale" in off and f"set {PAUSE} above 0" in off, off
    assert "is not bought back for 15 trading minutes (reentry_after_profit_cooloff_minutes)" in off, "the re-buy hold has its own window and stays"
