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
from tbot.risk.portfolio import Portfolio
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


# ---------------------------------------------------------------------------------------------
# N16 slice 1 (20 Nov 2026): what the page is told about a Sell, state only. The fields are text
# and numbers; no control and no route is added. The writer of ``manual_close_attempts`` is the
# application (it copies ``Engine.manual_close_attempts`` as plain dicts after each pass and each
# cycle); this module reads them and never imports the engine.
# ---------------------------------------------------------------------------------------------
def _attempt(occ, phase, at, *, lane=True, limit=9.0, words="offered at $9.00, not filled"):
    """The dict shape the application publishes for one attempt: ``dataclasses.asdict`` of the
    engine's ``ManualAttempt`` with ``at`` converted to ISO text by the publisher."""
    return {"request_symbol": occ, "phase": phase, "at": at.isoformat(), "lane": lane,
            "limit": limit, "words": words}


def _sell_fill(conn, filled_at: dt.datetime, price: float = 8.95, occ: str = OCC) -> str:
    """One SELL fill of ``occ`` in the ledger at ``filled_at``; returns its ``fill_id`` as the
    request table stores it (text)."""
    from tbot.storage.trades import _contract_id

    at = filled_at.astimezone(dt.UTC).isoformat()
    cid = _contract_id(conn, occ, "TSLA", at)
    cur = conn.execute(
        """INSERT INTO fill (order_id, contract_id, qty, price, fees, spread_at_fill,
                             filled_at, idempotency_key, venue, spread_estimated)
           VALUES ('sell-order', ?, -1, ?, 0.05, 0.04, ?, ?, 'webull', 0)""",
        (cid, price, at, f"exit|{occ}|{at}"))
    return str(cur.lastrowid)


def _with_request(tmp_path, *, requested_at=NOW, applied=None, fill_at=None):
    """A ledger with one open position and a pending request for it (optionally applied).

    ``applied`` is ``(applied_at, price)``: the resolving CYCLE's clock and the price found.
    ``fill_at`` (aware) adds a real SELL fill at that time and links it as the request's
    ``fill_id``; without it the request resolves with no fill linked, as when none was found."""
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    row = insert_request(conn, occ_symbol=OCC, requested_at=requested_at, source="dashboard")
    if applied is not None:
        from tbot.storage.manual_close import mark_applied

        fill_id = _sell_fill(conn, fill_at, applied[1]) if fill_at is not None else None
        assert mark_applied(conn, request_id=row.id, applied_at=applied[0],
                            applied_price=applied[1], fill_id=fill_id)
    return conn, row


def test_a_pending_request_with_no_attempt_showed_no_state(tmp_path):
    conn, row = _with_request(tmp_path)
    state = _state(conn)
    body = TestClient(create_app(state)).get("/api/positions").json()
    assert body[0]["manual_close_state"] == "requested"
    assert body[0]["manual_close_at"] == row.requested_at
    assert isinstance(body[0]["manual_close_detail"], str) and body[0]["manual_close_detail"]
    assert body[0]["manual_close_pending"] is True               # the older reader's field stays


def test_the_sell_state_had_no_writer(tmp_path):
    """The application writes ``DashboardState.manual_close_attempts`` (plain dicts); a ``sent``
    and a ``failed`` attempt must reach the row with the attempt's own words and nothing else."""
    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    later = NOW + dt.timedelta(seconds=7)
    state.manual_close_attempts = {OCC: _attempt(OCC, "sent", later, words="offered at $9.00 "
                                                 "at 10:00:07, not filled; offering again")}
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert row["manual_close_state"] == "sent"
    assert row["manual_close_detail"] == "offered at $9.00 at 10:00:07, not filled; offering again"

    state.manual_close_attempts = {OCC: _attempt(OCC, "failed", later, limit=None,
                                                 words="no fresh read; the cycle sells it")}
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert row["manual_close_state"] == "failed"
    assert row["manual_close_detail"] == "no fresh read; the cycle sells it"
    assert row["manual_close_at"]                                 # still the request's own time


