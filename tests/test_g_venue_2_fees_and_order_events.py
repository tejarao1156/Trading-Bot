"""G-VENUE-2 (DESIGN-S5-and-venue-2026-09-24.md, FG-VENUE items 2 and 3).

Two mistakes, named the way the investigation (docs/audit/INVESTIGATIONS-2026-09-24.md)
found them:

**V4 -- the ledger modelled Webull's fees instead of reading them.** Venue `fees`
arrays measured on the live account: 24 BUY rows at $0.05, 23 SELL at $0.07 and
one SELL at $0.08. A reader that charges a flat per-side constant (e.g. every
sell at $0.07) reproduces the $2.88 the model would have produced and misses the
one row that is different -- exactly the arithmetic that made the ledger cash
$0.48 high. So this module's fee test deliberately includes the $0.08 row beside
an ordinary $0.07 one: a flat constant passes the ordinary row and fails the odd
one out.

**V7 -- four venue orders had no `order_events` row.** Three standing sells and
one lost entry, none of which ever filled. `WebullBroker.reconcile()` already
returns every row it can read (`_describe_foreign`/`_emit_known`), whether or not
it carries a fill, and `storage.trades.record_order` already writes an
`order_events` row for whatever `PlacedOrder` it is handed, fill-less or not (see
`tests/test_a_cancelled_standing_sell_was_logged_as_resting`-style coverage in
`test_exv1_resting_only_when_live.py`, and
`test_a_cancelled_order_is_recorded_not_only_a_filled_one` in
`test_the_book_records_what_the_venue_charged.py`). Both halves this build group
owns (`src/tbot/broker/webull.py`, `src/tbot/storage/trades.py`) are covered here
directly, guarding each against the specific regression that would reopen V7 at
that layer.

**What this file does not close.** The four orders V7 found were never
individually retried through `submit()`, so the only path that could have
recorded them was `Engine._book_discovered`, which skips every discovered order
whose `.fills` list is empty (`src/tbot/engine.py`, the `if not order.fills:
continue` guard in `_book_discovered`) -- before either function this file
guards is ever called. `engine.py` is not a file this build group owns
(DESIGN-S5-and-venue-2026-09-24.md's G-VENUE-2 lists only `webull.py` and
`trades.py`), so that gate is not changed here; it is reported in this build's
`unresolved` list instead of touched.
"""
import datetime as dt
import sqlite3

import pytest

from tbot.broker.base import OrderStatus, PlacedOrder
from tbot.broker.webull import WebullBroker
from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order

TRADING_TS = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)

CREDS = dict(app_key="k", app_secret="s", account_id="ACC",
             endpoint="api.sandbox.webull.com")


def broker(**kw) -> WebullBroker:
    base = dict(orders=object(), clock=lambda: TRADING_TS)
    base.update(kw)
    return WebullBroker(**CREDS, **base)


def quote(**kw) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00380000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=380.0,
        bid=1.38, ask=1.42, bid_size=50, ask_size=50, last=1.40,
        volume=1000, open_interest=3000, iv=0.45, delta=0.12, gamma=0.01,
        theta=-0.6, vega=0.3,
    )
    base.update(kw)
    return OptionQuote(**base)


def intent(*, side: Side = Side.BUY, **kw) -> OrderIntent:
    base = dict(legs=[Leg(quote=quote(), side=side)], quantity=1,
                limit_price=1.42, submitted_at=TRADING_TS, profit_target=1000.0)
    base.update(kw)
    return OrderIntent(**base)


