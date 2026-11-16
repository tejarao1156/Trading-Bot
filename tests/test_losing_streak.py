"""Two consecutive losing days, and the approval halt they arm.

The operator asked for "$250 two consecutive days". That number cannot fire --
the float is $500 and the cumulative drawdown halt latches at $250 of float
equity, so the *first* $250 day stops the desk and a second can never happen.
Put to them, they chose the pattern instead: two consecutive trading days the
bot actually traded, each losing at least a tenth of the float.

Each test is named after the mistake it prevents. The three decisions the
implementation had to make -- what a day is, whether the latch is shared, and
what the message says -- each have tests below that would fail if the decision
were quietly reversed.
"""
import datetime as dt
import json
import sqlite3

import pytest

from tbot.broker.base import Fill
from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, load_config
from tbot.engine import Engine
from tbot.market_calendar import ET, is_trading_day
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.drawdown import DrawdownHalt, float_state
from tbot.risk.losing_streak import (
    CLEAR_COMMAND,
    ConsecutiveLossHalt,
    LossStreak,
    losing_streak,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

FLOAT = 500.0
CFG = {"consecutive_loss_days": 2, "consecutive_loss_day_fraction": 0.10,
       "capital": 500.0, "max_position_fraction": 0.50,
       "drawdown_halt_fraction": 0.50,
       "kill_switch_daily_loss_fraction": 0.50}
"""The streak thresholds, at the account this module was measured against.

Every loss here -- $100 a day twice against a 10% threshold -- was computed by
hand against a $500 float. The operator moved the live float to $1,000 on
2026-09-15 with `max_position_fraction` 0.50 -> 0.25, which left the $250
position ceiling intact but rebased what a $500 fixture book may buy. The halt
moved too, 50% -> 30%, and that is what actually broke the no-latch control:
two $100 losing days leave $300 of a $500 book, which clears a $250 halt level
and does NOT clear a $350 one, so the CUMULATIVE halt fired and refused the
candidate the control exists to prove is reachable.

Both 50%s are stated for the same reason, and neither is a stale literal. Line
148 below already asserts this module's premise against the drawdown fraction
by hand -- "the drawdown halt does not fire on this book, which is the whole
point" -- and the two must agree. The DAILY kill switch is the one that
actually broke the control when it moved to 30%: a $100 losing day against the
$300 this book has left is 33%, which clears 30% and does not clear 50%, so the
day halted and the candidate never reached a fill.

The account is stated so the mechanism keeps being tested at the size it
documents.
"""

# A Thursday and a Friday, so the weekend test can step over a real one.
THU = dt.date(2026, 9, 10)
FRI = dt.date(2026, 9, 11)
MON = dt.date(2026, 9, 14)

OPEN = dt.datetime(2026, 9, 14, 11, 0, tzinfo=ET)
"""The cycle clock for the engine tests. Inside a real session."""


def _noon(day: dt.date) -> dt.datetime:
    """Eastern midday on ``day``, which is the same Eastern *date* in UTC.

    Deliberately not midnight. `Portfolio.apply_fill` keys the day with
    `market_date`, so a fill stamped 00:30 UTC belongs to the previous Eastern
    session -- and a test that booked its losses to the wrong days would pass
    or fail for a reason that had nothing to do with the streak.
    """
    return dt.datetime(day.year, day.month, day.day, 12, 0, tzinfo=ET)


def _day(pf: Portfolio, day: dt.date, *, pnl: float, symbol: str | None = None,
         spread: float | None = None) -> None:
    """Close out ``pnl`` on ``day``: one whole round trip, both legs.

    Both legs, because `realised_by_day` gains a key only on a fill that closes
    something. A test that applied one leg would be testing a day the streak
    does not consider a day at all.
    """
    symbol = symbol or f"X{day.isoformat()}"
    at = _noon(day)
    paid, sold = 5.00, 5.00 + pnl / 100.0
    pf.apply_fill(Fill(occ_symbol=symbol, quantity=1, price=paid, fees=0.0,
                       filled_at=at))
    pf.apply_fill(Fill(occ_symbol=symbol, quantity=-1, price=sold, fees=0.0,
                       filled_at=at + dt.timedelta(minutes=1),
                       spread_at_fill=spread))


def _book(days: dict[dt.date, float]) -> Portfolio:
    pf = Portfolio(starting_cash=FLOAT)
    for day in sorted(days):
        _day(pf, day, pnl=days[day])
    return pf


def _engine(portfolio: Portfolio, *, streak: ConsecutiveLossHalt | None = None,
            config: dict | None = None, propose=None, snapshot=None,
            dry_run=True, **kw) -> Engine:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    for name in registry.sources:
        registry.get(name).record_success(
            OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)

    cfg = dict(load_config(env={}))
    cfg.update(CFG)
    if config:
        cfg.update(config)
    defaults = dict(
        ladder=ladder,
        portfolio=portfolio,
        broker=SimulatedBroker(clock=OPEN),
        config=cfg,
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot,
        propose=propose or (lambda snap, clusters, result: []),
        consecutive_loss_halt=streak,
        dry_run=dry_run,
    )
    defaults.update(kw)
    return Engine(**defaults)


def _one_candidate(snap, clusters, result):
    q = quote(bid=1.38, ask=1.42, last=1.40)
    return [OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0,
    )]