def test_a_position_with_no_request_showed_a_sell_state(tmp_path):
    """An attempt left in memory for a lot nobody asked to sell (a request that was cancelled, or
    a lot opened again on the same contract) is not a sell state: with no pending request the
    row says nothing."""
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    state = _state(conn)
    state.manual_close_attempts = {OCC: _attempt(OCC, "sent", NOW)}
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert row["manual_close_state"] is None
    assert row["manual_close_at"] is None and row["manual_close_detail"] is None
    assert row["manual_close_pending"] is False


def test_an_attempt_from_an_earlier_request_was_shown_for_a_new_one(tmp_path):
    """The attempt is older than the pending request, so it belongs to an earlier request for the
    same contract: the new request reads ``requested``, never ``sent``."""
    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    state.manual_close_attempts = {OCC: _attempt(OCC, "sent", NOW - dt.timedelta(minutes=30))}
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert row["manual_close_state"] == "requested"


def test_an_unreadable_attempt_was_shown_as_sent(tmp_path):
    """Unknown is not zero: a published attempt with no phase, a phase the page does not know, or
    a time that cannot be read says nothing about the sale, so the row stays ``requested``."""
    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    later = NOW + dt.timedelta(seconds=5)
    for bad in ({"phase": None, "at": later.isoformat(), "words": "x"},
                {"phase": "filled", "at": later.isoformat(), "words": "x"},
                {"phase": "sent", "at": "yesterday", "words": "x"},
                {"phase": "sent", "at": "2026-10-05T10:00:05", "words": "x"},     # naive
                {"phase": "sent", "words": "x"},
                "not a dict", None):
        state.manual_close_attempts = {OCC: bad}
        row = TestClient(create_app(state)).get("/api/positions").json()[0]
        assert row["manual_close_state"] == "requested", bad


def test_a_long_attempt_text_reached_the_page_unbounded(tmp_path):
    conn, _row = _with_request(tmp_path)
    state = _state(conn)
    state.manual_close_attempts = {OCC: _attempt(OCC, "failed", NOW + dt.timedelta(seconds=5),
                                                 words="x" * 900)}
    row = TestClient(create_app(state)).get("/api/positions").json()[0]
    assert len(row["manual_close_detail"]) <= 200


def test_the_sell_state_vanished_with_the_position(tmp_path):
    """The lot is gone from ``/api/positions`` once it is sold, so "filled" can only come from
    ``/api/account``'s ``manual_close_recent``."""
    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, row = _with_request(
        tmp_path, requested_at=requested,
        applied=(requested + dt.timedelta(seconds=11), 8.95),     # the cycle that resolved it
        fill_at=requested + dt.timedelta(seconds=9))              # the sale itself
    state = DashboardState(                      # the position is gone: an empty book
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
               "max_chain_staleness_s": 1200},
        portfolio=Portfolio(starting_cash=1000.0), conn=conn)
    client = TestClient(create_app(state))
    assert client.get("/api/positions").json() == []
    recent = client.get("/api/account").json()["manual_close_recent"]
    assert len(recent) == 1
    one = recent[0]
    assert one["symbol"] == OCC and one["state"] == "filled"
    assert one["requested_at"] == row.requested_at
    assert one["applied_price"] == 8.95
    assert one["seconds_to_fill"] == 9.0                  # fill time less request time, not 11
    assert one["applied_at"] == (requested + dt.timedelta(seconds=11)).isoformat()


def test_manual_close_recent_listed_old_or_too_many_requests(tmp_path):
    now = dt.datetime.now(dt.UTC)
    conn, _path = _client(tmp_path)
    for i in range(7):                               # seven requests in the last day, oldest first
        insert_request(conn, occ_symbol=f"TSLA2610{10 + i}C00380000",
                       requested_at=now - dt.timedelta(hours=3) + dt.timedelta(minutes=10 * i),
                       source="dashboard")
    insert_request(conn, occ_symbol="TSLA261009P00300000",
                   requested_at=now - dt.timedelta(hours=49), source="cli")   # two days old, last id
    recent = TestClient(create_app(_state(conn))).get("/api/account").json()["manual_close_recent"]
    assert len(recent) == 5
    assert [r["state"] for r in recent] == ["requested"] * 5
    assert all(r["symbol"] != "TSLA261009P00300000" for r in recent)
    # newest first: the last five written of the seven
    assert [r["symbol"] for r in recent] == [f"TSLA2610{10 + i}C00380000" for i in (6, 5, 4, 3, 2)]


