"""L3, L4, L5 and L10 of the G4 review (20 Nov 2026), named after the mistakes.

S-C11 moved ten deliberate settings rows from a WARNING to INFO, but:

* the INFO sentence was the generic one for a documented rollback of the paper override
  (CLAUDE.md section 4), false for all ten, and the dated reasons in ``ACKNOWLEDGED_SHADOW_ROWS``
  never reached the log (L3);
* the lines still repeated on every gate read (``refresh_overlay`` through
  ``Engine.promoted_strategies``), not once per boot (L3);
* the reasons said "a shadow strategy, never an order", and the row stayed "deliberate, nothing to
  clear" if ``macd_rsi_mode`` or ``signal_desk_mode`` was flipped to ``act`` (L5);
* an entry whose row was later tuned to another value dropped back to a WARNING that said "Clear
  it with ...", with no word that the list had rotted (L4);
* nothing tested the ten rows on a prod profile (L10).

The reasons come from ``tbot.config`` itself; no sentence is typed into a test.
"""
from __future__ import annotations

import logging

import pytest

from tbot.config import (
    ACKNOWLEDGED_SHADOW_ROWS,
    DEFAULTS,
    PROD_PINNED,
    acknowledged_shadow_rows,
    acknowledgement_notes,
    load_config,
    standing_rollback_rows,
)
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, describe, drift
from tbot.storage.config_table import validate_overlay

ROWS = {key: value for key, (value, _why) in ACKNOWLEDGED_SHADOW_ROWS.items()}
SHADOW_DIALS = [k for k in ROWS if k.startswith(("macd_rsi_", "signal_desk_"))]
MODE_OF = {"macd_rsi_": "macd_rsi_mode", "signal_desk_": "signal_desk_mode"}


@pytest.fixture(autouse=True)
def _fresh_process_memory():
    """The once-per-boot memory is per process; each test is its own boot."""
    config_sync._NAMED_ONCE.clear()
    yield
    config_sync._NAMED_ONCE.clear()


def _lines(caplog, level):
    return [r.getMessage() for r in caplog.records
            if r.levelno == level and r.name.endswith("config_sync")]


def _overlay(rows, tmp_path, env=None):
    env = {**(env or {}), "TBOT_DATA_DIR": str(tmp_path)}
    base = load_config(env)
    accepted, _ = validate_overlay(dict(rows), base)
    return apply_overlay(base, accepted, env=env)


def test_the_ten_info_lines_said_a_false_sentence():
    """L3: the sentence is the acknowledged reason, never the rollback one."""
    base = load_config({})
    lines = describe(drift(base, ROWS), deliberate=standing_rollback_rows(base, ROWS))
    assert len(lines) == 10
    for line in lines:
        key = line.split(":", 1)[0]
        assert ACKNOWLEDGED_SHADOW_ROWS[key][1] in line, f"the dated reason never reached: {line}"
        assert "documented rollback" not in line and "paper override" not in line, line
        assert "Nothing to clear" in line and "Clear it with" not in line, line


def test_a_documented_rollback_row_still_gets_the_rollback_sentence():
    """The new branch is for the ten only: a real rollback row keeps its own sentence."""
    base = load_config({})
    rows = {"quick_profit_enabled": False}
    line = describe(drift(base, rows), deliberate=standing_rollback_rows(base, rows))[0]
    assert "documented rollback of the paper override" in line


def test_a_reason_claimed_never_an_order_while_the_mode_could_be_act():
    for key, (_value, why) in ACKNOWLEDGED_SHADOW_ROWS.items():
        assert "never an order" not in why, key


def test_the_ten_lines_repeated_on_every_gate_read(caplog, tmp_path):
    """L3: once per boot. Five gate reads give each of the ten lines once."""
    with caplog.at_level(logging.DEBUG):
        for _ in range(5):
            _overlay(ROWS, tmp_path)
    info = _lines(caplog, logging.INFO)
    for key in ROWS:
        assert sum(1 for ln in info if ln.startswith(f"{key}:")) == 1, key
    assert not [ln for ln in _lines(caplog, logging.WARNING) if ln.split(":")[0] in ROWS]


def test_a_row_that_changed_value_is_named_again(caplog, tmp_path):
    with caplog.at_level(logging.DEBUG):
        _overlay({"macd_rsi_rsi_low": 44.3}, tmp_path)
        _overlay({"macd_rsi_rsi_low": 44.3}, tmp_path)
        _overlay({"macd_rsi_rsi_low": 40.0}, tmp_path)
    warned = [ln for ln in _lines(caplog, logging.WARNING) if ln.startswith("macd_rsi_rsi_low:")]
    assert len(warned) == 1 and "Clear it with" in warned[0], "a tuned row is a stale row again"