# -------------------------------------------------- the trigger, and its floor
def test_two_consecutive_losing_days_halt_the_desk(tmp_path):
    """The control the operator actually asked for, in the shape that can fire.

    $100 on Friday and $100 on Monday is 40% of the float gone with the
    cumulative halt untouched -- it waits for 50% -- and the daily kill switch
    reset overnight and said nothing. Nobody would have been told.
    """
    pf = _book({FRI: -100.0, MON: -100.0})

    # The drawdown halt does not fire on this book, which is the whole point.
    assert not float_state(pf, {"drawdown_halt_fraction": 0.50}, {}).breached

    streak = losing_streak(pf, CFG)
    assert streak.breached
    assert [d.day for d in streak.days] == [FRI, MON]

    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    result = _engine(pf, streak=halt).tick(OPEN)
    assert result.consecutive_loss_halt, "the cycle must record the refusal"
    assert halt.is_halted()


def test_one_losing_day_is_not_two_and_does_not_halt(tmp_path):
    """n=2 is the trigger, and n=1 is a bad day.

    One day firing would make this a permanent version of the daily kill
    switch: a single ordinary loser would stop the desk until a human cleared
    it, which is a different control with a different remedy.
    """
    pf = _book({MON: -100.0})
    streak = losing_streak(pf, CFG)
    assert not streak.breached
    assert len(streak.days) == 1, "the day is seen; it is just not two of them"

    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    assert _engine(pf, streak=halt).tick(OPEN).consecutive_loss_halt is None
    assert not halt.is_halted()
    assert not (tmp_path / "s.json").exists(), (
        "nothing is written for a book that has not qualified")


