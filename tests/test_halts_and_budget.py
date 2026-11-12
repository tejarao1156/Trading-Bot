"""The two halts that wait for a human, and the budget that gates churn.

Three separate mistakes, one file, because they share a subject: what happens
to a refusal when the machinery under it is not working properly.

* A halt that could not be **written** was treated as absent, so the one line
  the log printed -- "the halt still stands for this process" -- was false and
  the desk went on buying.
* A "losing day" threshold that nobody compared against the loss a single
  trade is sized to take, so the pair can silently invert.
* A friction budget read off live equity while the arithmetic that justifies
  it is written in terms of the mandate.

Each test is named after the mistake it prevents.
"""
import datetime as dt
import shutil

import pytest

from tbot.config import load_config
from tbot.risk.drawdown import DrawdownHalt, FloatState, float_state
from tbot.risk.losing_streak import ConsecutiveLossHalt, losing_streak
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import r7_friction_budget
from tests.test_float_and_reserve import CFG as DD_CFG
from tests.test_float_and_reserve import OPEN as DD_OPEN
from tests.test_float_and_reserve import UTC_NOON, _one_candidate, _round_trip
from tests.test_float_and_reserve import _engine as _dd_engine
from tests.test_losing_streak import FRI, THU, _book
from tests.test_losing_streak import OPEN as STREAK_OPEN
from tests.test_losing_streak import _engine as _streak_engine
from tests.test_risk_rules import account, ctx, single_leg

FLOAT = 500.0


# ------------------------------------------- a halt that cannot be written
def test_a_halt_that_cannot_be_written_still_stops_the_desk(tmp_path, snapshot):
    """The unwritable case inverted the module's central safety claim.

    ``record()`` treats an unreadable file as HALTED, and the docstring says
    why: "a halt that cannot be read and is assumed clear puts money back in
    the market on the strength of a corrupt file". The write side did the
    opposite. ``_write`` caught every exception, logged "The halt still stands
    for this process", and returned False; ``arm`` returned that False; the
    engine gate discarded it and re-read the file, which was not there, so
    ``record()`` said not halted and the cycle went on to propose and submit.
    Nothing held the halt anywhere, so the reassuring log line was false.

    The trigger is ordinary rather than exotic. The data directory also holds a
    growing SQLite WAL, so a full volume makes every ``mkstemp`` fail; an
    unmounted external volume, a permissions change, or a directory moved
    during maintenance do the same, and ``__init__`` already swallows a failed
    ``mkdir`` as a warning.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)     # -250: at the halt
    halt = DrawdownHalt(data / "drawdown_halt.json")

    shutil.rmtree(data)                 # the volume goes, mid-session
    state = float_state(pf, DD_CFG, {})
    assert state.breached, "the book really is at the halt level"

    halt.arm(state, UTC_NOON)
    assert not (data / "drawdown_halt.json").exists(), "the write failed"
    assert halt.record().halted, "the halt must stand even with no file"
    assert halt.is_halted()

    result = _dd_engine(pf, halt=halt, propose=_one_candidate,
                        snapshot=snapshot, dry_run=False).tick(DD_OPEN)
    assert result.drawdown_halt, "the gate must refuse to open"
    assert result.candidates == 0, "the proposer was never asked"
    assert not result.orders


def test_a_streak_halt_that_cannot_be_written_still_stops_the_desk(tmp_path):
    """The same hole, in the other latch, at the same instant.

    Both operator-approval controls write to the same directory with the same
    inherited ``_write``, so whatever takes one takes the other: a full volume
    removed both at once and ``/api/drawdown`` served ``latched: false`` for
    each.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    pf = _book({THU: -60.0, FRI: -60.0})                    # 12% of the float, twice
    halt = ConsecutiveLossHalt(data / "losing_streak_halt.json")

    shutil.rmtree(data)
    streak = losing_streak(pf, {"consecutive_loss_days": 2,
                                "consecutive_loss_day_fraction": 0.10})
    assert streak.breached

    halt.arm(streak, UTC_NOON)
    assert not (data / "losing_streak_halt.json").exists()
    assert halt.record().halted, "the streak halt must stand with no file"

    result = _streak_engine(pf, streak=halt).tick(STREAK_OPEN)
    assert result.consecutive_loss_halt, "the gate must refuse to open"


