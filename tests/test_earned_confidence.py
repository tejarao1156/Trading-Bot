"""A strategy acts on what its own record has earned, not on a constant.

Measured 2026-09-17, after six resolved lessons: `adjustments: []`,
`class_direction: {}`, every band floor at its prior, and `path_performance` --
which grades each strategy separately and computes a Wilson interval -- read by
NOBODY. The one strategy that trades acted on OPENING_DRIVE_CONFIDENCE = 0.55,
a constant, having lost every one of its three real-venue trades.
"""
from __future__ import annotations

import pytest

from tbot.learning.earned import earned_confidence
from tbot.learning.evidence import MIN_INDEPENDENT

PRIOR = 0.55
BE = 0.70


def test_below_the_floor_it_keeps_its_prior_and_keeps_trading():
    """The deadlock this avoids, and it is the whole design decision.

    A strategy capped to nothing below the sample floor can never reach the
    floor: it would stop trading, stop generating outcomes, and sit at its
    current count for ever. The floor is where ADAPTATION begins, not where
    trading begins -- the operator's stated purpose is to learn by trading.
    """
    e = earned_confidence("drive", PRIOR, {"n": 6, "wins": 2}, break_even=BE)
    assert e.confidence == PRIOR
    assert e.adapted is False
    assert "6 of 30" in e.reason
    assert not e.demoted


def test_a_strategy_that_has_never_traded_acts_on_its_prior():
    for perf in (None, {}, {"n": 0, "wins": 0}):
        e = earned_confidence("drive", PRIOR, perf, break_even=BE)
        assert e.confidence == PRIOR and e.adapted is False


def test_a_losing_record_past_the_floor_is_demoted():
    """The behaviour that did not exist: losing changes what it believes.

    Three of three real-venue trades lost, at a mean of -45% of cost. Under the
    old constant that changed nothing at all.
    """
    e = earned_confidence("drive", PRIOR, {"n": 40, "wins": 8}, break_even=BE)
    assert e.adapted is True
    assert e.demoted is True
    assert e.confidence < PRIOR
    assert e.n == 40


def test_a_winning_record_raises_it_toward_the_LOWER_bound_not_the_rate():
    """Never the observed rate.

    Each of this project's three false edges reported an observed rate: a
    credit spread that was 70% sample drift, "81.6% accurate" against a 62%
    base rate, and z=5.36 from 344 overlapping windows that were 15.
    """
    e = earned_confidence("drive", PRIOR, {"n": 200, "wins": 170},
                          break_even=BE, base_rate=0.50)
    observed = 170 / 200
    assert e.adapted is True
    assert e.confidence > PRIOR, "a strong record did not raise confidence"
    assert e.lower_bound is not None
    assert e.confidence <= e.lower_bound + 1e-9
    assert e.confidence < observed, \
        "confidence reached the observed rate; it must stop at the lower bound"


def test_it_never_exceeds_the_ceiling():
    e = earned_confidence("drive", PRIOR, {"n": 5000, "wins": 4900},
                          break_even=BE, base_rate=0.50, ceiling=0.95)
    assert e.confidence <= 0.95


def test_beating_the_base_rate_is_not_enough_it_must_pay_for_itself():
    """A real edge that does not clear the toll is still demoted.

    Break-even on the best contract affordable at this float is 70.0%,
    measured -- not 50%. A 60% strategy beats a coin flip and still loses money.
    """
    e = earned_confidence("drive", PRIOR, {"n": 300, "wins": 180},
                          break_even=0.70, base_rate=0.50)
    assert pytest.approx(0.60) == 180 / 300
    assert e.demoted is True, "a 60% strategy cleared a 70% break-even"


def test_a_malformed_record_leaves_it_on_the_prior():
    """Never raises, and never reads garbage as a finding."""
    for perf in ({"n": "lots", "wins": 2}, {"n": None, "wins": None},
                 {"wins": 3}):
        e = earned_confidence("drive", PRIOR, perf, break_even=BE)
        assert e.confidence == PRIOR
        assert e.adapted is False


def test_the_reason_always_names_the_path_and_the_count():
    for perf in ({"n": 6, "wins": 2}, {"n": 40, "wins": 8}, None):
        e = earned_confidence("opening_drive", PRIOR, perf, break_even=BE)
        assert "opening_drive" in e.reason
        assert len(e.reason) > 25


def test_the_floor_is_the_evidence_gate_s_floor_not_a_second_number():
    """One definition of "enough", shared, so the two cannot drift apart."""
    just_under = earned_confidence("d", PRIOR, {"n": MIN_INDEPENDENT - 1, "wins": 20},
                                   break_even=BE)
    at_floor = earned_confidence("d", PRIOR, {"n": MIN_INDEPENDENT, "wins": 20},
                                 break_even=BE)
    assert just_under.adapted is False
    assert at_floor.adapted is True


def test_the_drive_is_actually_wired_to_this():
    """Built and never called is this repository's signature defect, found five
    times in one day. `path_performance` was computed and read by nobody."""
    import inspect

    from tbot import app

    src = inspect.getsource(app)
    assert "earned_confidence(" in src, "the drive does not call earned_confidence"
    i = src.index("earned = earned_confidence(")
    body = src[i:i + 500]
    assert "path_performance" in body, \
        "earned_confidence is called without the strategy's graded record"
