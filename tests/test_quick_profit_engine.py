"""QUICK-PROFIT through the engine: the same sell path, the same order key, a pure replay.

The ladder decides in ``should_exit``; what the operator was promised is that the sale then goes
out exactly as a TARGET sale does -- a marketable limit that rounds in the direction that fills,
an idempotent order key, reconcile before the next decision, and a replay that re-submits
nothing. These tests drive ``Engine._run_exits``, the real exit stage, rather than the pure
function, because a rule nothing calls is not a rule.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import socket

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.exits import ExitRules, exit_limit, sellable_mark
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import read_round_trips
from tbot.storage.trades import rebuild_portfolio, record_order
from tests.test_exits_and_marks import NOW, _book, _engine, _snap
from tests.test_risk_rules import quote

OCC = "TSLA260925C00380000"
EXPIRY = dt.date(2026, 9, 25)
ON = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)


class Recorder(SimulatedBroker):
    """The simulator, keeping every order it was asked to place."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list = []
        self.placed: list = []

    def submit(self, intent, idempotency_key):
        self.sent.append((intent, idempotency_key))
        order = super().submit(intent, idempotency_key)
        self.placed.append(order)
        return order


def _scene(bid, ask, *, paid=1.20, rules=ON, quantity=1):
    q = quote(occ_symbol=OCC, expiry=EXPIRY, bid=bid, ask=ask, delta=0.30, theta=-0.05)
    pf = _book(OCC, price=paid, at=NOW - dt.timedelta(minutes=30))
    if quantity < 0:
        # The only way a short exists in this book: an over-sell replayed off a ledger (-2 against
        # a long 1 leaves -1), which is how BLIND-RUN-A found it.
        pf.apply_fill(Fill(occ_symbol=OCC, quantity=-2, price=paid, fees=0.04,
                           filled_at=NOW - dt.timedelta(minutes=10)),
                      fill_key="an-over-sell-the-ledger-replayed")
    snap = _snap([q], NOW)
    broker = Recorder(clock=NOW)
    eng = _engine(pf, snap, broker=broker, exit_rules=rules)
    return eng, broker, q, snap, pf


def test_a_quick_profit_exit_took_a_second_sell_path():
    """The mistake: a new reason with its own order construction, so it rounded, keyed,
    reconciled and recorded differently from the exit it was meant to be a sibling of.

    Driven for real: a lot $12 up goes out as ONE sell with the reason ``quick_profit``, priced
    by the very function the target uses, keyed by the very scheme the target uses; and the
    engine still contains exactly one place that builds a SELL leg and never names the reason.
    """
    eng, broker, q, snap, pf = _scene(1.32, 1.36)
    lines = eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)
    assert len(lines) == 1 and "quick_profit" in lines[0] and "[closed]" in lines[0], lines
    assert len(broker.sent) == 1
    intent, key = broker.sent[0]
    assert intent.meta["reason"] == "quick_profit" and intent.meta["exit"] is True
    assert intent.legs[0].side.value.lower() == "sell"
    assert intent.limit_price == exit_limit(q, "normal", sellable=sellable_mark(q.mid, q))
    assert pf.positions[OCC].quantity == 0, "the lot is gone"

    # Same scheme as a TARGET sale of the same lot: only the price in it differs.
    t_eng, t_broker, tq, t_snap, _ = _scene(1.78, 1.82)
    t_eng._run_exits(NOW, marks={OCC: tq.mid}, snapshot=t_snap)
    t_intent, t_key = t_broker.sent[0]
    assert t_intent.meta["reason"] == "target"
    head, _, tail = key.partition("|1.32|")
    t_head, _, t_tail = t_key.partition("|1.78|")
    assert (head, tail) == (t_head, t_tail), (key, t_key)
    assert set(intent.meta) == set(t_intent.meta)

    # One sell path in the engine, and it does not know the new reason exists.
    import tbot.engine as engine_mod
    src = pathlib.Path(engine_mod.__file__).read_text()
    assert src.count("side=Side.SELL") == 1, "a second place builds a sell order"
    assert "QUICK_PROFIT" not in src and "quick_profit" not in src


def test_a_quick_profit_below_twelve_dollars_sent_an_order():
    """One cent short of the bid that fires: nothing is sent, the position is held."""
    eng, broker, q, snap, pf = _scene(1.31, 1.35)
    assert eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap) == []
    assert broker.sent == [] and pf.positions[OCC].quantity == 1