def test_manual_close_recent_read_an_unreadable_ledger_as_no_requests():
    """Unknown is not zero: no ledger attached is ``None`` ("could not be read"), and a ledger
    with no recent request is ``[]`` ("read, none")."""
    unread = TestClient(create_app(DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0}, portfolio=Portfolio(starting_cash=1000.0),
        conn=None)))
    assert unread.get("/api/account").json()["manual_close_recent"] is None


def test_manual_close_recent_read_a_table_with_no_request_as_unreadable(tmp_path):
    conn, _path = _client(tmp_path)
    body = TestClient(create_app(_state(conn))).get("/api/account").json()
    assert body["manual_close_recent"] == []


def test_the_sell_reply_did_not_say_whether_the_fast_lane_was_on(tmp_path):
    """Until the application publishes the flag the reply says ``null`` (unknown); a published
    ``True`` or ``False`` is served as it is. The page then says plain "Sell requested." for the
    unknown and words the other two from the flag. (S7, 20 Nov review: the default was ``False``,
    which the page reads as the claim "queued for the next cycle" about a lane nobody measured.)"""
    conn, path = _client(tmp_path)
    conn.close()
    add_open_position(path, occ=OCC)
    conn = connect(path)
    state = _state(conn)
    assert DashboardState().manual_close_fast_lane is None            # the default is unknown
    reply = TestClient(create_app(state)).post(f"/api/manual_close/{OCC}/request").json()
    assert reply["resolved"] is True and reply["fast_lane"] is None
    # published true by the application at boot (the switch is on AND the poll is wired)
    state.manual_close_fast_lane = True
    refused = TestClient(create_app(state)).post(f"/api/manual_close/{OCC}/request").json()
    assert refused["resolved"] is False and refused["fast_lane"] is True   # a second click
    state.manual_close_fast_lane = False
    again = TestClient(create_app(state)).post(f"/api/manual_close/{OCC}/request").json()
    assert again["fast_lane"] is False
    # a value that is not a boolean is not a claim
    for junk in (1, "yes", 0, "", [], object()):
        state.manual_close_fast_lane = junk
        got = TestClient(create_app(state)).post(f"/api/manual_close/{OCC}/request").json()
        assert got["fast_lane"] is None, junk


def test_the_sell_state_added_a_route_or_a_control():
    """No new route: the Sell state is fields on two existing GET routes and a key in one reply."""
    app = create_app(DashboardState(conn=None))
    sell = sorted((r.path, tuple(sorted(r.methods))) for r in app.routes
                  if "manual_close" in getattr(r, "path", ""))
    assert sell == [("/api/manual_close/{occ_symbol}/request", ("POST",))]


# ----------------------------------------------------- S1: seconds_to_fill is the FILL's time
def _recent(conn):
    return TestClient(create_app(_state(conn))).get("/api/account").json()["manual_close_recent"]


def test_a_sale_the_cycle_stamped_before_the_click_read_as_zero_seconds(tmp_path):
    """The mistake (found by the 20 Nov review): ``seconds_to_fill`` was the resolving cycle's
    clock less the request time, clamped at zero. The loop stamps ``applied_at`` with the START of
    the cycle that resolved the request, which can be before the click when the click landed
    mid-cycle, so the figure read 0.0 for a sale that took 25 s. No fill is linked here: the
    interval is unknown and is served as null, never as 0.0 and never as a clamped number."""
    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, _row = _with_request(
        tmp_path, requested_at=requested,
        applied=(requested - dt.timedelta(seconds=3), 8.95))          # resolved "before" it was asked
    one = _recent(conn)[0]
    assert one["state"] == "filled" and one["applied_price"] == 8.95
    assert one["seconds_to_fill"] is None, one
    assert one["filled_at"] is None


