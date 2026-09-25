"""DEF-5 (BLIND-RUN-DEFERRED survivors[25], id test-integrity#14).

``Engine._run_exits`` submits an exit order and, right after, calls
``self._cancel_remainder(order)`` so that a non-terminal order -- ACCEPTED,
nothing filled -- never rests at the venue between cycles. Nothing in the
suite exercised that call site: the finding's mutant (deleting
``order = self._cancel_remainder(order)`` at the exit submit in
``Engine._run_exits``) survived a full run with zero failures, because
``tests/test_exits_and_marks.py``'s own venue double
(``_AcceptsButNeverFills``) implements ``cancel`` but no test ever asks
whether it was called.

Why it matters, per that call site's own docstring: the risk engine sized and
approved the order against account state at one instant -- cash, the day's
friction and the position count all move as fills land -- and an order left
resting at the venue is a second path into the market that bypasses every one
of those gates on its next fill. ``_cancel_remainder`` is what closes that
path; a test that cannot tell whether it ran is not a guard.
"""
import datetime as dt

from tbot.broker.base import OrderStatus, PlacedOrder
from tbot.market_calendar import ET
from tests.test_exits_and_marks import HELD, _book, _engine, _snap
from tests.test_risk_rules import quote


class _RecordsWhatWasCancelled:
    """A venue that accepts an exit and leaves it working, and remembers.

    Same shape as ``test_exits_and_marks._AcceptsButNeverFills`` -- ACCEPTED,
    no fills, so the order is non-terminal after ``submit`` -- but this one
    keeps a log of every ``cancel`` call, which is the one fact the finding
    says nothing in the suite ever reads back.
    """

    venue = "simulator"
    last_health = None

    def __init__(self):
        self.placed = 0
        self.cancelled_order_ids: list[str] = []

    def submit(self, intent, idempotency_key):
        self.placed += 1
        return PlacedOrder(
            order_id=f"rest-{self.placed}", idempotency_key=idempotency_key,
            status=OrderStatus.ACCEPTED, intent=intent,
            submitted_at=intent.submitted_at, venue=self.venue)

    def cancel(self, order_id):
        self.cancelled_order_ids.append(order_id)
        return PlacedOrder(
            order_id=order_id, idempotency_key=order_id,
            status=OrderStatus.CANCELLED, intent=_cancelled_intent(),
            submitted_at=_NOW, venue=self.venue)

    def set_cycle_budget(self, seconds):
        return None

    def reconcile(self):
        return []


_NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)


def _cancelled_intent():
    from tbot.risk.order import OrderIntent

    return OrderIntent(legs=[], quantity=0, limit_price=0.0,
                       submitted_at=_NOW)


def test_a_resting_exit_order_is_actually_cancelled_not_just_assumed_to_be():
    """``_run_exits`` must call ``broker.cancel`` on the order it just placed.

    A venue double that ACCEPTS an exit and never fills it leaves a
    non-terminal ``PlacedOrder``. ``Engine._run_exits`` is documented to
    cancel that remainder before the cycle ends (``_cancel_remainder``'s own
    docstring: "leave nothing working at the venue when the cycle ends" and
    "cancelled, not chased"). If the call that does that is ever deleted, the
    order stays ACCEPTED and resting, and every gate the risk engine ran
    against last cycle's account state is bypassed the moment it fills later.

    Before this test, that call site had no caller-side test at all: the
    fixture used elsewhere in this file (``_AcceptsButNeverFills``) implements
    ``cancel`` but nothing asserts it was invoked, so deleting the call left
    the whole suite green.
    """
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18),
             bid=2.15, ask=2.25, delta=0.30071118, theta=-0.6)
    pf = _book()
    broker = _RecordsWhatWasCancelled()
    eng = _engine(pf, _snap([q]), broker=broker)
    # Inside the session-end flatten window, same as the working exit test in
    # this file's sibling module -- the trigger does not matter here, only
    # that an exit is proposed, submitted, and comes back non-terminal.
    at = dt.datetime(2026, 9, 14, 15, 45, tzinfo=ET)
    seen = eng._run_exits(at, marks={HELD: 2.20}, snapshot=_snap([q], at))

    assert seen, "no exit was even attempted; the fixture is not exercising the path"
    assert broker.placed == 1, "the exit order was never submitted"
    assert broker.cancelled_order_ids == ["rest-1"], (
        "the exit order came back ACCEPTED (non-terminal) and "
        "Engine._run_exits never cancelled it -- it would still be resting "
        "at the venue on the next cycle, outside every risk gate, "
        f"got cancel calls: {broker.cancelled_order_ids}"
    )
