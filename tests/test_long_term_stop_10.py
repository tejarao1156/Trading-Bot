"""LONG-TERM-STOP-10 (26 Nov 2026): the `long_term` stop moves from 15% to 10%, a settings row on the operator list.

His answer of Thu 26 Nov 2026, 20:40:38 ET was "10%" (CLAUDE.md, the LONG-TERM-STOP-10 amendment inside the LONG-TERM entry). 0.10 is the LOWER EDGE
of the range: both doors accept it, none accepts less. The money path does not change (``long_term_exits.decide`` reads the stop from the profile);
these tests hold the edge, the exact -10% bid, and the list that keeps the row alive through a bare ``config_sync --apply``. Each is named after the
mistake it prevents. Nothing here opens the real settings table or reads ``~/.trading-bot``.
"""
from __future__ import annotations

import datetime as dt
import logging

import pytest

import tbot.config as cfg
from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config, standing_rollback_rows
from tbot.market_calendar import ET
from tbot.paper_trading.compute.long_term import LongTermProfile, profile_from_config
from tbot.paper_trading.risk.long_term_exits import LongTermExitReason, decide
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay, describe, drift
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests.test_config_sync import _Rows
from tests.test_config_sync import _Table as _SyncTable
from tests.test_config_sync_set import _blank_this_machines_settings

KEY = "long_term_stop_fraction"
OPENED = dt.datetime(2026, 11, 27, 10, 0, tzinfo=ET)
NOW = dt.datetime(2026, 11, 27, 10, 30, tzinfo=ET)
PROFILE = LongTermProfile(capital_dollars=2000.0, max_cost_per_contract=1000.0, min_dte=14, target_dte=28, max_dte=90,
                          take_profit_fraction=0.15, stop_fraction=0.10, max_hold_days=45, max_fires_per_day=10,
                          event_flatten_lead_days=3)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    def refuse():
        raise AssertionError("the test opened the real settings table")

    monkeypatch.setattr(config_sync, "_open_table", refuse)
    _blank_this_machines_settings(monkeypatch)
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    config_sync._NAMED_ONCE.clear()
    yield
    config_sync._NAMED_ONCE.clear()


def _lines(caplog, level):
    return [r.getMessage() for r in caplog.records if r.levelno == level and r.name.endswith("config_sync")]


def _decide(entry: float, bid: float):
    return decide(now=NOW, entry_price=entry, mark=bid, sellable=bid, opened_at=OPENED, expiry=dt.date(2026, 12, 18), config={},
                  next_event_date=None, printed_bid=bid, quote_age_s=5.0, profile=PROFILE)


def test_a_bid_at_exactly_minus_10_percent_missed_the_stop():
    """8.00 paid, a fresh printed bid of 7.20 is exactly -10%: it sells (the float ratio (7.20 - 8.00) / 8.00 is -0.0999999999999999 and
    held the first form of the 20% rule at its own edge: M-1, 21 Nov 2026). 7.21 holds. $9.00 paid sells at $8.10 or less."""
    assert (7.20 - 8.00) / 8.00 > -0.10, "the float premise no longer holds"
    sold = _decide(8.00, 7.20)
    assert sold.reason is LongTermExitReason.STOP, sold
    assert _decide(8.00, 7.21).reason is not LongTermExitReason.STOP
    assert _decide(9.00, 8.10).reason is LongTermExitReason.STOP
    assert _decide(9.00, 8.11).reason is not LongTermExitReason.STOP


def test_the_ten_percent_stop_at_the_lower_edge_was_refused_by_a_door():
    """0.10 passes the settings table, the environment and ``profile_from_config``; 0.0999 is refused by the table and by the environment, and
    ``profile_from_config`` uses the shipped 0.20 for it with one ERROR. No tighter stop exists without a change of the bound."""
    base = load_config({})
    assert BOUNDS[KEY][0] == 0.10 and cfg.LONG_TERM_RANGES[KEY][0] == 0.10
    accepted, complaints = validate_overlay({KEY: 0.10}, base)
    assert accepted == {KEY: 0.10} and not complaints, complaints
    accepted, complaints = validate_overlay({KEY: 0.0999}, base)
    assert accepted == {} and complaints, "the settings table accepted a stop under the lower edge"
    (name,) = [n for n, k in ENV_OVERRIDES.items() if k == KEY]
    assert load_config({name: "0.10"})[KEY] == 0.10
    assert load_config({name: "0.0999"})[KEY] == DEFAULTS[KEY] == 0.20, "the environment accepted a stop under the lower edge"
    assert profile_from_config({KEY: 0.10}).stop_fraction == 0.10
    cfg_log = logging.getLogger("tbot.paper_trading.compute.long_term")
    records: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            records.append(record)

    keep = _Keep()
    cfg_log.addHandler(keep)
    try:
        assert profile_from_config({KEY: 0.0999}).stop_fraction == 0.20
    finally:
        cfg_log.removeHandler(keep)
    assert len([r for r in records if r.levelno == logging.ERROR and KEY in r.getMessage()]) == 1


