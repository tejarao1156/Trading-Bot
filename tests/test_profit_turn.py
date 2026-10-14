"""PROFIT-TURN (13 Oct 2026): a gain that turns is sold, the stop is a quarter, the cut stays off.

The operator, 13 Oct 2026, early morning (Eastern), in his own words: "Doesn't matter if it is 10%
or 5% profit. We don't have to lose money. That's our main goal. Don't put hard stops on
anything." and "But you can put stop loss for minus 20%. So not 50%, but 20% or 25%." and "Do it
intelligently."; at about 13:16: "Whenever you think that, whenever you see profits and or
whenever you think it goes down, you have to exit it. Whatever gains you got." Paper account
only.

What is built: a live ``ExitReason.GIVEBACK`` rung -- once a fresh printed bid has been +$5 above
the price paid, sold when the bid is at least ``max(two ticks, 0.25 x the peak gain)`` below the
highest one since the fill (:func:`tbot.risk.exit_arms.giveback_fraction_trigger`; a one-cent
flicker is not a sale at any read rate, but the rung is NOT invariant to the read rate: a faster
read sees more peaks and sells more often; and it is NOT the D7P5 shadow arm, which stays as
defined) -- the paper default ``stop_fraction`` 0.25, the 10-minute loser cut left OFF (the
replay of the live code lost on it: -$22 / -$18), a chart-reading exit with a producer
(``exit_trend_mode`` "act" on paper, fed by the closed 1-minute bars the drive reads), and prod
pinned to the old values at every door (the TARGET cool-off and the THETA unreadable-theta charge
excepted: those two reach a prod profile). What is NOT claimed: no design in the replay made
money (the best was -$24 / -$18 / -$92 against -$88 / -$100 / -$167 for the old ladder as the
research ran it on its sets A / A20 / B, in-sample, each set below the 30-window floor); a
give-back sells on noise and cuts some winners that would have run, and the repository's own
2,014-session study found reversal exits worse than a plain hold.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import itertools
import json
import logging
import math
import os
import pathlib
import random
from dataclasses import replace

import pytest

import tbot
from tbot.broker.simulator import SimulatedBroker
from tbot.config import (
    DEFAULTS,
    ENV_RANGES,
    PROD_PINNED,
    load_config,
    standing_rollback_rows,
)
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.risk import exit_arms, exits
from tbot.risk.exit_arms import (
    ALL_ARMS,
    ARMS,
    ArmLot,
    ArmObservation,
    ArmState,
    evaluate_arm,
    giveback_step,
)
from tbot.risk.exits import (
    COOLOFF_AFTER_PROFIT,
    ExitReason,
    ExitRules,
    GivebackReading,
    should_exit,
)
from tbot.risk.loser_cut import fresh_state, observe
from tbot.storage import config_sync
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS, validate_overlay
from tests import profit_turn_paths as paths
from tests.test_exits_and_marks import NOW, _book, _engine
from tests.test_risk_rules import quote

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"
PROD = {"TBOT_PROFILE": "prod"}

# A Thursday in session, 1 DTE, a lot bought at $1.00 whose process was already running.
T0 = dt.datetime(2026, 9, 24, 10, 0, tzinfo=ET)
STARTED = T0 - dt.timedelta(hours=1)
EXPIRY = dt.date(2026, 9, 25)
OCC = "TSLA260925C00380000"
PAID = 1.00

OLD = ExitRules(expiry_close_before_end_min=30.0, cycle_seconds=60.0, quick_profit_enabled=True,
                quick_profit_dollars=12.0, max_hold_hours=1.0, stop_fraction=0.50,
                loser_cut_enabled=False)
"""The ladder at base_tsla 9e5245d as the live build constructs it (the three PROFIT-TURN switches
at the rollback values)."""
GB = replace(OLD, giveback_enabled=True)
"""The old ladder plus the give-back rung and nothing else: the rung under test, isolated."""
LIVE = replace(OLD, giveback_enabled=True, stop_fraction=0.25)
"""What the paper bot runs after this build: the give-back rung and the 25% stop. The loser cut is
OFF (the lead's decision of 13 Oct 2026, after the replay of the live code), as at 9e5245d."""


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_code_under_test_is_this_checkout():
    """The venv is an editable install of the MAIN checkout; a worktree's pytest must import its
    own ``src``. Without this every red/green below could be a statement about another tree."""
    assert pathlib.Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


# ----------------------------------------------------------------------------- the driver
class Driver:
    """One lot, read once a minute: the engine's per-cycle order of work, without the engine.

    Per reading: the give-back step first (it must see every reading, whichever rung then sells),
    the loser cut's peak, then ``should_exit`` with both. ``read`` returns the decision.
    """

    def __init__(self, rules, *, paid=PAID, opened_at=T0, started=STARTED, theta=None,
                 gate=None, qty=1, expiry=EXPIRY):
        self.rules, self.paid, self.opened_at, self.started = rules, paid, opened_at, started
        self.theta, self.qty, self.expiry = theta, qty, expiry
        self.gate = rules.giveback_gate_dollars if gate is None else gate
        self.state: ArmState | None = None
        self.peak = fresh_state(opened_at)
        self.reading: GivebackReading | None = None

    def read(self, minute, bid, *, ask=None, age=5.0, printed="same", mark=None, **extra):
        now = self.opened_at + dt.timedelta(minutes=minute)
        printed_bid = bid if printed == "same" else printed
        self.reading = None
        if self.rules.giveback_enabled:
            self.state, self.reading = giveback_step(
                self.state, price_paid=self.paid, opened_at=self.opened_at, now=now, sellable=bid,
                printed_bid=printed_bid, quote_age_s=age, gate_dollars=self.gate,
                fraction=self.rules.giveback_fraction,
                process_started_at=self.started, rules=self.rules)
        peak_bid = None
        if self.rules.loser_cut_enabled:
            self.peak = observe(self.peak, now=now, bid=printed_bid, age_s=age,
                                max_age_s=self.rules.trail_max_quote_age_s)
            peak_bid = self.peak.peak if self.peak.established else None
        if mark is None:
            mark = (bid + (bid + 0.02 if ask is None else ask)) / 2.0 if (
                bid is not None and math.isfinite(bid)) else None
        return should_exit(
            now=now, entry_price=self.paid, mark=mark, opened_at=self.opened_at,
            expiry=self.expiry, theta=self.theta, sellable=bid, quote_age_s=age,
            printed_bid=printed_bid, occ_symbol=OCC, rules=self.rules, qty=self.qty,
            giveback=self.reading, peak_bid=peak_bid, **extra)


def first_close(rules, bids, **kw):
    """``(minute, decision)`` of the first sale on a list of fresh bids read once a minute."""
    drv = Driver(rules, **kw)
    for minute, bid in enumerate(bids, start=1):
        d = drv.read(minute, bid)
        if d.should_close:
            return minute, d
    return None


# ================================================================ the operator's words, as tests
def test_a_gain_that_turned_was_held_to_the_clock():
    """The gap the operator pointed at: a lot up $6 that then turns was NOT sold. It was held,
    through the whole slide back to under its price paid, to the one-hour clock -- the +$12 tier
    is the only profit rung and it never printed. With the rung the lot is sold at the first
    reading below the previous one, with the gain still in it."""
    bids = [1.02, 1.04, 1.06, 1.05, 1.03, 1.01] + [0.99] * 70
    old = first_close(OLD, bids)
    assert old is not None and old[1].reason is ExitReason.TIME and old[0] == 60, old
    new = first_close(GB, bids)
    assert new is not None, "the rung did not sell a gain that turned"
    minute, decision = new
    # $6 peak, two ticks of threshold: the one-cent dip to 1.05 is a flicker, 1.03 is the turn
    assert (minute, decision.reason) == (5, ExitReason.GIVEBACK), new
    assert "$1.03" in decision.detail and "$1.06" in decision.detail
    # and it sold INSIDE the gain, not after the slide: +$3 a contract against the old exit's -$1
    assert round((1.03 - PAID) * 100, 2) == 3.0 and round((0.99 - PAID) * 100, 2) == -1.0


def test_a_stop_at_half_the_premium_was_the_only_floor_under_a_losing_lot(tmp_path):
    """The other half of the operator's words, a stop of minus 20 or 25 percent and not 50.
    Through the rules the
    paper build ACTUALLY constructs from the shipped configuration (not a hand-built object): a
    lot down 26% on its bid is stopped; the old ladder held the same lot.

    And the lead's decision of 13 Oct, in the same build: the 10-minute LOSER CUT ships OFF. A
    lot that slides under its price and never gets into profit is held by the shipped ladder
    exactly as the old ladder held it (to the clock); one row, or one environment line, turns the
    cut on, and then the same lot is cut at ten minutes."""
    from tbot import app as app_mod

    def built_rules(rows=None, env=None):
        data = tmp_path / f"d{len(list(tmp_path.iterdir()))}"
        data.mkdir()
        if rows is not None:
            (data / "config_cache.json").write_text(json.dumps(rows))
        app = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
        try:
            return app.engine.exit_rules
        finally:
            app.close()

    built = built_rules()
    assert built.stop_fraction == 0.25 and built.loser_cut_enabled is False
    assert built.giveback_enabled is True and built.giveback_gate_dollars == 5.0

    crash = [0.90, 0.80, 0.74] + [0.74] * 5
    old = first_close(OLD, crash)
    assert old is None or old[1].reason is not ExitReason.STOP, old
    new = first_close(built, crash)
    assert new is not None and new[1].reason is ExitReason.STOP and new[0] == 3, new
    assert "-25% stop" in new[1].detail

    drift = [0.99, 0.98, 0.97, 0.96, 0.96, 0.95, 0.95, 0.94, 0.94, 0.93, 0.93, 0.93, 0.93]
    assert first_close(OLD, drift) is None, "the old ladder sold a lot sliding before its clock"
    assert first_close(built, drift) is None, "the shipped ladder cut a lot: the cut is not OFF"

    for how, rules in (("a settings row", built_rules(rows={"loser_cut_enabled": True})),
                       ("an environment line",
                        built_rules(env={"TBOT_LOSER_CUT_ENABLED": "true"}))):
        assert rules.loser_cut_enabled is True, how
        cut = first_close(rules, drift)
        assert cut is not None and cut[1].reason is ExitReason.LOSER_CUT and cut[0] == 10, (how, cut)


def test_the_live_giveback_and_its_shadow_arm_were_two_copies_of_one_rule(monkeypatch):
    """The operator's constraint on the evidence stream, as it stands after the cadence decision:
    the live rung is NOT the shadow arm's rule (the arm's "first reading below the previous one"
    sells every gain at the first one-cent flicker once the book is read every second or two), so
    what must hold is that they cannot be MISTAKEN for one another and cannot drift apart
    silently:

    1. the live step does not call the arm's function, and the arm's function is not the live
       rule: replace :func:`exit_arms.downtick_trigger` by a double that always fires and the
       live step is unmoved; replace :func:`exit_arms.giveback_fraction_trigger` by one that
       always fires and the shadow arm is unmoved;
    2. ``should_exit`` itself holds neither function (it only reads a verdict);
    3. the two DIFFER where the cadence matters: on a one-cent flicker the arm fires and the
       rung does not (the replay table's reason for printing both).
    """
    lot = ArmLot(venue="webull", occ=OCC, right="C", opened_at=T0, price=PAID)
    t1 = T0 + dt.timedelta(minutes=1)
    obs = ArmObservation(venue="webull", occ=OCC, at=t1, sellable=1.00, quote_age_s=5.0)

    def always_down(state, **kw):
        return ArmState(high=9.0, prev=(kw["now"], kw["sellable"])), True

    def always_fraction(state, **kw):
        return ArmState(high=9.0, prev=(kw["now"], kw["sellable"])), True, 8.0

    # (1a) the arm uses downtick_trigger, the live step does not
    monkeypatch.setattr(exit_arms, "downtick_trigger", always_down)
    shadow = evaluate_arm(ARMS["D7P5"], lot, obs, None, process_started_at=STARTED, rules=GB)
    _s, live = giveback_step(
        None, price_paid=PAID, opened_at=T0, now=t1, sellable=1.00, printed_bid=1.00,
        quote_age_s=5.0, gate_dollars=5.0, fraction=0.25, process_started_at=STARTED, rules=GB)
    assert shadow.fired is True and live.fired is False, (shadow, live)
    monkeypatch.undo()
    # (1b) the live step uses giveback_fraction_trigger, the arm does not
    monkeypatch.setattr(exit_arms, "giveback_fraction_trigger", always_fraction)
    shadow = evaluate_arm(ARMS["D7P5"], lot, obs, None, process_started_at=STARTED, rules=GB)
    _s, live = giveback_step(
        None, price_paid=PAID, opened_at=T0, now=t1, sellable=1.00, printed_bid=1.00,
        quote_age_s=5.0, gate_dollars=5.0, fraction=0.25, process_started_at=STARTED, rules=GB)
    assert shadow.fired is False and live.fired is True, (shadow, live)
    monkeypatch.undo()

    # (2) the rung in should_exit only reads a verdict: no call to, or name of, either function
    tree = ast.parse(inspect.getsource(exits.should_exit))
    names = ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
             | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})
    assert not names & {"downtick_trigger", "giveback_fraction_trigger", "giveback_step",
                        "evaluate_arm"}, names

    # (3) where they differ: +$6, then a one-cent flicker
    bids = [1.00, 1.06, 1.05]
    s_state, l_state = None, None
    arm_fired = live_fired = None
    for k, bid in enumerate(bids, start=1):
        at = T0 + dt.timedelta(minutes=k)
        o = ArmObservation(venue="webull", occ=OCC, at=at, sellable=bid, quote_age_s=5.0)
        step = evaluate_arm(ARMS["D7P5"], lot, o, s_state, process_started_at=STARTED, rules=GB)
        s_state = step.state
        l_state, reading = giveback_step(
            l_state, price_paid=PAID, opened_at=T0, now=at, sellable=bid, printed_bid=bid,
            quote_age_s=5.0, gate_dollars=5.0, fraction=0.25, process_started_at=STARTED,
            rules=GB)
        if step.fired and arm_fired is None:
            arm_fired = k
        if reading.fired and live_fired is None:
            live_fired = k
    assert arm_fired == 3 and live_fired is None, (arm_fired, live_fired)


