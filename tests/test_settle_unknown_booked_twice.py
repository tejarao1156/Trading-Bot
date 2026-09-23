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

Both directions are tested. A lost order that executed nothing still comes back
to ``submit`` under the engine's key, so the engine retires the key and the
decision can be proposed again. A lost order that filled and that reconcile had
not yet seen is booked exactly once, by the next reconcile.
"""
import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import RECONCILED_KEY_PREFIX, client_order_id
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


def test_a_lost_order_that_filled_nothing_was_refused_on_resubmit():
    """Requirement zero: a CANCELLED 0 of 1 still comes back to the engine.

    Nothing executed, so there is nothing to book twice. The engine must get
    the order back under its own key, so ``_attempt_settled`` retires the key
    and the decision can be proposed again under ``#1``. A refusal here would
    block a legitimate trade for the rest of the session.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    book = Book(b)
    placed_before = len(venue.placed)

    venue._details = Resp({"data": [history_row("CANCELLED")]})
    order = _as_the_engine_would(book, intent(), KEY)

    assert order is not None, "a lost order that executed nothing was refused"
    assert order.status is OrderStatus.CANCELLED
    assert (order.idempotency_key, order.discovered) == (KEY, False)
    assert not order.fills
    assert b._unsettled == set()
    assert len(venue.placed) == placed_before

    # Asked again, the same answer, and still nothing placed.
    again = b.submit(intent(), KEY)
    assert (again.status, again.idempotency_key) == (OrderStatus.CANCELLED, KEY)
    assert len(venue.placed) == placed_before
    assert book.reconcile() == 0.0


def test_a_lost_order_that_filled_unseen_was_not_booked_at_all():
    """Requirement zero, the other way: the fill is booked exactly once.

    Reconcile never saw this order before the re-submit settled it FILLED. The
    re-submit now refuses the decision as spent, so the book must still get the
    contract, from the next reconcile, under the venue's key.
    """
    venue = FakeVenue()
    b = lost_order(venue)
    book = Book(b)
    placed_before = len(venue.placed)

    venue._details = Resp({"data": [history_row("FILLED", filled="1")]})
    venue.history = Resp({"data": [history_row("FILLED", filled="1")]})
    _as_the_engine_would(book, intent(), KEY)
    assert b._unsettled == set()

    assert book.reconcile() == 1.0, "the venue's fill never reached the book"
    assert book.reconcile() == 1.0, "a later reconcile booked it again"
    assert len(venue.placed) == placed_before
    emitted = next(o for o in b.reconcile() if o.order_id == COID)
    assert emitted.discovered and emitted.idempotency_key.startswith(
        RECONCILED_KEY_PREFIX), emitted.idempotency_key

    with pytest.raises(BrokerError, match="decision is spent"):
        b.submit(intent(), KEY)
    assert len(venue.placed) == placed_before
