"""Two arms' refusal strings must be compared by rule code, never by the
arm's own raw label text.

Design §6.2: "Everything the engine reports as an error string: passed
through one harness-owned classifier... applied identically to both arms.
Each arm's own label is kept beside it. Refusal taxonomy has drifted across
SHAs, and comparing the arm-specific labels would report a relabelling as a
behaviour change."

A concrete case this repository already has: F14 counts `INGEST_SLOW`
refusals from lines beginning "ingest over budget", but the exact detail
appended after that prefix (how long the chain took, or which stage was
slow) is exactly the kind of wording that drifts release to release without
the underlying rule changing at all.
"""

from __future__ import annotations

from research.controlled_replay.compare import classify_refusal, refusals_match

OLD_STYLE = "ingest over budget: chain took 21.3s against a 15s budget"
NEW_STYLE = "ingest over budget (chain stage, 21.3s > 15s)"


def test_a_refusal_was_compared_by_its_arm_specific_label():
    # Same underlying rule (INGEST_SLOW), worded differently release to
    # release -- classify_refusal must see through the wording difference.
    assert classify_refusal(OLD_STYLE) == "INGEST_SLOW"
    assert classify_refusal(NEW_STYLE) == "INGEST_SLOW"

    # The correct comparison: by code, not by raw text.
    assert refusals_match(OLD_STYLE, NEW_STYLE) is True

    # The mistake this test guards against, spelled out: comparing the raw
    # strings directly would report this as a behaviour change, when it is
    # only a relabelling.
    assert OLD_STYLE != NEW_STYLE


def test_refusals_match_still_reports_a_real_difference():
    # Two genuinely different rules must never be reported as matching --
    # this function is not a rubber stamp, it still has to distinguish.
    assert refusals_match("VENUE HALTED: webull", "ingest over budget: 21s") is False
