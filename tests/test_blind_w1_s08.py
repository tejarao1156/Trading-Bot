"""A halt standing at step 2 is filed once per cycle, and a new one still is.

Blind audit W1, survivor 8 (E1-16). ``Engine.tick`` reads the drawdown and
losing-streak halts twice in one cycle: at step 2, so the dashboard carries
them overnight, and again after the exits, because the exit stage is the only
thing in a cycle that can realise a loss (the defect
``test_a_stop_that_breaches_the_halt_stops_the_same_cycle`` guards). The second
reading appends its sentence to ``result.errors`` only when the halt is *new*
on it -- ``if result.drawdown_halt and pre_exit_drawdown is None``.

Nothing tested that condition. The audit mutated it to ``if
result.drawdown_halt:`` and the full suite passed with 0 failures, although
every cycle of a standing halt would then carry the same refusal twice, and
``App._record_refusals`` writes one rejection row per entry in
``result.errors``. One fact, two rows, every sixty seconds for as long as the
halt stands -- which, for a halt only a human can clear, is indefinitely, and
it doubles the DRAWDOWN_HALT count on the "why not trading" panel.

The current code is right; this module is the test that was missing. It is
written in both directions, because a dedupe that is too eager is worse than
the duplicate: a halt that first appears *after* the exits is the one reading
with no step-2 row, and suppressing it would leave the cycle that armed the
halt with no refusal on the record at all.

Counted with ``_refusal_code``, the same function ``_record_refusals`` files
each row under, so the count is the number of rows that cycle would write.
"""
import datetime as dt
import tempfile
from pathlib import Path

from tbot.app import _refusal_code
from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak
from tbot.risk.portfolio import Portfolio
from tests.test_halts_book_exits import (
    CFG,
    OPEN,
    _one_exit_from_the_halt,
    _propose_the_offer,
    bought,
    engine_for,
    snapshot_of,
    sold,
)
from tests.test_risk_rules import quote

STREAK = {"consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10}
"""Two losing days at 10% of the float each, as ``test_losing_streak`` uses."""


def _rows(result, code: str) -> int:
    """How many rejection rows under ``code`` this cycle's errors would write."""
    return sum(1 for e in result.errors if _refusal_code(e) == code)


def _held_position(pf: Portfolio) -> tuple[str, dict]:
    """An open contract the exit stage will act on, and its snapshot quote.

    So the cycle runs its exits rather than walking past an empty book, and the
    post-exit re-read is reached on a cycle that did real work in between.
    """
    occ = "TSLA260918C00380000"
    bought(pf, occ, 4.00, OPEN - dt.timedelta(minutes=30))
    return occ, quote(occ_symbol=occ, bid=0.98, ask=1.02, last=1.00)


# ------------------------------------------------------- the drawdown halt
def test_a_standing_drawdown_halt_was_filed_twice_in_one_cycle():
    """Already standing at step 2, so the post-exit reading adds nothing.

    A $500 float that has realised a $250 loss sits at the 50% halt level
    before the cycle starts. Step 2 files the halt; the re-read after the
    exits sees the same halt and must not file it again.
    """
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0}
    pf = Portfolio(starting_cash=500.0)
    old = OPEN - dt.timedelta(days=1)
    bought(pf, "OLD", 2.50, old)
    sold(pf, "OLD", 0.00, old + dt.timedelta(minutes=5))       # -$250
    assert float_state(pf, cfg, {}).breached, "the premise: halted at step 2"
    occ, held = _held_position(pf)

    with tempfile.TemporaryDirectory() as tmp:
        halt = DrawdownHalt(Path(tmp) / "drawdown_halt.json")
        result = engine_for(pf, snapshot_of(held), config=cfg,
                            drawdown_halt=halt,
                            marks=lambda: {occ: 1.00}).tick(OPEN)

    assert result.drawdown_halt, "the desk is halted"
    assert result.exits, "the cycle reached the exits and the re-read after them"
    assert _rows(result, "DRAWDOWN_HALT") == 1, (
        "one standing halt was filed as more than one rejection row: "
        f"{[e for e in result.errors if _refusal_code(e) == 'DRAWDOWN_HALT']}")