def test_a_bare_apply_deleted_the_10_percent_stop_row(capsys, caplog, tmp_path):
    """A bare ``config_sync --apply`` deleted every row that differs from the built-in value and is on no list. The row at 0.10 is the operator's
    own (his 10% of 26 Nov 2026, 20:40:38 ET): it stands, the tool says so, and the settings read names it once at INFO and never at WARNING."""
    rows = {KEY: 0.10, "capital": 5000.0}
    mirror = _Rows(rows)
    code = config_sync.main(["--apply"], table=_SyncTable(mirror=mirror), overlay=dict(rows))
    out = capsys.readouterr().out
    assert code == 0 and mirror.deleted == ["capital"], out
    assert "not cleared, on purpose" in out and KEY in out.split("not cleared, on purpose", 1)[1], out
    base = load_config({})
    kept = standing_rollback_rows(base, {KEY: 0.10})
    assert KEY in kept
    (line,) = describe(drift(base, {KEY: 0.10}), deliberate=kept)
    assert line.startswith(f"{KEY}: the settings table says 0.1") and "Nothing to clear" in line and "--apply" not in line, line
    assert '"10%"' in line and "20:40:38 ET" in line and "Fri 27 Nov 2026" in line, line
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level(logging.DEBUG):
        for _ in range(5):
            merged = apply_overlay(load_config(env), {KEY: 0.10}, env=env)
    assert merged[KEY] == 0.10
    assert len([ln for ln in _lines(caplog, logging.INFO) if ln.startswith(f"{KEY}:")]) == 1
    assert not [ln for ln in _lines(caplog, logging.WARNING) if KEY in ln]


def test_the_15_percent_row_was_kept_after_he_chose_10(capsys, caplog, tmp_path):
    """The row at 0.15 (his trial of 24 Nov) is now ANOTHER value than the listed one: warned about at every read, named once at INFO as a stale
    list, and cleared by a bare ``--apply``, which then re-seeds 0.20 at the next boot with no word. That is why the rollback to 0.15 changes the list in
    the same change (CLAUDE.md LONG-TERM-STOP-10, Rollback)."""
    base = load_config({})
    rows = {KEY: 0.15}
    assert KEY not in standing_rollback_rows(base, rows) and cfg.operator_set_rows(rows) == {}
    (line,) = describe(drift(base, rows), deliberate=standing_rollback_rows(base, rows))
    assert "Clear it with" in line
    env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level(logging.DEBUG):
        apply_overlay(load_config(env), rows, env=env)
    assert len([ln for ln in _lines(caplog, logging.WARNING) if ln.startswith(f"{KEY}:")]) == 1
    notes = [ln for ln in _lines(caplog, logging.INFO) if "OPERATOR_SET_ROWS" in ln]
    assert len(notes) == 1 and "0.15" in notes[0] and "0.1" in notes[0], notes
    mirror = _Rows(rows)
    code = config_sync.main(["--apply"], table=_SyncTable(mirror=mirror), overlay=dict(rows))
    capsys.readouterr()
    assert code == 0 and mirror.deleted == [KEY]


def test_the_operator_list_kept_the_15_percent_trial_as_the_listed_value():
    """The list holds 0.10 (a float, the settings table's type), the reason says whose answer it is and when, and the shipped default stays 0.20:
    the list, not the default (the prod pin keeps ``long_term`` off anyway)."""
    value, reason = cfg.OPERATOR_SET_ROWS[KEY]
    assert value == 0.10 and type(value) is float
    assert DEFAULTS[KEY] == 0.20
    assert "20:40:38 ET" in reason and "Thu 26 Nov 2026" in reason and '"10%"' in reason
    assert "Maybe let's have the stop loss of 15%" not in reason, "the 15% words of 24 Nov are history, not the reason of the 10% row"
    assert reason.count('"') == 2, "one quotation only: the transcript check reads every quoted passage at one time"
    assert "--set" in reason and "long_term_stop_fraction=0.15" in reason and "long_term_stop_fraction=0.2" in reason
    # Review 2 of 26 Nov 2026 (B1, N4): the reason names his later choice and the conditions, without quotation marks (the transcript check reads
    # every quoted passage of a reason at the one time of its entry), and it no longer says the bot asks him after Friday's close.
    for words in ("23:56:17 ET", "Go to 10%", "before 09:30 ET", "15% stays", "30 new trades", "his yes", "research only"):
        assert words in reason, words
    assert "the bot asks him" not in reason and "whether to keep it" not in reason, "the plan of 23:58:51 ET replaced that sentence"
    assert not hasattr(cfg, "_DECIDED_24_NOV_0305"), "the old reason constant is back: nothing reads it"
