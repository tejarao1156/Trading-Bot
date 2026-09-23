"""Venue fill discovery: whole contracts, and one order is one trade.

Two findings from BLIND-RUN-A 2026-09-22 (survivors 4 and 9), both on the path
that books what ``reconcile`` reports and this ledger does not hold.

* ``_unbooked_deltas`` started from ``booked = 0.0`` and parsed key tails with
  ``float``, so every discovered fill booked a *float* quantity. It flowed
  into ``Position.quantity`` and then into the exit's ``OrderIntent.quantity``
  (declared ``int``); ``WebullBroker._order_payload`` sends
  ``str(intent.quantity)``, so the venue would have been asked to sell
  ``"2.0"`` contracts, and the exit key spelled ``|2.0|`` live against ``|2|``
  after a restart -- two client order ids for one decision.
* ``_charge_discovered_entry`` called ``_charge_entry`` for every positive
  delta, and ``_charge_entry`` adds one to the day's trade count per call. One
  venue order that grew from 1 of 2 to 2 of 2 across two reconciles counted
  as two trades.
"""
import datetime as dt
from dataclasses import replace

import pytest

from tbot.engine import VENUE_FILL_KEY_PREFIX
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tests.test_venue_discovery import (
    OCC,
    OPEN,
    ScriptedVenue,
    engine_for,
    foreign_order,
    quote,
    snapshot_of,
)


class _RecordingVenue(ScriptedVenue):
    """A scripted venue that also keeps what it was asked to sell."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.submitted: list[tuple] = []

    def submit(self, intent, idempotency_key):
        self.submitted.append((intent, idempotency_key))
        return super().submit(intent, idempotency_key)


# ===================================== survivor 4: "2.0" contracts
def test_a_discovered_fill_books_a_whole_number_of_contracts():
    """The book, and the exit built from it, carry ``int`` -- not ``2.0``."""
    pf = Portfolio(starting_cash=2000.0)
    partial = foreign_order(qty=1, price=1.42, venue="simulator")
    venue = _RecordingVenue(extra=[partial], clock=OPEN)
    eng = engine_for(venue, portfolio=pf, snapshot=snapshot_of(quote()))
    eng.tick(OPEN)
    assert pf.positions[OCC].quantity == 1
    assert type(pf.positions[OCC].quantity) is int, (
        "a discovered fill booked a float quantity")

    # The same order grows to 2 of 2: the delta must be whole as well.
    venue.extra = [replace(partial,
                           fills=[replace(partial.fills[0], quantity=2)])]
    eng.tick(OPEN + dt.timedelta(minutes=1))
    assert pf.positions[OCC].quantity == 2
    assert type(pf.positions[OCC].quantity) is int

    # And the exit sells a whole number, under the key a restart would spell.
    eng.exit_rules = ExitRules()
    venue.extra = []
    crashed = snapshot_of(quote(bid=0.40, ask=0.44))       # -70%: the stop
    eng.fetch_chain = lambda now: crashed
    eng.marks = lambda: {OCC: 0.42}
    eng.tick(OPEN + dt.timedelta(minutes=2))
    exits = [(i, k) for i, k in venue.submitted if i.meta.get("exit")]
    assert exits, "the stop should have produced an exit"
    intent, key = exits[0]
    assert type(intent.quantity) is int and intent.quantity == 2
    assert "|2|" in key and "|2.0|" not in key, key


# ============================== survivor 9: one order counted as two trades
def test_one_venue_order_that_grows_is_one_trade_not_two():
    """Partial, cancel timed out, remainder filled later: one order.

    The spend is charged per delta, which is right -- each contract costs
    what it cost. The trade count is per *order*, and it was charged per
    delta too, closing R16's daily trade limit early by one per growth.
    """
    pf = Portfolio(starting_cash=2000.0)
    partial = foreign_order(qty=1, price=1.42)
    venue = ScriptedVenue(extra=[partial], clock=OPEN)
    eng = engine_for(venue, portfolio=pf, snapshot=snapshot_of(quote()))

    eng.tick(OPEN)
    assert eng._entries_by_day.get(OPEN.date()) == 1

    venue.extra = [replace(partial,
                           fills=[replace(partial.fills[0], quantity=2)])]
    eng.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 2
    assert eng._entries_by_day.get(OPEN.date()) == 1, (
        "one venue order that grew was counted as two trades")
    assert eng._spend_by_day.get(OPEN.date()) == pytest.approx(284.0), (
        "both contracts' premium is still charged")


def test_two_different_venue_orders_are_still_two_trades():
    """Requirement zero: the fix counts per order, not less than per order."""
    pf = Portfolio(starting_cash=2000.0)
    first = foreign_order(order_id="a" * 32, qty=1, price=1.42)
    venue = ScriptedVenue(extra=[first], clock=OPEN)
    eng = engine_for(venue, portfolio=pf, snapshot=snapshot_of(quote()))
    eng.tick(OPEN)

    second = foreign_order(order_id="b" * 32, qty=1, price=1.40)
    venue.extra = [first, second]
    eng.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 2
    assert eng._entries_by_day.get(OPEN.date()) == 2
    assert any(k.startswith(VENUE_FILL_KEY_PREFIX)
               for k in pf.booked_under(VENUE_FILL_KEY_PREFIX))
