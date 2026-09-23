"""A cancel the venue never confirmed was handed back as if it had landed.

``WebullBroker.cancel`` guarded its answer with ``if settled is None: raise``.
``_cancel_and_confirm`` returns ``None`` only when it was given ``None``, and
``cancel`` always gives it the order it holds, so the guard was dead. When the
venue went on reporting the order as working until the deadline, ``cancel``
recorded that working order and returned it without a word.

Its one caller is ``Engine._cancel_remainder``. Handed a working order back, it
logged ``cancelled N of M still working`` and carried on, so the one line
meant to say "a remainder is still live at the venue" said the opposite. Its
own contract is "a cancel that fails is recorded, never raised": it catches the
``BrokerError`` and appends it to the cycle's errors. Raising is therefore how
this adapter reports a failed cancel, and nothing else reports it.

**Latent today, measured.** ``_orders`` holds only terminal orders on every
production path: ``submit`` records only a terminal order, and ``_recover`` and
``_settle_unknown`` likewise. The one writer that can store a working order is
``get_order``, which has no caller in ``src`` or ``scripts``. These tests use
it to reach the branch, because that is the only public way in.

**The order is not put in the unsettled register**, although that looked like
the obvious companion to the raise. The engine already holds this order and has
booked its fills under its own key through ``apply_order``. A settlement from
the register goes through ``_recover``, which re-files the order as
``discovered`` under the venue's key. ``reconcile`` would then emit it that way
and ``Engine._book_discovered`` would book the same fills a second time. The
order stays where it is, in ``_orders`` under the engine's key, and
``reconcile`` reports it from the venue's row every cycle through
``_emit_known``.
"""
import types

import pytest

from tbot.broker.base import BrokerError, OrderStatus
from tbot.broker.webull import client_order_id
from tbot.engine import Engine
from tests.test_webull_broker import FakeVenue, Resp, broker, detail, intent

KEY = "entry|k"
COID = client_order_id(KEY)


def _a_working_order_the_adapter_holds(venue: FakeVenue):
    """Submit an order that fills, then have ``get_order`` read it as working.

    ``get_order`` is the one writer of ``_orders`` that stores whatever the
    venue says, terminal or not.
    """
    b = broker(venue)
    placed = b.submit(intent(), KEY)
    assert placed.is_terminal
    venue._details = [detail("SUBMITTED")]
    working = b.get_order(COID)
    assert working is not None and not working.is_terminal
    return b, working


def test_a_cancel_the_venue_never_confirmed_was_reported_as_cancelled():
    venue = FakeVenue(place=detail("FILLED", filled=1, price=1.41))
    b, working = _a_working_order_the_adapter_holds(venue)
    # The cancel is accepted, but the venue goes on reporting the order as
    # working until the deadline passes.
    venue._details = [detail("SUBMITTED")]

    with pytest.raises(BrokerError, match="could not be confirmed"):
        b.cancel(COID)

    assert venue.cancelled == [COID], "the cancel was not even sent"
    held = b._orders[COID]
    assert held is working, (
        "the unconfirmed read replaced the order the engine holds")
    assert not held.is_terminal
    assert COID not in b._unsettled, (
        "an order the engine already booked went into the register, whose "
        "settlement re-files it under the venue's key and books it twice")
    assert b._by_key[KEY] == COID


def test_an_unconfirmed_cancel_reaches_the_cycle_as_an_error_not_a_success():
    """The downstream half: what ``Engine._cancel_remainder`` does with it."""
    venue = FakeVenue(place=detail("FILLED", filled=1, price=1.41))
    b, working = _a_working_order_the_adapter_holds(venue)
    venue._details = [detail("SUBMITTED")]
    result = types.SimpleNamespace(errors=[])

    out = Engine._cancel_remainder(types.SimpleNamespace(broker=b), working,
                                   result)

    assert out is working
    assert len(result.errors) == 1, "a cancel that did not land was not recorded"
    assert COID in result.errors[0] and "could not be confirmed" in result.errors[0]


def test_a_cancel_the_venue_confirms_is_still_returned_and_recorded():
    """Requirement zero: the guard must not refuse a cancel that landed."""
    venue = FakeVenue(place=detail("FILLED", filled=1, price=1.41))
    b, _working = _a_working_order_the_adapter_holds(venue)
    venue._details = [detail("SUBMITTED")]
    venue._after_cancel = detail("CANCELLED")

    cancelled = b.cancel(COID)

    assert cancelled.is_terminal
    assert cancelled.status is OrderStatus.CANCELLED
    assert b._orders[COID] is cancelled
    assert COID not in b._unsettled


def test_a_cancel_whose_reads_all_fail_is_not_reported_as_cancelled():
    """The venue cannot be read at all: that is not confirmation either."""
    venue = FakeVenue(place=detail("FILLED", filled=1, price=1.41))
    b, working = _a_working_order_the_adapter_holds(venue)
    venue._details = [Resp({}, status_code=502)]

    with pytest.raises(BrokerError, match="could not be confirmed"):
        b.cancel(COID)
    assert b._orders[COID] is working


def test_a_terminal_order_is_returned_without_asking_the_venue():
    """The early return for a finished order is unchanged."""
    venue = FakeVenue(place=detail("FILLED", filled=1, price=1.41))
    b = broker(venue)
    placed = b.submit(intent(), KEY)

    assert b.cancel(COID) is placed
    assert venue.cancelled == []
