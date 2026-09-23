"""A retried lost order was dated by the retry, not by the decision.

When ``submit`` finds its client order id in the unsettled register it hands
``_settle_unknown`` the ``ts`` of *this* call -- ``intent.submitted_at``, which
the engine restamps with the current cycle's clock -- and never looks at
``_unsettled_context[coid].submitted_at``, the stamp the order was actually sent
under. ``_settle_one``, the reconcile road out of the same register, reads the
context (``submitted_at=context.submitted_at``). Two roads out of one register,
two answers to "when was this order placed".

Probe: a decision sent at 11:04 ET and lost, then retried at 15:30 ET, and the
venue answering FILLED with no fill time. The order came back
``submitted_at 15:30`` and its fill ``filled_at 15:30``. Every live row
captured so far carries ``filled_time``, so the fill date is only at risk on a
row shape not yet seen; ``PlacedOrder.submitted_at`` is at risk on every such
retry, and it is what the trade row stores (``storage/trades.py``).
"""
import datetime as dt

from tbot.broker.base import OrderStatus
from tbot.broker.webull import client_order_id
from tbot.market_calendar import ET
from tests.test_unsettled_ghost_clears import (
    KEY,
    TRADING_TS,
    FakeVenue,
    Resp,
    history_row,
    intent,
    lost_order,
)

RETRY_TS = dt.datetime(2026, 9, 22, 15, 30, tzinfo=ET)


def test_a_retried_lost_order_was_dated_by_the_retry():
    venue = FakeVenue()
    b = lost_order(venue)                       # the decision: 11:04 ET

    venue._details = Resp({"data": [history_row(
        "FILLED", filled="1", filled_time=None)]})
    order = b.submit(intent(submitted_at=RETRY_TS), KEY)

    assert order.status is OrderStatus.FILLED
    assert order.submitted_at == TRADING_TS, (
        f"the order was sent at {TRADING_TS:%H:%M} and is dated "
        f"{order.submitted_at:%H:%M}, the retry's clock")
    assert [f.filled_at for f in order.fills] == [TRADING_TS], (
        "an undated fill takes the order's own stamp, as reconcile's "
        "_settle_one does, not the cycle that happened to find it")


def test_a_retried_lost_order_keeps_the_venues_own_fill_time():
    """A dated fill keeps the venue's date; the order keeps the decision's.

    Two stamps, two owners. The fill time is the venue's and must survive the
    fix untouched (requirement zero: the register's stamp must not overwrite a
    real fill time). The placement time is the decision's, and with the retry's
    clock put back it reads 15:30 -- so this fails with the defect reinstated
    as well as with an over-reaching fix.
    """
    venue = FakeVenue()
    b = lost_order(venue)                       # the decision: 11:04 ET

    venue._details = Resp({"data": [history_row(
        "FILLED", filled="1", filled_time="1790094090")]})
    order = b.submit(intent(submitted_at=RETRY_TS), KEY)

    assert order.status is OrderStatus.FILLED
    assert [f.filled_at for f in order.fills] == [
        dt.datetime.fromtimestamp(1790094090, dt.UTC)], (
        "the venue dated this fill and the adapter replaced its date")
    assert order.submitted_at == TRADING_TS, (
        f"the order was sent at {TRADING_TS:%H:%M} and is dated "
        f"{order.submitted_at:%H:%M}, the retry's clock")


def test_a_first_placement_is_still_dated_by_its_own_intent():
    """The register's stamp belongs to the order it was recorded for, only.

    One adapter holding one lost decision (11:04). At 15:30 a *new* decision is
    placed through it: nothing in the register names that id, so its own intent
    is the only stamp there is and it must read 15:30. Then the lost decision is
    retried at 15:30 and must read 11:04. A fix that dated every placement by
    the register breaks the first half; the defect breaks the second.
    """
    venue = FakeVenue()
    b = lost_order(venue)                       # the decision: 11:04 ET

    fresh_key = "entry|2026-09-22|TSLA260925P00355000:sell:1|1|0.99#0"
    venue._details = Resp({"data": [history_row(
        "FILLED", filled="1", filled_time=None,
        coid=client_order_id(fresh_key))]})
    fresh = b.submit(intent(submitted_at=RETRY_TS), fresh_key)
    assert fresh.status is OrderStatus.FILLED
    assert fresh.submitted_at == RETRY_TS, (
        f"a first placement at 15:30 was dated {fresh.submitted_at:%H:%M}")

    venue._details = Resp({"data": [history_row(
        "FILLED", filled="1", filled_time=None)]})
    retried = b.submit(intent(submitted_at=RETRY_TS), KEY)
    assert retried.status is OrderStatus.FILLED
    assert retried.submitted_at == TRADING_TS, (
        f"the lost decision was sent at {TRADING_TS:%H:%M} and is dated "
        f"{retried.submitted_at:%H:%M}, the retry's clock")
