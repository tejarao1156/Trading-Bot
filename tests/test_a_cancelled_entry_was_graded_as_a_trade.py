"""LEARN-3 (gap hunt, 20 Nov 2026), named after the mistake: the learners counted every
``long_term_prediction`` row that cleared the risk rules as a graded trade, whether or not the
venue ever filled the entry order. Of 60 such rows 29 had a filled order, 29 a cancelled one and 2
no order at all; of the 18 old independent windows 12 held a filled order and 6 a cancelled one.
A cancelled order is a price that ran away from the limit, and the what-if row assumes the
fill at that stale limit, so those rows won 79% against 55% for the filled ones.

The change of the tuner's own numbers, measured on the live ledger on 20 Nov 2026 (G4 review, L2):
graded rows 59 become 29, independent windows 18 become 17 (not 12: the dropped rows no longer
block their neighbours' windows), wins of those windows 8 of 18 become 9 of 17, and 31 resolved
rows are left out. The tuner is 3 windows from its floor of 20 (it was 2); Apply stays refused.

A ``long_term`` row now counts only when a filled entry order of that strategy exists for the same
contract at the same instant (within ``ENTRY_MATCH_TOLERANCE_S``). The other strategies place no
order from a shadow row, so their rows are untouched.
"""
from __future__ import annotations

import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.compute.timeto import market_date
from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion as tp
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tests.test_tier_promotion import DAYS, EXPIRY, OCC, _graded

OCC2 = "TSLA260918P00300000"
AT = DAYS[0]


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _lt(conn, *, at, occ=OCC, resolution="WIN", pnl=20.0):
    """One resolved, risk-allowed ``long_term`` prediction row, in ``long_term_prediction``."""
    ok = shadow_db.record_shadow_candidate(
        conn, cycle_at=at, market_date=market_date(at), rank=1, occ_symbol=occ, root="TSLA",
        right="C", strike=380.0, expiry=EXPIRY, dte=5, entry_price=1.40, bid=1.39, ask=1.41,
        mid=1.40, delta=0.12, gamma=0.01, theta=-0.6, vega=0.3, iv=0.45, spot=400.0,
        spot_source="cboe", signal="long_term", confidence=0.6, hold_hours=2.0,
        risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=at + dt.timedelta(hours=2))
    assert ok
    row = conn.execute("SELECT id FROM long_term_prediction WHERE cycle_at = ? AND occ_symbol = ?",
                       (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    assert shadow_db.resolve_prediction(
        conn, int(row["id"]), exit_at=at, exit_price=None, exit_source="test",
        pnl_dollars=pnl, pnl_pct=None, resolution=resolution, table="long_term_prediction")


def test_a_cancelled_entry_was_graded_as_a_trade(conn):
    filled_at, cancelled_at, no_order_at = (AT, AT + dt.timedelta(hours=3),
                                            AT + dt.timedelta(hours=6))
    _lt(conn, at=filled_at)
    _lt(conn, at=cancelled_at)
    _lt(conn, at=no_order_at)
    record_entry_order(conn, occ=OCC, at=filled_at, status="filled")
    record_entry_order(conn, occ=OCC, at=cancelled_at, status="cancelled")

    rows = tp.strategy_outcomes_since_version(conn, "long_term")
    assert [r.cycle_at for r in rows] == [filled_at], (
        "only the row whose entry order filled is a trade")
    snap = tp.compute_eligibility(conn, "long_term", now=AT + dt.timedelta(hours=8))
    assert snap.trades == 1
    assert snap.unfilled_what_if == 2, "the cancelled order's row and the row with no order"


def test_a_shadow_strategy_never_needs_an_order(conn):
    for i, signal in enumerate(("opening_drive", "macd_rsi")):
        _graded(conn, cycle_at=AT + dt.timedelta(hours=i), signal=signal, resolution="WIN",
                pnl_dollars=5.0)
    assert len(tp.strategy_outcomes_since_version(conn, "opening_drive")) == 1
    assert len(tp.strategy_outcomes_since_version(conn, "macd_rsi")) == 1
    snap = tp.compute_eligibility(conn, "opening_drive", now=AT + dt.timedelta(hours=8))
    assert snap.unfilled_what_if == 0


def test_another_strategys_filled_order_did_not_make_a_long_term_row_a_trade(conn):
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT, status="filled", strategy="opening_drive")
    record_entry_order(conn, occ=OCC, at=AT, status="filled", strategy=None)
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []


def test_a_fill_for_another_contract_at_the_same_instant_did_not_count(conn):
    _lt(conn, at=AT, occ=OCC)
    record_entry_order(conn, occ=OCC2, at=AT, status="filled")
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []


def test_an_order_a_minute_away_was_not_this_rows_order(conn):
    """The one row with no order of its own on 20 Nov was 60.16 s from an order for the same
    contract. The match is the same instant, not the same contract some time in the day."""
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT + dt.timedelta(seconds=60), status="filled")
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []
    assert tp.ENTRY_MATCH_TOLERANCE_S < 60.0


def test_an_order_inside_the_tolerance_counted(conn):
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT + dt.timedelta(seconds=tp.ENTRY_MATCH_TOLERANCE_S / 2),
                       status="filled")
    assert len(tp.strategy_outcomes_since_version(conn, "long_term")) == 1


