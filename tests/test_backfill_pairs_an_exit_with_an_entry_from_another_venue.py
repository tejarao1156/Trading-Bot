"""The real-ledger replay paired a simulator exit with a Webull entry.

`replay_real_ledger` keyed its FIFO queue on ``occ_symbol`` alone and popped one
entry per exit fill whatever the exit's quantity. Measured read-only against
the live ledger on 2026-09-23: the Webull entries on TSLA260925C00402500 (@0.86),
C00400000 (@1.08) and C00397500 (@1.07) were closed at the simulator's prices
(0.62, 0.80, 1.01 -- one simulator fill each of qty -1, -2 and -3 at
2026-09-22 13:32:41) and reported as ``venue="webull"``, ``provenance="recorded"``,
while the real Webull closes at 0.60, 0.76 and 0.93 did not appear at all. That
blends a modelled fill price into a recorded one (CLAUDE.md 5) and misstates the
drive's real record.

A position exists at one venue, so an exit can only close a lot bought at that
same venue, and an exit of qty -N closes N contracts, oldest first.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import pathlib

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.learning import backfill as bf
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import quote

SYM = "TSLA260925C00402500"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


def _fill(conn, *, order_id, qty, price, at, venue, strategy=None, symbol=SYM):
    meta = {}
    if strategy is not None:
        meta = {"strategy": strategy, "carried_by": strategy, "confidence": 0.55,
               "drive": {"direction": "up", "move": 0.004, "session_open": 400.0}}
    q = quote(occ_symbol=symbol)
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY if qty > 0 else Side.SELL)],
                         quantity=abs(qty), limit_price=price, submitted_at=at,
                         meta=meta)
    fill = Fill(occ_symbol=symbol, quantity=qty, price=price, fees=0.0,
               filled_at=at, spread_at_fill=0.02, venue=venue)
    record_order(conn, PlacedOrder(order_id=order_id, idempotency_key=f"k-{order_id}",
                                   status=OrderStatus.FILLED, intent=intent,
                                   submitted_at=at, fills=[fill], venue=venue))


def _at(day, hh, mm):
    return dt.datetime(2026, 9, day, hh, mm, tzinfo=dt.UTC)


def test_a_simulator_exit_closes_a_webull_entry(conn):
    """The live case, reduced: the Webull lot must be closed by the Webull
    exit, and the simulator's fill must not stand in for it."""
    _fill(conn, order_id="e1", qty=1, price=0.86, at=_at(21, 13, 49),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="x_sim", qty=-1, price=0.62, at=_at(22, 13, 32),
          venue="simulator")
    _fill(conn, order_id="x_wb", qty=-1, price=0.60, at=_at(22, 17, 28),
          venue="webull")

    trades = bf.replay_real_ledger(conn)
    assert len(trades) == 1
    t = trades[0]
    assert t.venue == "webull"
    assert t.resolved is True
    assert t.exit_price == pytest.approx(0.60), (
        "a Webull lot was closed at the simulator's price")
    assert t.exit_at == _at(22, 17, 28)
    assert t.pnl_dollars == pytest.approx((0.60 - 0.86) * 100.0)


def test_a_multi_lot_exit_closes_only_one_lot(conn):
    """A qty -2 exit closes two single-contract lots, not one."""
    _fill(conn, order_id="e1", qty=1, price=1.08, at=_at(21, 14, 36),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="e2", qty=1, price=0.98, at=_at(21, 15, 6),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="x1", qty=-2, price=0.80, at=_at(22, 13, 32),
          venue="webull")

    trades = bf.replay_real_ledger(conn)
    assert [t.resolved for t in trades] == [True, True], (
        "the second lot was left open although the exit sold it")
    assert [t.entry_price for t in trades] == [1.08, 0.98]
    assert all(t.exit_price == pytest.approx(0.80) for t in trades)
    assert all(t.quantity == 1 for t in trades)
    assert sum(t.pnl_dollars for t in trades) == pytest.approx(
        (0.80 - 1.08) * 100.0 + (0.80 - 0.98) * 100.0)


