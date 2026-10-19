"""FRIDAY-MODE item 1: a take-profit that scales with the price paid, and ONE function for it.

The operator, 19 Oct 2026, on paper money: "Take-profit scales with price (Recommended)" -- the
option text he chose: "Paper only. Take-profit = the larger of $12 and 4% of the price paid (a
$1,500 contract sells at +$60). Cheap contracts keep $12. The gate scales the same way, so 74% of
$500-$1,500 contracts pass. New dial, built and checked tonight. Prod unchanged."

Why a single function. The cost gate (R6) refuses a contract whose friction is more than a
quarter of the target the position will be sold at. Part A of the brief measured that, at a flat
$12 tier, the gate refuses EVERY contract above $500 (0 of 350,573 recorded Webull rows): the
tick is a nickel above $3, so the narrowest spread is $5 against a ceiling of $3.00. If the gate
scaled and the exit did not, R6 would admit a contract on a $60 target the ladder sold at $12; if
the exit scaled and the gate did not, the dial would change nothing. ``quick_profit_target`` is the
one function; the ladder and R6 both call it; these tests prove they read the same number.

Every test is named after the mistake it prevents.
"""
from __future__ import annotations

import datetime as dt
import math
import tempfile
from pathlib import Path

import pytest

from tbot import app as app_mod
from tbot.compute.repricer import round_to_tick, tick_size
from tbot.config import DEFAULTS, PROD_PINNED, load_config
from tbot.market_calendar import ET
from tbot.risk.cost_gate import cost_gate, friction_ceiling, passes_cost_gate
from tbot.risk.exits import (
    ExitReason,
    ExitRules,
    profit_target_rules,
    quick_profit_target,
    should_exit,
)
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import BOUNDS, validate_overlay

NOW = dt.datetime(2026, 10, 20, 11, 0, tzinfo=ET)
EXPIRY = dt.date(2026, 12, 18)
PROD = {"TBOT_PROFILE": "prod"}
PAPER_RULES = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0,
                        quick_profit_fraction=0.04)


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    import os
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def _decide(paid: float, bid: float, rules: ExitRules = PAPER_RULES):
    return should_exit(
        now=NOW, entry_price=paid, mark=bid, sellable=bid, printed_bid=bid,
        opened_at=NOW - dt.timedelta(minutes=20), expiry=EXPIRY, theta=-0.01, rules=rules,
        quote_age_s=5.0)


# ------------------------------------------------------------------ the one function
def test_the_take_profit_ignored_the_price_it_was_paid():
    """The reproduction: every lot sold at $12, a $1,500 contract included (0.8% of its premium)."""
    assert quick_profit_target(12.0, 0.04, 15.00) == 60.0
    assert quick_profit_target(12.0, 0.04, 5.00) == 20.0
    assert quick_profit_target(12.0, 0.04, 3.00) == 12.0          # the crossover: $12 = 4% of $3
    assert quick_profit_target(12.0, 0.04, 3.05) == pytest.approx(12.2)
    # Cheap contracts keep the floor: the fraction only ever RAISES the target.
    for cheap in (0.15, 0.50, 1.00, 2.00, 2.99):
        assert quick_profit_target(12.0, 0.04, cheap) == 12.0
    # Zero is the pre-Friday tier, at every price (what prod runs).
    for price in (0.50, 3.0, 15.0, 30.0):
        assert quick_profit_target(12.0, 0.0, price) == 12.0


@pytest.mark.parametrize("junk", [None, float("nan"), float("inf"), -1.0, 0.0, True, "3"])
def test_a_price_nobody_could_read_raised_the_take_profit(junk):
    """Unknown is not zero, and here the conservative answer is the flat floor: a missing or
    unreadable price never produces the scaled target, in either direction."""
    assert quick_profit_target(12.0, 0.04, junk) == 12.0


@pytest.mark.parametrize("junk", [None, float("nan"), float("-inf"), -0.04, 0.0, True, "0.04"])
def test_a_fraction_nobody_could_read_lowered_the_take_profit_below_its_floor(junk):
    """And an unreadable fraction is no fraction: the floor, never a number below it."""
    assert quick_profit_target(12.0, junk, 15.0) == 12.0


