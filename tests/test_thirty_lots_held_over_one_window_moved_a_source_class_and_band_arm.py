"""Thirty lots held over ONE window moved a source weight, a class prior and a band.

``calibrate`` grades each evidence path on its INDEPENDENT windows
(:func:`tbot.learning.calibration._independent`, the interval-scheduling sweep
over ``[resolved_at - holding_s, resolved_at)``): five ``opening_drive`` lots
opened one day and settled together are one trial of the strategy, not five.
The source, event-class and band arms in the same function gated on
``len(rows)`` -- the count of LOTS -- so thirty lots held together cleared the
thirty-observation floor on one observation.

CLAUDE.md section 5: "Nothing adapts below its sample floor. Thirty
observations minimum, and a statistic below it is reported as insufficient,
never as a finding." An observation is an independent one. As built, one
unlucky window of thirty concurrent lots could

* lower a news source's learned reliability, which reaches scoring through
  ``set_learned_reliability``;
* overturn an event class's direction prior; and
* move a confidence-band floor, which reaches the dashboard reading and the
  promotion hash -- in EITHER direction, so one lucky window of winners
  LOOSENED a floor, the more dangerous way.

The first group below is the mistake, one arm at a time and all three at once.
The second is the boundary: 29 independent windows are insufficient however
many lots sit on top of them, and 30 are enough. The third is what must not
change: every output where the independent count had already met the floor is
byte-for-byte what it was, which includes the rate and the ``sample`` an
adjustment reports staying counted over LOTS. That is the instruction this
change was built to, and it is a stated residual -- a rate over the independent
subset is a separate decision, not part of this one.
"""
import dataclasses
import datetime as dt
import random

import pytest

from tbot.learning import calibration as cal_mod
from tbot.learning.calibration import (
    MIN_BAND_SAMPLE,
    MIN_CLASS_SAMPLE,
    MIN_SOURCE_SAMPLE,
    Adjustment,
    calibrate,
)
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 10, 9, 20, 0, tzinfo=dt.UTC)
HOLD_S = 3600.0
N = MIN_SOURCE_SAMPLE

BANDS = {"none": 0.0, "watch": 0.40, "lean": 0.60, "act": 0.75, "strong": 0.90}
SOURCES = {"cnbc": 0.75, "stocktwits": 0.20}
CLASSES = {"RECALL": "down", "DELIVERIES": "up"}
BAND_OF = {0.95: "strong", 0.80: "act", 0.65: "lean"}


def _lot(i, *, resolved_at, right, source="cnbc", event="RECALL",
         venue="webull", carried_by="news", holding_s=HOLD_S):
    return Reflection(
        decision_id=f"d{i}", resolved_at=resolved_at, direction="down",
        event_class=event, sources=(source,),
        outcome=Outcome(realised_pnl=100.0 if right else -100.0, friction=4.0,
                        fees=0.1, holding_s=holding_s),
        lesson="", venue=venue, carried_by=carried_by)


def _own_window(k):
    """The end of the ``k``-th window. Two holds apart, so none touch."""
    return NOW + dt.timedelta(seconds=2 * HOLD_S * k)


def _one_window(n, *, right, **kw):
    """``n`` lots opened separately and settled together: ONE observation."""
    return [_lot(i, resolved_at=NOW, right=right, **kw) for i in range(n)]


def _independent_windows(n, *, right, **kw):
    """``n`` lots, every one of them its own window."""
    return [_lot(i, resolved_at=_own_window(i), right=right, **kw)
            for i in range(n)]


def _run(lots, *, confidence=0.95, confidence_of=None, **kw):
    if confidence_of is None:
        confidence_of = {r.decision_id: confidence for r in lots}
    return calibrate(
        lots, prior_band_floors=BANDS, prior_source_weights=SOURCES,
        prior_class_direction=CLASSES, now=NOW, confidence_of=confidence_of,
        **kw)


def _keys(cal):
    return sorted(a.key for a in cal.adjustments)


