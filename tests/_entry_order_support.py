"""Entry orders for the tests that need a ``long_term`` prediction to have been (or not been) bought.

LEARN-3 (20 Nov 2026): a ``long_term_prediction`` row is a graded trade only when a filled entry
order exists for it. These write the two ledger rows that say so, in the shape the engine writes
(``trades.record_order``): an ``order_events`` row (seq 0, the order's final status, ``meta.strategy``)
and, for a fill, a ``fill`` row on the contract with a positive quantity.
"""
from __future__ import annotations

import datetime as dt
import itertools
import json
import sqlite3

_COUNTER = itertools.count(1)


def _contract_row(conn: sqlite3.Connection, occ: str, now: str) -> int:
    """The ``option_contract`` row for ``occ``, made if absent. Written by SQL, not through
    ``trades._contract_id``, because several fixtures spell an OCC symbol that code would refuse."""
    row = conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?",
                       (occ,)).fetchone()
    if row is not None:
        return int(row[0])
    cursor = conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, right, multiplier, "
        "root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?,?)",
        (occ, "TSLA", "2026-11-20", 400.0, "C", 100, "TSLA", now, now))
    return int(cursor.lastrowid)


def record_entry_order(conn: sqlite3.Connection, *, occ: str, at: dt.datetime,
                       status: str = "filled", strategy: str | None = "long_term",
                       qty: int = 1, venue: str = "webull") -> str:
    """One entry order at ``at`` for ``occ``; ``status`` is the ledger's word (``filled`` writes a
    fill row, ``cancelled`` writes none). ``strategy`` None writes no ``meta.strategy``."""
    n = next(_COUNTER)
    order_id = f"test-order-{n}"
    meta = {} if strategy is None else {"strategy": strategy, "carried_by": strategy}
    now = at.isoformat()
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
        "recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (order_id, 0, status, json.dumps({"quantity": 1, "limit_price": 1.0, "meta": meta}),
         now, now, f"test-key-{n}", venue))
    if status == "filled":
        contract_id = _contract_row(conn, occ, now)
        conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
            (order_id, contract_id, qty, 1.0, 0.0, now, f"test-fill-{n}", venue))
    conn.commit()
    return order_id
