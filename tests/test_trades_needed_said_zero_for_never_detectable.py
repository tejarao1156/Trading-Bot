"""`trades_needed` answered "zero trades" for an edge no sample can ever show,
and nothing called it, so its argument never reached the readiness panel.

Two mistakes in one function, found by the 2026-09-22 blind audit (W6 survivor
52) and reproduced before the fix:

* ``trades_needed(0.5, 0.5)`` returned ``0`` and so did ``trades_needed(1.0)``.
  A true rate equal to the baseline is the one case no number of trades can
  ever distinguish, and ``0`` reads as the opposite -- "nothing to collect".
  Unknown is not zero: the answer that cannot be computed is ``None``.
* A grep of ``src`` and ``scripts`` found no caller. The docstring's point --
  that thirty trades can only resolve an edge nobody needs statistics to see --
  was tested and never said to anyone reading a verdict. It is now a note on
  `assess_readiness`, which is a caveat and never a failure, so it cannot turn
  a verdict that would have been READY into NOT READY.
"""
import datetime as dt
from dataclasses import dataclass

import pytest

from tbot.research.readiness import assess_readiness, trades_needed


@dataclass
class _Trade:
    net: float
    opened: dt.date
    won: bool


def _book(wins: int, losses: int) -> list[_Trade]:
    """Symmetric +$10 / -$10 trades spread over at least fifteen days, with
    the losses front-loaded so the most recent third is always profitable."""
    start = dt.date(2026, 6, 1)
    outcomes = [False] * losses + [True] * wins
    return [_Trade(net=10.0 if w else -10.0,
                   opened=start + dt.timedelta(days=i % 20), won=w)
            for i, w in enumerate(outcomes)]


def _sample_size_notes(r) -> list[str]:
    return [n for n in r.notes if "trades at 80% power" in n]


# ------------------------------------------------ the sentinel that read as "none"
@pytest.mark.parametrize("true_rate, baseline", [
    (0.5, 0.5),      # identical: never detectable
    (0.55, 0.55),
    (1.0, 0.5),      # outside the open interval
    (0.0, 0.5),
    (0.55, 0.0),
    (0.55, 1.0),
    (float("nan"), 0.5),
])
def test_trades_needed_returned_zero_for_an_edge_that_can_never_be_detected(
        true_rate, baseline):
    assert trades_needed(true_rate, baseline) is None, (
        "an edge that cannot be told from its baseline needs no finite number "
        "of trades; 0 reads as 'nothing to collect'")


def test_trades_needed_still_answers_for_a_real_edge():
    """The other direction: a detectable edge keeps its number."""
    assert trades_needed(0.55) == pytest.approx(783, abs=40)
    assert trades_needed(0.45) == pytest.approx(783, abs=40)
    assert isinstance(trades_needed(0.70), int)


# ------------------------------------------------- the function nobody called
def test_trades_needed_had_no_caller_so_the_sample_size_argument_never_reached_the_verdict():
    """Eighteen wins in thirty against a 50% breakeven: telling 60% from 50%
    takes about 194 trades, and the verdict must say so."""
    r = assess_readiness(_book(wins=18, losses=12), starting_capital=5000.0)
    assert r.breakeven == pytest.approx(0.5)
    needed = trades_needed(0.6, 0.5)
    assert needed is not None and needed > 30
    notes = _sample_size_notes(r)
    assert len(notes) == 1, r.notes
    assert f"{needed:,}" in notes[0] and "this sample has 30" in notes[0]


def test_the_sample_size_note_is_silent_when_the_sample_is_already_large_enough():
    """No caveat once the sample covers what the edge needs, and none when the
    observed rate does not exceed breakeven -- the gate already says no there."""
    big = assess_readiness(_book(wins=30, losses=6), starting_capital=5000.0)
    assert trades_needed(30 / 36, 0.5) <= 36
    assert _sample_size_notes(big) == []

    losing = assess_readiness(_book(wins=12, losses=18), starting_capital=5000.0)
    assert _sample_size_notes(losing) == []


def test_the_sample_size_note_never_refuses_a_verdict_that_was_ready():
    """Requirement zero, both directions: a sample that clears every gate while
    still being smaller than the detection size stays READY, with the caveat
    beside the verdict rather than inside the failures."""
    r = assess_readiness(_book(wins=25, losses=10), starting_capital=5000.0)
    assert trades_needed(25 / 35, 0.5) > 35, "premise: the note must fire"
    assert _sample_size_notes(r), r.notes
    assert r.ready, r.failures
    assert r.failures == []


def test_the_sample_size_note_uses_the_same_multiplicity_as_the_bound():
    """Selected from many configurations, the detection size grows with the
    Sidak correction the Wilson bound already applies."""
    one = assess_readiness(_book(wins=18, losses=12), starting_capital=5000.0)
    many = assess_readiness(_book(wins=18, losses=12), n_trials=30,
                            starting_capital=5000.0)
    alpha = 1.0 - 0.95 ** (1.0 / 30)
    assert f"{trades_needed(0.6, 0.5, alpha=alpha):,}" in _sample_size_notes(many)[0]
    assert _sample_size_notes(one)[0] != _sample_size_notes(many)[0]
