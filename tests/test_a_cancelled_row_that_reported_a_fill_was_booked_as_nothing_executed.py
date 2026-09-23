"""A cancelled order the venue said had filled was booked as nothing executed.

``WebullBroker._placed_from_row`` already refused one shape of this: a row
saying FILLED with no readable price is downgraded to SUBMISSION_UNKNOWN, so it
stays unsettled and gets cancelled rather than becoming a terminal order the
book records as a no-op. It refused only that one status word.

A row saying **CANCELLED with ``filled_quantity`` 1 and no average price** went
straight through. ``_fills_from_row`` returns ``[]`` when the price is unknown
-- correctly, a fill is not invented -- and then the terminal status stood. The
order came back CANCELLED, terminal, no fills. Measured with the scripted venue
below, on the commit this was cut from:

* PARTIAL FILLED (1, no price) then CANCELLED (1, no price): ``submit`` returned
  CANCELLED, ``is_terminal`` True, ``fills == []``.
* FILLED (1, no price) -- which the adapter's own guard downgrades and cancels
  -- then CANCELLED (1, no price): the same. The guard's own cancel produced the
  row it could not read.
* A lost order in the unsettled register, answered by history as CANCELLED 1
  filled with no price: settled, filed as recovered with no fills, and the
  re-proposal of that decision was handed a terminal no-fill order.

From there the money path is the engine's, and it does exactly what it should
with what it was told: ``apply_order`` books nothing, ``_attempt_settled``
retires the key because a terminal order with no fills spent nothing, and the
next identical proposal is a **fresh BUY** under ``#1``. Meanwhile the contract
the venue holds is in no book position, so no exit, stop or protective order is
ever placed for it.

**Unknown is not zero, and a reported quantity is not unknown.** The venue said
one contract executed. What it did not say is the price, and a missing price is
a reason not to *book* the fill -- never a reason to conclude that nothing
filled. So the order stays SUBMISSION_UNKNOWN: unsettled, reconciled every cycle
until the venue publishes the price, and blocking a second placement of the
decision in the meantime.

**Requirement zero, both directions.** The guard reads a quantity the venue
*reported* as greater than zero. The live CANCELLED row -- ``ccb1f0c8...`` on
2026-09-22, shape copied in ``test_unsettled_ghost_clears.history_row`` --
carries ``filled_quantity: "0"`` and ``avg_filled_price: ""``, and it must still
settle, free the decision, and let the next proposal through. So must a
cancelled partial whose price *is* readable, which books its contract. Both are
asserted here, not assumed.

Nothing here touches the network. A row of the failing shape has not been
observed from the live venue; it is reachable from the adapter's own guard.
"""
import logging

import pytest
from test_unsettled_ghost_clears import KEY as LOST_KEY
from test_unsettled_ghost_clears import FakeVenue as HistoryVenue
from test_unsettled_ghost_clears import Resp as HistoryResp
from test_unsettled_ghost_clears import history_row, lost_order
from test_unsettled_ghost_clears import intent as lost_intent
from test_webull_broker import FakeVenue, broker, detail, intent

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import client_order_id

KEY = "entry|k"
COID = client_order_id(KEY)


def unpriced(status: str, filled: str) -> dict:
    """The live history row, reporting ``filled`` contracts and no price."""
    row = history_row(status, filled=filled)
    row["orders"][0]["avg_filled_price"] = ""
    return row


# ------------------------------------------------------------- the defect
def test_a_cancelled_row_that_reports_a_fill_with_no_price_was_booked_as_nothing_executed():
    """Partial fill, then cancel; the venue names the contract, not its price.

    Before: ``submit`` returned CANCELLED, terminal, no fills, and the engine
    retired the key and was free to buy the same decision again.
    """
    venue = FakeVenue(details=[detail("PARTIAL FILLED", filled=1)],
                      after_cancel=detail("CANCELLED", filled=1))
    b = broker(venue)

    with pytest.raises(BrokerError):
        order = b.submit(intent(quantity=2), KEY)
        pytest.fail(f"a reported fill came back as {order.status} with "
                    f"{len(order.fills)} fill(s): nothing executed, the key "
                    f"retires and the decision is bought again")

    assert COID in b._unsettled, \
        "the order the venue says filled is not held as unsettled"
    placed = len(venue.placed)
    with pytest.raises(BrokerError):
        b.submit(intent(quantity=2), KEY)
    assert len(venue.placed) == placed, \
        "a second order was placed for a decision the venue says executed"


