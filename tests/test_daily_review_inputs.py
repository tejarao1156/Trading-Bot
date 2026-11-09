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
    ClosedTradeNote,
    GexSeriesNote,
    MarketDetailSummary,
    ReviewInputsDoor,
    ShadowFireNote,
    gex_regime_of,
    long_term_fires_on,
    macd_rsi_fires_on,
    market_detail_summary,
    move_bucket_of,
    opening_drive_fires_on,
    strategy_space_fires_on,
    trades_today_for,
)
from tbot.llm.jev_inputs import Unreadable

DAY = dt.date(2026, 11, 9)


def _insert_postmortem(path, *, strategy: str, occ_symbol: str, opened_at: str,
                       market_date: str = "2026-11-09", net: float = 100.0,
                       status: str = "complete"):
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, "
            "exit_order_id, occ_symbol, quantity, venue, strategy, market_date, opened_at, "
            "closed_at, status, net, move_usd, volatility_usd, decay_usd, spread_usd, "
            "venue_fill_usd, unexplained_usd, computed_at) VALUES "
            "(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"trip-{occ_symbol}", "pm1", "e1", "x1", occ_symbol, 1, "webull", strategy,
             market_date, opened_at, opened_at, status, net, net, 0.0, 0.0, 0.0, 0.0, 0.0,
             opened_at))
        conn.commit()
    finally:
        conn.close()


def _insert_shadow_features(path, *, cycle_at: str, occ_symbol: str, signal: str,
                            market_date: str = "2026-11-09", **cols):
    conn = sqlite3.connect(path)
    try:
        names = ["cycle_at", "occ_symbol", "signal", "market_date", "recorded_at", *cols]
        placeholders = ",".join("?" for _ in names)
        conn.execute(
            f"INSERT INTO shadow_decision_features ({','.join(names)}) VALUES ({placeholders})",
            (cycle_at, occ_symbol, signal, market_date, cycle_at, *cols.values()))
        conn.commit()
    finally:
        conn.close()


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


# -------------------------------------------------------------------- gex_series
def test_gex_series_reads_open_high_low_close_and_zero_gamma(tmp_path):
    path = _ledger(tmp_path)
    _insert_gex(path, snapshot_ts="2026-11-09T14:30:00+00:00", total_gex=-1000.0)
    _insert_gex(path, snapshot_ts="2026-11-09T18:00:00+00:00", total_gex=5000.0)
    _insert_gex(path, snapshot_ts="2026-11-09T20:55:00+00:00", total_gex=2000.0)
    note = ReviewInputsDoor(path).gex_series(DAY)
    assert isinstance(note, GexSeriesNote)
    assert note.open_total_gex == -1000.0
    assert note.close_total_gex == 2000.0
    assert note.high_total_gex == 5000.0
    assert note.low_total_gex == -1000.0
    assert note.rows_today == 3


def test_gex_series_is_unreadable_with_no_rows_today(tmp_path):
    path = _ledger(tmp_path)
    note = ReviewInputsDoor(path).gex_series(DAY)
    assert isinstance(note, Unreadable)


# ----------------------------------------------------------------- closed_trades
def test_closed_trades_reads_the_days_postmortem_rows_for_one_strategy(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="long_term", occ_symbol="TSLA261127C00380000",
                       opened_at="2026-11-09T14:00:00+00:00", net=224.86)
    _insert_postmortem(path, strategy="opening_drive", occ_symbol="TSLA261106C00390000",
                       opened_at="2026-11-09T09:05:00+00:00", net=-50.0)
    trades = ReviewInputsDoor(path).closed_trades(DAY, "long_term")
    assert isinstance(trades, list) and len(trades) == 1
    assert isinstance(trades[0], ClosedTradeNote)
    assert trades[0].occ_symbol == "TSLA261127C00380000"
    assert trades[0].net == 224.86


def test_closed_trades_on_a_day_with_none_is_an_empty_list_not_unreadable(tmp_path):
    path = _ledger(tmp_path)
    trades = ReviewInputsDoor(path).closed_trades(DAY, "long_term")
    assert trades == []


