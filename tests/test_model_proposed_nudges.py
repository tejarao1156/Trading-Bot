"""A model's own parameter-tuning nudge (MODEL-SOURCED-NUDGE, 9 Nov 2026): propose,
validate structurally, never apply directly.

Mirrors ``tests/test_parameter_tuner.py``'s own fixtures and helper functions closely --
``validate_model_nudge``/``record_model_nudge`` reuse the identical evidence-floor and
bounds machinery a measured nudge already uses, so the same test shape (an independent,
point-in-time-gated batch of resolved shadow trades) applies here too.
"""
import datetime as dt

import pytest
from _entry_order_support import record_entry_order

from tbot.learning import model_proposed_nudges as mpn
from tbot.learning import parameter_tuner as pt
from tbot.market_calendar import ET
from tbot.storage.config_table import BOUNDS
from tbot.storage.db import connect, migrate
from tbot.storage.shadow import (
    prediction_table_for,
    record_shadow_candidate,
    resolve_prediction,
)

BASE = dt.datetime(2026, 11, 2, 10, 0, tzinfo=ET)       # Monday 2 Nov 2026


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _predict(conn, *, at, occ, signal="opening_drive", hold_h=1.0,
            resolution="WIN", pnl=10.0):
    due = at + dt.timedelta(hours=hold_h)
    record_shadow_candidate(
        conn, cycle_at=at, market_date=at.astimezone(ET).date(), rank=1,
        occ_symbol=occ, root="TSLA", right="C", strike=400.0,
        expiry=dt.date(2026, 11, 20), dte=18, entry_price=1.20, bid=1.10,
        ask=1.30, mid=1.20, delta=0.3, gamma=0.01, theta=-0.5, vega=0.1,
        iv=0.5, spot=400.0, spot_source="t", signal=signal, confidence=0.55,
        hold_hours=hold_h, risk_allowed=True, refusing_rule=None, quantity=1,
        resolve_after=due)
    # long_term's rows live in their own table since SEGREGATION Group E (11 Nov 2026).
    table = prediction_table_for(signal)
    row = conn.execute(
        f"SELECT id FROM {table} WHERE cycle_at = ? AND occ_symbol = ?",
        (at.astimezone(dt.UTC).isoformat(), occ)).fetchone()
    resolve_prediction(conn, int(row["id"]), exit_at=due, exit_price=1.0,
                       exit_source="book", pnl_dollars=pnl, pnl_pct=0.25,
                       resolution=resolution, table=table)
    if signal == "long_term":
        record_entry_order(conn, occ=occ, at=at)    # LEARN-3: a filled entry order makes it a trade


def _independent_batch(conn, strategy, n, *, pnl=10.0, resolution="WIN"):
    """`n` independent (non-overlapping) trades for `strategy`, 2 hours apart -- mirrors
    `tests/test_parameter_tuner.py`'s own helper exactly."""
    day_offset = abs(hash(strategy)) % 1000
    base = BASE + dt.timedelta(days=day_offset)
    for i in range(n):
        at = base + dt.timedelta(hours=2 * i)
        _predict(conn, at=at, occ=f"TSLA2611{6 + i % 3:02d}C0{day_offset % 10}{i:02d}000",
                signal=strategy, pnl=pnl, resolution=resolution)


MACD_KEY = "macd_rsi_adx_flat"          # a macd_rsi key with no real measured-target
                                        # dependency issue for THIS module -- it never
                                        # calls a measured-target function at all.


# --------------------------------------------------------------------------- whitelist


def test_unknown_strategy_is_rejected_not_coerced(ledger):
    proposal = mpn.NudgeProposal(
        strategy="not_a_real_strategy", key="whatever", proposed_value=1.0,
        reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=1.0)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert "not_a_real_strategy" in outcome.reason


def test_unknown_key_for_a_known_strategy_is_rejected_not_coerced(ledger):
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key="max_hold_hours", proposed_value=1.0, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=1.0)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert "max_hold_hours" in outcome.reason


# --------------------------------------------------------------------------- evidence floor


def test_below_the_evidence_floor_is_rejected(ledger):
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE - 1)
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=25.0, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=20.0)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert "independent trade" in outcome.reason


def test_the_evidence_floor_is_the_same_20_a_measured_nudge_uses():
    assert mpn.MIN_TRADES_TO_PROPOSE == pt.MIN_TRADES_TO_PROPOSE == 20


def test_at_the_evidence_floor_a_valid_proposal_succeeds(ledger):
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS[MACD_KEY]
    current = lo + (hi - lo) * 0.3
    proposed = lo + (hi - lo) * 0.7           # comfortably outside the dead zone
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=proposed, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=current)
    assert isinstance(outcome, pt.Proposal)
    assert outcome.proposed_value == proposed
    assert outcome.measured_target == proposed, (
        "there is no separate measured number for a model-sourced proposal")
    assert outcome.independent_n == mpn.MIN_TRADES_TO_PROPOSE


# --------------------------------------------------------------------------- bounds: refused,
# never clamped


