"""The four defects the pre-open audit found in the merged code.

Each test is named after the mistake, and each fails on the code as it stood at
commit ebd7070.
"""

from __future__ import annotations

import datetime as dt
import typing

import pytest

from tbot.broker.base import Fill
from tbot.compute.timeto import market_date
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, Level
from tbot.risk.exits import ExitRules
from tbot.risk.portfolio import Portfolio


def _engine(ladder, portfolio, **kw) -> Engine:
    """An engine with the stages this file does not exercise stubbed out."""
    return Engine(ladder=ladder, portfolio=portfolio, broker=None, config={},
                  fetch_news=lambda now: [],
                  fetch_chain=lambda now: None,
                  propose=lambda **_: [], **kw)


class _StuckLadder:
    """A ladder pinned at one level, with a reason, like the real one."""

    def __init__(self, level: Level, reason: str = "cboe_delayed is dead"):
        self._level = level
        self.history = [(dt.datetime(2026, 9, 9, tzinfo=dt.UTC), level, reason)]

    def evaluate(self, *_a, **_k) -> Level:
        return self._level


def test_a_restart_on_a_flat_book_does_not_refund_the_days_budget():
    """R16 measured zero after the morning's positions closed.

    `_observe_day` marks a day unmeasured when the book holds a position opened
    that day, so `spent_today` returns None and R16 falls back to
    `equity - cash`. Closed positions stay in `Portfolio.positions` with
    `avg_cost` zeroed, so they keep the day unmeasured while contributing $0 to
    that fallback: on 2026-09-08 the bot committed $1,305 of a $1,600 budget,
    was flat by 12:27, and a restart then re-authorised the whole budget.
    """
    now = dt.datetime(2026, 9, 8, 13, 0, tzinfo=ET)
    day = market_date(now)
    pf = Portfolio(starting_cash=5000.0)
    engine = _engine(CapabilityLadder(None), pf)

    # The state a restart lands in: the day already spent, nothing open.
    engine.seed_spend(day, 1305.0)
    assert engine.spent_today(now) == pytest.approx(1305.0)

    # And it survives the lazy day-observation that used to overwrite it.
    engine._observe_day(day)
    assert engine.spent_today(now) == pytest.approx(1305.0), (
        "observing the day must not discard a ledger-seeded figure")


def test_a_held_contract_missing_from_this_cycles_chain_can_still_be_exited():
    """The exit stage had no quote fallback, so a stop could not fire.

    `marks` falls back across recent snapshots, so such a position stays
    priceable and the ladder stays L4 -- the dashboard reads healthy while the
    position sits through its stop, because the *quote* the sell order is built
    from had no fallback and `_run_exits` logged "no quote to sell against".
    """
    engine = _engine(CapabilityLadder(None), Portfolio(5000.0),
                     exit_rules=ExitRules())

    class _Q:
        occ_symbol = "TSLA260918C00380000"

    engine.held_quotes = lambda missing: {"TSLA260918C00380000": _Q()}
    found = engine._safe_held_quotes(["TSLA260918C00380000"])
    assert "TSLA260918C00380000" in found

    # It only ever answers for what was asked, and never raises.
    assert engine._safe_held_quotes(["TSLA260101C00100000"]) == {}
    engine.held_quotes = lambda missing: (_ for _ in ()).throw(RuntimeError("x"))
    assert engine._safe_held_quotes(["TSLA260918C00380000"]) == {}


def test_a_cycle_that_may_not_open_says_which_constraint_stopped_it():
    """The refusal was silent, so `/api/blockers` could not name the cause.

    `_record_refusals` writes a row only when a cycle reports something. A
    return with an empty `errors` list is indistinguishable from a considered
    decision not to trade, and a dead critical source can hold the ladder at
    L2_DEFENSIVE for a whole morning.
    """
    engine = _engine(_StuckLadder(Level.L2_DEFENSIVE), Portfolio(5000.0))

    class _Snap:
        quotes: typing.ClassVar[list] = []

    why = engine._why_not_opening(Level.L2_DEFENSIVE, _Snap())
    assert "L2" in why and "cboe_delayed is dead" in why

    # And it never depends on the ladder having a history.
    engine.ladder = _StuckLadder(Level.L2_DEFENSIVE)
    engine.ladder.history = []
    assert "L2" in engine._why_not_opening(Level.L2_DEFENSIVE, _Snap())
    assert "nothing to open against" in engine._why_not_opening(
        Level.L2_DEFENSIVE, None)


def test_the_learning_record_carries_quantity_friction_and_the_portfolio():
    """Three arguments were in scope at the record site and none was passed.

    `record` then used its defaults: every lesson booked a spread cost of zero,
    a three-lot was graded as one, and `realised_at_entry` fell back to an
    empty attribution map -- so a re-entered contract inherited its lifetime
    P&L, which `rebuild_portfolio` had replayed from every fill ever recorded.
    """
    import ast
    import inspect

    import tbot.app as app_mod

    src = inspect.getsource(app_mod)
    tree = ast.parse(src)
    calls = [n for n in ast.walk(tree)
             if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)
             and n.func.attr == "record"
             and isinstance(n.func.value, ast.Name)
             and n.func.value.id == "loop"]
    assert calls, "the learning record site has moved; this test must follow it"
    for call in calls:
        passed = {k.arg for k in call.keywords}
        for needed in ("portfolio", "quantity", "entry_friction"):
            assert needed in passed, (
                f"loop.record is called without {needed}; the lesson it writes "
                f"is wrong from the first trade of the session")


def test_entry_friction_is_half_a_round_trip_not_a_whole_one():
    """Entering crosses half the spread; the round trip is a whole one.

    Booking a full round trip at entry would double the cost the loop grades
    against, which is the same class of error as booking none.
    """
    from tbot.data.chain import OptionQuote

    q = OptionQuote(occ_symbol="TSLA260918C00380000", root="TSLA",
                    expiry=dt.date(2026, 9, 18), right="C", strike=380.0,
                    bid=3.40, ask=3.50, bid_size=50, ask_size=50,
                    last=3.45, volume=9000, open_interest=2000, iv=0.45,
                    delta=0.30, gamma=0.01, theta=-0.4, vega=0.2)
    round_trip = q.round_trip_friction(crossing=1.0)
    fill = Fill(occ_symbol=q.occ_symbol, quantity=1, price=3.50, fees=0.04,
                filled_at=dt.datetime(2026, 9, 9, 14, tzinfo=dt.UTC),
                spread_at_fill=q.spread)
    entry = fill.spread_at_fill * 50.0 * abs(fill.quantity)
    assert entry == pytest.approx(round_trip / 2.0)
    assert entry == pytest.approx(5.0)


def test_a_refusal_is_filed_under_what_actually_stopped_the_cycle():
    """Everything a cycle reported was filed as NO_CANDIDATE.

    "the desk is shut because a critical source is dead", "ingest took 40s
    against a 15s budget" and "nothing in the universe was worth buying" are
    three different problems needing three different responses, and a column of
    NO_CANDIDATE cannot tell an operator which one they have.
    """
    from tbot.app import _refusal_code

    assert _refusal_code("L2 forbids opening: cboe_delayed is dead") == "LEVEL_SHUT"
    assert _refusal_code("ingest over budget: 40.1s against 15s") == "INGEST_SLOW"
    assert _refusal_code("propose: AttributeError: nope") == "STAGE_ERROR"
    assert _refusal_code(
        "inside the session-end flatten window; no new positions") == "NO_CANDIDATE"