def test_the_fixture_floors_are_the_one_thirty():
    assert MIN_SOURCE_SAMPLE == MIN_CLASS_SAMPLE == MIN_BAND_SAMPLE == 30


# ====================================================== the mistake, by arm
def test_thirty_lots_held_over_one_window_moved_a_source_class_and_band_arm():
    """All three arms at once, on the shape the path arm already refuses.

    Thirty losers settled together. `len(rows)` is 30 and clears every floor;
    the independent count is 1. The path arm reports `insufficient` on this
    very record, so the calibration was internally inconsistent: one arm said
    "one observation" while three others acted on thirty.
    """
    lots = _one_window(N, right=False)
    assert len(lots) >= max(MIN_SOURCE_SAMPLE, MIN_CLASS_SAMPLE, MIN_BAND_SAMPLE)
    assert len(cal_mod._independent(lots)) == 1, "fixture: one window"

    cal = _run(lots)

    assert cal.path_performance["news"]["n"] == 1, "fixture: the path arm agrees"
    assert cal.path_performance["news"]["verdict"] == "insufficient"
    assert cal.source_weights == SOURCES, (
        f"a source weight moved on one observation: {cal.source_weights}")
    assert cal.class_direction == CLASSES, (
        f"a class prior was overturned on one observation: "
        f"{cal.class_direction}")
    assert cal.band_floors == BANDS, (
        f"a band floor moved on one observation: {cal.band_floors}")
    assert cal.adjustments == [], _keys(cal)
    assert not cal.is_learning


def test_thirty_lots_held_over_one_window_moved_a_source_class_and_band_arm_source_weight():
    """A downweight on a loss run, and an UPweight on a win run."""
    down = _run(_one_window(N, right=False, source="cnbc"))
    up = _run(_one_window(N, right=True, source="stocktwits"))
    assert down.source_weights["cnbc"] == SOURCES["cnbc"], (
        f"a source was downweighted on one window: {down.source_weights}")
    assert up.source_weights["stocktwits"] == SOURCES["stocktwits"], (
        f"a source was upweighted on one window: {up.source_weights}")
    assert not [k for k in _keys(down) + _keys(up) if k.startswith("source:")]


def test_thirty_lots_held_over_one_window_moved_a_source_class_and_band_arm_class_direction():
    cal = _run(_one_window(N, right=False, event="RECALL"))
    assert cal.class_direction["RECALL"] == "down", (
        f"a class prior was overturned on one window: {cal.class_direction}")
    assert not [k for k in _keys(cal) if k.startswith("class:")]


@pytest.mark.parametrize("right", [False, True], ids=["raised", "loosened"])
def test_thirty_lots_held_over_one_window_moved_a_source_class_and_band_arm_band_floor(right):
    """Both directions. A lucky window LOWERS a floor: the loosening one."""
    cal = _run(_one_window(N, right=right), confidence=0.95)
    assert cal.band_floors["strong"] == BANDS["strong"], (
        f"a band floor moved on one window ({'win' if right else 'loss'} "
        f"run): {cal.band_floors}")
    assert not [k for k in _keys(cal) if k.startswith("band:")]


def test_an_untiered_one_window_run_moved_the_arms_too():
    """`set_aside_unasked` -- no venue and no ledger -- is still learned from.

    It is the shape `tests/test_calibration.py` builds: a lesson written
    before `Reflection.venue` existed, handed to `calibrate` with no ledger.
    The gate has to cover the tier the arms DO learn from, not only GRADED.
    """
    lots = _one_window(N, right=False, venue=None)
    cal = _run(lots)
    assert cal.path_performance == {}, "fixture: untiered, so no path record"
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES
    assert cal.band_floors == BANDS
    assert cal.adjustments == []


