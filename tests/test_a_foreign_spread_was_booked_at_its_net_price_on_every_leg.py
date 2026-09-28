"""A filled spread this process did not place was booked at its net on each leg.

The venue reports one average price per order. On a multi-leg order that is the
net, and ``_fills_from_row`` applied it to every leg: a filled two-leg row came
back as ``(C00400000, +1, 0.40)`` and ``(C00410000, -1, 0.40)`` -- a cost basis
and a realised P&L invented for each leg. The submit path refuses exactly this
(``_order_payload``: "attributing a net across legs is not a rule that has been
verified"), and the discovery path did it anyway.

Now a multi-leg row is described -- it exists and the venue is authoritative
about that -- but carries no fills, with a WARNING that says why. A single-leg
row is untouched; asserted below.

Found by audit, BLIND-RUN-REST survivor 13 (W7#13). Needs a spread placed at
the account by something other than this adapter, which has not been observed.
"""
import copy
import logging

from tbot.broker.webull import WebullBroker
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    CREDS,
    LIVE_FILLED_BUY,
    READ_AT,
    FakeVenue,
)

COID = LIVE_FILLED_BUY["client_order_id"]


def _spread_row() -> dict:
    row = copy.deepcopy(LIVE_FILLED_BUY)
    record = row["orders"][0]
    record["filled_price"] = "0.40"
    record["option_strategy"] = "VERTICAL"
    long_leg = record["legs"][0]
    long_leg["strike_price"] = "400.00"
    short_leg = dict(long_leg, strike_price="410.00", side="SELL")
    record["legs"] = [long_leg, short_leg]
    return row


def _reconciled(row) -> list:
    b = WebullBroker(**CREDS, orders=FakeVenue(history=[row]),
                     clock=lambda: READ_AT)
    return b.reconcile()


def test_a_foreign_spread_was_booked_at_its_net_price_on_every_leg(caplog):
    caplog.set_level(logging.WARNING, logger="tbot.broker.webull")
    found = _reconciled(_spread_row())

    spread = next(o for o in found if o.order_id == COID)
    assert spread.fills == [], \
        "a net price was split onto each leg of a spread as its own fill price"
    assert len(spread.intent.legs) == 2, "the spread is still described"
    assert any("multi-leg" in r.getMessage() for r in caplog.records)


def test_a_single_leg_fill_is_still_booked():
    found = _reconciled(copy.deepcopy(LIVE_FILLED_BUY))
    order = next(o for o in found if o.order_id == COID)
    assert [(f.occ_symbol, f.quantity, f.price) for f in order.fills] == [
        ("TSLA260925C00397500", 1, 1.02)]