def test_a_multi_lot_entry_is_closed_whole_by_its_first_single_exit(conn):
    """A qty 2 entry sold one at a time is two round trips of one contract,
    each at its own exit price -- not one round trip of two at the first."""
    _fill(conn, order_id="e1", qty=2, price=1.00, at=_at(21, 14, 0),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="x1", qty=-1, price=1.20, at=_at(21, 15, 0),
          venue="webull")
    _fill(conn, order_id="x2", qty=-1, price=0.70, at=_at(21, 16, 0),
          venue="webull")

    trades = bf.replay_real_ledger(conn)
    assert len(trades) == 2
    assert [t.quantity for t in trades] == [1, 1]
    assert [t.exit_price for t in trades] == [pytest.approx(1.20), pytest.approx(0.70)]
    assert sum(t.pnl_dollars for t in trades) == pytest.approx(20.0 - 30.0)


def test_an_exit_of_another_strategys_lot_closes_a_drive_lot(conn):
    """A position is fungible at its venue and FIFO is by fill time: the
    older non-drive lot is sold first, so the drive's lot is still open."""
    _fill(conn, order_id="n1", qty=1, price=0.50, at=_at(21, 13, 0),
          venue="webull", strategy="news")
    _fill(conn, order_id="d1", qty=1, price=0.90, at=_at(21, 14, 0),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="x1", qty=-1, price=0.55, at=_at(21, 15, 0),
          venue="webull")

    trades = bf.replay_real_ledger(conn)
    assert len(trades) == 1
    assert trades[0].entry_price == 0.90
    assert trades[0].resolved is False, (
        "the news lot's exit was booked as the drive's round trip")


def test_the_same_contract_at_two_venues_is_two_positions(conn):
    """Direction the other way: a legitimate simulator round trip is still
    reported, paired within the simulator, alongside the Webull one."""
    _fill(conn, order_id="s1", qty=1, price=1.22, at=_at(14, 13, 47),
          venue="simulator", strategy="opening_drive")
    _fill(conn, order_id="w1", qty=1, price=1.10, at=_at(14, 13, 48),
          venue="webull", strategy="opening_drive")
    _fill(conn, order_id="sx", qty=-1, price=0.57, at=_at(14, 13, 52),
          venue="simulator")
    _fill(conn, order_id="wx", qty=-1, price=1.30, at=_at(14, 14, 0),
          venue="webull")

    trades = bf.replay_real_ledger(conn)
    by_venue = {t.venue: t for t in trades}
    assert set(by_venue) == {"simulator", "webull"}
    assert by_venue["simulator"].exit_price == pytest.approx(0.57)
    assert by_venue["webull"].exit_price == pytest.approx(1.30)


def test_the_report_pools_simulator_and_webull_into_one_win_rate(tmp_path, monkeypatch,
                                                                 capsys):
    """The reader half: `scripts/backfill_opening_drive.py` printed one win
    rate over every round trip, simulator fill prices and Webull's together.
    Each venue now gets its own line, and neither is pooled."""
    db = tmp_path / "ledger.sqlite3"
    c = connect(str(db))
    migrate(c)
    _fill(c, order_id="s1", qty=1, price=1.00, at=_at(14, 13, 47),
          venue="simulator", strategy="opening_drive")
    _fill(c, order_id="sx", qty=-1, price=2.00, at=_at(14, 13, 52),
          venue="simulator")
    _fill(c, order_id="w1", qty=1, price=1.00, at=_at(15, 13, 47),
          venue="webull", strategy="opening_drive")
    _fill(c, order_id="wx", qty=-1, price=0.50, at=_at(15, 13, 52),
          venue="webull")
    c.commit()
    c.close()

    script = (pathlib.Path(bf.__file__).resolve().parents[3]
              / "scripts" / "backfill_opening_drive.py")
    spec = importlib.util.spec_from_file_location("backfill_opening_drive_venue", script)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "_fetch_daily_bars", lambda *_a, **_k: [])

    assert mod.main(["--db", str(db)]) == 0
    out = capsys.readouterr().out
    assert "win rate: 1/2" not in out, "simulator and Webull were pooled"
    assert "win rate [simulator]" in out and "1/1 = 100.0%" in out
    assert "win rate [webull]: 0/1 = 0.0%" in out
    assert "[webull] TSLA260925C00402500" in out
