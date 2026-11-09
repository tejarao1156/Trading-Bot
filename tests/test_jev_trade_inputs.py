"""``JevTradeDoor`` reads only ``rank = 1`` rows of known strategies, read-only,
point-in-time, and fails named rather than silently on a damaged ledger.
"""
from __future__ import annotations

import datetime as dt
import sqlite3

import pytest

from tbot.llm.jev_trade_inputs import KNOWN_STRATEGIES, JevTradeDoor, TradeCandidateRow, Unreadable
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate

ET = dt.timezone(dt.timedelta(hours=-5))


def make_ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    return path, conn


def write_row(conn, *, cycle_at: dt.datetime, rank: int, occ_symbol: str, signal: str,
             right: str = "C", dte: int | None = 5, confidence: float | None = 0.6,
             strike: float = 410.0, spot: float | None = 400.0) -> None:
    shadow_db.record_shadow_candidate(
        conn, cycle_at=cycle_at, market_date=cycle_at.date(), rank=rank,
        occ_symbol=occ_symbol, root="TSLA", right=right, strike=strike,
        expiry=cycle_at.date() + dt.timedelta(days=dte or 5), dte=dte,
        entry_price=1.5, bid=1.4, ask=1.6, mid=1.5, delta=0.3, gamma=0.01, theta=-0.05,
        vega=0.1, iv=0.5, spot=spot, spot_source="webull_chain", signal=signal,
        confidence=confidence, hold_hours=2.0, risk_allowed=True, refusing_rule=None,
        quantity=1, resolve_after=cycle_at + dt.timedelta(hours=2))
    conn.commit()


def test_known_strategies_are_exactly_the_four_real_proposers():
    assert frozenset(
        {"opening_drive", "macd_rsi", "long_term", "strategy_space"}) == KNOWN_STRATEGIES


def test_only_rank_one_rows_of_a_known_strategy_are_read(tmp_path):
    path, conn = make_ledger(tmp_path)
    now = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
    write_row(conn, cycle_at=now, rank=1, occ_symbol="TSLA261120C00410000",
             signal="opening_drive")
    write_row(conn, cycle_at=now, rank=2, occ_symbol="TSLA261120C00415000",
             signal="opening_drive")
    write_row(conn, cycle_at=now, rank=1, occ_symbol="TSLA261120C00420000",
             signal="an_unknown_strategy")
    conn.close()

    door = JevTradeDoor(path)
    rows = door.candidates(as_of=now + dt.timedelta(seconds=1))
    assert isinstance(rows, list)
    assert [r.occ_symbol for r in rows] == ["TSLA261120C00410000"]
    assert rows[0].strategy == "opening_drive"
    assert rows[0].right == "C"
    assert rows[0].dte == 5
    assert rows[0].confidence == pytest.approx(0.6)
    assert rows[0].strike == pytest.approx(410.0)
    assert rows[0].spot == pytest.approx(400.0)


def test_a_row_recorded_after_as_of_is_never_returned(tmp_path):
    path, conn = make_ledger(tmp_path)
    now = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
    write_row(conn, cycle_at=now, rank=1, occ_symbol="TSLA261120C00410000",
             signal="opening_drive")
    conn.close()

    door = JevTradeDoor(path)
    rows = door.candidates(as_of=now - dt.timedelta(minutes=5))
    assert rows == []


def test_several_strategies_are_returned_oldest_first(tmp_path):
    path, conn = make_ledger(tmp_path)
    t0 = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
    t1 = t0 + dt.timedelta(minutes=1)
    write_row(conn, cycle_at=t1, rank=1, occ_symbol="TSLA261120C00410000",
             signal="macd_rsi")
    write_row(conn, cycle_at=t0, rank=1, occ_symbol="TSLA261120P00390000",
             signal="long_term", right="P")
    conn.close()

    door = JevTradeDoor(path)
    rows = door.candidates(as_of=t1 + dt.timedelta(seconds=1))
    assert [r.strategy for r in rows] == ["long_term", "macd_rsi"]


def test_unknown_confidence_strike_or_spot_is_none_not_zero(tmp_path):
    path, conn = make_ledger(tmp_path)
    now = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
    write_row(conn, cycle_at=now, rank=1, occ_symbol="TSLA261120C00410000",
             signal="strategy_space", confidence=None, spot=None)
    conn.close()

    door = JevTradeDoor(path)
    rows = door.candidates(as_of=now + dt.timedelta(seconds=1))
    assert rows[0].confidence is None
    assert rows[0].spot is None
    assert rows[0].strike is not None    # strike was given; not everything is unknown


def test_a_naive_as_of_is_refused_by_name(tmp_path):
    path, _conn_unused = make_ledger(tmp_path)
    door = JevTradeDoor(path)
    result = door.candidates(as_of=dt.datetime(2026, 11, 8, 10, 0))
    assert isinstance(result, Unreadable)
    assert result.reason == "NAIVE_TIMESTAMP"


def test_a_missing_table_is_unreadable_not_empty(tmp_path):
    path = tmp_path / "empty.sqlite3"
    sqlite3.connect(path).close()
    door = JevTradeDoor(path)
    result = door.candidates(as_of=dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    assert isinstance(result, Unreadable)


def test_a_renamed_required_column_is_caught_by_name(tmp_path):
    path, conn = make_ledger(tmp_path)
    conn.execute("ALTER TABLE shadow_prediction RENAME COLUMN confidence TO confidence_old")
    conn.commit()
    conn.close()
    door = JevTradeDoor(path)
    result = door.candidates(as_of=dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET))
    assert isinstance(result, Unreadable)
    assert "confidence" in result.reason


def test_a_connection_is_never_held_open_between_polls(tmp_path):
    """The read-only door closes its connection every time (the sidecar's own
    discipline, mirrored from tbot.llm.jev_inputs and
    tbot.llm.param_council_inputs)."""
    path, conn = make_ledger(tmp_path)
    now = dt.datetime(2026, 11, 8, 10, 0, tzinfo=ET)
    write_row(conn, cycle_at=now, rank=1, occ_symbol="TSLA261120C00410000",
             signal="long_term")
    conn.close()
    door = JevTradeDoor(path)
    door.candidates(as_of=now + dt.timedelta(seconds=1))
    # A second, independent writer can take an exclusive lock right after: proof
    # nothing from the read is still open.
    writer = sqlite3.connect(path, timeout=0.2)
    try:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("ROLLBACK")
    finally:
        writer.close()


def test_trade_candidate_row_is_frozen_and_slotted():
    row = TradeCandidateRow(strategy="long_term", occ_symbol="X", right="C", dte=1,
                            confidence=0.5, strike=1.0, spot=1.0,
                            cycle_at=dt.datetime(2026, 11, 8, tzinfo=ET))
    with pytest.raises(AttributeError):
        row.strategy = "opening_drive"            # type: ignore[misc]
