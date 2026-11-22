"""M-8 (d) (P21 wave 2, 21 Nov 2026), the end-to-end stamp test that M-9 (PAPER-3) must keep green.

LEARN-3 (``learning/tier_promotion.py``) reads a ``long_term`` prediction row as a trade only when an
entry order of that strategy FILLED, pairing the row and the order by contract and by instant: the
row's ``cycle_at`` against the order's ``order_events.occurred_at``, inside ``ENTRY_MATCH_TOLERANCE_S``
(2 s). On the live ledger every one of 29 filled entries matched at exactly 0.000 s, because both are
written from ONE cycle clock: ``Engine.tick``'s ``now``. The real send to the venue is 7 to 17 s later
(PAPER-3's own evidence). So the order's ``occurred_at`` must stay the cycle clock; the true send time
belongs in the payload, never in that column. Moving it (the gap hunt's first wording of PAPER-3: "stamp
from the wall clock") would make every row read as unfilled and the tuner count zero trades, silently.

This file runs the real ``Engine`` and the real writers (``record_order`` through the hook,
``record_forward_cycle`` for the prediction row, ``strategy_outcomes_since_version`` for the reader) and
asserts the one property: the stamp of the order and the stamp of the row are the same instant, and
LEARN-3 reads the lot as filled.

**The brokers here report a send time** (``order_timing``, PAPER-3), 12 s after the cycle clock, and the
order is recorded the way the application's hook records it (``_order_timing_of`` -> ``record_order(
timing=...)``). Review M9 (21 Nov 2026): without that the test never exercised the one change PAPER-3
could make wrong, ``occurred_at`` taken from ``timing["sent_at"]``, and that mutant survived it.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tbot import app as app_module
from tbot.broker.simulator import SimulatedBroker
from tbot.data.chain import ChainSnapshot
from tbot.engine import Engine
from tbot.learning import tier_promotion as tp
from tbot.learning.shadow import record_forward_cycle
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tbot.storage import shadow as shadow_db
from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_order
from tests.test_long_term_did_not_consume_the_other_proposers_counters import (
    OPEN,
    _cfg,
    _intent,
    ladder_at,
)

LT_OCC = "TSLA260925C00410000"


@pytest.fixture()
def conn():
    c = connect(":memory:")
    migrate(c)
    yield c
    c.close()


class _Wall:
    """A wall clock that moves 12 s each time the broker is asked to send, as the live venue does."""

    def __init__(self) -> None:
        self.t = OPEN

    def __call__(self) -> dt.datetime:
        return self.t


SENT_AT = OPEN + dt.timedelta(seconds=12)


class _TimedSimulator(SimulatedBroker):
    """The simulator, reporting a send time 12 s after the cycle clock, as the live adapter does."""

    def order_timing(self, order_id):
        return {"sent_at": SENT_AT.isoformat(), "terminal_at": (SENT_AT + dt.timedelta(seconds=2)).isoformat(),
                "venue_status": "filled", "rested_s": 2.0}


class _SlowVenue:
    """The simulator, but ``submit`` takes 12 seconds of wall time to reach the (simulated) venue."""

    def __init__(self, wall: _Wall) -> None:
        self._inner = _TimedSimulator(clock=OPEN)
        self.wall = wall

    def submit(self, intent, key):
        self.wall.t = self.wall.t + dt.timedelta(seconds=12)
        return self._inner.submit(intent, key)

    def __getattr__(self, name):
        return getattr(self._inner, name)


def _one_cycle(conn, broker):
    lt = _intent(LT_OCC, 410.0, 5.00, strategy=LONG_TERM)
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80,
                         quotes=[lt.legs[0].quote])
    config = _cfg()
    engine = Engine(ladder=ladder_at(OPEN), portfolio=Portfolio(starting_cash=10_000.0),
                    broker=broker, config=config, fetch_news=lambda _now: [],
                    fetch_chain=lambda _now: snap, propose=lambda *_: [lt],
                    exit_rules=ExitRules(), dry_run=False, marks=dict,
                    on_order=lambda order: record_order(
                        conn, order, timing=app_module._order_timing_of(broker, order)))
    result = engine.tick(OPEN)
    filled = [o for o in result.orders if not (o.intent.meta or {}).get("exit")]
    assert len(filled) == 1 and filled[0].fills, result.errors
    written = record_forward_cycle(conn, result, config=config, spot=372.80, spot_source="cboe")
    assert written == 1, "premise: the cycle wrote its long_term prediction row"
    row = conn.execute("SELECT id, cycle_at FROM long_term_prediction WHERE occ_symbol = ?",
                       (LT_OCC,)).fetchone()
    assert shadow_db.resolve_prediction(
        conn, int(row["id"]), exit_at=OPEN + dt.timedelta(hours=2), exit_price=None,
        exit_source="test", pnl_dollars=12.0, pnl_pct=None, resolution="WIN",
        table="long_term_prediction")
    return result, row


def _stamps(conn, row):
    event = conn.execute(
        "SELECT occurred_at, payload_json FROM order_events WHERE seq = 0 ORDER BY event_id LIMIT 1"
    ).fetchone()
    payload = json.loads(event["payload_json"])
    assert payload["timing"]["sent_at"] == SENT_AT.isoformat(), "premise: the send time rode in the payload"
    order_at = dt.datetime.fromisoformat(event["occurred_at"])
    row_at = dt.datetime.fromisoformat(row["cycle_at"])
    return order_at, row_at


def test_an_order_stamp_and_its_prediction_row_shared_one_clock(conn):
    result, row = _one_cycle(conn, _TimedSimulator(clock=OPEN))

    order_at, row_at = _stamps(conn, row)

    assert order_at == row_at == result.at == OPEN, (order_at, row_at, result.at)
    graded = tp.strategy_outcomes_since_version(conn, "long_term")
    assert [g.cycle_at for g in graded] == [OPEN], (
        "LEARN-3 read the filled entry as unfilled: the stamps of the order and of the row disagree")


def test_a_slow_send_did_not_move_the_orders_stamp_off_the_cycle_clock(conn):
    """The venue takes 12 s of wall time to take the order. The row and the order are still the one
    cycle instant; the real send time is not in this column (PAPER-3 puts it in the payload)."""
    wall = _Wall()
    _result, row = _one_cycle(conn, _SlowVenue(wall))
    assert wall.t - OPEN == dt.timedelta(seconds=12), "premise: the send took 12 s"

    order_at, row_at = _stamps(conn, row)

    assert order_at == row_at == OPEN, (order_at, row_at)
    assert abs((order_at - row_at).total_seconds()) <= tp.ENTRY_MATCH_TOLERANCE_S
    assert [g.cycle_at for g in tp.strategy_outcomes_since_version(conn, "long_term")] == [OPEN]


def test_an_order_stamped_by_the_wall_clock_made_every_row_unfilled(conn):
    """The mistake M-9 must not make, shown: move ``occurred_at`` to a send time 12 s later and LEARN-3
    reads the same lot as unfilled and counts zero trades."""
    _result, row = _one_cycle(conn, _TimedSimulator(clock=OPEN))
    later = (OPEN + dt.timedelta(seconds=12)).isoformat()
    conn.execute("UPDATE order_events SET occurred_at = ? WHERE seq = 0", (later,))
    conn.commit()

    assert row["cycle_at"] == OPEN.astimezone(dt.UTC).isoformat()   # the row's stamp did not move
    assert tp.strategy_outcomes_since_version(conn, "long_term") == []