def test_one_filled_order_made_two_rows_two_trades(conn):
    """Two what-if rows for the same contract at the same instant (rank 1 and 2 of one cycle)
    cannot both be the one order's trade."""
    _lt(conn, at=AT)
    _lt(conn, at=AT + dt.timedelta(milliseconds=200))
    record_entry_order(conn, occ=OCC, at=AT, status="filled")
    assert len(tp.strategy_outcomes_since_version(conn, "long_term")) == 1


def test_an_unreadable_order_ledger_counted_every_row_as_filled(conn):
    """Unknown is not filled: with no order table to read, nothing is counted and nothing raises."""
    _lt(conn, at=AT)
    conn.execute("DROP VIEW IF EXISTS long_term_fills")
    conn.execute("DROP TABLE fill")
    conn.commit()
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []


def test_the_snapshot_said_nothing_about_rows_that_were_never_filled(conn):
    _lt(conn, at=AT)
    _lt(conn, at=AT + dt.timedelta(hours=3))
    record_entry_order(conn, occ=OCC, at=AT, status="filled")
    snap = tp.compute_eligibility(conn, "long_term", now=AT + dt.timedelta(hours=8))
    assert (snap.trades, snap.unfilled_what_if) == (1, 1)


def test_the_tuner_counted_a_cancelled_entry_as_an_independent_trade(conn):
    """The reader the tuner uses: 3 windows, 1 of them filled."""
    for hours, status in ((0, "filled"), (3, "cancelled"), (6, "cancelled")):
        at = AT + dt.timedelta(hours=hours)
        _lt(conn, at=at)
        record_entry_order(conn, occ=OCC, at=at, status=status)
    out = pt.propose_nudge(conn, "long_term", "long_term_target_dte", current_value=28.0)
    assert isinstance(out, pt.Insufficient)
    assert out.independent_n == 1


def test_a_tagged_sell_was_read_as_the_entry_of_a_row(conn):
    """L10 of the G4 review: the ``f.qty > 0`` guard. Exit orders carry no ``meta.strategy`` today,
    so it was redundant; the day an exit order is tagged, a sell fill at the row's instant must not
    be taken for the row's ENTRY."""
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT, status="filled", strategy="long_term", qty=-1)
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []
    record_entry_order(conn, occ=OCC, at=AT, status="filled", strategy="long_term", qty=1)
    assert len(tp.strategy_outcomes_since_version(conn, "long_term")) == 1


# ------------------------- the lock (G4 verifier note 5b, 21 Nov 2026; commit 982d21fd)
class _LockWatcher:
    """A stand-in for the ledger connection that says whether the shared write lock was held at
    the instant each ORDER-LEDGER statement ran, and forwards everything to the real connection.

    "Held" is asked of a second thread: the lock is reentrant, so the thread that holds it cannot
    tell by trying; a thread that cannot take it without blocking knows another thread holds it."""

    def __init__(self, real):
        self._real = real
        self.held_at_order_read: list[bool] = []

    @staticmethod
    def _held_by_another_thread() -> bool:
        import threading

        from tbot.storage.db import write_lock

        got: list[bool] = []

        def probe() -> None:
            lock = write_lock()
            took = lock.acquire(blocking=False)
            if took:
                lock.release()
            got.append(took)

        thread = threading.Thread(target=probe)
        thread.start()
        thread.join()
        return not got[0]

    def execute(self, sql, *args):
        if "FROM fill" in sql:
            self.held_at_order_read.append(self._held_by_another_thread())
        return self._real.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._real, name)


def test_the_order_ledger_read_of_the_learner_did_not_take_the_shared_lock(conn):
    """Every reader of the shared connection takes ``write_lock()`` (two statements on one
    connection at once gave rows with the wrong shape). The learner's join of fills to entry orders
    is one of them; without the lock the tuner's pass can run it while the cycle writes."""
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT, status="filled")
    watcher = _LockWatcher(conn)
    orders = tp._filled_entry_orders(watcher, "long_term")
    assert orders is not None and list(orders) == [OCC]
    assert watcher.held_at_order_read == [True], (
        "the order-ledger read ran without the shared write lock")


def test_the_eligibility_read_took_the_shared_lock_around_its_order_ledger_read(conn):
    """The same, through the public entry point the nightly passes and the page call."""
    _lt(conn, at=AT)
    record_entry_order(conn, occ=OCC, at=AT, status="filled")
    watcher = _LockWatcher(conn)
    snap = tp.compute_eligibility(watcher, "long_term", now=AT + dt.timedelta(hours=8))
    assert snap.trades == 1
    assert watcher.held_at_order_read and all(watcher.held_at_order_read), (
        "an order-ledger statement of the eligibility read ran without the shared write lock")


def test_the_lock_watcher_sees_an_unlocked_read(conn):
    """The probe itself: a statement run with no lock held is reported as not held."""
    watcher = _LockWatcher(conn)
    watcher.execute("SELECT 1 FROM fill LIMIT 1").fetchall()
    assert watcher.held_at_order_read == [False]
