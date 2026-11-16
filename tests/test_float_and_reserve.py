"""The float, the reserve that ratchets, and the halt that waits for a human.

The operator described this model by worked example and then said "that is how
you have to work". The example is reproduced literally below, step by step,
because every part of it is load-bearing and the failure mode of getting it
wrong is silent: the float grows, every gate sizes off more money than the
operator authorised, and nothing anywhere says so.

Each test is named after the mistake it prevents.
"""
import dataclasses
import datetime as dt
import json
import math

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.broker.simulator import SimulatedBroker
from tbot.config import DEFAULTS, load_config
from tbot.engine import Engine
from tbot.market_calendar import ET
from tbot.ops.health import CapabilityLadder, SourceRegistry
from tbot.risk.drawdown import (
    CLEAR_COMMAND,
    DrawdownHalt,
    FloatState,
    float_state,
)
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tests.test_risk_rules import quote

OPEN = dt.datetime(2026, 9, 3, 11, 0, tzinfo=ET)
UTC_NOON = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)

FLOAT = 500.0
HALT_FRACTION = 0.50
CFG = {"drawdown_halt_fraction": HALT_FRACTION}

LIVE = {**load_config(env={}),
        "drawdown_halt_fraction": HALT_FRACTION,
        "kill_switch_daily_loss_fraction": HALT_FRACTION}
"""The live configuration, at the halt this module was measured against.

Every figure here -- a $250 halt level on a $500 float, $130 of float equity,
the distance to the halt -- was computed by hand against a 50% halt. On
2026-09-15 the operator split the configuration in two: the paper desk halts at
80% so a learning run is not truncated on money that is not at risk, and the
production profile halts at 30%. Neither is this module's subject.

So the halt is stated and everything else is read. A change to the delta band
or the exit ladder still reaches these tests, which is where it should.
"""


def _fill(symbol: str, qty: int, price: float, minute: int,
          fees: float = 0.0) -> Fill:
    return Fill(
        occ_symbol=symbol, quantity=qty, price=price, fees=fees,
        filled_at=UTC_NOON + dt.timedelta(minutes=minute),
    )


def _round_trip(pf: Portfolio, symbol: str, *, paid: float, sold: float,
                minute: int) -> None:
    """One whole trade: buy a contract at ``paid``, sell it at ``sold``.

    Both legs, deliberately. A reserve computed from an open position would be
    a reserve built on an unrealised gain, and the point of these tests is that
    it is not.
    """
    pf.apply_fill(_fill(symbol, 1, paid, minute))
    pf.apply_fill(_fill(symbol, -1, sold, minute + 1))


# ----------------------------------------------------- the operator's example
def test_the_operators_four_step_example_end_to_end():
    """Float 500. Two winners swept, then a loser the reserve must not cover.

        1. float 500, reserve 0, equity 500
        2. trade 250, it doubles, +250 realised -> equity 750
           sweep -> reserve 250, float_equity 500   (the float never grows)
        3. +100 more -> equity 850, reserve 350, float_equity 500
        4. -250 -> equity 600, reserve STAYS 350, float_equity 250 -> HALT

    Step 4 is the point of the whole model, and it is the step a naive
    implementation gets wrong: `reserve = equity - float` without the running
    maximum would drop the reserve to 100 on the loss, leave float_equity at
    500, and report a book that had lost $250 as completely unharmed.
    """
    pf = Portfolio(starting_cash=FLOAT)

    # 1.
    assert pf.equity() == pytest.approx(500.0)
    assert pf.reserve == pytest.approx(0.0)
    assert pf.float_equity() == pytest.approx(500.0)

    # 2. $250 into one contract, and it doubles.
    _round_trip(pf, "A", paid=2.50, sold=5.00, minute=0)
    assert pf.equity() == pytest.approx(750.0)
    assert pf.reserve == pytest.approx(250.0)
    assert pf.float_equity() == pytest.approx(500.0), "the float never grows"

    # 3. $100 more.
    _round_trip(pf, "B", paid=1.00, sold=2.00, minute=10)
    assert pf.equity() == pytest.approx(850.0)
    assert pf.reserve == pytest.approx(350.0)
    assert pf.float_equity() == pytest.approx(500.0)

    # 4. A $250 loser. The reserve stands.
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=20)
    assert pf.equity() == pytest.approx(600.0)
    assert pf.reserve == pytest.approx(350.0), "the reserve is a ratchet"
    assert pf.float_equity() == pytest.approx(250.0)

    state = float_state(pf, CFG, {})
    assert state.halt_level == pytest.approx(250.0)
    assert state.breached, "float equity 250 <= 250 is a halt"
    assert state.drawdown_fraction == pytest.approx(0.50)