def test_a_product_of_floats_was_sixty_point_zero_zero_zero_one():
    """0.04 x 15.00 x 100 is not exactly 60 in binary, and a raw ``>=`` on it refuses a bid that
    is exactly $60 above the price paid. The target is rounded to a hundredth of a cent."""
    # 13.75, 27.50 and 28.75 are the prices on the cent grid where 0.04 x paid x 100 is 55.00000000000001,
    # 110.00000000000001 and 115.00000000000001: a bid exactly $55.00 up missed a $55.00 target
    for paid in (15.00, 12.50, 7.50, 9.99, 14.95, 8.35, 4.45, 13.75, 27.50, 28.75):
        target = quick_profit_target(12.0, 0.04, paid)
        assert target == round(target, 4)
        # the first bid on the tick grid (a nickel above $3) that is at or above the target
        at = round_to_tick(round(paid + target / 100.0, 6), "up")
        assert _decide(paid, at).reason is ExitReason.QUICK_PROFIT, (paid, target, at)
        below = round(at - tick_size(at), 2)
        assert _decide(paid, below).reason is ExitReason.HOLD, (paid, target, below)


# --------------------------------------------------------------------- the exit ladder
def test_a_fifteen_hundred_dollar_contract_sold_at_twelve_dollars():
    """The ladder, at the dial: paid 15.00, a bid of 15.12 is $12 up and HOLDS; 15.60 is $60 up
    and sells, with the number it fired on in the sentence. The same lot at the old tier (the
    fraction at zero, which is what prod and a bare ``ExitRules()`` run) sold at the $12."""
    assert _decide(15.00, 15.15).reason is ExitReason.HOLD        # $15 up: the old tier sold here
    assert _decide(15.00, 15.55).reason is ExitReason.HOLD        # $55 up
    sold = _decide(15.00, 15.60)
    assert sold.reason is ExitReason.QUICK_PROFIT, sold
    assert "$60.00 quick profit" in sold.detail, sold.detail

    # a bid on the nickel grid: 15.10 is $10 up (holds), 15.15 is $15 up (the old tier sells)
    old = ExitRules(quick_profit_enabled=True, quick_profit_dollars=12.0)
    assert old.quick_profit_fraction == 0.0
    assert _decide(15.00, 15.10, old).reason is ExitReason.HOLD
    assert _decide(15.00, 15.15, old).reason is ExitReason.QUICK_PROFIT


def test_a_cheap_contract_lost_its_twelve_dollar_take_profit_to_the_fraction():
    """The counter-case: a $200 contract (paid 2.00) still sells at +$12 with the dial on."""
    assert _decide(2.00, 2.12).reason is ExitReason.QUICK_PROFIT
    assert _decide(2.00, 2.11).reason is ExitReason.HOLD
    assert _decide(0.95, 1.07).reason is ExitReason.QUICK_PROFIT


def test_the_bid_not_the_mark_still_sets_the_scaled_take_profit():
    """The fresh-printed-bid rule stays: a mark $60 up on a bid $40 up is a hold."""
    # a mark $65 up on a bid $40 up holds, whether or not a printed bid was supplied (with none, the
    # BID is `sellable` itself: the rung must read the bid and never the mark)
    for printed in (15.40, None):
        held = should_exit(
            now=NOW, entry_price=15.00, mark=15.65, sellable=15.40, printed_bid=printed,
            opened_at=NOW - dt.timedelta(minutes=20), expiry=EXPIRY, theta=-0.01,
            rules=PAPER_RULES, quote_age_s=5.0)
        assert held.reason is ExitReason.HOLD, (printed, held)
    stale = should_exit(
        now=NOW, entry_price=15.00, mark=15.70, sellable=15.70, printed_bid=15.70,
        opened_at=NOW - dt.timedelta(minutes=20), expiry=EXPIRY, theta=-0.01,
        rules=PAPER_RULES, quote_age_s=None)
    assert stale.reason is not ExitReason.QUICK_PROFIT, "sold off a quote of unknown age"


def test_the_macd_rsi_lot_sold_at_its_flat_target_whatever_the_price_paid():
    """MACD/RSI lots: their target is ``max(macd_rsi_take_profit_dollars, fraction x price paid x
    100)``. The flat $30 replaces the global tier's floor; the fraction still scales above it."""
    rules = profit_target_rules(PAPER_RULES, 30.0, 1.0)
    assert rules.quick_profit_dollars == 30.0 and rules.quick_profit_fraction == 0.04
    # a $400 contract: 4% is $16, the $30 stands
    assert _decide(4.00, 4.29, rules).reason is ExitReason.HOLD
    assert _decide(4.00, 4.30, rules).reason is ExitReason.QUICK_PROFIT
    # a $1,500 contract: 4% is $60, above the $30
    assert _decide(15.00, 15.30, rules).reason is ExitReason.HOLD
    assert _decide(15.00, 15.60, rules).reason is ExitReason.QUICK_PROFIT


