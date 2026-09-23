"""The kill switch has to reach the ladder, not only the entry gate.

Blind-run finding E1-15. ``Engine.tick`` computes ``killed`` at step 2 and
hands it to ``CapabilityLadder.evaluate`` as ``kill_switch=killed``. Nothing in
the suite checked that hand-off: with it mutated to ``kill_switch=False`` the
full suite ran with 0 failures (triage mutation ``vg3_kill_ladder``).

The trading consequence is nil -- the post-exit re-check still refuses every
entry -- which is why the finding is graded COSMETIC. What goes wrong is what
is *published*. ``result.level``, ``ladder.level`` and ``ladder.history`` would
all say L4_FULL with a confidence ceiling of 1.0 while the desk is halted for
losses. ``/api/status``, ``/api/blockers`` and ``/api/cycles`` serve
``result.level``; the cycle history row and the session log print it; the
checkpoint records ``engine.ladder.level``; and ``score_cluster`` is capped at
``level.confidence_ceiling``. Every one of those would state a capability the
bot does not have, on the one day an operator most needs to believe them.

Both directions are pinned, so the test cannot pass because the harness is
already degraded: the same engine, the same config and a book that is *not*
down past the limit publish L4_FULL.
"""
import datetime as dt

from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tests.test_halts_book_exits import (
    CFG,
    OPEN,
    bought,
    engine_for,
    snapshot_of,
    sold,
)

KILL_AT = 0.50
"""The daily limit these books are measured against, as a share of the float."""


def _book_down(loss_per_contract: float) -> Portfolio:
    """A $500 float with one round trip closed earlier today.

    Bought at 5.00 and sold ``loss_per_contract`` lower, 30 and 20 minutes
    before ``OPEN``, so the loss is realised on today's Eastern date and no
    position is left open to price or exit.
    """
    pf = Portfolio(starting_cash=500.0)
    bought(pf, "DONE", 5.00, OPEN - dt.timedelta(minutes=30))
    sold(pf, "DONE", 5.00 - loss_per_contract, OPEN - dt.timedelta(minutes=20))
    return pf


def _tick(pf: Portfolio):
    cfg = {**CFG, "kill_switch_daily_loss_fraction": KILL_AT,
           "drawdown_halt_fraction": 0.0}
    eng = engine_for(pf, snapshot_of(), config=cfg, marks=lambda: {})
    assert eng.ladder.level is Level.L4_FULL, (
        "the harness must start at L4 or the test proves nothing")
    return eng, eng.tick(OPEN)


def test_a_kill_switch_that_never_reaches_the_ladder_publishes_full_capability():
    """Engaged switch: the published level is L2_DEFENSIVE and says why.

    $300 lost today on a $500 float leaves $200 of float equity, so the day's
    loss is 150% of it -- three times the 50% limit.
    """
    pf = _book_down(3.00)
    day = OPEN.date()
    assert pf.day_loss_fraction(day, equity=pf.float_equity({})) >= KILL_AT

    eng, result = _tick(pf)

    assert any("kill switch" in e for e in result.errors), result.errors
    assert result.level is Level.L2_DEFENSIVE, (
        f"the kill switch is engaged and the cycle published {result.level} "
        "-- the ladder was never told")
    assert eng.ladder.level is Level.L2_DEFENSIVE, (
        f"the ladder stands at {eng.ladder.level} while halted for losses")
    assert result.level.confidence_ceiling == 0.0
    _, _, reason = eng.ladder.history[-1]
    assert "kill switch" in reason, (
        f"the ladder's history names the wrong cause: {reason!r}")


def test_a_book_inside_the_daily_limit_still_publishes_full_capability():
    """Requirement zero: the same harness, not down past the limit, stays L4.

    $10 lost on a $500 float is 2% of the $490 left, far inside the limit. If
    this published anything below L4 the test above would be proving the
    harness, not the hand-off.
    """
    pf = _book_down(0.10)
    day = OPEN.date()
    assert 0 < pf.day_loss_fraction(day, equity=pf.float_equity({})) < KILL_AT

    eng, result = _tick(pf)

    assert not any("kill switch" in e for e in result.errors), result.errors
    assert result.level is Level.L4_FULL, (result.level, eng.ladder.history)
    assert eng.ladder.level is Level.L4_FULL
    assert result.level.confidence_ceiling == 1.0