def test_the_reserve_does_not_fund_a_loss():
    """A reserve that fell with the book would hide every loss that follows it.

    Same arithmetic as step 4 above, isolated: after $350 is swept, a $250 loss
    has to come out of the float and show up in `float_equity` immediately. If
    the reserve absorbed it -- which is exactly what `reserve = equity - float`
    does without the `max` -- the account would report a whole float while a
    third of it was gone, and the halt could never be reached at all.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=6.00, minute=0)     # +350
    assert pf.reserve == pytest.approx(350.0)

    before = pf.reserve
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=10)    # -250
    assert pf.reserve == before, "the reserve may never decrease"
    assert pf.float_equity() == pytest.approx(250.0), (
        "the loss comes out of the float, not out of the reserve")


def test_an_unrealised_gain_is_never_swept_so_noise_cannot_shrink_the_float():
    """A ratchet on a marked gain would make ordinary variance permanent.

    The sweep reads equity **at cost**. A position $100 up on the screen and
    back to flat an hour later would otherwise move $100 into a reserve that
    cannot give it back: the float would be $100 smaller for ever, having
    earned nothing, and four such round trips reach a 50% halt with no money
    lost at all.
    """
    pf = Portfolio(starting_cash=FLOAT)
    pf.apply_fill(_fill("A", 1, 2.50, 0))                    # $250 at cost
    marks = {"A": 3.50}                                      # +$100 on screen

    assert pf.equity(marks) == pytest.approx(600.0)
    assert pf.reserve == pytest.approx(0.0), "nothing realised, nothing swept"
    # And the marked gain is visible where sizing happens, which is the other
    # half: the rules see the book the account really has.
    assert pf.float_equity(marks) == pytest.approx(600.0)

    pf.apply_fill(_fill("A", -1, 2.50, 10))                  # back to flat
    assert pf.reserve == pytest.approx(0.0)
    assert pf.float_equity() == pytest.approx(500.0), (
        "a round trip that made nothing must leave the float whole")


def test_the_reserve_is_a_projection_of_the_ledger_so_a_replay_reproduces_it():
    """A reserve nothing replays is a reserve a restart invents.

    The ratchet is a running maximum over an ordered sequence of fills, which
    is deterministic, so it needs no durable file of its own: replaying the
    same ledger rebuilds it exactly, and replay stays pure. Storing it
    separately would create a second source of truth that a crash between the
    fill and the write could silently split.
    """
    fills = [
        _fill("A", 1, 2.50, 0), _fill("A", -1, 5.00, 1),     # +250
        _fill("B", 1, 1.00, 10), _fill("B", -1, 2.00, 11),   # +100
        _fill("C", 1, 2.50, 20), _fill("C", -1, 0.00, 21),   # -250
    ]
    live = Portfolio(starting_cash=FLOAT)
    for i, f in enumerate(fills):
        live.apply_fill(f, fill_key=f"k{i}")

    replayed = Portfolio(starting_cash=FLOAT)
    for i, f in enumerate(fills):
        replayed.apply_fill(f, fill_key=f"k{i}")

    assert replayed.reserve == pytest.approx(live.reserve) == pytest.approx(350.0)
    assert replayed.float_equity() == pytest.approx(live.float_equity())

    # And replaying the same keys again is a no-op, so a restart that re-reads
    # the ledger cannot ratchet the reserve twice.
    for i, f in enumerate(fills):
        assert not replayed.apply_fill(f, fill_key=f"k{i}")
    assert replayed.reserve == pytest.approx(350.0)


# ------------------------------------------------- the reserve and the rules
def _engine(portfolio: Portfolio, *, config: dict | None = None,
            halt: DrawdownHalt | None = None, propose=None, dry_run=True,
            snapshot=None, **kw) -> Engine:
    registry = SourceRegistry()
    registry.register("chain", critical=True, expected_gap_s=120)
    for name in registry.sources:
        registry.get(name).record_success(
            OPEN.astimezone(dt.UTC), content_ts=OPEN.astimezone(dt.UTC))
    ladder = CapabilityLadder(registry)
    ladder.evaluate(OPEN, market_open=True)
    ladder.evaluate(OPEN, market_open=True)

    defaults = dict(
        ladder=ladder,
        portfolio=portfolio,
        broker=SimulatedBroker(clock=OPEN),
        config=config or dict(LIVE),
        fetch_news=lambda now: [],
        fetch_chain=lambda now: snapshot,
        propose=propose or (lambda snap, clusters, result: []),
        drawdown_halt=halt,
        dry_run=dry_run,
    )
    defaults.update(kw)
    return Engine(**defaults)


def test_a_swept_profit_never_reaches_account_state_equity():
    """The one number the whole model hangs on.

    R1's margin floor, R2's per-position cap, R7's friction budget and R15's
    exposure ceiling all read `AccountState.equity`. If swept profit reached it
    the float would grow by exactly what the sweep removed -- silently, and in
    the direction that loosens every gate at once. On the operator's own example
    that is a $500 float quietly becoming an $850 one after two winners, so the
    next trade could be sized at $425 against a $250 limit.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=5.00, minute=0)     # +250
    _round_trip(pf, "B", paid=1.00, sold=2.00, minute=10)    # +100
    assert pf.equity() == pytest.approx(850.0)
    assert pf.reserve == pytest.approx(350.0)

    account = _engine(pf)._account_state(UTC_NOON, {})

    assert account.equity == pytest.approx(500.0), (
        "the rules size off float equity, never off the whole book")
    assert account.equity != pytest.approx(pf.equity({})), (
        "a book that is up must not read as a bigger float")
    assert account.cash == pytest.approx(500.0), (
        "the reserve comes out of cash too, or it is swept and spendable")
    assert account.buying_power == pytest.approx(500.0)


def test_a_swept_reserve_is_not_spendable_buying_power():
    """R14 asks whether the order fits inside buying power.

    Buying power is derived from cash, and realised profit lands in cash -- so a
    reserve carved out of equity and left in cash would be counted as swept and
    still be available to spend, which is the float growing by another name.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=7.50, minute=0)     # +500
    assert pf.cash == pytest.approx(1000.0)
    assert pf.reserve == pytest.approx(500.0)

    account = _engine(pf)._account_state(UTC_NOON, {})
    assert account.buying_power == pytest.approx(500.0), (
        "half the cash is swept and may not be spent")


def test_exposure_is_still_positions_after_the_reserve_is_taken_out():
    """R15 and R16 measure deployed exposure as ``equity - cash``.

    That identity holds only while both sides carry the same reserve. Take it
    out of equity alone and the difference becomes "positions minus reserve",
    which understates exposure and goes negative on any book with a reserve
    bigger than what is open -- so the portfolio ceiling that exists because
    four positions inside a 25% cap once committed 88% of an account would
    stop measuring anything.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=5.00, minute=0)     # +250 swept
    pf.apply_fill(_fill("B", 1, 2.00, 10))                   # $200 deployed

    account = _engine(pf)._account_state(UTC_NOON, {"B": 2.00})
    assert account.equity - account.cash == pytest.approx(200.0)