def test_r6_was_looser_than_the_exit_for_a_macd_rsi_lot():
    """R6 judges the MACD/RSI candidate on the global tier (``max($12, 4%)``), the exit sells it at
    ``max($30, 4%)``: R6 is never LOOSER than the exit, and at $750 and above they are one number."""
    config = load_config({})
    rules = profit_target_rules(PAPER_RULES, 30.0, 1.0)
    for price in (0.50, 2.00, 4.00, 6.00, 7.50, 9.00, 15.00):
        exit_target = quick_profit_target(rules.quick_profit_dollars, rules.quick_profit_fraction,
                                          price)
        gate_target = cost_gate(0.01, price, config).target
        assert gate_target <= exit_target + 1e-9, (price, gate_target, exit_target)
        if price >= 7.50:
            assert gate_target == pytest.approx(exit_target), price


# --------------------------------------------------- the gate and the exit read one number
def _built_exit_rules(env: dict | None = None):
    """The ExitRules the application really builds (``app.build``'s one construction)."""
    data = Path(tempfile.mkdtemp())
    built = app_mod.build({"TBOT_DATA_DIR": str(data), "TBOT_DRY_RUN": "true", **(env or {})})
    try:
        return dict(built.config), built.engine.exit_rules
    finally:
        built.close()


def _exit_threshold_on_the_grid(rules: ExitRules, paid: float) -> float:
    """The smallest gain (dollars a contract) at which the ladder sells a lot paid at ``paid``,
    found by walking the tick grid with ``should_exit`` itself."""
    bid = round_to_tick(paid, "up")
    for _ in range(4000):
        bid = round(bid + tick_size(bid), 2)
        if _decide(paid, bid, rules).reason is ExitReason.QUICK_PROFIT:
            return round((bid - paid) * 100.0, 4)
    raise AssertionError(f"the ladder never sold a lot paid {paid}")


def test_the_cost_gate_and_the_exit_read_two_different_take_profits():
    """R6 must compare the SAME number the exit sells at.

    Both are asked about the application the way it is really built: the exit through the
    ``ExitRules`` ``app.build`` hands the engine, the gate through the configuration it hands R6.
    For each price the gate's target (friction too small to bind, so the quick-profit tier is the
    smallest term) must sit within one tick of the lowest gain the ladder sells at.
    """
    config, rules = _built_exit_rules()
    assert config["quick_profit_fraction"] == 0.04
    assert rules.quick_profit_fraction == 0.04, "app.build did not hand the engine the dial"
    for price in (0.50, 1.50, 2.99, 3.00, 3.50, 5.00, 7.50, 10.00, 12.30, 15.00):
        gate = cost_gate(0.01, price, config)
        walked = _exit_threshold_on_the_grid(rules, price)
        grid = tick_size(price + gate.target / 100.0) * 100.0
        assert gate.target - grid < walked <= gate.target + grid, (price, gate.target, walked)
        assert gate.target == quick_profit_target(
            rules.quick_profit_dollars, rules.quick_profit_fraction, price), price


def test_the_prod_profile_exit_and_gate_read_the_flat_twelve():
    """Prod: the dial is pinned to zero at every door, and the tier is off there anyway."""
    config, rules = _built_exit_rules(PROD)
    assert config["profile"] == "prod"
    assert config["quick_profit_fraction"] == 0.0 and rules.quick_profit_fraction == 0.0
    assert rules.quick_profit_enabled is False


# --------------------------------------------------------------------------- the gate
def _friction_gate(friction: float, price: float, **over):
    config = load_config({}) | over
    return cost_gate(friction, price, config)


def test_the_cost_gate_refused_every_contract_the_new_cap_was_meant_to_admit():
    """The finding of part A: at a flat $12 tier the friction ceiling is $3.00, a contract above
    $300 has a $0.05 tick and a $5 minimum spread, so R6 refused every one (0 of 350,573 recorded
    $500-$1,500 rows). The cap at $1,500 was cosmetic.

    With the take-profit at 4% of the premium the ceiling for a $15.00 contract is $60 / 4 = $15:
    a $15 spread passes (the median of the recorded rows), a $15.05 one does not. A $200 contract
    keeps the flat $12 and its $3.00 ceiling."""
    legacy = {"quick_profit_fraction": 0.0}
    for price in (5.00, 8.00, 12.00, 15.00):
        flat = _friction_gate(5.00, price, **legacy)
        assert not flat.ok, f"the flat gate admitted a $5 spread on a ${price * 100:.0f} contract"

    assert _friction_gate(15.00, 15.00).ok
    assert not _friction_gate(15.05, 15.00).ok
    assert _friction_gate(5.00, 5.00).ok            # $500 contract, the tightest $5 spread
    assert _friction_gate(10.00, 10.00).ok          # $1,000 contract
    assert not _friction_gate(10.05, 10.00).ok

    # a cheap contract keeps the flat tier: $3.00 passes, $3.01 does not
    assert _friction_gate(3.00, 2.00).ok
    assert not _friction_gate(3.01, 2.00).ok
    # and at the crossover ($300) the two agree
    assert _friction_gate(3.00, 3.00).ok and not _friction_gate(3.01, 3.00).ok


def test_the_gate_named_the_scaled_tier_when_it_refused():
    """The refusal sentence carries the term it judged on, so the operator can tell a scaled
    tier from the flat one."""
    gate = _friction_gate(20.00, 15.00)
    assert not gate.ok and gate.target == 60.0
    assert "quick-profit tier of $60" in gate.whose and "4%" in gate.whose, gate.whose
    flat = _friction_gate(4.00, 2.00)
    assert flat.whose == "the quick-profit tier of $12"


def test_a_gate_without_the_dial_assumed_the_papers_optimistic_default():
    """A hand-built configuration that lacks ``quick_profit_fraction`` is judged at the flat tier
    (the stated conservative answer), never at the shipped 0.04 silently."""
    bare = {"target_friction_multiple": 4.0, "quick_profit_enabled": True,
            "quick_profit_dollars": 12.0}
    assert cost_gate(15.00, 15.00, bare).target == 12.0
    assert not passes_cost_gate(15.0, 15.00, bare)
    with_dial = bare | {"quick_profit_fraction": 0.04}
    assert cost_gate(15.00, 15.00, with_dial).target == 60.0
    assert passes_cost_gate(15.0, 15.00, with_dial)


def test_the_tier_off_left_a_scaled_term_in_the_gate():
    """Tier off means off: the dial scales a tier that does not exist."""
    off = load_config({}) | {"quick_profit_enabled": False}
    gate = cost_gate(15.00, 15.00, off)
    assert gate.target == pytest.approx(0.5 * 15.00 * 100.0)       # only the ladder's +50%
    assert "quick-profit" not in gate.whose


def test_the_pre_ranking_callers_judged_a_different_gate_from_r6():
    """``passes_cost_gate`` (the drive, the desk, the funnel, the page) and ``cost_gate`` (R6) are
    asked the same question at the same limit and must give the same answer, at the dial."""
    config = load_config({})
    for ask, friction in ((15.00, 15.00), (15.00, 15.05), (10.00, 10.00), (5.00, 5.05),
                          (2.00, 3.00), (2.00, 3.01), (3.00, 3.00)):
        assert passes_cost_gate(friction, ask, config, limit_price=ask) == cost_gate(
            friction, ask, config).ok, (ask, friction)


def test_the_ceiling_the_boot_logged_was_the_flat_three_dollars():
    """The reading for the boot and the page: the flat ceiling is unchanged ($3.00), and the
    dial adds the ceiling a $1,500 contract is held to."""
    ceiling = friction_ceiling(load_config({}))
    assert ceiling.dollars == pytest.approx(3.0)
    assert ceiling.fraction == 0.04
    assert ceiling.ceiling_at(15.00) == pytest.approx(15.0)
    assert ceiling.ceiling_at(2.00) == pytest.approx(3.0)
    assert ceiling.fraction_crossover_premium == pytest.approx(3.0)
    assert "4%" in ceiling.describe() and "$15.00" in ceiling.describe()
    prod = friction_ceiling(load_config(PROD))
    assert prod.fraction == 0.0 and prod.dollars is None       # the tier is off on prod
    flat = friction_ceiling(load_config({}) | {"quick_profit_fraction": 0.0})
    assert flat.fraction_crossover_premium is None
    assert "4%" not in flat.describe()