def test_a_halt_held_in_memory_is_written_the_moment_the_disk_comes_back(tmp_path):
    """"It may not survive a restart" is a thing to fix, not only to log.

    A halt that exists only in one process's memory is gone at the next
    restart -- and this bot restarted twenty-two times in a fortnight. The
    latch retries its write on every arming cycle, so the halt lands on disk
    within one cycle of the volume coming back, and the operator has a file to
    clear.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    path = data / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)
    state = float_state(pf, DD_CFG, {})

    shutil.rmtree(data)
    halt.arm(state, UTC_NOON)
    assert halt.is_halted() and not path.exists()

    data.mkdir()                                    # the volume is back
    halt.arm(state, UTC_NOON + dt.timedelta(minutes=1))
    assert path.exists(), "the standing halt must be persisted when it can be"
    assert halt.record().halted
    # And it is the original episode, not a new one stamped a minute later.
    assert halt.record().armed_at == UTC_NOON.astimezone(dt.UTC).isoformat()

    reborn = DrawdownHalt(path)
    assert reborn.is_halted(), "a restart now finds the desk still shut"


def test_a_recovered_book_still_lands_the_halt_it_could_not_write(tmp_path):
    """The gate's other branch, and the only one left once a halt stands.

    While the halt stands nothing opens, so the one thing that can move the
    book back above the halt level is an exit -- and on a cycle where the book
    is not breached the gate calls ``expire_acknowledgement`` and never
    ``arm``. If only ``arm`` retried the write, a halt held in memory would
    stay there for the life of the process: the desk shut, with no file for the
    operator to clear.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    path = data / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)

    shutil.rmtree(data)
    halt.arm(float_state(pf, DD_CFG, {}), UTC_NOON)
    assert halt.is_halted() and not path.exists()

    data.mkdir()
    # An exit realised a gain: the book is back above the halt level, so the
    # gate takes the branch that does not arm.
    recovered = FloatState(
        float_amount=FLOAT, reserve=0.0, equity=300.0, float_equity=300.0,
        realised_float_equity=300.0, halt_fraction=0.50, halt_level=250.0)
    assert not recovered.breached
    halt.expire_acknowledgement(recovered)

    assert path.exists(), "the standing halt must still reach the disk"
    assert halt.record().halted, "and recovery does not lift it -- a person does"