def test_the_daily_kill_switch_is_measured_against_the_float_not_the_book():
    """A brake sized off swept profit loosens as the reserve grows.

    The same dollar loss reads as a smaller fraction every time the operator
    banks a winner, so a switch sized off the whole book is at its weakest on
    the book with the most to protect. Measured here: a $500 winner swept on an
    earlier day, then $250 lost today.

        against float equity ($250 left):  250/250 = 100%  -> halts
        against the whole book ($750):     250/750 =  33%  -> does not

    The loss is the same $250 either way, and it is half the float.
    """
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "A", paid=2.50, sold=7.50, minute=-2880)   # +500, two days ago
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=30)      # -250, today
    day = UTC_NOON.astimezone(ET).date()

    assert pf.reserve == pytest.approx(500.0)
    assert pf.day_loss_fraction(day, equity=pf.equity({})) == pytest.approx(1 / 3)
    assert pf.day_loss_fraction(day, equity=pf.float_equity({})) == pytest.approx(1.0)

    eng = _engine(pf, config={**dict(LIVE),
                              "kill_switch_daily_loss_fraction": 0.50})
    killed, why = eng._kill_switch(day, {})
    assert killed, why
    assert "100.0%" in why


# -------------------------------------------------------------- the config
def test_the_float_is_what_the_book_is_seeded_with():
    """The float and the replay's starting cash are one number, not two.

    ``app.build`` calls ``rebuild_portfolio(conn, config["capital"])``, so the
    mandate and the base the ledger replays onto are the same key. Two keys
    would drift, and a float above the seeded cash would read as a permanent
    drawdown the moment the process started.

    The whole set of re-derived limits is pinned in
    ``tests/test_config.py::test_the_defaults_describe_the_account_that_actually_exists``;
    this is the one relationship that belongs with the float model itself.
    """
    cfg = dict(LIVE)
    pf = Portfolio(starting_cash=float(cfg["capital"]))
    assert pf.float_amount == cfg["capital"] == 1000.0
    assert pf.float_equity() == pytest.approx(1000.0)
    assert pf.reserve == pytest.approx(0.0)


def test_the_brake_ordering_guard_overrode_the_shipped_values_it_claimed_to_check():
    """Two brakes that between them let the account bleed out -- on shipped values.

    The daily kill switch resets with the Eastern date; the cumulative halt does
    not. Set the daily fraction *below* the cumulative one and a bad run never
    reaches the halt: at 0.32 against 0.50 on a $500 float, one day could lose
    $160, stop, reset overnight, lose $109 more and stop again -- $269 gone, the
    float down 54%, and the halt that persists never armed, because no single
    day was allowed to reach it.

    The guard this replaces asserted ``kill >= halt`` on ``LIVE``, which
    overrides BOTH keys to 0.50 first, so it compared 0.50 with 0.50 and could
    not fail; while ``test_prod_profile`` asserted the opposite, ``kill <= halt``.
    Neither read what ships. Moving prod's kill ceiling to 0.20 -- the exact
    bleed pattern above, on real money -- passed both.

    One ordering, for both profiles, read off ``load_config`` untouched:

    * the day brake never waits longer than the cumulative one (``kill <= halt``),
      or it is decorative;
    * **prod holds them equal**, the documented reconciliation between the two
      brakes (config.py records, measured, that equality narrows the bleed
      rather than closing it, because the switch divides by post-loss equity);
    * **paper is split on purpose** (0.50 daily, 0.80 cumulative since the
      2026-09-15 paper/prod split), so there the bleed is possible and the
      consecutive-losing-days halt is what stops it. That needs a day the kill
      switch stopped to count as a losing day, so -- a necessary condition, not
      a sufficient one -- the streak's fraction must sit below the kill
      switch's and the streak must be armed.
    """
    paper = load_config(env={})
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    for name, cfg in (("paper", paper), ("prod", prod)):
        kill = cfg["kill_switch_daily_loss_fraction"]
        halt = cfg["drawdown_halt_fraction"]
        assert 0 < kill <= halt, (
            f"{name}: daily {kill} against cumulative {halt}; a day brake above "
            f"the cumulative one never fires first and is decorative")
    assert prod["kill_switch_daily_loss_fraction"] == prod["drawdown_halt_fraction"], (
        "prod's daily brake sits below its cumulative halt, so a run of stopped "
        "days bleeds real money past the halt without ever arming it")
    if paper["kill_switch_daily_loss_fraction"] < paper["drawdown_halt_fraction"]:
        streak = paper["consecutive_loss_day_fraction"]
        assert paper["consecutive_loss_days"] >= 1, (
            "paper's brakes are split and the losing-streak halt is disabled, "
            "so nothing stops the bleed the split permits")
        assert 0 < streak < paper["kill_switch_daily_loss_fraction"], (
            f"a day the kill switch stopped does not count as a losing day "
            f"({streak} of the float to qualify), so the streak halt cannot see "
            f"the bleed the split permits")


def test_the_drawdown_halt_fraction_is_a_real_limit_and_cannot_be_disabled_by_a_row():
    """Zero disables the halt. That is a host decision, never a shared row."""
    from tbot.storage.config_table import BOUNDS, validate_overlay

    assert DEFAULTS["drawdown_halt_fraction"] > 0.0
    low, high = BOUNDS["drawdown_halt_fraction"]
    assert low > 0.0, "a row must not be able to switch the halt off"
    assert high < 1.0, "at 100% the halt fires only when the float is gone"

    accepted, complaints = validate_overlay(
        {"drawdown_halt_fraction": 0.0}, DEFAULTS)
    assert "drawdown_halt_fraction" not in accepted
    assert complaints

    # The environment on this host still can, and says so by being loud.
    assert load_config(
        env={"TBOT_DRAWDOWN_HALT_FRACTION": "0"})["drawdown_halt_fraction"] == 0.0
    off = float_state(Portfolio(starting_cash=FLOAT),
                      {"drawdown_halt_fraction": 0.0}, {})
    assert not off.breached