def test_todays_real_sixty_five_dollar_loss_does_not_halt_on_its_own():
    """The live book, 2026-09-14: -$65.00 realised and $3.00 of friction.

    Reproduced from the ledger rather than invented. That day cost **$65.00**
    of a $500 float -- 13.0% -- which is over the 10% threshold and is a
    qualifying day. It is still only one of them, and the first thing this code
    does on the live book must be nothing.

    This test read $68.00 and 13.6% until the spread was found to be counted
    twice: the $3.00 of friction is the bid-ask paid, and the -$65.00 realised
    is built from fill prices that had already crossed it. Adding them charged
    the same dollars again. The day is over the threshold either way, which is
    exactly why the error survived -- it moved the number without changing this
    answer.

    If this test ever fails, the bot has been stopped by a control that was
    supposed to need two days and fired on one.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _day(pf, dt.date(2026, 9, 14), pnl=-65.0, spread=0.06)   # $3.00 of friction

    assert pf.realised_on(dt.date(2026, 9, 14)) == pytest.approx(-65.0)
    assert pf.friction_spent(dt.date(2026, 9, 14)) == pytest.approx(3.0)

    streak = losing_streak(pf, CFG)
    assert len(streak.days) == 1
    assert streak.days[0].lost == pytest.approx(65.0)
    assert streak.days[0].fraction == pytest.approx(0.13)
    assert streak.days[0].fraction > CFG["consecutive_loss_day_fraction"], (
        "the day does qualify -- it is over the threshold")
    assert not streak.breached, "but one day is not two, so nothing halts"
    assert streak.traded_days == 1


def test_a_day_that_lost_less_than_the_threshold_does_not_count(tmp_path):
    """The reading is literal: *each* day must breach, not merely be red.

    A 9% day is a losing day and is not a 10% day, and folding it in would mean
    the threshold did not say what it says. The gap this leaves -- 10%, 9%, 10%
    -- is the cumulative drawdown halt's job and is stated in `losing_streak`.
    """
    pf = _book({FRI: -100.0, MON: -45.0})            # 20% then 9%
    streak = losing_streak(pf, CFG)
    assert not streak.breached
    assert streak.days == (), "the run ends at the most recent traded day"
    assert not _engine(pf, streak=ConsecutiveLossHalt(tmp_path / "s.json")
                       ).tick(OPEN).consecutive_loss_halt


# ------------------------------------------------------- what counts as a day
def test_a_weekend_between_two_losing_days_is_not_a_reprieve():
    """Friday and Monday are consecutive. Saturday is not a day the bot traded.

    A rule that reset over a weekend would be a rule the calendar switches off
    two days in seven, and the market being shut is not evidence about the
    strategy. The dates are asserted to be a real Friday and a real Monday with
    a genuinely closed weekend between them, so the test cannot pass by
    accident on a pair of adjacent weekdays.
    """
    assert FRI.weekday() == 4 and MON.weekday() == 0
    assert is_trading_day(FRI) and is_trading_day(MON)
    assert not is_trading_day(dt.date(2026, 9, 12))    # Saturday
    assert not is_trading_day(dt.date(2026, 9, 13))    # Sunday
    assert (MON - FRI).days == 3, "three calendar days apart"

    streak = losing_streak(_book({FRI: -60.0, MON: -60.0}), CFG)
    assert streak.breached
    assert [d.day for d in streak.days] == [FRI, MON]


def test_an_untraded_day_between_two_losing_days_is_not_a_win():
    """An untraded Wednesday is the absence of evidence, not a recovery.

    It is skipped rather than counted as a non-losing day, and the reason is
    already a rule here: periods when the system was degraded are excluded, and
    an untraded session is very often exactly that -- an outage, a dead
    critical source pinning the ladder at L2, a restart loop. Counting it as a
    reprieve would let a two-day bleed be erased by the bot being broken in the
    middle of it.
    """
    pf = _book({THU: -60.0, MON: -60.0})              # Friday never traded
    assert FRI not in pf.realised_by_day
    assert is_trading_day(FRI), "and it was a session; the bot just did not act"

    streak = losing_streak(pf, CFG)
    assert streak.breached
    assert [d.day for d in streak.days] == [THU, MON]


def test_a_day_that_only_opened_a_position_does_not_break_the_streak():
    """Regression against a definition that read `friction_by_day` as well.

    `realised_by_day` gains a key only on a fill that *closes* something, so a
    day the bot bought and held has no outcome. Had "active" been the union of
    the two dicts, such a day would have arrived carrying a friction-only loss
    of a few dollars -- under the threshold -- and would have broken a genuine
    streak on the strength of an opening commission.
    """
    pf = _book({THU: -60.0})
    # Friday: an entry, still open, with real spread paid.
    pf.apply_fill(Fill(occ_symbol="HELD", quantity=1, price=4.00, fees=0.0,
                       filled_at=_noon(FRI), spread_at_fill=0.10))
    _day(pf, MON, pnl=-60.0)

    assert FRI in pf.friction_by_day, "the friction is really there"
    assert FRI not in pf.realised_by_day, "and the day still has no outcome"

    streak = losing_streak(pf, CFG)
    assert streak.breached
    assert [d.day for d in streak.days] == [THU, MON]


def test_a_winning_day_breaks_the_streak(tmp_path):
    """A day the bot made money is evidence, and it is evidence against."""
    pf = _book({THU: -60.0, FRI: +80.0, MON: -60.0})
    streak = losing_streak(pf, CFG)
    assert not streak.breached
    assert [d.day for d in streak.days] == [MON], "the run restarts at Monday"

    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    assert _engine(pf, streak=halt).tick(OPEN).consecutive_loss_halt is None
    assert not halt.is_halted()


def test_a_flat_day_breaks_the_streak():
    """Zero realised is not a loss, so it is not a link in the chain."""
    streak = losing_streak(_book({THU: -60.0, FRI: 0.0, MON: -60.0}), CFG)
    assert not streak.breached
    assert [d.day for d in streak.days] == [MON]


def test_a_day_spent_on_bid_ask_is_a_losing_day_without_charging_it_twice():
    """Churn shows up as a loss because the fill prices already carry it.

    This test used to build two round trips whose fill prices were **exactly
    flat** and then assert a $60 loss out of `friction_by_day` alone. Those
    fills cannot occur: you pay the ask and you receive the bid, so a round
    trip that crossed $30 of spread is a round trip whose recorded prices are
    $30 apart. The old shape modelled bid-ask as a cost on top of the prices
    that already contained it, which is how both this halt and the kill switch
    came to fire at roughly half the loss they claimed.

    So: two real round trips a day, each buying the $5.30 ask and selling the
    $5.00 bid on a $0.30 spread. The account is $60 a day poorer, the day is
    12% of a $500 float, and two of them halt -- the same conclusion the old
    test reached, now for a reason that survives contact with a venue.
    """
    pf = Portfolio(starting_cash=FLOAT)
    for day in (FRI, MON):
        _day(pf, day, pnl=-30.0, symbol=f"A{day}", spread=0.30)
        _day(pf, day, pnl=-30.0, symbol=f"B{day}", spread=0.30)
        assert pf.realised_on(day) == pytest.approx(-60.0)
        assert pf.friction_spent(day) == pytest.approx(30.0), (
            "the churn counter still measures bid-ask, and R7 still needs it")

    streak = losing_streak(pf, CFG)
    assert streak.breached, "$60 a day of crossed spread is not a flat day"
    assert streak.days[0].lost == pytest.approx(60.0), (
        "$60 of spread paid is a $60 loss, not $90 and not $120")


def test_the_streak_is_measured_against_the_float_not_current_equity():
    """The float is the mandate and never grows, so the threshold is constant.

    Measured against *current* float equity the same two days would halt or not
    depending on when the question was asked, and the threshold would shrink
    exactly as the account did. The latch is durable and re-evaluated from a
    rebuilt book on every restart, so the answer has to be a pure function of
    the ledger.
    """
    pf = _book({FRI: -55.0, MON: -55.0})
    assert pf.float_equity() == pytest.approx(390.0)

    streak = losing_streak(pf, CFG)
    assert streak.float_amount == pytest.approx(FLOAT)
    # 55/500 = 11%, which breaches. Against the *current* $390 it would be 14%,
    # and against equity as it stood before each day it would be different
    # again -- three answers for one pair of days.
    assert streak.days[0].fraction == pytest.approx(0.11)
    assert streak.breached


def test_the_threshold_is_a_ratio_and_never_the_operators_dollars():
    """$50 is what 10% of *this* float happens to be, and nothing more.

    Hard-coding the example's dollars would break silently the moment the float
    moved, and in the loosening direction: a $5,000 float would halt on a 1%
    day. The configuration carries the ratio and the dollars are derived.
    """
    import inspect

    from tbot.risk import losing_streak as module

    assert DEFAULTS["consecutive_loss_day_fraction"] == 0.10
    assert DEFAULTS["consecutive_loss_days"] == 2
    src = inspect.getsource(module.losing_streak) + inspect.getsource(
        module.LossDay)
    assert "50" not in src.replace("0.50", "").replace("$50", ""), (
        "no dollar figure may be computed in the reading")

    big = Portfolio(starting_cash=5_000.0, float_amount=5_000.0)
    _day(big, FRI, pnl=-100.0)
    _day(big, MON, pnl=-100.0)
    assert not losing_streak(big, CFG).breached, (
        "$100 a day is 2% of a $5,000 float, not 20% of a $500 one")


# ----------------------------------------------------------- the latch itself
def test_the_halt_survives_a_restart(tmp_path):
    """A halt held in memory is a halt that lasts until the next crash.

    This bot has restarted twenty-two times in a fortnight. The file is the
    halt; a new process reading it sees the same episode, armed at the same
    moment.
    """
    path = tmp_path / "losing_streak_halt.json"
    pf = _book({FRI: -100.0, MON: -100.0})

    first = ConsecutiveLossHalt(path)
    assert first.arm(losing_streak(pf, CFG), _noon(MON).astimezone(dt.UTC))
    armed_at = first.record().armed_at

    reborn = ConsecutiveLossHalt(path)
    assert reborn.is_halted(), "the halt did not survive the restart"
    assert reborn.record().armed_at == armed_at


def test_the_streak_is_rebuilt_from_the_fill_ledger_after_a_restart(tmp_path):
    """`Portfolio` is replayed at every boot, so `realised_by_day` must be too.

    Confirmed rather than assumed: the fills go through the real ledger tables
    and come back through `rebuild_portfolio`, and the streak read off the
    rebuilt book is identical to the streak read off the live one. Without this
    the halt would arm on Tuesday, the process would restart, and the rebuilt
    book would have no days to arm on.
    """
    from tbot.storage.db import connect, migrate
    from tbot.storage.trades import rebuild_portfolio, record_order

    live = _book({FRI: -100.0, MON: -100.0})

    conn = connect(str(tmp_path / "t.sqlite3"))
    migrate(conn)
    # Real OCC symbols, because `record_order` upserts the contract dimension
    # from the parsed symbol and silently skips a fill it cannot parse -- which
    # is how a ledger test can pass with an empty ledger.
    for n, (day, occ, qty, price) in enumerate([
            (FRI, "TSLA260918C00380000", 1, 5.00),
            (FRI, "TSLA260918C00380000", -1, 4.00),
            (MON, "TSLA260925C00390000", 1, 5.00),
            (MON, "TSLA260925C00390000", -1, 4.00)]):
        assert record_order(conn, _placed(f"k{n}", occ, qty, price, day),
                            underlying="TSLA")

    rebuilt = rebuild_portfolio(conn, FLOAT)
    assert rebuilt.realised_by_day == live.realised_by_day, (
        "the ledger replay must reproduce the days exactly")
    assert set(rebuilt.realised_by_day) == {FRI, MON}

    replayed = losing_streak(rebuilt, CFG)
    assert replayed.breached, (
        "a halt armed on Tuesday must still be armable after a restart")
    assert replayed.day_keys == losing_streak(live, CFG).day_keys


def _placed(key, symbol, qty, price, day):
    from tbot.broker.base import OrderStatus, PlacedOrder

    at = _noon(day) + dt.timedelta(minutes=0 if qty > 0 else 1)
    return PlacedOrder(
        order_id=f"o-{key}", idempotency_key=key, status=OrderStatus.FILLED,
        intent=OrderIntent(
            legs=[Leg(quote=quote(bid=price - 0.01, ask=price + 0.01,
                                  last=price, occ_symbol=symbol),
                      side=Side.BUY if qty > 0 else Side.SELL)],
            quantity=abs(qty), limit_price=price, submitted_at=at),
        submitted_at=at,
        fills=[Fill(occ_symbol=symbol, quantity=qty, price=price, fees=0.0,
                    filled_at=at)])


def test_an_unreadable_streak_halt_file_reads_as_halted(tmp_path):
    """Read as absent, a damaged file puts money back in the market.

    Inherited from `DrawdownHalt` rather than re-implemented, and asserted here
    because inheritance is exactly the sort of thing a later refactor breaks
    without noticing. The message names this halt and this command, not the
    drawdown's -- an operator sent to the wrong command lifts nothing.
    """
    path = tmp_path / "losing_streak_halt.json"
    path.write_text("{ not json at all")
    halt = ConsecutiveLossHalt(path)

    assert halt.is_halted()
    reason = halt.record().reason
    assert "consecutive losing days" in reason
    assert CLEAR_COMMAND in reason


def test_arming_a_standing_streak_halt_is_idempotent_on_its_episode(tmp_path):
    """"Halted since 10:14" is the one fact the record exists to keep.

    `tick` arms on every cycle the condition holds, which is once a minute for
    as long as it stands. A write on each would walk `armed_at` forward and an
    operator could not tell a fortnight-old halt from a fresh one.
    """
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    streak = losing_streak(_book({FRI: -100.0, MON: -100.0}), CFG)

    assert halt.arm(streak, _noon(MON).astimezone(dt.UTC))
    first = halt.record().armed_at
    assert not halt.arm(streak, _noon(MON).astimezone(dt.UTC)
                        + dt.timedelta(hours=3))
    assert halt.record().armed_at == first


def test_an_unqualified_streak_is_never_armed(tmp_path):
    """The mistake the drawdown halt already made once, guarded here first.

    That one armed on whatever it was handed, so a whole undrawn $500 float was
    halted at 0.0% on its first cycle and every later run started shut. A
    control that can stop the desk on no evidence is worse than no control.
    """
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    whole = losing_streak(Portfolio(starting_cash=FLOAT), CFG)
    assert not whole.breached
    assert not halt.arm(whole, _noon(MON).astimezone(dt.UTC))
    assert not halt.is_halted()
    assert not (tmp_path / "s.json").exists()

    one_day = losing_streak(_book({MON: -100.0}), CFG)
    assert not halt.arm(one_day, _noon(MON).astimezone(dt.UTC))
    assert not halt.is_halted()


def test_the_halt_file_is_written_atomically(tmp_path):
    """A half-written halt looks valid and is not, and it gates money.

    Inherited from `DrawdownHalt._write`: temporary file in the same directory,
    fsync, `os.replace`. A rename inside one filesystem is atomic, so a reader
    sees the whole old file or the whole new one and never a prefix.
    """
    path = tmp_path / "losing_streak_halt.json"
    halt = ConsecutiveLossHalt(path)
    halt.arm(losing_streak(_book({FRI: -100.0, MON: -100.0}), CFG),
             _noon(MON).astimezone(dt.UTC))

    payload = json.loads(path.read_text())
    assert payload["halted"] is True
    assert [d["day"] for d in payload["state"]["days"]] == [
        FRI.isoformat(), MON.isoformat()]
    assert payload["state"]["float"] == 500.0
    assert not list(tmp_path.glob("*.tmp")), "no temporary file is left behind"


# ---------------------------------------------------------------- the clear
def test_clearing_the_streak_halt_takes_an_explicit_operator_act(tmp_path):
    """Nothing in the system may clear it, and no route can.

    The condition is "the last two sessions both bled", and no amount of
    waiting says whether that is variance or a broken thesis. A thousand more
    cycles must not lift it, and neither may the dashboard -- a page that could
    clear a halt is a second path into the market.
    """
    from tbot.risk import losing_streak as module
    from tbot.web.api import create_app

    pf = _book({FRI: -100.0, MON: -100.0})
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(pf, streak=halt)
    for _ in range(3):
        assert eng.tick(OPEN).consecutive_loss_halt
    assert halt.is_halted()

    routes = {getattr(r, "path", "") for r in create_app(_dashboard(pf, halt)).routes}
    assert "/api/drawdown" in routes
    assert not any("clear" in p or "streak" in p for p in routes), (
        "the streak halt is reachable from the page for reading and no more")

    assert module.main([], halt=halt) == 1, (
        "reading alone must not clear it, and must exit non-zero while halted")
    assert halt.is_halted()

    assert module.main(["--clear", "--by", "operator"], halt=halt) == 0
    assert not halt.is_halted()
    record = halt.record()
    assert record.cleared_by == "operator" and record.cleared_at


def test_a_cleared_streak_is_not_re_armed_by_the_days_it_acknowledged(tmp_path,
                                                                     snapshot):
    """A remedy that undoes itself on the next cycle is not a remedy.

    Those two days are still there the moment the latch is lifted. Without the
    acknowledgement the next cycle would arm on the same two, having moved no
    money, so the one documented command in the whole system would do nothing
    and look like an action -- worse than having no command at all.

    This is the streak's analogue of the drawdown's `resume_below`, and it has
    to be its own field because a run of days is not an equity level.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(pf, streak=halt, snapshot=snapshot)
    assert eng.tick(OPEN).consecutive_loss_halt, "it halts"

    assert halt.clear(by="operator")
    assert halt.record().acknowledged_days == (FRI.isoformat(), MON.isoformat())

    for _ in range(3):
        assert eng.tick(OPEN).consecutive_loss_halt is None
    assert not halt.is_halted()