def test_the_switch_off_sent_a_quick_profit_order_through_the_engine():
    """With the switch off a lot $12 up is held, through the real exit stage."""
    eng, broker, q, snap, _pf = _scene(1.32, 1.36, rules=ExitRules(quick_profit_enabled=False))
    assert eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap) == []
    assert broker.sent == []


def test_a_short_leg_was_sold_by_the_quick_profit_rule_through_the_engine():
    """The engine-level half of the short-leg guard. A book that is SHORT a contract is a ledger
    inconsistency this bot never closes by selling; whatever the bid does, no order goes out, and
    the exit stage says BOOK SHORT. (The function-level gate is in test_quick_profit_ladder.)"""
    eng, broker, q, snap, pf = _scene(1.32, 1.36, paid=0.95, quantity=-1)
    assert pf.positions[OCC].quantity == -1
    lines = eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)
    assert broker.sent == [], "an order went out against a short book"
    assert any("BOOK SHORT" in f for f in eng.exit_findings()), lines


def test_the_quick_profit_sold_a_lot_this_process_does_not_hold_at_the_venue():
    """Per venue: only the venue holding the lot sells it. A lot held at one venue and a process
    wired to another is refused exactly as a target sale is, and nothing is submitted."""
    q = quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.32, ask=1.36, delta=0.30, theta=-0.05)
    pf = Portfolio(starting_cash=500.0)
    pf.apply_fill(Fill(occ_symbol=OCC, quantity=1, price=1.20, fees=0.04,
                       filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.04,
                       venue="webull"), fill_key="entry:elsewhere")
    snap = _snap([q], NOW)
    broker = Recorder(clock=NOW)            # a "simulator" venue
    eng = _engine(pf, snap, broker=broker, exit_rules=ON)
    lines = eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)
    assert broker.sent == [], "a sell went to a venue that does not hold the lot"
    assert lines and "REFUSED" in lines[0], lines


def test_a_replay_of_the_quick_profit_exit_resubmitted_an_order(tmp_path, monkeypatch):
    """CLAUDE.md section 6: replay is pure. Rebuilding the book from the event log of a
    quick-profit round trip must not submit an order, call a model or touch the network, must
    reproduce the book to the cent, and must not turn the finished exit into a new decision."""
    eng, broker, q, snap, pf = _scene(1.32, 1.36)
    entry = Fill(occ_symbol=OCC, quantity=1, price=1.20, fees=0.04,
                 filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.04)
    eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap)
    sold = broker.placed[0]
    assert sold.fills and pf.positions[OCC].quantity == 0

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    buy = SimulatedBroker(clock=entry.filled_at)
    from tbot.risk.order import Leg, OrderIntent, Side
    bought = buy.submit(OrderIntent(
        legs=[Leg(quote=quote(occ_symbol=OCC, expiry=EXPIRY, bid=1.16, ask=1.20), side=Side.BUY)],
        quantity=1, limit_price=1.20, submitted_at=entry.filled_at, profit_target=100.0),
        "buy-1")
    record_order(conn, bought)
    record_order(conn, sold)

    def forbidden(*_a, **_k):
        raise AssertionError("the replay reached for the network or a broker")

    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(SimulatedBroker, "submit", forbidden)
    first = rebuild_portfolio(conn, 500.0)
    second = rebuild_portfolio(conn, 500.0)
    assert first.positions[OCC].quantity == 0
    assert first.cash == second.cash
    # The book is the live book, to the cent: same buy, same sell, same fees.
    assert first.cash == pytest.approx(500.0 - bought.fills[0].price * 100
                                       - bought.fills[0].fees
                                       + sold.fills[0].price * 100 - sold.fills[0].fees)
    assert first.cash > 500.0 - 1.0, "a +$12 round trip leaves the book ahead of where it began"

    # Applying the stored sell again is a no-op: the fill key is spent.
    again = first.apply_order(sold)
    assert not again and first.positions[OCC].quantity == 0

    # The reason survived the log, so the page can say it after a restart.
    trips = read_round_trips(conn)[0]
    assert [t.why_sold["reason"] for t in trips] == ["quick_profit"]

    # A fresh engine over the rebuilt, flat book sends nothing: replay is not a decision.
    monkeypatch.undo()
    fresh = Recorder(clock=NOW)
    fresh_eng = _engine(first, snap, broker=fresh, exit_rules=ON)
    assert fresh_eng._run_exits(NOW, marks={OCC: q.mid}, snapshot=snap) == []
    assert fresh.sent == []
    conn.close()