# ----------------------------------------------------------------- the latch
def test_the_halt_survives_a_restart(tmp_path):
    """A halt held in memory lasts until the next crash, which is not a halt.

    This bot restarted twenty-two times in a fortnight. The latch is a file, and
    a second process reading that file has to find the desk still shut.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)     # -250 -> at the halt

    first = DrawdownHalt(path)
    assert first.arm(float_state(pf, CFG, {}), UTC_NOON)
    assert first.is_halted()

    # A whole new process, with a new book replayed from the ledger and a new
    # latch object pointed at the same file.
    reborn = DrawdownHalt(path)
    assert reborn.is_halted(), "the halt did not survive the restart"
    assert reborn.record().armed_at == first.record().armed_at


def test_a_whole_float_is_never_armed_as_a_halt(tmp_path):
    """Regression. The first version armed on whatever it was handed.

    `_drawdown_gate` called `arm` unconditionally, trusting the caller to have
    tested `breached`, and the caller had not -- so a fresh, undrawn $500 float
    was halted at **0.0% drawdown** on its very first cycle, the latch was
    written to disk, and every run after that started shut. Nothing raised: the
    cycle recorded a refusal and carried on, exactly as it is meant to, which is
    why it took the Opening Drive's own tests to notice the desk had stopped
    buying.

    Both the gate and the latch check it now, and this asserts the latch's half,
    because that is the one a future caller can get wrong again.
    """
    path = tmp_path / "drawdown_halt.json"
    whole = Portfolio(starting_cash=FLOAT)
    halt = DrawdownHalt(path)

    state = float_state(whole, CFG, {})
    assert not state.breached and state.drawdown_fraction == 0.0

    assert not halt.arm(state, UTC_NOON), "a whole float is not a halt"
    assert not halt.is_halted()
    assert not path.exists(), "nothing is written for a book that is fine"

    # And a cycle on the same book opens normally.
    result = _engine(whole, halt=halt).tick(OPEN)
    assert result.drawdown_halt is None
    assert not halt.is_halted(), "a cycle on a whole book writes no latch"


def test_arming_a_standing_halt_is_idempotent_on_its_episode(tmp_path):
    """"Halted since 10:14" is the one fact the record exists to keep.

    `tick` arms every cycle the condition holds, which is every sixty seconds
    for as long as the halt stands. A write on each of those would move
    `armed_at` forward each time, so the record would say the halt began a
    moment ago however long it had really been standing -- and an operator
    reading it could not tell a fortnight-old halt from a fresh one.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    state = float_state(pf, CFG, {})

    halt = DrawdownHalt(path)
    assert halt.arm(state, UTC_NOON)
    first_armed = halt.record().armed_at

    later = UTC_NOON + dt.timedelta(hours=3)
    assert not halt.arm(state, later), "a second arm is the same episode"
    assert halt.record().armed_at == first_armed


def test_clearing_the_halt_takes_an_explicit_operator_act(tmp_path):
    """Nothing in the system may clear it, and no route can.

    The whole point of this control is that it does not resolve itself: the
    condition is "the strategy has lost half the float", and no amount of
    waiting says whether that is variance or a broken thesis. The bot running
    another thousand cycles must not lift it, and neither may the dashboard --
    a page that could clear a halt is a second path into the market, which is
    the reason it is read-only.
    """
    from tbot.risk import drawdown as drawdown_mod
    from tbot.web.api import create_app

    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)
    halt.arm(float_state(pf, CFG, {}), UTC_NOON)

    # More cycles do not lift it. The bot cannot clear its own halt.
    eng = _engine(pf, halt=halt)
    for _ in range(3):
        assert eng.tick(OPEN).drawdown_halt
    assert halt.is_halted()

    # Neither can the dashboard: no route mentions the latch at all, and
    # `test_the_dashboard_still_has_no_route_that_writes` holds the general
    # rule. This is the specific one -- the halt is reachable from the page for
    # reading and nowhere else.
    routes = {getattr(r, "path", "") for r in create_app(_dashboard(pf, halt)).routes}
    assert "/api/drawdown" in routes
    assert not any("clear" in p for p in routes)

    # The operator's act, and the report says so before it writes.
    assert drawdown_mod.main([], halt=halt) == 1, (
        "reading alone must not clear it, and must exit non-zero while halted")
    assert halt.is_halted()

    assert drawdown_mod.main(["--clear", "--by", "operator"], halt=halt) == 0
    assert not halt.is_halted()
    record = halt.record()
    assert record.cleared_by == "operator" and record.cleared_at


