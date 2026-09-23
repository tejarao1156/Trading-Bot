"""A partially filled SELL said more was still working than it was sent for.

Fill quantities are signed -- a sell fills ``-n`` in the simulator
(``simulator.py``) and in the Webull adapter alike -- and
``PlacedOrder.leaves_quantity`` was ``intent.quantity - filled_quantity`` over
that signed sum. A SELL for 3 that filled 1 therefore reported ``-1`` filled
and ``4`` left, and ``Engine._cancel_remainder`` logged "cancelled 4 of 3 still
working". A 1x1 spread that filled completely summed ``+1`` and ``-1`` to zero
and reported the whole order still working.

Measured, not assumed: the probe was ``SimulatedBroker`` with ``bid_size=1``,
which printed ``partially_filled -1 4`` (BLIND-RUN-A, 2026-09-22, #29).

``filled_quantity`` keeps its sign on purpose. Its two readers in the adapter
already wrap it in ``abs()``, and ``tests/test_boot_venue_guard.py`` asserts the
``-3`` of a filled sell; what was wrong is the arithmetic built on top of it.
``leaves_quantity`` now counts what filled in whole units of the order, per leg
and unsigned, and a combo is filled only as far as its least-filled leg.
"""
import datetime as dt

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_risk_rules import TRADING_TS, quote


def _intent(legs, quantity: int, limit: float) -> OrderIntent:
    return OrderIntent(legs=legs, quantity=quantity, limit_price=limit,
                       submitted_at=TRADING_TS, profit_target=1000.0)


def test_a_partially_filled_sell_reported_more_still_working_than_it_was_sent_for():
    """The finder's probe, as a test: SELL 3 into a bid one contract deep."""
    q = quote(bid_size=1)
    order = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=q, side=Side.SELL)], 3, 0.01), "sell-three")

    assert order.status is OrderStatus.PARTIALLY_FILLED, order.reject_reason
    assert order.filled_quantity == -1, "the sign of a sell is kept"
    assert order.leaves_quantity == 2, \
        "one of three sold leaves two, not four"


def test_a_filled_spread_reported_the_whole_order_still_working():
    """+1 on one leg and -1 on the other is one spread filled, not zero."""
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000", bid=0.60,
               ask=0.62)
    order = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=lo, side=Side.BUY), Leg(quote=hi, side=Side.SELL)],
                1, 2.0), "spread")

    assert order.status is OrderStatus.FILLED
    assert order.leaves_quantity == 0


def test_a_ratio_leg_was_counted_in_contracts_not_in_units_of_the_order():
    """A 1x2 filled three times is 3 of the order; its short leg traded 6."""
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000", bid=0.60,
               ask=0.62)
    order = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=lo, side=Side.BUY),
                 Leg(quote=hi, side=Side.SELL, ratio=2)], 3, 2.0), "ratio")

    filled = {f.occ_symbol: f.quantity for f in order.fills}
    assert filled == {lo.occ_symbol: 3, hi.occ_symbol: -6}, filled
    assert order.leaves_quantity == 0


def test_a_combo_with_one_leg_short_of_the_other_was_counted_as_filled():
    """A combo is filled only as far as its least-filled leg.

    A venue can report the legs of one combo unevenly mid-fill; counting the
    fuller leg, or an average, would call part of an order a whole one.
    """
    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000")
    intent = _intent([Leg(quote=lo, side=Side.BUY),
                      Leg(quote=hi, side=Side.SELL)], 3, 2.0)
    at = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    order = PlacedOrder(
        order_id="o", idempotency_key="k", status=OrderStatus.PARTIALLY_FILLED,
        intent=intent, submitted_at=at, fills=[
            Fill(occ_symbol=lo.occ_symbol, quantity=3, price=1.4, fees=0.0,
                 filled_at=at),
            Fill(occ_symbol=hi.occ_symbol, quantity=-1, price=0.6, fees=0.0,
                 filled_at=at),
        ])

    assert order.leaves_quantity == 2


def test_a_partial_buy_still_reports_what_is_left():
    """The direction that was already right, and must stay right."""
    q = quote(ask_size=3)
    order = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=q, side=Side.BUY)], 10, 3.0), "buy-ten")

    assert order.filled_quantity == 3
    assert order.leaves_quantity == 7


def test_an_order_with_no_fills_reports_all_of_it_left():
    q = quote()
    order = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=q, side=Side.SELL)], 2, 9.0), "resting")

    assert order.fills == []
    assert order.leaves_quantity == 2
