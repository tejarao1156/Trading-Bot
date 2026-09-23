"""A re-proposal one cent away bought a contract the venue already held.

c8d6079 holds an entry unsettled when the venue reports it CANCELLED with a
contract executed but no price, "so every reconcile asks again and no second
order goes out". That is true per idempotency key, and the entry key embeds the
limit (``engine.py``, the key includes ``limit``). The next cycle's proposal of
the same contract at 1.43 instead of 1.42 is a new key, a new client order id,
and a second BUY_TO_OPEN -- while the first order's contract is at the venue and
in no book, so no exit, no stop and no session-end flatten ever manages it, and
it is outside R16's spend and the position caps.

Measured by the integration audit at adapter level (BLIND-RUN-REST survivor
130, INT#1): ``venue.placed == 2``. Now ``submit`` refuses a buy of any contract
that an unsettled order of this process names, before anything is sent, and
the refusal lifts the moment the register lets that id go.

Both directions: another contract still buys, and a sell of the same contract
-- an exit, which reduces risk -- is not refused by this guard.
"""
import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.risk.order import Leg, Side
from tests.test_unsettled_ghost_clears import (
    FakeVenue,
    Resp,
    broker,
    history_row,
    intent,
    quote,
)

FIRST_KEY = "entry|2026-09-22|TSLA260925P00360000:buy:1|1|1.42#0"
REPROPOSED_KEY = "entry|2026-09-22|TSLA260925P00360000:buy:1|1|1.43#0"


def _cancelled_with_an_unpriced_fill() -> Resp:
    row = history_row("CANCELLED", filled="1")
    row["orders"][0]["avg_filled_price"] = ""
    return Resp({"data": [row]})


def _held_unsettled():
    venue = FakeVenue(details=_cancelled_with_an_unpriced_fill(),
                      cancel=Resp({"data": "ok"}))
    b = broker(venue)
    with pytest.raises(BrokerError):
        b.submit(intent(limit_price=1.42), FIRST_KEY)
    assert len(venue.placed) == 1 and b._unsettled, \
        "the fixture did not hold the first order unsettled"
    return b, venue


def test_a_repriced_entry_bought_a_contract_the_venue_already_held():
    b, venue = _held_unsettled()

    with pytest.raises(BrokerError, match="unsettled"):
        b.submit(intent(limit_price=1.43), REPROPOSED_KEY)

    assert len(venue.placed) == 1, \
        "a second BUY_TO_OPEN went out beside an order whose contract the " \
        "venue reports executed"


def test_another_contract_still_buys():
    b, venue = _held_unsettled()
    other = quote(occ_symbol="TSLA260925P00355000", strike=355.0)
    venue._details = Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "1.01", "filled_time": "1790094090"}]})

    order = b.submit(intent(legs=[Leg(quote=other, side=Side.BUY)]),
                     "entry|2026-09-22|TSLA260925P00355000:buy:1|1|1.01#0")

    assert order.status is OrderStatus.FILLED
    assert len(venue.placed) == 2


def test_a_sell_of_the_same_contract_is_not_refused_by_this_guard():
    b, venue = _held_unsettled()
    venue._details = Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "0.97", "filled_time": "1790094090"}]})

    order = b.submit(intent(legs=[Leg(quote=quote(), side=Side.SELL)],
                            limit_price=0.97),
                     "exit|2026-09-22|TSLA260925P00360000|0.97#0")

    assert order.status is OrderStatus.FILLED
    assert len(venue.placed) == 2


def test_the_guard_lifts_when_the_register_lets_the_id_go():
    b, venue = _held_unsettled()
    for coid in list(b._unsettled):
        b._forget_unsettled(coid)
    venue._details = Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "1.43", "filled_time": "1790094090"}]})

    order = b.submit(intent(limit_price=1.43), REPROPOSED_KEY)

    assert order.status is OrderStatus.FILLED
    assert len(venue.placed) == 2


def test_an_order_lost_with_no_evidence_of_execution_does_not_block_a_buy():
    """The other direction, and the reason the guard needs the venue's word.

    An order lost to a timeout -- every poll and the cancel raised -- is held
    unsettled with nothing known about it. A new decision on the same contract
    is not refused on that: nothing says the venue holds anything, and
    ``tests/test_a_retried_lost_order_was_dated_by_the_retry.py`` places one.
    """
    venue = FakeVenue(details=RuntimeError("502 Bad Gateway"),
                      cancel=RuntimeError("502 Bad Gateway"))
    b = broker(venue)
    with pytest.raises(BrokerError):
        b.submit(intent(limit_price=1.42), FIRST_KEY)
    assert b._unsettled

    venue._details = Resp({"orders": [{
        "order_status": "FILLED", "filled_quantity": "1",
        "avg_filled_price": "1.43", "filled_time": "1790094090"}]})
    venue._cancel = None
    order = b.submit(intent(limit_price=1.43), REPROPOSED_KEY)

    assert order.status is OrderStatus.FILLED
    assert len(venue.placed) == 2
