"""OPERATOR-MANUAL-CLOSE: the read-only fields ``/api/positions`` and ``/api/trades`` serve,
and (LLM-CONSOLE Feature 7b, 14 Nov 2026) the real Sell button's own write path,
``POST /api/manual_close/<occ_symbol>/request``.

The dashboard stayed strictly read-only (CLAUDE.md section 7) until Feature 7's Apply/Reject
button; Feature 7b is the second deliberate, narrow exception, reusing the SAME already-shipped
``tbot.storage.manual_close.insert_request`` write path every CLI request already goes
through, never a second, divergent one. ``tests/test_no_control_exists_anywhere_on_the_page.py``
(run with its own widened, pinned exception) is the proof the page's HTML/JS gained exactly
this one more control and nothing else; these tests are the proof the SERVER side works.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.manual_close import insert_request, pending_by_symbol
from tbot.storage.post_exit_trace import insert_sample
from tbot.storage.trades import rebuild_portfolio, record_order
from tbot.web.api import DashboardState, create_app
from tests._capital_cli_support import add_open_position
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import order

OCC = "TSLA261009C00380000"
AT = dt.datetime(2026, 10, 2, 14, 0, tzinfo=dt.UTC)
NOW = dt.datetime(2026, 10, 5, 10, 0, tzinfo=ET)


def _client(tmp_path, *, conn_override=None):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    return conn, path


def _state(conn):
    pf = rebuild_portfolio(conn, 1000.0)
    return DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
               "max_chain_staleness_s": 1200},
        portfolio=pf, conn=conn)


def test_a_pending_manual_close_shows_as_a_read_only_badge_on_positions(tmp_path):
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    insert_request(conn, occ_symbol=OCC, requested_at=NOW)
    client = TestClient(create_app(_state(conn)))
    body = client.get("/api/positions").json()
    assert len(body) == 1
    assert body[0]["symbol"] == OCC
    assert body[0]["manual_close_pending"] is True


def test_a_position_with_no_pending_request_shows_no_badge(tmp_path):
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    client = TestClient(create_app(_state(conn)))
    body = client.get("/api/positions").json()
    assert len(body) == 1
    assert body[0]["manual_close_pending"] is False


def test_the_post_exit_trace_is_served_on_the_closed_trade_it_belongs_to(tmp_path):
    conn, _path = _client(tmp_path)
    entry_at = dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC)
    exit_at = dt.datetime(2026, 9, 28, 15, 0, tzinfo=dt.UTC)
    record_order(conn, order("e1", qty=1, price=1.00, limit=1.0, at=entry_at, occ=OCC,
                             fees=0.04))
    record_order(conn, order("x1", qty=-1, price=1.20, limit=0.5, at=exit_at, occ=OCC,
                             fees=0.04))
    insert_sample(conn, occ_symbol=OCC, sampled_at=exit_at + dt.timedelta(minutes=5),
                 closed_at=exit_at, minutes_since_exit=5.0, bid=1.15, ask=1.25, mark=1.20,
                 exit_price=1.20, exit_reason="target")
    client = TestClient(create_app(_state(conn)))
    body = client.get("/api/trades").json()
    assert body["available"] is True
    assert len(body["trades"]) == 1
    trace = body["trades"][0]["post_exit_trace"]
    assert trace == [{"sampled_at": trace[0]["sampled_at"], "minutes_since_exit": 5.0,
                      "bid": 1.15, "ask": 1.25, "mark": 1.20}]


def test_a_trade_with_no_recorded_trace_serves_an_empty_list_not_a_missing_key(tmp_path):
    conn, _path = _client(tmp_path)
    entry_at = dt.datetime(2026, 9, 28, 14, 0, tzinfo=dt.UTC)
    exit_at = dt.datetime(2026, 9, 28, 15, 0, tzinfo=dt.UTC)
    record_order(conn, order("e1", qty=1, price=1.00, limit=1.0, at=entry_at, occ=OCC,
                             fees=0.04))
    record_order(conn, order("x1", qty=-1, price=1.20, limit=0.5, at=exit_at, occ=OCC,
                             fees=0.04))
    client = TestClient(create_app(_state(conn)))
    body = client.get("/api/trades").json()
    assert body["trades"][0]["post_exit_trace"] == []


# ------------------------------------------- Feature 7b: the real Sell button's write path
def test_the_manual_close_request_route_is_post_only(tmp_path):
    conn, _path = _client(tmp_path)
    client = TestClient(create_app(_state(conn)))
    assert client.get(f"/api/manual_close/{OCC}/request").status_code in (404, 405)


def test_manual_close_request_refuses_with_no_ledger():
    client = TestClient(create_app(DashboardState(conn=None)))
    body = client.post(f"/api/manual_close/{OCC}/request").json()
    assert body["available"] is False


def test_manual_close_request_refuses_when_the_switch_is_off(tmp_path):
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    state = DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
               "max_chain_staleness_s": 1200, "manual_close_enabled": False},
        portfolio=rebuild_portfolio(conn, 1000.0), conn=conn)
    client = TestClient(create_app(state))
    body = client.post(f"/api/manual_close/{OCC}/request").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "manual_close_enabled is false" in body["note"]
    assert pending_by_symbol(conn, strict=True) == {}


def test_manual_close_request_refuses_a_symbol_that_is_not_open(tmp_path):
    conn, _path = _client(tmp_path)
    client = TestClient(create_app(_state(conn)))
    body = client.post(f"/api/manual_close/{OCC}/request").json()
    assert body["available"] is True
    assert body["resolved"] is False
    assert "is not a currently open position" in body["note"]


def test_manual_close_request_records_a_real_pending_request(tmp_path):
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    client = TestClient(create_app(_state(conn)))
    body = client.post(f"/api/manual_close/{OCC}/request").json()
    assert body["available"] is True
    assert body["resolved"] is True
    assert body["occ_symbol"] == OCC
    rows = pending_by_symbol(conn, strict=True)
    assert OCC in rows
    assert rows[OCC].source == "dashboard"


def test_manual_close_request_is_idempotent_on_a_second_click(tmp_path):
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    client = TestClient(create_app(_state(conn)))
    first = client.post(f"/api/manual_close/{OCC}/request").json()
    assert first["resolved"] is True
    second = client.post(f"/api/manual_close/{OCC}/request").json()
    assert second["resolved"] is False
    assert "already pending" in second["note"]
    assert len(pending_by_symbol(conn, strict=True)) == 1
