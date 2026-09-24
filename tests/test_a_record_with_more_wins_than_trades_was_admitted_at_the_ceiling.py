"""A record that cannot be true was acted on as if it were.

`earned_confidence`'s docstring promises "A malformed record leaves the
strategy on its prior". It checked only that `n` and `wins` parse as integers,
never that they agree with each other. Measured on the code before this fix:

    earned_confidence("x", 0.55, {"n": 30, "wins": 45}, break_even=0.70)
        -> confidence 0.95, adapted True,
           reason "lower bound 138.6% clears both ..."
    earned_confidence("x", 0.55, {"n": 30, "wins": -5}, break_even=0.70)
        -> confidence 0.0, adapted True (a demotion to nothing)

A Wilson lower bound of 138.6% is not a probability. `calibrate` computes
`wins` from the same rows as `n`, so this needs a corrupt or hand-edited
`calibration.json` -- which `Calibration.from_dict` restores verbatim at boot.
The live consumer (`_opening_drive_intents`) still clips to the capability
ceiling, so this is latent rather than a money path; the promise is fixed
because a strategy promoted to the operator's ceiling on an impossible record
is exactly the "number that was never there" `learning.evidence` exists to
refuse.

Requirement zero is tested in the other direction too: the boundary records a
real strategy can produce -- every trade a win, every trade a loss -- must
adapt exactly as they did before.
"""
from __future__ import annotations

import math

import pytest

from tbot.learning.earned import earned_confidence
from tbot.learning.evidence import MIN_INDEPENDENT

PRIOR = 0.55
BE = 0.70


def test_a_record_with_more_wins_than_trades_is_not_admitted_at_the_ceiling():
    e = earned_confidence("x", PRIOR, {"n": 30, "wins": 45}, break_even=BE)
    assert e.confidence == PRIOR
    assert e.adapted is False
    assert e.lower_bound is None
    assert "inconsistent" in e.reason


def test_a_record_with_negative_wins_does_not_demote_the_strategy_to_zero():
    e = earned_confidence("x", PRIOR, {"n": 30, "wins": -5}, break_even=BE)
    assert e.confidence == PRIOR
    assert e.adapted is False
    assert e.demoted is False
    assert "inconsistent" in e.reason


def test_a_record_with_a_negative_count_acts_on_its_prior():
    """n < 0 is also below MIN_INDEPENDENT, so the floor check alone would
    give the same confidence/adapted verdict -- assert the reason too, so
    this test actually distinguishes the inconsistency guard firing first
    from the floor check catching it instead (removing the guard changes
    the reason even though confidence/adapted stay the same)."""
    e = earned_confidence("x", PRIOR, {"n": -30, "wins": -40}, break_even=BE)
    assert e.confidence == PRIOR
    assert e.adapted is False
    assert "inconsistent" in e.reason


@pytest.mark.parametrize("field", ["n", "wins"])
def test_an_infinite_count_in_the_record_does_not_raise(field):
    """`json.loads` accepts `Infinity`, and `int(inf)` raises OverflowError,
    which the parse guard did not catch -- so "never raises" was false for a
    corrupt calibration file. It must leave the strategy on its prior."""
    perf = {"n": 40, "wins": 20}
    perf[field] = math.inf
    e = earned_confidence("x", PRIOR, perf, break_even=BE)
    assert e.confidence == PRIOR
    assert e.adapted is False


def test_a_perfect_record_still_adapts_exactly_as_before():
    """wins == n is the upper boundary of a TRUE record, and must be admitted."""
    e = earned_confidence("x", PRIOR, {"n": 200, "wins": 200}, break_even=BE)
    assert e.adapted is True
    assert e.lower_bound is not None and 0.0 < e.lower_bound <= 1.0
    assert PRIOR < e.confidence <= 0.95


def test_a_record_of_every_trade_lost_still_demotes_exactly_as_before():
    """wins == 0 is the lower boundary of a TRUE record, and must still be
    refused and demoted -- the guard must not rescue a genuinely losing path."""
    e = earned_confidence("x", PRIOR, {"n": MIN_INDEPENDENT, "wins": 0},
                          break_even=BE)
    assert e.adapted is True
    assert e.demoted is True
    assert e.confidence < PRIOR