def test_the_giveback_shadow_arm_was_redefined_to_match_the_live_rule():
    """The arm is the evidence stream and must keep meaning what it meant: every decision of
    D7P5 on 1,000 seeded random paths and the eleven recorded ones is byte for byte what
    base_tsla 9e5245d decided (``BASE_ARM_DIGEST`` was produced by running
    ``tests/profit_turn_paths.py`` against that commit's source), and the registry entry is
    unchanged."""
    from tbot.risk.exit_arms import KIND_DOWNTICK, ArmSpec

    spec = ARMS["D7P5"]
    assert (spec.name, spec.kind, spec.param, spec.needs_high_water, spec.primary) == (
        "D7P5", KIND_DOWNTICK, 5.0, True, False)
    assert isinstance(spec, ArmSpec)
    sha, rows = paths.arm_digest()
    assert (sha, rows) == (BASE_ARM_DIGEST, BASE_ARM_ROWS)


def test_a_one_cent_flicker_at_a_two_second_cadence_sold_every_gain():
    """The mistake the cadence decision exists for. A bid that has touched +$6 and then flickers
    between 1.06 and 1.05 every two seconds for ten minutes is a lot standing at its peak. The
    previous-reading rule (the shadow arm) sells it on the first flicker; the rung must not.
    Then a real turn -- two ticks under the peak -- is sold at once, however often it is read."""
    arm_lot = ArmLot(venue="webull", occ=OCC, right="C", opened_at=T0, price=PAID)
    path = [1.00, 1.03, 1.06] + [1.06, 1.05] * 150      # 300 readings, every two seconds
    s_state, l_state = None, None
    arm_fired = live_fired = None
    for k, bid in enumerate(path):
        at = T0 + dt.timedelta(seconds=2 * k)
        o = ArmObservation(venue="webull", occ=OCC, at=at, sellable=bid, quote_age_s=2.0)
        step = evaluate_arm(ARMS["D7P5"], arm_lot, o, s_state, process_started_at=STARTED, rules=GB)
        s_state = step.state
        l_state, reading = giveback_step(
            l_state, price_paid=PAID, opened_at=T0, now=at, sellable=bid, printed_bid=bid,
            quote_age_s=2.0, gate_dollars=5.0, fraction=0.25, process_started_at=STARTED, rules=GB)
        if step.fired and arm_fired is None:
            arm_fired = k
        if reading.fired and live_fired is None:
            live_fired = k
    assert arm_fired is not None and arm_fired <= 4, arm_fired     # the arm: the first flicker
    assert live_fired is None, "the rung sold a lot on a one-cent flicker"
    # a real turn, two ticks under the 1.06 peak, is sold on the very reading it prints
    l_state, reading = giveback_step(
        l_state, price_paid=PAID, opened_at=T0, now=T0 + dt.timedelta(seconds=2 * len(path)),
        sellable=1.04, printed_bid=1.04, quote_age_s=2.0, gate_dollars=5.0, fraction=0.25,
        process_started_at=STARTED, rules=GB)
    assert reading.fired is True and reading.sell_at == pytest.approx(1.04)


@pytest.mark.parametrize("step_s", [1, 2, 3, 15, 60])
def test_the_giveback_rule_depended_on_how_often_the_book_was_read(step_s):
    """One price path (a piecewise-linear climb to +$8 and a fall), sampled every ``step_s``
    seconds: on THIS path the rung is armed on the same peak at every read rate and sells on the
    first reading at or under the same level, and the one-cent flicker at 1.075 is never a sale.
    What this pins is the flicker, not a general invariance: the rung is NOT invariant to the
    read rate -- a faster read sees more peaks and sells more often (600 against 429 sales of 800
    same-path hours read every second against every minute, in the independent verifier's run on
    c8f4e8e). The live cycle is 60 s."""
    # knots in (seconds, bid): up to 1.08 over 10 minutes, a flicker, then down to 0.95
    knots = [(0, 1.00), (600, 1.08), (700, 1.075), (800, 1.08), (1500, 0.95)]

    def bid_at(t):
        for (t0, b0), (t1, b1) in itertools.pairwise(knots):
            if t0 <= t <= t1:
                return round(b0 + (b1 - b0) * (t - t0) / (t1 - t0), 2)
        return knots[-1][1]

    state, fired_at, sold_bid = None, None, None
    for t in range(0, 1500 + step_s, step_s):
        at = T0 + dt.timedelta(seconds=t)
        bid = bid_at(t)
        state, reading = giveback_step(
            state, price_paid=PAID, opened_at=T0, now=at, sellable=bid, printed_bid=bid,
            quote_age_s=1.0, gate_dollars=5.0, fraction=0.25, process_started_at=STARTED,
            rules=GB)
        if reading.fired:
            fired_at, sold_bid = t, bid
            break
    # $8 peak gain: a quarter is two ticks: sells at 1.06 or lower, never on the 1.075 flicker,
    # and on the first reading at or under 1.06 -- the path reaches it near t = 908 s
    assert fired_at is not None and fired_at > 800, (step_s, fired_at)
    assert fired_at <= 908 + step_s, (step_s, fired_at)
    assert 1.04 <= sold_bid <= 1.06, sold_bid


