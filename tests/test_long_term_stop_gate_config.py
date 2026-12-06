"""LONG-TERM-STOP-COUNT (24 Nov 2026): the two keys, their ranges in all three doors, the readers of the keys, the boot line and the
guards that keep the build small. Every test is named after the mistake it prevents.

``long_term_max_stops_per_day`` (int, 0 to 10, default 0): no new ``long_term`` entry once this many ``long_term_stop`` sales have
closed lots on the Eastern day. ``long_term_pause_after_stop_min`` (float, 0 to 60, default 0.0): no new ``long_term`` entry (any
contract, any side) for this many trading minutes after the latest ``long_term_stop``. Both ship at 0, OFF on every profile: nothing
changes until the operator sets a row (the brief, ``docs/audit/research/long-term-stop-count-and-pause-2026-11-24.md``, section 5.2).
The rollback is the default.
"""
from __future__ import annotations

import ast
import logging
import math
import os
import pathlib

import pytest

from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    LONG_TERM_RANGES,
    ConfigError,
    enforce_profile,
    load_config,
    standing_rollback_rows,
)
from tbot.learning.long_term_entry_boot import report_long_term_stop_hold
from tbot.paper_trading.compute import long_term as lt
from tbot.paper_trading.risk import long_term_exits as lte
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.config_table import BOUNDS, NEVER_SHARED, validate_overlay
from tests._order_sites import assert_order_sites

COUNT = "long_term_max_stops_per_day"
PAUSE = "long_term_pause_after_stop_min"
KEYS = (COUNT, PAUSE)
ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


@pytest.fixture(autouse=True)
def _fresh_reader_memory():
    lte._STOP_GATE_REPORTED.clear()
    yield
    lte._STOP_GATE_REPORTED.clear()


# ------------------------------------------------------------------------------------------------ the shipped state
def test_the_stop_gate_ran_with_both_keys_at_their_defaults():
    """Both keys ship OFF (0), on every profile, with the types the reader and the settings table expect: a whole number and a number."""
    assert DEFAULTS[COUNT] == 0 and isinstance(DEFAULTS[COUNT], int) and not isinstance(DEFAULTS[COUNT], bool)
    assert DEFAULTS[PAUSE] == 0.0 and isinstance(DEFAULTS[PAUSE], float)
    cfg = load_config(env={})
    assert (cfg[COUNT], cfg[PAUSE]) == (0, 0.0)
    for env in ({"TBOT_PROFILE": "prod"}, {"TBOT_PROFILE": "paper"}, {"HOOD_USERNAME": "x", "HOOD_PASSWORD": "y"}):
        enforced = enforce_profile(dict(cfg), dict(env))
        assert (enforced[COUNT], enforced[PAUSE]) == (0, 0.0), env


def test_the_stop_keys_gained_a_pin_the_entry_says_they_do_not_have():
    """The entry says plainly that the keys are not locked to paper in code (`long_term` is pinned off on prod, so the gate is
    unreachable there; the safe direction of a pin on a restraining rule would be ON, and nothing is asked for). A pin dictionary that
    names them would make that sentence false."""
    import tbot.config as config

    for name in dir(config):
        value = getattr(config, name)
        if name.endswith(("_PINNED", "_ROLLBACK")) and isinstance(value, dict):
            assert not set(KEYS) & set(value), name
    assert not set(KEYS) & set(config.PROD_PINNED) and not set(KEYS) & set(config.PROD_CEILINGS)


def test_the_stop_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints():
    """The rollback is the default (0): a row at 0 equals nothing deliberate and needs no standing entry; a row at 3 or 15 is the
    operator's own and must not be reported as a rollback row to keep."""
    assert not set(KEYS) & set(standing_rollback_rows(DEFAULTS, {COUNT: 0, PAUSE: 0.0}))
    assert not set(KEYS) & set(standing_rollback_rows(DEFAULTS, {COUNT: 3, PAUSE: 15.0}))


