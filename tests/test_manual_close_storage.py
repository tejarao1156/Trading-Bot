"""The ``manual_close_request`` table and its storage module (OPERATOR-MANUAL-CLOSE).

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.manual_close import (
    AlreadyPending,
    find_closing_fill,
    insert_request,
    load_requests,
    mark_applied,
    mark_resolved,
    pending_by_symbol,
    table_present,
)
from tbot.storage.trades import _contract_id

OCC = "TSLA260918C00370000"
NOW = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)


def _ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def test_the_table_exists_after_migrate(tmp_path):
    conn = _ledger(tmp_path)
    assert table_present(conn)


def test_a_naive_requested_at_is_refused(tmp_path):
    conn = _ledger(tmp_path)
    with pytest.raises(ValueError):
        insert_request(conn, occ_symbol=OCC, requested_at=dt.datetime(2026, 9, 14, 11, 0))


def test_a_second_pending_request_for_the_same_symbol_is_refused(tmp_path):
    """The natural key is occ_symbol, for pending rows: a second request while the first is
    still unresolved must not silently replace it and lose the operator's own first reason."""
    conn = _ledger(tmp_path)
    insert_request(conn, occ_symbol=OCC, requested_at=NOW, reason="first")
    with pytest.raises(AlreadyPending):
        insert_request(conn, occ_symbol=OCC, requested_at=NOW, reason="second")
    rows = load_requests(conn)
    assert len(rows) == 1
    assert rows[0].reason == "first"


def test_a_resolved_request_does_not_block_a_new_one_for_the_same_symbol(tmp_path):
    """Once a request resolves (applied/cancelled/expired) the SAME contract can be asked
    again later -- a new lot of it is a new request, never blocked by an old one's history."""
    conn = _ledger(tmp_path)
    first = insert_request(conn, occ_symbol=OCC, requested_at=NOW)
    assert mark_applied(conn, request_id=first.id, applied_at=NOW, applied_price=1.10,
                        fill_id="7")
    second = insert_request(conn, occ_symbol=OCC,
                            requested_at=NOW + dt.timedelta(hours=1))
    assert second.status == "pending"
    pending = pending_by_symbol(conn)
    assert set(pending) == {OCC}
    assert pending[OCC].id == second.id


def test_mark_applied_is_idempotent_and_never_flips_a_resolved_row_back(tmp_path):
    conn = _ledger(tmp_path)
    row = insert_request(conn, occ_symbol=OCC, requested_at=NOW)
    assert mark_applied(conn, request_id=row.id, applied_at=NOW, applied_price=1.10,
                        fill_id="1")
    # A retried cycle resolving the same (already-applied) row changes nothing.
    changed = mark_applied(conn, request_id=row.id, applied_at=NOW, applied_price=9.99,
                           fill_id="2")
    assert changed is False
    stored = load_requests(conn)[0]
    assert stored.applied_price == 1.10
    assert stored.fill_id == "1"


def test_an_unresolved_fill_leaves_the_price_unknown_not_zero(tmp_path):
    """Unknown is not zero (CLAUDE.md section 2): when no matching fill is found, the stored
    price and fill id are NULL, never 0.0 or an invented value."""
    conn = _ledger(tmp_path)
    row = insert_request(conn, occ_symbol=OCC, requested_at=NOW)
    assert mark_applied(conn, request_id=row.id, applied_at=NOW, applied_price=None,
                        fill_id=None)
    stored = load_requests(conn)[0]
    assert stored.status == "applied"
    assert stored.applied_price is None
    assert stored.fill_id is None


def test_mark_resolved_refuses_applied_as_a_terminal_status(tmp_path):
    conn = _ledger(tmp_path)
    row = insert_request(conn, occ_symbol=OCC, requested_at=NOW)
    with pytest.raises(ValueError):
        mark_resolved(conn, request_id=row.id, status="applied", at=NOW)


def test_find_closing_fill_reads_only_sell_fills_at_or_after_since(tmp_path):
    conn = _ledger(tmp_path)
    cid = _contract_id(conn, OCC, "TSLA", NOW.isoformat())
    # A BUY fill (positive qty) must never be read as the closing sell.
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
        "idempotency_key) VALUES (?,?,?,?,?,?,?)",
        ("buy-1", cid, 1, 1.00, 0.04, NOW.isoformat(), "buy-1:0"))
    # An OLDER sell, before `since`: must not be read either.
    older = NOW - dt.timedelta(hours=2)
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
        "idempotency_key) VALUES (?,?,?,?,?,?,?)",
        ("sell-old", cid, -1, 0.50, 0.04, older.isoformat(), "sell-old:0"))
    # The real closing sell, at or after `since`.
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
        "idempotency_key) VALUES (?,?,?,?,?,?,?)",
        ("sell-new", cid, -1, 1.12, 0.04, NOW.isoformat(), "sell-new:0"))
    conn.commit()

    found = find_closing_fill(conn, occ_symbol=OCC, since=NOW)
    assert found is not None
    price, _fill_id = found
    assert price == 1.12


def test_find_closing_fill_answers_none_when_nothing_matches(tmp_path):
    conn = _ledger(tmp_path)
    assert find_closing_fill(conn, occ_symbol=OCC, since=NOW) is None
