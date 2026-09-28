"""G-VENUE-2 (DESIGN-S5-and-venue-2026-09-24.md, FG-VENUE items 2 and 3;
scope: `src/tbot/broker/webull.py`, `src/tbot/storage/trades.py` and tests
only -- see `docs/audit/fix-G-VENUE-2-round2-required.md` and
`fix-G-VENUE-2-round3-required.md`).

**V4 -- the ledger modelled Webull's fees instead of reading them -- was
already fixed in source by `17df14c`, before this branch changed anything.**
Its tests live in `tests/test_exv1_fill_epoch_and_fees.py`, one copy each:
`test_venue_row_fees_are_booked_not_modelled` (the $0.05 live buy and the
design's $0.08 sell), `test_a_sell_rows_itemised_fees_sum_to_eight_cents`,
`test_a_row_with_no_stated_fee_still_falls_back_to_the_model`,
`test_a_zero_venue_fee_is_booked_as_zero_not_modelled` and
`test_a_stated_fee_is_never_blended_with_the_modelled_figure`. **All five
use the venue's live nesting, `orders[i].fees`** -- `LIVE_FILLED_BUY`, the
live paper account's own bytes, or `live_shaped_row`, a copy of it with only
the nested `fees` list (and, for the sell, the side) swapped -- which is the
shape `_venue_itemised_fee` reads.

That was not true of round 2 of this branch, which said it was: three of
those five still put `fees` at the top of the row, a shape `order_records`
also accepts because it yields the row itself before what is nested under
it. So a reader that took a *nested* empty `fees: []` as a stated $0.00
(the verifier's M2n), or a *nested* stated `"0"` as absent (M0n), passed
every test, although the live venue sends `fees: []` at exactly that depth
(R2-B1, `docs/audit/fix-G-VENUE-2-verify.md`). Round 1 of this file had
duplicated the coverage on the same top-level shape and missed M1e (a reader
that never walks into `orders[i]`); that duplicate was removed in round 2.

**One test in that file uses a non-live shape on purpose:**
`test_the_fee_reader_was_proven_only_on_a_shape_the_venue_never_sends` puts
an invented top-level `"fee"` field on the row, because it asserts that this
shape is *not* read as the venue's number.

**V7 -- four venue orders had no `order_events` row.** Three standing sells
and one lost entry, none of which ever filled. `WebullBroker.reconcile()`
already returns every row it can read (`_describe_foreign`/`_emit_known`),
whether or not it carries a fill, and `storage.trades.record_order` already
writes an `order_events` row for whatever `PlacedOrder` it is handed,
fill-less or not. Both halves this build group owns
(`src/tbot/broker/webull.py`, `src/tbot/storage/trades.py`) are covered here
directly, guarding each against the specific regression that would reopen V7
at that layer.

**What this file proves, and what it deliberately does not.** The tests below
prove the adapter and storage layer only: `reconcile()` hands back every
fill-less row it can read, and `record_order` writes an event for whatever
`PlacedOrder` it is given, fill-less or not. The storage-layer test used to be
named `test_every_venue_order_has_an_order_event`, a name that claims the
end-to-end guarantee -- that V7 is closed for real traffic -- which this file
cannot prove and does not own the file to fix: `Engine._book_discovered`
skips every discovered order whose `.fills` list is empty
(`src/tbot/engine.py`, the `if not order.fills: continue` guard) *before*
either function this file guards is ever called, so in production a
fill-less discovered order still never reaches `record_order`. That test is
renamed below to what it actually checks
(`test_every_order_handed_to_the_recorder_gets_an_order_event`), and its
docstring says so. `engine.py` is not a file this build group owns
(DESIGN-S5-and-venue-2026-09-24.md's G-VENUE-2 lists only `webull.py` and
`trades.py`); the engine-level fix and its own end-to-end test are
G-VENUE-2b's, queued behind the TRAIL-1 build.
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


# V4 (fees) has no tests in this file. Round 1 put two here
# (`test_venue_row_fees_are_booked_not_modelled` -- a name identical to one
# already in `tests/test_exv1_fill_epoch_and_fees.py` -- and
# `test_a_row_that_states_no_fee_still_falls_back_to_the_model_labelled`), on
# a `fees`-at-top-level fixture that missed the M1e mutant (see the module
# docstring). Both are removed as pure duplication (N3 in
# docs/audit/fix-G-VENUE-2-round2-required.md): every assertion they made is
# made once in `test_exv1_fill_epoch_and_fees.py`, against a row nested under
# `orders[0]` as the venue sends it, and this build group changed no source
# those tests cover.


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


def test_every_order_handed_to_the_recorder_gets_an_order_event(ledger):
    """The storage-layer half of V7 -- and *only* that half.

    Renamed from ``test_every_venue_order_has_an_order_event``, which an
    independent verifier refused (B1, docs/audit/fix-G-VENUE-2-verify.md):
    that name claims every venue order gets an event end to end, which is not
    true in production. `Engine._book_discovered` skips every discovered
    order whose ``.fills`` list is empty (`src/tbot/engine.py`, the
    ``if not order.fills: continue`` guard) *before* `record_order` -- the
    function this test actually calls -- is ever reached. This test proves
    only that when a fill-less `PlacedOrder` **is** handed to `record_order`
    (both of the shapes reconcile can hand back -- a standing sell and a lost
    entry, neither with fills), it writes its own ``order_events`` row,
    exactly as a filled order does. A writer gated on ``order.fills`` (the
    recorder-level version of the same mistake) would silently return here
    without writing anything, and this asserts the row exists rather than
    only that the call did not raise. The end-to-end guarantee -- that the
    *engine* hands every discovered order to this recorder in the first
    place -- is not proven by this test and is G-VENUE-2b's to fix and prove,
    against `engine.py`, which this build group does not own.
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
