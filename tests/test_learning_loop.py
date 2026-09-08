"""Closing the loop: a trade becomes a lesson, and a lesson changes behaviour.

Before this existed, `ReflectionLog` had no writer and `calibrate` had no
caller. Every test here guards a way that loop can silently reopen.
"""
import datetime as dt

import pytest

from tbot.learning.loop import LearningLoop

NOW = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)
SYM = "TSLA260918P00350000"


def loop(**kw):
    return LearningLoop(horizon_min=60, **kw)


def record(lp, did="d1", *, conf=0.85, price=1.20, spot=356.0, level="L4",
           cls="recall", at=NOW):
    return lp.record(decision_id=did, now=at, occ_symbol=SYM, direction="down",
                     confidence=conf, event_class=cls, sources=("cnbc", "sec_edgar"),
                     level=level, entry_price=price, spot=spot)


# -------------------------------------------------------------------- record
def test_a_belief_is_recorded_before_the_outcome_is_known():
    """The whole point. A belief reconstructed afterwards is not evidence."""
    lp = loop()
    assert record(lp)
    assert len(lp.reflections.pending) == 1
    assert lp.reflections.pending["d1"].confidence == 0.85


def test_recording_the_same_decision_twice_counts_it_once():
    """A retried cycle must not double-count one trade as two data points."""
    lp = loop()
    record(lp)
    assert record(lp) is False
    assert len(lp.reflections.pending) == 1


# -------------------------------------------------------------------- settle
def test_a_decision_is_not_judged_before_its_window_elapses():
    """Judging early turns a lucky first minute into a permanent lesson."""
    lp = loop()
    record(lp)
    assert lp.settle(NOW + dt.timedelta(minutes=59),
                     marks={SYM: 5.0}, spot=356.0) == []
    assert len(lp.reflections.pending) == 1


def test_a_matured_decision_is_judged_against_what_happened():
    lp = loop()
    record(lp, price=1.20)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    assert len(out) == 1
    assert out[0].outcome.realised_pnl == pytest.approx(100.0)   # ($2.20-$1.20) x 100


def test_a_losing_trade_is_recorded_as_a_loss():
    lp = loop()
    record(lp, price=1.20)
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.40}, spot=362.0)
    assert out[0].outcome.realised_pnl == pytest.approx(-80.0)
    assert not out[0].outcome.was_right_directionally


def test_a_decision_with_no_mark_is_left_pending_rather_than_guessed():
    lp = loop()
    record(lp)
    assert lp.settle(NOW + dt.timedelta(minutes=61), marks={}, spot=356.0) == []
    assert len(lp.reflections.pending) == 1


def test_a_trade_made_while_degraded_is_recorded_but_not_learned_from():
    """Losing on stale data teaches about the plumbing, not the market."""
    lp = loop()
    record(lp, level="L2")
    out = lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.4}, spot=362.0)
    assert out[0].impaired
    assert not out[0].usable_for_learning
    assert lp.summary()["usable"] == 0


# ----------------------------------------------------------------- precedent
def test_the_realised_move_is_added_to_the_precedent_book():
    """The bot must add to the history it consults, not only read it."""
    lp = loop()
    record(lp, spot=350.0)
    assert lp.precedent.classes() == []
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert "recall" in lp.precedent.classes()
    obs = lp.precedent.observations[0]
    assert obs.move == pytest.approx(0.02)     # 350 -> 357
    assert obs.observed, "a live outcome, not a labelled prior"


# --------------------------------------------------------------- calibration
def test_nothing_is_calibrated_from_a_sample_too_small_to_mean_anything():
    """Three trades is not evidence, and the loop must not pretend otherwise."""
    lp = loop()
    for i in range(3):
        record(lp, did=f"d{i}")
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 0.4}, spot=362.0)
    cal = lp.recalibrate(NOW, band_floors={"act": 0.75},
                         source_weights={"cnbc": 0.8}, class_direction={})
    assert cal is not None
    assert not cal.is_learning, "it must not adjust on three observations"
    assert cal.band_floors["act"] == 0.75


def test_calibration_is_skipped_entirely_with_no_resolved_outcomes():
    assert loop().recalibrate(NOW, band_floors={}, source_weights={},
                              class_direction={}) is None


# ---------------------------------------------------------------- durability
def test_lessons_survive_a_restart(tmp_path):
    """A restart that forgets is the same as never having learned."""
    path = tmp_path / "lessons.json"
    lp = loop(path=path)
    record(lp, spot=350.0)
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.0}, spot=357.0)
    assert lp.save()

    fresh = loop(path=path)
    assert fresh.load() == 1
    assert len(fresh.reflections.resolved) == 1
    assert "recall" in fresh.precedent.classes()


def test_a_damaged_lesson_file_starts_empty_rather_than_crashing(tmp_path):
    path = tmp_path / "lessons.json"
    path.write_text("{ truncated")
    assert loop(path=path).load() == 0


def test_no_lesson_file_yet_is_not_an_error(tmp_path):
    assert loop(path=tmp_path / "absent.json").load() == 0


# -------------------------------------------------------------------- summary
def test_the_summary_reports_the_hit_rate_it_has_earned():
    lp = loop()
    record(lp, did="win")
    record(lp, did="loss")
    lp.settle(NOW + dt.timedelta(minutes=61), marks={SYM: 2.20}, spot=360.0)
    s = lp.summary()
    assert s["resolved"] == 2 and s["usable"] == 2
    assert s["hit_rate"] == 1.0                 # both marked at the same price
    assert s["classes_learned"] == 1


def test_the_summary_reports_no_hit_rate_before_any_outcome():
    """A statistic with no sample behind it is worse than none."""
    assert loop().summary()["hit_rate"] is None