def test_the_seconds_to_fill_were_the_cycle_clock_and_not_the_fill_time(tmp_path):
    """With a fill linked the figure is the fill's own time less the request time, whatever the
    cycle clock says: here the cycle started 20 s before the click (applied_at is before it) and
    the sale went out 25 s after it."""
    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, _row = _with_request(
        tmp_path, requested_at=requested,
        applied=(requested - dt.timedelta(seconds=20), 8.95),
        fill_at=requested + dt.timedelta(seconds=25))
    one = _recent(conn)[0]
    assert one["seconds_to_fill"] == 25.0, one
    assert one["filled_at"] == (requested + dt.timedelta(seconds=25)).isoformat()
    assert one["applied_at"] == (requested - dt.timedelta(seconds=20)).isoformat()   # the cycle's


def test_a_late_cycle_clock_stood_in_for_the_fill_time(tmp_path):
    """The other direction: the cycle that resolved the request ended 60 s after the click but the
    sale itself was 4 s after it. The figure is 4.0, not 60.0."""
    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, _row = _with_request(
        tmp_path, requested_at=requested,
        applied=(requested + dt.timedelta(seconds=60), 8.95),
        fill_at=requested + dt.timedelta(seconds=4))
    assert _recent(conn)[0]["seconds_to_fill"] == 4.0


def test_a_fill_before_the_click_was_served_as_a_latency(tmp_path):
    """A linked fill that is OLDER than the request cannot be this request's sale (a stale link or
    a clock fault): the interval is negative, so it is unknown and served as null, never clamped
    to zero."""
    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, _row = _with_request(
        tmp_path, requested_at=requested,
        applied=(requested + dt.timedelta(seconds=5), 8.95),
        fill_at=requested - dt.timedelta(seconds=7))
    one = _recent(conn)[0]
    assert one["seconds_to_fill"] is None, one


def test_a_fill_id_that_points_at_no_fill_was_served_as_a_latency(tmp_path):
    """The request names a fill that is not in the ledger (or one that is not a number): unknown,
    null. The price the loop found is still served as it is."""
    from tbot.storage.manual_close import mark_applied

    now = dt.datetime.now(dt.UTC)
    requested = now - dt.timedelta(minutes=3)
    conn, row = _with_request(tmp_path, requested_at=requested)
    assert mark_applied(conn, request_id=row.id, applied_at=requested + dt.timedelta(seconds=9),
                        applied_price=8.95, fill_id="not-a-fill")
    one = _recent(conn)[0]
    assert one["seconds_to_fill"] is None and one["applied_price"] == 8.95


# ------------------------------------------------ S6: the Sell hint never takes the account down
def test_a_failed_sell_read_took_the_account_panel_down(tmp_path, monkeypatch):
    """An unforeseen failure in the new ``manual_close_recent`` read must not raise out of
    ``/api/account`` (cash, equity and the friction bar share that route), and must not read as
    ``[]`` ("no sales"): it is an explicit unknown, ``null``, and the rest of the panel is served."""
    from tbot.web import api as api_mod

    conn, _path = _client(tmp_path)

    def boom(state, now):
        raise RuntimeError("an unforeseen value in a hand-written row")

    monkeypatch.setattr(api_mod, "_manual_close_recent", boom)
    resp = TestClient(create_app(_state(conn))).get("/api/account")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True and "cash" in body and "equity" in body
    assert body["manual_close_recent"] is None


def test_an_unknown_fast_lane_was_worded_as_off():
    """The waiting sentence of a request no attempt has answered: with the flag unknown it makes no
    claim about the lane (S7); ``True`` and ``False`` word themselves; a closed market says so
    whatever the flag is."""
    from tbot.web.api import _manual_close_requested_detail as detail

    in_session = dt.datetime(2026, 10, 20, 11, 0, tzinfo=ET)
    unknown = detail(DashboardState(), in_session)
    on = detail(DashboardState(manual_close_fast_lane=True), in_session)
    off = detail(DashboardState(manual_close_fast_lane=False), in_session)
    assert "fast lane is off" not in unknown and "within seconds" not in unknown
    assert "within seconds" in on and "fast lane is off" in off
    assert len({unknown, on, off}) == 3
    closed = dt.datetime(2026, 10, 20, 17, 0, tzinfo=ET)
    for flag in (None, True, False):
        assert "market is closed" in detail(DashboardState(manual_close_fast_lane=flag), closed)