def test_a_cleared_halt_is_not_re_armed_by_the_drawdown_it_acknowledged(tmp_path,
                                                                        snapshot):
    """A remedy that undoes itself on the next cycle is not a remedy.

    The condition is still true at the moment the halt is lifted -- the float
    really is down by half, and clearing the latch does not undo that. Without
    this the next cycle armed it again, having moved no money, so the one
    documented command in the whole system did nothing and looked like an
    action, which is worse than having no command at all.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)     # float equity 250

    halt = DrawdownHalt(path)
    eng = _engine(pf, halt=halt, snapshot=snapshot)
    assert eng.tick(OPEN).drawdown_halt, "it halts"

    assert halt.clear(by="operator")
    assert halt.record().resume_below == pytest.approx(250.0)

    # The same drawdown, cycle after cycle, does not arm it again.
    for _ in range(3):
        assert eng.tick(OPEN).drawdown_halt is None
    assert not halt.is_halted()


def test_a_cleared_halt_arms_again_on_a_further_loss(tmp_path, snapshot):
    """Clearing acknowledges *this* drawdown, not a second free half of it.

    The desk gets to trade from where it stands. The moment it loses more than
    the operator signed off on, it stops again and needs another act.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)     # float equity 250

    halt = DrawdownHalt(path)
    eng = _engine(pf, halt=halt, snapshot=snapshot)
    eng.tick(OPEN)
    halt.clear(by="operator")
    assert eng.tick(OPEN).drawdown_halt is None

    _round_trip(pf, "D", paid=0.50, sold=0.00, minute=60)    # another -$50
    assert pf.float_equity() == pytest.approx(200.0)

    result = eng.tick(OPEN)
    assert result.drawdown_halt, "a loss the operator has not seen stops it again"
    assert halt.is_halted()


def test_the_halt_message_names_the_command_that_clears_it(tmp_path):
    """A warning that names a problem and not its remedy gets read once.

    This repository has already paid for that: a dead settings row was logged
    as refused on every cycle until the log stopped being read.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)
    halt.arm(float_state(pf, CFG, {}), UTC_NOON)

    reason = halt.record().reason
    assert CLEAR_COMMAND in reason
    # And the numbers, not just the verdict.
    assert "500" in reason and "250" in reason

    result = _engine(pf, halt=halt).tick(OPEN)
    assert CLEAR_COMMAND in result.drawdown_halt
    assert any(CLEAR_COMMAND in e for e in result.errors)


def test_an_unreadable_halt_file_reads_as_halted_never_as_absent(tmp_path):
    """A corrupt checkpoint costs memory. A corrupt halt costs money.

    `Checkpoint` treats a damaged file as absent, correctly -- refusing to start
    because the memory of the last run is damaged would be the resilience layer
    causing the outage it exists to prevent. This file is the opposite: read as
    absent, it puts money back in the market on the strength of a file nobody
    could parse.
    """
    path = tmp_path / "drawdown_halt.json"
    path.write_text("{ this is not json")
    halt = DrawdownHalt(path)

    assert halt.is_halted()
    assert CLEAR_COMMAND in halt.record().reason or "could not be read" in (
        halt.record().reason)


def test_the_halt_file_is_written_atomically(tmp_path):
    """A half-written halt looks valid and is not.

    Same pattern as `Checkpoint.save`: temporary file in the same directory,
    fsync, `os.replace`. A rename inside one filesystem is atomic, so a reader
    sees the whole old file or the whole new one and never a prefix.
    """
    import inspect

    src = inspect.getsource(DrawdownHalt._write)
    assert "mkstemp" in src and "fsync" in src and "os.replace" in src

    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    DrawdownHalt(path).arm(float_state(pf, CFG, {}), UTC_NOON)

    payload = json.loads(path.read_text())
    assert payload["halted"] is True
    assert payload["state"]["float"] == 500.0
    assert not list(tmp_path.glob("*.tmp")), "no temporary file is left behind"


# ------------------------------------------------------------ the approval gate
def _dashboard(portfolio: Portfolio, halt: DrawdownHalt | None = None):
    """A dashboard state over one book. Read-only, like the real one."""
    from tbot.web.api import DashboardState

    state = DashboardState(config=dict(LIVE), portfolio=portfolio,
                           registry=SourceRegistry(), snapshot=None)
    state.drawdown_halt = halt
    return state


def _one_candidate(snap, clusters, result):
    q = quote(bid=1.38, ask=1.42, last=1.40)
    return [OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=1.42,
        submitted_at=OPEN, profit_target=q.round_trip_friction() * 10,
        quote_age_s=60.0, underlying_age_s=5.0,
    )]


def test_no_open_is_attempted_while_halted(tmp_path, snapshot):
    """Not "no order filled" -- no candidate is even evaluated.

    A gate that let the proposal run and refused at the broker would spend the
    cycle's deadline on work whose answer is already known, and would leave a
    rejection log full of R-codes that were never the reason.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)

    eng = _engine(pf, halt=halt, propose=_one_candidate, snapshot=snapshot,
                  dry_run=False)
    result = eng.tick(OPEN)

    assert result.drawdown_halt, "the cycle must record the refusal"
    assert result.candidates == 0, "the proposer was never asked"
    assert not result.orders
    assert not result.traded
    assert "DRAWDOWN HALT" in result.summary()


