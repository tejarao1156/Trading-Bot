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


def _placed(intent: OrderIntent, *traded: tuple[str, int]) -> PlacedOrder:
    """An order as a venue could report it: these contracts traded, per leg."""
    at = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    return PlacedOrder(
        order_id="o", idempotency_key="k", status=OrderStatus.PARTIALLY_FILLED,
        intent=intent, submitted_at=at, fills=[
            Fill(occ_symbol=sym, quantity=n, price=1.0, fees=0.0, filled_at=at)
            for sym, n in traded])


def test_a_ratio_leg_was_counted_in_contracts_not_in_units_of_the_order():
    """Contracts on a ratio leg are not units of the order.

    Built by hand, not by a producer, and the reason is what made the first
    version of this test decorative: ``SimulatedBroker.submit`` and
    ``WebullBroker._fills_from_row`` both fill every leg as ``units * ratio``,
    so on a 1x2 filled evenly the least-filled leg is always the ratio-1 leg
    and the division is never consulted. It decides the answer only when every
    leg has a ratio above one -- ``_legs_from_row`` sets a discovered leg's
    ratio from the venue's leg ``quantity`` -- or when a venue reports the legs
    of a combo unevenly mid-fill. Both are here.
    """
    q = quote()
    two_per_unit = _intent([Leg(quote=q, side=Side.SELL, ratio=2)], 3, 0.01)
    assert _placed(two_per_unit, (q.occ_symbol, -2)).leaves_quantity == 2, \
        "two contracts at two per unit is one unit of three sold, two left"

    lo = quote(strike=380.0)
    hi = quote(strike=400.0, occ_symbol="TSLA260918C00400000")
    one_by_two = _intent([Leg(quote=lo, side=Side.BUY),
                          Leg(quote=hi, side=Side.SELL, ratio=2)], 3, 2.0)
    order = _placed(one_by_two, (lo.occ_symbol, 3), (hi.occ_symbol, -4))
    assert order.leaves_quantity == 1, \
        "the short leg's 4 contracts are 2 units, so 2 of 3 filled, not 3"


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


def test_a_partial_sell_reported_a_different_amount_left_than_the_same_partial_buy():
    """Three of ten bought and three of ten sold leave the same seven.

    Both directions in one test, because each direction guards a different
    wrong fix. The defect this module is named after broke the sell (10 - -3 =
    13 left); the obvious repair of it -- adding the signed sum instead of
    subtracting it -- mends the sell and breaks the buy the same way. Only
    counting what filled without its sign gets both right.
    """
    buy = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=quote(ask_size=3), side=Side.BUY)], 10, 3.0),
        "buy-ten")
    sell = SimulatedBroker(clock=TRADING_TS).submit(
        _intent([Leg(quote=quote(bid_size=3), side=Side.SELL)], 10, 0.01),
        "sell-ten")

    assert (buy.filled_quantity, sell.filled_quantity) == (3, -3)
    assert (buy.leaves_quantity, sell.leaves_quantity) == (7, 7)


def test_an_overfilled_order_reported_less_than_nothing_left_or_more_than_it_was_sent_for():
    """A venue that reports more filled than was ordered leaves nothing, not less.

    The docstring promises "never negative, never above it", and until this
    test nothing held it to that. A fill reported twice -- a retry, a replay, a
    venue row read on both the open and the history endpoint -- is how a count
    runs past the order. Under the signed sum a BUY of 2 that reported 3 left
    -1, and a SELL of 2 that reported 3 left 5.
    """
    q = quote()
    buy = _placed(_intent([Leg(quote=q, side=Side.BUY)], 2, 3.0),
                  (q.occ_symbol, 2), (q.occ_symbol, 1))
    sell = _placed(_intent([Leg(quote=q, side=Side.SELL)], 2, 0.01),
                   (q.occ_symbol, -2), (q.occ_symbol, -1))

    assert (buy.leaves_quantity, sell.leaves_quantity) == (0, 0)