def test_a_cleared_streak_arms_again_on_a_further_losing_day(tmp_path, snapshot):
    """Clearing acknowledges *these* days and no further ones.

    A third consecutive bad day after the operator said continue is new
    information, and a loss taken after they looked is a fact they have not
    seen.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(pf, streak=halt, snapshot=snapshot)
    eng.tick(OPEN)
    halt.clear(by="operator")
    assert eng.tick(OPEN).consecutive_loss_halt is None

    _day(pf, dt.date(2026, 9, 15), pnl=-60.0)
    result = eng.tick(OPEN)
    assert result.consecutive_loss_halt, (
        "a day the operator has not seen stops it again")
    assert halt.is_halted()
    assert dt.date(2026, 9, 15).isoformat() in result.consecutive_loss_halt


def test_a_cleared_streak_does_not_re_arm_on_a_day_that_broke_it(tmp_path,
                                                                 snapshot):
    """After a clear, a winning day is still a winning day.

    The acknowledgement is not a suspension of the rule. The run has to build
    again from scratch, and one good session is enough to end it.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    eng = _engine(pf, streak=halt, snapshot=snapshot)
    eng.tick(OPEN)
    halt.clear(by="operator")

    _day(pf, dt.date(2026, 9, 15), pnl=+40.0)
    assert eng.tick(OPEN).consecutive_loss_halt is None
    assert losing_streak(pf, CFG).days == ()


