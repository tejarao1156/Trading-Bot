"""``record_order`` must file the delta, never the raw cumulative, for an
ordinary (non venue-discovered) order.

A venue's fill carries the **cumulative** quantity filled for its leg
(``WebullBroker._fills_from_row``). ``record_order`` reports through
``booked_delta`` to work out what of that cumulative is genuinely new and
writes only the remainder under a cumulative-qualified key
(``storage/trades.py:346-364``). Nothing forced that arithmetic to stay in
place: the row it writes, ``write_qty``, was one assignment away from being
the raw ``fill.quantity`` instead of ``sign * delta`` -- both read as
plausible "record this fill's quantity" code, and no existing test called
``record_order`` twice for the same leg at a growing cumulative outside the
venue-discovery path (which pre-books its own delta before it ever reaches
this writer, so it never exercises ``booked_delta`` here).

If that one line reverts to the raw cumulative, PARTIAL_FILLED 1-of-2 then
FILLED 2-of-2 on the *same order* writes 1 and then 2 as two separate fill
rows. ``rebuild_portfolio`` sums every row's ``qty`` unconditionally
(``storage/trades.py:351``), so a restart replays the position as 3 contracts
against the 2 the venue actually holds -- a book that is wrong in the
direction that lets the risk engine believe it owns more than it does.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.compute.timeto import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import load_fills, rebuild_portfolio, record_order
from tests.test_risk_rules import quote

OCC = "TSLA260918C00380000"
KEY = "entry|1|1.00#0"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _report(cumulative: int, at: dt.datetime) -> PlacedOrder:
    """The same order, reported again with a larger cumulative fill -- exactly
    what a partial-then-complete report from a venue looks like across two
    cycles of the same process.
    """
    submitted = dt.datetime(2026, 9, 15, 9, 54, tzinfo=ET)
    return PlacedOrder(
        order_id="wb-entry", idempotency_key=KEY,
        status=OrderStatus.FILLED if cumulative >= 2 else OrderStatus.PARTIALLY_FILLED,
        intent=OrderIntent(
            legs=[Leg(quote=quote(), side=Side.BUY)], quantity=2,
            limit_price=1.00, submitted_at=submitted, profit_target=1000.0),
        submitted_at=submitted,
        fills=[Fill(occ_symbol=OCC, quantity=cumulative, price=1.00,
                    fees=0.0575, filled_at=at, spread_at_fill=0.04,
                    venue="webull")],
        venue="webull")


def test_the_ledger_booked_a_cumulative_fill_twice_on_replay(ledger):
    partial_at = dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)
    whole_at = dt.datetime(2026, 9, 15, 9, 56, tzinfo=ET)

    assert record_order(ledger, _report(1, partial_at))
    assert record_order(ledger, _report(2, whole_at))

    rows = load_fills(ledger)
    total = sum(f.quantity for _oid, _key, f in rows)
    assert total == 2, (
        f"the venue filled 2 of this order and the ledger booked {total}: "
        "the second report's row carried the raw cumulative (2) on top of "
        "the first row's 1, instead of the remainder (2 - 1 = 1)")

    replayed = rebuild_portfolio(ledger, 2000.0)
    assert replayed.positions[OCC].quantity == 2, (
        "a restart replayed more contracts than the venue actually filled")


def test_a_repeated_report_of_the_same_cumulative_books_nothing_new(ledger):
    """The ordinary steady-state case: every cycle re-reports the same
    cumulative until it changes. That must stay a no-op, or the delta
    arithmetic that fixes the doubling above would just double every
    unrelated poll instead.
    """
    at = dt.datetime(2026, 9, 15, 9, 55, tzinfo=ET)
    assert record_order(ledger, _report(1, at))
    assert record_order(ledger, _report(1, at))

    rows = load_fills(ledger)
    assert sum(f.quantity for _oid, _key, f in rows) == 1
    assert len(rows) == 1
