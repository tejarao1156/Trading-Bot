"""A venue order that never filled left no ``order_events`` row (AC-1, G-VENUE-2b).

``Engine._book_discovered`` opened with ``if not order.fills: continue``. That
guard is right about *booking* -- there is nothing to put in the book -- and
wrong about *recording*: the order was skipped before ``_record``/``on_order``,
so a cancelled standing sell, a rejected entry and an entry whose ``submit``
was lost at place never reached ``record_order``. Measured on the live ledger
2026-09-28: ``order_events`` held zero rows for four venue orders
(8eba7630, ec2fb9bc, 2ed13b15, ccb1f0c8). G-VENUE-2 made ``record_order`` and
the Webull ``reconcile`` handle a fill-less order and its verifier proved that
at their own layers; the engine between them still dropped it, so "every venue
order gets an order_events row" was false end to end.

These tests drive the engine exactly as ``app.build`` wires it:
``on_order`` -> ``record_order`` and ``known_order_key`` -> ``order_key_for``.
"""
import datetime as dt
import sqlite3
from dataclasses import replace

import pytest

from tbot.broker.base import OrderStatus
from tbot.engine import VENUE_FILL_KEY_PREFIX
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    load_fills,
    order_key_for,
    rebuild_portfolio,
    record_order,
    record_protective_event,
)
from tests.test_venue_discovery import (
    OCC,
    OPEN,
    ScriptedVenue,
    engine_for,
    foreign_order,
    quote,
    snapshot_of,
)

COID = "8eba7630" + "0" * 24
BASE = f"{VENUE_FILL_KEY_PREFIX}|webull|{COID}"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def fill_less(status: OrderStatus, *, order_id: str = COID, qty: int = -1,
              discovered: bool = True):
    """A venue order with no execution: the shape ``reconcile`` returns for a
    cancelled standing sell or an entry that never filled."""
    o = foreign_order(order_id=order_id, qty=qty)
    return replace(o, fills=[], status=status, discovered=discovered)


def _cycle(ledger, pf, reported, minute: int = 0, **kw):
    eng = engine_for(ScriptedVenue(extra=list(reported), clock=OPEN),
                     portfolio=pf, snapshot=snapshot_of(quote()),
                     on_order=lambda o: record_order(ledger, o),
                     known_order_key=lambda oid: order_key_for(ledger, oid),
                     **kw)
    return eng, eng.tick(OPEN + dt.timedelta(minutes=minute))


def _events(ledger, order_id=None):
    sql = "SELECT order_id, event_type, idempotency_key, seq FROM order_events"
    if order_id is not None:
        return ledger.execute(sql + " WHERE order_id = ?", (order_id,)).fetchall()
    return ledger.execute(sql).fetchall()


def test_a_fill_less_venue_order_left_no_order_event(ledger):
    """The defect, driven through the engine: a cancelled SELL the venue reports."""
    _cycle(ledger, Portfolio(starting_cash=2000.0),
           [fill_less(OrderStatus.CANCELLED)])
    rows = _events(ledger)
    assert [(r[0], r[1]) for r in rows] == [(COID, "cancelled")], (
        "the venue reported an order and the ledger holds no order_events row "
        "for it: 'every venue order gets a row' is false end to end")
    assert rows[0][2] == BASE, "filed under the venue-anchored natural key"
    assert load_fills(ledger) == [], "an order that filled nothing has no fill row"


@pytest.mark.parametrize("status,event", [
    (OrderStatus.CANCELLED, "cancelled"),
    (OrderStatus.REJECTED, "rejected"),
    (OrderStatus.EXPIRED, "expired"),
    (OrderStatus.ACCEPTED, "accepted"),
])
def test_every_fill_less_status_gets_its_own_event_word(ledger, status, event):
    _cycle(ledger, Portfolio(starting_cash=2000.0), [fill_less(status)])
    assert [r[1] for r in _events(ledger, COID)] == [event]


def test_a_fill_less_order_touches_neither_the_book_nor_the_learning_lists(ledger):
    """Recording is not booking: cash, positions and the trade count stay put."""
    pf = Portfolio(starting_cash=2000.0)
    eng, result = _cycle(ledger, pf, [fill_less(OrderStatus.CANCELLED, qty=1)])
    assert pf.positions == {} and pf.cash == pytest.approx(2000.0)
    assert result.discovered == [], "no VENUE FILL line for an order that did not fill"
    assert eng.trades_today(OPEN) == 0
    assert rebuild_portfolio(ledger, 2000.0).positions == {}