def test_the_three_arms_read_the_one_independence_rule(monkeypatch):
    """No second copy of the rule.

    With the shared sweep forced to find nothing independent, thirty lots in
    thirty separate windows move NO arm; with it intact the same lots move
    all three. An arm gating on its own count would ignore the patch.
    """
    lots = _independent_windows(N, right=False)
    assert len(_keys(_run(lots))) == 3, "fixture: spaced lots move all three"

    monkeypatch.setattr(cal_mod, "_independent", lambda rows: [])
    cal = _run(lots)
    assert [k for k in _keys(cal)
            if k.split(":")[0] in ("source", "class", "band")] == [], (
        "an arm gated on something other than the shared independence sweep")
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES
    assert cal.band_floors == BANDS


# ===================================================== the boundary, counted
def test_twenty_nine_windows_under_many_lots_are_insufficient_not_a_finding():
    """49 lots, 29 windows. `len(rows)` clears 30; the independent count
    does not, and the prior stands."""
    spaced = _independent_windows(N - 1, right=False)
    stacked = [_lot(1000 + j, resolved_at=_own_window(0), right=False)
               for j in range(20)]
    lots = spaced + stacked
    assert len(lots) == 49
    assert len(cal_mod._independent(lots)) == N - 1, "fixture: 29 windows"

    cal = _run(lots)
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES
    assert cal.band_floors == BANDS
    assert cal.adjustments == []


def test_exactly_thirty_independent_windows_move_every_arm_as_before():
    """The counter-case. Nothing is refused that was ever allowed."""
    cal = _run(_independent_windows(N, right=False))

    # Worked by hand: 0.75 + (0.0 - 0.75) / 3 = 0.50; strong 0.90 + 0.05 = 0.95.
    assert cal.source_weights == {"cnbc": 0.5, "stocktwits": 0.20}
    assert cal.class_direction == {"RECALL": "unclear", "DELIVERIES": "up"}
    assert cal.band_floors == {**BANDS, "strong": 0.95}
    assert cal.adjustments == [
        Adjustment(key="source:cnbc", prior=0.75, learned=0.5, sample=N,
                   hit_rate=0.0,
                   reason="measured how often this source's news preceded a move"),
        Adjustment(key="class:RECALL", prior=1.0, learned=0.0, sample=N,
                   hit_rate=0.0,
                   reason="prior direction 'down' was right only 0% of the time"),
        Adjustment(key="band:strong", prior=0.90, learned=0.95, sample=N,
                   hit_rate=0.0,
                   reason="threshold moved to match the band's measured hit rate"),
    ]
    assert cal.is_learning


def test_a_winning_run_of_thirty_independent_windows_still_loosens_a_floor():
    cal = _run(_independent_windows(N, right=True), confidence=0.95)
    assert cal.band_floors["strong"] == 0.87     # 0.90 - 0.03
    assert cal.source_weights["cnbc"] == 0.833   # 0.75 + (1.0 - 0.75) / 3


# ============================ a lesson whose window cannot be placed in time
#
# The arms never read a timestamp, so they never raised on one. Counting
# windows sorts the lessons by `resolved_at`, and a naive datetime sorted
# against an aware one raises: one malformed row would stop every other lesson
# being calibrated (CLAUDE.md section 6, "a cycle never raises"). A lesson with
# no place on the timeline cannot be shown independent of anything, so it is
# not an observation here -- unknown is not evidence -- and it still counts in
# the arm's rate and reported sample exactly as it did. `venue=None` keeps these
# out of a path's graded tier: the path arm's own sweep is a separate matter.
NAIVE = dt.datetime(2026, 10, 9, 14, 0)
UNPLACEABLE = {
    "naive_resolved_at": {"resolved_at": NAIVE, "holding_s": HOLD_S},
    "nan_holding": {"resolved_at": NOW, "holding_s": float("nan")},
    "infinite_holding": {"resolved_at": NOW, "holding_s": float("inf")},
}


def _aware_untiered(n):
    return _independent_windows(n, right=False, venue=None)


