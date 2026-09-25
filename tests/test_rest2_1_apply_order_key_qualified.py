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
from tbot.storage.db import connect, migrate
from tbot.storage.trades import rebuild_portfolio, record_order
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


def test_a_bare_key_ledger_was_booked_twice_after_a_restart(tmp_path):
    """REST2-1 round 2, N1: a restart replaying a pre-qualifier ledger row
    must not double the quantity when the same order is re-applied and
    re-recorded.

    All 53 rows in the live ledger carry the bare ``"{idempotency_key}:{i}"``
    shape written before the cumulative qualifier existed. Both
    ``Portfolio.apply_order`` and ``storage.trades.record_order`` now write
    the qualified ``"{key}:{i}:{cumulative}"`` shape, but each must still
    read a bare key it finds already on record as "the whole cumulative
    then known" -- not as unrelated to the qualified key it is about to
    write -- or a restart that replays a bare-key row followed by this
    process re-applying and re-recording the identical order double-books
    it: once under the bare key at boot, again under the freshly qualified
    one.
    """
    key = "entry|2026-09-03|TSLA260918C00380000:Side.BUY:1|1|1.42#0"
    order = _order(1, key=key)

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    record_order(conn, order)
    # Rewrite the row this just wrote into the pre-qualifier bare shape, so
    # this ledger looks exactly like the 53 live rows that predate the
    # qualifier -- the case a restart must survive.
    conn.execute(
        "UPDATE fill SET idempotency_key = ? WHERE idempotency_key LIKE ?",
        (f"{key}:0", f"{key}:0:%"),
    )

    pf = rebuild_portfolio(conn, 2000.0)
    assert pf.positions[OCC].quantity == 1

    # The restarted process re-applies and re-records the identical order --
    # exactly what a reconcile of a still-open order does at boot.
    applied = pf.apply_order(order)
    record_order(conn, order)

    assert applied == 0, "a bare-key ledger row was re-booked as new"
    assert pf.positions[OCC].quantity == 1, (
        f"re-applying a bare-key ledger row after a restart left the book "
        f"holding {pf.positions[OCC].quantity}, not 1")
    rows = conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0]
    assert rows == 1, "re-recording an already-booked bare-key fill added a ledger row"
    conn.close()


def test_a_cumulative_fill_was_booked_twice_under_a_qualified_key():
    """REST2-1 round 2, N2: apply_order books cumulative quantity instead of
    the change.

    A venue's fill carries the *cumulative* filled quantity for its leg
    (``WebullBroker._fills_from_row`` reads ``cumulative_quantity``).
    Qualifying the key by that cumulative and then applying the fill
    unmodified books the whole new cumulative on every call, not the amount
    that is actually new: the same order applied at 1 of 2 and then, on a
    later call (the lost-reply retry path this group also fixed, reading
    the same order again), at 2 of 2 must hold 2 contracts, not 1 + 2 = 3.
    """
    key = "entry|2026-09-03|TSLA260918C00380000:Side.BUY:1|2|1.42#0"
    pf = Portfolio(starting_cash=2000.0)

    partial = _order(1, key=key)
    applied_first = pf.apply_order(partial)
    assert applied_first == 1
    assert pf.positions[OCC].quantity == 1

    whole = _order(2, key=key)
    applied_second = pf.apply_order(whole)

    assert applied_second == 1, (
        "the second call should book only the one-contract delta, not a "
        "fresh cumulative")
    assert pf.positions[OCC].quantity == 2, (
        f"the same order was booked twice under a qualified key: the book "
        f"holds {pf.positions[OCC].quantity}, not 2")
