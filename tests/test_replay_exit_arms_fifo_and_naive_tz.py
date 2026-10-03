"""EA-1-FOLLOW: two tests the EA-1 verifier found missing.

1. The replay script pairs a sell with the OLDEST open buy (FIFO) after sorting a
   contract's fills on ``(filled_at, fill_id)``. The existing pairing test has the
   older buy also carrying the lower fill id, the lower price and the lower fee,
   so a sort on any of those would pass it. Here every one of them runs against
   time.

2. ``session_flatten_at`` rejects a clock that is not timezone-aware. Its plain
   ``datetime(...)`` case is also rejected by ``market_date`` further down, so
   only a stamp that HAS a tzinfo but whose tzinfo answers no offset (naive by
   Python's own definition, and one ``astimezone`` would resolve against the
   machine's local zone) proves that the guard is there.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import sys
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.risk.exit_arms import session_flatten_at
from tbot.risk.exits import ExitRules
from tbot.storage.db import connect, migrate

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "replay_exit_arms.py"
OCC = "TSLA260921C00375000"

EARLY = dt.datetime(2026, 9, 21, 13, 35, tzinfo=dt.UTC)
LATE = EARLY + dt.timedelta(minutes=1)
SELL = EARLY + dt.timedelta(minutes=10)


@pytest.fixture(scope="module")
def script():
    spec = importlib.util.spec_from_file_location("replay_exit_arms_fifo_test", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
        yield mod
    finally:
        sys.modules.pop(spec.name, None)


def _ledger(tmp_path):
    """Two Webull buys and one sell of one contract, with fees, price and fill id all
    running AGAINST time: the older buy was inserted second (higher fill id), cost more
    and paid the larger fee."""
    path = tmp_path / "ledger.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (?, 'TSLA', '2026-09-21', 375.0, 'C', "
        "'TSLA', ?, ?)", (OCC, EARLY.isoformat(), EARLY.isoformat()))
    cid = conn.execute("SELECT contract_id FROM option_contract").fetchone()[0]
    for n, (order, qty, price, fees, at) in enumerate([
            ("o-late", 1, 1.00, 0.05, LATE),         # fill_id 1: newer, cheaper, smaller fee
            ("o-early", 1, 1.20, 0.30, EARLY),       # fill_id 2: OLDER, dearer, larger fee
            ("o-sell", -1, 0.90, 0.07, SELL)]):
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?, ?, ?, ?, ?, ?, ?, 'webull')",
            (order, cid, qty, price, fees, at.isoformat(), f"k{n}"))
    conn.close()
    return path


def test_the_replay_paired_a_sell_with_the_wrong_lot_when_fees_ran_against_time(
        script, tmp_path):
    lots, _degraded = script._load_ledger(_ledger(tmp_path), since="2026-09-01")
    assert len(lots) == 2
    closed = [lot for lot in lots if lot["exit"] is not None]
    still_open = [lot for lot in lots if lot["exit"] is None]
    assert len(closed) == len(still_open) == 1
    # FIFO: the sell closed the OLDER buy, with that buy's own price and own fee
    assert closed[0]["entry_at"] == EARLY
    assert closed[0]["entry"] == pytest.approx(1.20)
    assert closed[0]["entry_fee"] == pytest.approx(0.30)
    assert closed[0]["exit"] == pytest.approx(0.90)
    assert closed[0]["exit_order"] == "o-sell"
    # and the newer buy is the one left open, untouched
    assert still_open[0]["entry_at"] == LATE and still_open[0]["entry"] == pytest.approx(1.00)
    assert still_open[0]["entry_fee"] == pytest.approx(0.05)
    # the lots are returned oldest first
    assert [lot["entry_at"] for lot in lots] == [EARLY, LATE]


class _NoOffset(dt.tzinfo):
    """A tzinfo that is present but answers no offset: ``tzinfo is not None`` and
    ``utcoffset() is None`` at once."""

    def utcoffset(self, d):
        return None

    def dst(self, d):
        return None

    def tzname(self, d):
        return "none"


def test_a_naive_datetime_reached_session_flatten_at():
    rules = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    # the control: an aware clock on a trading day answers with a moment
    aware = dt.datetime(2026, 9, 28, 10, 0, tzinfo=ET)
    flatten = session_flatten_at(aware, rules, [])
    assert flatten is not None and flatten.tzinfo is not None
    assert flatten == dt.datetime(2026, 9, 28, 15, 40, tzinfo=ET)

    naive = dt.datetime(2026, 9, 28, 10, 0)
    with pytest.raises(ValueError, match="timezone-aware"):
        session_flatten_at(naive, rules, [])
    # a tzinfo that cannot say its offset is naive too, and is NOT caught further down
    odd = dt.datetime(2026, 9, 28, 10, 0, tzinfo=_NoOffset())
    assert odd.tzinfo is not None and odd.utcoffset() is None
    with pytest.raises(ValueError, match="timezone-aware"):
        session_flatten_at(odd, rules, [])
    # the same on a Saturday, where the answer would otherwise be None: still an error
    with pytest.raises(ValueError, match="timezone-aware"):
        session_flatten_at(dt.datetime(2026, 10, 3, 10, 0, tzinfo=_NoOffset()), rules, [])
