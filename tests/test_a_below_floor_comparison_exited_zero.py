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
    paired_difference,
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


def _base_inputs(*, paired: PairedDifference, n: int) -> VerdictInputs:
    return VerdictInputs(
        sessions_valid=True,
        any_missing_seam=False,
        any_multi_tier=False,
        new_raised=False,
        new_traceback=False,
        new_opened_on_frozen_book=False,
        old_round_trip_count=n,
        new_round_trip_count=n,
        paired=paired,
    )


def test_a_below_floor_comparison_exited_zero():
    inputs = _base_inputs(paired=_favourable_paired_difference(), n=9)

    verdict = compute_verdict(inputs, min_sample=30)

    assert verdict == VerdictExit.INSUFFICIENT
    assert int(verdict) == 4
    assert verdict != VerdictExit.VALIDATED
    assert int(verdict) != 0


def test_at_or_above_the_floor_with_a_favourable_difference_validates():
    """The floor check must not become "always INSUFFICIENT" either.

    Design §6.5: "NEW is not worse beyond one SE" -- that is a per-trip
    statistic (`mean`) compared against its own per-trip uncertainty
    (`standard_error = sd / sqrt(n)`). `PairedDifference.total` is `mean *
    n`: an aggregate that scales with sample size, so comparing *it*
    against a per-trip SE is a unit mismatch that gets harder to pass, not
    easier, the more sessions are recorded.

    These 30 deltas (15 at +30.0, 15 at -31.0) give `mean=-0.5`,
    `sd~=31.0`, `standard_error~=5.66` -- a mean difference comfortably
    inside one SE of zero (statistically indistinguishable from "no
    difference"), which is exactly the case design §6.5 says should
    VALIDATE once n>=30 and there is no structural regression.

    This is deliberately **not** the degenerate `sd=0.0` case the previous
    version of this test used. With `sd=0.0`, `standard_error` is also
    `0.0`, and `total >= -standard_error` (the scale-mismatched formula
    actually shipped) collapses to `total >= 0`, which is algebraically
    identical to `mean >= 0` for any non-negative total/mean -- so a
    degenerate test cannot tell the correct per-trip comparison apart from
    the buggy aggregate one. With realistic variance:
    `mean (-0.5) >= -standard_error (-5.66)` is **True** (not worse), but
    `total (-15.0) >= -standard_error (-5.66)` is **False** (looks worse) --
    the two formulas disagree, which is what makes this test actually
    prove which one `compute_verdict` uses.
    `test_the_verdict_compares_the_mean_to_its_own_standard_error` in
    `tests/controlled_replay/test_report.py` asserts the same fact
    directly against `PairedDifference`'s fields, as a second, independent
    proof.
    """
    deltas = [30.0] * 15 + [-31.0] * 15
    paired = paired_difference(deltas)
    assert paired is not None
    assert paired.mean == -0.5
    assert paired.total == -15.0
    assert paired.mean >= -paired.standard_error  # correct: not worse
    assert paired.total < -paired.standard_error  # the reinstated defect's answer: worse

    inputs = _base_inputs(paired=paired, n=30)
    assert compute_verdict(inputs, min_sample=30) == VerdictExit.VALIDATED