# ------------------------------------------------------------------------------------------------ the three doors
def test_the_stop_keys_differed_between_the_three_doors():
    """The settings table, the environment and the reader's own lock are one range, declared once in `LONG_TERM_RANGES`; the count is a
    whole number from 0 to 10 and the pause a number from 0 to 60, and every door refuses what the others refuse."""
    assert LONG_TERM_RANGES[COUNT] == (0.0, 10.0) and LONG_TERM_RANGES[PAUSE] == (0.0, 60.0)
    for key in KEYS:
        assert BOUNDS[key] == LONG_TERM_RANGES[key] == lt._RANGES[key] == ENV_RANGES[key], key
        assert key not in NEVER_SHARED
    config = load_config(env={})
    for good in (0, 1, 3, 10, 3.0):
        accepted, complaints = validate_overlay({COUNT: good}, dict(config))
        assert accepted == {COUNT: int(good)} and not complaints, (good, complaints)
        assert isinstance(accepted[COUNT], int)
    for bad in (-1, 11, 10.5, 2.5, True, False, "3", None, math.nan, math.inf):
        accepted, _ = validate_overlay({COUNT: bad}, dict(config))
        assert COUNT not in accepted, bad
    for good in (0, 0.0, 5, 15.0, 60, 60.0):
        accepted, complaints = validate_overlay({PAUSE: good}, dict(config))
        assert accepted == {PAUSE: good} and not complaints, (good, complaints)
    for bad in (-0.1, 60.1, 61, True, False, "15", None, math.nan, math.inf):
        accepted, _ = validate_overlay({PAUSE: bad}, dict(config))
        assert PAUSE not in accepted, bad


def test_a_stop_count_environment_line_was_read_outside_its_range(caplog):
    """A `TBOT_*` line goes through the same range as a settings row: a value outside it is refused, said at ERROR, and the shipped
    default (0, off) is used; a whole number inside it is taken. A line that is not an integer is a ConfigError, as for every count."""
    assert load_config(env={"TBOT_LONG_TERM_MAX_STOPS_PER_DAY": "3"})[COUNT] == 3
    assert load_config(env={"TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN": "15"})[PAUSE] == 15.0
    for raw in ("11", "-1"):
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            caplog.clear()
            assert load_config(env={"TBOT_LONG_TERM_MAX_STOPS_PER_DAY": raw})[COUNT] == 0, raw
            assert "TBOT_LONG_TERM_MAX_STOPS_PER_DAY" in caplog.text, raw
    for raw in ("61", "-5"):
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            caplog.clear()
            assert load_config(env={"TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN": raw})[PAUSE] == 0.0, raw
            assert "TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN" in caplog.text, raw
    with pytest.raises(ConfigError):
        load_config(env={"TBOT_LONG_TERM_MAX_STOPS_PER_DAY": "2.5"})


