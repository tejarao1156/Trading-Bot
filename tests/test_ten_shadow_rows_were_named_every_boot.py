"""S-C11 (gap hunt, 20 Nov 2026; GA-B2 of 19 Nov), named after the mistake: ten settings rows that
differ from the built-in default on purpose (the 18 Nov 14:19 ET lenient shadow rules, the 400-row
what-if ceiling, the news switch) were warned about as stale, with "Clear it with ...", on every
cycle: about 305 WARNING lines a day each, 53% of all WARNING lines. A real warning was lost in
them, and an agent that followed the advice would have cleared a deliberate row.

A row is acknowledged while it holds exactly the value in ``config.ACKNOWLEDGED_SHADOW_ROWS``. It is
then named at INFO as kept on purpose (``config_sync.apply_overlay`` already does this for a
standing rollback row), never told to be cleared, and left alone by a bare ``--apply``. The same
key at another value is a different decision and is warned about as before.
"""
from __future__ import annotations

import logging

import pytest

from tbot.config import (
    ACKNOWLEDGED_SHADOW_ROWS,
    DEFAULTS,
    acknowledged_shadow_rows,
    load_config,
    standing_rollback_rows,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, describe, drift
from tbot.storage.config_table import validate_overlay

ROWS = {key: value for key, (value, _why) in ACKNOWLEDGED_SHADOW_ROWS.items()}


@pytest.fixture(autouse=True)
def _fresh_process_memory():
    """A deliberate row is named once per process; each test here is its own boot."""
    config_sync._NAMED_ONCE.clear()
    yield
    config_sync._NAMED_ONCE.clear()


def _log_lines(caplog, level):
    return [r.getMessage() for r in caplog.records
            if r.levelno == level and r.name.endswith("config_sync")]


def test_ten_shadow_rows_were_named_every_boot(caplog, tmp_path):
    """Ten rows were WARNING on every call (every cycle). Now none is, and each is said once per
    call at INFO as deliberate."""
    assert len(ROWS) == 10
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    base = load_config(env)
    accepted, complaints = validate_overlay(dict(ROWS), base)
    assert not complaints and set(accepted) == set(ROWS), "every acknowledged row must be valid"
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, accepted, env=env)
    warnings = " | ".join(_log_lines(caplog, logging.WARNING))
    for key in ROWS:
        assert key not in warnings, f"{key} was still warned about as stale"
    info = _log_lines(caplog, logging.INFO)
    for key in ROWS:
        line = next((ln for ln in info if ln.startswith(f"{key}:")), None)
        assert line is not None, f"{key} was not named at INFO"
        assert "Nothing to clear" in line, line
        assert "Clear it with" not in line, "a deliberate row was told to be cleared"


def test_an_acknowledged_row_was_told_to_be_cleared():
    base = load_config({})
    drifted = drift(base, ROWS)
    assert len(drifted) == 10, "every acknowledged value must differ from the built-in default"
    lines = describe(drifted, deliberate=standing_rollback_rows(base, ROWS))
    assert len(lines) == 10
    assert not [ln for ln in lines if "Clear it with" in ln]


def test_a_bare_apply_cleared_a_deliberate_shadow_row():
    """``standing_rollback_rows`` is what a bare ``config_sync --apply`` leaves alone."""
    assert set(ROWS) <= standing_rollback_rows(load_config({}), ROWS)


def test_the_same_key_at_another_value_is_still_a_stale_warning(caplog, tmp_path):
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    base = load_config(env)
    other = {"macd_rsi_rsi_low": 40.0}              # not the acknowledged 44.3 (45.0 until 21 Nov 2026, 19:00:26 ET)
    assert "macd_rsi_rsi_low" not in acknowledged_shadow_rows(other)
    accepted, _ = validate_overlay(dict(other), base)
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, accepted, env=env)
    assert any(ln.startswith("macd_rsi_rsi_low:") and "Clear it with" in ln
               for ln in _log_lines(caplog, logging.WARNING))


@pytest.mark.parametrize("wrong", [(45, "int"), (True, "bool")])
def test_a_value_of_another_type_is_not_the_acknowledged_one(wrong):
    value, _ = wrong
    assert "macd_rsi_rsi_low" not in acknowledged_shadow_rows({"macd_rsi_rsi_low": value})
    assert "news_cluster_enabled" not in acknowledged_shadow_rows({"news_cluster_enabled": 0})


def test_an_int_equal_to_an_acknowledged_float_was_acknowledged():
    """``55 == 55.0`` in Python. The 44.3 of ``macd_rsi_rsi_low`` has no int that equals it, so the int case above
    no longer shows the type check by itself (join fix B, 21 Nov 2026); this one does, on a key whose acknowledged
    value is a whole float."""
    assert ROWS["macd_rsi_rsi_high"] == 55
    assert "macd_rsi_rsi_high" not in acknowledged_shadow_rows({"macd_rsi_rsi_high": 55})
    assert "macd_rsi_rsi_high" in acknowledged_shadow_rows({"macd_rsi_rsi_high": 55.0})


def test_the_rsi_low_row_moved_to_44_3_on_his_yes_and_45_is_stale_again():
    """21 Nov 2026, 19:00:26 ET: "Okay, I approve 1. For the second question, I didn't understand it. and 12.
    Okay, you can do it." His line 12 moved ``macd_rsi_rsi_low`` from 45 to 44.3. The table says so with the
    words and the time, the new value is a valid setting inside its bounds, and a row still at 45 is not
    acknowledged any more (it is a stale row to the boot until ``config_sync --set macd_rsi_rsi_low 44.3``)."""
    from tbot.storage.config_table import BOUNDS

    value, reason = ACKNOWLEDGED_SHADOW_ROWS["macd_rsi_rsi_low"]
    assert value == 44.3 and type(value) is float
    assert "21 Nov 2026" in reason and "19:00:26 ET" in reason
    assert "Okay, I approve 1." in reason and "Okay, you can do it." in reason
    low, high = BOUNDS["macd_rsi_rsi_low"]
    assert low <= value <= high
    base = load_config({})
    assert "macd_rsi_rsi_low" in acknowledged_shadow_rows({"macd_rsi_rsi_low": 44.3}, base)
    assert "macd_rsi_rsi_low" not in acknowledged_shadow_rows({"macd_rsi_rsi_low": 45.0}, base)


def test_every_acknowledged_key_is_a_real_setting_with_a_different_default_and_a_reason():
    for key, (value, why) in ACKNOWLEDGED_SHADOW_ROWS.items():
        assert key in DEFAULTS, f"{key} is not a setting"
        assert value != DEFAULTS[key], f"{key} equals its default: nothing to acknowledge"
        assert type(value) is type(DEFAULTS[key]), key
        assert len(why) > 40, f"{key} has no real reason"


def test_a_prod_pinned_key_is_not_acknowledged_away_from_its_pin():
    """The acknowledgement changes no value: the prod pin still wins over the row."""
    from tbot.config import PROD_PINNED, enforce_profile

    merged = enforce_profile({**load_config({"TBOT_PROFILE": "prod"}), **ROWS},
                             {"TBOT_PROFILE": "prod"})
    for key in set(ROWS) & set(PROD_PINNED):
        assert merged[key] == PROD_PINNED[key], key
