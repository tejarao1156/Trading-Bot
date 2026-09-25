"""EX-D N1: a protective stop's own lifecycle is not a joinable decision.

``trades.record_protective_event`` (DESIGN-exits-v2.md §1.2) writes several
``order_events`` rows under ONE ``order_id`` -- created, accepted, zero or
more ratchets, then cancelled or filled -- and by
``trades.protective_base_key``'s own design each carries a DIFFERENT
``idempotency_key`` (``"{base}:{event_type}[:{occurred_at}]"``) so the
ratchet's history survives a restart.

``ledger_join._decision_of_order`` read ``order_events`` generically and
treated every row's ``idempotency_key`` as a candidate decision id for its
``order_id``. The first two rows any armed protective stop ever wrote --
``created`` then ``accepted``, both on one order id -- landed on two DIFFERENT
keys, and the join logged that as "order ... carries two idempotency keys",
exactly the false disagreement CLAUDE.md warns a coupling like this invites.
Nothing about the entry decision that opened the lot was actually confused;
the protective stop's own routine lifecycle was mistaken for one order
changing its mind about which decision placed it.
"""
import datetime as dt
import logging

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.ledger_join import _decision_of_order, join_round_trips
from tbot.storage.trades import record_order, record_protective_event
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    order,
)

VENUE = "webull"
OCC = "TSLA260918C00390000"
OPENED_AT = dt.datetime(2026, 9, 24, 14, 30, tzinfo=dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _write_protective_lifecycle(conn, order_id="stop-1"):
    """created then accepted, on one order id -- the shape every armed stop
    writes on its very first cycle, and the smallest reproduction of the
    defect: two rows, one order_id, two different idempotency keys."""
    t0 = dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC)
    record_protective_event(
        conn, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, gen=0,
        event_type="created", order_id=order_id, occurred_at=t0,
        stop=1.10, limit=1.05, qty=1)
    record_protective_event(
        conn, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT, gen=0,
        event_type="accepted", order_id=order_id, occurred_at=t0,
        stop=1.10, limit=1.05, qty=1)
    return order_id


def test_a_protective_event_was_logged_as_a_key_disagreement(ledger, caplog):
    order_id = _write_protective_lifecycle(ledger)

    # Sanity: this really did write two DIFFERENT idempotency keys under one
    # order_id, which is the exact precondition the old code mishandled.
    rows = ledger.execute(
        "SELECT idempotency_key FROM order_events WHERE order_id = ?",
        (order_id,)).fetchall()
    keys = {r["idempotency_key"] for r in rows}
    assert len(keys) == 2, "fixture did not reproduce the precondition"

    with caplog.at_level(logging.WARNING, logger="tbot.storage.ledger_join"):
        out = _decision_of_order(ledger)

    disagreements = [r for r in caplog.records
                     if "carries two idempotency keys" in r.message]
    assert not disagreements, (
        f"a protective stop's own lifecycle was logged as a key "
        f"disagreement: {[r.message for r in disagreements]}")

    # And it must never be read as a decision id either: neither key names a
    # decision that opened anything, so the order id must not resolve to one.
    assert order_id not in out


def test_a_genuine_two_key_disagreement_on_a_real_order_is_still_caught(
        ledger, caplog):
    """The protective skip must not swallow a REAL disagreement.

    Two ordinary (non-protective) `order_events` rows filed under one
    order_id with two different idempotency keys is the actual finding this
    warning exists to catch -- a ledger that has lost track of which decision
    placed an order -- and it must still fire.
    """
    now = dt.datetime(2026, 9, 24, 15, 0, tzinfo=dt.UTC)
    ledger.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, "
        "occurred_at, recorded_at, idempotency_key, venue) VALUES "
        "(?,1,'created',NULL,?,?,?,?)",
        ("real-order-1", now.isoformat(), now.isoformat(), "decision-a", VENUE))
    ledger.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, "
        "occurred_at, recorded_at, idempotency_key, venue) VALUES "
        "(?,2,'accepted',NULL,?,?,?,?)",
        ("real-order-1", now.isoformat(), now.isoformat(), "decision-b", VENUE))

    with caplog.at_level(logging.WARNING, logger="tbot.storage.ledger_join"):
        out = _decision_of_order(ledger)

    disagreements = [r for r in caplog.records
                     if "carries two idempotency keys" in r.message]
    assert disagreements, (
        "a real disagreement between two non-protective order_events rows "
        "must still be logged -- the protective skip is too broad")
    assert out["real-order-1"] == "decision-a"


def test_the_join_still_resolves_the_real_entry_order_beside_a_protective_one(
        ledger):
    """The fix must not cost the ordinary join anything: a real entry/exit
    order beside an unrelated protective stop still joins to its decision."""
    _write_protective_lifecycle(ledger, order_id="stop-1")
    record_order(ledger, order("buy-1", qty=1, price=0.87, limit=1.81))

    out = _decision_of_order(ledger)
    assert out["webull-buy-1"] == "buy-1"
    assert "stop-1" not in out
    assert join_round_trips(ledger).available
