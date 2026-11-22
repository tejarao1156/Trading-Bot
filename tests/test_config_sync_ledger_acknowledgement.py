"""W3-REVIEW R3-4 (21 Nov 2026), S-C11 again, named after the mistake: a settings row that the daily review's applier wrote
differs from the built-in default, so `config_sync.apply_overlay` logged it at WARNING with "Clear it with ..." on every
cycle (about 305 lines a day for each row; `ACKNOWLEDGED_SHADOW_ROWS` is code, and a daily process cannot edit code), and a
bare `config_sync --apply` would have cleared it.

The fix is data. A row is deliberate when the change ledger (`<data_dir>/change_ledger.jsonl`) holds a `written` or `live`
row at EXACTLY this value and type, and the strategy's mode is `shadow` in every source. Read only, never raises.
"""
from __future__ import annotations

import datetime as dt
import logging
import os

import pytest

from tbot.config import ENV_OVERRIDES, REAL_MONEY_VENUES, load_config
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, describe, drift
from tbot.storage.config_table import validate_overlay

REAL_CHANGE_LEDGER_DOOR = True          # tests/conftest.py replaces the door with a stub unless a module says this
AT = dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET)
KEY = "macd_rsi_rsi_low"
CID = "2026-11-23-macd_rsi-macd_rsi_rsi_low-1"


@pytest.fixture(autouse=True)
def _fresh_process_memory(monkeypatch):
    config_sync._NAMED_ONCE.clear()
    for name in ENV_OVERRIDES:
        monkeypatch.setenv(name, "")
    prefixes = tuple(prefix for venue in REAL_MONEY_VENUES.values() for prefix in venue)
    for name in [n for n in os.environ if n.startswith(prefixes)]:
        monkeypatch.setenv(name, "")
    yield
    config_sync._NAMED_ONCE.clear()


_EVENTS = {"planned": ("planned",), "written": ("planned", "written"), "live": ("planned", "written", "live"),
           "abandoned": ("planned", "abandoned")}


def _write(tmp_path, *, key=KEY, strategy="macd_rsi", new=42.1, old=44.3, state="written", cid=CID, kind="setting"):
    ledger.append_change(tmp_path, {
        "change_id": cid, "kind": kind, "strategy": strategy, "key": key, "old": old, "new": new, "intent": "tighter",
        "looser_sign": 1, "condition": "test", "reason": "test", "expected_effect": "test",
        "check_after_sessions": 1, "rollback": "test", "evidence": {}, "proposed_at": AT, "by": "daily_rule_review",
        "day": "2026-11-23"})
    for event in _EVENTS[state]:
        ledger.append_event(tmp_path, cid, event, AT)


def _log(caplog, level):
    return [r.getMessage() for r in caplog.records if r.levelno == level and r.name.endswith("config_sync")]


def _overlay(base, **rows):
    accepted, complaints = validate_overlay(dict(rows), base)
    assert not complaints, complaints
    return accepted


def test_a_daily_row_warned_every_cycle(tmp_path, caplog):
    _write(tmp_path)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    rows = _overlay(base, **{KEY: 42.1})
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, rows, env={"TBOT_DATA_DIR": str(tmp_path)})
        apply_overlay(base, rows, env={"TBOT_DATA_DIR": str(tmp_path)})
    assert not [ln for ln in _log(caplog, logging.WARNING) if ln.startswith(f"{KEY}:")], "a ledger row was warned about"
    named = [ln for ln in _log(caplog, logging.INFO) if ln.startswith(f"{KEY}:")]
    assert len(named) == 1, "named once per process, not once per cycle"
    assert CID in named[0] and "Nothing to clear" in named[0] and "Clear it with" not in named[0]


@pytest.mark.parametrize("state", ["planned", "abandoned"])
def test_a_row_with_a_planned_or_abandoned_ledger_entry_was_called_deliberate(tmp_path, caplog, state):
    _write(tmp_path, state=state)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, _overlay(base, **{KEY: 42.1}), env={"TBOT_DATA_DIR": str(tmp_path)})
    assert any(ln.startswith(f"{KEY}:") and "Clear it with" in ln for ln in _log(caplog, logging.WARNING))


def test_the_same_key_at_another_value_was_called_deliberate(tmp_path, caplog):
    _write(tmp_path)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, _overlay(base, **{KEY: 40.0}), env={"TBOT_DATA_DIR": str(tmp_path)})
    assert any(ln.startswith(f"{KEY}:") and "Clear it with" in ln for ln in _log(caplog, logging.WARNING))