def test_an_env_typo_switched_the_stop_halt_off_with_one_error_line(caplog):
    """What each REAL door does with a bad value, said exactly (review fix round, note 4; the first text said a bad value "restrains"):
    a `.env` line outside the range (33, -1, NaN) is refused with ONE ERROR line and the default 0 = OFF is used, so a typo switches the
    halt OFF; a line that is not a number at all is a ConfigError at boot; the settings table refuses a bad row with a complaint and the
    key stays at its default 0 = OFF. Only a hand-built mapping given to the reader gets the tight value."""
    for name, raw, off in (("TBOT_LONG_TERM_MAX_STOPS_PER_DAY", "33", 0), ("TBOT_LONG_TERM_MAX_STOPS_PER_DAY", "-1", 0),
                           ("TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN", "nan", 0.0), ("TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN", "99", 0.0)):
        caplog.clear()
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={name: raw})
        errors = [r for r in caplog.records if r.levelno >= logging.ERROR and name in r.getMessage()]
        assert len(errors) == 1, (name, raw, caplog.text)
        key = COUNT if "STOPS" in name else PAUSE
        assert cfg[key] == off and (lte.max_stops_per_day(cfg), lte.pause_after_stop_min(cfg)) == (0, 0.0), (name, raw)
    # a NaN is ONE ERROR and the default only for the PAUSE (a float key); for the COUNT, an int key, `nan` is "not an integer": a
    # ConfigError at boot, like `2.5` and `abc` (verifier note: the first text of the entry listed a NaN beside 33 and -1 for both keys)
    for name, raw in (("TBOT_LONG_TERM_MAX_STOPS_PER_DAY", "2.5"), ("TBOT_LONG_TERM_MAX_STOPS_PER_DAY", "abc"),
                      ("TBOT_LONG_TERM_MAX_STOPS_PER_DAY", "nan"), ("TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN", "abc")):
        with pytest.raises(ConfigError):
            load_config(env={name: raw})
    config = load_config(env={})
    for key, bad in ((COUNT, 33), (COUNT, -1), (PAUSE, 99.0), (PAUSE, float("nan"))):
        accepted, complaints = validate_overlay({key: bad}, dict(config))
        assert key not in accepted and complaints, (key, bad)
        assert (lte.max_stops_per_day({**config, **accepted}), lte.pause_after_stop_min({**config, **accepted})) == (0, 0.0)
    # the reader alone, handed a bad value by hand, reads the tight one
    assert lte.max_stops_per_day({COUNT: 33}) == 3 and lte.pause_after_stop_min({PAUSE: 99.0}) == 15.0


def test_a_nan_pause_line_was_read_as_a_free_cost(caplog):
    """The zero-default guard (`test_every_zero_cost_default_is_refused_rather_than_assumed`) asks every float key whose default is 0.0
    to be a declared sentinel. The pause's 0.0 is OFF, a restraint that is not applied, not a cost: a NaN in the environment falls back
    to it at ERROR (the same as every float key), and no fee module reads the key."""
    from tbot.broker import fees

    with caplog.at_level(logging.ERROR, logger="tbot.config"):
        cfg = load_config(env={"TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN": "nan"})
    assert cfg[PAUSE] == 0.0 and "TBOT_LONG_TERM_PAUSE_AFTER_STOP_MIN" in caplog.text
    assert PAUSE not in pathlib.Path(fees.__file__).read_text()


# ------------------------------------------------------------------------------------------------ the readers
def test_a_frozen_config_without_the_key_raised():
    """A rule frozen before these keys existed has neither key, and a frozen configuration RAISES on `.get` of a missing key: the
    readers ask `in` first, and a missing key is OFF (a replay places no live entry)."""
    old = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED and k not in KEYS}
    frozen = FrozenConfig(old)
    assert COUNT not in frozen and PAUSE not in frozen
    assert lte.max_stops_per_day(frozen) == 0
    assert lte.pause_after_stop_min(frozen) == 0.0
    assert lte.max_stops_per_day({}) == 0 and lte.pause_after_stop_min({}) == 0.0


def test_a_bad_stop_count_row_switched_the_halt_off(caplog):
    """The READER, handed a mapping that holds a value that is not a whole number from 0 to 10 (a hand-built or frozen mapping: no real
    door delivers one), reads it as the TIGHT value of the proposal (3), said once at ERROR, as the floor pause's reader does. This is a
    backstop only: through the real doors a bad value leaves the default 0 = OFF (see
    `test_an_env_typo_switched_the_stop_halt_off_with_one_error_line`)."""
    f = lte.max_stops_per_day
    assert (f({COUNT: 0}), f({COUNT: 3}), f({COUNT: 10}), f({COUNT: 4.0})) == (0, 3, 10, 4)
    with caplog.at_level(logging.ERROR):
        for bad in (-1, 11, 2.5, math.nan, math.inf, True, False, "3", None, [3]):
            assert f({COUNT: bad}) == lte.STOP_COUNT_TIGHT_VALUE == 3, bad
        assert [r for r in caplog.records if r.levelno >= logging.ERROR], "a bad value was not said"
        n = len(caplog.records)
        f({COUNT: -1})
        assert len(caplog.records) == n, "said once per value, not every cycle"


