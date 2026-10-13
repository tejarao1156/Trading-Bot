"""The 16:00 bell stamped a trade "impaired" that had been flat since 15:41.

`LearningLoop._mark_impaired_pending` stamps EVERY pending decision whenever a
cycle runs at any capability level outside L3/L4. The ladder returns `L0
"market closed"` first (`health.py`), so the closed-market cycle at 16:00 is,
by construction, a degraded one. A decision entered after 15:00 ET has its
`resolve_after` after the bell, so it is still pending at 16:00 and was stamped
-- whether or not its position had been flat for twenty minutes. The stamp is
sticky, the lesson was filed `impaired=True`, and `usable_for_learning` threw
away a clean round trip. MEASURED on the live record, read-only 13 Oct 2026:
of the 30 lessons resolved since the writer fix, 3 resolved after the bell (28
Sep, 29 Sep, 5 Oct; entry rows carry a `closed_at` of 15:41 to 15:42 ET,
resolved 16:02 to 16:21 ET) and all 3 are impaired -- 3 of 58 lessons in all.

The rule, stated as semantics rather than a recipe: a degraded cycle cannot
contaminate an observation whose outcome was already fixed BEFORE that cycle.
Three things must therefore stay exactly as they were, and each has a test
here because a careless version of the fix would break it:

* a position still open through the bell is still impaired (an outage during
  the hold contaminates the observation);
* the cycle that FIRST sees the exit is still judged -- an exit that happened
  during an outage is not a clean measurement;
* an impairment stamped earlier in the hold is never laundered by a later exit.

Nothing here touches the 30-observation floor, `_independent`, the act
threshold or any arming switch.
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

import tbot.app as app_mod
from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.data.chain import OptionQuote
from tbot.engine import CycleResult
from tbot.learning.loop import LearningLoop
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio

ET = ZoneInfo("America/New_York")
OCC = "TSLA261016C00392500"
SESSION = dt.date(2026, 10, 5)               # a Monday; the live 5 Oct lesson


def et(hh: int, mm: int, ss: int = 0) -> dt.datetime:
    """A wall-clock instant on the session day, Eastern, timezone-aware."""
    return dt.datetime.combine(SESSION, dt.time(hh, mm, ss), tzinfo=ET)


def _fill(qty: int, price: float, at: dt.datetime) -> Fill:
    return Fill(occ_symbol=OCC, quantity=qty, price=price, fees=0.65,
                filled_at=at, spread_at_fill=0.10)


def _record(lp: LearningLoop, pf: Portfolio, *, at: dt.datetime,
            did: str = "d-1") -> None:
    pf.apply_fill(_fill(1, 1.18, at), fill_key=f"{did}-in")
    lp.record(decision_id=did, now=at, occ_symbol=OCC, direction="up",
              confidence=0.55, event_class="opening_drive", sources=(),
              level="L4", entry_price=1.18, spot=400.0, quantity=1,
              portfolio=pf, carried_by="opening_drive", venue="webull")


def _sell(pf: Portfolio, *, at: dt.datetime, price: float = 0.92,
          did: str = "d-1") -> None:
    pf.apply_fill(_fill(-1, price, at), fill_key=f"{did}-out")


def _loop(tmp_path=None) -> LearningLoop:
    return LearningLoop(
        horizon_min=60,
        path=(tmp_path / "lessons.json") if tmp_path is not None else None)


# ------------------------------------------------------------------ the defect
def test_a_trade_flat_at_15_41_is_not_impaired_by_the_16_00_bell():
    """Entered 15:02, sold 15:41, and the closed-market cycle at 16:00 (L0,
    "market closed") stamped it impaired because it was still PENDING --
    `resolve_after` is 16:02. The position had been flat for 19 minutes."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop()
    _record(lp, pf, at=et(15, 2))
    _sell(pf, at=et(15, 41, 25))

    # The cycle that sees the exit is healthy, so it freezes the close.
    assert lp.settle(et(15, 41, 40), marks={}, spot=398.0, portfolio=pf,
                     level="L3") == []
    # The bell. Not an outage of anything this trade depended on.
    assert lp.settle(et(16, 0, 30), marks={}, spot=398.0, portfolio=pf,
                     level="L0") == []
    lessons = lp.settle(et(16, 2, 30), marks={}, spot=398.0, portfolio=pf,
                        level="L0")

    assert len(lessons) == 1
    assert lessons[0].impaired is False, (
        "a closed-market cycle impaired a round trip that was flat 19 "
        "minutes before the bell")
    assert lessons[0].usable_for_learning is True


