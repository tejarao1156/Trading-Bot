"""Group G5 (design docs/audit/DESIGN-controlled-replay.md §7):
`research/controlled_replay/validate.py` -- the V1-V9 checks and the
pre-registered `tolerances.json` they are judged against.

The four mistake-named regression tests §8's build table lists for this
group (`test_an_unvalidated_session_reached_the_verdict`,
`test_the_tolerances_were_changed_after_the_run`,
`test_the_harness_is_not_deterministic`,
`test_a_missing_seam_was_replaced_by_a_live_client`) live in their own
files under `tests/`, matching this repository's convention (see, e.g.,
`test_a_below_floor_comparison_exited_zero.py` for `report.py`'s own
group). This file covers the rest of the module's mechanics: each V1-V9
check function on its own, and the tolerances loader.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from research.controlled_replay import validate as m
from research.controlled_replay.fill_oracle import ReplayFill
from research.controlled_replay.inputs import DriveReading, LedgerRow, SummaryReading
from research.controlled_replay.report import RTHCycleRecord

UTC = dt.UTC
TOLERANCES_PATH = "research/controlled_replay/tolerances.json"

AT1 = dt.datetime(2026, 9, 21, 9, 30, tzinfo=UTC)
AT2 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
AT3 = dt.datetime(2026, 9, 21, 9, 32, tzinfo=UTC)
OCC = "TSLA260925C00400000"


def _cycle(at, *, level="L4", candidates=0, orders=(), exits=(), errors=(), fills=(),
           network_attempts=0, sleeps=0):
    return RTHCycleRecord(
        at=at, segment_sha="deadbee", level=level, acting_level=level, market_open=True,
        news_items=0, clusters=0, chain_contracts=0, candidates=candidates,
        orders=list(orders), exits=list(exits), errors=list(errors), fills=list(fills),
        network_attempts=network_attempts, sleeps=sleeps,
    )


def _fill(qty, price, at, *, source="cboe_delayed"):
    return ReplayFill(
        occ_symbol=OCC, quantity=qty, price=price, fees=1.0, filled_at=at,
        spread_at_fill=0.04, tier="recorded_delayed", fill_source=source,
        decision_source=source, delay_assumption_s=900.0, oracle_hash="hash1",
    )


@pytest.fixture
def tolerances():
    return m.load_tolerances(TOLERANCES_PATH)


# ---------------------------------------------------------------------------
# tolerances.json loading and hashing
# ---------------------------------------------------------------------------


def test_load_tolerances_reads_every_gating_check(tolerances):
    assert tolerances.gating_checks == m.GATING_CHECKS
    for check_id in tolerances.gating_checks:
        assert check_id in tolerances.raw


def test_tolerances_hash_changes_with_the_bytes(tmp_path):
    path = tmp_path / "tolerances.json"
    path.write_text(json.dumps({"gating_checks": ["V1_level_match"], "V1_level_match": {"min_pass_rate": 0.95}}))
    hash_a = m.tolerances_hash(path)
    path.write_text(json.dumps({"gating_checks": ["V1_level_match"], "V1_level_match": {"min_pass_rate": 0.50}}))
    hash_b = m.tolerances_hash(path)
    assert hash_a != hash_b


def test_load_tolerances_refuses_an_empty_gating_list(tmp_path):
    path = tmp_path / "tolerances.json"
    path.write_text(json.dumps({"gating_checks": []}))
    with pytest.raises(ValueError, match="gating_checks"):
        m.load_tolerances(path)


# ---------------------------------------------------------------------------
# V1: level match
# ---------------------------------------------------------------------------


def test_v1_passes_when_every_paired_cycle_matches(tolerances):
    replayed = [_cycle(AT1, level="L4"), _cycle(AT2, level="L3")]
    logged = [SummaryReading(at=AT1, level="L4", news_seen=0, news_total=0, chain=1, cand=0, has_orders=False),
              SummaryReading(at=AT2, level="L3", news_seen=0, news_total=0, chain=1, cand=0, has_orders=False)]
    result = m.check_v1_level_match(replayed, logged, tolerances=tolerances)
    assert result.passed
    assert result.measured["rate"] == 1.0


def test_v1_fails_below_the_pass_rate(tolerances):
    replayed = [_cycle(AT1, level="L2"), _cycle(AT2, level="L3")]
    logged = [SummaryReading(at=AT1, level="L4", news_seen=0, news_total=0, chain=1, cand=0, has_orders=False),
              SummaryReading(at=AT2, level="L3", news_seen=0, news_total=0, chain=1, cand=0, has_orders=False)]
    result = m.check_v1_level_match(replayed, logged, tolerances=tolerances)
    assert not result.passed
    assert result.measured["rate"] == 0.5


def test_v1_reports_none_when_nothing_is_paired(tolerances):
    result = m.check_v1_level_match([_cycle(AT1)], [], tolerances=tolerances)
    assert result.measured["rate"] is None
    assert not result.passed


# ---------------------------------------------------------------------------
# V2: candidate count
# ---------------------------------------------------------------------------


def test_v2_passes_on_an_exact_match(tolerances):
    replayed = [_cycle(AT1, candidates=3)]
    logged = [SummaryReading(at=AT1, level="L4", news_seen=0, news_total=0, chain=1, cand=3, has_orders=False)]
    result = m.check_v2_candidate_count(replayed, logged, tolerances=tolerances)
    assert result.passed


def test_v2_fails_on_a_mismatched_count(tolerances):
    replayed = [_cycle(AT1, candidates=2)]
    logged = [SummaryReading(at=AT1, level="L4", news_seen=0, news_total=0, chain=1, cand=3, has_orders=False)]
    result = m.check_v2_candidate_count(replayed, logged, tolerances=tolerances)
    assert not result.passed


# ---------------------------------------------------------------------------
# V3: buy match (recall and precision)
# ---------------------------------------------------------------------------


def test_v3_matches_a_buy_within_tolerance(tolerances):
    replayed = [_cycle(AT1, orders=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 1.23}])]
    live = [LedgerRow(table="decision", at=AT1, fields={"occ_symbol": OCC, "limit": 1.24})]
    result = m.check_v3_buy_match(replayed, live, tolerances=tolerances)
    assert result.passed
    assert result.measured["recall"] == 1.0
    assert result.measured["precision"] == 1.0


def test_v3_does_not_match_outside_the_limit_tolerance(tolerances):
    replayed = [_cycle(AT1, orders=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 2.00}])]
    live = [LedgerRow(table="decision", at=AT1, fields={"occ_symbol": OCC, "limit": 1.00})]
    result = m.check_v3_buy_match(replayed, live, tolerances=tolerances)
    assert not result.passed
    assert result.measured["matched"] == 0


def test_v3_ignores_a_sell_order(tolerances):
    replayed = [_cycle(AT1, orders=[{"occ": OCC, "side": "sell", "qty": 1, "limit": 1.23}])]
    live = [LedgerRow(table="decision", at=AT1, fields={"occ_symbol": OCC, "limit": 1.23})]
    result = m.check_v3_buy_match(replayed, live, tolerances=tolerances)
    assert result.measured["replay_total"] == 0
    assert result.measured["recall"] == 0.0


def test_v3_exclude_hook_drops_a_pre_declared_exclusion(tolerances):
    replayed = []
    live = [LedgerRow(table="decision", at=AT1, fields={"occ_symbol": OCC, "limit": 1.23})]
    result = m.check_v3_buy_match(replayed, live, tolerances=tolerances, exclude=lambda row: True)
    # the one live decision was excluded, so it is never counted as a live
    # decision the replay failed to reproduce -- but with nothing left to
    # compare, `_rate` reports "unknown" (None), not an invented 100%.
    assert result.measured["live_total"] == 0
    assert result.measured["recall"] is None


# ---------------------------------------------------------------------------
# V4: refusal counts
# ---------------------------------------------------------------------------


def test_v4_passes_on_matching_rule_and_classifier_counts(tolerances):
    replayed = [_cycle(AT1, orders=[], errors=["forbids opening new positions"])]
    result = m.check_v4_refusal_counts(replayed, {}, {"LEVEL_SHUT": 1}, tolerances=tolerances)
    assert result.passed


def test_v4_fails_when_a_rule_code_count_differs(tolerances):
    replayed = [_cycle(AT1)]
    # `RiskDecision.failures` lives on priced_candidates; give the live side
    # a rule count the replay has none of.
    result = m.check_v4_refusal_counts(replayed, {"R9": 3}, {}, tolerances=tolerances)
    assert not result.passed
    assert result.measured["rule_exact"] is False


def test_v4_tolerates_classifier_counts_within_ten_percent(tolerances):
    replayed = [_cycle(AT1, errors=["forbids opening new positions"] * 10)]
    result = m.check_v4_refusal_counts(replayed, {}, {"LEVEL_SHUT": 11}, tolerances=tolerances)
    assert result.passed  # 10 vs 11 is within 10% of 11


def test_v4_fails_classifier_counts_beyond_ten_percent(tolerances):
    replayed = [_cycle(AT1, errors=["forbids opening new positions"] * 5)]
    result = m.check_v4_refusal_counts(replayed, {}, {"LEVEL_SHUT": 11}, tolerances=tolerances)
    assert not result.passed


# ---------------------------------------------------------------------------
# V5: exit match
# ---------------------------------------------------------------------------


def test_v5_matches_a_replayed_exit_to_a_live_sell_fill(tolerances):
    replayed = [_cycle(AT1, exits=[{"occ": OCC, "reason": "profit_target"}])]
    live = [LedgerRow(table="fill", at=AT1, fields={"occ_symbol": OCC, "side": "sell"})]
    result = m.check_v5_exit_match(replayed, live, tolerances=tolerances)
    assert result.passed
    assert result.measured["matched"] == 1


def test_v5_ignores_a_live_buy_fill(tolerances):
    replayed = [_cycle(AT1, exits=[{"occ": OCC, "reason": "profit_target"}])]
    live = [LedgerRow(table="fill", at=AT1, fields={"occ_symbol": OCC, "side": "buy"})]
    result = m.check_v5_exit_match(replayed, live, tolerances=tolerances)
    assert result.measured["live_total"] == 0


# ---------------------------------------------------------------------------
# V6: fill realism (reported, not gating)
# ---------------------------------------------------------------------------


def test_v6_reports_a_pessimistic_buy_as_passing(tolerances):
    replayed_fills = [_fill(1, 1.50, AT1)]
    live = [LedgerRow(table="fill", at=AT1, fields={"occ_symbol": OCC, "side": "buy", "price": 1.40})]
    result = m.check_v6_fill_realism(replayed_fills, live, tolerances=tolerances)
    assert result.passed
    assert result.measured["buy_mean_usd"] == pytest.approx(0.10)


def test_v6_reports_none_when_no_side_has_a_match(tolerances):
    result = m.check_v6_fill_realism([], [], tolerances=tolerances)
    assert result.measured["buy_mean_usd"] is None
    assert result.measured["sell_mean_usd"] is None
    assert result.passed  # nothing measured is not the same claim as "failed"


# ---------------------------------------------------------------------------
# V7: drive match
# ---------------------------------------------------------------------------


def test_v7_passes_within_tolerance(tolerances):
    replayed = [DriveReading(at=AT1, pct_from_open=0.30)]
    logged = [DriveReading(at=AT1, pct_from_open=0.31)]
    result = m.check_v7_drive_match(replayed, logged, tolerances=tolerances)
    assert result.passed


def test_v7_fails_outside_tolerance(tolerances):
    replayed = [DriveReading(at=AT1, pct_from_open=0.30)]
    logged = [DriveReading(at=AT1, pct_from_open=0.50)]
    result = m.check_v7_drive_match(replayed, logged, tolerances=tolerances)
    assert not result.passed


# ---------------------------------------------------------------------------
# V8: isolation
# ---------------------------------------------------------------------------


def test_v8_passes_with_nothing_to_report(tolerances):
    replayed = [_cycle(AT1, network_attempts=0, sleeps=0)]
    result = m.check_v8_isolation(
        replayed, writes_outside_scratch=0, foreign_tbot_imports=0, tolerances=tolerances,
    )
    assert result.passed


def test_v8_fails_on_a_single_network_attempt(tolerances):
    replayed = [_cycle(AT1, network_attempts=1)]
    result = m.check_v8_isolation(
        replayed, writes_outside_scratch=0, foreign_tbot_imports=0, tolerances=tolerances,
    )
    assert not result.passed


def test_v8_fails_on_a_write_outside_scratch(tolerances):
    replayed = [_cycle(AT1)]
    result = m.check_v8_isolation(
        replayed, writes_outside_scratch=1, foreign_tbot_imports=0, tolerances=tolerances,
    )
    assert not result.passed


# ---------------------------------------------------------------------------
# V9: determinism
# ---------------------------------------------------------------------------


def test_v9_passes_on_identical_runs(tolerances):
    run_a = [_cycle(AT1, level="L4"), _cycle(AT2, level="L3")]
    run_b = [_cycle(AT1, level="L4"), _cycle(AT2, level="L3")]
    result = m.check_v9_determinism(run_a, run_b, tolerances=tolerances)
    assert result.passed
    assert result.measured["byte_identical"]
    assert result.measured["self_diff_count"] == 0


def test_v9_fails_when_orders_differ(tolerances):
    run_a = [_cycle(AT1, orders=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 1.0}])]
    run_b = [_cycle(AT1, orders=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 1.5}])]
    result = m.check_v9_determinism(run_a, run_b, tolerances=tolerances)
    assert not result.passed
    assert result.measured["self_diff_count"] == 1


# ---------------------------------------------------------------------------
# Session gate
# ---------------------------------------------------------------------------


def _all_passing_checks(tolerances):
    return {check_id: m.CheckResult(check_id=check_id, passed=True, measured={}, threshold={})
            for check_id in tolerances.gating_checks}


def test_session_is_valid_when_every_gating_check_passes(tolerances):
    validation = m.SessionValidation(session="9/21", checks=_all_passing_checks(tolerances))
    assert m.session_is_valid(validation, tolerances)


def test_session_is_valid_false_when_a_gating_check_is_missing(tolerances):
    checks = _all_passing_checks(tolerances)
    del checks["V3_buy_match"]
    validation = m.SessionValidation(session="9/21", checks=checks)
    assert not m.session_is_valid(validation, tolerances)


def test_session_is_valid_false_when_seam_missing(tolerances):
    validation = m.SessionValidation(
        session="9/21", checks=_all_passing_checks(tolerances), seam_missing=True,
    )
    assert not m.session_is_valid(validation, tolerances)


def test_harness_validated_true_if_any_session_validates(tolerances):
    good = m.SessionValidation(session="9/21", checks=_all_passing_checks(tolerances))
    bad_checks = _all_passing_checks(tolerances)
    del bad_checks["V1_level_match"]
    bad = m.SessionValidation(session="9/18", checks=bad_checks)
    assert m.harness_validated([bad, good], tolerances)


def test_harness_validated_false_if_every_session_fails(tolerances):
    bad_checks = _all_passing_checks(tolerances)
    del bad_checks["V1_level_match"]
    bad = m.SessionValidation(session="9/18", checks=bad_checks)
    assert not m.harness_validated([bad], tolerances)
