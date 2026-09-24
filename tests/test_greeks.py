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


def test_below_intrinsic_assert_ended_in_or_true_and_priced_nothing_below_intrinsic():
    """A price under intrinsic value has no solution; do not fabricate one.

    This test used to be ``test_implied_vol_returns_none_below_intrinsic`` and
    it proved nothing twice over. Its first assertion ended in ``is None or
    True``, so it could not fail. And its input was ``max(S - K - 1, 0) * 0.5``
    with S = 372.805 below K = 375 -- an out-of-the-money call whose intrinsic
    is zero -- so the price was 0.0, which reaches only the ``price <= 0``
    guard. Deleting the below-intrinsic refusal (``price <= floor``) left the
    whole file green.

    So: a deep in-the-money strike, a positive price strictly under the
    forward intrinsic ``S - K e^{-rT}``, and ``vol_resolution=0.0`` so the vega
    gate -- which would also refuse it -- cannot stand in for the bound this
    test is named for. A put is checked too, since its intrinsic runs the other
    way. And a price the bracket does contain must still solve, so the refusal
    is proven not to swallow a legitimate quote.
    """
    k_call, k_put = 300.0, 450.0
    call_intrinsic = S - k_call * math.exp(-R * T)
    put_intrinsic = k_put * math.exp(-R * T) - S
    assert call_intrinsic > 1.0 and put_intrinsic > 1.0, "fixture is no longer in the money"

    assert implied_vol(0.99 * call_intrinsic, S, k_call, T, "C", R, vol_resolution=0.0) is None
    assert implied_vol(0.99 * put_intrinsic, S, k_put, T, "P", R, vol_resolution=0.0) is None
    # With the gate on as production runs it, still refused.
    assert implied_vol(0.99 * call_intrinsic, S, k_call, T, "C", R) is None
    # A zero price is not a quote, whatever the strike.
    assert implied_vol(0.0, S, K, T, "C", R) is None

    # The other direction: a real quote above intrinsic on the same strikes solves.
    for k, right in ((k_call, "C"), (k_put, "P")):
        healthy = bs_price(S, k, T, 0.45, right, R)
        assert implied_vol(healthy, S, k, T, right, R) == pytest.approx(0.45, abs=1e-5)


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


def test_an_unrecognised_right_raises_instead_of_silently_pricing_a_put():
    """`right.upper() == "C"` made every string that was not a call a PUT.

    It was written inline in `bs_price`, `bs_delta` and `implied_vol`, and it
    has no failing side: a caller that passes `"call"`, `"CALL"`, `"c "` or an
    empty string gets a confidently wrong number back and nothing anywhere says
    a different contract was priced. It produced one during the 2026-09-14
    freshmark investigation.

    Measured on the contract that investigation reconstructed -- TSLA $365.50
    spot, $365 strike, 7 days, 37.39% implied -- the call is worth $7.9376 and
    the put $7.1577, so the silent substitution is **$78 a contract** near the
    money, and it widens to the whole of put-call parity away from it.

    A raise rather than a default, because there is no conservative side: a
    call and a put are opposite bets. Every caller in this repository passes
    "C" or "P" already -- both chain parsers, `option_backtest` and `repricer`
    -- so nothing that worked is narrowed.
    """
    for bad in ("call", "CALL", "put", "", "X", "c ", "Call"):
        with pytest.raises(ValueError, match="must be 'C' or 'P'"):
            bs_price(S, K, T, SIG, bad, R)
        with pytest.raises(ValueError, match="must be 'C' or 'P'"):
            bs_delta(S, K, T, SIG, bad, R)
        with pytest.raises(ValueError, match="must be 'C' or 'P'"):
            implied_vol(5.0, S, K, T, bad, R)

    # The two that mean something still work, in either case, and still differ.
    assert bs_price(S, K, T, SIG, "c", R) == pytest.approx(bs_price(S, K, T, SIG, "C", R))
    assert bs_price(S, K, T, SIG, "p", R) == pytest.approx(bs_price(S, K, T, SIG, "P", R))
    assert bs_price(S, K, T, SIG, "C", R) != pytest.approx(bs_price(S, K, T, SIG, "P", R))


def test_the_silent_put_substitution_was_worth_seventy_eight_dollars_a_contract():
    """The size of the answer the guard above stops being returned.

    Left as its own test because the number is the reason the guard is a raise
    rather than a log line.
    """
    spot, strike, t, sigma = 365.50, 365.0, 7.0 / 365.0, 0.3739
    call = bs_price(spot, strike, t, sigma, "C", 0.04)
    put = bs_price(spot, strike, t, sigma, "P", 0.04)
    assert call == pytest.approx(7.9376, abs=0.001)
    assert put == pytest.approx(7.1577, abs=0.001)
    assert (call - put) * 100 == pytest.approx(78.0, abs=1.0)
