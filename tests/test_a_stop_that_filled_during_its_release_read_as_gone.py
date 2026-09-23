"""A standing sell that filled while it was being released read as cancelled.

``release_protection`` confirmed its cancel by reading the **open** book again.
A filled order leaves the open book exactly as a cancelled one does, so a stop
that executed between the pre-read and the cancel came back ``NONE`` --
``may_place`` -- and ``Engine._withdraw`` let the exit go out: a SELL_TO_CLOSE
for contracts the stop had already sold. A rejection at best, a short option at
worst. ``_withdraw``'s own FILLED branch could never fire on this path, and
``_latch`` never saw the FILLED either. ``protection_state``'s docstring had
already said why: "a protection that has filled leaves the open book".

Now an absence after the cancel is asked about by id (``get_order_detail``),
and the venue's answer decides: FILLED, or any contracts executed, is FILLED and
latched; CANCELLED with nothing executed is gone.

Both directions are asserted, and one fallback is stated rather than hidden: a
detail read that fails keeps the open-book answer, as before. The alternative,
UNKNOWN, holds the exit for one cycle and buys nothing -- on the next cycle the
order is absent from the open book, ``release_protection`` returns before
cancelling, and the answer is ``NONE`` either way.

Found by audit, BLIND-RUN-REST survivor 7 (W7#7). Latent: protection is off on
the live service.
"""
import logging

from tbot.broker.base import ProtectionState
from tests.test_protective_adapter import (
    COID,
    OCC,
    OPENED_AT,
    FakeVenue,
    Resp,
    broker,
    open_row,
)


def _released(detail) -> tuple:
    venue = FakeVenue(open_orders=Resp({"data": [open_row()]}),
                      open_after_cancel=Resp({"data": []}),
                      details=[detail])
    b = broker(venue)
    return b, venue, b.release_protection(OCC, OPENED_AT)


def test_a_stop_that_filled_during_its_release_read_as_gone():
    b, venue, reading = _released(Resp({"data": [
        open_row(status="FILLED", filled_quantity="2",
                 avg_filled_price="0.95")]}))

    assert venue.cancelled == [COID]
    assert reading.state is ProtectionState.FILLED, \
        "a stop that filled was read as released, and the exit may now sell " \
        "contracts the stop already sold"
    assert reading.may_place is False
    assert COID in b._protective_filled, "the FILLED was never latched"


def test_a_stop_cancelled_with_contracts_executed_is_not_gone():
    _b, _venue, reading = _released(Resp({"data": [
        open_row(status="CANCELLED", filled_quantity="1",
                 avg_filled_price="0.95")]}))
    assert reading.state is ProtectionState.FILLED
    assert reading.may_place is False


def test_a_stop_the_venue_cancelled_is_still_released():
    """The other direction: the ordinary release must still free the exit."""
    _b, venue, reading = _released(Resp({"data": [
        open_row(status="CANCELLED", filled_quantity="0")]}))
    assert venue.cancelled == [COID]
    assert reading.state is ProtectionState.NONE
    assert reading.may_place is True


def test_a_detail_the_venue_says_is_still_working_holds_the_exit():
    _b, _venue, reading = _released(Resp({"data": [
        open_row(status="SUBMITTED", filled_quantity="0")]}))
    assert reading.may_place is False


def test_an_unreadable_detail_keeps_the_open_book_answer(caplog):
    caplog.set_level(logging.WARNING, logger="tbot.broker.webull")
    _b, _venue, reading = _released(RuntimeError("read timed out"))
    assert reading.state is ProtectionState.NONE
    assert any("could not be read by id" in r.getMessage()
               for r in caplog.records)
