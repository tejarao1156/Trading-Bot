"""Tiers were never blended in one arm of the calibrator, and blended in three.

`calibrate` grades each evidence path through `grade_paths`, which tiers every
lesson by venue and sets aside the simulator, split-venue round trips and
lessons nobody can place. The source-weight, event-class and band-floor arms in
the same function looped over `usable` -- every usable lesson, whatever its
tier. So thirty losing lessons from a venue that was its own counterparty
produced ``path_performance == {}`` beside ``band:strong: raised from 0.90 to
0.95 on 30 observations``, turned ``is_learning`` True on the dashboard, and
would have moved a live source weight through `set_learned_reliability` had a
source name ever matched.

Each test is named after the way that went wrong. The last group proves the
fix refuses nothing it should keep: live-venue lessons still move every arm,
and a writer defect in an untiered lesson is still refused out loud.
"""
import datetime as dt

from tbot.learning.calibration import (
    MIN_BAND_SAMPLE,
    MIN_CLASS_SAMPLE,
    MIN_SOURCE_SAMPLE,
    calibrate,
)
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 9, 22, 20, 0, tzinfo=dt.UTC)
BANDS = {"none": 0.0, "watch": 0.40, "lean": 0.60, "act": 0.75, "strong": 0.90}
SOURCES = {"cnbc": 0.75}
CLASSES = {"RECALL": "down"}
N = max(MIN_BAND_SAMPLE, MIN_CLASS_SAMPLE, MIN_SOURCE_SAMPLE)


def _lesson(i, *, venue, right=False):
    # Spaced two hours apart so every lesson is its own window: this file is
    # about tiers, not about concurrency.
    return Reflection(
        decision_id=f"d{i}",
        resolved_at=NOW - dt.timedelta(hours=2 * i),
        direction="down", event_class="RECALL", sources=("cnbc",),
        outcome=Outcome(realised_pnl=100.0 if right else -100.0, friction=4.0,
                        fees=0.1, holding_s=3600.0),
        lesson="", venue=venue, carried_by="news")


def _run(rows, **kw):
    return calibrate(
        rows, prior_band_floors=BANDS, prior_source_weights=SOURCES,
        prior_class_direction=CLASSES, now=NOW,
        confidence_of={r.decision_id: 0.95 for r in rows}, **kw)


def _learned_keys(cal):
    return sorted(a.key for a in cal.adjustments)


# --------------------------------------------------------------- the defect
def test_the_simulator_raised_a_band_floor_the_path_record_excluded():
    """The measured case: 30 simulator losers, no path record, a raised floor."""
    cal = _run([_lesson(i, venue="simulator") for i in range(N)])
    assert cal.path_performance == {}, "fixture: the path arm must exclude these"
    assert cal.band_floors == BANDS, (
        f"a band floor moved on simulator evidence: {cal.band_floors}")
    assert not [k for k in _learned_keys(cal) if k.startswith("band:")]


def test_the_simulator_moved_a_source_weight():
    cal = _run([_lesson(i, venue="paper_sim") for i in range(N)])
    assert cal.source_weights == SOURCES, (
        f"a source weight moved on simulator evidence: {cal.source_weights}")
    assert not [k for k in _learned_keys(cal) if k.startswith("source:")]


def test_the_simulator_overturned_an_event_class_direction():
    cal = _run([_lesson(i, venue="simulator") for i in range(N)])
    assert cal.class_direction == CLASSES, (
        f"a class prior was overturned on simulator evidence: "
        f"{cal.class_direction}")


def test_simulator_evidence_alone_reads_as_learning():
    """`is_learning` drives the dashboard's 'the bot is learning' claim."""
    cal = _run([_lesson(i, venue="simulator") for i in range(N)])
    assert not cal.is_learning, (
        f"simulator-only evidence reported as learning: {_learned_keys(cal)}")


def test_a_lesson_the_ledger_tiers_simulated_moved_the_band_floor():
    """Untiered in the lesson file, tiered `simulated` by the ledger.

    The shape `withhold_cross_venue` and pre-`Reflection.venue` lessons take:
    no venue on the lesson, so only the ledger can say what it was.
    """
    rows = [_lesson(i, venue=None) for i in range(N)]
    cal = _run(rows, venue_of={},
               ledger_tier_of={r.decision_id: "simulated" for r in rows})
    assert cal.band_floors == BANDS
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES
    assert not cal.is_learning


