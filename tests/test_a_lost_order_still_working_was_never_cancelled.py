"""An order this process lost, still working at the venue, was never cancelled.

``_settle_one``'s still-working branch logged "This one needs a person" on every
reconcile and did nothing else, although it held the client order id and the
one thing ``submit`` had failed to do was exactly the cancel. A DAY limit from a
lost decision then kept working until the close with nothing managing it: it
could fill after the kill switch or the budget had moved, which is the second
path around the risk engine that ``Engine._cancel_remainder`` exists to close,
and its partial fills fed the double-booking paths the register was built
against.

Now every reconcile that finds such an order working asks the venue to cancel
it, and keeps the id in the register until a later read shows it terminal --
at which point it settles through ``_recover`` as before. A cancel that fails is
logged and changes nothing.

Found by audit, BLIND-RUN-REST survivor 11 (W7#11).
"""
from tests.test_unsettled_ghost_clears import (
    COID,
    FakeVenue,
    Resp,
    history_row,
    lost_order,
)


def test_a_lost_order_still_working_was_never_cancelled():
    venue = FakeVenue()
    b = lost_order(venue)
    venue.cancelled.clear()
    venue.open_orders = Resp({"data": [history_row("SUBMITTED")]})

    b.reconcile()

    assert venue.cancelled == [COID], \
        "a lost order still working at the venue was left to fill unmanaged"
    assert COID in b._unsettled, "the id left the register before it settled"


def test_the_cancelled_lost_order_then_settles():
    venue = FakeVenue()
    b = lost_order(venue)
    venue.open_orders = Resp({"data": [history_row("SUBMITTED")]})
    b.reconcile()

    venue.open_orders = Resp({"data": []})
    venue.history = Resp({"data": [history_row("CANCELLED")]})
    venue.cancelled.clear()
    b.reconcile()

    assert COID not in b._unsettled
    assert venue.cancelled == [], "a settled order was cancelled again"


def test_a_failed_cancel_of_a_lost_order_changes_nothing():
    venue = FakeVenue()
    b = lost_order(venue)
    venue._cancel = RuntimeError("502 Bad Gateway")
    venue.open_orders = Resp({"data": [history_row("SUBMITTED")]})

    found = b.reconcile()

    assert COID in b._unsettled
    assert isinstance(found, list)


def test_a_finished_order_held_open_for_its_price_is_not_cancelled():
    """The other branch: CANCELLED with a fill and no price is finished at
    the venue. There is nothing working to cancel."""
    venue = FakeVenue()
    b = lost_order(venue)
    venue.cancelled.clear()
    row = history_row("CANCELLED", filled="1")
    row["orders"][0]["avg_filled_price"] = ""
    venue.history = Resp({"data": [row]})

    b.reconcile()

    assert venue.cancelled == []
