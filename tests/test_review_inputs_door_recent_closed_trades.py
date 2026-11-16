"""``ReviewInputsDoor.recent_closed_trades`` (RUN-COUNCIL-NOW, Part C, 15 Nov 2026): the
council's own full-context prompt needs each strategy's real trade history, not just one
day's -- `closed_trades` is day-scoped (`market_date = ?`); this is its "last N, any date"
sibling, reusing the exact same row-building logic (same Greek columns, same entry-feature
join) rather than duplicating it.

Confirmed before writing this: `trade_postmortem` carries real rows for ALL FOUR live
strategies whenever one actually fires a real paper order, not only `long_term` -- this is
why `closed_trades` already accepts any of them, and why this sibling method needs no
per-strategy special-casing either.
"""
import sqlite3

from tbot.llm.daily_review_inputs import ClosedTradeNote, ReviewInputsDoor


def _ledger(tmp_path):
    from tbot.storage.db import connect, migrate

    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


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


def test_recent_closed_trades_spans_multiple_days_newest_first(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="long_term", occ_symbol="A",
                       opened_at="2026-11-01T14:00:00+00:00", market_date="2026-11-01", net=1.0)
    _insert_postmortem(path, strategy="long_term", occ_symbol="B",
                       opened_at="2026-11-09T14:00:00+00:00", market_date="2026-11-09", net=2.0)
    trades = ReviewInputsDoor(path).recent_closed_trades("long_term", limit=8)
    assert [t.occ_symbol for t in trades] == ["B", "A"]


def test_recent_closed_trades_respects_the_limit(tmp_path):
    path = _ledger(tmp_path)
    for i in range(10):
        _insert_postmortem(path, strategy="macd_rsi", occ_symbol=f"OCC{i}",
                           opened_at=f"2026-11-0{i % 9 + 1}T14:00:00+00:00",
                           market_date=f"2026-11-0{i % 9 + 1}", net=float(i))
    trades = ReviewInputsDoor(path).recent_closed_trades("macd_rsi", limit=3)
    assert len(trades) == 3


def test_recent_closed_trades_is_a_real_closed_trade_note(tmp_path):
    path = _ledger(tmp_path)
    _insert_postmortem(path, strategy="opening_drive", occ_symbol="OCC",
                       opened_at="2026-11-09T09:05:00+00:00", net=-12.5)
    (trade,) = ReviewInputsDoor(path).recent_closed_trades("opening_drive", limit=8)
    assert isinstance(trade, ClosedTradeNote)
    assert trade.net == -12.5


def test_recent_closed_trades_is_empty_not_unreadable_with_no_trades(tmp_path):
    path = _ledger(tmp_path)
    assert ReviewInputsDoor(path).recent_closed_trades("signal_desk", limit=8) == []


def test_recent_closed_trades_covers_all_four_live_strategies(tmp_path):
    """trade_postmortem is not long_term-only -- confirmed, this method must accept any of
    the 4 live strategies uniformly, the same as closed_trades already does."""
    path = _ledger(tmp_path)
    for strategy in ("opening_drive", "macd_rsi", "long_term", "signal_desk"):
        _insert_postmortem(path, strategy=strategy, occ_symbol=f"{strategy}-OCC",
                           opened_at="2026-11-09T14:00:00+00:00")
        trades = ReviewInputsDoor(path).recent_closed_trades(strategy, limit=8)
        assert len(trades) == 1, strategy
