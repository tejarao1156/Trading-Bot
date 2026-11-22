"""PAPER-3 / M-9 (9a) (P21 wave 2, 21 Nov 2026): an order row said nothing about when it really went.

``order_events`` holds one terminal row per order, stamped with the CYCLE's clock (``occurred_at``: the
instant ``Engine.tick`` started). The real send to the venue is 7 to 17 s later and the row could not
say when it happened, how long the order rested, what the venue's last word was, or why a cancelled
entry was cancelled (24 of 39 entry orders on 19 and 20 Nov were cancelled with ``reject_reason`` null).

**``occurred_at`` does not move** (``tests/test_an_order_stamp_and_its_prediction_row_shared_one_clock.py``:
LEARN-3 pairs the order with its prediction row by that stamp inside 2 s). The facts go in the payload,
under a ``timing`` key next to ``meta``: ``sent_at`` (the adapter's clock just before the place call),
``terminal_at``, ``rested_s``, ``venue_status`` (the adapter's reading of the venue's last status),
and for an entry the adapter cancelled, ``cancel_requested_at`` and ``cancel_cause``. The adapter keeps
them per order (``WebullBroker.order_timing``); the application's hook hands them to ``record_order``.
A source that has none (the simulator, a discovered order) writes no ``timing`` key: unknown is not a
time. The clock is the adapter's (``now()``), here a ticking test clock.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from test_webull_broker import TRADING_TS, FakeVenue, Resp, broker, detail, intent

from tbot import app as app_mod
from tbot.broker.base import OrderStatus
from tbot.broker.simulator import SimulatedBroker
from tbot.broker.webull import client_order_id
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order

KEY = "entry|k"


class Ticking:
    """A wall clock that moves one second each time it is read."""

    def __init__(self, start: dt.datetime) -> None:
        self.t = start

    def __call__(self) -> dt.datetime:
        self.t = self.t + dt.timedelta(seconds=1)
        return self.t


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def _payload(conn, order_id):
    row = conn.execute("SELECT payload_json, occurred_at FROM order_events WHERE order_id = ?",
                       (order_id,)).fetchone()
    return json.loads(row["payload_json"]), dt.datetime.fromisoformat(row["occurred_at"])


def _filled_order():
    """An entry the venue fills on the first look; the adapter's clock starts 7 s after the cycle."""
    clock = Ticking(TRADING_TS + dt.timedelta(seconds=7))
    b = broker(FakeVenue(details=[detail("FILLED", filled=1, price=1.40)]), clock=clock)
    return b, b.submit(intent(), KEY)


def test_an_order_row_carried_the_cycle_start_not_the_send_time(conn):
    b, order = _filled_order()
    assert order.status is OrderStatus.FILLED
    timing = b.order_timing(order.order_id)
    assert timing is not None

    assert record_order(conn, order, timing=timing)
    payload, occurred_at = _payload(conn, order.order_id)

    assert occurred_at == TRADING_TS, "the stamp column moved off the cycle clock"
    sent_at = dt.datetime.fromisoformat(payload["timing"]["sent_at"])
    terminal_at = dt.datetime.fromisoformat(payload["timing"]["terminal_at"])
    assert sent_at > TRADING_TS + dt.timedelta(seconds=7), "the send time is the adapter's, not the cycle's"
    assert terminal_at >= sent_at
    assert payload["timing"]["rested_s"] == pytest.approx((terminal_at - sent_at).total_seconds())
    assert payload["timing"]["venue_status"] == "filled"
    assert payload["timing"].get("cancel_cause") is None and "cancel_requested_at" not in payload["timing"]


def test_a_cancelled_entry_left_no_cause(conn):
    """The venue never fills it; the adapter cancels at the end of its budget. The row now says so."""
    clock = Ticking(TRADING_TS + dt.timedelta(seconds=7))
    venue = FakeVenue(details=[detail("SUBMITTED")],
                      after_cancel=Resp({"orders": [{"order_status": "CANCELLED", "order_id": "WB-1",
                                                     "filled_quantity": "0", "avg_filled_price": ""}]}))
    b = broker(venue, clock=clock)
    order = b.submit(intent(), KEY)
    assert order.status is OrderStatus.CANCELLED and order.fills == []
    assert venue.cancelled, "premise: the adapter cancelled it"

    record_order(conn, order, timing=b.order_timing(order.order_id))
    payload, occurred_at = _payload(conn, order.order_id)

    timing = payload["timing"]
    assert occurred_at == TRADING_TS
    assert timing["venue_status"] == "cancelled"
    assert timing["cancel_cause"] and "budget" in timing["cancel_cause"], timing
    requested = dt.datetime.fromisoformat(timing["cancel_requested_at"])
    sent = dt.datetime.fromisoformat(timing["sent_at"])
    terminal = dt.datetime.fromisoformat(timing["terminal_at"])
    assert sent <= requested <= terminal, timing
    assert timing["rested_s"] > 0.0


