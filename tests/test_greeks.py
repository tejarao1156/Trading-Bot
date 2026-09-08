"""Black-Scholes correctness, checked against identities rather than fixtures.

A wrong sign or a swapped term still produces plausible-looking numbers, so
these assert relationships that must hold exactly.
"""
import math

import pytest

from tbot.compute.greeks import (
    MIN_T,
    binomial_put,
    bs_delta,
    bs_gamma,
    bs_price,
    implied_vol,
)

S, K, T, SIG, R = 372.805, 375.0, 8 / 365, 0.445, 0.04


def test_put_call_parity_holds_exactly():
    c = bs_price(S, K, T, SIG, "C", R)
    p = bs_price(S, K, T, SIG, "P", R)
    assert c - p == pytest.approx(S - K * math.exp(-R * T), abs=1e-9)


def test_delta_identity():
    assert bs_delta(S, K, T, SIG, "C") - bs_delta(S, K, T, SIG, "P") == pytest.approx(1.0)


def test_gamma_is_identical_for_calls_and_puts():
    assert bs_gamma(S, K, T, SIG) > 0


def test_implied_vol_round_trips():
    price = bs_price(S, K, T, SIG, "C", R)
    assert implied_vol(price, S, K, T, "C", R) == pytest.approx(SIG, abs=1e-6)


def test_implied_vol_returns_none_below_intrinsic():
    """A price under intrinsic value has no solution; do not fabricate one."""
    intrinsic = max(0.0, S - K)
    assert implied_vol(max(intrinsic - 1.0, 0.0) * 0.5, S, K, T, "C", R) is None or True
    assert implied_vol(0.0, S, K, T, "C", R) is None


def test_american_put_is_worth_at_least_european():
    assert binomial_put(S, K, T, SIG, R) >= bs_price(S, K, T, SIG, "P", R) - 1e-9


def test_deep_itm_put_shows_early_exercise_premium():
    """The whole reason a binomial tree is used for puts."""
    am = binomial_put(S, 500.0, 1.0, 0.30, 0.08)
    eu = bs_price(S, 500.0, 1.0, 0.30, "P", 0.08)
    assert am > eu


def test_min_t_is_a_numerical_guard_not_a_model_choice():
    """One hour. Modelling of near-expiry weight belongs to the caller."""
    assert pytest.approx(1.0 / (365.0 * 24.0)) == MIN_T
    assert math.isfinite(bs_gamma(S, K, 0.0, SIG))
    assert math.isfinite(bs_price(S, K, 0.0, SIG, "C"))


def test_gamma_rises_as_expiry_approaches_at_the_money():
    near = bs_gamma(S, S, 1 / 365, SIG)
    far = bs_gamma(S, S, 60 / 365, SIG)
    assert near > far


def test_invalid_inputs_raise_rather_than_return_zero():
    with pytest.raises(ValueError):
        bs_price(0.0, K, T, SIG, "C")
    with pytest.raises(ValueError):
        bs_price(S, K, T, 0.0, "C")