def test_a_value_of_another_type_was_called_deliberate(tmp_path, caplog):
    _write(tmp_path, key="macd_rsi_cooloff_min", new=7.0, old=0.0)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    assert config_sync._ledgered(base, {"macd_rsi_cooloff_min": 7}, {"macd_rsi_cooloff_min": (7, 15.0)}) == {}
    assert "macd_rsi_cooloff_min" in config_sync._ledgered(
        base, {"macd_rsi_cooloff_min": 7.0}, {"macd_rsi_cooloff_min": (7.0, 15.0)})


def test_the_ledger_acknowledgement_reached_a_non_shadow_strategy(tmp_path, caplog):
    """A strategy promoted to act is paper: its stepped dials drive real orders and must come back into view."""
    _write(tmp_path)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    rows = {KEY: 42.1, "macd_rsi_mode": "act"}
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, _overlay(base, **rows), env={"TBOT_DATA_DIR": str(tmp_path)})
    assert any(ln.startswith(f"{KEY}:") and "Clear it with" in ln for ln in _log(caplog, logging.WARNING))
    assert config_sync._ledgered(base, {KEY: 42.1}, {KEY: (42.1, 30.0)}), "shadow in every source stays acknowledged"


def test_a_long_term_or_unknown_strategy_row_was_acknowledged_by_the_ledger(tmp_path):
    # the writer now refuses this row (fix round S2); a person editing the file can still write it, and the door must not trust it
    stamp = AT.astimezone(dt.UTC).isoformat()
    lines = [{"type": "change", "change_id": "x-lt", "kind": "setting", "strategy": "long_term", "key": "long_term_stop_fraction",
              "old": 0.2, "new": 0.25, "intent": "tighter", "reason": "t", "expected_effect": "t", "rollback": "t",
              "proposed_at": stamp, "by": "daily_rule_review", "day": "2026-11-23", "evidence": {}, "schema": 1}]
    lines += [{"type": "event", "change_id": "x-lt", "event": e, "at": stamp, "detail": {}} for e in ("planned", "written")]
    import json
    with (tmp_path / "change_ledger.jsonl").open("a", encoding="utf-8") as handle:
        handle.writelines(json.dumps(line) + "\n" for line in lines)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    assert config_sync._ledgered(base, {"long_term_stop_fraction": 0.25},
                                 {"long_term_stop_fraction": (0.25, 0.2)}) == {}


def test_a_hand_or_auto_row_in_the_ledger_hid_a_stale_row(tmp_path):
    """Only the applier's own `setting` rows and the dated seeds of the operator's decisions (`retro`) acknowledge a row."""
    _write(tmp_path, kind="hand")
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    assert config_sync._ledgered(base, {KEY: 42.1}, {KEY: (42.1, 30.0)}) == {}


def test_describe_called_a_ledger_row_stale():
    base = load_config({})
    row = type("Ack", (), {"change_id": CID, "strategy": "macd_rsi", "proposed_day": "2026-11-23", "value": 42.1,
                           "state": "written", "kind": "setting"})()
    lines = describe(drift(base, {KEY: 42.1}), ledgered={KEY: row})
    assert len(lines) == 1 and "Clear it with" not in lines[0] and CID in lines[0] and "Nothing to clear" in lines[0]


def test_a_bare_apply_cleared_a_ledger_row(tmp_path, monkeypatch, capsys):
    """`config_sync --apply` with no names deletes every drifting row except the deliberate ones; a ledger row is one."""
    from tests.test_config_sync import _Rows, _Table

    _write(tmp_path)
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    mirror = _Rows({KEY: 42.1})
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay={KEY: 42.1})
    out = capsys.readouterr().out
    assert mirror.deleted == [], "a bare --apply cleared a row the daily review wrote"
    assert code == 0, out
    assert "Nothing to clear" in out and CID in out


def test_the_note_told_him_to_edit_the_code_list_for_a_ledger_row(tmp_path, caplog):
    """`macd_rsi_rsi_low` is also in `ACKNOWLEDGED_SHADOW_ROWS` (44.3). A ledger row at another value is covered by the ledger:
    no INFO "update ACKNOWLEDGED_SHADOW_ROWS in the same change" is logged for it."""
    _write(tmp_path)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, _overlay(base, **{KEY: 42.1}), env={"TBOT_DATA_DIR": str(tmp_path)})
    assert not [ln for ln in _log(caplog, logging.INFO) if "ACKNOWLEDGED_SHADOW_ROWS" in ln and KEY in ln]