# --------------------------------------------------- one latch or two, and why
def test_clearing_one_halt_never_clears_the_other(tmp_path):
    """Two conditions, two files, two commands. This is decision two.

    Sharing one latch would mean the single documented clear lifted whichever
    condition happened to be standing, including one the operator had never
    been shown. The two clears also do different things: a drawdown clear
    records the equity it was acknowledged at and re-arms below it, and a
    streak has no equity level at all -- it has a set of days.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    _day(pf, dt.date(2026, 9, 15), pnl=-160.0)   # now the float is halved too

    drawdown = DrawdownHalt(tmp_path / "drawdown_halt.json")
    streak = ConsecutiveLossHalt(tmp_path / "losing_streak_halt.json")
    assert drawdown.path != streak.path

    assert drawdown.arm(float_state(pf, {"drawdown_halt_fraction": 0.50}, {}),
                        _noon(MON).astimezone(dt.UTC))
    assert streak.arm(losing_streak(pf, CFG), _noon(MON).astimezone(dt.UTC))
    assert drawdown.is_halted() and streak.is_halted()

    assert drawdown.clear(by="operator")
    assert not drawdown.is_halted()
    assert streak.is_halted(), (
        "the drawdown clear must not lift a condition nobody has read")

    assert streak.clear(by="operator")
    assert not streak.is_halted()


def test_a_single_clear_command_names_every_halt_before_lifting_it(tmp_path,
                                                                   capsys,
                                                                   monkeypatch):
    """`tbot --clear-halt` is the operator's one "start again", and it is loud.

    It lifts both approval halts, because "wait for my approval to start again"
    is one decision. The requirement it has to meet is that it never lifts
    something the operator has not seen, so each halt's whole reason and its
    own clear command are printed *before* it is written.
    """
    from tbot.app import main as app_main

    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    pf = _book({FRI: -100.0, MON: -100.0})
    _day(pf, dt.date(2026, 9, 15), pnl=-160.0)
    DrawdownHalt(tmp_path / "drawdown_halt.json").arm(
        float_state(pf, {"drawdown_halt_fraction": 0.50}, {}),
        _noon(MON).astimezone(dt.UTC))
    ConsecutiveLossHalt(tmp_path / "losing_streak_halt.json").arm(
        losing_streak(pf, CFG), _noon(MON).astimezone(dt.UTC))

    assert app_main(["--clear-halt"]) == 0
    out = capsys.readouterr().out
    assert "cumulative drawdown halt" in out
    assert "consecutive losing days halt" in out
    assert "drawdown halt" in out and CLEAR_COMMAND.split(" --")[0] in out
    # Both days are named before either is forgiven.
    assert FRI.isoformat() in out and MON.isoformat() in out

    assert not DrawdownHalt(tmp_path / "drawdown_halt.json").is_halted()
    assert not ConsecutiveLossHalt(
        tmp_path / "losing_streak_halt.json").is_halted()


def test_clearing_one_halt_reports_that_the_other_still_shuts_the_desk(
        tmp_path, capsys, monkeypatch):
    """An exit code of zero while the desk is shut is a lie a script believes.

    Clearing the drawdown alone while the streak halt stands leaves the bot
    exactly as unable to open a position as it was, and an operator who read
    "cleared" and walked away would be wrong about the one thing they came to
    check.
    """
    from tbot.risk import drawdown as drawdown_mod

    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    pf = _book({FRI: -100.0, MON: -100.0})
    _day(pf, dt.date(2026, 9, 15), pnl=-160.0)
    DrawdownHalt(tmp_path / "drawdown_halt.json").arm(
        float_state(pf, {"drawdown_halt_fraction": 0.50}, {}),
        _noon(MON).astimezone(dt.UTC))
    ConsecutiveLossHalt(tmp_path / "losing_streak_halt.json").arm(
        losing_streak(pf, CFG), _noon(MON).astimezone(dt.UTC))

    assert drawdown_mod.main(["--clear"]) == 1, "the desk is still shut"
    out = capsys.readouterr().out
    assert "THE DESK IS STILL SHUT" in out
    assert CLEAR_COMMAND in out
    assert not DrawdownHalt(tmp_path / "drawdown_halt.json").is_halted()
    assert ConsecutiveLossHalt(
        tmp_path / "losing_streak_halt.json").is_halted()


# ------------------------------------------------------------- the engine gate
def test_exits_still_run_while_the_streak_halt_stands(tmp_path, snapshot):
    """A bot that cannot close what it holds has the failure backwards.

    A halted desk may not add risk and must still be able to shed it. This is
    the distinction the venue halt gets right for the opposite reason: there
    the venue is unreachable so an exit cannot be sent either, and here the
    venue is reachable and the desk is simply choosing not to buy.
    """
    held = next(q for q in snapshot.quotes
                if q.bid and q.bid > 0.5 and q.open_interest > 200)
    pf = _book({FRI: -100.0, MON: -100.0})
    pf.apply_fill(Fill(occ_symbol=held.occ_symbol, quantity=1, price=4.00,
                       fees=0.0, filled_at=_noon(MON)))

    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    result = _engine(pf, streak=halt, propose=_one_candidate, snapshot=snapshot,
                     marks=lambda: {held.occ_symbol: 1.00}).tick(OPEN)

    assert result.consecutive_loss_halt, "the desk is halted"
    assert result.candidates == 0, "and the proposer was never asked"
    assert not result.orders
    assert result.exits, "but the exit rules still ran on what it holds"
    assert any(held.occ_symbol in line for line in result.exits)


def test_a_halted_cycle_records_a_refusal_rather_than_raising(tmp_path, snapshot):
    """A cycle never raises. A halt is a recorded refusal, not an exception.

    A control that could itself fail the cycle would be a new way to stop
    trading rather than a limit on it -- and because the loop catches and
    continues, it would look like nothing at all.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    result = _engine(pf, streak=halt, propose=_one_candidate,
                     snapshot=snapshot).tick(OPEN)

    assert result.elapsed_s >= 0.0 and result.level is not None
    assert halt.is_halted(), "the cycle latched it rather than raising"
    assert "LOSING STREAK HALT" in result.summary()


