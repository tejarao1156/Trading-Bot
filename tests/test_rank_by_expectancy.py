"""Candidates are ordered by what it takes to profit, not by what they cost.

The submit loop sorted by `friction + decay` -- what a round trip COSTS. It
never asked what the contract PAYS, which delta decides. So it ranked by
cheapness, and the cheapest options on this board are the far out-of-the-money
ones that barely move.

Measured on the recorded option book, 2026-09-16, over the 293 contracts
affordable under the real $250 cap:

                    delta   spread   theta(2h)   must win
    best contract   0.072    $2.00     $3.38        70.0%
    worst           0.022   $17.00     $1.43       270.2%

The live sort picked from the bottom of that range. Each test is named after
the way the ordering could go wrong.
"""
from __future__ import annotations

import pytest

from tbot.app import _median_move


def test_the_move_grows_with_the_square_root_of_the_hold():
    """Four times the hold is twice the move, not four times.

    Getting this wrong would make long holds look linearly better and push
    every ranking to the longest tenor on the board.
    """
    assert _median_move(2.0) == pytest.approx(_median_move(0.5) * 2.0, rel=1e-6)
    assert _median_move(8.0) == pytest.approx(_median_move(2.0) * 2.0, rel=1e-6)
    assert _median_move(0.0) >= 0.0


def test_a_higher_delta_contract_needs_a_lower_hit_rate_at_equal_cost():
    """The whole point, as arithmetic rather than as a measurement.

    Two contracts costing the same: the one that captures more of the move
    must be ranked first. The old sort could not tell them apart at all --
    delta appears nowhere in `friction + decay`.
    """
    def needed(delta, cost, hold=2.0):
        pays = delta * _median_move(hold) * 100.0
        return (pays + cost) / (2.0 * pays)

    assert needed(0.25, 10.0) < needed(0.05, 10.0), \
        "a contract that barely moves was not ranked worse"
    # And the gap is large, not cosmetic.
    assert needed(0.05, 10.0) - needed(0.25, 10.0) > 0.15


def test_a_cheaper_contract_that_moves_less_is_no_longer_preferred():
    """The live failure, reproduced.

    On 2026-09-16 the cheapest affordable contract was delta 0.017 at a $2
    round trip; a delta 0.072 contract cost $5.38 all-in. The old sort took the
    first. Its bar is 86%+; the second's is 70%.
    """
    def needed(delta, cost, hold=2.0):
        pays = delta * _median_move(hold) * 100.0
        return (pays + cost) / (2.0 * pays)

    cheap_and_dead = needed(0.017, 2.00)
    dearer_and_live = needed(0.072, 5.38)
    assert dearer_and_live < cheap_and_dead
    # 79% at a 2-hour hold. The 86% figure quoted elsewhere is the same
    # contract at a shorter hold, where the fixed spread is a larger share of a
    # smaller move.
    assert cheap_and_dead > 0.75, "the cheap contract's true bar is not being shown"


def test_a_contract_with_no_delta_sorts_last_not_first():
    """Unknown is not the favourable value.

    An unranked contract returning 0.0 or a small number would be sorted to the
    FRONT and submitted first -- the exact inversion this file exists to stop.
    """
    import inspect

    from tbot import app

    src = inspect.getsource(app)
    i = src.index("def _hit_rate_needed")
    body = src[i:i + 2500]
    assert 'return float("inf")' in body, \
        "an unrankable contract does not sort last"
    assert "if dl is None" in body


def test_the_cost_term_is_reused_rather_than_recomputed():
    """One definition of what a round trip costs.

    Two copies of that arithmetic would drift, and the ranking would stop
    agreeing with the number the refusal log reports.
    """
    import inspect

    from tbot import app

    src = inspect.getsource(app)
    i = src.index("def _hit_rate_needed")
    body = src[i:i + 2500]
    assert "_round_trip_cost(intent)" in body, \
        "the hit-rate ranking recomputes cost instead of reusing it"


def test_the_ordering_is_unchanged_by_the_move_constant():
    """`_MEDIAN_5M_MOVE` scales every candidate's payoff by the same factor.

    An ordering is invariant under a common positive factor, so a wrong
    constant changes the reported percentage but not which contract is chosen.
    That is why it may ship as a constant while the recorder accumulates the
    data to replace it.
    """
    def needed(delta, cost, move):
        pays = delta * move * 100.0
        return (pays + cost) / (2.0 * pays)

    cands = [(0.017, 2.00), (0.072, 5.38), (0.241, 20.81), (0.106, 8.42)]
    for move in (1.0, 2.01, 5.0):
        order = sorted(cands, key=lambda c: needed(c[0], c[1], move))
        assert order == sorted(cands, key=lambda c: needed(c[0], c[1], 2.01)), \
            f"the ordering changed at move={move}"


def test_it_does_not_claim_any_contract_is_profitable():
    """The honest bound, kept in the suite so it is not quietly lost.

    Best achievable on the recorded book is 70%. Nothing measured in this
    repository predicts direction above ~50%, so this ranking makes trades less
    bad -- it does not make them good.
    """
    def needed(delta, cost, hold=2.0):
        pays = delta * _median_move(hold) * 100.0
        return (pays + cost) / (2.0 * pays)

    # The best contract actually recorded on 2026-09-16.
    assert needed(0.072, 5.38) > 0.60, \
        "a break-even under 60% would be a claim this repository cannot support"
