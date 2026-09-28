"""A venue leg with no ``side`` was read as a BUY.

``_legs_from_row`` built each leg with ``Side.SELL if side == "SELL" else
Side.BUY``, so a leg that did not say -- the shape ``base.order_records``'s own
docstring sketches -- became a buy, whatever the order around it said. A
discovered filled sell (a filled standing stop, or an exit a previous process
left) was then booked as a purchase: the book grew instead of closing, and the
next exit was sized off a position the venue did not hold. Missing data became
invented data.

Now a leg without a side takes the side of the order that encloses it, and a
row where nothing says is not described at all -- the caller logs it as
unreadable, which is what an unreadable row is.

The recorded live row carries the leg side, so this never fired on the observed
shape; asserted below that it still reads the same.

Found by audit, BLIND-RUN-REST survivor 12 (W7#12).
"""
import copy

from tbot.broker.webull import WebullBroker
from tbot.risk.order import Side
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    CREDS,
    LIVE_FILLED_BUY,
    LIVE_STOPS,
    READ_AT,
    FakeVenue,
    live_row,
)


def adapter() -> WebullBroker:
    return WebullBroker(**CREDS, orders=FakeVenue(), clock=lambda: READ_AT)


def _sell_row_without_leg_side() -> dict:
    coid, strike, stop, limit, _ = LIVE_STOPS[0]
    row = live_row(coid, strike, stop, limit)
    row["orders"][0]["legs"][0].pop("side")
    return row


def test_a_leg_with_no_side_was_booked_as_a_buy():
    legs = adapter()._legs_from_row(_sell_row_without_leg_side())
    assert [leg.side for leg in legs] == [Side.SELL], \
        "a leg under a SELL order, with no side of its own, was read as a buy"


def test_a_row_that_names_no_side_anywhere_is_not_described():
    row = _sell_row_without_leg_side()
    row["orders"][0].pop("side")
    assert adapter()._legs_from_row(row) == []


def test_a_side_the_code_does_not_know_is_not_a_buy():
    row = _sell_row_without_leg_side()
    row["orders"][0]["side"] = "SELL_SHORT_EXEMPT"
    assert adapter()._legs_from_row(row) == []


def test_the_live_rows_still_read_their_own_sides():
    b = adapter()
    coid, strike, stop, limit, _ = LIVE_STOPS[0]
    assert [x.side for x in b._legs_from_row(
        live_row(coid, strike, stop, limit))] == [Side.SELL]
    assert [x.side for x in b._legs_from_row(
        copy.deepcopy(LIVE_FILLED_BUY))] == [Side.BUY]