def test_a_halted_cycle_records_a_refusal_rather_than_raising(tmp_path, snapshot):
    """A cycle never raises. A halt is a recorded refusal, not an exception.

    A control that could itself fail the cycle would be a new way to stop
    trading rather than a limit on it -- and because the loop catches and
    continues, it would look like nothing at all.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)

    halt = DrawdownHalt(path)
    result = _engine(pf, halt=halt, propose=_one_candidate,
                     snapshot=snapshot).tick(OPEN)

    assert result.elapsed_s >= 0.0, "the cycle completed"
    assert result.level is not None
    assert halt.is_halted(), "the cycle latched it rather than raising"
    # The numbers travel in the recorded sentence, which is what
    # `_record_refusals` writes to the rejection table and what the log carries.
    assert "float $500.00" in result.drawdown_halt
    assert "float equity $250.00" in result.drawdown_halt


def test_exits_still_run_while_halted(tmp_path, snapshot):
    """A bot that cannot close what it holds has the failure backwards.

    This is exactly the distinction F4's venue halt gets right for the opposite
    reason. There the venue is unreachable, so an exit cannot be sent either and
    the panel says so loudly. Here the venue is reachable and the desk is simply
    choosing not to add risk, so closing -- the act that *reduces* risk -- must
    be untouched.
    """
    path = tmp_path / "drawdown_halt.json"
    held = next(q for q in snapshot.quotes
                if q.bid and q.bid > 0.5 and q.open_interest > 200)

    pf = Portfolio(starting_cash=FLOAT)
    # A loss big enough to halt, and then a position still open on the book.
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    pf.apply_fill(_fill(held.occ_symbol, 1, 4.00, 30))

    halt = DrawdownHalt(path)
    eng = _engine(pf, halt=halt, propose=_one_candidate, snapshot=snapshot,
                  dry_run=True,
                  marks=lambda: {held.occ_symbol: 1.00})   # -75%: the stop
    result = eng.tick(OPEN)

    assert result.drawdown_halt, "the desk is halted"
    assert result.candidates == 0, "and opens nothing"
    assert result.exits, "but the exit rules still ran on what it holds"
    assert any(held.occ_symbol in line for line in result.exits)


def test_the_refusal_log_files_a_drawdown_halt_under_its_own_code(tmp_path, snapshot):
    """Everything a cycle reported used to be filed as ``NO_CANDIDATE``.

    "the universe held nothing worth buying" and "the desk is stopped until a
    human clears it" are different problems with different responses, and an
    operator reading a column of NO_CANDIDATE cannot tell which they have. This
    is the only refusal in the list that no later cycle will ever lift on its
    own.
    """
    from tbot.app import _refusal_code

    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)

    result = _engine(pf, halt=DrawdownHalt(path), snapshot=snapshot).tick(OPEN)
    assert _refusal_code(result.drawdown_halt) == "DRAWDOWN_HALT"
    assert {_refusal_code(e) for e in result.errors} >= {"DRAWDOWN_HALT"}


def test_a_halt_is_not_a_venue_halt(tmp_path, snapshot):
    """Two fields, because they mean opposite things.

    A panel that rendered a drawdown halt as a venue outage would be telling the
    operator an open position cannot be closed when it can, on the one alarm
    whose whole job is to be believed.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)

    result = _engine(pf, halt=DrawdownHalt(path), snapshot=snapshot).tick(OPEN)
    assert result.drawdown_halt
    assert result.venue_halt is None, "the venue is reachable; we chose not to buy"


# ------------------------------------------- meeting a book bigger than the float
def test_a_book_already_above_the_float_is_swept_rather_than_traded(tmp_path):
    """The first thing this code meets in production.

    The live Webull paper account holds about $934.92 against the new $500
    float. Whatever the two numbers are, a book whose equity exceeds the float
    must have the excess swept into the reserve on the very first read -- never
    treated as a bigger float to trade with.

    Deliberate rather than accidental: `Portfolio.__post_init__` sweeps before
    a single fill is applied, so the split is right on a portfolio that has
    never traded.
    """
    pf = Portfolio(starting_cash=934.92, float_amount=FLOAT)

    assert pf.reserve == pytest.approx(434.92), "the excess is swept at once"
    assert pf.float_equity() == pytest.approx(500.0)
    assert pf.float_cash == pytest.approx(500.0)

    state = float_state(pf, CFG, {})
    assert not state.breached, "a whole float is not a drawdown"
    assert state.distance_to_halt == pytest.approx(250.0)

    account = _engine(pf, halt=DrawdownHalt(tmp_path / "h.json"))._account_state(
        UTC_NOON, {})
    assert account.equity == pytest.approx(500.0), (
        "$934.92 of book must not become a $934.92 float")


def test_lowering_the_float_rebases_the_replayed_book_and_shows_the_loss():
    """The other reading of the same first cycle, and the one that will happen.

    `rebuild_portfolio(conn, config["capital"])` seeds the replay with the
    float, so lowering `capital` to $500 re-bases the ledger to $500 as well:
    the live book's two fills (a $122 contract bought and sold at $57) become a
    $434.92 float equity rather than a $934.92 one. That is the honest reading
    -- $65.12 of a $500 float has been lost -- and it must not arm the halt,
    because 13% is nowhere near 50%.
    """
    pf = Portfolio(starting_cash=FLOAT)
    pf.apply_fill(_fill("TSLA260916C00385000", 1, 1.22, 0, fees=0.0375))
    pf.apply_fill(_fill("TSLA260916C00385000", -1, 0.57, 5, fees=0.0419642))

    assert pf.equity() == pytest.approx(434.92, abs=0.01)
    assert pf.reserve == pytest.approx(0.0), "a loss sweeps nothing"

    state = float_state(pf, CFG, {})
    assert state.drawdown_fraction == pytest.approx(0.1302, abs=0.001)
    assert not state.breached