def test_an_out_of_bounds_proposal_is_refused_not_clamped(ledger):
    """The load-bearing check this build's own brief named explicitly."""
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS[MACD_KEY]
    too_high = hi + 1000.0
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=too_high, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=lo)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert str(too_high) in outcome.reason
    assert "outside the bound" in outcome.reason


def test_an_out_of_bounds_low_proposal_is_also_refused_not_clamped(ledger):
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS[MACD_KEY]
    too_low = lo - 1000.0
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=too_low, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=hi)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert "outside the bound" in outcome.reason


# --------------------------------------------------------------------------- dead zone


def test_a_change_inside_the_dead_zone_is_rejected(ledger):
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS[MACD_KEY]
    current = lo + (hi - lo) * 0.5
    tiny = current + pt.DEAD_ZONE_FRACTION * (hi - lo) * 0.1   # far inside the dead zone
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=tiny, reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=current)
    assert isinstance(outcome, mpn.RejectedNudge)
    assert "dead zone" in outcome.reason


# --------------------------------------------------------------------------- record_model_nudge
# writes through parameter_tuner.record_proposal, source='model'


def test_record_model_nudge_writes_a_proposed_row_with_source_model(ledger):
    _independent_batch(ledger, "macd_rsi", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS[MACD_KEY]
    proposed = lo + (hi - lo) * 0.8
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=proposed, reasoning="test reason")
    outcome = mpn.record_model_nudge(
        ledger, proposal, current_value=lo, now=BASE + dt.timedelta(days=200))
    assert isinstance(outcome, pt.Proposal)
    row = ledger.execute(
        "SELECT status, proposed_value, source FROM strategy_parameter_proposal "
        "WHERE strategy=? AND key=?", ("macd_rsi", MACD_KEY)).fetchone()
    assert row is not None
    assert row[0] == "proposed"
    assert row[1] == proposed
    assert row[2] == "model"


def test_record_model_nudge_records_a_refusal_too_never_a_silent_skip(ledger):
    """CLAUDE.md section 2: unknown is not zero, and a refusal is not a non-event."""
    proposal = mpn.NudgeProposal(
        strategy="macd_rsi", key=MACD_KEY, proposed_value=999999.0, reasoning="bad value")
    outcome = mpn.record_model_nudge(
        ledger, proposal, current_value=1.0, now=BASE)
    assert isinstance(outcome, mpn.RejectedNudge)
    row = ledger.execute(
        "SELECT status, proposed_value, reason, source FROM strategy_parameter_proposal "
        "WHERE strategy=? AND key=?", ("macd_rsi", MACD_KEY)).fetchone()
    assert row is not None
    assert row[0] == "insufficient"
    assert row[1] is None
    assert row[2] == outcome.reason
    assert row[3] == "model"


def test_a_model_sourced_row_flows_through_the_same_table_a_measured_nudge_uses(ledger):
    """The actual extension seam: one shared table, one shape, told apart only by
    `source`. A measured proposal and a model-sourced one for the SAME key still share one
    row (PRIMARY KEY (strategy, key)) -- last write wins, exactly like two measured
    proposals for the same key already would."""
    _independent_batch(ledger, "opening_drive", pt.MIN_TRADES_TO_PROPOSE)
    measured = pt.propose_nudge(
        ledger, "opening_drive", "opening_drive_move_threshold", current_value=0.005)
    pt.record_proposal(ledger, measured, now=BASE + dt.timedelta(days=300))
    row = ledger.execute(
        "SELECT source FROM strategy_parameter_proposal WHERE strategy=? AND key=?",
        ("opening_drive", "opening_drive_move_threshold")).fetchone()
    assert row[0] == "measured"

    lo, hi = BOUNDS["opening_drive_move_threshold"]
    model_value = lo + (hi - lo) * 0.9
    proposal = mpn.NudgeProposal(
        strategy="opening_drive", key="opening_drive_move_threshold",
        proposed_value=model_value, reasoning="model reasoning")
    mpn.record_model_nudge(
        ledger, proposal, current_value=0.005, now=BASE + dt.timedelta(days=300))
    row = ledger.execute(
        "SELECT source, proposed_value FROM strategy_parameter_proposal "
        "WHERE strategy=? AND key=?",
        ("opening_drive", "opening_drive_move_threshold")).fetchone()
    assert row[0] == "model"
    assert row[1] == model_value


# --------------------------------------------------------------------------- long_term is IN
# SCOPE to propose (never to auto-apply -- that is a separate test file)


def test_a_long_term_key_may_be_proposed_through_this_module(ledger):
    """Proposing is in scope for every whitelisted key, long_term's own three included --
    the exclusion that matters lives downstream, in shadow_auto_promotion, not here. See
    tests/test_model_sourced_long_term_nudge_cannot_auto_apply.py for the end-to-end proof."""
    _independent_batch(ledger, "long_term", mpn.MIN_TRADES_TO_PROPOSE)
    lo, hi = BOUNDS["long_term_target_dte"]
    proposed = lo + (hi - lo) * 0.6
    proposal = mpn.NudgeProposal(
        strategy="long_term", key="long_term_target_dte", proposed_value=proposed,
        reasoning="test")
    outcome = mpn.validate_model_nudge(ledger, proposal, current_value=lo)
    assert isinstance(outcome, pt.Proposal)