def test_a_drawdown_halt_first_seen_after_the_exits_is_still_filed():
    """The other direction: the dedupe must not swallow a halt that is new.

    ``_one_exit_from_the_halt`` is the auditor's measured book, clear at step 2
    and taken across the halt level by the stop the exit stage takes. That
    cycle has no step-2 row, so the post-exit reading is the only record of
    the cycle that armed the halt.
    """
    cfg = {**CFG, "kill_switch_daily_loss_fraction": 0.0}
    pf, snap, occ = _one_exit_from_the_halt()
    assert not float_state(pf, cfg, {}).breached, "the premise: clear at step 2"

    with tempfile.TemporaryDirectory() as tmp:
        halt = DrawdownHalt(Path(tmp) / "drawdown_halt.json")
        result = engine_for(pf, snap, config=cfg, drawdown_halt=halt,
                            marks=lambda: {occ: 0.70,
                                           "TSLA260918C00390000": 1.00},
                            propose=_propose_the_offer(snap)).tick(OPEN)

    assert result.exits and "stop" in result.exits[0], result.exits
    assert result.drawdown_halt, "the stop took the book across the halt level"
    assert _rows(result, "DRAWDOWN_HALT") == 1, (
        "the cycle that armed the halt filed "
        f"{_rows(result, 'DRAWDOWN_HALT')} refusal rows for it: {result.errors}")


# ------------------------------------------------- the losing-streak halt
def test_a_standing_streak_halt_was_filed_twice_in_one_cycle():
    """The same condition on the sibling brake, ``pre_exit_streak``.

    Two $100 losing days, the second of them today, qualify a two-day streak
    at 10% of a $500 float before the cycle starts.
    """
    cfg = {**CFG, **STREAK, "kill_switch_daily_loss_fraction": 0.0,
           "drawdown_halt_fraction": 0.0}
    pf = Portfolio(starting_cash=500.0)
    for n, day in enumerate((OPEN - dt.timedelta(days=1), OPEN)):
        at = day.replace(hour=10, minute=0) - dt.timedelta(minutes=30)
        bought(pf, f"L{n}", 5.00, at)
        sold(pf, f"L{n}", 4.00, at + dt.timedelta(minutes=1))   # -$100
    assert losing_streak(pf, cfg).breached, "the premise: halted at step 2"
    occ, held = _held_position(pf)

    with tempfile.TemporaryDirectory() as tmp:
        halt = ConsecutiveLossHalt(Path(tmp) / "streak.json")
        result = engine_for(pf, snapshot_of(held), config=cfg,
                            consecutive_loss_halt=halt,
                            marks=lambda: {occ: 1.00}).tick(OPEN)

    assert result.consecutive_loss_halt, "the desk is halted"
    assert result.exits, "the cycle reached the exits and the re-read after them"
    assert _rows(result, "LOSING_STREAK_HALT") == 1, (
        "one standing streak halt was filed as more than one rejection row: "
        f"{[e for e in result.errors if _refusal_code(e) == 'LOSING_STREAK_HALT']}")


def test_a_streak_halt_first_seen_after_the_exits_is_still_filed():
    """The other direction for the streak: yesterday lost, today's stop does.

    A $100 loss yesterday is one losing day. The stop the exit stage takes
    today realises the second, so the streak qualifies only on the post-exit
    reading, which is then the only record of it.
    """
    cfg = {**CFG, **STREAK, "kill_switch_daily_loss_fraction": 0.0,
           "drawdown_halt_fraction": 0.0}
    pf = Portfolio(starting_cash=500.0)
    at = OPEN - dt.timedelta(days=1)
    bought(pf, "L0", 5.00, at)
    sold(pf, "L0", 4.00, at + dt.timedelta(minutes=1))           # -$100
    occ, held = _held_position(pf)
    assert not losing_streak(pf, cfg).breached, "the premise: clear at step 2"

    with tempfile.TemporaryDirectory() as tmp:
        halt = ConsecutiveLossHalt(Path(tmp) / "streak.json")
        result = engine_for(pf, snapshot_of(held), config=cfg,
                            consecutive_loss_halt=halt,
                            marks=lambda: {occ: 1.00}).tick(OPEN)

    assert result.exits and "stop" in result.exits[0], result.exits
    assert losing_streak(pf, cfg).breached, "the stop completed the streak"
    assert result.consecutive_loss_halt, "the cycle reports the streak it armed"
    assert _rows(result, "LOSING_STREAK_HALT") == 1, (
        "the cycle that armed the streak halt filed "
        f"{_rows(result, 'LOSING_STREAK_HALT')} refusal rows for it: "
        f"{result.errors}")