def test_a_lesson_the_ledger_has_no_round_trip_for_moved_the_band_floor():
    """Asked the ledger, and it has nothing: unknown is not the live tier."""
    rows = [_lesson(i, venue=None) for i in range(N)]
    cal = _run(rows, venue_of={}, ledger_tier_of={})
    assert cal.band_floors == BANDS
    assert cal.source_weights == SOURCES
    assert cal.class_direction == CLASSES


def test_a_split_venue_round_trip_moved_a_band_floor():
    """The largest withheld bucket on the live record, and it had no test.

    A round trip whose two halves execute at two different venues cannot
    yield ONE venue -- `RoundTrip.venue` renders `"a->b"` for a split fill,
    which is not a venue name in `SIMULATED_VENUES` or out of it. No venue on
    the lesson (`venue_of` carries no entry for it) and the ledger's OWN tier
    is `recorded`, never `simulated`: `_classify` files that as
    `SET_ASIDE_SPLIT_VENUE`, evidence about neither venue.

    Read-only live replay, 2026-09-22: 6 of the live record's withheld
    lessons are exactly this bucket -- the `withhold_cross_venue` phantom-close
    lots -- against 3 `set_aside_no_fills` and 1 `set_aside_simulated`. It is
    the largest withheld bucket, and mutating `calibrate`'s ``learns_from`` to
    include ``SET_ASIDE_SPLIT_VENUE`` passed every OTHER calibration test in
    this repo: none of them builds a lesson with no venue at either store
    while the ledger's own tier is non-simulated. This one does.
    """
    rows = [_lesson(i, venue=None) for i in range(N)]
    cal = _run(rows, venue_of={},
               ledger_tier_of={r.decision_id: "recorded" for r in rows})
    assert cal.band_floors == BANDS, (
        f"a band floor moved on split-venue evidence: {cal.band_floors}")
    assert cal.source_weights == SOURCES, (
        f"a source weight moved on split-venue evidence: {cal.source_weights}")
    assert cal.class_direction == CLASSES, (
        f"a class prior was overturned on split-venue evidence: "
        f"{cal.class_direction}")
    assert not cal.is_learning, (
        f"split-venue evidence alone reported as learning: "
        f"{_learned_keys(cal)}")


def test_the_simulator_diluted_a_live_band_below_its_floor_decision():
    """Mixed: 30 live winners, 40 simulator losers in the same band.

    Blended, the band reads 30/70 = 43% and its floor is RAISED; on the live
    tier alone it reads 100% and the floor is LOWERED. The simulator decided
    the direction the threshold moved.
    """
    live = [_lesson(i, venue="webull", right=True) for i in range(30)]
    sim = [_lesson(100 + i, venue="simulator") for i in range(40)]
    cal = _run(live + sim)
    assert cal.band_floors["strong"] < BANDS["strong"], (
        f"live evidence says lower the floor; got {cal.band_floors['strong']}")


# ------------------------------------------- requirement zero, both directions
def test_live_venue_lessons_still_move_every_arm():
    """The fix must not stop the calibrator learning from the tier it grades."""
    cal = _run([_lesson(i, venue="webull") for i in range(N)])
    keys = _learned_keys(cal)
    assert "band:strong" in keys and cal.band_floors["strong"] > 0.90
    assert "source:cnbc" in keys and cal.source_weights["cnbc"] < 0.75
    assert "class:RECALL" in keys and cal.class_direction["RECALL"] == "unclear"


def test_a_lesson_the_ledger_recovers_as_live_still_teaches():
    """venue=None in the file, `webull` in the ledger: that IS the live tier."""
    rows = [_lesson(i, venue=None) for i in range(N)]
    cal = _run(rows, venue_of={r.decision_id: "webull" for r in rows},
               ledger_tier_of={r.decision_id: "recorded" for r in rows})
    keys = _learned_keys(cal)
    assert {"band:strong", "source:cnbc", "class:RECALL"} <= set(keys)


def test_a_writer_defect_in_an_untiered_lesson_is_still_refused_out_loud():
    """The refusal is a diagnostic about the WRITER, not a measurement.

    A factor name filed as a source is a defect wherever the lesson executed,
    so tiering must not hide it.
    """
    rows = [Reflection(
        decision_id=f"f{i}", resolved_at=NOW - dt.timedelta(hours=2 * i),
        direction="up", event_class="X", sources=("flow",),
        outcome=Outcome(realised_pnl=1.0, friction=1.0, fees=0.1,
                        holding_s=60.0),
        lesson="", venue="simulator", carried_by="news") for i in range(N)]
    cal = _run(rows)
    assert cal.refused_sources == {"flow": N}