def test_a_cancel_after_a_failed_place_said_so(conn):
    """The place call raised; the order may exist, so the adapter cancelled it: the cause names that."""
    clock = Ticking(TRADING_TS + dt.timedelta(seconds=7))
    venue = FakeVenue(place=RuntimeError("502 Bad Gateway"),
                      details=[Resp({"orders": [{"order_status": "CANCELLED", "order_id": "WB-1",
                                                 "filled_quantity": "0", "avg_filled_price": ""}]})])
    b = broker(venue, clock=clock)
    order = b.submit(intent(), KEY)
    assert order.status is OrderStatus.CANCELLED
    timing = b.order_timing(order.order_id)
    assert timing["cancel_cause"] and "RuntimeError" in timing["cancel_cause"], timing


def test_an_order_with_no_timing_wrote_no_timing_key(conn):
    """The simulator, a discovered order and an old caller: no key at all, never an invented time."""
    sim = SimulatedBroker(clock=TRADING_TS)
    order = sim.submit(intent(), KEY)
    assert record_order(conn, order)
    assert "timing" not in _payload(conn, order.order_id)[0]
    assert getattr(sim, "order_timing", None) is None


def test_an_unknown_order_has_no_timing():
    b = broker(FakeVenue())
    assert b.order_timing(client_order_id("never sent")) is None


def test_the_timing_kept_per_order_is_bounded():
    """One entry per order, kept in memory only: it cannot grow for ever."""
    clock = Ticking(TRADING_TS)
    b = broker(FakeVenue(details=[detail("FILLED", filled=1, price=1.40)]), clock=clock)
    for n in range(400):
        b.submit(intent(), f"entry|{n}")
    assert len(b._timing) <= 256
    assert b.order_timing(client_order_id("entry|399")) is not None


def test_the_hook_passed_the_adapters_timing_to_the_ledger(tmp_path):
    """Through the real ``build``: the ``_on_order`` hook asks the engine's broker for the order's
    timing and files it. (A stand-in broker with ``order_timing``; the adapter's own is tested above.)"""

    class WithTiming(SimulatedBroker):
        def order_timing(self, order_id):
            return {"sent_at": "2026-09-03T15:00:12+00:00", "venue_status": "filled"}

    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"},
                        broker=WithTiming(clock=TRADING_TS))
    try:
        order = SimulatedBroker(clock=TRADING_TS).submit(intent(), KEY)
        app.engine.on_order(order)
        payload, occurred_at = _payload(app.conn, order.order_id)
        assert payload["timing"] == {"sent_at": "2026-09-03T15:00:12+00:00", "venue_status": "filled"}
        assert occurred_at == TRADING_TS
    finally:
        app.close()


def test_a_broker_whose_timing_raised_did_not_stop_the_recording(tmp_path):
    class Raises(SimulatedBroker):
        def order_timing(self, order_id):
            raise RuntimeError("no timing today")

    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"},
                        broker=Raises(clock=TRADING_TS))
    try:
        order = SimulatedBroker(clock=TRADING_TS).submit(intent(), KEY)
        app.engine.on_order(order)
        payload, _ = _payload(app.conn, order.order_id)
        assert "timing" not in payload and payload["quantity"] == 1
    finally:
        app.close()


def test_the_first_send_time_is_kept():
    """A later note (a settle, a retry) can add to an order's timing but never move the send."""
    b = broker(FakeVenue())
    coid = client_order_id("entry|first-send")
    b._note_timing(coid, sent_at="2026-09-03T15:00:07+00:00")
    b._note_timing(coid, sent_at="2026-09-03T15:09:99+00:00", venue_status="cancelled")
    assert b.order_timing(coid) == {"sent_at": "2026-09-03T15:00:07+00:00", "venue_status": "cancelled"}
