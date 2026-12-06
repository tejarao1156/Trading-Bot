"""M7 (review of W2-MONEY, 21 Nov 2026): the clock read for the cancel note sat outside the guard.

``WebullBroker.submit`` notes when it asks for a cancel: ``self._note_timing(coid,
cancel_requested_at=self.now().isoformat(), ...)``. ``self.now()`` was evaluated as an ARGUMENT, outside
the helper's ``try``, and before ``_cancel_and_confirm``: a clock that raised there made ``submit`` raise
and sent NO cancel while the order was live at the venue. (A raise on the read before the place only
cancelled an order that was never placed.) The production clock is ``datetime.now(UTC)`` and cannot raise,
so this was not reachable live; the hand-off said the note "never raises", which held only inside the
helper. The clock is now read inside the helper: whatever it does, the cancel is sent first.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_webull_broker import TRADING_TS, FakeVenue, Resp, broker, detail, intent

from tbot.broker.base import OrderStatus
from tbot.broker.webull import client_order_id

KEY = "entry|k"
CANCELLED = Resp({"orders": [{"order_status": "CANCELLED", "order_id": "WB-1",
                              "filled_quantity": "0", "avg_filled_price": ""}]})


class Raises:
    """A clock that raises on the reads named in ``on`` (1 is the first read) and counts every read."""

    def __init__(self, on: set[int] | None = None) -> None:
        self.on = on
        self.reads = 0

    def __call__(self) -> dt.datetime:
        self.reads += 1
        if self.on is None or self.reads in self.on:
            raise OSError("no clock today")
        return TRADING_TS + dt.timedelta(seconds=self.reads)


def _resting_venue() -> FakeVenue:
    """Never fills it; once cancelled the venue reports CANCELLED."""
    return FakeVenue(details=[detail("SUBMITTED")], after_cancel=CANCELLED)


def test_a_failed_clock_read_stopped_the_cancel_of_a_live_order():
    """The reviewer's case: the clock raises on the read taken for the cancel note."""
    venue = _resting_venue()
    clock = Raises(on={2})
    b = broker(venue, clock=clock)

    order = b.submit(intent(), KEY)

    assert venue.cancelled == [client_order_id(KEY)], "the live order was never cancelled"
    assert order.status is OrderStatus.CANCELLED and order.fills == []


def test_a_clock_that_never_works_did_not_stop_a_submit():
    """Every read raises: the order is still placed, watched, cancelled and handed back."""
    venue = _resting_venue()
    clock = Raises(on=None)
    b = broker(venue, clock=clock)

    order = b.submit(intent(), KEY)

    assert len(venue.placed) == 1 and venue.cancelled == [client_order_id(KEY)]
    assert order.status is OrderStatus.CANCELLED
    assert clock.reads >= 2, "premise: the timing notes did try to read the clock"


def test_a_clock_that_raised_before_the_place_did_not_stop_the_place():
    """Read 1 is the send note, taken just before the place call."""
    venue = FakeVenue(details=[detail("FILLED", filled=1, price=1.40)])
    b = broker(venue, clock=Raises(on={1}))
    order = b.submit(intent(), KEY)
    assert len(venue.placed) == 1 and order.status is OrderStatus.FILLED


def test_the_notes_the_clock_could_make_are_still_made_when_it_works():
    """The ordinary path is unchanged: a working clock still gives the send, the cancel request and the
    cause."""
    venue = _resting_venue()
    clock = Raises(on=set())                    # never raises
    b = broker(venue, clock=clock)
    order = b.submit(intent(), KEY)
    timing = b.order_timing(order.order_id)
    assert timing is not None and timing["cancel_cause"] and "cancel_requested_at" in timing
    assert "sent_at" in timing and timing["venue_status"] == "cancelled"


@pytest.mark.parametrize("field", ["sent_at", "cancel_requested_at"])
def test_a_note_with_no_readable_clock_is_absent_not_invented(field):
    """Unknown is not a time: with a clock that cannot be read the field is left out."""
    b = broker(_resting_venue(), clock=Raises(on=None))
    order = b.submit(intent(), KEY)
    timing = b.order_timing(order.order_id) or {}
    assert field not in timing
