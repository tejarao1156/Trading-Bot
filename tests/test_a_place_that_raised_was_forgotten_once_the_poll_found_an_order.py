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


def _warned(caplog, place) -> tuple[OrderStatus, list[str]]:
    """Submit once against a venue whose poll reads FILLED; return what was said."""
    caplog.clear()
    venue = FakeVenue(
        place=place,
        details=Resp({"data": [history_row("FILLED", filled="1", coid=COID)]}))
    with caplog.at_level(logging.DEBUG, logger="tbot.broker.webull"):
        order = broker(venue).submit(intent(), KEY)
    return order.status, [r.getMessage() for r in caplog.records
                          if r.levelno >= logging.WARNING]


def test_a_place_that_did_not_raise_says_nothing_about_a_failure(caplog):
    """The warning must tell the two cases apart, in both directions at once.

    Same FILLED row, same key: once with a place that raised and once with a
    place that answered. The line exists to say *which* happened, so a log that
    is silent for both (the defect) and a log that warns for both (a guard that
    fires on every fill and trains the reader to ignore it) are the same
    failure -- a line that carries no information. Each broker is fresh, so
    neither arm can see the other's register.
    """
    raised_status, raised_said = _warned(
        caplog, RuntimeError("417 DUPLICATE_CLIENT_ORDER_ID"))
    clean_status, clean_said = _warned(caplog, None)

    # Requirement zero: both hand back the terminal order, unchanged.
    assert raised_status is OrderStatus.FILLED
    assert clean_status is OrderStatus.FILLED
    assert [m for m in raised_said if COID in m], (
        "the place raised and nothing said so, so the log cannot tell a "
        f"failed place from a clean one: {raised_said}")
    assert clean_said == [], (
        f"an ordinary fill grew a warning about a failure: {clean_said}")
