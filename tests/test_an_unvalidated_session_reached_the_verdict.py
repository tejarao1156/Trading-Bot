"""A session that never validated, or that failed one of §7's fail-closed
checks, must never reach `VerdictExit.VALIDATED`.

Design §7: "Fail closed. A session that fails V1-V5 or V7 is INVALID for
comparison." `report.VerdictInputs.sessions_valid` (group G4's own hook for
this group's work, per its docstring: "`sessions_valid` has no default: a
caller that forgets to set it gets a `TypeError`, never a silent 'assume
valid'") is exactly the seam this test drives end to end: build a
`validate.SessionValidation` where a gating check failed, run it through
`validate.session_is_valid`, and feed that (correctly False) answer into
`report.compute_verdict` alongside numbers that would otherwise sail
through as VALIDATED (n >= 30, NEW not worse). The defect this guards
against is `session_is_valid` (or the harness wiring around it) treating
"a gating check failed" as if validation had never run at all and
defaulting to True.
"""

from __future__ import annotations

from research.controlled_replay import validate as v
from research.controlled_replay.report import (
    PairedDifference,
    VerdictExit,
    VerdictInputs,
    compute_verdict,
)

TOLERANCES_PATH = "research/controlled_replay/tolerances.json"


def _comfortably_validated_paired_difference() -> PairedDifference:
    # 30 round trips, NEW not worse by more than one SE -- the exact shape
    # design §6.5 says should VALIDATE, so this test isolates the
    # `sessions_valid` gate as the only thing standing between this input
    # and an incorrect VALIDATED.
    deltas = [30.0] * 15 + [-31.0] * 15
    total = sum(deltas)
    mean = total / len(deltas)
    var = sum((d - mean) ** 2 for d in deltas) / (len(deltas) - 1)
    sd = var**0.5
    se = sd / (len(deltas) ** 0.5)
    return PairedDifference(
        n=len(deltas), mean=mean, sd=sd, standard_error=se, total=total, t=mean / se,
        leave_one_out_low=min(total - d for d in deltas),
        leave_one_out_high=max(total - d for d in deltas),
    )


def _failing_session_validation(tolerances) -> v.SessionValidation:
    checks = {
        check_id: v.CheckResult(check_id=check_id, passed=True, measured={}, threshold={})
        for check_id in tolerances.gating_checks
    }
    # V3 (a gating check) failed -- the session never validated.
    checks["V3_buy_match"] = v.CheckResult(
        check_id="V3_buy_match", passed=False, measured={"recall": 0.2}, threshold={},
    )
    return v.SessionValidation(session="9/21", checks=checks)


def test_an_unvalidated_session_reached_the_verdict():
    tolerances = v.load_tolerances(TOLERANCES_PATH)
    failing = _failing_session_validation(tolerances)

    sessions_valid = v.harness_validated([failing], tolerances)
    assert sessions_valid is False  # the one session on offer failed a gating check

    inputs = VerdictInputs(
        sessions_valid=sessions_valid,
        any_missing_seam=False,
        any_multi_tier=False,
        new_raised=False,
        new_traceback=False,
        new_opened_on_frozen_book=False,
        old_round_trip_count=30,
        new_round_trip_count=30,
        paired=_comfortably_validated_paired_difference(),
    )

    verdict = compute_verdict(inputs)

    assert verdict != VerdictExit.VALIDATED
    assert verdict == VerdictExit.INVALID


def test_a_session_that_actually_validated_can_still_reach_the_verdict():
    """The gate must not become "always INVALID" either -- a session where
    every gating check passed should let `harness_validated` say True, and
    `compute_verdict` VALIDATE on the same otherwise-favourable numbers."""
    tolerances = v.load_tolerances(TOLERANCES_PATH)
    checks = {
        check_id: v.CheckResult(check_id=check_id, passed=True, measured={}, threshold={})
        for check_id in tolerances.gating_checks
    }
    passing = v.SessionValidation(session="9/21", checks=checks)

    sessions_valid = v.harness_validated([passing], tolerances)
    assert sessions_valid is True

    inputs = VerdictInputs(
        sessions_valid=sessions_valid,
        any_missing_seam=False,
        any_multi_tier=False,
        new_raised=False,
        new_traceback=False,
        new_opened_on_frozen_book=False,
        old_round_trip_count=30,
        new_round_trip_count=30,
        paired=_comfortably_validated_paired_difference(),
    )

    assert compute_verdict(inputs) == VerdictExit.VALIDATED