def test_an_unreadable_file_shuts_the_cycle_rather_than_opening_it(tmp_path,
                                                                   snapshot):
    """The gate must not open the desk on an error it could not read."""
    path = tmp_path / "s.json"
    path.write_text("{ broken")
    result = _engine(_book({MON: +100.0}), streak=ConsecutiveLossHalt(path),
                     propose=_one_candidate, snapshot=snapshot).tick(OPEN)
    assert result.consecutive_loss_halt, (
        "a whole book with an unreadable latch still refuses to open")
    assert result.candidates == 0


def test_an_engine_without_a_streak_latch_behaves_exactly_as_before(snapshot):
    """Optional, so the lab, a replay and every existing test are untouched."""
    result = _engine(_book({FRI: -100.0, MON: -100.0}), streak=None,
                     propose=_one_candidate, snapshot=snapshot).tick(OPEN)
    assert result.consecutive_loss_halt is None
    assert result.candidates == 1


def test_the_refusal_log_files_a_streak_halt_under_its_own_code(tmp_path,
                                                                snapshot):
    """Not DRAWDOWN_HALT, because the two have different clear commands.

    An operator reading a column of DRAWDOWN_HALT would run the drawdown clear
    against a streak halt and lift nothing -- a remedy that silently does not
    work, which is the failure this repository has already paid for once with a
    settings row logged as refused on every cycle until nobody read the log.
    """
    from tbot.app import _refusal_code

    result = _engine(_book({FRI: -100.0, MON: -100.0}),
                     streak=ConsecutiveLossHalt(tmp_path / "s.json"),
                     snapshot=snapshot).tick(OPEN)
    assert _refusal_code(result.consecutive_loss_halt) == "LOSING_STREAK_HALT"
    assert {_refusal_code(e) for e in result.errors} >= {"LOSING_STREAK_HALT"}