# ----------------------------------------------------------------- the panel
def test_the_dashboard_shows_the_numbers_and_the_remedy(tmp_path, snapshot):
    """A halt banner without the numbers behind it cannot be acted on.

    Float, reserve, float equity, how far from the halt, and the command that
    lifts it -- all five, because this is the operator's only view of a control
    that deliberately does not resolve itself.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(tmp_path / "drawdown_halt.json")
    halt.arm(float_state(pf, {**dict(LIVE)}, {}), UTC_NOON)

    state = DashboardState(config=dict(LIVE), portfolio=pf,
                           registry=SourceRegistry(), snapshot=None)
    state.drawdown_halt = halt
    client = TestClient(create_app(state))

    body = client.get("/api/drawdown").json()
    assert body["available"] is True
    assert body["float"] == 500.0
    assert body["reserve"] == 0.0
    # The module states its own halt (see LIVE), so these are its figures and
    # not the live desk's: a $500 float halting at 50% is a $250 level, which
    # a book sitting at exactly $250 has just reached.
    assert body["realised_float_equity"] == 250.0
    assert body["halt_level"] == pytest.approx(FLOAT * (1.0 - HALT_FRACTION))
    assert body["distance_to_halt"] == pytest.approx(0.0)
    assert body["armed"] is True
    assert body["clear_command"] == CLEAR_COMMAND
    assert CLEAR_COMMAND in body["reason"]

    # And the account panel carries the split beside the totals rather than
    # instead of them: the book really does hold $250, and the float equity the
    # rules size off really is $250 as well.
    account = client.get("/api/account").json()
    assert account["equity"] == pytest.approx(250.0)
    assert account["float"] == 500.0
    assert account["float_equity"] == pytest.approx(250.0)
    assert account["reserve"] == 0.0


def test_a_page_with_no_latch_says_so_rather_than_saying_not_halted(tmp_path):
    """"This page knows nothing" is not "nothing is wrong".

    An engine with the numbers and no latch cannot halt at all. Rendering that
    as "not halted" would be the dashboard asserting a safety property nobody
    had built -- the same class of lie as a dashboard that looks fine while the
    feed is dead.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    state = DashboardState(config=dict(LIVE),
                           portfolio=Portfolio(starting_cash=FLOAT),
                           registry=SourceRegistry(), snapshot=None)
    client = TestClient(create_app(state))
    body = client.get("/api/drawdown").json()

    assert body["latched"] is None
    assert body["armed"] is False
    assert "no drawdown latch" in body["why"]
    assert body["clear_command"] == CLEAR_COMMAND


def test_the_dashboard_still_has_no_route_that_writes():
    """The approval CLI is not a web route, and cannot become one by accident."""
    from tbot.web.api import DashboardState, create_app

    app = create_app(DashboardState(
        config=dict(LIVE), portfolio=Portfolio(starting_cash=FLOAT),
        registry=SourceRegistry(), snapshot=None))
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    for route in app.routes:
        methods = getattr(route, "methods", set()) or set()
        if route.path in pinned_write_paths:
            assert methods & {"POST"} and not (methods & {"PUT", "PATCH", "DELETE"}), route.path
            continue
        assert not (methods & {"POST", "PUT", "PATCH", "DELETE"}), route.path


# ----------------------------------------------------------- wiring, not theory
def test_the_halt_is_wired_from_the_entry_point(monkeypatch, tmp_path):
    """A component that is built, tested and never called is not a feature.

    The reflection log had no writer and the calibrator had no caller, and both
    had passing tests. This traces the call path from `build()` rather than
    trusting that the engine field is populated somewhere.
    """
    import tbot.app as app_mod

    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TBOT_DRY_RUN", "true")
    app = app_mod.build()
    try:
        assert isinstance(app.engine.drawdown_halt, DrawdownHalt)
        assert app.engine.drawdown_halt.path.parent == tmp_path
        assert app.dashboard.drawdown_halt is app.engine.drawdown_halt
        assert app.engine.portfolio.float_amount == app.config["capital"]
    finally:
        app.close()


def test_the_clear_command_the_message_names_is_a_command_that_exists():
    """The remedy is checked against the module that implements it.

    A documented command that no entry point answers is worse than none: the
    operator types it, sees a traceback, and the halt stands with no way out
    that they can find.
    """
    import importlib

    from tbot.risk.losing_streak import CLEAR_COMMAND as STREAK_CLEAR

    # Both approval halts, because there are now two conditions that wait for a
    # person and each names its own command. A command that no entry point
    # answers is worse than none in either case.
    for command in (CLEAR_COMMAND, STREAK_CLEAR):
        assert command.startswith("python -m ")
        assert importlib.import_module(command.split()[2]).main is not None

    # And the `tbot` entry point offers the same act, delegating rather than
    # reimplementing, so the two cannot diverge. Asserted on the modules it
    # reaches for rather than on one literal call, because `--clear-halt` now
    # runs both of them in a loop and a spelling match would break on a
    # refactor that kept the property intact.
    import inspect

    import tbot.app as app_mod

    src = inspect.getsource(app_mod.main)
    assert "--clear-halt" in src
    assert "from tbot.risk import drawdown, losing_streak" in src
    assert 'main(["--clear"])' in src
    # No second implementation of the write. Clearing a halt happens in exactly
    # one place per halt, and a copy here would be a path that could diverge
    # from the one the halt message names.
    assert "_write(" not in src and ".clear(" not in src


def test_a_float_state_reports_a_book_it_cannot_halt_without_pretending(tmp_path):
    """`FloatState` is a reading, not a verdict, and says which it is."""
    pf = Portfolio(starting_cash=FLOAT)
    state = float_state(pf, CFG, {})
    assert isinstance(state, FloatState)
    assert "float $500.00" in state.describe()
    assert "reserve $0.00" in state.describe()
    assert CLEAR_COMMAND not in state.describe(), (
        "the reading states the numbers; the latch states the remedy")


def test_an_order_recorded_after_a_halt_still_updates_the_book(tmp_path):
    """The halt refuses new opens. It never refuses bookkeeping.

    An exit that fills while the desk is halted has to reach the portfolio, or
    the book would drift from the venue -- and the venue is authoritative about
    what exists.
    """
    path = tmp_path / "drawdown_halt.json"
    pf = Portfolio(starting_cash=FLOAT)
    _round_trip(pf, "C", paid=2.50, sold=0.00, minute=0)
    halt = DrawdownHalt(path)
    halt.arm(float_state(pf, CFG, {}), UTC_NOON)

    pf.apply_fill(_fill("D", 1, 1.00, 40))
    order = PlacedOrder(
        order_id="x1", intent=None, status=OrderStatus.FILLED,
        submitted_at=UTC_NOON, idempotency_key="k-exit",
        fills=[_fill("D", -1, 2.00, 50)],
    )
    applied = pf.apply_order(order)

    assert applied == 1
    assert not pf.open_positions
    assert halt.is_halted(), "booking an exit does not lift the halt"


