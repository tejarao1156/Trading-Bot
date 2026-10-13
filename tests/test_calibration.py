"""Adaptive calibration: learns from outcomes, refuses to learn from noise."""
import datetime as dt

from tbot.learning.calibration import (
    MIN_BAND_SAMPLE,
    MIN_CLASS_SAMPLE,
    MIN_SOURCE_SAMPLE,
    Calibration,
    calibrate,
)
from tbot.learning.reflection import Outcome, Reflection

NOW = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)

PRIOR_BANDS = {"none": 0.0, "watch": 0.40, "lean": 0.60, "act": 0.75, "strong": 0.90}
PRIOR_SOURCES = {"cnbc": 0.75, "stocktwits": 0.20, "sec_edgar": 1.00}
PRIOR_CLASSES = {"RECALL": "down", "DELIVERIES": "up"}


def reflection(i, *, right=True, source="cnbc", event="RECALL", impaired=False):
    pnl = 100.0 if right else -100.0
    # One window each, two holds apart: the source, class and band arms count
    # INDEPENDENT windows, and thirty lots at one instant are one observation.
    return Reflection(
        decision_id=f"d{i}", resolved_at=NOW - dt.timedelta(hours=2 * i),
        direction="down", event_class=event, sources=(source,),
        outcome=Outcome(realised_pnl=pnl, friction=10.0, fees=0.1, holding_s=3600),
        lesson="", impaired=impaired,
    )


def run(reflections, **kw):
    return calibrate(
        reflections,
        prior_band_floors=PRIOR_BANDS,
        prior_source_weights=PRIOR_SOURCES,
        prior_class_direction=PRIOR_CLASSES,
        now=NOW,
        **kw,
    )


# ------------------------------------------------------------ the sample floor
def test_every_sample_floor_is_the_thirty_the_rules_state():
    """EC: two of the five floors were 20 while the stated minimum is 30.

    "Nothing adapts below its sample floor. Thirty observations minimum, and a
    statistic below it is reported as insufficient, never as a finding." Bands,
    classes and evidence paths honoured that; source weights and the repricer's
    fill error did not, so the two cells that reach furthest into live behaviour
    -- what a headline is worth, and how wide the repricer's band is -- were the
    two allowed to move on a third less evidence than everything else.

    Separating a 55% hit rate from 50% needs hundreds of observations. At 20 the
    95% interval on a coin still spans roughly 27% to 73%, so a source could be
    downweighted by a run that is indistinguishable from chance.
    """
    from tbot.learning.calibration import (
        MIN_FILL_SAMPLE,
        MIN_PATH_SAMPLE,
    )
    floors = {
        "band": MIN_BAND_SAMPLE, "class": MIN_CLASS_SAMPLE,
        "source": MIN_SOURCE_SAMPLE, "fill": MIN_FILL_SAMPLE,
        "path": MIN_PATH_SAMPLE,
    }
    assert set(floors.values()) == {30}, floors


def test_twenty_five_observations_do_not_move_a_source_weight():
    """The behaviour the floor exists to produce, not just the constant."""
    cal = run([reflection(i, right=False, source="cnbc") for i in range(25)])
    assert cal.source_weights["cnbc"] == PRIOR_SOURCES["cnbc"]
    assert not cal.is_learning


def test_twenty_five_fills_do_not_move_the_repricer_band():
    cal = run([], fill_errors=[0.05] * 25)
    assert cal.model_error_abs is None


# --------------------------------------------------------- refusing to learn
def test_nothing_adapts_without_evidence():
    cal = run([])
    assert not cal.is_learning
    assert cal.band_floors == PRIOR_BANDS
    assert "all thresholds at their priors" in cal.summary()


def test_a_source_below_the_sample_floor_is_left_alone():
    """Adjusting on six observations is chasing noise, not learning."""
    cal = run([reflection(i, right=False) for i in range(MIN_SOURCE_SAMPLE - 1)])
    assert cal.source_weights["cnbc"] == PRIOR_SOURCES["cnbc"]


def test_an_event_class_below_the_floor_keeps_its_prior():
    cal = run([reflection(i, right=False) for i in range(MIN_CLASS_SAMPLE - 1)])
    assert cal.class_direction["RECALL"] == "down"


def test_impaired_outcomes_do_not_count_toward_a_sample():
    """An outage must never be mistaken for evidence about the market."""
    cal = run([reflection(i, right=False, impaired=True) for i in range(100)])
    assert not cal.is_learning
    assert cal.observations == 0


# ------------------------------------------------------------- source weights
def test_a_source_that_keeps_being_wrong_is_downweighted():
    cal = run([reflection(i, right=False, source="cnbc")
               for i in range(MIN_SOURCE_SAMPLE)])
    assert cal.source_weights["cnbc"] < PRIOR_SOURCES["cnbc"]
    assert any("source:cnbc" in a.key for a in cal.adjustments)


def test_a_source_that_keeps_being_right_is_upweighted():
    cal = run([reflection(i, right=True, source="stocktwits")
               for i in range(MIN_SOURCE_SAMPLE)])
    assert cal.source_weights["stocktwits"] > PRIOR_SOURCES["stocktwits"]


def test_learning_moves_only_part_way_toward_the_evidence():
    """One unusual month must not erase a reputation built over years."""
    cal = run([reflection(i, right=False, source="sec_edgar")
               for i in range(MIN_SOURCE_SAMPLE)])
    learned = cal.source_weights["sec_edgar"]
    assert learned < 1.00
    assert learned > 0.50, "a single bad run cannot destroy a tier-one prior"