def test_a_deliberate_row_that_changed_value_was_not_named_again_at_info(caplog, tmp_path):
    """G4 verifier note 6 (21 Nov 2026). The test above pins the WARNING path (a tuned row is a stale
    row again). The once-per-boot memory is keyed by ``(kind, key, value)``, and a memory keyed by the
    key alone passed every test, because none of the ten rows can change value and stay at INFO.
    ``chart_gate_mode`` can: any legal mode that is not the built-in default is a kept row
    (``standing_rollback_rows`` keeps it at "veto" and at "off"), so a second value is a different
    deliberate row, named again once, and never a warning."""
    key = "chart_gate_mode"
    assert DEFAULTS[key] not in ("veto", "off"), "the premise: both values differ from the default"
    with caplog.at_level(logging.DEBUG):
        _overlay({key: "veto"}, tmp_path)
        _overlay({key: "veto"}, tmp_path)
        after_one_value = [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{key}:")]
        _overlay({key: "off"}, tmp_path)
        _overlay({key: "off"}, tmp_path)
    named = [ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{key}:")]
    assert len(after_one_value) == 1, "the same value was named on every read, not once per boot"
    assert len(named) == 2, (
        "a row whose value changed is a different row and is named again: the memory was keyed by "
        f"the key alone ({named})")
    assert named[0] != named[1], "the two lines must name their own values"
    assert not [ln for ln in _lines(caplog, logging.WARNING) if ln.startswith(f"{key}:")], (
        "a kept row at another legal value was warned about as stale")


@pytest.mark.parametrize("key", SHADOW_DIALS)
@pytest.mark.parametrize("mode", ["act", "off", "Shadow"])
def test_a_shadow_dial_stayed_deliberate_when_its_strategy_was_set_to_act(key, mode):
    """L5: flipping the strategy out of shadow brings the row back into view."""
    mode_key = next(v for p, v in MODE_OF.items() if key.startswith(p))
    base = load_config({})
    rows = {key: ROWS[key], mode_key: mode}
    assert key not in acknowledged_shadow_rows(rows, base)
    assert key not in standing_rollback_rows(base, rows)


@pytest.mark.parametrize("key", SHADOW_DIALS)
def test_a_shadow_dial_is_deliberate_while_its_strategy_is_shadow(key):
    mode_key = next(v for p, v in MODE_OF.items() if key.startswith(p))
    base = load_config({})
    assert base[mode_key] == "shadow", "the premise: the shipped mode is shadow"
    assert key in acknowledged_shadow_rows({key: ROWS[key]}, base)
    assert key in acknowledged_shadow_rows({key: ROWS[key], mode_key: "shadow"}, base)


def test_a_mode_set_by_the_environment_to_act_also_withdraws_the_acknowledgement():
    base = load_config({"TBOT_MACD_RSI_MODE": "act"})
    assert base["macd_rsi_mode"] == "act"
    assert "macd_rsi_rsi_low" not in acknowledged_shadow_rows({"macd_rsi_rsi_low": 44.3}, base)


def test_the_news_and_what_if_rows_do_not_depend_on_a_mode():
    base = load_config({})
    for key in ("news_cluster_enabled", "shadow_confidence_refusal_max_rows_per_day"):
        assert key in acknowledged_shadow_rows({key: ROWS[key]}, base)


def test_a_rotted_entry_was_not_visible(caplog, tmp_path):
    """L4: one INFO line names the entry that no longer matches, once per boot."""
    with caplog.at_level(logging.DEBUG):
        _overlay({"macd_rsi_rsi_low": 40.0}, tmp_path)
        _overlay({"macd_rsi_rsi_low": 40.0}, tmp_path)
    notes = [ln for ln in _lines(caplog, logging.INFO) if "ACKNOWLEDGED_SHADOW_ROWS" in ln]
    assert len(notes) == 1, notes
    assert "macd_rsi_rsi_low" in notes[0] and "40.0" in notes[0] and "44.3" in notes[0], notes[0]


def test_a_mode_withdrawal_is_named_too(caplog, tmp_path):
    with caplog.at_level(logging.DEBUG):
        _overlay({"macd_rsi_rsi_low": 44.3, "macd_rsi_mode": "act"}, tmp_path)
    notes = [ln for ln in _lines(caplog, logging.INFO) if "ACKNOWLEDGED_SHADOW_ROWS" in ln]
    assert len(notes) == 1 and "macd_rsi_mode" in notes[0], notes
    assert any(ln.startswith("macd_rsi_rsi_low:") and "Clear it with" in ln
               for ln in _lines(caplog, logging.WARNING)), "the row must be back as a warning"


def test_a_key_not_in_the_table_is_not_a_rotted_entry():
    assert acknowledgement_notes({}, load_config({})) == {}
    assert acknowledgement_notes({"macd_rsi_rsi_low": 44.3}, load_config({})) == {}


# --------------------------------------------------------------------------- L10: a prod profile
PROD_ENV = {"TBOT_PROFILE": "prod"}


def test_the_ten_rows_on_a_prod_profile_are_kept_and_the_pin_still_wins(caplog, tmp_path):
    """The acknowledgement is profile-blind, like every other kept row (a prod-host ``--apply``
    must not delete the paper host's rows from the shared table); it changes no value, so the
    pinned key still runs its pin."""
    base = load_config(PROD_ENV)
    assert set(ROWS) <= standing_rollback_rows(base, ROWS) | {
        k for k in ROWS if k in acknowledged_shadow_rows(ROWS, base)}
    with caplog.at_level(logging.DEBUG):
        merged = _overlay(ROWS, tmp_path, env=PROD_ENV)
    for key in set(ROWS) & set(PROD_PINNED):
        assert merged[key] == PROD_PINNED[key], key
    info = " | ".join(_lines(caplog, logging.INFO))
    for key in ROWS:
        assert f"{key}:" in info, f"{key} was not named at INFO on a prod profile"


def test_every_acknowledged_default_differs_still():
    for key, (value, _why) in ACKNOWLEDGED_SHADOW_ROWS.items():
        assert value != DEFAULTS[key]
