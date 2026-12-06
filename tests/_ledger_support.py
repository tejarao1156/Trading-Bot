"""Ledger helpers that many kept tests share (R-A of the removal of 5 Dec 2026).

`OCC`, `FEES`, `_fill` and the `ledger` fixture used to live in
`tests/test_readiness_reads_the_ledger.py`. That file tested the readiness gate,
which the removal deletes. The kept tests import these names from here now.

`_fill` files one filled order in the ledger under `key`. `idempotency_key` is
the join: `app.py` records the lesson as `decision_id=order.idempotency_key`
and `record_order` writes the same string into `order_events.idempotency_key`.
"""
import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260928C00390000"
"""The contract that was bought three times in one minute on the live book."""

FEES = 0.05


def _fill(conn, *, occ, key, qty, price, at, venue="webull"):
    """One filled order in the ledger, filed under `key`."""
    record_order(conn, PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=quote(), side=Side.BUY)],
                           quantity=abs(qty), limit_price=price,
                           submitted_at=TRADING_TS, profit_target=1000.0),
        submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=FEES,
                    filled_at=at, venue=venue)],
        venue=venue))


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn
