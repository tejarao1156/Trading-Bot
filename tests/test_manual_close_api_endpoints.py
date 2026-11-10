"""OPERATOR-MANUAL-CLOSE: the READ-ONLY fields ``/api/positions`` and ``/api/trades`` serve.

The dashboard stays read-only (CLAUDE.md section 7); these fields ride the existing GET
endpoints, never a new one. ``tests/test_no_control_exists_anywhere_on_the_page.py`` (run
unmodified) is the proof the page's HTML/JS did not gain a control; these tests are the proof
the SERVER side of the new fields actually works.
"""
from __future__ import annotations

import datetime as dt

from fastapi.testclient import TestClient

from tbot.market_calendar import ET
from tbot.storage.db import connect, migrate
from tbot.storage.manual_close import insert_request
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
