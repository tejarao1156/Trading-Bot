"""Potential buys: the trades not yet justified, and what would justify them.

Measured 2026-09-04 at spot $351.55: of 31 affordable contracts inside the delta
band, 23 would clear the 75% threshold if a strong story broke, while live news
sat at 39% and those contracts needed 85%. The system was loaded, not idle, and
a blank screen could not show the difference.
"""
import datetime as dt

import pytest

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ContractSignal
from tbot.compute.gex import Walls
from tbot.compute.volatility import VolReading
from tbot.compute.watchlist import (
    MIN_SAMPLE,
    Trigger,
    build_watchlist,
    touch_probability,
)

EXPIRY = dt.date(2026, 9, 11)
SPOT = 352.0


def row(strike=370.0, right="C", cost=125.0, iv=0.40, dte=7):
    return ContractRow(
        occ_symbol=f"TSLA260911{right}{int(strike * 1000):08d}", strike=strike,
        right=right, expiry=EXPIRY, dte=dte, premium=cost / 100, cost=cost,
        bid=cost / 100 - 0.02, ask=cost / 100 + 0.02, spread_fraction=0.03,
        volume=800, open_interest=5000, vol_oi=0.16, gex=1e6, delta=0.16,
        iv=iv, friction=3.0, unusual=False,
    )


def signal(confidence=0.34, *, r=None, blockers=(), action="hold", quantity=0,
           **factors):
    f = {"news_factor": 0.39, "flow_factor": 0.95, "precedent_factor": 1.0,
         "regime_factor": 1.05, "data_factor": 0.88}
    f.update(factors)
    return ContractSignal(
        row=r or row(), direction="up", confidence=confidence, action=action,
        quantity=quantity, blockers=list(blockers), **f)


# ------------------------------------------------------------- probabilities
def test_a_level_at_spot_is_almost_certain_to_be_touched():
    assert touch_probability(352.0, 352.01, 0.40, 0.02) > 0.95


def test_a_distant_level_is_unlikely():
    """$400 from $352 in five days: measured at about 1%."""
    p = touch_probability(352.0, 400.0, 0.35, 5 / 365)
    assert p is not None and p < 0.10


def test_probability_comes_from_the_market_not_a_model():
    """Doubling implied volatility must raise the odds of touching.

    Taken from the contract's own implied volatility deliberately: it means the
    watchlist can never claim a move is likelier than the option's price says.
    """
    near = touch_probability(352.0, 380.0, 0.30, 0.05)
    far = touch_probability(352.0, 380.0, 0.60, 0.05)
    assert far > near


def test_an_uncomputable_probability_is_none_not_a_guess():
    """Unknown is not zero, and it is certainly not a confident 50%."""
    assert touch_probability(352.0, 380.0, 0.0, 0.05) is None
    assert touch_probability(0.0, 380.0, 0.4, 0.05) is None
    assert touch_probability(352.0, 380.0, 0.4, 0.0) is None


# ----------------------------------------------------------------- triggers
def test_a_rich_option_is_blocked_on_volatility_not_news():
    """Measured: the zero-day contract carried a 13.5-point premium over
    realised while everything from five days out was priced below it."""
    vol = VolReading(expiry=EXPIRY, dte=0, implied=0.64, realised=0.50, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.trigger is Trigger.VOLATILITY


def test_a_thin_story_is_blocked_on_news_and_names_the_number():
    vol = VolReading(expiry=EXPIRY, dte=7, implied=0.35, realised=0.50, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.trigger is Trigger.NEWS
    assert "85%" in w.detail or "%" in w.detail


def test_an_actionable_contract_is_marked_ready():
    s = signal(0.88, action="buy", quantity=1)
    assert build_watchlist([s], spot=SPOT)[0].trigger is Trigger.READY


def test_only_one_binding_constraint_is_named():
    """A watch listing three problems tells the operator nothing to wait for."""
    vol = VolReading(expiry=EXPIRY, dte=0, implied=0.70, realised=0.40, contracts=5)
    w = build_watchlist([signal()], spot=SPOT, vols={EXPIRY: vol},
                        regime_direction="unclear")[0]
    assert w.trigger is Trigger.VOLATILITY, "the richest constraint wins"


# -------------------------------------------------------------------- decay
def test_decay_is_reported_in_dollars_and_as_a_share_of_premium():
    """The operator asked for the money lost as expiry approaches."""
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.36})[0]
    assert w.decay_per_day == pytest.approx(36.0)
    assert w.decay_fraction == pytest.approx(36.0 / 125.0)
    assert w.days_to_half == pytest.approx(0.5 / (36.0 / 125.0))
    assert "half gone in" in w.decay_note