# ------------------------------------------------------------------- V4: fees
def test_venue_row_fees_are_booked_not_modelled():
    """A flat per-side constant reproduces the ordinary sell and misses the
    odd one out -- so this asserts on both a $0.07 sell and the $0.08 one
    (the investigation's own refuter-found row) in the same test, and on a
    $0.05 buy for good measure. Any of the three failing means the reader
    fell back to (or silently reproduced the shape of) a per-side model
    rather than summing what the venue actually itemised on that row.
    """
    b = broker()
    buy_row = {
        "filled_quantity": "1", "avg_filled_price": "1.22",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fees": [{"type": "REGULATORY_FEE", "actual_value": "0.02"},
                 {"type": "CLEARING_FEE", "actual_value": "0.03"}],
    }
    sell_row_seven_cents = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fees": [{"type": "REGULATORY_FEE", "actual_value": "0.04"},
                 {"type": "CLEARING_FEE", "actual_value": "0.03"}],
    }
    sell_row_eight_cents = {
        "filled_quantity": "1", "avg_filled_price": "1.41",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fees": [{"type": "REGULATORY_FEE", "actual_value": "0.05"},
                 {"type": "CLEARING_FEE", "actual_value": "0.03"}],
    }

    buy_fills = b._fills_from_row(buy_row, intent(side=Side.BUY),
                                  OrderStatus.FILLED, TRADING_TS)
    sell7_fills = b._fills_from_row(sell_row_seven_cents, intent(side=Side.SELL),
                                    OrderStatus.FILLED, TRADING_TS)
    sell8_fills = b._fills_from_row(sell_row_eight_cents, intent(side=Side.SELL),
                                    OrderStatus.FILLED, TRADING_TS)

    assert buy_fills[0].fees == pytest.approx(0.05)
    assert sell7_fills[0].fees == pytest.approx(0.07)
    assert sell8_fills[0].fees == pytest.approx(0.08), (
        "the $0.08 sell row (the odd one out, refuter-found in V4) was not "
        "booked at its own itemised figure -- a flat per-side constant would "
        "pass the $0.07 sell above and fail silently on this one")
    assert sell7_fills[0].fees != sell8_fills[0].fees, (
        "two sells with different itemised fees booked identically: this is "
        "exactly the shape a per-side constant produces and V4 measured as "
        "$0.48 of ledger cash drift")
    for fills in (buy_fills, sell7_fills, sell8_fills):
        assert fills[0].fee_basis == "venue_recorded"


def test_a_row_that_states_no_fee_still_falls_back_to_the_model_labelled():
    """The other half of V4: an empty ``fees`` list is not itemised as zero,
    it is unstated, and the schedule fallback must say so rather than look
    like a venue-recorded figure.
    """
    from tbot.broker.fees import schedule_for

    b = broker()
    row = {
        "filled_quantity": "1", "avg_filled_price": "1.22",
        "filled_time": str(int(TRADING_TS.timestamp() * 1000)),
        "fees": [],
    }

    fills = b._fills_from_row(row, intent(side=Side.BUY), OrderStatus.FILLED,
                              TRADING_TS)

    expected = schedule_for(TRADING_TS.date()).buy_fees(1)
    assert fills[0].fees == pytest.approx(expected)
    assert fills[0].fee_basis == "modelled"


# ------------------------------------------- V7: every venue order, recorded
class _FakeVenue:
    """``list_order_open``/``list_order_history``, answering fixed pages."""

    def __init__(self, *, open_rows=None, history_rows=None):
        self._open = open_rows or []
        self._history = history_rows or []

    def list_order_open(self, account_id, pagination_key=None):
        return _Resp({"data": self._open})

    def list_order_history(self, account_id, **kw):
        return _Resp({"data": self._history})


class _Resp:
    def __init__(self, body):
        self.status_code = 200
        self._body = body

    def json(self):
        return self._body


def _protective_row(status: str, coid: str) -> dict:
    """A standing sell exactly as the live account nests it -- row, then
    ``orders``, then ``legs`` two levels down (``base.order_records``'s own
    docstring, measured against the account on 2026-09-21). No ``fees`` and
    no filled quantity: the row this build's reconcile test cares about is
    one that never filled, which is every one of V7's three standing sells.
    """
    return {
        "client_order_id": coid,
        "orders": [{
            "order_status": status, "order_type": "STOP_LOSS_LIMIT",
            "stop_price": "1.00", "limit_price": "0.90",
            "total_quantity": "2",
            "legs": [{
                "symbol": "TSLA", "strike_price": "380",
                "option_expire_date": "2026-09-18", "option_type": "CALL",
                "side": "SELL",
            }],
        }],
    }


def _lost_entry_row(status: str, coid: str) -> dict:
    """A BUY this process placed and lost track of, settled by the venue with
    nothing executed -- V7's ``ccb1f0c8``. Shaped like ``_protective_row``
    but a plain BUY, no stop, and no fill.
    """
    return {
        "client_order_id": coid,
        "orders": [{
            "order_status": status, "order_type": "LIMIT",
            "limit_price": "1.22", "total_quantity": "1",
            "legs": [{
                "symbol": "TSLA", "strike_price": "395",
                "option_expire_date": "2026-09-25", "option_type": "CALL",
                "side": "BUY",
            }],
        }],
    }