def test_closed_trades_joins_the_entry_feature_reading_for_a_mapped_strategy(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="opening_drive", occ_symbol="TSLA261106C00390000",
                       opened_at="2026-11-09T09:05:00+00:00")
    _insert_shadow_features(path, cycle_at="2026-11-09T09:00:00+00:00",
                           occ_symbol="TSLA261106C00390000", signal="opening_drive",
                           od_move=0.015, od_rsi=60.0, od_adx=18.0, od_macd_hist=-0.05)
    # a LATER reading (after the trade opened) must never be picked
    _insert_shadow_features(path, cycle_at="2026-11-09T09:10:00+00:00",
                           occ_symbol="TSLA261106C00390000", signal="opening_drive",
                           od_move=0.9, od_rsi=1.0, od_adx=1.0, od_macd_hist=1.0)
    trades = ReviewInputsDoor(path).closed_trades(DAY, "opening_drive")
    assert len(trades) == 1
    features = dict(trades[0].entry_features)
    assert features == {"od_move": 0.015, "od_rsi": 60.0, "od_adx": 18.0, "od_macd_hist": -0.05}


def test_closed_trades_has_no_entry_features_for_an_unmapped_strategy(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="long_term", occ_symbol="TSLA261127C00380000",
                       opened_at="2026-11-09T14:00:00+00:00")
    trades = ReviewInputsDoor(path).closed_trades(DAY, "long_term")
    assert trades[0].entry_features == ()


def test_closed_trades_has_no_entry_features_when_no_matching_row_exists(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="opening_drive", occ_symbol="TSLA261106C00390000",
                       opened_at="2026-11-09T09:05:00+00:00")
    trades = ReviewInputsDoor(path).closed_trades(DAY, "opening_drive")
    assert trades[0].entry_features == ()


def test_closed_trades_carries_the_entry_time_raw_greeks(tmp_path):
    """RAW-GREEKS-DAILY-REVIEW (9 Nov 2026): the entry-time delta/gamma/theta/
    vega/iv reading on ``trade_postmortem`` must reach :class:`ClosedTradeNote`
    as plain Greek fields, distinct from the dollar legs."""
    path = _ledger(tmp_path)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, "
            "exit_order_id, occ_symbol, quantity, venue, strategy, market_date, opened_at, "
            "closed_at, status, net, delta_in, gamma_in, theta_in, vega_in, iv_in, "
            "computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("trip-greeks", "pm1", "e1", "x1", "TSLA261127C00380000", 1, "webull",
             "macd_rsi", "2026-11-09", "2026-11-09T14:00:00+00:00",
             "2026-11-09T14:00:00+00:00", "complete", 224.86,
             0.35, 0.02, -0.42, 0.21, 0.47, "2026-11-09T14:00:00+00:00"))
        conn.commit()
    finally:
        conn.close()
    trades = ReviewInputsDoor(path).closed_trades(DAY, "macd_rsi")
    assert len(trades) == 1
    assert trades[0].delta == 0.35
    assert trades[0].gamma == 0.02
    assert trades[0].theta == -0.42
    assert trades[0].vega == 0.21
    assert trades[0].iv == 0.47


def test_closed_trades_reads_a_missing_entry_greek_as_none_not_zero(tmp_path):
    """A row written before RAW-GREEKS-DAILY-REVIEW (or by the existing
    ``_insert_postmortem`` helper, which never sets these columns) reads NULL --
    the ``ClosedTradeNote`` must carry ``None``, never a fabricated ``0.0``."""
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="long_term", occ_symbol="TSLA261127C00380000",
                       opened_at="2026-11-09T14:00:00+00:00")
    trades = ReviewInputsDoor(path).closed_trades(DAY, "long_term")
    assert len(trades) == 1
    assert trades[0].delta is None
    assert trades[0].gamma is None
    assert trades[0].theta is None
    assert trades[0].vega is None
    assert trades[0].iv is None