def test_a_fill_less_order_reported_every_cycle_is_written_once(ledger):
    """Every cycle re-reads the venue's history; the row must not multiply, and
    the ledger must not be asked to re-write what it already holds."""
    order = fill_less(OrderStatus.CANCELLED)
    pf = Portfolio(starting_cash=2000.0)
    writes: list[str] = []

    def spy(o):
        writes.append(o.order_id)
        return record_order(ledger, o)

    for minute in range(4):
        eng = engine_for(ScriptedVenue(extra=[order], clock=OPEN), portfolio=pf,
                         snapshot=snapshot_of(quote()), on_order=spy,
                         known_order_key=lambda oid: order_key_for(ledger, oid))
        eng.tick(OPEN + dt.timedelta(minutes=minute))
    assert len(_events(ledger, COID)) == 1
    assert writes == [COID], (
        "the ledger was written again for an order it already holds")


def test_a_lost_at_place_entry_that_never_filled_is_recorded(ledger):
    """The other named case: an entry the venue holds and this process lost.
    It comes back as this process's own order (not discovered), fill-less."""
    lost = fill_less(OrderStatus.REJECTED, qty=1, discovered=False)
    lost = replace(lost, idempotency_key="entry|2026-09-28|TSLA|1|0.87#0")
    _cycle(ledger, Portfolio(starting_cash=2000.0), [lost])
    rows = _events(ledger, COID)
    assert [(r[1], r[2]) for r in rows] == [
        ("rejected", "entry|2026-09-28|TSLA|1|0.87#0")]


def test_an_order_the_ledger_already_holds_is_not_written_a_second_time(ledger):
    """Requirement zero, both directions. A standing sell this process wrote a
    protective lifecycle for already has ``order_events`` rows under its id
    (seq 0 is taken). Writing another seq-0 row would violate
    ``UNIQUE(order_id, seq)`` and ``record_order`` would answer False -- an ERROR
    line every cycle. It is already recorded; leave it alone."""
    opened = OPEN - dt.timedelta(hours=1)
    assert record_protective_event(
        ledger, venue="webull", occ_symbol=OCC, opened_at=opened, gen=0,
        event_type="created", order_id=COID, occurred_at=opened)
    before = _events(ledger, COID)
    calls: list = []
    eng = engine_for(
        ScriptedVenue(extra=[fill_less(OrderStatus.CANCELLED)], clock=OPEN),
        portfolio=Portfolio(starting_cash=2000.0),
        snapshot=snapshot_of(quote()),
        on_order=lambda o: calls.append(o) or record_order(ledger, o),
        known_order_key=lambda oid: order_key_for(ledger, oid))
    eng.tick(OPEN)
    assert calls == [], "recorded an order the ledger already had a row for"
    assert _events(ledger, COID) == before


def test_an_order_recorded_fill_less_still_books_when_it_later_fills(ledger):
    """Requirement zero, the other direction: the row written for a fill-less
    order must not stand between the same order and its fill. The fill books
    once, under the key the row was filed with, and survives a restart."""
    working = fill_less(OrderStatus.ACCEPTED, qty=1)
    pf = Portfolio(starting_cash=2000.0)
    _cycle(ledger, pf, [working], 0)
    assert pf.positions == {}

    filled = foreign_order(order_id=COID, qty=1, price=1.42)
    _eng, result = _cycle(ledger, pf, [filled], 1)
    assert pf.positions[OCC].quantity == 1
    assert any("VENUE FILL" in line for line in result.discovered)
    assert len(load_fills(ledger)) == 1
    assert len(_events(ledger, COID)) == 1, "one order, one row"

    # A restart replays the book and the same report is a no-op.
    pf2 = rebuild_portfolio(ledger, 2000.0)
    assert pf2.positions[OCC].quantity == 1
    cash = pf2.cash
    _cycle(ledger, pf2, [filled], 5)
    assert pf2.positions[OCC].quantity == 1 and pf2.cash == pytest.approx(cash)


def test_an_unreadable_ledger_does_not_record_and_does_not_raise(ledger):
    """Asking the ledger raised: nothing is written blind, the cycle survives,
    and the order is retried next cycle when the ledger answers."""
    def broken(_oid):
        raise sqlite3.OperationalError("database is locked")

    calls: list = []
    eng = engine_for(
        ScriptedVenue(extra=[fill_less(OrderStatus.CANCELLED)], clock=OPEN),
        portfolio=Portfolio(starting_cash=2000.0),
        snapshot=snapshot_of(quote()),
        on_order=lambda o: calls.append(o), known_order_key=broken)
    result = eng.tick(OPEN)
    assert calls == []
    assert not any(e.startswith("discovery:") for e in result.errors)
