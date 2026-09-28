"""Group G4 (§8) of docs/audit/DESIGN-controlled-replay.md:
`research/controlled_replay/report.py` -- the per-cycle record, FIFO round
trips, and the statistical verdict.

`test_an_open_position_was_added_to_realised_pnl` and
`test_a_below_floor_comparison_exited_zero` live in their own files under
`tests/`, matching this repository's convention; this file covers the rest
of the module's mechanics.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from research.controlled_replay.fill_oracle import ReplayFill
from research.controlled_replay.report import (
    OpenPosition,
    PairedDifference,
    RoundTrip,
    RTHCycleRecord,
    VerdictExit,
    VerdictInputs,
    compute_verdict,
    pair_round_trips_fifo,
    paired_difference,
    read_jsonl,
    summarize_session,
    to_jsonl,
    write_jsonl,
)

UTC = dt.UTC
OCC = "TSLA260925C00400000"


def _fill(qty, price, fees, at, *, mixed=False, source="cboe_delayed"):
    return ReplayFill(
        occ_symbol=OCC, quantity=qty, price=price, fees=fees, filled_at=at,
        spread_at_fill=0.04, tier="modelled_mark", fill_source=source,
        decision_source=source, delay_assumption_s=900.0, oracle_hash="hash1",
        mixed_sources=mixed,
    )


# ---------------------------------------------------------------------------
# §6.1: the per-cycle record and its JSONL round trip
# ---------------------------------------------------------------------------


def test_rth_cycle_record_rejects_a_naive_at():
    with pytest.raises(ValueError, match="naive"):
        RTHCycleRecord(
            at=dt.datetime(2026, 9, 21, 9, 30), segment_sha="x", level="L4",
            acting_level="L4", market_open=True, news_items=0, clusters=0,
            chain_contracts=0, candidates=0,
        )


def test_to_jsonl_and_read_jsonl_round_trip_a_record_with_fills(tmp_path):
    record = RTHCycleRecord(
        at=dt.datetime(2026, 9, 21, 9, 30, tzinfo=UTC), segment_sha="1ff0438",
        level="L4", acting_level="L4", market_open=True, news_items=2, clusters=1,
        chain_contracts=640, candidates=3,
        priced_candidates=[{"occ": OCC, "qty": 1, "limit": 1.42, "allowed": True}],
        orders=[{"occ": OCC, "side": "buy", "qty": 1, "limit": 1.42}],
        fills=[_fill(1, 1.42, 0.05, dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC))],
        errors=["ingest over budget: 20s"],
    )

    line = to_jsonl(record)
    assert json.loads(line)["segment_sha"] == "1ff0438"

    path = tmp_path / "old.jsonl"
    write_jsonl([record], path)
    restored = read_jsonl(path)
    assert len(restored) == 1
    assert restored[0].segment_sha == "1ff0438"
    assert restored[0].fills[0].occ_symbol == OCC
    assert restored[0].fills[0].price == 1.42
    assert restored[0].errors == ["ingest over budget: 20s"]


def test_write_jsonl_never_appends_to_a_prior_run(tmp_path):
    path = tmp_path / "report.jsonl"
    path.write_text("garbage-from-a-crashed-run\n")
    record = RTHCycleRecord(
        at=dt.datetime(2026, 9, 21, 9, 30, tzinfo=UTC), segment_sha="x", level="L4",
        acting_level="L4", market_open=True, news_items=0, clusters=0,
        chain_contracts=0, candidates=0,
    )
    write_jsonl([record], path)
    lines = path.read_text().splitlines()
    assert len(lines) == 1
    assert "garbage-from-a-crashed-run" not in path.read_text()


# ---------------------------------------------------------------------------
# FIFO round-trip pairing
# ---------------------------------------------------------------------------


def test_pair_round_trips_fifo_pairs_oldest_buy_first():
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    at2 = dt.datetime(2026, 9, 21, 9, 35, tzinfo=UTC)
    at3 = dt.datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
    fills = [
        _fill(1, 1.40, 0.05, at1),
        _fill(1, 1.50, 0.05, at2),
        _fill(-2, 1.60, 0.14, at3),  # closes both lots FIFO
    ]
    trips, open_positions = pair_round_trips_fifo(fills)
    assert open_positions == []
    assert len(trips) == 2
    assert trips[0].entry_price == 1.40
    assert trips[1].entry_price == 1.50
    # (1.60-1.40)*100 - entry_fee(0.05) - exit_fee(0.07) = 20 - 0.12 = 19.88
    assert trips[0].realised_pnl == pytest.approx(19.88)


def test_pair_round_trips_fifo_leaves_an_unclosed_lot_open():
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    fills = [_fill(1, 1.40, 0.05, at1)]
    trips, open_positions = pair_round_trips_fifo(fills)
    assert trips == []
    assert len(open_positions) == 1
    assert open_positions[0].occ_symbol == OCC
    assert open_positions[0].quantity == 1
    assert open_positions[0].mark_price is None  # unknown, not zero


def test_pair_round_trips_fifo_marks_mixed_sources_when_either_leg_is_mixed():
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    at2 = dt.datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
    fills = [_fill(1, 1.40, 0.05, at1, mixed=False), _fill(-1, 1.60, 0.07, at2, mixed=True)]
    trips, _ = pair_round_trips_fifo(fills)
    assert trips[0].mixed_sources is True


def test_pair_round_trips_fifo_ignores_a_sell_with_no_recorded_buy():
    # A seeded starting position's exit -- nothing to pair against.
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    trips, open_positions = pair_round_trips_fifo([_fill(-1, 1.60, 0.07, at1)])
    assert trips == []
    assert open_positions == []


def test_summarize_session_realised_pnl_is_exactly_the_round_trip_sum():
    at1 = dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC)
    at2 = dt.datetime(2026, 9, 21, 10, 0, tzinfo=UTC)
    record = RTHCycleRecord(
        at=at1, segment_sha="x", level="L4", acting_level="L4", market_open=True,
        news_items=0, clusters=0, chain_contracts=0, candidates=1,
        orders=[{"occ": OCC, "side": "buy"}],
        fills=[_fill(1, 1.40, 0.05, at1), _fill(-1, 1.60, 0.07, at2)],
        errors=["ingest over budget: 20s", "ingest over budget: 20s"],
    )
    summary = summarize_session([record])
    assert summary.buy_decisions == 1
    assert summary.fills == 2
    assert summary.refusals_by_rule == {"INGEST_SLOW": 2}
    assert summary.realised_pnl == sum(rt.realised_pnl for rt in summary.round_trips)
    assert summary.realised_pnl == pytest.approx(19.88)


# ---------------------------------------------------------------------------
# §6.5: paired_difference and the verdict
# ---------------------------------------------------------------------------


def test_paired_difference_is_none_below_n_equals_2():
    assert paired_difference([5.0]) is None
    assert paired_difference([]) is None


def test_paired_difference_computes_mean_total_and_leave_one_out_range():
    d = paired_difference([10.0, 20.0, 30.0])
    assert d is not None
    assert d.n == 3
    assert d.total == 60.0
    assert d.mean == 20.0
    assert d.leave_one_out_low == 30.0  # total - 30
    assert d.leave_one_out_high == 50.0  # total - 10
    assert d.sign_survives_one_trip is True


def test_paired_difference_sign_does_not_survive_a_mixed_sample():
    d = paired_difference([100.0, -1.0, -1.0])
    assert d is not None
    assert d.sign_survives_one_trip is False


def test_compute_verdict_regression_takes_priority_over_everything_else():
    """§6.5: "REGRESSION means NEW raises where OLD does not, NEW has a
    traceback, or NEW opens on the 9/23 frozen book" -- a structural fact
    that must be reported even below the sample floor or without
    validation having run.
    """
    inputs = VerdictInputs(
        sessions_valid=False, any_missing_seam=True, any_multi_tier=False, new_raised=True,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=0, new_round_trip_count=0, paired=None,
    )
    assert compute_verdict(inputs) == VerdictExit.REGRESSION


def test_compute_verdict_invalid_when_sessions_never_validated():
    inputs = VerdictInputs(
        sessions_valid=False, any_missing_seam=False, any_multi_tier=False, new_raised=False,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=40, new_round_trip_count=40,
        paired=paired_difference([1.0] * 40),
    )
    assert compute_verdict(inputs) == VerdictExit.INVALID


def test_compute_verdict_invalid_when_tiers_are_blended():
    """§6.5's exit-0 row requires "single-tier"; a comparison that blends
    provenance tiers must never reach VALIDATED, whatever n or the sign of
    the difference say -- CLAUDE.md §2/§5: sources and tiers are never
    mixed or blended.
    """
    inputs = VerdictInputs(
        sessions_valid=True, any_missing_seam=False, any_multi_tier=True, new_raised=False,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=40, new_round_trip_count=40,
        paired=paired_difference([10.0] * 40),
    )
    assert compute_verdict(inputs) == VerdictExit.INVALID


def test_compute_verdict_insufficient_when_new_is_worse_beyond_one_se():
    """Non-degenerate variance on purpose: 15 trips at -150.0 and 15 at
    -50.0 give `mean=-100.0`, `sd~=50.85`, `standard_error~=9.28` -- unlike
    the previous `deltas=[-100.0] * 30` version of this test, `sd` and
    `standard_error` here are not `0.0`.

    This test cannot, on its own, distinguish `compute_verdict`'s correct
    per-trip comparison (`mean >= -standard_error`) from the scale-mismatched
    aggregate one that shipped (`total >= -standard_error`): whenever `mean`
    is worse than `-standard_error`, `total` (`= mean * n`, n>=1, same sign)
    is *at least as far* below `-standard_error`, so both formulas agree
    that a genuinely-worse result is INSUFFICIENT -- the mean-vs-total
    defect can only ever make a comparison *harder* to VALIDATE, never
    easier, so it is invisible from this side of the boundary by
    construction. `test_the_verdict_compares_the_mean_to_its_own_standard_
    error` below, and `test_at_or_above_the_floor_with_a_favourable_
    difference_validates` in `tests/test_a_below_floor_comparison_exited_
    zero.py`, are the tests that actually catch it, from the
    should-VALIDATE side. This test is kept, with real variance, to guard
    the ordinary "worse stays INSUFFICIENT" behaviour against unrelated
    regressions (e.g. a flipped comparison operator).
    """
    deltas = [-150.0] * 15 + [-50.0] * 15
    paired = paired_difference(deltas)
    assert paired is not None
    assert paired.sd > 0.0
    assert paired.standard_error > 0.0
    inputs = VerdictInputs(
        sessions_valid=True, any_missing_seam=False, any_multi_tier=False, new_raised=False,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=30, new_round_trip_count=30, paired=paired,
    )
    assert compute_verdict(inputs) == VerdictExit.INSUFFICIENT


def test_the_verdict_compares_the_mean_to_its_own_standard_error():
    """Direct, mutation-proof algebraic evidence for §6.5's "not worse
    beyond one SE": `compute_verdict` must compare `PairedDifference.mean`
    (a per-trip statistic) against `standard_error` (that same per-trip
    statistic's own uncertainty), never `.total` (`mean * n`, an aggregate
    that scales with sample size) against it.

    n=100, mean=-3.03, sd=47.20 -> standard_error=4.72, total=-303.0
    (the review's own reproduction figures): the mean difference is well
    inside one SE of zero -- statistically indistinguishable from "no
    difference", and design §6.5's own criterion for VALIDATED once n>=30
    with no structural regression. The aggregate total is not: `-303.0` is
    nowhere near `-4.72`. Reinstating `total >= -standard_error` in
    `compute_verdict` makes this VerdictExit.INSUFFICIENT instead of
    VALIDATED, which is this test's whole point.
    """
    paired = PairedDifference(
        n=100, mean=-3.03, sd=47.20, standard_error=4.72, total=-303.0, t=-3.03 / 4.72,
        leave_one_out_low=-303.0 - 100.0, leave_one_out_high=-303.0 + 100.0,
    )
    assert paired.mean >= -paired.standard_error  # correct: not worse
    assert paired.total < -paired.standard_error  # the reinstated defect's answer: worse

    inputs = VerdictInputs(
        sessions_valid=True, any_missing_seam=False, any_multi_tier=False, new_raised=False,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=100, new_round_trip_count=100, paired=paired,
    )
    assert compute_verdict(inputs) == VerdictExit.VALIDATED


# ---------------------------------------------------------------------------
# OpenPosition
# ---------------------------------------------------------------------------


def test_open_position_unrealised_pnl_is_none_when_unmarked():
    op = OpenPosition(
        occ_symbol=OCC, quantity=1, entry_price=1.40, entry_fees=0.05,
        entry_at=dt.datetime(2026, 9, 21, 9, 31, tzinfo=UTC), mark_price=None,
    )
    assert op.unrealised_pnl is None


def test_round_trip_and_open_position_are_distinct_types():
    # There is no shape in which an OpenPosition could be summed into a
    # list of RoundTrips by accident -- a static defence for
    # summarize_session's own invariant.
    assert not issubclass(OpenPosition, RoundTrip)
    assert not issubclass(RoundTrip, OpenPosition)