def test_a_bad_stop_pause_row_switched_the_pause_off(caplog):
    f = lte.pause_after_stop_min
    assert (f({PAUSE: 0}), f({PAUSE: 15}), f({PAUSE: 15.5}), f({PAUSE: 60})) == (0.0, 15.0, 15.5, 60.0)
    with caplog.at_level(logging.ERROR):
        for bad in (-1.0, 61.0, math.nan, math.inf, True, False, "15", None):
            assert f({PAUSE: bad}) == lte.STOP_PAUSE_TIGHT_VALUE_MIN == 15.0, bad
        assert [r for r in caplog.records if r.levelno >= logging.ERROR]


def test_the_tight_values_drifted_from_the_floor_pause():
    """The pause's tight value is the PROFIT-TURN re-buy hold's length, as the floor pause's shipped value is."""
    assert lte.STOP_PAUSE_TIGHT_VALUE_MIN == DEFAULTS["reentry_after_profit_cooloff_minutes"] == 15.0


# ------------------------------------------------------------------------------------------------ the boot line
def _line(config, built_in, rows, env, caplog):
    with caplog.at_level(logging.INFO):
        caplog.clear()
        returned = report_long_term_stop_hold(config, built_in, rows, env)
    logged = [r.getMessage() for r in caplog.records]
    assert len(returned) == 1 and returned[0] in logged
    return returned[0]


def test_the_boot_never_said_what_the_stop_gate_was_set_to(caplog):
    config = load_config(env={})
    off = _line(config, dict(config), {}, {}, caplog)
    assert off.startswith("long_term stop gate: OFF"), off
    assert f"{COUNT}=0" in off and f"{PAUSE}=0.0" in off, off
    assert "exits are never held back" in off, off
    on_cfg = {**config, COUNT: 3, PAUSE: 15.0}
    on = _line(on_cfg, dict(config), {COUNT: 3, PAUSE: 15.0}, {}, caplog)
    assert on.startswith("long_term stop gate: ON"), on
    assert "3 stop" in on and "15 trading minutes" in on, on
    assert "settings row" in on, on                       # the source of each value
    assert "set both rows to 0" in on and "restart" in on, on
    assert "exits are never held back" in on, on
    count_only = _line({**config, COUNT: 3}, dict(config), {COUNT: 3}, {}, caplog)
    assert count_only.startswith("long_term stop gate: ON") and "no pause after a stop" in count_only, count_only


def test_the_stop_boot_line_was_not_called_by_the_build():
    """A report that nothing calls is not a feature: `app.build` calls it beside the other `long_term` boot lines."""
    app = ast.parse((SRC / "app.py").read_text())
    calls = [n for n in ast.walk(app) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
             and n.func.id == "report_long_term_stop_hold"]
    assert calls, "report_long_term_stop_hold is never called in app.py"


def test_the_stop_boot_line_raised_and_stopped_the_boot(caplog):
    """The report runs inside `build`: whatever it is given, it logs and returns, and never raises."""
    with caplog.at_level(logging.ERROR):
        assert report_long_term_stop_hold(object(), {}, {}, None) == []              # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------------ the build stays small
def test_the_stop_gate_build_added_an_order_site():
    """No order site in the engine or the application: `broker.submit(` 3 and `OrderIntent(` 2 in `engine.py`, 0 and 4 in `app.py`."""
    engine, app = (SRC / "engine.py").read_text(), (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)


def test_the_stop_keys_were_read_by_a_rule_or_the_replay():
    """The brief's option A: no risk rule (R23), no field of `AccountState`, nothing in the replay or the rule loop's freeze reads the
    keys. A later reader needs its own entry."""
    for path in ("risk/rules.py", "risk/order.py", "research/intraday_exit_replay.py",
                 "shadow_learning/rules/research/replay.py", "shadow_learning/rules/interpret.py"):
        text = (SRC / path).read_text()
        assert COUNT not in text and PAUSE not in text, path
