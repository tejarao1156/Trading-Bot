"""A fill venue discovery booked late never became a lesson.

`Application._learn` recorded lessons from `result.orders` only, reading
`order.fills[0]`. Venue discovery books a late fill through `apply_fill` and
`_record(booked)` -- the book and the ledger both move -- but never appends it
to `result.orders`; the only append is on the submit path. So an entry that
came back working with no fill, whose cancel then failed and which filled a
minute later, was in the book and the ledger and never in the learning record:
exactly the trades where the book and the venue had diverged. And `fills[0]`
graded a two-contract fill as one.

The writer is `build`'s `_on_order`, which sees every `DiscoveredBooking` the
engine hands the ledger; the reader is `_learn`, on the next cycle it runs. An
order discovered after a restart carries a placeholder intent with no recorded
belief, and no lesson is invented for it.
"""
import datetime as dt

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.engine import CycleResult, DiscoveredBooking
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tests.test_strategy_lab import _quote

AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)
KEY = "entry|2026-09-18|TSLA260925C00370000:buy:2|2|1.80#0"


def _booking(*, meta: dict, deltas=(2,), keys=None) -> DiscoveredBooking:
    q = _quote(dt.date(2026, 9, 25), 370.0, "C", 1.75, 1.80, delta=0.35,
               theta=-0.05, volume=9000.0, oi=2000.0)
    fills = [Fill(occ_symbol=q.occ_symbol, quantity=d, price=1.80, fees=0.05,
                  filled_at=AT, spread_at_fill=0.05, venue="simulator")
             for d in deltas]
    return DiscoveredBooking(
        order_id="sim-late", idempotency_key=KEY, status=OrderStatus.FILLED,
        intent=OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=2,
                           limit_price=1.80, submitted_at=AT, meta=meta),
        submitted_at=AT, fills=fills, venue="simulator",
        fill_keys=tuple(keys if keys is not None
                        else [f"{KEY}:{i}:{d}" for i, d in enumerate(deltas)]))


BELIEF = {"confidence": 0.61, "carried_by": "news", "event_class": "recall",
          "factors": {"news": 0.61}}


@pytest.fixture()
def app(tmp_path):
    from tbot.app import build

    a = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    assert a.learning is not None, "the learning loop is not built"
    yield a
    a.close()


def _cycle():
    return CycleResult(at=AT, level=Level.L4_FULL, market_open=True)


def _pending(app) -> set[str]:
    return set(app.learning.reflections.pending)       # keyed by decision id


def test_a_late_fill_found_by_discovery_was_never_learned_from(app):
    app.engine.on_order(_booking(meta=BELIEF))
    app._learn(AT, _cycle())                 # `result.orders` is empty
    assert KEY in _pending(app), (
        "a fill the book and the ledger hold, booked by discovery, produced no "
        "lesson")
    assert app.learning._entry[KEY]["quantity"] == 2, \
        "a two-contract discovered fill was graded as one"


def test_a_discovered_fill_with_no_recorded_belief_invents_no_lesson(app):
    """A placeholder intent after a restart has no confidence to grade."""
    app.engine.on_order(_booking(meta={"reconciled": True}))
    app._learn(AT, _cycle())
    assert KEY not in _pending(app)


def test_a_leg_discovery_did_not_apply_is_not_learned_from(app):
    app.engine.on_order(_booking(meta=BELIEF, keys=[None]))
    app._learn(AT, _cycle())
    assert KEY not in _pending(app)


def test_a_submitted_fill_is_still_learned_from_exactly_as_before(app):
    """Requirement zero for the submit path, which now shares the loop."""
    order = _booking(meta=BELIEF)
    submitted = PlacedOrder(
        order_id=order.order_id, idempotency_key=order.idempotency_key,
        status=order.status, intent=order.intent,
        submitted_at=order.submitted_at, fills=order.fills, venue=order.venue)
    result = _cycle()
    result.orders.append(submitted)
    app._learn(AT, result)
    assert KEY in _pending(app)
    assert app.learning._entry[KEY]["quantity"] == 2
