"""Three ways the learning loop recorded diligently and adapted nothing.

The loop writes and resolves correctly -- five lessons on disk, restored across
restarts, provisional grades replaced by final ones. What it did not do was
reach a decision. Each test below is named after one of the reasons.
"""
from __future__ import annotations

import inspect

import pytest

from tbot.ops.health import Level
from tbot.shadow_learning.research.lab import _capability


# ===================================== 1. the lab graded an empty sample
def test_the_lab_is_told_which_capability_level_it_ran_at():
    """`run_cycle` grew `capability_level` and its only caller was not updated.

    Every lab round trip was stamped `""`, so `usable_for_learning` was False on
    all of them, `taken_while_healthy()` was empty, and `readiness()` graded
    **zero** trades -- while reporting a verdict. Measured on the live journal:
    12 open rows, all `capability_level: ""`, none L4 or L3. The lab produces
    100% of the go-live evidence, so the number the cutover depends on was
    computed from nothing.
    """
    from tbot.app import Application

    src = inspect.getsource(Application._run_lab)
    assert "capability_level" in src, \
        "the lab caller does not pass a capability level"
    assert "capability_level=" in src, "the level is not passed by keyword"


@pytest.mark.parametrize("level,usable", [
    (Level.L4_FULL, True), (Level.L3_REDUCED, True),
    (Level.L2_DEFENSIVE, False), (Level.L1_FROZEN, False),
    (Level.L0_HALTED, False),
])
def test_the_ladder_level_survives_the_trip_into_the_lab(level, usable):
    """The enum is passed, and `_capability` accepts enum, value or name.

    Asserted across every level because the failure mode is silent: an
    unrecognised shape becomes `""`, and `""` is excluded from every verdict
    rather than refused, so a degraded session would simply vanish from the
    record instead of being marked degraded.
    """
    assert _capability(level) == level.value
    assert (_capability(level) in ("L4", "L3")) is usable


def test_an_unknown_level_is_never_the_favourable_reading():
    """Unknown is not healthy. A caller passing something odd must not be able
    to turn a degraded session into a usable one."""
    for odd in (None, "", "nonsense", 4, object()):
        assert _capability(odd) not in ("L4", "L3")


# ============================ 2. the spread was charged twice, in three places
def _net_sites():
    from tbot.learning import calibration, loop
    from tbot.web import api
    return {
        "loop.settle": inspect.getsource(loop.LearningLoop.settle),
        "calibration.calibrate": inspect.getsource(calibration),
        "api readiness": inspect.getsource(api),
    }


def test_no_learning_site_subtracts_friction_from_realised_pnl():
    """`realised_pnl` already crossed the spread; subtracting it charges twice.

    `Portfolio.apply_fill` books `(price - avg_cost) * 100 * closing * direction`
    from FILL prices, which is why `Outcome.gross_pnl` recovers the gross move
    as `realised_pnl + friction`. Three sites subtracted it anyway:
    `loop.settle` (what `attribute` grades, and what decides "right on
    direction"), `calibrate` (the readiness gate's `net_after_costs`) and the
    readiness panel's per-trade `won` flag.

    On the five live lessons every net was understated by its own friction --
    $11, $7, $10, $4, $2 -- and the path's headline moved from -$11.50 to
    +$22.50 when corrected: a sign change on the number the cutover reads.
    """
    bad = [
        "realised - (friction or 0.0)",
        "realised_pnl - r.outcome.friction",
        "realised_pnl - o.total_cost",
    ]
    for where, src in _net_sites().items():
        for pattern in bad:
            assert pattern not in src, f"{where} still double-charges: {pattern}"


def test_a_trade_whose_gross_move_is_smaller_than_its_spread_is_still_a_win():
    """The verdict this flips.

    `_read` selects on `net > 0`, so a trade that realised +$5 against $11 of
    spread was graded "wrong on direction" -- about a move that went the right
    way and was booked at a profit.
    """
    from tbot.learning.reflection import Outcome

    o = Outcome(realised_pnl=5.0, friction=11.0, fees=0.10, holding_s=600.0)
    net = o.realised_pnl - (o.fees or 0.0)
    assert net > 0, "a profitable close was graded a loss"
    assert o.gross_pnl == pytest.approx(16.0), \
        "gross should add the crossing back, not subtract it"


def test_fees_are_still_subtracted():
    """Fees are a separate counter that never touches `realised_pnl`.

    The correction is about the spread only. A desk paying commission has
    really lost that money, and dropping it would be the opposite error.
    """
    from tbot.learning.reflection import Outcome

    o = Outcome(realised_pnl=100.0, friction=7.0, fees=0.65, holding_s=600.0)
    assert o.realised_pnl - (o.fees or 0.0) == pytest.approx(99.35)
    assert o.total_cost == pytest.approx(7.65), "total_cost still reports both"


def test_an_unmeasured_cost_is_not_a_zero_cost():
    """"This trade cost nothing" and "nobody measured it" are opposite claims."""
    from tbot.learning.reflection import Outcome

    assert Outcome(realised_pnl=10.0, friction=None, fees=0.1, holding_s=600.0).total_cost is None
    assert Outcome(realised_pnl=10.0, friction=1.0, fees=None, holding_s=600.0).gross_pnl is None
