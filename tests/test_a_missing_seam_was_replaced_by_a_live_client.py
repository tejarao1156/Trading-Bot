"""Design §4.2: "A missing seam makes the segment INVALID... It is never
replaced by a guess, and the socket guard makes sure a live client could
not quietly stand in."

`ArmRunner.boot` already raises `seams.MissingSeamError` the instant one
segment's probe fails, so that segment's process never runs. But a session
report is built from *several* segments (design §4.1: "a restart at every
recorded boot instant... Each segment is a new process"), and the mistake
this test guards against lives one layer up: a session-level check that
only inspects the *last* segment's probe result. If an earlier segment's
probe had reported a missing seam -- caught and logged rather than
propagated all the way up to abort the whole session -- and only the last
segment's (clean) probe were consulted, the session would be reported
valid while an earlier segment's code path had nothing standing in for
that seam, e.g. a live client not replaced by the recorded adapter (H5's
socket guard would still catch an actual network call, but a seam that
never reaches the network, like a bar client's `.closes` returning
in-memory canned data through some other, unguarded path, would not
raise). `validate.any_seam_missing` exists specifically to check EVERY
segment's probe, not just one.
"""

from __future__ import annotations

from research.controlled_replay import seams
from research.controlled_replay import validate as v


def _probe(*, missing: tuple[str, ...] = ()) -> seams.SeamProbeResult:
    found = {name: "present" for name in seams.SEAM_NAMES if name not in missing}
    return seams.SeamProbeResult(found=found, missing=missing)


def test_a_missing_seam_was_replaced_by_a_live_client():
    # Segment 1 (an earlier boot) was missing a seam; segment 2 (the last
    # one booted) was clean. A check that only looked at the last segment
    # would call this session's isolation intact.
    segment_1_probe = _probe(missing=("chain_router_fetch",))
    segment_2_probe = _probe()

    assert v.any_seam_missing([segment_1_probe, segment_2_probe]) is True


def test_every_segment_with_every_seam_present_is_not_flagged():
    """The check must not become "always missing" either."""
    segment_1_probe = _probe()
    segment_2_probe = _probe()

    assert v.any_seam_missing([segment_1_probe, segment_2_probe]) is False


def test_a_session_with_a_missing_seam_is_invalid_end_to_end():
    """Wired through `SessionValidation`/`session_is_valid`: a session whose
    `seam_missing` flag is set is INVALID regardless of how every other
    check scored."""
    tolerances = v.load_tolerances("research/controlled_replay/tolerances.json")
    all_passing = {
        check_id: v.CheckResult(check_id=check_id, passed=True, measured={}, threshold={})
        for check_id in tolerances.gating_checks
    }

    validation = v.SessionValidation(session="9/21", checks=all_passing, seam_missing=True)

    assert v.session_is_valid(validation, tolerances) is False
