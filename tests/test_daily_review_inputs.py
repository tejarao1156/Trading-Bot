"""``tbot.llm.daily_review_inputs``: the read-only door into the ledger and the four
strategies' own fire logs.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3

import pytest

from tbot.llm.daily_review_inputs import (
    UNREADABLE_FIRES,
    ReviewInputsDoor,
    gex_regime_of,
    long_term_fires_on,
    macd_rsi_fires_on,
    move_bucket_of,
    opening_drive_fires_on,
    strategy_space_fires_on,
    trades_today_for,
)
from tbot.llm.jev_inputs import Unreadable

DAY = dt.date(2026, 11, 9)


def _ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def _insert_chain(path, *, snapshot_ts: str, spot: float, seen=100, usable=90, age_s=4):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, "
            "contracts_seen, contracts_usable, data_age_s, age_is_measured, recorded_at) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (f"w|{snapshot_ts}", snapshot_ts, "webull_chain", spot, seen, usable, age_s, 1,
             snapshot_ts))
        conn.commit()
    finally:
        conn.close()


def _insert_gex(path, *, snapshot_ts: str, total_gex: float):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, zero_gamma_level, "
            "source, recorded_at) VALUES (?,?,?,?,?,?)",
            (f"w|{snapshot_ts}", snapshot_ts, total_gex, 400.0, "webull_chain", snapshot_ts))
        conn.commit()
    finally:
        conn.close()


def _insert_shadow_prediction(path, *, cycle_at: str, market_date: str, signal: str,
                              risk_allowed: int, refusing_rule: str | None, n: int = 1):
    conn = sqlite3.connect(path)
    try:
        for i in range(n):
            conn.execute(
                "INSERT INTO shadow_prediction (cycle_at, market_date, rank, occ_symbol, "
                "right, strike, expiry, signal, risk_allowed, refusing_rule, quantity, "
                "resolve_after, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (cycle_at, market_date, i, f"TSLA261120C0040{i}000", "C", 400.0 + i,
                 "2026-11-20", signal, risk_allowed, refusing_rule, 1, cycle_at, cycle_at))
        conn.commit()
    finally:
        conn.close()


# --------------------------------------------------------------------- bucketing
def test_move_bucket_unknown_when_either_price_is_missing():
    assert move_bucket_of(None, 400.0) == "unknown"
    assert move_bucket_of(400.0, None) == "unknown"


def test_move_bucket_flat_small_moderate_large():
    assert move_bucket_of(400.0, 400.1) == "flat"
    assert move_bucket_of(400.0, 402.0) == "small"
    assert move_bucket_of(400.0, 408.0) == "moderate"
    assert move_bucket_of(400.0, 420.0) == "large"


def test_gex_regime_sign_only_never_the_number():
    assert gex_regime_of(None) == "unknown"
    assert gex_regime_of(1_000_000.0) == "net_positive"
    assert gex_regime_of(-1_000_000.0) == "net_negative"


# ------------------------------------------------------------------ chain_health
def test_chain_health_reads_the_days_move_and_gex_regime(tmp_path):
    path = _ledger(tmp_path)
    _insert_chain(path, snapshot_ts="2026-11-09T14:30:00+00:00", spot=400.0)
    _insert_chain(path, snapshot_ts="2026-11-09T20:55:00+00:00", spot=408.0)
    _insert_gex(path, snapshot_ts="2026-11-09T20:55:00+00:00", total_gex=-2_000_000.0)
    note = ReviewInputsDoor(path).chain_health(DAY)
    assert note.move_bucket == "moderate"
    assert note.gex_regime == "net_negative"
    assert note.contracts_seen == 100
    assert note.contracts_usable == 90


def test_chain_health_is_unreadable_with_no_rows_today(tmp_path):
    path = _ledger(tmp_path)
    note = ReviewInputsDoor(path).chain_health(DAY)
    assert isinstance(note, Unreadable)


# ---------------------------------------------------------------------- funnel
def test_funnel_counts_candidates_and_risk_passed_for_one_strategy(tmp_path):
    path = _ledger(tmp_path)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="macd_rsi",
                              risk_allowed=1, refusing_rule=None, n=2)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:32:00+00:00",
                              market_date="2026-11-09", signal="macd_rsi",
                              risk_allowed=0, refusing_rule="R6", n=3)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:33:00+00:00",
                              market_date="2026-11-09", signal="long_term",
                              risk_allowed=0, refusing_rule="R21", n=1)
    note = ReviewInputsDoor(path).funnel(DAY, "macd_rsi")
    assert note.candidates_seen == 5
    assert note.risk_passed == 2
    assert note.top_refusing_rule == "R6"


def test_funnel_raises_for_strategy_space_which_has_no_shadow_prediction_rows(tmp_path):
    path = _ledger(tmp_path)
    with pytest.raises(KeyError):
        ReviewInputsDoor(path).funnel(DAY, "strategy_space")


def test_funnel_with_no_rows_today_is_all_zero_not_unreadable(tmp_path):
    """A real, measured zero (no fires this strategy made today) is different from
    an unreadable table -- CLAUDE.md section 2: unknown is not zero, but a genuine
    zero must not be reported as unknown either."""
    path = _ledger(tmp_path)
    note = ReviewInputsDoor(path).funnel(DAY, "opening_drive")
    assert note.candidates_seen == 0
    assert note.risk_passed == 0
    assert note.top_refusing_rule is None


# ------------------------------------------------------------- strategy fire logs
def test_opening_drive_fires_on_reads_the_drive_log(tmp_path):
    (tmp_path / "opening_drive.json").write_text(json.dumps(
        {DAY.isoformat(): {"occ_symbol": "x", "direction": "up", "move": 0.01,
                           "at": "2026-11-09T14:35:00+00:00", "fires": 2}}))
    assert opening_drive_fires_on(tmp_path, DAY) == 2
    assert opening_drive_fires_on(tmp_path, DAY + dt.timedelta(days=1)) == 0


def test_macd_rsi_fires_on_reads_the_taken_map(tmp_path):
    (tmp_path / "macd_rsi.json").write_text(json.dumps(
        {"days": {DAY.isoformat(): {"taken": {"a": {}, "b": {}}}}, "lots": {}}))
    assert macd_rsi_fires_on(tmp_path, DAY) == 2


def test_macd_rsi_fires_on_an_unreadable_log_counts_as_spent_not_zero(tmp_path):
    (tmp_path / "macd_rsi.json").write_text("not json")
    assert macd_rsi_fires_on(tmp_path, DAY) == UNREADABLE_FIRES


def test_long_term_fires_on_reads_the_taken_list(tmp_path):
    (tmp_path / "long_term.json").write_text(json.dumps(
        {"days": {DAY.isoformat(): {"taken": ["x|1", "y|2", "z|3"]}}, "lots": {}}))
    assert long_term_fires_on(tmp_path, DAY) == 3


def test_strategy_space_fires_on_counts_fills_by_market_date(tmp_path):
    (tmp_path / "strategy_space").mkdir()
    (tmp_path / "strategy_space" / "fires.json").write_text(json.dumps(
        {"schema": 1, "fills": {
            "k1": {"market_date": DAY.isoformat(), "filled_at": "2026-11-09T14:40:00+00:00"},
            "k2": {"market_date": "2026-11-06", "filled_at": "2026-11-06T14:40:00+00:00"},
        }}))
    assert strategy_space_fires_on(tmp_path, DAY) == 1


def test_a_missing_fire_log_is_zero_trades_not_unreadable(tmp_path):
    """No file at all means the strategy has never fired -- a real zero, not unknown
    (mirrors each log's own writer behaviour: nothing has been written yet)."""
    assert opening_drive_fires_on(tmp_path, DAY) == 0
    assert macd_rsi_fires_on(tmp_path, DAY) == 0
    assert long_term_fires_on(tmp_path, DAY) == 0
    assert strategy_space_fires_on(tmp_path, DAY) == 0


def test_trades_today_for_dispatches_to_the_right_strategys_reader(tmp_path):
    (tmp_path / "long_term.json").write_text(json.dumps(
        {"days": {DAY.isoformat(): {"taken": ["a|1"]}}, "lots": {}}))
    assert trades_today_for("long_term", tmp_path, DAY) == 1
    assert trades_today_for("opening_drive", tmp_path, DAY) == 0


def test_trades_today_for_an_unknown_strategy_raises():
    with pytest.raises(KeyError):
        trades_today_for("not_a_real_strategy", "/tmp/doesnotmatter", DAY)