def test_the_two_tick_floor_was_a_one_cent_flicker_at_the_lowest_gate():
    """At the bottom of both dials -- gate $3, fraction 0.10 -- a tenth of the peak gain is
    $0.003: a bid one cent under its peak would be a sale on the fraction alone. The two-tick
    floor is what keeps the one-cent flicker from selling the lot: one tick holds, two sell."""
    rules = replace(GB, giveback_fraction=0.10, quick_profit_enabled=False)
    drv = Driver(rules, paid=1.00, gate=3.0)
    drv.read(1, 1.00)
    d = drv.read(2, 1.03)                       # the gate, exactly: arms
    assert d.reason is ExitReason.HOLD and drv.reading.armed is True
    assert drv.reading.sell_at == pytest.approx(1.01)
    assert drv.read(3, 1.02).reason is ExitReason.HOLD            # one cent under the peak
    assert drv.read(4, 1.03).reason is ExitReason.HOLD
    assert drv.read(5, 1.01).reason is ExitReason.GIVEBACK        # two cents


@pytest.mark.parametrize("peak_gain, fraction, sells_at_or_below_gain", [
    (5.0, 0.25, 3.0),       # the gate: two ticks bind (25% of $5 is $1.25)
    (8.0, 0.25, 6.0),       # the operator's example: a $8 peak sells at +$6 or lower
    (20.0, 0.25, 15.0),     # ... a $20 peak at +$15 or lower
    (40.0, 0.25, 30.0),
    (20.0, 0.10, 18.0),     # the bounds of the dial
    (20.0, 0.50, 10.0),
])
def test_the_giveback_threshold_was_a_cent_off_its_boundary(peak_gain, fraction, sells_at_or_below_gain):
    """``max(two ticks, fraction x peak gain)`` below the peak, in whole hundredths of a cent:
    exactly on the line sells, one cent above it does not. Prices built from dollars a contract
    so a float residue cannot decide a boundary."""
    paid = 2.00
    peak = round(paid + peak_gain / 100.0, 2)
    line = round(paid + sells_at_or_below_gain / 100.0, 2)
    # the +$12 tier is off here: with it on it sells at the first reading at +$12, so a peak
    # past $12 can only be reached when the tier could not fire (a stale or unprinted bid).
    rules = replace(GB, giveback_fraction=fraction, quick_profit_enabled=False)
    for bid, expect in ((line, True), (round(line + 0.01, 2), False)):
        drv = Driver(rules, paid=paid, gate=5.0, theta=-0.01)
        drv.read(1, paid)
        drv.read(2, peak)
        d = drv.read(3, bid)
        assert (d.reason is ExitReason.GIVEBACK) is expect, (peak_gain, fraction, bid, d)


# ============================================================= the rule, at its boundaries
@pytest.mark.parametrize("paid, peak", [(1.00, 1.05), (0.95, 1.00), (1.07, 1.12), (2.37, 2.42),
                                        (0.83, 0.88), (1.20, 1.25)])
def test_the_giveback_gate_was_armed_a_cent_short_of_five_dollars(paid, peak):
    """The gate is paid + $5.00 a contract and 'at or above' is armed. Binary floats put
    ``(1.12 - 1.07) * 100`` at 4.999999999999993; compared raw, a lot exactly $5.00 up was not
    armed and the rung never fired on it. Whole hundredths of a cent, like the quick-profit tier."""
    turn = round(peak - 0.02, 2)
    got = first_close(GB, [peak, turn], paid=paid, gate=5.0)
    assert got is not None and got[1].reason is ExitReason.GIVEBACK, (paid, peak, got)


@pytest.mark.parametrize("paid, peak", [(1.00, 1.04), (0.95, 0.99), (1.0005, 1.05)])
def test_a_gain_of_a_cent_under_the_gate_armed_the_giveback(paid, peak):
    """The counter-case: $4.00 up, and $4.95 up on a multi-lot average cost, are not armed."""
    turn = round(peak - 0.02, 2)
    assert first_close(GB, [peak, turn], paid=paid, gate=5.0) is None


def test_the_giveback_fired_on_the_reading_that_first_reached_the_gate():
    """The reading that first reaches +$5 is the peak: nothing is below it, so it arms and does
    not sell -- and a reading two ticks under it afterwards is a sale at +$3."""
    drv = Driver(GB)
    assert drv.read(1, 1.00).reason is ExitReason.HOLD
    d = drv.read(2, 1.05)                      # exactly the gate: arms, does not sell
    assert d.reason is ExitReason.HOLD and drv.reading.armed is True
    assert drv.reading.sell_at == pytest.approx(1.03)
    assert drv.read(3, 1.04).reason is ExitReason.HOLD       # one tick: the flicker
    d = drv.read(4, 1.03)
    assert d.reason is ExitReason.GIVEBACK


def test_a_flat_reading_was_a_downtick():
    """A lot parked at its peak, or one tick under it, is held, not sold on every cycle; a new
    high is not a turn; the first reading two ticks under the (new) peak is."""
    drv = Driver(GB)
    for m, bid in enumerate([1.00, 1.06, 1.06, 1.06, 1.06, 1.05, 1.06], start=1):
        assert drv.read(m, bid).reason is ExitReason.HOLD, m
    assert drv.read(8, 1.07).reason is ExitReason.HOLD       # a new high is not a turn either
    assert drv.read(9, 1.06).reason is ExitReason.HOLD       # one tick under the new peak
    assert drv.read(10, 1.05).reason is ExitReason.GIVEBACK  # two ticks under it


@pytest.mark.parametrize("age", [31.0, 600.0, None, float("nan"), -1.0])
def test_a_single_stale_reading_sold_the_lot(age):
    """Unknown is not zero. A reading older than 30 s -- or of no known age -- that happens to be
    lower is not a turn: nothing is sold on it and it does not become the 'previous' reading the
    next fresh one is compared with."""
    drv = Driver(GB)
    assert drv.read(1, 1.00).reason is ExitReason.HOLD
    assert drv.read(2, 1.06).reason is ExitReason.HOLD
    d = drv.read(3, 1.03, age=age)
    assert d.reason is ExitReason.HOLD, d
    assert drv.reading.fired is None and drv.reading.previous_bid == 1.06
    assert drv.reading.peak_bid == 1.06                       # the stale reading was not read
    assert drv.read(4, 1.06).reason is ExitReason.HOLD        # level with the last fresh reading
    assert drv.read(5, 1.04).reason is ExitReason.GIVEBACK


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), 0.0, -0.5, None])
def test_a_nan_bid_fired_the_giveback(bad):
    """A broken price is not a lower price. ``nan < 1.06`` is False and ``nan >= gate`` is False,
    which is the trap in the other direction too: the reading must be UNKNOWN (``None``), never
    False, and must not become the memory the next reading is compared against."""
    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    d = drv.read(3, bad, mark=1.04)
    assert d.reason is not ExitReason.GIVEBACK, d
    assert drv.reading.fired is None
    assert drv.read(4, 1.06).reason is ExitReason.HOLD
    assert drv.read(5, 1.04).reason is ExitReason.GIVEBACK


def test_a_nan_printed_bid_fired_the_giveback():
    """The printed bid is the one the order is struck at; one that is not a price withholds."""
    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    d = drv.read(3, 1.03, printed=float("nan"))
    assert d.reason is ExitReason.HOLD and drv.reading.fired is None


def test_the_giveback_sold_off_a_modelled_bid_the_book_never_printed():
    """The QUICK-PROFIT-2 mistake in the new rung: ``sellable`` can be a freshmark-shifted number
    the book never printed. The rung judges the LOWER of it and the printed bid, so a modelled
    $1.10 over a printed $1.02 does not arm the gate."""
    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.10, printed=1.02)
    assert drv.reading.armed is False and drv.reading.peak_bid == 1.02
    assert drv.read(3, 1.08, printed=1.00).reason is ExitReason.HOLD
    # and a printed bid above the modelled one arms on the modelled (the lower) one
    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.06, printed=1.10)
    assert drv.reading.peak_bid == 1.06 and drv.reading.armed is True


def test_a_gap_down_from_the_peak_was_sold_at_a_loss_by_a_rung_meant_to_protect_a_gain():
    """The decision the coordinator asked for, and the recorded lot that decided it: a put that
    printed +$5 and gapped to -$18 within two minutes was SOLD at -$18 by the rung and was back
    to -$2 at the hour (the old ladder's exit). The rung protects a GAIN; a bid already under
    the price paid is not its lot. At the 10% below the price it is held (and says so); at the
    25% stop it is the STOP's, which keeps its own name; and exactly AT the price paid -- a gain
    of nothing, the whole of it given back -- it is still sold."""
    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    d = drv.read(3, 0.90)
    assert d.reason is ExitReason.HOLD, d
    assert drv.reading.fired is False and "under the price paid" in drv.reading.why
    assert "giveback: armed" in exits.giveback_look_text(drv.reading, paid=PAID, gate_dollars=5.0)
    assert "stop, the loser cut and the clock own the lot" in exits.giveback_look_text(
        drv.reading, paid=PAID, gate_dollars=5.0)

    drv = Driver(LIVE)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    d = drv.read(3, 0.70)                    # -30% on the bid: past the 25% stop
    assert d.reason is ExitReason.STOP, d

    drv = Driver(GB)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    d = drv.read(3, 1.00)                    # back to exactly the price paid
    assert d.reason is ExitReason.GIVEBACK and "+$0.00 a contract" in d.detail, d

    # the rung itself re-checks: a verdict that says fired, on a bid under the price paid, holds
    hot = GivebackReading(fired=True, bid=0.97, previous_bid=1.06, peak_bid=1.06, armed=True)
    got = should_exit(now=T0 + dt.timedelta(minutes=3), entry_price=PAID, mark=0.98, opened_at=T0,
                      expiry=EXPIRY, sellable=0.97, quote_age_s=5.0, printed_bid=0.97,
                      giveback=hot, rules=GB)
    assert got.reason is ExitReason.HOLD


def test_a_lot_opened_before_the_restart_was_sold_off_a_peak_this_process_never_measured():
    """Restart behaviour, in the rung's own words: a lot opened before this process started has
    no bid path this process measured. The rung does not apply to it and says so; every other
    rung still does (the stop at 25% still sells it)."""
    started_after_fill = T0 + dt.timedelta(minutes=2)
    drv = Driver(LIVE, started=started_after_fill)
    for m, bid in enumerate([1.00, 1.06, 1.04], start=1):
        d = drv.read(m, bid)
        assert d.reason is ExitReason.HOLD, (m, d)
    assert drv.reading.eligible is False and drv.reading.fired is None
    assert "opened before this process started" in drv.reading.why
    d = drv.read(4, 0.70)
    assert d.reason is ExitReason.STOP, d
    # a lot opened EXACTLY when the process started is watched from its first reading
    drv = Driver(GB, started=T0)
    drv.read(1, 1.00)
    drv.read(2, 1.06)
    assert drv.read(3, 1.04).reason is ExitReason.GIVEBACK


def test_a_giveback_with_the_switch_off_sold_a_lot():
    """Requirement Zero: off, a reading that says fired changes nothing, and the default
    ``ExitRules()`` is off. The rung is a switch, not a side effect of a verdict being passed."""
    hot = GivebackReading(fired=True, bid=1.04, previous_bid=1.06, peak_bid=1.06, armed=True)
    common = dict(now=T0 + dt.timedelta(minutes=3), entry_price=PAID, mark=1.05, opened_at=T0,
                  expiry=EXPIRY, sellable=1.04, quote_age_s=5.0, printed_bid=1.04, giveback=hot)
    assert ExitRules().giveback_enabled is False
    assert should_exit(**common).reason is ExitReason.HOLD
    assert should_exit(**common, rules=OLD).reason is ExitReason.HOLD
    assert should_exit(**common, rules=GB).reason is ExitReason.GIVEBACK


def test_a_giveback_sold_a_lot_nobody_could_sell_by_selling():
    """``qty`` is the function's own second gate: a short is a leg this bot never closes."""
    hot = GivebackReading(fired=True, bid=1.04, previous_bid=1.06, peak_bid=1.06, armed=True)
    for qty in (0, -1):
        d = should_exit(now=T0 + dt.timedelta(minutes=3), entry_price=PAID, mark=1.05,
                        opened_at=T0, expiry=EXPIRY, sellable=1.04, quote_age_s=5.0,
                        printed_bid=1.04, giveback=hot, rules=GB, qty=qty)
        assert d.reason is not ExitReason.GIVEBACK


def test_a_giveback_verdict_outlived_the_quote_it_was_read_on():
    """Defence in depth, as TREND re-checks its bar: a verdict that says fired, handed to a call
    whose quote is stale (or whose printed bid is not a price) sells nothing."""
    hot = GivebackReading(fired=True, bid=1.04, previous_bid=1.06, peak_bid=1.06, armed=True)
    base = dict(now=T0 + dt.timedelta(minutes=3), entry_price=PAID, mark=1.05, opened_at=T0,
                expiry=EXPIRY, sellable=1.04, rules=GB, giveback=hot)
    assert should_exit(**base, quote_age_s=5.0, printed_bid=1.04).reason is ExitReason.GIVEBACK
    for kw in ({"quote_age_s": 99.0, "printed_bid": 1.04}, {"quote_age_s": None, "printed_bid": 1.04},
               {"quote_age_s": 5.0, "printed_bid": float("nan")},
               {"quote_age_s": 5.0, "printed_bid": 0.0}):
        assert should_exit(**base, **kw).reason is ExitReason.HOLD, kw


# ================================================================================= precedence
def test_the_giveback_took_a_decision_that_belonged_to_an_earlier_rung():
    """Placed after TARGET, QUICK_PROFIT and STOP and before TRAIL, TREND and LOSER_CUT: each of
    those keeps its own name and its own price, and the new rung only converts what would have
    been a trail, a trend, a cut, THETA, TIME or a hold."""
    hot = GivebackReading(fired=True, bid=1.05, previous_bid=1.06, peak_bid=1.06, armed=True)
    at = T0 + dt.timedelta(minutes=30)

    def decide(rules, **kw):
        base = dict(now=at, entry_price=PAID, mark=1.05, opened_at=T0, expiry=EXPIRY,
                    sellable=1.05, quote_age_s=5.0, printed_bid=1.05, giveback=hot, rules=rules)
        base.update(kw)
        return should_exit(**base)

    assert decide(GB).reason is ExitReason.GIVEBACK
    # earlier rungs win
    assert decide(GB, mark=1.60, sellable=1.60, printed_bid=1.60).reason is ExitReason.TARGET
    assert decide(GB, mark=1.14, sellable=1.14, printed_bid=1.14).reason is ExitReason.QUICK_PROFIT
    assert decide(replace(GB, stop_fraction=0.25), mark=0.70, sellable=0.70,
                  printed_bid=0.70).reason is ExitReason.STOP
    # later rungs lose to it
    trail = replace(GB, trailing_enabled=True)
    assert decide(trail, trail_stop=1.05, trail_sized_this_cycle=True).reason is ExitReason.GIVEBACK
    trend = replace(GB, trend_mode="act")
    verdict = exits.TrendVerdict(fired=True, bar_ts=at - dt.timedelta(seconds=90), reason="x")
    got = decide(trend, trend_verdict=verdict, mark=1.10, sellable=1.10, printed_bid=1.10,
                 giveback=replace(hot, bid=1.10, previous_bid=1.12, peak_bid=1.12))
    assert got.reason is ExitReason.GIVEBACK
    # the loser cut and the give-back are disjoint: the cut needs a bid UNDER the price paid, the
    # rung a bid at or above it, so a lot is never both.
    cut = replace(GB, loser_cut_enabled=True)
    assert decide(cut, peak_bid=1.00, mark=0.97, sellable=0.97, printed_bid=0.97,
                  giveback=replace(hot, bid=0.97)).reason is ExitReason.LOSER_CUT
    # a rung that decides nothing changes nothing: the same path with the rung off is the old one
    assert decide(OLD, giveback=None).reason is ExitReason.HOLD


def test_a_giveback_only_ever_replaced_a_hold_or_a_clock():
    """The equivalence on 1,000 seeded random paths with the rung ON and the stop and the cut at
    the old values: until the rung's own first sale every decision is the old ladder's, byte for
    byte; and at that reading the old ladder was holding, or about to sell on THETA or TIME."""
    rows = fired = 0
    for paid, opened_at, expiry, theta, path in paths.random_paths():
        old, new = Driver(OLD, paid=paid, opened_at=opened_at, theta=theta, expiry=expiry), \
            Driver(GB, paid=paid, opened_at=opened_at, theta=theta, expiry=expiry)
        for minute, bid, ask, age in path:
            a = old.read(minute, bid, ask=ask, age=age)
            b = new.read(minute, bid, ask=ask, age=age)
            rows += 1
            if b.reason is ExitReason.GIVEBACK:
                fired += 1
                assert a.reason in (ExitReason.HOLD, ExitReason.THETA, ExitReason.TIME), (a, b)
                break
            assert (a.reason, a.detail, a.urgency) == (b.reason, b.detail, b.urgency), (
                minute, bid, a, b)
            if a.should_close:
                break
    assert rows > 20000 and fired > 100, (rows, fired)


# =============================================================== the old ladder, to the byte
BASE_DIGEST = "ed7cd29750f1a535846dca73c3ef03d65900ebe85c1d414bca2788bedac26cbd"
BASE_ROWS = 26116
BASE_ARM_DIGEST = "111b8c8d795d4f85cc37e63f52e19e82bcec71381fe97916a1ced72b7072b0b8"
BASE_ARM_ROWS = 38911


def test_the_rollback_settings_were_not_the_ladder_of_base_9e5245d():
    """The promise: with the rung off, the stop at 0.50 and the cut off, every decision on 1,000
    seeded random paths and on the eleven REAL recorded round trips is byte for byte the one
    base_tsla 9e5245d made. ``BASE_DIGEST`` was produced by running
    ``tests/profit_turn_paths.py`` against that commit's source (``git archive``), not by this
    tree. Both spellings of 'off' -- the field left at its default, and set explicitly."""
    sha, rows = paths.digest(paths.old_ladder_rules())
    assert (sha, rows) == (BASE_DIGEST, BASE_ROWS)
    sha, rows = paths.digest(paths.old_ladder_rules(giveback_enabled=False))
    assert (sha, rows) == (BASE_DIGEST, BASE_ROWS)


# =========================================================================== the reasons
def test_every_exit_reason_is_still_one_the_cooloff_knows_about():
    """A give-back sale in profit is a profit sale: it joins the quick-profit cool-off set, by
    reason, so the boot's recovery of the day's sales from the ledger names it too."""
    assert ExitReason.QUICK_PROFIT in COOLOFF_AFTER_PROFIT
    assert ExitReason.GIVEBACK in COOLOFF_AFTER_PROFIT
    assert ExitReason.GIVEBACK in exits.COOLOFF_NEEDS_A_GAIN
    assert ExitReason.QUICK_PROFIT not in exits.COOLOFF_NEEDS_A_GAIN


# ============================================================================ the engine
E_OCC = "TSLA260925C00380000"
E_EXPIRY = dt.date(2026, 9, 25)
E_PAID = 1.20
E_T0 = NOW - dt.timedelta(minutes=12)          # the fill; cycle k is at E_T0 + k minutes


def _at(k: float) -> dt.datetime:
    return E_T0 + dt.timedelta(minutes=k)


def _q(bid: float):
    return quote(occ_symbol=E_OCC, expiry=E_EXPIRY, bid=bid, ask=round(bid + 0.04, 2), delta=0.30,
                 theta=-0.05)


class _Rec(SimulatedBroker):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.sent: list = []

    def submit(self, intent, idempotency_key):
        self.sent.append((intent, idempotency_key))
        return super().submit(intent, idempotency_key)


class Rig:
    """One lot bought at $1.20 at E_T0, cycles a minute apart, a fresh book every cycle.

    The configuration's data directories point into ``tmp_path``: the default is the live bot's
    own ``~/.trading-bot``, which a test must never read.
    """

    def __init__(self, tmp_path, *, rules=GB, started_at=None, paid=E_PAID, fetch_bars=None):
        self.rules = rules
        self.pf = _book(E_OCC, price=paid, at=E_T0)
        self.broker = _Rec(clock=E_T0)
        self.config = {**load_config(env={}), "data_dir": str(tmp_path),
                       "parquet_dir": str(tmp_path / "parquet"),
                       "sqlite_path": str(tmp_path / "tbot.sqlite3")}
        self.fetch_bars = fetch_bars
        self.engine = _engine(self.pf, None, broker=self.broker, exit_rules=rules,
                              config=self.config, fetch_bars=fetch_bars,
                              process_started_at=started_at or E_T0 - dt.timedelta(hours=1))

    def cycle(self, k, bid, *, age_s=0.0):
        when = _at(k)
        quoted = _q(bid)
        snap = ChainSnapshot(source="cboe", snapshot_ts=when - dt.timedelta(seconds=age_s),
                             ingest_ts=when, spot=353.0, quotes=[quoted])
        return self.engine._run_exits(when, marks={E_OCC: quoted.mid}, snapshot=snap)

    def sold(self):
        return [i for i, _k in self.broker.sent]


# the lot is read at k=1..: +$6 at minute 3, then a turn to 1.24 at minute 4
_UP_AND_TURN = [1.17, 1.20, 1.26, 1.24]


def test_a_giveback_exit_took_a_second_sell_path(tmp_path):
    """The mistake: a new reason with its own order construction. Driven for real: a lot that was
    up $6 and ticks down goes out as ONE sell with the reason ``giveback``, priced by the function
    every other reason uses; and the engine still contains one place that builds a SELL leg and
    names no reason for it."""
    from tbot.risk.exits import exit_limit, sellable_mark

    rig = Rig(tmp_path)
    for k, bid in enumerate(_UP_AND_TURN[:-1], start=1):
        assert rig.cycle(k, bid) == [], (k, bid)
    lines = rig.cycle(4, _UP_AND_TURN[-1])
    assert len(lines) == 1 and "giveback" in lines[0] and "[closed]" in lines[0], lines
    (intent,) = rig.sold()
    assert intent.meta["reason"] == "giveback" and intent.meta["exit"] is True
    assert intent.legs[0].side.value.lower() == "sell"
    quoted = _q(1.24)
    assert intent.limit_price == exit_limit(quoted, "normal",
                                            sellable=sellable_mark(quoted.mid, quoted))
    assert rig.pf.positions[E_OCC].quantity == 0

    import tbot.engine as engine_mod
    src = pathlib.Path(engine_mod.__file__).read_text()
    assert src.count("side=Side.SELL") == 1, "a second place builds a sell order"
    assert "ExitReason.GIVEBACK" not in src, "the engine names the reason: parametrise, not fork"


def test_a_giveback_forgot_the_peak_after_a_restart_and_sold_a_lot_it_never_watched(tmp_path):
    """The engine, with a restart: process B starts after the fill and never saw the +$6. It must
    NOT sell on a down-tick against a peak it did not measure, says so in the exit look, and the
    stop at 25% still applies to the lot."""
    rig = Rig(tmp_path)
    for k, bid in enumerate(_UP_AND_TURN[:3], start=1):
        rig.cycle(k, bid)
    b = _engine(rig.pf, None, broker=rig.broker, exit_rules=LIVE, config=rig.config,
                process_started_at=_at(3.5))
    for k, bid in ((4, 1.24), (5, 1.22), (6, 1.21)):
        when = _at(k)
        quoted = _q(bid)
        snap = ChainSnapshot(source="cboe", snapshot_ts=when, ingest_ts=when, spot=353.0,
                             quotes=[quoted])
        assert b._run_exits(when, marks={E_OCC: quoted.mid}, snapshot=snap) == [], k
    assert rig.sold() == []
    look = b.last_exit_look[E_OCC][1]
    assert "giveback: not eligible" in look and "opened before this process started" in look, look
    # the other rungs still apply: a -26% bid is stopped
    when = _at(7)
    quoted = _q(0.88)
    snap = ChainSnapshot(source="cboe", snapshot_ts=when, ingest_ts=when, spot=353.0,
                         quotes=[quoted])
    lines = b._run_exits(when, marks={E_OCC: quoted.mid}, snapshot=snap)
    assert lines and "stop" in lines[0], lines


def test_a_giveback_sale_in_profit_was_bought_straight_back(tmp_path):
    """A sale in profit joins the 15-minute cool-off, as the quick-profit sale does: sold at the
    bid, and the desk would buy the same contract at the ask in the same tick."""
    rig = Rig(tmp_path)
    for k, bid in enumerate(_UP_AND_TURN, start=1):
        rig.cycle(k, bid)
    assert rig.pf.positions[E_OCC].quantity == 0
    assert E_OCC in rig.engine._profit_cooloff(_at(4))
    assert E_OCC not in rig.engine._cooling_off(_at(4))


def test_a_gap_down_giveback_sale_was_remembered_as_a_profit_sale(tmp_path):
    """What happens when a give-back sale REALISES a loss. The rung never fires on a bid under the
    price paid, but the fill is struck at the worse of the recorded and the corrected view (the
    simulator's pessimism, a real venue's slippage), so a sale at a bid of exactly the price paid
    can book a loss. It is not a profit, so it is not remembered as one -- the refusal would say
    'sold for a profit' about a loss -- and the loss cooling-off, which keys on the realised
    result, holds the contract instead, for its longer window."""
    class _Slips(_Rec):
        """A venue that fills ten cents under the printed bid."""

        def submit(self, intent, idempotency_key):
            order = super().submit(intent, idempotency_key)
            return replace(order, fills=[replace(f, price=round(f.price - 0.10, 2))
                                         for f in order.fills])

    rig = Rig(tmp_path)
    rig.broker = _Slips(clock=E_T0)
    rig.engine = _engine(rig.pf, None, broker=rig.broker, exit_rules=GB, config=rig.config,
                         process_started_at=E_T0 - dt.timedelta(hours=1))
    for k, bid in enumerate([1.17, 1.20, 1.26, 1.20], start=1):
        rig.cycle(k, bid)
    assert rig.sold()[0].meta["reason"] == "giveback"
    assert rig.pf.positions[E_OCC].last_round_trip < 0
    assert E_OCC not in rig.engine._profit_cooloff(_at(4)), "a loss was filed as a profit sale"
    assert E_OCC in rig.engine._cooling_off(_at(4)), "the loss cooling-off did not hold it"


def test_the_giveback_memory_outlived_the_position(tmp_path):
    """Per-lot memory is forgotten when the position leaves the book: a contract bought again is
    a NEW lot with its own fill time, and must not inherit the peak of the one that closed."""
    rig = Rig(tmp_path)
    for k, bid in enumerate(_UP_AND_TURN, start=1):
        rig.cycle(k, bid)
    assert rig.pf.positions[E_OCC].quantity == 0
    rig.cycle(5, 1.20)                       # the next exit stage, with the position gone
    assert rig.engine._giveback_states == {}


def test_the_giveback_look_said_nothing_about_the_gate(tmp_path):
    """The reader: ``/api/positions`` serves ``last_exit_look``'s text as ``exit_detail``. It must
    say whether the gate is armed, the peak gain and the price a sale waits for."""
    rig = Rig(tmp_path)
    rig.cycle(1, 1.17)
    look = rig.engine.last_exit_look[E_OCC][1]
    assert "giveback: not armed" in look and "+$5.00" in look, look
    rig.cycle(2, 1.20)
    rig.cycle(3, 1.26)
    look = rig.engine.last_exit_look[E_OCC][1]
    assert "giveback: armed" in look and "$1.26" in look and "+$6.00" in look, look
    assert "at or below $1.24" in look, look


def test_a_giveback_switch_off_left_state_behind(tmp_path):
    """Off, nothing is read, kept or written -- and the exit look is exactly what it was."""
    rig = Rig(tmp_path, rules=OLD)
    for k, bid in enumerate(_UP_AND_TURN, start=1):
        rig.cycle(k, bid)
    assert rig.engine._giveback_states == {}
    assert rig.sold() == []
    assert "giveback" not in rig.engine.last_exit_look[E_OCC][1]


def test_a_giveback_raised_inside_the_exit_stage(monkeypatch, tmp_path):
    """A cycle never raises: a step that fails is 'unknown', the other rungs still run, and the
    position is still managed (the stop sells it)."""
    def boom(*_a, **_k):
        raise RuntimeError("giveback blew up")

    import tbot.engine as engine_mod
    monkeypatch.setattr(engine_mod, "giveback_step", boom)
    rig = Rig(tmp_path, rules=replace(GB, stop_fraction=0.25))
    assert rig.cycle(1, 1.17) == []
    lines = rig.cycle(2, 0.88)
    assert lines and "stop" in lines[0], lines


# ================================================================== config and the prod doors
NEW_KEYS = ("giveback_enabled", "giveback_gate_dollars", "giveback_fraction",
            "exit_trend_mode")


def test_the_paper_defaults_were_not_the_operators_ladder():
    cfg = load_config(env={})
    assert cfg["giveback_enabled"] is True and cfg["giveback_gate_dollars"] == 5.0
    assert cfg["giveback_fraction"] == 0.25 and cfg["exit_trend_mode"] == "act"
    assert cfg["stop_fraction"] == 0.25
    # The lead's decision, 13 Oct: the 10-minute loser cut ships OFF, exactly as at 9e5245d (the
    # replay of the live code lost $22 / $18 on it). Its dial, bounds and numbers all stay.
    assert cfg["loser_cut_enabled"] is False
    assert cfg["loser_cut_minutes"] == 10.0 and cfg["loser_cut_reach_dollars"] == 5.0
    assert cfg["quick_profit_enabled"] is True and cfg["max_hold_hours"] == 1.0
    # the dataclass defaults stay the ladder's own: only the configuration changed
    plain = ExitRules()
    assert (plain.stop_fraction, plain.loser_cut_enabled, plain.giveback_enabled) == (
        0.50, False, False)
    assert plain.trend_mode == "off" and plain.giveback_fraction == 0.25


@pytest.mark.parametrize("key, asked", [
    ("TBOT_GIVEBACK_ENABLED", "true"), ("TBOT_STOP_FRACTION", "0.2"),
    ("TBOT_LOSER_CUT_ENABLED", "true")])
def test_a_prod_host_ran_the_papers_ladder_through_the_environment(key, asked):
    """QUICK-PROFIT-2 F7 in a new place, door one: a prod profile (or any real-money venue's
    credentials, which force it) runs the old values whatever an environment line says."""
    cfg = load_config(env={**PROD, key: asked})
    assert (cfg["giveback_enabled"], cfg["stop_fraction"], cfg["loser_cut_enabled"]) == (
        False, 0.50, False)
    venue = load_config(env={"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set", key: asked})
    assert venue["profile"] == "prod"
    assert (venue["giveback_enabled"], venue["stop_fraction"], venue["loser_cut_enabled"]) == (
        False, 0.50, False)


@pytest.mark.parametrize("row", [{"giveback_enabled": True}, {"stop_fraction": 0.2},
                                 {"stop_fraction": 0.25}, {"loser_cut_enabled": True}])
def test_a_prod_host_ran_the_papers_ladder_through_a_settings_row(row):
    """Door two: a shared settings row, applied after the environment AND after the table."""
    prod = load_config(env=dict(PROD))
    merged = apply_overlay(prod, row, env=dict(PROD))
    assert (merged["giveback_enabled"], merged["stop_fraction"], merged["loser_cut_enabled"]) == (
        False, 0.50, False)


def test_a_prod_host_booted_with_the_papers_ladder(tmp_path):
    """Door three, through the boot and not the function: what the application is BUILT with, on
    a prod profile with every paper value asked for in a row AND a line, and the rules the engine
    then decides with."""
    from tbot import app as app_mod

    (tmp_path / "config_cache.json").write_text(json.dumps(
        {"giveback_enabled": True, "stop_fraction": 0.2, "loser_cut_enabled": True}))
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true", **PROD,
                         "TBOT_GIVEBACK_ENABLED": "true", "TBOT_STOP_FRACTION": "0.2",
                         "TBOT_LOSER_CUT_ENABLED": "true"})
    try:
        cfg, rules = app.config, app.engine.exit_rules
    finally:
        app.close()
    assert (cfg["giveback_enabled"], cfg["stop_fraction"], cfg["loser_cut_enabled"]) == (
        False, 0.50, False)
    assert (rules.giveback_enabled, rules.stop_fraction, rules.loser_cut_enabled) == (
        False, 0.50, False)


def test_the_paper_account_kept_the_ladder_it_was_given():
    """The counter-case: the pins are prod's. Paper obeys a row and a line inside the bounds."""
    paper = load_config(env={})
    merged = apply_overlay(paper, {"stop_fraction": 0.5, "giveback_enabled": False,
                                   "loser_cut_enabled": False}, env={})
    assert (merged["stop_fraction"], merged["giveback_enabled"],
            merged["loser_cut_enabled"]) == (0.5, False, False)
    assert load_config(env={"TBOT_STOP_FRACTION": "0.3"})["stop_fraction"] == 0.3
    assert load_config(env={"TBOT_GIVEBACK_GATE_DOLLARS": "8"})["giveback_gate_dollars"] == 8.0


def test_the_prod_pins_are_the_old_values_and_are_declared_once():
    assert PROD_PINNED["giveback_enabled"] is False
    assert PROD_PINNED["stop_fraction"] == 0.50
    assert PROD_PINNED["loser_cut_enabled"] is False
    assert ExitRules.__dataclass_fields__["stop_fraction"].default == PROD_PINNED["stop_fraction"]


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("value", [2.99, 0.0, -1.0, 12.01, 99.0, float("nan"), float("inf")])
def test_an_out_of_range_giveback_gate_was_accepted(door, value, caplog):
    """A gate of $0.50 is a rung that sells on every tick of a lot that is up a cent; $50 is the
    quick-profit tier's job. 3 to 12, by BOTH doors."""
    key = "giveback_gate_dollars"
    if door == "environment":
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={"TBOT_GIVEBACK_GATE_DOLLARS": str(value)})
        assert cfg[key] == DEFAULTS[key], f"{value} was obeyed"
        assert any(r.levelno >= logging.ERROR and "TBOT_GIVEBACK_GATE_DOLLARS" in r.getMessage()
                   for r in caplog.records)
    else:
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert key not in accepted and complaints and key in complaints[0]


@pytest.mark.parametrize("value", [3.0, 5.0, 8.0, 12.0])
def test_a_giveback_gate_inside_the_bounds_was_refused(value):
    key = "giveback_gate_dollars"
    accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
    assert accepted == {key: value} and not complaints
    assert load_config(env={"TBOT_GIVEBACK_GATE_DOLLARS": str(value)})[key] == value


def test_the_two_doors_were_given_different_bounds_for_the_giveback_gate():
    key = "giveback_gate_dollars"
    assert ENV_RANGES[key] == BOUNDS[key] == (3.0, 12.0)
    assert 3.0 <= DEFAULTS[key] <= 12.0


def test_the_ladder_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints(capsys):
    """The documented way back is three rows to SET -- ``giveback_enabled`` false,
    ``stop_fraction`` 0.5, ``loser_cut_enabled`` false -- and ``config_sync``'s bare ``--apply``
    deleted every disagreeing row, which re-seeds the new defaults and silently undoes the
    rollback (the QUICK-PROFIT-2 F9 mistake in three new keys)."""
    from tests.test_quick_profit_fix_rollback import _Rows, _Table

    rows = {"giveback_enabled": False, "stop_fraction": 0.5, "loser_cut_enabled": False}
    config = load_config(env={})
    assert standing_rollback_rows(config, rows) == set(rows)
    mirror = _Rows(dict(rows))
    code = config_sync.main(["--apply"], table=_Table(mirror=mirror), overlay=dict(rows))
    text = capsys.readouterr().out
    assert mirror.deleted == [] and code == 0, (mirror.deleted, text)
    assert "kept on purpose" in text and "Clear it with" not in text, text


