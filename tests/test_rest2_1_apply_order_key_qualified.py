"""BLIND-RUN-REST2, survivor 101: a remainder booked by ``apply_order`` was
never re-checked once a later reconcile reported the same order at a larger
cumulative.

``Engine._unbooked_deltas`` already handles a genuinely discovered order's
growing cumulative correctly, because a discovered fill is booked under
``"{base}:{i}:{cumulative}"`` -- the qualified key -- and a later, larger
cumulative parses the tail and computes the true delta.
``Portfolio.apply_order``, the path the engine's own submit uses, booked
under the bare ``"{idempotency_key}:{i}"`` instead. ``_unbooked_deltas``
treats that unqualified shape as "the full cumulative now known" -- the
conservative reading when the true original quantity cannot be recovered --
but "now known" is read off THIS call's cumulative, so
``delta = cumulative - cumulative`` is zero every time, and a remainder that
arrives after the cycle that submitted it is silently dropped forever: the
venue holds it, this book never learns of it, and the exit stage never sees
it either.

Nothing here touches a venue. ``PlacedOrder`` and ``Fill`` are built by hand;
the second cycle's ``ScriptedVenue`` reports the SAME order, not-discovered,
carrying the engine's own idempotency key -- exactly how ``reconcile``
returns an order this process placed (see ``Engine._fill_key_base``).
"""
import datetime as dt
from dataclasses import replace

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote
from tests.test_venue_discovery import ScriptedVenue, engine_for

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
OCC = "TSLA260918C00380000"


def _order(qty: int, *, key: str) -> PlacedOrder:
    q = quote(occ_symbol=OCC, expiry=dt.date(2026, 9, 18))
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=2,
                         limit_price=1.42, submitted_at=OPEN,
                         profit_target=50.0, quote_age_s=30.0,
                         underlying_age_s=5.0)
    return PlacedOrder(
        order_id="ORD-1", idempotency_key=key,
        status=(OrderStatus.PARTIALLY_FILLED if qty < 2
               else OrderStatus.FILLED),
        intent=intent, submitted_at=OPEN,
        fills=[Fill(occ_symbol=OCC, quantity=qty, price=1.42, fees=0.05,
                    filled_at=OPEN, venue="webull")],
        venue="webull", venue_order_id="WB-1", discovered=False)


def test_a_remainder_the_submit_path_booked_partial_is_not_lost_to_a_later_reconcile():
    key = "entry|2026-09-03|TSLA260918C00380000:Side.BUY:1|2|1.42#0"
    pf = Portfolio(starting_cash=2000.0)

    # This process's own submit filled 1 of 2, and its own exit/entry code
    # booked it directly through `apply_order` -- not through discovery.
    partial = _order(1, key=key)
    pf.apply_order(partial)
    assert pf.positions[OCC].quantity == 1

    # A later reconcile reports the SAME order -- the engine's own key,
    # `discovered=False`, exactly as `_fill_key_base` describes -- now
    # FILLED 2 of 2.
    whole = _order(2, key=key)
    eng = engine_for(ScriptedVenue(extra=[whole], clock=OPEN), portfolio=pf)
    eng.tick(OPEN + dt.timedelta(minutes=1))

    assert pf.positions[OCC].quantity == 2, (
        "the remainder was dropped: the book holds "
        f"{pf.positions[OCC].quantity} while the venue reported 2, and "
        "nothing anywhere says so")


def test_the_same_cumulative_reported_twice_through_apply_order_still_books_once():
    """The qualifier must not cost the idempotency the bare key provided."""
    key = "entry|2026-09-03|TSLA260918C00380000:Side.BUY:1|2|1.42#0"
    pf = Portfolio(starting_cash=2000.0)
    order = _order(2, key=key)

    applied_first = pf.apply_order(order)
    applied_second = pf.apply_order(replace(order))

    assert applied_first == 1
    assert applied_second == 0, "the same order booked twice through apply_order"
    assert pf.positions[OCC].quantity == 2
