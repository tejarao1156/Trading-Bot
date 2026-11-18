"""TRADE-LEARNING-LOOP Phase 4 wiring fix (9 Nov 2026): `long_term`'s own candidate
handler actually receives real context from the live app and runs -- it is no longer a
documented no-op.

Before this build, `tbot.learning.parameter_candidates._long_term_candidate_handler` was
fully built and fully tested (``tests/test_parameter_candidates_long_term.py``), but
``Application._run_parameter_candidates`` never built `context["long_term_context"]` --
every test of the handler had to build one by hand, and the real app never passed anything,
so the handler was a documented no-op on every real cycle (its own early-return comment:
"Until `context['long_term_context']` is wired, this handler is a documented no-op").

This file proves the WIRING, not the handler's own behaviour (already proven elsewhere): a
real, built `Application` (via `tbot.app.build`, the same scaffold
``tests/test_parameter_candidates.py``'s own app-level hook test already uses) now builds a
real `LongTermCandidateContext` from its own real engine/dashboard state, and a real
`status='proposed'` row for one of `long_term`'s own tunable keys produces a real
`strategy_parameter_candidate` row when run through the real `_run_parameter_candidates`
hook -- end to end, through the exact call path the main cycle uses.
"""
from __future__ import annotations

import datetime as dt
import types

from tbot.app import build
from tbot.data.chain import ChainSnapshot
from tbot.learning.parameter_candidates import LongTermCandidateContext
from tbot.market_calendar import ET
from tests.test_long_term_bought_whatever_direction_the_opening_drive_read import tape
from tests.test_risk_rules import quote as _quote

NOW = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)
OPEN_RESULT = types.SimpleNamespace(market_open=True, cooled_off={})
CLOSED_RESULT = types.SimpleNamespace(market_open=False, cooled_off={})