def test_an_operators_clear_still_lifts_a_halt_that_stood_only_in_memory(tmp_path):
    """The memory latch must not outlive the file the operator cleared.

    The bot runs under launchd and the operator clears from a second process,
    so the running cycle learns about a clear only by re-reading the file. A
    memory latch that overrode a *cleared* file would make the one documented
    remedy in the system a no-op until the next restart -- the same "a remedy
    that looks like an action and does nothing" failure both clears are written
    to avoid.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    path = data / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)
    state = float_state(pf, DD_CFG, {})

    shutil.rmtree(data)
    halt.arm(state, UTC_NOON)
    assert halt.is_halted()

    data.mkdir()
    halt.arm(state, UTC_NOON + dt.timedelta(minutes=1))     # persisted
    # A second process: the operator's `python -m tbot.risk.drawdown --clear`.
    assert DrawdownHalt(path).clear(by="operator",
                                    now=UTC_NOON + dt.timedelta(minutes=2))

    assert not halt.is_halted(), "the running process must honour the clear"
    assert halt.record().resume_below is not None


# ------------------------------------------------ what a "losing day" means
def _one_ordinary_stop_fraction(cfg: dict) -> float:
    """The share of the float one stopped trade takes, at the desk's own sizing.

    ``max(lab_budget, capital * max_position_fraction)`` is the largest premium
    one position may carry -- the desk's cap, or the Opening Drive's fraction
    of it, whichever a given path uses -- and ``ExitRules.stop_fraction`` is
    how much of that a stop gives up.
    """
    from tbot.risk.exits import ExitRules
    from tbot.shadow_learning.compute.opening_drive import lab_budget

    desk = min(float(cfg["capital"]) * float(cfg["max_position_fraction"]),
               float(cfg.get("max_cost_per_contract", 1e9)))
    biggest = max(desk, lab_budget(cfg))
    return biggest * ExitRules().stop_fraction / float(cfg["capital"])


def test_one_ordinary_stop_is_already_a_whole_losing_day():
    """Measured, and recorded rather than argued about.

    ``consecutive_loss_day_fraction`` was set against **friction** and against
    nothing else: config.py says "it is well above ordinary friction -- a full
    day of round trips runs $15-46" and BOUNDS floors the key at 0.02 for the
    same reason. Nobody compared it to the loss one trade is sized to take. At
    the current pair of settings a single stopped trade is 25.0% of the float
    at the desk's cap and 12.5% on the Opening Drive's, both above the 10.0%
    that makes a day qualify -- so "two consecutive days each losing a tenth of
    the float" is, at this size, "two stopped trades in a row".

    That is stated here rather than fixed, and the reasoning is in the module
    docstring: every threshold above one drive stop makes this control
    unreachable on the only path that has ever traded live, and every threshold
    above one full stop makes it redundant with the cumulative halt, which
    latches at two such days anyway. The conservative reading is the only
    reachable one.

    The live figure is the fixture: the one round trip on the ledger,
    TSLA260916C00385000, bought at 1.22 and stopped at 0.57 on 2026-09-14,
    realised -$65.00 plus $0.08 of fees -- 13.0% of the float, a qualifying day
    by $15.08.
    """
    cfg = load_config(env={})
    stop = _one_ordinary_stop_fraction(cfg)
    assert stop > cfg["consecutive_loss_day_fraction"], (
        "one ordinary stop is a qualifying losing day at these settings; if "
        "that has changed, the module docstring has to change with it")

    live = _book({THU: -65.08})
    streak = losing_streak(live, dict(cfg))
    assert streak.days and streak.days[-1].fraction > cfg[
        "consecutive_loss_day_fraction"]


def test_the_losing_day_threshold_is_never_raised_above_one_ordinary_stop():
    """The loosening that would delete this control while leaving its name.

    Raising ``consecutive_loss_day_fraction`` above the loss one stopped trade
    takes is the obvious-looking repair for the test above, and it is the
    original defect this module was written to avoid: "unreachable code wearing
    the name of a safety rule". At 0.30 two qualifying days are 60% of the
    float and the cumulative drawdown halt has already latched at 50%, so this
    one could never fire; at anything above 12.5% the Opening Drive -- the only
    path that has traded live -- can never produce a qualifying day at all.

    So the pair is pinned from below: the threshold must stay at or under one
    ordinary stop. Moving either the stop or the sizing fails here rather than
    silently changing what a "losing day" means.
    """
    cfg = load_config(env={})
    assert cfg["consecutive_loss_day_fraction"] <= _one_ordinary_stop_fraction(cfg)
    # And not so low that ordinary friction alone qualifies a day: a full day
    # of round trips runs $15-46, which is 3.0%-9.2% of a $500 float.
    assert cfg["consecutive_loss_day_fraction"] > 46.0 / cfg["capital"]


# ----------------------------------------------------- R7's friction budget
def test_an_unrealised_gain_does_not_raise_the_days_friction_budget():
    """The one direction the equity-scaled budget could loosen in.

    R7 reads ``AccountState.equity``, which the engine fills with
    ``Portfolio.float_equity(marks)`` -- **marked**, and the reserve only
    ratchets on a realised sweep, so an open winner marked up carries float
    equity above the float itself. A $250 position marked +40% took the day's
    churn cap from $25.00 to $30.00 on an unrealised number that can be gone by
    the close.

    This repository has already paid for the same shape twice -- a swept profit
    reaching ``AccountState.equity``, and a swept profit raising the proposer's
    cap -- and the answer both times was that money above the float does not
    loosen a gate. The budget is now the smaller of the mandate figure and what
    the book actually has.
    """
    cfg = load_config(env={})
    frac = cfg["daily_friction_budget_fraction"]
    mandate = cfg["capital"] * frac

    marked_up = account(equity=cfg["capital"] * 1.2,
                        friction_spent_today=mandate + 0.01)
    v = r7_friction_budget(single_leg(), ctx(account=marked_up, config=cfg))
    assert not v.passed, "an unrealised mark must not fund more churn"
    assert f"${mandate:.0f}" in v.detail


def test_the_friction_budget_tightens_with_the_book_and_never_loosens():
    """Which quantity R7 is about, pinned so the pair cannot invert again.

    config.py states a structural invariant -- R3 caps a spread at 5% of mid,
    R16 caps the day's premium at ``daily_trading_budget``, so a compliant day
    cannot cost more than $450 x 5% = $22.50 of friction, and R7's budget must
    stay above that -- and the test that guards it computes both sides from
    constants. R7 does not read a constant. It reads live float equity, so the
    invariant holds only on a book that has never lost money: at $434.92, where
    the live book stood after the 2026-09-14 stop, the budget is $21.75, which
    is already $0.75 below the ceiling the other rules allow.

    The decision recorded here is that R7 is about what is **left**, because
    that is the tighter of the two readings on a drawn-down book and a churn
    cap is not something to widen after a loss. What is added is the ceiling:
    it can never exceed the mandate figure. Both directions are asserted, so a
    later change to either end fails here.
    """
    cfg = load_config(env={})
    frac = cfg["daily_friction_budget_fraction"]

    def budget_at(equity: float) -> float:
        """The largest spend R7 allows, found by bisecting its own verdict."""
        lo, hi = 0.0, cfg["capital"] * 10.0
        for _ in range(60):
            mid = (lo + hi) / 2.0
            v = r7_friction_budget(
                single_leg(),
                ctx(account=account(equity=equity, friction_spent_today=mid),
                    config=cfg))
            lo, hi = (mid, hi) if v.passed else (lo, mid)
        return lo

    whole = budget_at(cfg["capital"])
    drawn = budget_at(cfg["capital"] * (1.0 - cfg["drawdown_halt_fraction"]))
    grown = budget_at(cfg["capital"] * 2.0)

    friction = single_leg().round_trip_friction()
    assert whole + friction == pytest.approx(cfg["capital"] * frac, abs=0.01)
    assert drawn < whole, "a drawn-down book gets a smaller churn cap"
    assert grown == pytest.approx(whole, abs=0.01), (
        "and a book above its float gets no larger one")


def test_a_clear_from_another_process_is_not_undone_by_persisting_a_stale_latch(tmp_path):
    """`record()` must run before `_persist_pending()`, not after.

    The order is the whole difference, and getting it wrong reintroduces the
    failure the memory latch exists to prevent.

    The sequence is ordinary: a halt arms while the disk is unavailable, so it
    stands only in this process's memory. The disk comes back and the latch is
    written -- but `_armed` is still set, because persisting does not clear it.
    The operator then clears the halt from a second process, which is how the
    one documented remedy works: the bot runs under launchd, `tbot --clear-halt`
    writes the file, and the running cycle learns about it only by re-reading.

    `expire_acknowledgement` persisted first and re-read second, so on the
    not-breached branch it wrote the stale payload back over the operator's
    clear *before* this process had any chance to notice it. Measured on this
    exact sequence: the file read ``halted: true`` again one cycle after the
    clear, and the desk stayed shut with no way out short of a restart.

    `record()` first drops the latch -- it is the only thing that can, via
    `_cleared_after` -- and `_persist_pending` then finds nothing pending.
    """
    data = tmp_path / "trading-bot"
    data.mkdir()
    path = data / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)

    # 1. The write fails, so the halt stands only in memory.
    shutil.rmtree(data)
    halt.arm(float_state(pf, DD_CFG, {}), UTC_NOON)
    assert halt.is_halted() and not path.exists()

    # 2. The disk comes back and the latch reaches the file. `_armed` stays
    #    set: persisting does not clear it, which is what makes it stale.
    data.mkdir()
    assert halt._persist_pending()
    assert halt._armed is not None, "the latch is still held, and now it is stale"

    # 3. The operator clears, from the second process they actually use.
    DrawdownHalt(path).clear(by="operator")
    assert not DrawdownHalt(path).record().halted, "the file says cleared"

    # 4. The next cycle finds the book recovered, so the gate calls
    #    expire_acknowledgement rather than arm.
    recovered = FloatState(
        float_amount=FLOAT, reserve=0.0, equity=300.0, float_equity=300.0,
        realised_float_equity=300.0, halt_fraction=0.50, halt_level=250.0)
    assert not recovered.breached
    halt.expire_acknowledgement(recovered)

    assert not DrawdownHalt(path).record().halted, (
        "the operator's clear was written back over by a latch this process "
        "had not yet noticed was stale -- the desk stays shut until a restart")
    assert not halt.record().halted
    assert halt._armed is None, "and the stale latch is dropped, not carried"
