"""W3-REVIEW fix round (22 Nov 2026): a ledger row that names a strategy or a key it should not.

`REVIEW.md` S1 and S2. The change ledger is a text file on disk. A row edited by hand, or written by a later session through
`append_change`, can name any strategy and any key. Three places trusted it:

* the applier checked the MODE of the strategy the row NAMES, not of the strategy that OWNS the key (a drive key labelled
  `macd_rsi` passed while `opening_drive_mode` was `act`: a paper strategy changed by a shadow tool);
* the bot-side door (`config_sync`) acknowledged ANY key a `retro` row named (`max_trades_per_day`, `learning_act_threshold`):
  a stale paper risk row made invisible by a local text file, inside the bot's own settings path;
* the ledger writer validated no key and no strategy.

Rows are written to the file directly here, as the person who forges one would: the writer now refuses them.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import json
import logging
import os
from pathlib import Path

import pytest

from tbot.config import ENV_OVERRIDES, REAL_MONEY_VENUES, load_config
from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET
from tbot.ops import change_ledger as ledger
from tbot.research import eod_review as er
from tbot.research import rule_review as rr
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tests.test_config_sync_ledger_acknowledgement import _log, _overlay

REAL_CHANGE_LEDGER_DOOR = True          # tests/conftest.py replaces the door with a stub unless a module says this
ROOT = Path(__file__).resolve().parents[1]
AFTER_CLOSE = dt.datetime(2026, 11, 23, 17, 20, tzinfo=ET)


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


def _raw(path: Path, *lines: dict) -> None:
    with (path / door.LEDGER_NAME).open("a", encoding="utf-8") as handle:
        for line in lines:
            handle.write(json.dumps(line, sort_keys=True) + "\n")


def _forge(path: Path, *, cid, key, strategy, old, new, kind="retro", intent="looser", state="written", approved=False):
    stamp = AFTER_CLOSE.astimezone(dt.UTC).isoformat()
    _raw(path, {"type": "change", "change_id": cid, "kind": kind, "strategy": strategy, "key": key, "old": old, "new": new,
                "intent": intent, "reason": "forged", "expected_effect": "x", "rollback": "x", "proposed_at": stamp,
                "by": "operator", "day": "2026-11-23", "evidence": {}, "schema": 1})
    for event in {"proposed": (), "planned": ("planned",), "written": ("planned", "written")}[state]:
        _raw(path, {"type": "event", "change_id": cid, "event": event, "at": stamp, "detail": {}})
    if approved:                       # his approval of the day's list (DR-LEARN fix round 1), as `approve_shadow_steps.py` writes it
        _raw(path, {"type": "event", "change_id": cid, "event": "note", "at": stamp,
                    "detail": {"note": "approved", "approved": True, "words": "go ahead", "by": "operator", "list_day": "2026-11-23"}})


# ------------------------------------------------------------------------------------------------------ S1: the applier
def _script():
    spec = importlib.util.spec_from_file_location("apply_shadow_step_fix_round", ROOT / "scripts" / "apply_shadow_step.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Runner:
    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(list(args))
        return 0, ("dry run: nothing was written." if "--dry-run" in args else "wrote 1 settings row(s) in one transaction and read them back.")


def _apply(tmp_path, cid, table, capsys):
    runner = Runner()
    code = _script().main([cid, "--data-dir", str(tmp_path)], now=AFTER_CLOSE, env={}, rows_reader=lambda: (dict(table), None),
                          runner=runner)
    return code, runner, capsys.readouterr().out


def test_the_applier_checked_the_mode_of_the_strategy_the_row_names(tmp_path, capsys):
    """S1: the drive's trigger labelled `macd_rsi` while `opening_drive_mode` is `act` (the drive is a PAPER strategy)."""
    new = er.next_value("opening_drive_move_threshold", 0.0015, "looser")
    cid = "2026-11-23-macd_rsi-opening_drive_move_threshold-1"
    _forge(tmp_path, cid=cid, key="opening_drive_move_threshold", strategy="macd_rsi", old=0.0015, new=new, kind="setting",
           state="proposed")
    table = {"opening_drive_mode": "act", "macd_rsi_mode": "shadow", "signal_desk_mode": "shadow", "opening_drive_move_threshold": 0.0015}
    code, runner, out = _apply(tmp_path, cid, table, capsys)
    assert code == 3 and runner.calls == [], out
    assert "belongs to" in out, out
    assert door.read_ledger(tmp_path).rows[0].state == "proposed", "nothing was planned"


def test_the_applier_still_applies_an_honest_row(tmp_path, capsys):
    new = er.next_value("opening_drive_move_threshold", 0.0015, "looser")
    cid = "2026-11-23-opening_drive-opening_drive_move_threshold-1"
    _forge(tmp_path, cid=cid, key="opening_drive_move_threshold", strategy="opening_drive", old=0.0015, new=new, kind="setting",
           state="proposed", approved=True)
    table = {"opening_drive_mode": "shadow", "macd_rsi_mode": "shadow", "signal_desk_mode": "shadow", "opening_drive_move_threshold": 0.0015}
    code, runner, out = _apply(tmp_path, cid, table, capsys)
    assert code == 0 and any("--set" in c for c in runner.calls), out