def _near_far_quotes():
    """28 DTE (the real, shipped `long_term_target_dte` default) and 66 DTE -- the exact
    fixture `tests/test_parameter_candidates_long_term.py` already uses, so a proposed value
    of 66.0 picks a DIFFERENT contract from the real cycle's own 28.0 default."""
    near = _quote(occ_symbol="TSLA261130C00400000", expiry=dt.date(2026, 11, 30), right="C",
                 delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    far = _quote(occ_symbol="TSLA270107C00400000", expiry=dt.date(2027, 1, 7), right="C",
                delta=0.35, ask=9.00, bid=8.90, open_interest=500)
    return near, far


def _up_tape():
    """`long_term`'s own direction source (SEGREGATION Group B, 11 Nov 2026): a one-minute tape
    whose newest closed bar at ``NOW`` is +0.25% from the official open, so its own read says
    "up". Replaces the opening drive's reading these tests used to plant on the dashboard."""
    return tape(NOW.date(), NOW, 401.0)


def _snapshot(*quotes) -> ChainSnapshot:
    return ChainSnapshot(source="cboe", snapshot_ts=NOW, ingest_ts=NOW, spot=400.0,
                         quotes=list(quotes))


def _insert_proposed_row(conn, *, strategy: str, key: str, proposed_value: float,
                         current_value: float, now: dt.datetime) -> None:
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, reason, proposed_at, "
        "recorded_at) VALUES (?, ?, ?, ?, ?, ?, 'proposed', NULL, ?, ?)",
        (strategy, key, current_value, proposed_value, proposed_value, 25,
         now.isoformat(), dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def test_long_term_enabled_by_default_on_a_paper_build(tmp_path):
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.config.get("long_term_enabled") is True
    finally:
        app.close()


def test_build_long_term_candidate_context_returns_none_with_no_snapshot(tmp_path):
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        app.bar_stage = _up_tape()
        assert app.engine.last_snapshot is None
        ctx = app._build_long_term_candidate_context(NOW, OPEN_RESULT)
        assert ctx is None
    finally:
        app.close()


def test_build_long_term_candidate_context_builds_a_real_context(tmp_path):
    """The context the handler needs is actually populated from real engine/dashboard
    state -- the direction, the snapshot, and the REAL cycle's own entry pick (computed a
    second, read-only time, with the real config, never a fetch)."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        snap = _snapshot(near, far)
        app.engine.last_snapshot = snap
        app.bar_stage = _up_tape()

        ctx = app._build_long_term_candidate_context(NOW, OPEN_RESULT)

        assert isinstance(ctx, LongTermCandidateContext)
        assert ctx.direction == "up"
        assert ctx.snapshot is snap
        assert ctx.real_entry_occ_symbol == near.occ_symbol, (
            "the real, shipped 28-DTE default must pick the near contract")
        # No long_term lot held this cycle -- exit-side fields stay None, never guessed.
        assert ctx.occ_symbol is None
        assert ctx.entry_price is None
        # LONG-TERM-SAME-DAY (review fix 2): the flatten window is the live engine's own at this
        # cycle's clock, served with NO lot held (the hypothetical entry lots resolve against it).
        assert ctx.close_before_end_min == app.engine.flatten_window_min(NOW) == 20.0
    finally:
        app.close()


def test_run_parameter_candidates_now_actually_runs_the_long_term_handler(tmp_path):
    """The load-bearing end-to-end proof: a real `status='proposed'` row for
    `long_term_target_dte`, run through the REAL `_run_parameter_candidates` hook, produces
    a REAL `strategy_parameter_candidate` row -- the handler is no longer a no-op on the
    real app."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        snap = _snapshot(near, far)
        app.engine.last_snapshot = snap
        app.bar_stage = _up_tape()

        _insert_proposed_row(
            app.conn, strategy="long_term", key="long_term_target_dte",
            proposed_value=66.0, current_value=28.0, now=NOW)

        app._run_parameter_candidates(NOW, OPEN_RESULT)

        rows = app.conn.execute(
            "SELECT occ_symbol, direction, status FROM strategy_parameter_candidate "
            "WHERE strategy='long_term' AND key='long_term_target_dte'").fetchall()
        assert len(rows) == 1, (
            "long_term's own candidate handler did not fire with real app-built context")
        occ_symbol, direction, status = rows[0]
        assert occ_symbol == far.occ_symbol, (
            "the proposed 66-DTE value should have picked the far contract, not the real "
            "cycle's own near one")
        assert direction == "up"
        assert status == "open"
    finally:
        app.close()


def test_run_parameter_candidates_is_unaffected_when_long_term_context_build_itself_fails(
        tmp_path, monkeypatch):
    """A failure building the context must cost only long_term's own candidate test this
    cycle, never the whole parameter-candidates pass (CLAUDE.md section 6: a cycle never
    raises, and one strategy's bug must not stop another's)."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        app.engine.last_snapshot = _snapshot(near, far)
        app.bar_stage = _up_tape()

        def _broken(self, now, result):
            raise RuntimeError("boom")

        monkeypatch.setattr(type(app), "_build_long_term_candidate_context", _broken)

        app._run_parameter_candidates(NOW, OPEN_RESULT)     # must not raise
    finally:
        app.close()


def test_build_long_term_candidate_context_returns_none_when_the_market_is_closed(tmp_path):
    """INTEGRATION-AUDIT-9NOV (found 9 Nov 2026): `engine.last_snapshot` is deliberately the
    LAST snapshot on a cycle with no fresh fetch -- correct for the dashboard, wrong for
    testing a hypothetical entry pick against a chain that is not this cycle's own. A real,
    valid snapshot and direction must still yield no context when `result.market_open` is
    False, never silently re-test a stale chain."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        app.engine.last_snapshot = _snapshot(near, far)
        app.bar_stage = _up_tape()

        ctx = app._build_long_term_candidate_context(NOW, CLOSED_RESULT)
        assert ctx is None
    finally:
        app.close()


def test_build_long_term_candidate_context_returns_none_with_no_result_at_all(tmp_path):
    """Fails closed, not open: a missing `result` (never a real production shape) must read
    the same as "the market is not open", never default to building a context anyway."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        app.engine.last_snapshot = _snapshot(near, far)
        app.bar_stage = _up_tape()

        ctx = app._build_long_term_candidate_context(NOW, None)
        assert ctx is None
    finally:
        app.close()


def test_run_parameter_candidates_builds_no_context_when_the_market_is_closed(tmp_path):
    """End to end through the real hook: a closed-market cycle must produce no
    `strategy_parameter_candidate` row at all, even with a proposed row waiting and a real
    snapshot on hand."""
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        near, far = _near_far_quotes()
        app.engine.last_snapshot = _snapshot(near, far)
        app.bar_stage = _up_tape()
        _insert_proposed_row(
            app.conn, strategy="long_term", key="long_term_target_dte",
            proposed_value=66.0, current_value=28.0, now=NOW)

        app._run_parameter_candidates(NOW, CLOSED_RESULT)

        rows = app.conn.execute(
            "SELECT 1 FROM strategy_parameter_candidate "
            "WHERE strategy='long_term' AND key='long_term_target_dte'").fetchall()
        assert rows == []
    finally:
        app.close()
