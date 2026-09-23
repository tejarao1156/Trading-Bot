"""Two ways `record_order` wrote something other than what happened.

**An order whose outcome was never established was filed as accepted.**
`_event_type` mapped by substring and fell through to ``'accepted'``, so
``submission_unknown``, ``created``, ``submitted`` and ``expired`` were all
written durably as ``'accepted'`` -- although the schema's own CHECK list
already holds every one of those words -- and ``ON CONFLICT DO NOTHING`` made
the first label permanent. `order_details` serves it on the venue panel as the
order's status. ``submission_unknown`` is the state that exists to prevent
duplicates; recording it as accepted says the venue took an order nobody knows
it took.

**A write that failed half way was left half written.** The connection is
autocommit (``isolation_level=None``) and `record_order` held only a threading
lock, never a transaction, so a statement failing after the event row -- a disk
error, SQLITE_BUSY past the timeout -- left the event and any earlier fills
committed and returned ``False``. `_on_order` discarded that ``False``, so the
book held a fill the ledger lacked with one WARNING as the only sign.
Reproduced by a refuter with a trigger that raises on the fill insert:
``order_events=1, fill=0``.
"""
import logging

import pytest

from tbot.broker.base import OrderStatus
from tbot.storage.db import connect, migrate
from tbot.storage.roundtrips import order_details
from tbot.storage.trades import _event_type, record_order
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _with_status(o, status):
    from dataclasses import replace
    return replace(o, status=status)


@pytest.mark.parametrize("status", list(OrderStatus))
def test_an_order_whose_outcome_is_unknown_was_recorded_as_accepted(status):
    assert _event_type(_with_status(order("k", qty=1, price=1.0, limit=1.0),
                                    status)) == status.value, (
        f"an order that was {status.value!r} was filed as something else")


def test_the_unknown_outcome_reaches_the_panel_as_unknown(ledger):
    o = _with_status(order("k1", qty=1, price=1.0, limit=1.0),
                     OrderStatus.SUBMISSION_UNKNOWN)
    assert record_order(ledger, o)
    assert order_details(ledger)[o.order_id]["status"] == "submission_unknown"


def test_a_status_the_vocabulary_does_not_hold_is_not_called_accepted():
    """A status from outside the enum is not evidence the venue accepted it."""
    class Odd:
        value = "pending_review"

        def __str__(self):
            return self.value

    o = order("k2", qty=1, price=1.0, limit=1.0)
    object.__setattr__(o, "status", Odd())
    assert _event_type(o) == "submission_unknown"


def _fill_insert_fails(conn):
    conn.execute("""CREATE TRIGGER fail_fill BEFORE INSERT ON fill
                    BEGIN SELECT RAISE(ABORT, 'injected disk failure'); END""")


def test_a_failed_fill_write_left_a_half_recorded_order(ledger):
    _fill_insert_fails(ledger)
    o = order("k3", qty=1, price=1.0, limit=1.0)
    assert record_order(ledger, o) is False
    events = ledger.execute("SELECT count(*) FROM order_events").fetchone()[0]
    fills = ledger.execute("SELECT count(*) FROM fill").fetchone()[0]
    assert (events, fills) == (0, 0), (
        "the order event was committed without its fill: the ledger now "
        "describes an order whose execution it does not hold")

    # And the retry the atomic write makes possible actually lands.
    ledger.execute("DROP TRIGGER fail_fill")
    assert record_order(ledger, o) is True
    assert ledger.execute("SELECT count(*) FROM fill").fetchone()[0] == 1


def test_a_write_inside_an_open_transaction_is_not_refused(ledger):
    """Requirement zero: the shared connection may already be inside a
    transaction when an order lands. A nested BEGIN raises there; the write
    must still go in, and roll back only its own part on failure."""
    ledger.execute("BEGIN")
    try:
        assert record_order(ledger, order("k4", qty=1, price=1.0, limit=1.0))
    finally:
        ledger.execute("COMMIT")
    assert ledger.execute("SELECT count(*) FROM fill").fetchone()[0] == 1


class _Collect(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def test_a_ledger_write_that_failed_was_discarded_in_silence(tmp_path):
    """`_on_order` threw `record_order`'s False away; it is now an ERROR.

    Collected on the ``tbot`` logger directly: `build` reconfigures logging,
    which takes pytest's own capture handler off the root."""
    from tbot.app import build

    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    seen = _Collect()
    logging.getLogger("tbot").addHandler(seen)
    try:
        _fill_insert_fails(app.conn)
        app.engine.on_order(order("k5", qty=1, price=1.0, limit=1.0))
    finally:
        logging.getLogger("tbot").removeHandler(seen)
        app.close()
    assert any("not recorded" in r.getMessage() for r in seen.records), (
        "a fill the book holds and the ledger lacks was reported at WARNING "
        "and nowhere else")
