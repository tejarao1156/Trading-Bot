"""A model-sourced ``long_term`` proposal must never auto-apply, exactly like a measured
one -- the exclusion lives in ``tbot.shadow_learning.learning.shadow_auto_promotion`` and does not know or
care where a proposal's value came from (CLAUDE.md section 5, MODEL-SOURCED-NUDGE, 9 Nov
2026).

This mirrors ``tests/test_shadow_auto_promotion_cannot_reach_long_term.py``'s own runtime
check (``test_the_runtime_assertion_trips_if_long_term_is_ever_asked_for``), but end to end
through the REAL write path this build adds: a proposal is written through
``tbot.learning.model_proposed_nudges.record_model_nudge`` (never a hand-built row), then
``shadow_auto_promotion.evaluate_candidates`` is run against the real database and proven to
never touch it.
"""
import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.learning import model_proposed_nudges as mpn
from tbot.market_calendar import ET
from tbot.shadow_learning.learning import shadow_auto_promotion as sap
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import record_shadow_candidate, resolve_prediction

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _independent_long_term_batch(conn, n):
    for i in range(n):
        at = BASE + dt.timedelta(hours=2 * i)
        due = at + dt.timedelta(hours=1)
        occ = f"TSLA261120C004{i:02d}000"
        record_shadow_candidate(
            conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
            occ_symbol=occ, root="TSLA", right="C", strike=400.0,
            expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
            ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
            iv=0.5, spot=400.0, spot_source="t", signal="long_term", confidence=0.55,
            hold_hours=1.0, risk_allowed=True, refusing_rule=None, quantity=1,
            resolve_after=due)
        # long_term's rows live in their own table since SEGREGATION Group E (11 Nov 2026).
        row = conn.execute(
            "SELECT id FROM long_term_prediction WHERE cycle_at = ? AND occ_symbol = ?",
            (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
        resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                          exit_source="book", pnl_dollars=10.0, pnl_pct=0.25,
                          resolution="WIN", table="long_term_prediction")
        record_entry_order(conn, occ=occ, at=at)    # LEARN-3: a filled entry order makes it a trade


def _write_resolved_candidates(conn, *, key, proposed_value, n):
    """`n` resolved `strategy_parameter_candidate` rows for `long_term`/`key`/
    `proposed_value`, all WIN -- so that if the exclusion EVER failed, there would be
    real, "genuinely positive" evidence sitting right there for it to (wrongly) act on.
    This is deliberate: the test must prove the exclusion holds even when nothing else
    would have stopped an apply."""
    for i in range(n):
        start = BASE + dt.timedelta(hours=2 * i)
        conn.execute(
            "INSERT INTO strategy_parameter_candidate (strategy, key, proposed_value, "
            "cycle_at, market_date, occ_symbol, direction, entry_price, quantity, "
            "status, resolution, pnl_dollars, resolved_at, recorded_at) VALUES "
            "('long_term', ?, ?, ?, ?, 'TSLA261120C00400000', 'up', 2.00, 1, "
            "'resolved', 'WIN', 50.0, ?, ?)",
            (key, proposed_value, start.isoformat(), start.date().isoformat(),
             (start + dt.timedelta(minutes=30)).isoformat(),
             dt.datetime.now(dt.UTC).isoformat()))
    conn.commit()


def test_a_model_sourced_long_term_proposal_is_written_with_source_model(ledger):
    _independent_long_term_batch(ledger, mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS["long_term_target_dte"]
    proposed = lo + (hi - lo) * 0.6
    proposal = mpn.NudgeProposal(
        strategy="long_term", key="long_term_target_dte", proposed_value=proposed,
        reasoning="model reasoning")
    outcome = mpn.record_model_nudge(
        ledger, proposal, current_value=lo, now=BASE + dt.timedelta(days=50))
    from tbot.learning.parameter_tuner import Proposal
    assert isinstance(outcome, Proposal)
    row = ledger.execute(
        "SELECT status, source FROM strategy_parameter_proposal "
        "WHERE strategy='long_term' AND key='long_term_target_dte'").fetchone()
    assert tuple(row) == ("proposed", "model")


def test_the_model_sourced_long_term_proposal_never_auto_applies_even_with_perfect_evidence(
        ledger):
    """The load-bearing end-to-end proof: a model-sourced `long_term` proposal, backed by
    real, resolved, all-WIN candidate evidence well above the 5-trade floor -- exactly the
    shape that WOULD auto-apply for `opening_drive`/`macd_rsi`/`strategy_space` -- is run
    through the real `evaluate_candidates` and never applied. `apply_row` raises if it is
    ever called, so a silent "it just didn't reach the write" cannot be mistaken for this
    proof passing."""
    _independent_long_term_batch(ledger, mpn.MIN_TRADES_TO_PROPOSE)
    key = "long_term_target_dte"
    lo, hi = BOUNDS[key]
    current = lo
    proposed = lo + (hi - lo) * 0.6
    proposal = mpn.NudgeProposal(
        strategy="long_term", key=key, proposed_value=proposed, reasoning="model reasoning")
    outcome = mpn.record_model_nudge(
        ledger, proposal, current_value=current, now=BASE + dt.timedelta(days=50))
    from tbot.learning.parameter_tuner import Proposal
    assert isinstance(outcome, Proposal)

    _write_resolved_candidates(
        ledger, key=key, proposed_value=proposed, n=sap.MIN_INDEPENDENT_TRADES + 5)

    def _must_not_be_called(*_a, **_k):
        raise AssertionError("apply_row must never be called for a long_term proposal, "
                             "model-sourced or not")

    outcomes = sap.evaluate_candidates(
        ledger, {key: current}, now=BASE + dt.timedelta(days=51),
        apply_row=_must_not_be_called)

    applied = [o for o in outcomes if type(o).__name__ == "Applied"]
    assert not applied, "a long_term proposal must never auto-apply, model-sourced or not"
    assert not any(o.strategy == "long_term" for o in outcomes if hasattr(o, "strategy")), (
        "long_term must never even be CONSIDERED by evaluate_candidates")

    # And the settings row itself was never touched -- no "Applied" outcome, and no row in
    # the audit trail for this key either.
    audit_row = ledger.execute(
        "SELECT 1 FROM strategy_parameter_auto_promotion WHERE strategy='long_term'"
    ).fetchone()
    assert audit_row is None


def test_shadow_strategies_never_includes_long_term_whatever_its_source():
    """`SHADOW_STRATEGIES` is computed once, by strategy name alone -- it has no concept
    of `source` at all, which IS the structural guarantee: nothing about where a proposal
    came from could ever widen this set."""
    assert "long_term" not in sap.SHADOW_STRATEGIES