def test_a_stale_ladder_row_outranked_the_new_default_without_a_word(caplog):
    """The 13 Oct caps' lesson: a row seeded from the OLD default (``stop_fraction`` 0.5, which
    STACK-1's first boot wrote) outranks the new one, so a merge alone changes nothing on the live
    bot. With the give-back rung ON (the master of the rollback) that row is NOT the rollback, and
    the boot names it with the command that clears it by name. ``loser_cut_enabled``'s seeded
    false is the default again (the cut ships OFF), so it is not drift and is not named."""
    config = load_config(env={})
    stale = {"stop_fraction": 0.5, "loser_cut_enabled": False}
    assert standing_rollback_rows(config, {"stop_fraction": 0.5}) == frozenset()
    with caplog.at_level(logging.INFO, logger="tbot.storage.config_sync"):
        merged = apply_overlay(config, stale, env={})
    assert merged["stop_fraction"] == 0.5 and merged["loser_cut_enabled"] is False
    text = "\n".join(r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING)
    assert "--apply stop_fraction" in text, text
    assert "--apply loser_cut_enabled" not in text, text
    # the same, through the boot line: it names the row and the one command
    from tests.test_quick_profit_fix_ceiling import _boot

    boot = _boot(rows={"stop_fraction": 0.5})
    said = [r.getMessage() for r in boot if r.levelno == logging.WARNING
            and "settings row holds a value other than the built-in default" in r.getMessage()]
    assert len(said) == 1 and "stop_fraction" in said[0], said
    assert "--apply stop_fraction" in said[0] and "loser_cut_enabled" not in said[0], said
    # a row somebody CHOSE (0.20) is not the old default seeded: the boot does not say it is
    chosen = _boot(rows={"stop_fraction": 0.20})
    assert not [r for r in chosen if r.levelno == logging.WARNING
                and "settings row holds a value other than the built-in default"
                in r.getMessage()], "a chosen row was named as a stale seeded one"


@pytest.mark.parametrize("key", NEW_KEYS)
def test_a_new_giveback_key_was_read_by_nobody(key, tmp_path):
    """CLAUDE.md: a component that is built, tested and never called is not a feature. The build
    reads each key from the post-overlay configuration onto the engine's ``ExitRules``."""
    from tbot import app as app_mod

    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        attr = {"exit_trend_mode": "trend_mode"}.get(key, key)
        assert getattr(app.engine.exit_rules, attr) == app.config[key]
    finally:
        app.close()


def test_the_switches_page_had_no_words_for_the_new_switch():
    from tbot.web import api as api_mod

    text = api_mod._SWITCH_WHAT.get("giveback_enabled", "")
    assert "give" in text.lower() and "paper" in text.lower(), text
    cut = api_mod._SWITCH_WHAT["loser_cut_enabled"]
    assert "Off by default" in cut and "one row" in cut, (
        "the Switches page must say the loser cut ships OFF and that one row turns it on")


def test_the_shadow_arm_and_the_live_rung_are_declared_with_one_gate():
    """The shadow arm D7P5's frozen $5 is the live default; moving the live dial is a new trial
    for the live rung, never an edit of the arm."""
    assert ARMS["D7P5"].param == DEFAULTS["giveback_gate_dollars"] == 5.0
    assert "D7P5" in ALL_ARMS


@pytest.mark.parametrize("door", ["environment", "settings row"])
@pytest.mark.parametrize("value", [0.09, 0.0, -0.25, 0.51, 1.0, 25.0, float("nan"), float("inf")])
def test_an_out_of_range_giveback_fraction_was_accepted(door, value, caplog):
    """A fraction of 0.01 is the two-tick flicker again; 1.0 never sells (the bid would have to
    fall to the price paid's worth of peak). 0.10 to 0.50, by BOTH doors."""
    key = "giveback_fraction"
    if door == "environment":
        with caplog.at_level(logging.ERROR, logger="tbot.config"):
            cfg = load_config(env={"TBOT_GIVEBACK_FRACTION": str(value)})
        assert cfg[key] == DEFAULTS[key], f"{value} was obeyed"
    else:
        accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
        assert key not in accepted and complaints and key in complaints[0]


@pytest.mark.parametrize("value", [0.10, 0.25, 0.5])
def test_a_giveback_fraction_inside_the_bounds_was_refused(value):
    key = "giveback_fraction"
    accepted, complaints = validate_overlay({key: value}, dict(DEFAULTS))
    assert accepted == {key: value} and not complaints
    assert load_config(env={"TBOT_GIVEBACK_FRACTION": str(value)})[key] == value
    assert ENV_RANGES[key] == BOUNDS[key] == (0.10, 0.50)


def test_a_random_walk_never_raised_inside_the_giveback_step():
    """A failing reading is unknown, never an exception (a cycle never raises): garbage in every
    position of the signature, 500 times."""
    rng = random.Random(7)
    junk = [None, float("nan"), float("inf"), -1.0, 0.0, 1.0, 1.06, 1e9, "x", True]
    state = None
    for _ in range(500):
        try:
            state, reading = giveback_step(
                state, price_paid=rng.choice([1.0, 0.0, -1.0, float("nan"), 2.5]),
                opened_at=T0, now=T0 + dt.timedelta(seconds=rng.randint(-10, 4000)),
                sellable=rng.choice(junk), printed_bid=rng.choice(junk),
                quote_age_s=rng.choice([None, 5.0, 99.0, float("nan")]), gate_dollars=5.0,
                fraction=0.25, process_started_at=STARTED, rules=GB)
        except TypeError:
            continue             # a non-number is a caller bug the type system names
        assert reading.fired in (True, False, None)


def test_the_random_walk_test_was_vacuous_because_the_call_raised_a_type_error():
    """The previous test swallows ``TypeError``; it passed for a week with the keyword missing.
    Prove the call it makes is a real one: with every argument good it returns a reading."""
    state, reading = giveback_step(
        None, price_paid=1.0, opened_at=T0, now=T0 + dt.timedelta(minutes=1), sellable=1.06,
        printed_bid=1.06, quote_age_s=5.0, gate_dollars=5.0, fraction=0.25,
        process_started_at=STARTED, rules=GB)
    assert reading.fired is False and reading.armed is True and state.high == 1.06


@pytest.mark.parametrize("fraction", [0.0, -0.25, float("nan"), float("inf")])
def test_an_unusable_giveback_fraction_was_read_as_did_not_fire(fraction):
    """Unknown is not 'did not fire': an armed lot whose fraction cannot be read has no sell level
    and the verdict is ``None``, said in words, never a quiet ``False`` (and never a sale)."""
    state = None
    for k, bid in enumerate([1.00, 1.06, 1.05], start=1):
        state, reading = giveback_step(
            state, price_paid=PAID, opened_at=T0, now=T0 + dt.timedelta(minutes=k), sellable=bid,
            printed_bid=bid, quote_age_s=5.0, gate_dollars=5.0, fraction=fraction,
            process_started_at=STARTED, rules=GB)
    assert reading.fired is None and "fraction is not a usable number" in reading.why


