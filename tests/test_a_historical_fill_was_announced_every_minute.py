"""LOG-FEE-SPAM (after-close 2026-09-28): a past fill was announced as new.

``list_order_history`` returns every filled order again on every reconcile, and
``_fills_from_row`` logged one INFO "fill for X booked at $N in fees" per fill
per read. Measured in logs/tbot.err.log: about 215 lines a minute on 79 past
orders, the same contracts repeating 7-42 times, reading like new trades and
burying the events an operator needs. ``_say_venue_fee`` already said its own
line once per order; the per-fill line did not.

The fix says it once per (order, contracts filled): a re-read of the same fill
is DEBUG, a partial fill that GROWS is a new fill and is announced again, and a
different order is announced in its own right. Nothing about what is booked
changes; the tests below also pin that.
"""
import copy
import logging

import pytest

from tbot.broker.base import OrderStatus
from tests.test_exv1_fill_epoch_and_fees import (
    TRADING_TS,
    broker,
    intent,
    live_shaped_row,
)
from tests.test_the_venue_nests_the_order_one_level_below_the_row import (
    LIVE_FILLED_BUY,
)

LOGGER = "tbot.broker.webull"


def _booked_lines(caplog, level=logging.INFO) -> list[str]:
    return [r.getMessage() for r in caplog.records
            if r.levelno == level and "booked at" in r.getMessage()]


def _place(b, row, coid="ORD-1", qty=1):
    return b._placed_from_row(row, intent(quantity=qty), f"key-{coid}", coid,
                              TRADING_TS)


def test_a_historical_fill_was_announced_every_minute(caplog):
    b = broker()
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    first = _place(b, LIVE_FILLED_BUY)
    for _ in range(5):  # five more reconciles re-reading the same past fill
        again = _place(b, LIVE_FILLED_BUY)

    said = _booked_lines(caplog)
    assert len(said) == 1, (
        f"the same historical fill was announced {len(said)} times at INFO "
        f"across six reads; it must be said once: {said}")
    # what is booked is untouched by the quieter log
    assert again.fills[0].fees == pytest.approx(first.fills[0].fees)
    assert again.fills[0].fees == pytest.approx(0.05)
    assert again.fills[0].fee_basis == "venue_recorded"


def test_a_modelled_fee_reread_is_also_said_once(caplog):
    """The modelled branch has no _say_venue_fee twin; it must not spam either."""
    b = broker()
    row = live_shaped_row([])  # the venue itemised nothing -> modelled
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    fills = [_place(b, row, "ORD-M").fills[0] for _ in range(4)]

    assert all(f.fee_basis == "modelled" for f in fills)
    assert len(_booked_lines(caplog)) == 1


def test_a_second_order_and_a_grown_fill_are_still_announced(caplog):
    """A guard that goes quiet must not swallow a genuinely new fill."""
    b = broker()
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    _place(b, LIVE_FILLED_BUY, "ORD-A")
    _place(b, LIVE_FILLED_BUY, "ORD-B")          # a different order
    assert len(_booked_lines(caplog)) == 2

    # the same order, now with more contracts filled: a new fill
    grown = copy.deepcopy(LIVE_FILLED_BUY)
    grown["orders"][0]["filled_quantity"] = "2"
    placed = _place(b, grown, "ORD-A", qty=2)
    assert placed.fills and placed.fills[0].quantity == 2
    assert len(_booked_lines(caplog)) == 3


def test_a_reread_fill_is_still_logged_at_debug(caplog):
    """Quiet, not silent: the re-read stays reachable for a debugging session."""
    b = broker()
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    _place(b, LIVE_FILLED_BUY)
    _place(b, LIVE_FILLED_BUY)
    assert len(_booked_lines(caplog, logging.DEBUG)) == 1


def test_a_direct_fills_read_without_an_order_id_still_announces(caplog):
    """Direct callers (no order id) keep the old behaviour: nothing to key on."""
    b = broker()
    caplog.set_level(logging.INFO, logger=LOGGER)
    b._fills_from_row(LIVE_FILLED_BUY, intent(), OrderStatus.FILLED, TRADING_TS)
    b._fills_from_row(LIVE_FILLED_BUY, intent(), OrderStatus.FILLED, TRADING_TS)
    assert len(_booked_lines(caplog)) == 2