@pytest.mark.parametrize("kind", sorted(UNPLACEABLE))
def test_a_lesson_whose_window_cannot_be_placed_never_stops_the_arms(kind):
    """30 placeable windows plus one stray: no raise, and the arms move as
    before -- the same adjustments, and the stray still in the rate and the
    sample (31), because only the GATE learned to count windows."""
    stray = _lot(9000, right=False, venue=None, **UNPLACEABLE[kind])
    cal = _run([*_aware_untiered(N), stray])

    assert cal.source_weights["cnbc"] == 0.5
    assert cal.class_direction["RECALL"] == "unclear"
    assert cal.band_floors["strong"] == 0.95
    assert [(a.key, a.sample, a.hit_rate) for a in cal.adjustments] == [
        ("source:cnbc", N + 1, 0.0), ("class:RECALL", N + 1, 0.0),
        ("band:strong", N + 1, 0.0)]


@pytest.mark.parametrize("kind", sorted(UNPLACEABLE))
def test_a_lesson_whose_window_cannot_be_placed_is_not_an_independent_window(
        kind):
    """29 placeable windows plus one stray is 30 LOTS and 29 observations."""
    stray = _lot(9000, right=False, venue=None, **UNPLACEABLE[kind])
    lots = [*_aware_untiered(N - 1), stray]
    assert len(lots) == N

    cal = _run(lots)
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES
    assert cal.band_floors == BANDS
    assert cal.adjustments == []


def test_thirty_lessons_none_of_whose_windows_can_be_placed_teach_nothing():
    lots = [_lot(i, resolved_at=NAIVE, right=False, venue=None)
            for i in range(N)]
    cal = _run(lots)
    assert cal.adjustments == []
    assert cal.source_weights == SOURCES
    assert cal.band_floors == BANDS


# ============================================= nothing else changed (differential)
def test_stacked_lots_beside_thirty_windows_are_reported_exactly_as_before():
    """Where the independent floor was met, the output is untouched.

    Thirty losing windows plus ten winners stacked on the first of them: 40
    lots, 30 independent. The rate (10 of 40 = 25%) and the reported sample
    (40) are still counted over LOTS, exactly as they were. Pinned on purpose:
    changing either is a different decision from this one, and it must be
    taken as one.

    This pins a decision recorded, not a fix: the gate counts independent
    windows, but the hit rate and the sample are still computed over lots.
    The follow-up row reads: "the hit rate and sample are computed over lots,
    not independent windows".
    """
    stacked = [_lot(2000 + j, resolved_at=_own_window(0), right=True)
               for j in range(10)]
    lots = _independent_windows(N, right=False) + stacked
    assert len(lots) == 40
    assert len(cal_mod._independent(lots)) == N, "fixture: 30 windows"

    cal = _run(lots)
    # 0.75 + (0.25 - 0.75) / 3 = 0.5833 -> 0.583
    assert cal.source_weights["cnbc"] == 0.583
    assert cal.class_direction["RECALL"] == "unclear"
    assert cal.band_floors["strong"] == 0.95
    assert [(a.key, a.sample, a.hit_rate) for a in cal.adjustments] == [
        ("source:cnbc", 40, 0.25), ("class:RECALL", 40, 0.25),
        ("band:strong", 40, 0.25)]


def _retimed(lots):
    """The same lots, each in a window of its own.

    The old gate counted lots and never read a timestamp, so
    ``calibrate(retimed(lots))`` IS what ``calibrate(lots)`` returned before
    the arms learned to count windows: the arms read nothing but the lots'
    sources, classes, confidences, outcomes and tiers, none of which moves.
    """
    return [dataclasses.replace(r, resolved_at=_own_window(i))
            for i, r in enumerate(lots)]


def _group(key, lots, confidence_of):
    kind, _, name = key.partition(":")
    if kind == "source":
        return [r for r in lots if name in r.sources]
    if kind == "class":
        return [r for r in lots if r.event_class == name]
    assert kind == "band", key
    return [r for r in lots if BAND_OF[confidence_of[r.decision_id]] == name]


