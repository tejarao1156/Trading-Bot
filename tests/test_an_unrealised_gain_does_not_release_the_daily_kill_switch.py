"""An open winner must never talk the daily kill switch back on.

BLIND-RUN-DEFERRED survivor test-integrity#0. ``Engine._kill_switch`` is
realised-only by design -- its own docstring: "An unrealised drawdown on an
open option position is normal and reverses routinely; halting on it would
stop the bot at the worst moment of every ordinary trade." What it measured
the realised loss *against*, though, was ``self.portfolio.float_equity(marks)``
-- marked equity, not at-cost equity -- so the realised loss itself never
moved but the denominator did: an open position marked up past its cost
inflates equity, and the same dollar loss divides down to a smaller fraction.
Reinstating the switch on a day already past the configured loss limit,
because an unrelated open leg happened to be having a good day.

Probed in the finding with the suite's own helpers: $500 float, one contract
held at $1.00, -$150 realised today, limit 30%. ``_kill_switch`` returned
(True, 42.9%) with no marks, (True, 33.3%) at a mark of 2.00, (True, 30.1%) at
2.49, and (False, '') at 2.51 and 4.00 -- released by a mark on a position the
switch is not supposed to be looking at, with the realised loss unchanged in
every row.
"""
from tbot.market_calendar import ET
from tbot.risk.portfolio import Portfolio
from tests.test_float_and_reserve import FLOAT, LIVE, UTC_NOON, _engine, _fill


def test_an_unrealised_gain_does_not_release_the_daily_kill_switch():
    pf = Portfolio(starting_cash=FLOAT)
    # -$150 realised today: bought at $2.00, sold at $0.50.
    pf.apply_fill(_fill("L", 1, 2.00, 0))
    pf.apply_fill(_fill("L", -1, 0.50, 1))
    # One contract held at $1.00 cost, never sold -- the leg whose mark must
    # not be able to buy the switch back off.
    pf.apply_fill(_fill("B", 1, 1.00, 2))
    day = UTC_NOON.astimezone(ET).date()

    eng = _engine(pf, config={**dict(LIVE),
                              "kill_switch_daily_loss_fraction": 0.30})

    for marks in ({}, {"B": 2.00}, {"B": 2.49}, {"B": 2.51}, {"B": 4.00}):
        killed, why = eng._kill_switch(day, marks)
        assert killed, (
            f"the realised loss did not change but a mark of {marks} released "
            f"the daily kill switch anyway: {why!r}")
