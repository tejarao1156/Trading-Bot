"""A cycle that actually closed the position was reported as a non-fill,
because the branch that decides how to log and count a cycle was not updated
to match REST2-1b#33's fix to *booking* it.

``already_held`` (engine.py, computed just above what is now the
``if already_held and not booked:`` guard) is the same coarse prefix check
``test_a_larger_cumulative_under_an_already_seen_key_was_never_booked``
documents: true the moment *any* fraction of a leg's key exists, never mind
how much. REST2-1b#33 made ``apply_order`` run unconditionally so a growing
cumulative under an already-partially-booked key is booked correctly -- but
the branch immediately below it still asked only the coarse question. A leg
booked 1-of-2 under ``exit-key:0:1``, whose order this cycle reports 2-of-2
under the same id, has ``already_held=True`` (some fraction of the prefix was
seen before) even though ``apply_order`` just booked the *second* contract and
closed the position. The old branch could not tell "nothing moved" from "the
position just closed" and reported both the same way: "NOT SENT ... the
position is still open", counted as a non-fill via
``_count_the_non_fill(occ, replace(order, fills=[]))``, and skipped the
accurate ``_exit_outcome`` line the normal-fill path uses.

That false "still open" is exactly what feeds
``Engine._unfilled_exit_cycles`` and, at three consecutive cycles,
``exit_findings()``'s "EXIT NOT FILLING" line -- one of
``storage.shadow.DESK_BLOCKED_MARKERS``, which learning uses to exclude a
cycle as degraded. A cycle that actually closed the position at accurate P&L
would have been flagged as the desk wanting out and failing to get out.

The fix reads ``Portfolio.apply_order``'s own return (how many legs it just
booked something *new* for) instead of trusting the coarse prefix check alone:
only when that is zero -- nothing moved, the plain non-fill case
``test_a_second_round_trip_reused_the_first_exits_key.
test_an_exit_that_booked_nothing_was_reported_closed`` covers -- does the
NOT-SENT/non-fill branch fire.
"""
import datetime as dt

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.storage.shadow import DESK_BLOCKED_MARKERS
from tests.test_a_second_round_trip_reused_the_first_exits_key import (
    CORRECTED,
    _HandsBackABookedOrder,
    _q,
)
from tests.test_exits_and_marks import HELD, NOW, _engine, _snap


def test_a_closed_position_under_an_already_held_prefix_was_reported_not_filling():
    pf = Portfolio(starting_cash=5000.0)
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=2, price=2.28, fees=0.04,
             filled_at=NOW - dt.timedelta(hours=1), spread_at_fill=0.10),
        fill_key="opened-before-these-tests")
    # 1 of the 2 already sold and booked earlier this session, under leg 0 of
    # this exit's own idempotency key -- a partial fill from a prior cycle,
    # exactly as in REST2-1b#33's own fixture.
    pf.apply_fill(
        Fill(occ_symbol=HELD, quantity=-1, price=1.01, fees=0.04,
             filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.10),
        fill_key="exit-key:0:1")
    assert pf.positions[HELD].quantity == 1

    # This cycle's submit is answered under the SAME id, now reporting the
    # whole 2-of-2 filled -- the cumulative grew since the partial booking,
    # and the position is about to close.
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

    # Two prior consecutive non-fill cycles already counted against this
    # position, as the real desk would accumulate before a rediscovered order
    # arrives -- one more mis-classified cycle would cross UNFILLED_EXIT_CYCLES
    # (3) and raise the false "desk blocked" marker.
    eng._unfilled_exit_cycles[HELD] = 2

    lines = eng._run_exits(NOW, marks={HELD: CORRECTED}, snapshot=_snap([_q()]))

    held = pf.positions.get(HELD)
    assert held is None or held.quantity == 0, (
        f"the position should have closed: {held}")

    assert "[closed]" in lines[0], (
        f"the position closed this cycle but was not reported closed: {lines}")
    assert "NOT SENT" not in lines[0] and "still open" not in lines[0], (
        f"a cycle that closed the position was reported as though it did "
        f"not: {lines}")

    assert HELD not in eng._unfilled_exit_cycles, (
        "the position closed this cycle, but the EXIT NOT FILLING counter "
        f"was not cleared: {eng._unfilled_exit_cycles}")

    findings = eng.exit_findings()
    assert not any(marker in f for f in findings for marker in DESK_BLOCKED_MARKERS), (
        "a cycle that closed the position, at accurate P&L, was reported as "
        f"a desk that wanted out and could not get out: {findings}")