# --------------------------------------------- rank only what you can buy
def test_the_proposer_ranked_contracts_r2_would_then_reject():
    """A drawn-down float ranks against money it no longer has.

    "Rank only what you can buy" was written after ranking-then-filtering left
    the engine proposing nothing for a full session. The cap that enforced it
    read `config["capital"]` -- the float as declared. R2 sizes off live float
    equity. On a $500 float down to $434.92 the proposer offered $250 and R2
    allowed $217.46, and the gap widens with every loss.
    """
    from tbot.app import affordable_cap

    cfg = dict(LIVE)
    cfg["capital"] = 500.0
    cfg["max_position_fraction"] = 0.50
    cfg["max_cost_per_contract"] = 250.0

    pf = Portfolio(starting_cash=500.0, float_amount=500.0)
    assert affordable_cap(cfg, pf) == 250.0, "a whole float buys the full cap"

    # Now lose $65.08, exactly what the live book had lost. The book is
    # immutable, so the state is built by replacing it rather than by
    # poking a field -- which is the property that closed the torn read.
    pf._book = dataclasses.replace(pf._book, cash=434.92)
    drawn = affordable_cap(cfg, pf)
    assert drawn == pytest.approx(217.46), \
        "a drawn-down float must rank against what it has"
    assert drawn < cfg["max_cost_per_contract"], \
        "and that is below the configured cap, which is the whole point"


def test_a_swept_profit_does_not_raise_the_proposers_cap():
    """The reserve must not buy anything, including a bigger candidate."""
    from tbot.app import affordable_cap

    cfg = dict(LIVE)
    cfg.update(capital=500.0, max_position_fraction=0.50,
               max_cost_per_contract=250.0)

    pf = Portfolio(starting_cash=500.0, float_amount=500.0)
    # A big win, not yet swept. `swept` returns the ratcheted book rather
    # than mutating in place, so the sweep is part of publishing it.
    pf._book = dataclasses.replace(pf._book, cash=900.0).swept(pf.float_amount)

    assert pf.reserve == pytest.approx(400.0)
    assert affordable_cap(cfg, pf) == 250.0, \
        "the cap follows the float, never the reserve"


def test_no_book_yet_falls_back_to_the_declared_float():
    """The first cycle of a fresh process has no portfolio to ask."""
    from tbot.app import affordable_cap

    cfg = dict(LIVE)
    cfg.update(capital=500.0, max_position_fraction=0.50,
               max_cost_per_contract=250.0)
    assert affordable_cap(cfg, None) == 250.0


def test_the_proposer_ranked_a_contract_r2_would_then_reject_on_a_marked_up_winner():
    """R2 moved to the book at cost on 2026-09-23; the cap has to move with it.

    One $200 contract, marked to $400, on an $847.72 float. R2's basis is
    ``cash + held cost`` -- unmoved by the mark, $847.72 exactly here, so its
    cap is 25% of that, $211.93. `affordable_cap` read `float_equity(marks)`
    alone, the marked $1,047.72, and offered $250 -- above what R2 would ever
    allow, so the desk's one ranked candidate for the signal was spent on a
    contract R2 refused every cycle, and the cheaper one behind it was never
    proposed. That is "rank only what you can buy" again, reached from the cap
    rather than from the ranking.
    """
    from tbot.app import affordable_cap
    from tbot.risk.order import AccountState
    from tbot.risk.rules import RuleContext, r2_max_position

    cfg = dict(LIVE)
    cfg["capital"] = 1000.0
    cfg["max_position_fraction"] = 0.25
    cfg["max_cost_per_contract"] = 250.0

    pf = Portfolio(starting_cash=847.72, float_amount=1000.0)
    pf.apply_fill(_fill("WINNER", 1, 2.00, 0))            # a $200 lot
    marks = {"WINNER": 4.00}                              # marked to $400

    cap = affordable_cap(cfg, pf, marks=marks)
    assert cap == pytest.approx(211.93, abs=0.01), \
        "the cap must match R2's basis (cash + held cost), not the marked figure"

    held = {p.occ_symbol: p.cost_basis() for p in pf.open_positions}
    account = AccountState(
        equity=pf.float_equity(marks), cash=pf.float_cash,
        buying_power=max(pf.float_cash, 0.0),
        maintenance_excess=max(pf.float_cash, 0.0),
        held_cost_by_occ=held)
    ctx = RuleContext(account=account, config=cfg, now=OPEN, asof=OPEN.date())

    # A contract priced at exactly what `affordable_cap` says can be bought:
    # R2 must not refuse it -- that is the whole point of "rank only what you
    # can buy". Before the fix this cap was $250, and a contract priced there
    # is exactly the one the bug offered and R2 refused every cycle. Floored to
    # the cent so the net debit never rounds a penny past the cap itself.
    ask = math.floor(cap * 100.0) / 10000.0
    q = quote(bid=ask - 0.02, ask=ask, last=ask - 0.01, occ_symbol="CANDIDATE")
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                         limit_price=ask, submitted_at=OPEN,
                         profit_target=1e9, quote_age_s=60.0, underlying_age_s=5.0)
    v = r2_max_position(intent, ctx)
    assert v.passed, v

    old_buggy_ask = 2.50   # what `affordable_cap` offered before this fix
    bug_q = quote(bid=old_buggy_ask - 0.02, ask=old_buggy_ask,
                 last=old_buggy_ask - 0.01, occ_symbol="CANDIDATE")
    bug_intent = OrderIntent(legs=[Leg(quote=bug_q, side=Side.BUY)], quantity=1,
                             limit_price=old_buggy_ask, submitted_at=OPEN,
                             profit_target=1e9, quote_age_s=60.0, underlying_age_s=5.0)
    assert not r2_max_position(bug_intent, ctx).passed, \
        "the pre-fix cap ($250) must still be a contract R2 refuses on this book"