def test_a_position_still_open_through_the_bell_is_still_impaired():
    """Over-reach guard. Nothing is flat, so nothing is exempt: the position
    was held through a degraded cycle and the observation is contaminated."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop()
    _record(lp, pf, at=et(15, 2))

    lp.settle(et(15, 41, 40), marks={OCC: 1.10}, spot=398.0, portfolio=pf,
              level="L3")
    lp.settle(et(16, 0, 30), marks={OCC: 1.10}, spot=398.0, portfolio=pf,
              level="L0")
    graded = lp.settle(et(16, 2, 30), marks={OCC: 1.10}, spot=398.0,
                       portfolio=pf, level="L0")
    assert len(graded) == 1
    assert graded[0].provisional is True, "the position is still open"
    assert graded[0].impaired is True
    assert graded[0].usable_for_learning is False

    # And when it finally closes, still healthy -- the stamp is sticky.
    _sell(pf, at=et(16, 10))
    final = lp.settle(et(16, 12), marks={}, spot=398.0, portfolio=pf,
                      level="L3")
    assert len(final) == 1 and final[0].provisional is False
    assert final[0].impaired is True, (
        "an outage during the hold contaminates the whole observation; the "
        "exit being clean afterwards does not undo it")


def test_the_exit_cycle_itself_at_a_degraded_level_still_impairs():
    """The cycle that FIRST sees the exit is still judged. An exit that
    happened during an outage is not a clean measurement, so the exemption
    starts the cycle AFTER the close was recorded, never on the same one."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop()
    _record(lp, pf, at=et(15, 2))
    _sell(pf, at=et(15, 41, 25))

    lp.settle(et(15, 41, 40), marks={}, spot=398.0, portfolio=pf, level="L2")
    lp.settle(et(16, 0, 30), marks={}, spot=398.0, portfolio=pf, level="L0")
    lessons = lp.settle(et(16, 2, 30), marks={}, spot=398.0, portfolio=pf,
                        level="L0")

    assert len(lessons) == 1
    assert lessons[0].impaired is True


def test_an_impairment_stamped_during_the_hold_is_not_laundered_by_a_later_exit():
    """Over-reach guard on the OTHER side: a decision degraded at 15:20 and
    sold at 15:41 is contaminated, and the exemption must not clear a flag
    that was already set. The fix may only stop NEW stamps, never remove one."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop()
    _record(lp, pf, at=et(15, 2))

    lp.settle(et(15, 20), marks={OCC: 1.10}, spot=398.0, portfolio=pf,
              level="L2")                       # an outage, mid-hold
    _sell(pf, at=et(15, 41, 25))
    lp.settle(et(15, 41, 40), marks={}, spot=398.0, portfolio=pf, level="L4")
    lp.settle(et(16, 0, 30), marks={}, spot=398.0, portfolio=pf, level="L0")
    lessons = lp.settle(et(16, 2, 30), marks={}, spot=398.0, portfolio=pf,
                        level="L0")

    assert len(lessons) == 1
    assert lessons[0].impaired is True


def test_the_exemption_survives_a_restart(tmp_path):
    """`closed_at` is persisted verbatim with the entry row, so a restart
    between the exit and the bell must not forget that the trade was flat --
    a lesson that was clean before the restart must not become impaired by
    the process restarting into a closed market."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop(tmp_path)
    _record(lp, pf, at=et(15, 2))
    _sell(pf, at=et(15, 41, 25))
    lp.settle(et(15, 41, 40), marks={}, spot=398.0, portfolio=pf, level="L3")
    assert lp.save()

    after = _loop(tmp_path)
    after.load()
    assert after._entry["d-1"].get("closed_at") is not None, (
        "the close was not persisted, so the exemption has nothing to read")
    after.settle(et(16, 0, 30), marks={}, spot=None, portfolio=pf, level="L0")
    lessons = after.settle(et(16, 2, 30), marks={}, spot=None, portfolio=pf,
                           level="L0")

    assert len(lessons) == 1
    assert lessons[0].impaired is False


