"""Regression for VALIDATE-0927 survivor 3 (engine-discovered-fill-decision).

A reconcile-discovered venue fill has no row in ``decision``, so the audit
trail for that entry is missing although its order carries a full
decision-shaped meta payload. Measured on the live ledger: fill_id 58 (order
``44e02fd47c42f7e8c9b3438cebc069b8``, TSLA260930P00352500, $0.87 BUY) --
``SELECT * FROM decision WHERE limit_price=0.87`` returns 0 rows, and its
``order_events`` row's ``idempotency_key`` is ``venue-fill|webull|44e02fd4...``,
unlike every other entry's ``entry|...``.

``_record_refusals`` writes one ``decision`` row per entry, but only for
``result.orders`` -- and ``Engine._book_discovered`` never appends a
``DiscoveredBooking`` there (see ``Application.discovered_entries``, and
``tests/test_a_late_fill_found_by_discovery_was_never_learned_from.py`` for
the identical gap in the learning loop). ``app.build``'s ``_on_order`` is the
writer both paths share -- it is ``Engine.on_order``, called from
``Engine._record`` on every fill this ledger books, submitted or discovered --
so these drive the fix through it exactly as the live bot would call it.
"""

from __future__ import annotations

import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus
from tbot.engine import DiscoveredBooking
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_strategy_lab import _quote

AT = dt.datetime(2026, 9, 25, 15, 56, 20, tzinfo=dt.UTC)
KEY = "venue-fill|webull|44e02fd47c42f7e8c9b3438cebc069b8"

BELIEF = {"confidence": 0.61, "carried_by": "news", "event_class": "recall",
         "factors": {"news": 0.61}}


def _booking(*, meta: dict, price: float = 0.87, deltas=(1,),
            keys=None) -> DiscoveredBooking:
    q = _quote(dt.date(2026, 9, 30), 352.5, "P", 0.85, 0.89, delta=0.30)
    fills = [Fill(occ_symbol=q.occ_symbol, quantity=d, price=price, fees=0.05,
                  filled_at=AT, spread_at_fill=0.04, venue="webull")
             for d in deltas]
    return DiscoveredBooking(
        order_id="44e02fd47c42f7e8c9b3438cebc069b8", idempotency_key=KEY,
        status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                          limit_price=price, submitted_at=AT, meta=meta),
        submitted_at=AT, fills=fills, venue="webull",
        fill_keys=tuple(keys if keys is not None
                        else [f"{KEY}:{i}:{d}" for i, d in enumerate(deltas)]))


@pytest.fixture()
def app(tmp_path):
    from tbot.app import build

    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def _decision_row(app, decision_id: str):
    return app.conn.execute(
        "SELECT * FROM decision WHERE decision_id = ?", (decision_id,)
    ).fetchone()


def test_a_discovered_fill_left_no_decision_row(app):
    booking = _booking(meta=BELIEF)
    app.engine.on_order(booking)
    row = _decision_row(app, KEY)
    assert row is not None, (
        "a reconcile-discovered fill left no row in `decision`, although its "
        "order_events row carries a full decision-shaped meta payload")
    assert row["action"] == "buy"
    assert row["qty"] == 1
    assert row["limit_price"] == pytest.approx(0.87)


def test_a_discovered_fill_with_no_recorded_belief_still_gets_a_decision_row(app):
    """The learning loop needs a real confidence to grade a lesson and skips a
    placeholder intent (see the discovery-learning test this mirrors); the
    audit trail has no such excuse -- an entry happened and must be visible in
    `decision` whether or not this process remembers deciding it."""
    booking = _booking(meta={"reconciled": True, "client_order_id": "x"})
    app.engine.on_order(booking)
    assert _decision_row(app, KEY) is not None


def test_a_discovered_sell_is_not_recorded_as_an_entry_decision(app):
    """A discovered SELL is an exit. `_record_refusals` writes a `decision`
    row only for `result.orders`, which holds entries alone -- an exit gets
    none today -- so this fix must not start giving exits one."""
    booking = _booking(meta=BELIEF, deltas=(-1,))
    app.engine.on_order(booking)
    assert _decision_row(app, KEY) is None


def test_a_leg_this_booking_did_not_apply_is_not_recorded(app):
    """`fill_keys` marks which legs THIS reconcile actually booked; a `None`
    means "already booked by an earlier reconcile", and recording it again
    here would write a decision for a fill that was never new."""
    booking = _booking(meta=BELIEF, keys=[None])
    app.engine.on_order(booking)
    assert _decision_row(app, KEY) is None


def test_a_second_reconcile_of_the_same_order_does_not_double_the_row(app):
    """The ordinary, silent case: the venue reports a fill already booked.
    `idempotency_key` is the same string across every reconcile of one order,
    and `record_decision`'s natural key must collapse the repeat to one row."""
    app.engine.on_order(_booking(meta=BELIEF))
    app.engine.on_order(_booking(meta=BELIEF))
    n = app.conn.execute(
        "SELECT COUNT(*) AS n FROM decision WHERE decision_id = ?", (KEY,)
    ).fetchone()["n"]
    assert n == 1, "a repeated reconcile of one fill wrote a second decision row"


def test_a_submitted_entry_still_gets_exactly_its_one_decision_row(app):
    """Requirement zero: the ordinary submit path's own `decision` write
    (through `_record_refusals`, on `result.orders`) is untouched by this --
    `_on_order` fires on a submitted order too, and it must not ALSO write a
    second, discovery-shaped row for it."""
    from tbot.broker.base import PlacedOrder

    booking = _booking(meta=BELIEF)
    submitted = PlacedOrder(
        order_id=booking.order_id, idempotency_key=booking.idempotency_key,
        status=booking.status, intent=booking.intent,
        submitted_at=booking.submitted_at, fills=booking.fills,
        venue=booking.venue)
    app.engine.on_order(submitted)
    n = app.conn.execute(
        "SELECT COUNT(*) AS n FROM decision WHERE decision_id = ?", (KEY,)
    ).fetchone()["n"]
    assert n == 0, (
        "a plain (non-discovered) PlacedOrder was recorded by the discovery "
        "path too, which is not this fix's job -- `_record_refusals` owns it")
