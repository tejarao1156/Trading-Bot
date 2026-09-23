"""A lost order settled by a re-submit was booked twice.

``tests/test_unsettled_ghost_clears.py`` fixed one road out of the unsettled
register: ``reconcile`` settles a lost order through ``WebullBroker._recover``,
under the venue's key, so the fills reach the book once, through
``Engine._book_discovered``. There was a second road, and it had not been
fixed. When the engine re-proposes the same decision, ``submit`` finds the id
in the register and calls ``_settle_unknown``. That function polled, cancelled,
and then filed the terminal order with ``_record``, which writes ``_by_key`` and
hands it back under the **engine's** key with ``discovered=False``.

If reconcile had already seen a fill on that order while it was still working
(PARTIAL_FILLED, or PENDING_CANCEL 1 of 1), ``_book_discovered`` had already
booked it under ``venue-fill|webull|<coid>``. ``Portfolio.apply_order`` then
booked the same execution again under ``<engine key>:0``. The two keys differ,
so ``apply_fill``'s dedupe does not catch it, and ``_emit_known`` keeps the
order ``discovered=False`` from then on, so no later reconcile corrects it.

Measured before the fix, with the real ``Engine._book_discovered`` over a real
``Portfolio``: the venue executed 1 contract and the book held **2**.
``_run_exits`` and ``_arm_protection`` size their sells off the book, so the
sell goes out for 2 against 1 held.

The first fix (72d229d) sent every terminal answer through ``_recover``, and
that made the opposite mistake. A lost order that filled, on which reconcile
had reported no fill, was refused as spent. Its only way into the book was then
a later reconcile, and reconcile reads only the first page of history, skips it
when the cycle budget is short, and can fail to read it. So the fix is routed.
Only an id on which reconcile reported a fill goes through ``_recover``. Every
other id is booked by the engine under its own key, as it was before.

Both directions are tested. The double booking is tested with a fill reported
before the re-submit, and the lost fill with no fill reported before it (twice:
the order never reported at all, and the order reported working with nothing
filled).
"""
from tbot.broker.base import BrokerError
from tbot.broker.webull import client_order_id
from tests.test_unsettled_ghost_clears import (
    COID,
    KEY,
    Book,
    FakeVenue,
    Resp,
    history_row,
    intent,
    lost_order,
)

KEY_2X = "entry|2026-09-22|TSLA260925P00360000:sell:2|2|0.99#0"
COID_2X = client_order_id(KEY_2X)


def _as_the_engine_would(book: Book, decision, key: str):
    """``submit``, then ``apply_order`` when it returns, as ``Engine`` does.

    The engine's entry loop (``engine.py``) runs ``Portfolio.apply_order`` on
    whatever ``submit`` returns and books nothing when it raises. That is the
    step where the second booking happened, so it is run here for real.
    """
    try:
        order = book.broker.submit(decision, key)
    except BrokerError:
        return None
    book.portfolio.apply_order(order)
    return order


def test_a_lost_order_settled_by_a_resubmit_was_booked_twice():
    """Reconcile booked the partial fill; the re-submit booked it again."""
    venue = FakeVenue()
    b = lost_order(venue, decision=intent(quantity=2), key=KEY_2X)
    book = Book(b)
    placed_before = len(venue.placed)

    # Cycle N+1: the venue reports it still working with 1 of 2 filled.
    venue.open_orders = Resp({"data": [
        history_row("PARTIAL_FILLED", filled="1", total="2", coid=COID_2X)]})
    assert book.reconcile() == 1.0, "the stranded partial fill was not booked"
    assert COID_2X in b._unsettled, "a working order must stay unsettled"

    # The same decision comes back. The poll reads it CANCELLED 1 of 2.
    venue.open_orders = Resp({"data": []})
    venue._details = Resp({"data": [
        history_row("CANCELLED", filled="1", total="2", coid=COID_2X)]})
    venue.history = Resp({"data": [
        history_row("CANCELLED", filled="1", total="2", coid=COID_2X)]})
    _as_the_engine_would(book, intent(quantity=2), KEY_2X)
    held = book.portfolio.positions.get("TSLA260925P00360000")
    held = float(held.quantity) if held is not None else 0.0
    assert held == 1.0, (
        f"the venue executed 1 contract and the book holds {held}: the "
        f"re-submit handed back under the engine's key a fill reconcile had "
        f"already booked under the venue's")

    assert book.reconcile() == 1.0, "a later reconcile moved the book"
    assert len(venue.placed) == placed_before, \
        "the same decision was placed a second time"
    assert KEY_2X not in b._by_key, \
        "a lost order's fills are booked by discovery; _by_key books them again"
    assert all(k.startswith(f"venue-fill|webull|{COID_2X}")
               for k in book.portfolio._seen_fills), \
        sorted(book.portfolio._seen_fills)


