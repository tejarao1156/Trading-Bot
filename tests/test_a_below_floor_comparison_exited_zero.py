"""A comparison below the sample floor must never exit 0 (VALIDATED).

Design §6.5: "n is always printed against the floor (MIN_SAMPLE = 30).
Below it the verdict is INSUFFICIENT, whatever the sign." A run with, say,
10 round trips per arm and a favourable-looking paired difference is not a
finding -- it is ten observations. Exiting 0 for it would tell a release
gate (design §6.5's "gate 10") that the comparison was validated when it
was merely small and lucky.
"""

from __future__ import annotations

from research.controlled_replay.report import (
    PairedDifference,
    VerdictExit,
    VerdictInputs,
    compute_verdict,
)


def _favourable_paired_difference() -> PairedDifference:
    # Every trip favours NEW, cleanly -- the kind of number that, without
    # the floor check, would sail through as VALIDATED.
    deltas = [10.0] * 9  # n = 9, well under MIN_SAMPLE = 30
    total = sum(deltas)
    return PairedDifference(
        n=len(deltas), mean=total / len(deltas), sd=0.0, standard_error=0.0,
        total=total, t=None, leave_one_out_low=total - 10.0, leave_one_out_high=total - 10.0,
    )


def test_a_below_floor_comparison_exited_zero():
    inputs = VerdictInputs(
        sessions_valid=True,
        any_missing_seam=False,
        new_raised=False,
        new_traceback=False,
        new_opened_on_frozen_book=False,
        old_round_trip_count=9,
        new_round_trip_count=9,
        paired=_favourable_paired_difference(),
    )

    verdict = compute_verdict(inputs, min_sample=30)

    assert verdict == VerdictExit.INSUFFICIENT
    assert int(verdict) == 4
    assert verdict != VerdictExit.VALIDATED
    assert int(verdict) != 0


def test_at_or_above_the_floor_with_a_favourable_difference_validates():
    # The floor check must not become "always INSUFFICIENT" either.
    deltas = [10.0] * 30
    total = sum(deltas)
    paired = PairedDifference(
        n=30, mean=10.0, sd=0.0, standard_error=0.0, total=total, t=None,
        leave_one_out_low=total - 10.0, leave_one_out_high=total - 10.0,
    )
    inputs = VerdictInputs(
        sessions_valid=True, any_missing_seam=False, new_raised=False,
        new_traceback=False, new_opened_on_frozen_book=False,
        old_round_trip_count=30, new_round_trip_count=30, paired=paired,
    )
    assert compute_verdict(inputs, min_sample=30) == VerdictExit.VALIDATED
