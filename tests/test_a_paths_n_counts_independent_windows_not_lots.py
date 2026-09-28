"""A path's `n` counted lots, not independent windows.

`grade_paths` wrote `entry = {"n": len(rows), ...}` straight from the graded
list, fed it to a Wilson bound, and published it as `n` -- the exact field
`tbot.learning.earned.earned_confidence` reads and compares against
`MIN_INDEPENDENT`, which `tbot.learning.evidence` documents as counting
INDEPENDENT observations. CLAUDE.md names the general mistake: "a z=5.36 on
344 overlapping windows was p=0.35 on the 15 independent ones."

Concurrent lots held over one window are the live version of it: the
2026-09-21 `opening_drive` lots that all settled together 2026-09-22T13:32:41
each counted separately toward the 30-observation floor and narrowed the
Wilson bound as if they were five independent trials of the strategy, when
they are one trial repeated five times over. Today this is latent -- the live
replay grades `opening_drive` at n=12 and `mean_reversion` at n=4, both below
30 -- but nothing stopped a path from crossing the floor on correlated lots
rather than independent evidence.

The fix is the interval-scheduling sweep in `_independent`: a lesson's window
is `[resolved_at - holding_s, resolved_at)`, and only the non-overlapping
subset counts toward `n`. Every test here is named after the specific way
that goes wrong.
"""
import datetime as dt

from tbot.learning.calibration import MIN_PATH_SAMPLE, calibrate
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 9, 22, 13, 32, 41, tzinfo=dt.UTC)
HOLD_S = 3600.0


def _lesson(decision_id, resolved_at, *, right=True, holding_s=HOLD_S,
           path="opening_drive"):
    return Reflection(
        decision_id=decision_id, resolved_at=resolved_at, direction="up",
        event_class="STRUCTURAL", sources=("opening_drive",),
        outcome=Outcome(realised_pnl=40.0 if right else -40.0, friction=8.0,
                        fees=0.5, holding_s=holding_s,
                        benchmark_move=0.01 if right else -0.01),
        lesson="", carried_by=path, venue="webull")


def _run(rows):
    return calibrate(rows, prior_band_floors={}, prior_source_weights={},
                     prior_class_direction={}, now=NOW)


# ------------------------------------------------- the measured live shape
def test_five_concurrent_lots_settled_together_are_one_observation():
    """The exact live shape: five lots opened separately, settled together.

    All five hold windows end at the SAME instant `resolved_at` and share the
    same `holding_s`, so they are one overlapping window -- one trial of the
    strategy, observed five times, not five trials.
    """
    rows = [_lesson(f"drive-{i}", NOW) for i in range(5)]
    path = _run(rows).path_performance["opening_drive"]
    assert path["lots"] == 5, "fixture: five lots should reach the graded tier"
    assert path["n"] == 1, (
        "five lots whose hold windows fully overlap were counted as five "
        "independent observations")


def test_a_paths_verdict_needs_independent_windows_not_thirty_lots():
    """The floor and the Wilson bound must read the independent count.

    Thirty lots, every one of them the SAME overlapping window: `len(rows)`
    is 30 and clears `MIN_PATH_SAMPLE`, but the independent count is 1. A
    path graded on this must still report `insufficient` -- reporting a rate
    here is exactly how a lucky, correlated run becomes a permanent finding.
    """
    rows = [_lesson(f"d{i}", NOW) for i in range(MIN_PATH_SAMPLE)]
    path = _run(rows).path_performance["opening_drive"]
    assert path["lots"] == MIN_PATH_SAMPLE
    assert path["n"] == 1
    assert path["verdict"] == "insufficient", (
        "thirty correlated lots read as a proven sample")
    assert path["needs"] == MIN_PATH_SAMPLE - 1
    assert "win_rate" not in path, "no rate may be reported on one observation"


def test_concurrent_lots_beside_genuinely_independent_ones_are_not_conflated():
    """A mixed record: one correlated cluster, plus real independent trades.

    Five lots share one window (the cluster). Thirty more are each spaced
    three holds apart, so every one of THOSE is its own window. The path's
    `n` must be 31 -- one for the cluster, thirty for the rest -- never 35.
    """
    cluster = [_lesson(f"cluster-{i}", NOW) for i in range(5)]
    spaced = [_lesson(f"spaced-{k}",
                      NOW + dt.timedelta(seconds=3 * HOLD_S * (k + 1)))
             for k in range(MIN_PATH_SAMPLE)]
    path = _run(cluster + spaced).path_performance["opening_drive"]
    assert path["lots"] == 5 + MIN_PATH_SAMPLE
    assert path["n"] == 1 + MIN_PATH_SAMPLE, (
        f"expected the cluster to collapse to one observation beside "
        f"{MIN_PATH_SAMPLE} independent ones; got n={path['n']}")


def test_windows_spaced_exactly_at_the_hold_boundary_do_not_overlap():
    """Touching, not overlapping. A window is `[start, end)`, so a lesson that
    starts exactly when the previous one ends is a new trial, not the same
    one -- the sweep must not refuse evidence it does not actually share."""
    first = _lesson("a", NOW)
    second = _lesson("b", NOW + dt.timedelta(seconds=HOLD_S))
    path = _run([first, second]).path_performance["opening_drive"]
    assert path["n"] == 2, "back-to-back, non-overlapping windows were merged"


def test_wins_are_counted_over_the_same_independent_subset_as_n():
    """`wins` and `n` must describe the SAME sample, or the Wilson bound and
    `win_rate` are computed against a mismatched pair. Four of the five
    concurrent lots below are losers and one is a winner; only the FIRST
    lesson in sweep order (deterministic: sorted by end then start) is kept,
    and it is the winner, so the independent sample must read 1 win of 1."""
    rows = [_lesson(f"d{i}", NOW, right=(i == 0)) for i in range(5)]
    path = _run(rows).path_performance["opening_drive"]
    assert path["n"] == 1
    assert path["wins"] == 1, (
        "the independent subset's win count disagreed with its own n")
