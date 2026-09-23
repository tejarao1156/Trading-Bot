"""A place that raised was forgotten once the poll found an order.

``submit`` holds on to the exception from ``place_order`` in ``failure`` and
only ever uses it as the ``from`` of its final ``BrokerError``. When the poll or
the cancel then read a terminal order under the same client order id, that
order was recorded and returned and ``failure`` went nowhere: not raised, not
logged. Probe on the fake venue: ``place_order`` raising
``ServerException('DUP', 417)`` and ``get_order_detail`` answering FILLED gave a
FILLED order back under the engine's key with nothing in the log at DEBUG or
above.

Handing that order back is deliberate and stays: a timeout or a 502 on the
place is not proof nothing reached the venue
(``test_a_timeout_on_the_place_itself_is_not_proof_that_nothing_was_placed``),
and the adapter cannot tell a place that landed from a venue refusing a
repeated id. What it can do is say so. Whether Webull refuses or echoes a
repeated ``client_order_id`` has never been measured, and a log line is the
only record of the one case where that answer would matter.
"""
import logging

from tbot.broker.base import OrderStatus
from tbot.broker.webull import client_order_id
from tests.test_unsettled_ghost_clears import (
    FakeVenue,
    Resp,
    broker,
    history_row,
    intent,
)

KEY = "entry|place-raised#0"
COID = client_order_id(KEY)


def test_a_place_that_raised_was_forgotten_once_the_poll_found_an_order(caplog):
    venue = FakeVenue(
        place=RuntimeError("417 DUPLICATE_CLIENT_ORDER_ID"),
        details=Resp({"data": [history_row("FILLED", filled="1", coid=COID)]}))
    b = broker(venue)

    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        order = b.submit(intent(), KEY)

    # Requirement zero: the terminal order is still handed back, exactly as
    # before -- the log is added, the behaviour is not changed.
    assert order.status is OrderStatus.FILLED
    assert order.idempotency_key == KEY and order.discovered is False

    said = [r.getMessage() for r in caplog.records
            if r.levelno >= logging.WARNING]
    assert any(COID in m and "417 DUPLICATE_CLIENT_ORDER_ID" in m
               for m in said), (
        f"the place raised and nothing said so: {said}")


def test_a_place_that_did_not_raise_says_nothing_about_a_failure(caplog):
    """The other direction: an ordinary fill must not grow a warning."""
    venue = FakeVenue(
        details=Resp({"data": [history_row("FILLED", filled="1", coid=COID)]}))
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        order = broker(venue).submit(intent(), KEY)
    assert order.status is OrderStatus.FILLED
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
