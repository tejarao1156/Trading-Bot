"""``already_held`` is a bare prefix check, not a magnitude one -- and skipping
``apply_order`` on its say-so could lose a real fill.

BLIND-RUN-DEFERRED survivor REST2-1b, index 33: the comment above the exit
path's ``if not already_held:`` guard (engine.py, around what is now
2508-2545) claimed two things, and traced both were false.

1. That ``Portfolio.apply_order``'s own dedup is an *exact* key match. It is
   not, and has not been since ``apply_order`` started qualifying keys by
   cumulative: it dedups by *prefix*, through ``broker.base.booked_delta``,
   exactly the same rule ``Engine._unbooked_deltas`` and
   ``storage.trades.record_order`` use.
2. That ``test_an_exit_that_booked_nothing_was_reported_closed`` guards
   removing the ``if not already_held:`` line. It does not: that test's own
   mismatch is caught by fully-matched already-booked fills, where
   ``apply_order`` is a true no-op either way, so the guard's presence or
   absence is invisible to it.

Tracing *why* the guard is not merely redundant, rather than fixing only the
prose: ``already_held`` is computed from
``Portfolio.booked_under(f"{order.idempotency_key}:{i}")``, which asks only
"does any key with this prefix exist" -- true the instant *any* fraction of a
leg is booked, never mind how much. A leg already booked at 1-of-2 under
``{key}:0:1``, whose order this cycle reports 2-of-2 filled under the very
same id -- a growing cumulative under a key this book has partially seen
before, exactly the shape a rediscovered or resubmitted order carries -- reads
``already_held=True`` from that check alone. The guard then skips
``apply_order`` entirely, and the second contract is never booked: the venue
sold the whole position and this book keeps believing half of it is still
open. ``apply_order``'s own ``booked_delta`` check, asked the identical
question, would have found the real delta and booked exactly that -- which is
what removing the guard restores. ``apply_order`` is idempotent by
construction (``booked_delta`` returns ``None`` once a leg's cumulative is
already fully covered), so calling it unconditionally can only book what is
missing; it can never double-book what is already there.
"""
import datetime as dt

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_a_second_round_trip_reused_the_first_exits_key import (
    CORRECTED,
    _HandsBackABookedOrder,
    _q,
)
from tests.test_exits_and_marks import HELD, NOW, _engine, _snap


def test_a_larger_cumulative_under_an_already_seen_key_was_never_booked():
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=2, price=2.28, fees=0.04,
             filled_at=NOW - dt.timedelta(hours=1), spread_at_fill=0.10),
        fill_key="opened-before-these-tests")
    # 1 of the 2 already sold and booked earlier this session, under leg 0 of
    # this exit's own idempotency key -- a partial fill from a prior cycle.
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=-1, price=1.01, fees=0.04,
             filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.10),
        fill_key="exit-key:0:1")
    assert pf.positions[HELD].quantity == 1

    # This cycle's submit is answered under the SAME id, now reporting the
    # whole 2-of-2 filled -- the cumulative grew since the partial booking.
    order = PlacedOrder(
        order_id="sim-grown", idempotency_key="exit-key",
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=_q(), side=Side.SELL)], quantity=2,
                           limit_price=1.00, submitted_at=NOW),
        submitted_at=NOW,
        fills=[Fill(occ_symbol=HELD, quantity=-2, price=1.01, fees=0.04,
                    filled_at=NOW, spread_at_fill=0.10)])
    broker = _HandsBackABookedOrder(order)
    eng = _engine(pf, _snap([_q()]), broker=broker)

    eng._run_exits(NOW, marks={HELD: CORRECTED}, snapshot=_snap([_q()]))

    held = pf.positions.get(HELD)
    assert held is None or held.quantity == 0, (
        "the venue reported the whole position sold under an id this book had "
        f"partially booked before, and it is still held: {held}")