def test_the_engine_is_actually_wired_with_a_streak_latch(tmp_path, monkeypatch):
    """A component that is built, tested and never called is not a feature.

    The call path, traced from the entry point: `app.build` constructs the latch
    pointed at the data directory, hands it to the `Engine` it returns and to
    the dashboard for reading, and `tick` consults it. This repository has
    shipped a reflection log with no writer and a calibrator with no caller,
    both with passing tests.
    """
    from tbot.app import build

    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TBOT_SQLITE_PATH", str(tmp_path / "t.sqlite3"))
    app = build()
    try:
        assert isinstance(app.engine.consecutive_loss_halt, ConsecutiveLossHalt)
        assert app.engine.consecutive_loss_halt.path.parent == tmp_path
        assert app.engine.consecutive_loss_halt.path.name == \
            "losing_streak_halt.json"
        assert app.dashboard.consecutive_loss_halt is \
            app.engine.consecutive_loss_halt
        assert app.engine.consecutive_loss_halt.path != \
            app.engine.drawdown_halt.path, "two conditions, two latches"
    finally:
        app.close()


# ----------------------------------------------------------------- the message
def test_the_message_names_the_days_the_amounts_the_threshold_and_the_command(
        tmp_path, snapshot):
    """Decision three. A warning that names a problem and not its remedy gets
    read once, and this repository has already paid for that.

    Everything an operator needs to act is in the one sentence the refusal log
    stores and the log line carries: which days, what each cost, what the limit
    is, and the exact command that lifts it.
    """
    pf = _book({FRI: -110.0, MON: -95.0})
    result = _engine(pf, streak=ConsecutiveLossHalt(tmp_path / "s.json"),
                     snapshot=snapshot).tick(OPEN)
    message = result.consecutive_loss_halt
    assert message

    assert FRI.isoformat() in message and MON.isoformat() in message
    assert "$110.00" in message and "$95.00" in message     # the amounts
    assert "41.0%" in message                               # 205/500 in all
    assert "10% of the $500.00 float" in message            # the threshold
    assert "2 such day(s) in a row" in message              # the limit
    assert CLEAR_COMMAND in message                         # the remedy
    assert "exits still run" in message
    assert "survives restarts" in message
    # The refusal the rejection table stores is cut at 400 characters, so the
    # remedy has to be inside that however long the evidence gets.
    assert CLEAR_COMMAND in message[:400]


def test_the_message_never_claims_the_drawdown_halt_has_not_fired(tmp_path):
    """Found on a live run of `tbot --clear-halt`, not in review.

    The first wording ended "the cumulative drawdown halt measures how much of
    the float is gone **and has not fired**". This module has no way of knowing
    that: the two latches are separate files and nothing here reads the other
    one. It was true in the case the control exists for and false the instant
    both conditions held at once -- which is exactly the case an operator is
    reading it in. A halt message that states something false about the state
    of the desk is worse than one that says less.
    """
    pf = _book({FRI: -100.0, MON: -160.0})            # over 50% as well
    assert float_state(pf, {"drawdown_halt_fraction": 0.50}, {}).breached, (
        "both conditions hold on this book, which is the case that caught it")

    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    halt.arm(losing_streak(pf, CFG), _noon(MON).astimezone(dt.UTC))
    reason = halt.record().reason

    assert "has not fired" not in reason
    assert "not a total" in reason, "it still says what kind of trigger it is"


def test_the_recorded_message_fits_the_rejection_column(tmp_path):
    """`_record_refusals` truncates a detail at 400 characters.

    A message whose remedy is cut off by its own evidence is the failure this
    control exists not to be. The day list is capped for exactly this reason,
    so the command survives even on a long run.
    """
    pf = Portfolio(starting_cash=FLOAT)
    for n in range(8):
        _day(pf, dt.date(2026, 9, 1) + dt.timedelta(days=n), pnl=-60.0)

    streak = losing_streak(pf, CFG)
    assert len(streak.days) == 8, "the whole run is measured"
    halt = ConsecutiveLossHalt(tmp_path / "s.json")
    halt.arm(streak, _noon(MON).astimezone(dt.UTC))
    reason = halt.record().reason

    assert "not shown" in reason, "the list is elided rather than unbounded"
    # The remedy comes before the evidence, so no run is long enough to push it
    # out of the column. The first draft put it last and an eight-day run did
    # exactly that, leaving a halt in the rejection table with no way out of it.
    assert CLEAR_COMMAND in reason[:400], (
        "the remedy must survive the 400-character rejection column")
    assert reason.index(CLEAR_COMMAND) < reason.index("2026-09"), (
        "the command must come before the days, not after them")
    # The file still carries every day, whatever the sentence elides.
    payload = json.loads((tmp_path / "s.json").read_text())
    assert len(payload["state"]["days"]) == 8


def test_it_fires_on_two_days_by_design_and_says_so_where_it_will_be_read():
    """Nobody may "fix" this later by raising it to the sample floor.

    "Nothing adapts below its sample floor, thirty observations minimum"
    governs statistics -- a win rate, a calibration, a learned weight. This is a
    risk control and it adapts nothing; thirty consecutive 10% losing days is a
    float that no longer exists. The reasoning lives in the module docstring so
    the next reader finds it before changing the number.
    """
    from tbot.risk import losing_streak as module

    doc = module.__doc__ or ""
    assert "n=2" in doc and "sample floor" in doc
    assert "risk control" in doc