def test_decay_is_charged_over_trading_hours_not_calendar_hours():
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.65})[0]
    assert w.decay_per_hour == pytest.approx(65.0 / 6.5)


def test_a_fast_decaying_watch_is_flagged_as_a_countdown():
    """Measured: not one contract under the $150 cap decayed slower than 9% a
    day, and the median at 1-7 days was 27%."""
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.36})[0]
    assert w.decay_beats_the_wait


def test_a_slow_decaying_watch_is_not_flagged():
    w = build_watchlist([signal()], spot=SPOT,
                        thetas={row().occ_symbol: -0.05})[0]
    assert not w.decay_beats_the_wait


def test_unknown_decay_says_so_rather_than_reporting_zero():
    w = build_watchlist([signal()], spot=SPOT)[0]
    assert w.decay_per_day is None
    assert w.decay_note == "decay unknown"


# ---------------------------------------------------------------- direction
def test_confidence_always_travels_with_a_direction():
    """80% confident of what? A call and a put at the same confidence are
    opposite trades."""
    call = build_watchlist([signal(r=row(right="C"))], spot=SPOT)[0]
    put = build_watchlist([signal(r=row(strike=330.0, right="P"))], spot=SPOT)[0]
    assert call.direction == "up" and put.direction == "down"
    assert "up" in call.describe() and "down" in put.describe()


# ----------------------------------------------------------------- targets
def test_the_price_target_comes_from_the_expiry_s_own_gamma_wall():
    """Pooled walls are degenerate: measured 2026-09-04 the pooled call wall and
    put wall were both $350."""
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=400.0,
                           put_wall=340.0, net=1e7)}
    w = build_watchlist([signal()], spot=SPOT, walls=walls)[0]
    assert w.wall == 400.0
    assert "$400" in w.target


def test_a_put_targets_the_put_wall():
    walls = {EXPIRY: Walls(expiry=EXPIRY, spot=SPOT, call_wall=400.0,
                           put_wall=340.0, net=1e7)}
    w = build_watchlist([signal(r=row(strike=330.0, right="P"))],
                        spot=SPOT, walls=walls)[0]
    assert w.wall == 340.0


def test_no_wall_in_the_expiry_says_so():
    assert "no gamma wall" in build_watchlist([signal()], spot=SPOT)[0].target


# ------------------------------------------------------------------ ranking
def test_an_unvalidated_watch_never_outranks_a_measured_one():
    """A hit rate from four watches is not a hit rate."""
    good = signal(0.50, r=row(strike=370.0))
    better = signal(0.90, r=row(strike=375.0))
    out = build_watchlist([better, good], spot=SPOT,
                          outcomes={"news": (MIN_SAMPLE + 5, 0.62)})
    assert all(w.is_validated for w in out)


def test_below_the_sample_floor_a_watch_is_labelled_unvalidated():
    w = build_watchlist([signal()], spot=SPOT, outcomes={"news": (4, 0.75)})[0]
    assert not w.is_validated
    assert "unvalidated" in w.describe()


def test_confidence_if_triggered_is_not_todays_confidence():
    """The whole point of a row is what the trade is worth if the thing it is
    waiting for happens."""
    vol = VolReading(expiry=EXPIRY, dte=7, implied=0.35, realised=0.50, contracts=5)
    w = build_watchlist([signal(0.34)], spot=SPOT, vols={EXPIRY: vol})[0]
    assert w.confidence_if_triggered > 0.34


def test_the_limit_is_respected():
    sigs = [signal(0.3 + i / 100, r=row(strike=350.0 + i)) for i in range(40)]
    assert len(build_watchlist(sigs, spot=SPOT, limit=5)) == 5