def test_the_filled_guard_cancelled_its_own_order_into_a_row_it_booked_as_nothing():
    """The FILLED-without-price guard's own cancel produced the unguarded shape.

    FILLED (1, no price) is downgraded and cancelled; the venue then answers
    CANCELLED (1, no price). The guard existed for this order and the order
    walked out of it one status word later.
    """
    venue = FakeVenue(details=[detail("FILLED", filled=1)],
                      after_cancel=detail("CANCELLED", filled=1))
    b = broker(venue)

    with pytest.raises(BrokerError):
        order = b.submit(intent(), KEY)
        pytest.fail(f"FILLED 1 then CANCELLED 1 came back as {order.status} "
                    f"with {len(order.fills)} fill(s)")
    assert COID in b._unsettled


def test_a_lost_order_history_reported_cancelled_with_an_unpriced_fill_freed_the_decision(
        caplog):
    """The register settled it as spent-on-nothing and let the decision rebuy.

    ``_settle_one`` read the row as terminal, ``_recover`` filed it, and
    ``_recovered_answer`` handed ``submit`` a CANCELLED order with no fills --
    which the engine retires, so the next identical proposal is a new BUY.
    """
    venue = HistoryVenue(history=HistoryResp(
        {"data": [unpriced("CANCELLED", filled="1")]}))
    b = lost_order(venue)
    lost = client_order_id(LOST_KEY)
    placed = len(venue.placed)
    caplog.clear()

    with caplog.at_level(logging.WARNING):
        b.reconcile()

    assert lost in b._unsettled, \
        "an order the venue says executed left the unsettled register"
    assert LOST_KEY not in b._recovered, \
        "it was filed as settled with no fills"
    said = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.ERROR]
    assert any("finished at the venue" in m for m in said), said
    assert not any("STILL WORKING" in m for m in said), \
        "a finished order was reported as live, sending a person after a ghost"
    venue._details = HistoryResp({"orders": [unpriced("CANCELLED", "1")]})
    with pytest.raises(BrokerError):
        answer = b.submit(lost_intent(), LOST_KEY)
        pytest.fail(f"the re-proposal was handed {answer.status} with "
                    f"{len(answer.fills)} fill(s), which retires the key")
    assert len(venue.placed) == placed, "the same decision was placed again"


# ---------------------------------------- requirement zero: nothing degrades
def test_a_cancelled_row_with_nothing_filled_still_settles_and_frees_the_decision():
    """The live CANCELLED row -- 0 filled, empty price -- is untouched."""
    venue = FakeVenue(details=[detail("SUBMITTED")],
                      after_cancel=Resp0())
    order = broker(venue).submit(intent(), KEY)

    assert order.is_terminal and order.status is OrderStatus.CANCELLED
    assert order.fills == []


def test_a_lost_order_cancelled_with_nothing_filled_still_leaves_the_register():
    venue = HistoryVenue(history=HistoryResp(
        {"data": [history_row("CANCELLED")]}))
    b = lost_order(venue)
    placed = len(venue.placed)

    b.reconcile()

    assert b._unsettled == set()
    answer = b.submit(lost_intent(), LOST_KEY)
    assert answer.is_terminal and answer.fills == [], \
        "the venue finished with it unfilled; the engine must be free to retire"
    assert len(venue.placed) == placed


def test_a_cancelled_partial_with_a_readable_price_still_books_its_contract():
    venue = FakeVenue(details=[detail("PARTIAL FILLED", filled=1, price=1.41)],
                      after_cancel=detail("CANCELLED", filled=1, price=1.41))
    order = broker(venue).submit(intent(quantity=2), KEY)

    assert order.is_terminal and order.status is OrderStatus.CANCELLED
    assert order.filled_quantity == 1 and order.fills[0].price == 1.41


class Resp0:
    """The live shape exactly: ``filled_quantity "0"``, ``avg_filled_price ""``."""

    status_code = 200

    def json(self):
        return {"orders": [{"order_status": "CANCELLED", "order_id": "WB-1",
                            "filled_quantity": "0", "avg_filled_price": ""}]}