def test_weights_stay_inside_valid_bounds():
    cal = run([reflection(i, right=False, source="stocktwits")
               for i in range(200)])
    assert cal.source_weights["stocktwits"] != PRIOR_SOURCES["stocktwits"], (
        "fixture: 200 independent windows must move the weight, or the bounds "
        "below are checked on the untouched prior")
    assert 0.0 < cal.source_weights["stocktwits"] <= 1.0


# ---------------------------------------------------------- class directions
def test_a_prior_direction_that_keeps_failing_yields_to_the_record():
    cal = run([reflection(i, right=False, event="RECALL")
               for i in range(MIN_CLASS_SAMPLE)])
    assert cal.class_direction["RECALL"] == "unclear"
    assert any("class:RECALL" in a.key for a in cal.adjustments)


def test_a_prior_that_holds_up_is_left_alone():
    cal = run([reflection(i, right=True, event="RECALL")
               for i in range(MIN_CLASS_SAMPLE)])
    assert cal.class_direction["RECALL"] == "down"


# ------------------------------------------------------------ band thresholds
def test_a_band_that_underperforms_demands_more_confidence():
    rows = [reflection(i, right=False) for i in range(MIN_BAND_SAMPLE)]
    conf = {r.decision_id: 0.80 for r in rows}
    cal = run(rows, confidence_of=conf)
    assert cal.band_floors["act"] > PRIOR_BANDS["act"]


def test_a_band_that_outperforms_becomes_easier_to_reach():
    rows = [reflection(i, right=True) for i in range(MIN_BAND_SAMPLE)]
    conf = {r.decision_id: 0.80 for r in rows}
    cal = run(rows, confidence_of=conf)
    assert cal.band_floors["act"] < PRIOR_BANDS["act"]


def test_a_band_performing_as_expected_is_not_touched():
    # 4 wins in every 7 is about 57%, inside the leave-alone zone of 50-65%.
    rows = [reflection(i, right=(i % 7) < 4) for i in range(MIN_BAND_SAMPLE * 2)]
    conf = {r.decision_id: 0.80 for r in rows}
    cal = run(rows, confidence_of=conf)
    assert cal.band_floors["act"] == PRIOR_BANDS["act"]


def test_bands_are_skipped_entirely_without_confidence_data():
    """Guessing which band a trade belonged to would corrupt the calibration."""
    cal = run([reflection(i, right=False) for i in range(MIN_BAND_SAMPLE)])
    assert cal.band_floors == PRIOR_BANDS


# ------------------------------------------------------------- pricing error
def test_the_repricer_band_narrows_as_fills_accumulate():
    cal = run([], fill_errors=[0.05] * 30)
    assert cal.model_error_abs is not None
    assert cal.model_error_abs < 0.20


def test_too_few_fills_leave_the_pricing_default_alone():
    cal = run([], fill_errors=[0.05] * 5)
    assert cal.model_error_abs is None


# -------------------------------------------------------------- persistence
def test_learning_survives_a_restart(tmp_path):
    cal = run([reflection(i, right=False) for i in range(MIN_SOURCE_SAMPLE)])
    assert cal.adjustments, (
        "fixture: thirty independent windows must learn something, or the "
        "round trip below proves nothing")
    path = tmp_path / "calibration.json"
    cal.save(path)
    loaded = Calibration.load(path)
    assert loaded.source_weights["cnbc"] == cal.source_weights["cnbc"]
    assert len(loaded.adjustments) == len(cal.adjustments)


def test_the_per_path_record_is_not_thrown_away_by_the_save(tmp_path):
    """EC: `path_performance` was computed every cycle and never persisted.

    It is the record that pays for allowing two evidence routes to reach the
    action threshold -- two chances at one bar roughly doubles the
    false-positive rate, and the only honest answer is to grade the routes
    separately so a route that does not work can be stopped. Computing it and
    dropping it means it can never be compared with the previous cycle and a
    restart loses it outright, which is the same as never having graded them.
    """
    rows = [
        Reflection(decision_id=f"c{i}", resolved_at=NOW, direction="up",
                   event_class="STRUCTURAL", sources=("cboe",),
                   outcome=Outcome(realised_pnl=-40.0, friction=8.0, fees=0.5,
                                   holding_s=3600.0, benchmark_move=-0.01),
                   lesson="", carried_by="chart", venue="webull")
        for i in range(31)
    ]
    cal = run(rows)
    # All 31 lots share one resolved_at/holding_s, so they are one
    # overlapping window, not 31 independent ones -- `lots` is the raw tiered
    # count this test is actually about; `n` (independent windows) is a
    # different question, covered by
    # `tests/test_a_paths_n_counts_independent_windows_not_lots.py`.
    assert cal.path_performance["chart"]["lots"] == 31

    path = tmp_path / "calibration.json"
    cal.save(path)
    loaded = Calibration.load(path)
    assert loaded.path_performance == cal.path_performance


def test_a_missing_file_loads_as_empty(tmp_path):
    assert not Calibration.load(tmp_path / "nope.json").is_learning


def test_a_corrupt_file_loads_as_empty_rather_than_raising(tmp_path):
    path = tmp_path / "bad.json"
    path.write_text("not json")
    assert not Calibration.load(path).is_learning


# ------------------------------------------------------------- explanation
def test_every_adjustment_carries_its_evidence():
    cal = run([reflection(i, right=False) for i in range(MIN_SOURCE_SAMPLE)])
    assert cal.adjustments, (
        "fixture: thirty independent windows must learn something, or the "
        "loop below checks nothing")
    for a in cal.adjustments:
        assert a.sample >= MIN_SOURCE_SAMPLE
        assert a.reason
        assert "observations" in a.describe()