def _held(book: Book) -> float:
    held = book.portfolio.positions.get("TSLA260925P00360000")
    return float(held.quantity) if held is not None else 0.0


def test_a_resubmit_that_found_an_unseen_fill_left_it_out_of_the_book():
    """The first fix for the double booking refused this decision and lost the fill.

    Reconcile never reported this order: the place reached the venue, every
    poll and the cancel failed, and no later reconcile saw it. The re-submit
    reads it FILLED 1 of 1. 72d229d routed every terminal answer through
    ``_recover``, which refuses the decision as spent and leaves the booking to
    a later reconcile. But reconcile reads only the first page of history, skips
    it when the cycle budget is short, and can fail to read it. Here history
    does not list the order at first. Measured with 72d229d: submit refused,
    and the book held 0.0 while the venue held 1. Nothing was left in the
    register and nothing logged an ERROR.

    With no fill reported by reconcile, the order is booked now, by the engine,
    under the engine's key. When history does list it later, the book must not
    move.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    book = Book(b)
    placed_before = len(venue.placed)

    venue._details = Resp({"data": [history_row("FILLED", filled="1")]})
    order = _as_the_engine_would(book, intent(), KEY)
    assert order is not None, (
        "a filled order reconcile had never reported was refused, so the "
        "engine booked nothing")
    assert b._unsettled == set()
    assert _held(book) == 1.0, "the venue's fill never reached the book"

    # History does not carry it: it holds at 1, from the engine's own booking.
    assert [book.reconcile() for _ in range(2)] == [1.0, 1.0]
    # History carries it: the same order under the same key, nothing new.
    venue.history = Resp({"data": [history_row("FILLED", filled="1")]})
    assert [book.reconcile() for _ in range(2)] == [1.0, 1.0], \
        "a later reconcile booked the fill a second time"
    assert len(venue.placed) == placed_before

    again = b.submit(intent(), KEY)
    assert again.order_id == COID and again.idempotency_key == KEY
    assert len(venue.placed) == placed_before, \
        "the same decision was placed a second time"


def test_a_lost_order_seen_working_with_nothing_filled_lost_its_fill_on_resubmit():
    """Reconcile saw the order, but saw no fill: the fill is still unbooked.

    The condition that matters is whether reconcile reported a *fill*, not
    whether it reported the order. Here it listed the order working, 0 of 1,
    and the engine books nothing from that. The order then filled, and the
    re-submit reads it FILLED 1 of 1 while history stays silent. Refusing it,
    as 72d229d did and as a check on "reconcile emitted this id" would, leaves
    the book at 0 against 1 held at the venue.

    This replaces a test that asserted a CANCELLED 0 of 1 comes back under the
    engine's key. That test passed with the original defect reinstated, so it
    guarded nothing here. The same behaviour is asserted by
    ``tests/test_webull_broker.py::test_an_order_whose_fate_is_unknown_is_never_placed_a_second_time``.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    book = Book(b)
    placed_before = len(venue.placed)

    venue.open_orders = Resp({"data": [
        history_row("SUBMITTED", filled="0", total="1")]})
    assert book.reconcile() == 0.0
    assert COID in b._unsettled, "a working order must stay unsettled"

    venue.open_orders = Resp({"data": []})
    venue._details = Resp({"data": [history_row("FILLED", filled="1")]})
    order = _as_the_engine_would(book, intent(), KEY)
    assert order is not None, (
        "a fill reconcile had never reported was refused as already booked")
    assert _held(book) == 1.0, "the venue's fill never reached the book"
    assert [book.reconcile() for _ in range(2)] == [1.0, 1.0]
    venue.history = Resp({"data": [history_row("FILLED", filled="1")]})
    assert book.reconcile() == 1.0, "a later reconcile booked it again"
    assert len(venue.placed) == placed_before