def test_a_decision_with_no_exit_seen_is_stamped_exactly_as_before():
    """Unknown is not flat. A decision whose exit was never observed by a
    healthy cycle (the process was down at the exit, say) carries no
    `closed_at`, and the closed-market cycle impairs it as it always did."""
    pf = Portfolio(starting_cash=500.0)
    lp = _loop()
    _record(lp, pf, at=et(15, 2))
    _sell(pf, at=et(15, 41, 25))
    # No healthy cycle ran between the exit and the bell.
    lp.settle(et(16, 0, 30), marks={}, spot=398.0, portfolio=None, level="L0")
    assert lp._entry["d-1"].get("impaired") is True


# ---------------------------------------------------------- the full stack
class _Engine:
    """Only what `Application._learn` reads: the portfolio and the marks."""

    def __init__(self, portfolio: Portfolio) -> None:
        self.portfolio = portfolio
        self.last_snapshot = None

    def marks(self) -> dict[str, float]:
        return {}


def _quote() -> OptionQuote:
    return OptionQuote(occ_symbol=OCC, root="TSLA", expiry=dt.date(2026, 10, 16),
                       right="C", strike=392.5, bid=1.10, ask=1.20, bid_size=50,
                       ask_size=50, last=1.15, volume=9000, open_interest=2000,
                       iv=0.45, delta=0.30, gamma=0.01, theta=-0.4, vega=0.2)


def test_learn_wires_a_closed_market_cycle_through_settle():
    """The same defect through the production entry point: `Application.
    _learn` hands `settle` the cycle's level as `str(result.level).split("_")
    [0]`, so `Level.L0_HALTED` arrives as "L0" -- the value the closed-market
    cycle really carries. Driving `settle` directly proves the loop; this
    proves the call site feeds it what the loop is tested against."""
    pf = Portfolio(starting_cash=500.0)
    entry = _fill(1, 1.18, et(15, 2))
    pf.apply_fill(entry, fill_key="d-1")
    intent = OrderIntent(legs=[Leg(quote=_quote(), side=Side.BUY)], quantity=1,
                         limit_price=1.18,
                         meta={"confidence": 0.55,
                               "event_class": "opening_drive",
                               "carried_by": "opening_drive"})
    order = PlacedOrder(order_id="o-1", idempotency_key="d-1",
                        status=OrderStatus.FILLED, intent=intent,
                        submitted_at=entry.filled_at, fills=[entry])

    app = app_mod.Application.__new__(app_mod.Application)
    loop = LearningLoop()                       # path=None: nothing is written
    app.learning = loop
    app.engine = _Engine(pf)
    app.dashboard = None
    app.conn = None
    app.discovered_entries = []

    app._learn(et(15, 2), CycleResult(at=et(15, 2), level=Level.L4_FULL,
                                      market_open=True, orders=[order]))
    assert "d-1" in loop.reflections.pending

    _sell(pf, at=et(15, 41, 25))
    app._learn(et(15, 41, 40), CycleResult(at=et(15, 41, 40),
                                           level=Level.L3_REDUCED,
                                           market_open=True, orders=[]))
    app._learn(et(16, 0, 30), CycleResult(at=et(16, 0, 30),
                                          level=Level.L0_HALTED,
                                          market_open=False, orders=[]))
    app._learn(et(16, 2, 30), CycleResult(at=et(16, 2, 30),
                                          level=Level.L0_HALTED,
                                          market_open=False, orders=[]))

    assert len(loop.reflections.resolved) == 1
    assert loop.reflections.resolved[0].impaired is False, (
        "the closed-market cycle impaired a trade that was already flat")