# ------------------------------------------------------------------- the key and its doors
def test_the_dial_was_unbounded_so_a_row_could_make_every_contract_pass():
    """A fraction of 0.50 is a +50% target on every contract; 0.0 to 0.10 is the range."""
    assert BOUNDS["quick_profit_fraction"] == (0.0, 0.10)
    accepted, complaints = validate_overlay({"quick_profit_fraction": 0.5}, DEFAULTS)
    assert accepted == {} and complaints
    accepted, complaints = validate_overlay({"quick_profit_fraction": 0.10}, DEFAULTS)
    assert accepted == {"quick_profit_fraction": 0.10} and not complaints
    # 0 is the documented way back and is a legal row
    accepted, complaints = validate_overlay({"quick_profit_fraction": 0}, DEFAULTS)
    assert accepted == {"quick_profit_fraction": 0} and not complaints
    # the environment is bounded exactly as a row is
    assert load_config({"TBOT_QUICK_PROFIT_FRACTION": "0.5"})["quick_profit_fraction"] == 0.04
    assert load_config({"TBOT_QUICK_PROFIT_FRACTION": "0.02"})["quick_profit_fraction"] == 0.02
    assert load_config({"TBOT_QUICK_PROFIT_FRACTION": "0"})["quick_profit_fraction"] == 0.0
    assert load_config({"TBOT_QUICK_PROFIT_FRACTION": "-0.04"})["quick_profit_fraction"] == 0.04
    assert math.isclose(load_config({"TBOT_QUICK_PROFIT_FRACTION": "nan"})
                        ["quick_profit_fraction"], 0.04)


def test_a_prod_profile_ran_the_papers_take_profit_fraction():
    """Prod keeps the flat $12 (and the tier is off there) through every door: the environment, a
    settings row, a credential and the default."""
    assert load_config({})["quick_profit_fraction"] == 0.04
    assert PROD_PINNED["quick_profit_fraction"] == 0.0
    assert load_config(PROD)["quick_profit_fraction"] == 0.0
    assert load_config({**PROD, "TBOT_QUICK_PROFIT_FRACTION": "0.08"}
                       )["quick_profit_fraction"] == 0.0
    merged = apply_overlay(load_config(PROD), {"quick_profit_fraction": 0.08}, env=dict(PROD))
    assert merged["quick_profit_fraction"] == 0.0
    venue = load_config({"TBOT_PROFILE": "paper", "HOOD_USERNAME": "set"})
    assert venue["profile"] == "prod" and venue["quick_profit_fraction"] == 0.0
    # paper obeys a row and a line
    assert apply_overlay(load_config({}), {"quick_profit_fraction": 0.06}, env={}
                         )["quick_profit_fraction"] == 0.06


# ------------------------------------------------------------------------------ the page
def test_the_positions_panel_promised_a_flat_twelve_for_a_lot_the_ladder_sells_at_sixty(snapshot):
    """The reader of the take-profit is the positions panel. It served the flat $12 price as 'the
    exit rule that fires first' for a $1,500 lot the ladder will not sell until +$60: a price on the
    page the operator waits for and the engine never sells at. It now calls the one function."""
    from fastapi.testclient import TestClient

    from tbot.broker.base import Fill
    from tbot.risk.portfolio import Portfolio
    from tbot.web.api import DashboardState, create_app

    held = "TSLA260925C00380000"
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": False,
                "daily_friction_budget_fraction": 0.025, "target_friction_multiple": 4.0},
        portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot, exit_rules=PAPER_RULES)
    st.portfolio.apply_fill(Fill(occ_symbol=held, quantity=1, price=15.00, fees=0.04,
                                 filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.04),
                            fill_key="held")
    st.marks = {held: 15.00}
    row = TestClient(create_app(st)).get("/api/positions").json()[0]
    assert row["quick_profit_price"] == pytest.approx(15.60)
    assert row["quick_profit_dollars"] == pytest.approx(60.0)
    assert "$60.00" in row["quick_profit_basis"]
    # and the cheap lot keeps the $12 price
    st2 = DashboardState(
        config=dict(st.config), portfolio=Portfolio(starting_cash=5000.0), snapshot=snapshot,
        exit_rules=PAPER_RULES)
    st2.portfolio.apply_fill(Fill(occ_symbol=held, quantity=1, price=1.20, fees=0.04,
                                  filled_at=NOW - dt.timedelta(minutes=30), spread_at_fill=0.04),
                             fill_key="held")
    st2.marks = {held: 1.20}
    row2 = TestClient(create_app(st2)).get("/api/positions").json()[0]
    assert row2["quick_profit_price"] == pytest.approx(1.32)
    assert row2["quick_profit_dollars"] == pytest.approx(12.0)