# ============================================================================ theta
@pytest.mark.parametrize("theta", [None, 0.0, float("nan"), float("inf"), -float("inf"), 0.05])
def test_a_nan_or_zero_theta_was_read_as_no_decay_and_the_theta_exit_never_fired(theta):
    """CLAUDE.md section 2: unknown is not zero. The decay rung charged an absent theta at the
    measured worst case and read every other unreadable one as no decay at all: entry 2.00, held
    1.5 trading hours on a 2 hour clock -- ``None`` sold on THETA, a placeholder ``0.0`` and a
    NaN held. Readable now is the entry filters' own definition (``daily_decay_fraction``:
    finite, negative, over a positive premium); anything else is charged at ``assumed_daily_
    decay`` exactly as ``None`` is."""
    opened = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    rules = ExitRules(max_hold_hours=2.0, expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    d = should_exit(now=opened + dt.timedelta(minutes=90), entry_price=2.00, mark=2.00,
                    opened_at=opened, expiry=dt.date(2026, 9, 18), theta=theta, rules=rules)
    assert d.reason is ExitReason.THETA, (theta, d)
    assert "assumed at the measured worst case" in d.detail


def test_a_readable_theta_was_charged_as_an_unreadable_one():
    """The counter-case, byte for byte: a readable slow decay is a hold, a readable fast one the
    same THETA with no 'assumed' provenance, and a readable theta is charged by the arithmetic
    it always was."""
    opened = dt.datetime(2026, 9, 4, 9, 30, tzinfo=ET)
    rules = ExitRules(max_hold_hours=2.0, expiry_close_before_end_min=30.0, cycle_seconds=60.0)
    common = dict(now=opened + dt.timedelta(minutes=90), entry_price=2.00, mark=2.00,
                  opened_at=opened, expiry=dt.date(2026, 9, 18), rules=rules)
    assert should_exit(**common, theta=-0.02).reason is ExitReason.HOLD
    fast = should_exit(**common, theta=-2.0)
    assert fast.reason is ExitReason.THETA and "assumed" not in fast.detail


# ===================================================================== the profit cool-off
def test_a_target_sale_was_bought_straight_back(tmp_path):
    """The omission the risk refute pass found: ``COOLOFF_AFTER_PROFIT`` covered the quick-profit
    tier only, so a +50% sale could be bought back at the ask by the next drive fire. A TARGET
    sale in profit joins the 15-trading-minute memory."""
    rig = Rig(tmp_path, rules=replace(OLD, quick_profit_enabled=False))
    lines = rig.cycle(1, 1.85)
    assert len(lines) == 1 and "target" in lines[0], lines
    assert E_OCC in rig.engine._profit_cooloff(_at(1))
    assert E_OCC not in rig.engine._cooling_off(_at(1))


def test_a_profit_sale_outlived_its_fifteen_trading_minutes(tmp_path):
    rig = Rig(tmp_path, rules=replace(OLD, quick_profit_enabled=False))
    rig.cycle(1, 1.85)
    assert E_OCC in rig.engine._profit_cooloff(_at(1 + 14))
    assert E_OCC not in rig.engine._profit_cooloff(_at(1 + 16))


def test_a_stop_started_the_profit_cooloff(tmp_path):
    """A loss is the loss cooling-off's: a stop is not remembered as a profit sale."""
    rig = Rig(tmp_path, rules=OLD)
    lines = rig.cycle(1, 0.50)
    assert lines and "stop" in lines[0], lines
    assert E_OCC not in rig.engine._profit_cooloff(_at(1))
    assert E_OCC in rig.engine._cooling_off(_at(1))


def test_a_ledger_giveback_loss_was_recovered_as_a_profit_sale_after_a_restart(monkeypatch):
    """The boot's recovery from the ledger is by reason, and a give-back that gapped under its
    price is not a profit sale: the seeding skips a trip the reason says is a gain and the
    prices say is a loss, and keeps one that is."""
    import sqlite3

    import tbot.storage.roundtrips as rt
    from tbot.app import _seed_profit_cooloff

    day = dt.datetime(2026, 9, 14, 10, 30, tzinfo=ET)

    def trip(occ, reason, entry, exit_):
        return rt.RoundTrip(
            occ_symbol=occ, quantity=1, entry_price=entry, exit_price=exit_, entry_fees=0.05,
            exit_fees=0.07, opened_at=day - dt.timedelta(minutes=20), closed_at=day,
            why_sold={"reason": reason})

    class Eng:
        def __init__(self):
            self.seeded: dict = {}

        def seed_profit_taken(self, sold):
            self.seeded = dict(sold)

    trips = [trip("TSLA260918C00380000", "giveback", 1.20, 1.10),      # a loss
             trip("TSLA260918C00385000", "giveback", 1.20, 1.28),      # a gain
             trip("TSLA260918C00390000", "quick_profit", 1.20, 1.33),
             trip("TSLA260918C00395000", "stop", 1.20, 0.50)]
    monkeypatch.setattr(rt, "read_round_trips", lambda conn: (trips, []))
    eng = Eng()
    _seed_profit_cooloff(eng, sqlite3.connect(":memory:"), now=day + dt.timedelta(minutes=1))
    assert set(eng.seeded) == {"TSLA260918C00385000", "TSLA260918C00390000"}, eng.seeded


# ====================================================================== the replay table
def test_the_replay_table_in_the_doc_was_not_the_one_the_code_printed():
    """``docs/profit-turn.md`` prints the old ladder and the new one on the same recorded real
    lots. This test READS the doc's two tables and the CLAUDE.md section 4 paragraph and compares
    every published total with the replay (``tests/profit_turn_replay.py``) as it runs here, so
    the doc, the section and the code cannot drift: one cent edited in the doc's table, or in the
    section's prose, fails it. (An earlier version pinned the same totals as literals inside the
    test and never opened the doc; the verifier edited a cent in the table and it stayed green.)
    The totals are S1 (priced on the next recorded bid, net of $0.12 a round trip) and S0 (the
    firing row's own bid), eleven full-session lots (set A) and fourteen (set B). A description of
    11 to 14 real lots on 8 to 10 independent windows against a floor of 30 -- not a finding."""
    from tests import profit_turn_replay as rp

    full, every = rp.load_lots(full_paths_only=True), rp.load_lots()
    assert (len(full), len(every)) == (11, 14)
    a = {n: rp.summary(o) for n, o in rp.table(full).items()}
    b = {n: rp.summary(o) for n, o in rp.table(every).items()}

    # --- the doc's two tables, read from the file, row for row against the replay just run
    doc = (ROOT / "docs" / "profit-turn.md").read_text()

    def doc_rows(heading):
        """(wins, losses, total S1, total S0) of each row of the table that follows ``heading``."""
        table = doc.split(heading, 1)[1].split("\n\n")[1]
        out = []
        for line in table.splitlines():
            cells = [c.strip().strip("*") for c in line.strip().strip("|").split("|")]
            if len(cells) >= 6 and cells[3].startswith(("-$", "+$", "$")):
                out.append((int(cells[1]), int(cells[2]),
                            float(cells[3].replace("$", "")), float(cells[4].replace("$", ""))))
        return out

    for heading, got in (("**Set A**", a), ("**Set B**", b)):
        want = [(s["wins"], s["losses"], s["total_s1"], s["total_s0"]) for s in got.values()]
        assert len(want) == 9, (heading, list(got))
        assert doc_rows(heading) == want, (heading, doc_rows(heading), want)

    # --- the prose that quotes the totals: the doc's "said in words" paragraph and CLAUDE.md
    def money(x):
        return f"-${abs(x):.2f}" if x < 0 else f"${x:.2f}"

    def gap(x):
        return f"{'+' if x >= 0 else '-'}${abs(x):.2f}"

    def flat(text):
        return " ".join(text.split())

    sa1, oa1, sa0, oa0 = (a["SHIPS"]["total_s1"], a["OLD"]["total_s1"],
                          a["SHIPS"]["total_s0"], a["OLD"]["total_s0"])
    sb1, ob1, sb0, ob0 = (b["SHIPS"]["total_s1"], b["OLD"]["total_s1"],
                          b["SHIPS"]["total_s0"], b["OLD"]["total_s0"])
    assert sa0 < oa0, "the prose below says WORSE on set A priced on the firing row's bid"
    said_in_words = flat(
        f"{money(sa1)} against {money(oa1)} ({gap(sa1 - oa1)}) on A and {money(sb1)} against "
        f"{money(ob1)} ({gap(sb1 - ob1)}) on B. **Priced on the firing row's own bid (S0) it is "
        f"WORSE than the old ladder on set A**: {money(sa0)} against {money(oa0)} "
        f"({gap(sa0 - oa0)}); on B it is better, {money(sb0)} against {money(ob0)} "
        f"({gap(sb0 - ob0)}).")
    assert said_in_words in flat(doc), said_in_words
    section_4 = flat((ROOT / "CLAUDE.md").read_text())
    want = (f"totals {money(sa1)} against the old ladder's {money(oa1)} ({money(sb1)} against "
            f"{money(ob1)}) priced on the next recorded bid, and {money(sa0)} against "
            f"{money(oa0)} (WORSE by ${abs(sa0 - oa0):.2f} on the first set; {money(sb0)} "
            f"against {money(ob0)} on the second) priced on the firing row's own bid")
    assert want in section_4, want

    # --- and the same totals, pinned in the test, so a replay that moved is read before a doc is
    assert {n: s["total_s1"] for n, s in a.items()} == {
        "OLD": -29.32, "STOP25": -25.32, "CUT10": -51.32, "GB-D7P5": -44.32, "GB-LIVE": -25.32,
        "GB-LIVE+STOP25": -21.32, "SHIPS": -21.32, "SHIPS+CUT": -47.32, "OLD+TREND": -29.32}
    assert {n: s["total_s1"] for n, s in b.items()} == {
        "OLD": -63.68, "STOP25": -68.68, "CUT10": -81.68, "GB-D7P5": -64.68, "GB-LIVE": -48.68,
        "GB-LIVE+STOP25": -53.68, "SHIPS": -53.68, "SHIPS+CUT": -66.68, "OLD+TREND": -63.68}
    # priced on the firing row's own bid (S0) the shipped ladder is WORSE than the old one on A
    assert (a["OLD"]["total_s0"], a["SHIPS"]["total_s0"]) == (-22.32, -24.32)
    assert (b["OLD"]["total_s0"], b["SHIPS"]["total_s0"]) == (-58.68, -55.68)
    assert (a["OLD"]["wins"], a["OLD"]["losses"]) == (4, 7)
    assert (a["SHIPS"]["wins"], a["SHIPS"]["losses"]) == (5, 6)
    assert (a["SHIPS+CUT"]["wins"], a["SHIPS+CUT"]["losses"]) == (2, 9)
    # the cut is off in what ships and on only in the variant row
    assert rp.LADDERS["SHIPS"][0].loser_cut_enabled is False
    assert rp.LADDERS["SHIPS+CUT"][0].loser_cut_enabled is True
    assert rp.LADDERS["SHIPS"][0].trend_mode == "act" and rp.LADDERS["SHIPS"][0].stop_fraction == 0.25
    # the chart-reading exit changed no decision on these lots, on or off the shipped ladder
    for x, y in (("OLD+TREND", "OLD"), ("SHIPS", "GB-LIVE+STOP25")):
        assert [(o.reason, o.net_s1) for o in rp.table(full, [x])[x]] == [
            (o.reason, o.net_s1) for o in rp.table(full, [y])[y]], (x, y)
    # what the shipped ladder changes against the old one, lot by lot, is small and signed both ways
    res = rp.table(full, ["OLD", "SHIPS"])
    deltas = sorted(r[5] for r in rp.delta_vs_old(full, res["OLD"], res["SHIPS"]))
    assert deltas == [-4.0, 0.0, 4.0, 8.0], deltas