# -------------------------------------------------------------- configuration
def test_a_settings_row_cannot_disable_the_streak_halt():
    """Turning off the control that waits for a human is not a table's call.

    Zero is outside both ranges, so a row is refused rather than clamped. The
    host can still do it with an environment variable, which is this host
    speaking about this host.
    """
    from tbot.config import load_config
    from tbot.storage.config_table import BOUNDS, validate_overlay

    assert DEFAULTS["consecutive_loss_day_fraction"] > 0.0
    assert DEFAULTS["consecutive_loss_days"] >= 2
    for key in ("consecutive_loss_day_fraction", "consecutive_loss_days"):
        low, _high = BOUNDS[key]
        assert low > 0, f"{key}: zero must be outside the range"

    accepted, complaints = validate_overlay(
        {"consecutive_loss_day_fraction": 0.0, "consecutive_loss_days": 0},
        DEFAULTS)
    assert not accepted
    assert len(complaints) == 2

    # One day would make this a permanent daily kill switch, which is a
    # different control with a different remedy.
    accepted, _ = validate_overlay({"consecutive_loss_days": 1}, DEFAULTS)
    assert "consecutive_loss_days" not in accepted

    # The host may still switch it off, and the reading honours that.
    cfg = load_config(env={"TBOT_CONSECUTIVE_LOSS_DAYS": "0"})
    assert cfg["consecutive_loss_days"] == 0
    assert not losing_streak(_book({FRI: -100.0, MON: -100.0}), cfg).breached


def test_a_disabled_control_says_so_rather_than_halting_everything():
    """Zero must read as "no limit", never as "halt immediately"."""
    off = losing_streak(_book({FRI: -100.0, MON: -100.0}),
                        {"consecutive_loss_days": 0,
                         "consecutive_loss_day_fraction": 0.0})
    assert not off.breached and off.days == ()
    assert "disabled" in off.describe()


def test_the_reading_never_raises_on_a_broken_configuration():
    """A control that could fail a cycle is a new way to stop trading."""
    for cfg in ({}, {"consecutive_loss_days": "two"},
                {"consecutive_loss_day_fraction": None},
                {"consecutive_loss_days": 2,
                 "consecutive_loss_day_fraction": "a tenth"}):
        assert isinstance(losing_streak(_book({MON: -100.0}), cfg), LossStreak)


# ------------------------------------------------------------- the dashboard
def _dashboard(portfolio: Portfolio, halt: ConsecutiveLossHalt | None = None):
    from tbot.web.api import DashboardState

    state = DashboardState(config={**load_config(env={}), **CFG},
                           portfolio=portfolio, registry=SourceRegistry(),
                           snapshot=None)
    state.consecutive_loss_halt = halt
    return state


def test_the_dashboard_shows_the_streak_before_it_becomes_a_halt(tmp_path):
    """One losing day is the warning, and the panel has to carry it.

    A page that appeared only once the halt had armed would give the operator
    no notice at all -- and the live book today is exactly that case: one day,
    over the threshold, and nothing halted. The threshold is served in dollars
    as well because the operator asked in dollars, derived from the float every
    time so it cannot go stale.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    pf = _book({MON: -100.0})
    client = TestClient(create_app(_dashboard(pf, ConsecutiveLossHalt(
        tmp_path / "s.json"))))
    body = client.get("/api/drawdown").json()["consecutive_losses"]

    assert body["latched"] is False and body["breached"] is False
    assert body["required"] == 2 and len(body["days"]) == 1
    assert body["days"][0]["day"] == MON.isoformat()
    assert body["day_threshold_dollars"] == pytest.approx(50.0)
    assert body["clear_command"] == CLEAR_COMMAND


def test_a_page_with_no_streak_latch_says_so_rather_than_saying_not_halted():
    """An engine with the numbers and no latch cannot halt.

    Rendering that as "not halted" would be the dashboard asserting a safety
    property nobody had built.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import create_app

    client = TestClient(create_app(_dashboard(_book({MON: -100.0}), None)))
    body = client.get("/api/drawdown").json()["consecutive_losses"]
    assert body["latched"] is None, "never False -- it cannot halt at all"
    assert "no losing-streak latch is wired" in body["why"]


def test_the_dashboard_still_has_no_route_that_writes(tmp_path):
    """The read-only rule, restated for the new latch.

    An interface that can act on the bot is a second path to trading that
    bypasses the risk engine, and a button that cleared this halt would be
    precisely that.
    """
    from tbot.web.api import create_app

    app = create_app(_dashboard(_book({FRI: -100.0, MON: -100.0}),
                                ConsecutiveLossHalt(tmp_path / "s.json")))
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        path = getattr(route, "path", route)
        if path in pinned_write_paths:
            assert methods - {"GET", "HEAD", "OPTIONS"} == {"POST"}, f"{path} accepts {methods}"
            continue
        assert not (methods - {"GET", "HEAD", "OPTIONS"}), f"{path} accepts {methods}"


def test_sqlite_is_not_needed_to_read_a_streak():
    """The reading is pure: a book and a config dict, and nothing else.

    No connection, no network, no clock. That is what lets it run identically
    in a replay, in the lab and on the live loop, and it is why the answer does
    not change between a Sunday and a Tuesday.
    """
    pf = _book({FRI: -100.0, MON: -100.0})
    before = losing_streak(pf, CFG)
    later = losing_streak(pf, CFG)
    assert before.as_json() == later.as_json()
    assert not isinstance(getattr(pf, "conn", None), sqlite3.Connection)
