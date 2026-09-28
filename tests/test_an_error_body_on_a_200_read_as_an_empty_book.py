"""A 200 with an error in it was read as a venue holding nothing.

``list_order_open`` and ``list_order_history`` go through ``_body`` and then
``_order_rows``. ``_body`` refuses a non-200; ``_order_rows`` returns ``[]`` for
any mapping it does not recognise. So a 200 whose body is an error envelope --
``{"error_code": "SERVICE_UNAVAILABLE", "message": ...}`` -- came back as a
perfectly successful *empty* book: ``_read_open_rows`` answered ``([], True)``,
``reconcile`` returned ``[]`` and published a healthy venue, the order history
counted as a conclusive read, and ``resting_sell_on_contract`` answered
``False``, which is the answer that licenses a second sell.

The submit path already refused exactly this (``_read_response``: "a body that
carries an error code is a failure however it arrived"). The book readers did
not. Measured by the audit (BLIND-RUN-REST survivor 3, W7#3) with a scripted
venue; no 200 error body from Webull has been observed live, and the SDK raises
on every non-2xx, so this is a latent defect in the reader and not a live one.

Both directions are asserted: the live empty book, ``{"data": []}``, must still
read as empty, because a reader that refused it would halt the desk on every
quiet morning.
"""
import pytest

from tbot.broker.base import BrokerError
from tbot.broker.webull import (
    CLEAR_ABSENT_UNSETTLED_ENV,
    UNSETTLED_ABSENT_CONFIRMATIONS,
)
from tests.test_unsettled_ghost_clears import (
    COID,
    OCC,
    FakeVenue,
    Resp,
    broker,
    lost_order,
)

ERROR_BODY = {"error_code": "SERVICE_UNAVAILABLE",
              "message": "the service is temporarily unavailable"}


def test_an_error_body_on_a_200_read_as_an_empty_book():
    venue = FakeVenue(open_orders=Resp(ERROR_BODY))
    b = broker(venue)

    rows, ok = b._read_open_rows()
    assert (rows, ok) == (None, False), \
        "an error envelope was read as a successful, empty open book"
    assert b.resting_sell_on_contract(OCC) is None, \
        "an unread book answered 'no sell is resting', which licenses a second"


def test_an_error_body_made_the_first_reconcile_pass_on_no_evidence():
    venue = FakeVenue(open_orders=Resp(ERROR_BODY))
    b = broker(venue)

    with pytest.raises(BrokerError):
        b.reconcile()
    assert b.last_health is not None and b.last_health.connected is False, \
        "a venue that answered with an error was published as healthy"


def test_an_error_body_on_history_counted_as_a_conclusive_absence(monkeypatch):
    """With the clearing switch armed, three such reads cleared a live id."""
    monkeypatch.setenv(CLEAR_ABSENT_UNSETTLED_ENV, "1")
    venue = FakeVenue()
    b = lost_order(venue)
    venue.history = Resp(ERROR_BODY)

    for _ in range(UNSETTLED_ABSENT_CONFIRMATIONS + 1):
        b.reconcile()

    assert COID in b._unsettled, \
        "an error body in the order history was counted as the venue saying " \
        "nothing, and a live order was declared dead"
    assert b._unsettled_context[COID].absences == 0


def test_the_live_empty_book_still_reads_as_empty():
    """The other direction: the shape the venue really sends when flat."""
    venue = FakeVenue(open_orders=Resp({"data": []}),
                      history=Resp({"data": []}))
    b = broker(venue)

    assert b._read_open_rows() == ([], True)
    assert b.resting_sell_on_contract(OCC) is False
    assert b.reconcile() == []
    assert b.last_health is not None and b.last_health.connected is True
    assert b.health().connected is True


def test_a_bare_list_book_still_reads_as_empty():
    venue = FakeVenue(open_orders=Resp([]))
    assert broker(venue)._read_open_rows() == ([], True)


def test_health_is_not_a_200_with_an_error_in_it():
    venue = FakeVenue(open_orders=Resp(ERROR_BODY))
    reading = broker(venue).health()
    assert reading.connected is False
    assert "SERVICE_UNAVAILABLE" in reading.detail