# ------------------------------------------------------------------ shadow_fires
def test_shadow_fires_returns_rows_not_just_counts(tmp_path):
    path = _ledger(tmp_path)
    _insert_shadow_prediction(path, cycle_at="2026-11-09T14:31:00+00:00",
                              market_date="2026-11-09", signal="macd_rsi",
                              risk_allowed=0, refusing_rule="R6")
    fires = ReviewInputsDoor(path).shadow_fires(DAY, "macd_rsi")
    assert len(fires) == 1
    assert isinstance(fires[0], ShadowFireNote)
    assert fires[0].refusing_rule == "R6"
    assert fires[0].right == "C"


def test_shadow_fires_raises_for_strategy_space(tmp_path):
    path = _ledger(tmp_path)
    with pytest.raises(KeyError):
        ReviewInputsDoor(path).shadow_fires(DAY, "strategy_space")


# ------------------------------------------------------------ market_detail_summary
def test_market_detail_summary_reads_the_last_rows_top_strikes_and_flow(tmp_path):
    root = tmp_path / "market_detail"
    root.mkdir()
    row = {
        "key": "k1", "snapshot_ts": "2026-11-09T20:00:00+00:00", "source": "webull_chain",
        "spot": 361.7, "market_date": "2026-11-09", "gex_band": 0.08,
        "gex_by_strike": [{"strike": 360.0, "call": 500.0, "put": -200.0, "net": 300.0},
                          {"strike": 365.0, "call": 100.0, "put": -900.0, "net": -800.0}],
        "flow_kind": "cumulative",
        "flow_top": [{"strike": 365.0, "right": "C", "volume": 5000, "open_interest": 1000,
                     "vol_oi": 5.0, "premium": 9.2, "unusual": True}],
        "chain_band": 0.15, "chain_expiry": "2026-11-27", "chain_dte": 18, "chain_rows": [],
    }
    (root / f"{DAY.isoformat()}.jsonl").write_text(json.dumps(row) + "\n")
    summary = market_detail_summary(tmp_path, DAY)
    assert isinstance(summary, MarketDetailSummary)
    assert summary.rows_today == 1
    assert summary.last_spot == 361.7
    assert summary.last_chain_dte == 18
    assert summary.top_gex_strikes[0] == (365.0, -800.0)
    assert summary.top_flow_contracts[0] == (365.0, "C", 5000.0)


def test_market_detail_summary_is_unreadable_with_no_file(tmp_path):
    summary = market_detail_summary(tmp_path, DAY)
    assert isinstance(summary, Unreadable)


def test_market_detail_summary_is_unreadable_with_an_empty_file(tmp_path):
    root = tmp_path / "market_detail"
    root.mkdir()
    (root / f"{DAY.isoformat()}.jsonl").write_text("")
    summary = market_detail_summary(tmp_path, DAY)
    assert isinstance(summary, Unreadable)


def test_market_detail_summary_skips_a_torn_last_line(tmp_path):
    root = tmp_path / "market_detail"
    root.mkdir()
    good = {"key": "k1", "spot": 361.7, "gex_by_strike": [], "flow_top": []}
    torn = '{"key": "k2", "spot": 36'  # deliberately cut off mid-write
    (root / f"{DAY.isoformat()}.jsonl").write_text(
        json.dumps(good) + "\n" + torn)
    summary = market_detail_summary(tmp_path, DAY)
    assert isinstance(summary, MarketDetailSummary)
    assert summary.rows_today == 1
    assert summary.last_spot == 361.7


def test_market_detail_summary_top_n_is_bounded(tmp_path):
    root = tmp_path / "market_detail"
    root.mkdir()
    row = {"key": "k1", "spot": 100.0,
          "gex_by_strike": [{"strike": float(i), "net": float(i)} for i in range(10)],
          "flow_top": []}
    (root / f"{DAY.isoformat()}.jsonl").write_text(json.dumps(row) + "\n")
    summary = market_detail_summary(tmp_path, DAY, top_n=3)
    assert len(summary.top_gex_strikes) == 3
    assert summary.top_gex_strikes[0][0] == 9.0  # largest magnitude first