# ------------------------------------------------------------------------------------------------------ S2: the bot-side door
@pytest.mark.parametrize("key,strategy,new,extra", [
    ("max_trades_per_day", "macd_rsi", 40, {}),
    ("learning_act_threshold", "signal_desk", 0.5, {}),
    ("opening_drive_move_threshold", "macd_rsi", 0.004, {"opening_drive_mode": "act"}),
])
def test_a_forged_retro_row_hid_a_paper_setting_from_the_bot(tmp_path, caplog, key, strategy, new, extra):
    """S2: each of these was "a deliberate setting ... Nothing to clear": named once at INFO instead of a WARNING every cycle, and
    kept by a bare `config_sync --apply`."""
    _forge(tmp_path, cid=f"forged-{key}", key=key, strategy=strategy, old=load_config({})[key], new=new)
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    rows = _overlay(base, **{key: new, **extra})
    with caplog.at_level(logging.DEBUG):
        apply_overlay(base, rows, env={"TBOT_DATA_DIR": str(tmp_path)})
    warned = [ln for ln in _log(caplog, logging.WARNING) if ln.startswith(f"{key}:")]
    assert warned, f"{key}: a forged ledger row made a stale row deliberate"
    assert key not in config_sync._ledgered(base, rows, config_sync.drift(base, rows))


def test_a_stepped_shadow_key_is_still_acknowledged(tmp_path, caplog):
    """The honest path is unchanged: a tunable key of a shadow strategy, at the row's value, with its own strategy in shadow."""
    cid = "2026-11-23-macd_rsi-macd_rsi_rsi_low-1"
    _forge(tmp_path, cid=cid, key="macd_rsi_rsi_low", strategy="macd_rsi", old=44.3, new=42.1, kind="setting")
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    rows = _overlay(base, macd_rsi_rsi_low=42.1)
    assert "macd_rsi_rsi_low" in config_sync._ledgered(base, rows, config_sync.drift(base, rows))


def test_a_row_naming_another_strategy_for_a_shadow_key_was_acknowledged(tmp_path):
    """S2: the strategy is taken from the KEY (the tuner's own table), never from the row."""
    _forge(tmp_path, cid="forged-label", key="macd_rsi_rsi_low", strategy="signal_desk", old=44.3, new=42.1, kind="setting")
    base = load_config({"TBOT_DATA_DIR": str(tmp_path)})
    rows = _overlay(base, macd_rsi_rsi_low=42.1)
    assert "macd_rsi_rsi_low" not in config_sync._ledgered(base, rows, config_sync.drift(base, rows))


# ------------------------------------------------------------------------------------------------------ S2: the writer
def _change(**over):
    base = {"change_id": "x-1", "kind": "setting", "strategy": "signal_desk", "key": "signal_desk_macd_cross_floor", "old": 0.2,
            "new": 0.214, "intent": "looser", "reason": "t", "expected_effect": "t", "rollback": "t", "proposed_at": AFTER_CLOSE,
            "by": "daily_rule_review", "day": "2026-11-23"}
    return {**base, **over}


@pytest.mark.parametrize("over", [
    {"kind": "retro", "key": "max_trades_per_day", "strategy": "macd_rsi", "old": 15, "new": 40},
    {"kind": "retro", "key": "learning_act_threshold", "strategy": "signal_desk", "old": 0.33, "new": 0.05},
    {"kind": "setting", "key": "long_term_stop_fraction", "strategy": "long_term", "old": 0.2, "new": 0.25},
    {"kind": "setting", "key": "macd_rsi_enabled", "strategy": "macd_rsi", "old": True, "new": False},
    {"kind": "setting", "key": "opening_drive_move_threshold", "strategy": "macd_rsi", "old": 0.0015, "new": 0.00135},
])
def test_the_ledger_writer_accepted_a_row_for_a_key_the_review_may_not_move(tmp_path, over):
    with pytest.raises(ledger.LedgerError):
        ledger.append_change(tmp_path, _change(**over))
    assert not (tmp_path / door.LEDGER_NAME).exists(), "nothing was written"


def test_the_ledger_writer_still_takes_every_seed_and_a_real_step(tmp_path):
    for seed in rr.SEED_CHANGES:
        ledger.append_change(tmp_path, seed)
    assert ledger.append_change(tmp_path, _change()) is True
    # a hand row records what happened: it may name any watched key, even a mode key
    assert ledger.append_change(tmp_path, _change(change_id="hand-1", kind="hand", key="signal_desk_mode", old="shadow", new="act",
                                                  intent="operator")) is True


def test_the_shared_key_table_was_widened_in_one_place():
    """The door's table (read by the writer and by `config_sync`) is a copy of the review's allow-list: equal, key for key and owner for
    owner. Widening the allow-list is a named change in both places, and this test fails until both agree."""
    assert {key: er.shadow_key_owner(key) for key in er.shadow_allow_list()} == door.SHADOW_KEY_OWNERS
    assert ledger.SHADOW_KEY_OWNERS is door.SHADOW_KEY_OWNERS
    assert all(owner in er.SHADOW_STRATEGIES for owner in door.SHADOW_KEY_OWNERS.values())