def test_reconcile_reported_a_standing_sell_that_never_filled():
    """The broker side of V7. A CANCELLED standing sell this process never
    placed through ``submit`` (so it is not in ``self._orders``) must still
    come back from ``reconcile`` -- fill-less orders are exactly the ones a
    writer keyed off ``.fills`` would drop, and ``reconcile`` is the only
    place ``order_events`` can ever learn of them.
    """
    venue = _FakeVenue(history_rows=[
        _protective_row("CANCELLED", "8eba76303333333333333333333333")])
    b = broker(orders=venue, monotonic=lambda: 0.0, sleep=lambda _s: None,
              submit_budget_s=30.0)

    orders = b.reconcile()

    assert len(orders) == 1, (
        "a fill-less standing sell disappeared from reconcile's own report; "
        "nothing downstream can record an order this method never returned")
    assert orders[0].fills == []
    assert orders[0].status is OrderStatus.CANCELLED


def test_reconcile_reported_a_lost_entry_that_never_filled():
    """The broker side of V7's fourth order: an entry this process lost track
    of, which the venue settled with nothing executed."""
    venue = _FakeVenue(history_rows=[
        _lost_entry_row("CANCELLED", "ccb1f0c8dddddddddddddddddddddddd")])
    b = broker(orders=venue, monotonic=lambda: 0.0, sleep=lambda _s: None,
              submit_budget_s=30.0)

    orders = b.reconcile()

    assert len(orders) == 1, (
        "a fill-less lost entry disappeared from reconcile's own report")
    assert orders[0].fills == []


@pytest.fixture()
def ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "g_venue_2.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _fill_less(order_id: str, key: str, *, side: Side = Side.SELL,
              status: OrderStatus = OrderStatus.CANCELLED) -> PlacedOrder:
    return PlacedOrder(
        order_id=order_id, idempotency_key=key, status=status,
        intent=intent(side=side), submitted_at=TRADING_TS, venue="webull",
        venue_order_id=order_id, discovered=True)


def test_every_venue_order_has_an_order_event(ledger):
    """The ledger side of V7. Both of the order shapes reconcile can hand
    back with no fills -- a standing sell and a lost entry -- must each write
    their own ``order_events`` row, exactly as a filled order does. A writer
    gated on ``order.fills`` (the mistake that produced V7 in the first
    place, one layer up in ``Engine._book_discovered``) would silently
    return here without writing anything, and this asserts the row exists
    rather than only that the call did not raise.
    """
    standing_sell = _fill_less("webull-8eba7630", "reconciled|8eba7630",
                               side=Side.SELL, status=OrderStatus.CANCELLED)
    lost_entry = _fill_less("webull-ccb1f0c8", "reconciled|ccb1f0c8",
                            side=Side.BUY, status=OrderStatus.CANCELLED)

    assert record_order(ledger, standing_sell)
    assert record_order(ledger, lost_entry)

    rows = ledger.execute(
        "SELECT order_id, event_type, venue FROM order_events "
        "ORDER BY order_id").fetchall()
    order_ids = {r["order_id"] for r in rows}
    assert order_ids == {"webull-8eba7630", "webull-ccb1f0c8"}, (
        f"expected an order_events row for each fill-less order, got {rows}")
    for r in rows:
        assert r["event_type"] == "cancelled"
        assert r["venue"] == "webull"

    n_fills = ledger.execute("SELECT COUNT(*) c FROM fill").fetchone()["c"]
    assert n_fills == 0, "neither order executed; nothing should be in `fill`"


def test_a_working_standing_sell_also_gets_an_order_event(ledger):
    """The common case in production is not CANCELLED but still resting
    (ACCEPTED) -- a standing sell sits at the venue all session before it
    ever reaches a terminal status. That must record too, at whatever status
    the venue reports, not only once it is finished with.
    """
    resting = _fill_less("webull-ec2fb9bc", "reconciled|ec2fb9bc",
                         side=Side.SELL, status=OrderStatus.ACCEPTED)

    assert record_order(ledger, resting)

    row = ledger.execute(
        "SELECT event_type FROM order_events WHERE order_id = ?",
        ("webull-ec2fb9bc",)).fetchone()
    assert row["event_type"] == "accepted"
