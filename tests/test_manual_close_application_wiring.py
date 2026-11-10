"""The ``Application``-level wiring for OPERATOR-MANUAL-CLOSE: the per-cycle pickup, the
resolution of a pending request once its lot leaves the book, and the post-exit price trace.

``Engine`` holds no DB connection; ``Application`` reads ``manual_close_request`` once a cycle
and hands the running bot's own exit stage a plain set of OCC symbols. These tests drive the
real ``Application.build()`` composition (the same fixture ``tests/test_capital_events_replay.py``
uses for ``_apply_capital_events``), with the network stubbed out, so they exercise the actual
call path rather than a hand-rolled substitute.
"""
from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

import tbot.app as app_mod
from tbot.market_calendar import ET
from tbot.storage.manual_close import insert_request, load_requests
from tbot.storage.post_exit_trace import trace_for
from tbot.storage.trades import rebuild_portfolio
from tests._capital_cli_support import add_open_position

OCC = "TSLA261009C00380000"
AT = dt.datetime(2026, 10, 5, 10, 0, tzinfo=ET)


def _quiet_app(tmp_path, **env):
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **env})
    app.engine.fetch_chain = lambda now: None
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {}
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    return app


def _with_open_position(app) -> None:
    path = Path(app.config["sqlite_path"])
    add_open_position(path, occ=OCC)
    app.engine.portfolio = rebuild_portfolio(app.conn, float(app.config["capital"]))
    assert OCC in {p.occ_symbol for p in app.engine.portfolio.open_positions}


# ------------------------------------------------------------------ the per-cycle pickup
def test_a_pending_request_reaches_the_engine_before_the_tick(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        _with_open_position(app)
        insert_request(app.conn, occ_symbol=OCC, requested_at=AT, reason="operator asked")
        assert app.engine.manual_close_requested == frozenset()
        app._apply_manual_close_requests(AT)
        assert app.engine.manual_close_requested == frozenset({OCC})
    finally:
        app.close()


def test_the_switch_off_leaves_the_engine_set_untouched(tmp_path):
    """Off means off: with no pending read at all, a previous cycle's set (while the switch
    was on) is left exactly as it was -- the loosening direction, never a silent clearing."""
    app = _quiet_app(tmp_path, TBOT_MANUAL_CLOSE_ENABLED="false")
    try:
        _with_open_position(app)
        insert_request(app.conn, occ_symbol=OCC, requested_at=AT)
        app.engine.manual_close_requested = frozenset({"PRIOR_SYMBOL"})
        app._apply_manual_close_requests(AT)
        assert app.engine.manual_close_requested == frozenset({"PRIOR_SYMBOL"})
    finally:
        app.close()


def test_a_read_only_process_never_picks_up_a_request(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        _with_open_position(app)
        insert_request(app.conn, occ_symbol=OCC, requested_at=AT)
        app.read_only = True
        app._apply_manual_close_requests(AT)
        assert app.engine.manual_close_requested == frozenset()
    finally:
        app.close()


# ----------------------------------------------------------- resolving a closed request
def test_a_resolved_request_is_marked_applied_with_the_real_fill_price(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        _with_open_position(app)
        request = insert_request(app.conn, occ_symbol=OCC, requested_at=AT)
        app.conn.execute(
            "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
            "idempotency_key, venue) SELECT 'close-order', contract_id, -1, 2.15, 0.04, ?, "
            "'close-order:0', 'webull' FROM option_contract WHERE occ_symbol=?",
            (AT.astimezone(dt.UTC).isoformat(), OCC))
        app._resolve_manual_close_requests(AT, {OCC})
        stored = load_requests(app.conn)[0]
        assert stored.id == request.id
        assert stored.status == "applied"
        assert stored.applied_price == pytest.approx(2.15)
        assert stored.fill_id is not None
    finally:
        app.close()


def test_a_symbol_with_no_pending_request_is_a_no_op(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        _with_open_position(app)
        app._resolve_manual_close_requests(AT, {OCC})      # nothing pending for OCC
        assert load_requests(app.conn) == []
    finally:
        app.close()


def test_no_matching_fill_leaves_the_price_unknown_and_the_request_resolves_anyway(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        _with_open_position(app)
        request = insert_request(app.conn, occ_symbol=OCC, requested_at=AT)
        app._resolve_manual_close_requests(AT, {OCC})
        stored = load_requests(app.conn)[0]
        assert stored.id == request.id
        assert stored.status == "applied"
        assert stored.applied_price is None
        assert stored.fill_id is None
    finally:
        app.close()


# ------------------------------------------------------------------- post-exit price trace
def test_a_closed_position_is_sampled_and_the_window_eventually_stops(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        app.engine.last_exit_look[OCC] = (
            "target", "the profit target was reached")
        app._record_post_exit_trace(AT, {OCC})
        assert OCC in app._post_exit_tracked
        rows = trace_for(app.conn, occ_symbol=OCC, closed_at=AT)
        assert len(rows) == 1
        assert rows[0].exit_reason == "target"
        assert rows[0].minutes_since_exit == 0.0

        later = AT + dt.timedelta(minutes=30)
        app._record_post_exit_trace(later, set())
        rows = trace_for(app.conn, occ_symbol=OCC, closed_at=AT)
        assert len(rows) == 2
        assert rows[1].minutes_since_exit == 30.0

        past_window = AT + dt.timedelta(hours=3)
        app._record_post_exit_trace(past_window, set())
        assert OCC not in app._post_exit_tracked, (
            "tracking should have stopped once the bounded window passed")
        rows = trace_for(app.conn, occ_symbol=OCC, closed_at=AT)
        assert len(rows) == 2, "no sample should be written past the window's cutoff"
    finally:
        app.close()


def test_a_sample_with_no_snapshot_quote_is_recorded_with_nulls(tmp_path):
    app = _quiet_app(tmp_path)
    try:
        app.engine.last_snapshot = None
        app._record_post_exit_trace(AT, {OCC})
        rows = trace_for(app.conn, occ_symbol=OCC, closed_at=AT)
        assert len(rows) == 1
        assert rows[0].bid is None and rows[0].ask is None and rows[0].mark is None
    finally:
        app.close()