def _family():
    """Seeded fixtures: spaced, stacked and mixed, wins and losses.

    Named after the shapes the repo's existing calibration tests build, then
    a seeded spread of record shapes so both sides of the floor are exercised.
    """
    out = []
    # `tests/test_calibration.py`: every lot at one instant, no venue, no
    # confidences. The shape that encoded the defect as the expected result.
    out.append(("test_calibration shape", _one_window(
        N, right=False, venue=None), {}))
    # `test_the_simulator_moved_a_band_floor...`: spaced two hours, one window
    # each. Already independent, so it must not move.
    spaced = [_lot(i, resolved_at=NOW - dt.timedelta(hours=2 * i), right=False)
              for i in range(N)]
    out.append(("spaced tier shape", spaced,
                {r.decision_id: 0.95 for r in spaced}))
    rng = random.Random(20261013)
    for k in range(60):
        n_windows = rng.randint(8, 75)
        p_win = rng.choice([0.1, 0.3, 0.5, 0.8, 0.95])
        sources = rng.choice([["cnbc"], ["cnbc", "stocktwits"]])
        events = rng.choice([["RECALL"], ["RECALL", "DELIVERIES"]])
        bands = rng.choice([[0.95], [0.95, 0.80], [0.95, 0.80, 0.65]])
        lots, conf, i = [], {}, 0
        for w in range(n_windows):
            for _ in range(rng.choice([1, 1, 1, 2, 4, 9])):
                lot = _lot(i, resolved_at=_own_window(w),
                           right=rng.random() < p_win,
                           source=rng.choice(sources), event=rng.choice(events),
                           venue=rng.choice(["webull", "webull", None]))
                conf[lot.decision_id] = rng.choice(bands)
                lots.append(lot)
                i += 1
        out.append((f"seed-{k}", lots, conf))
    return out


def test_every_adjustment_the_old_gate_made_is_made_or_withheld_by_independence():
    """The differential: the new arms against the lot-count arms.

    For every fixture, ``old`` is the calibration the lot-count gate gave
    (`_retimed`), and ``new`` is what the independent gate gives. Every old
    adjustment is either reproduced EXACTLY -- same key, prior, learned, sample,
    hit rate, reason -- because its group had 30 independent windows, or is
    absent because it did not. Nothing is added, nothing is altered, and the
    state dicts follow the adjustments. Counted at the end so a family that
    never crossed the floor, or never fell under it, cannot pass vacuously.
    """
    reproduced = withheld = 0
    for name, lots, conf in _family():
        new = _run(lots, confidence_of=conf)
        old = _run(_retimed(lots), confidence_of=conf)

        want = []
        for a in old.adjustments:
            assert not a.key.startswith("repricer:"), (name, a.key)
            group = _group(a.key, lots, conf)
            assert a.sample == len(group), (name, a.key, "fixture grouping")
            if len(cal_mod._independent(group)) >= N:
                want.append(a)
                reproduced += 1
            else:
                withheld += 1
        assert new.adjustments == want, (name, _keys(new), _keys(old))

        expected_sources = dict(SOURCES)
        expected_classes = dict(CLASSES)
        expected_bands = dict(BANDS)
        for a in want:
            kind, _, subject = a.key.partition(":")
            if kind == "source":
                expected_sources[subject] = a.learned
            elif kind == "class":
                expected_classes[subject] = "unclear"
            else:
                expected_bands[subject] = a.learned
        assert new.source_weights == expected_sources, name
        assert new.class_direction == expected_classes, name
        assert new.band_floors == expected_bands, name
        # Untouched by the gate.
        assert new.observations == old.observations, name
        assert new.refused_sources == old.refused_sources, name
        assert new.model_error_abs == old.model_error_abs, name

    assert reproduced >= 20, (
        f"the family never crossed the floor ({reproduced} reproduced); "
        f"the equality half of the differential was not exercised")
    assert withheld >= 20, (
        f"the family never fell under the floor ({withheld} withheld); "
        f"the defect half of the differential was not exercised")
