"""The forecast says how far, never which way.

Every test here exists because the tempting version of this feature -- a
direction call with a confidence next to it -- was measured and is worse than a
coin: 0.5019 against a 0.5051 base rate, Brier 0.250134 against 0.250000 for a
flat 0.5, reliability slope 0.208. The module must not drift back toward it, so
``test_the_module_never_predicts_direction`` reads the source.
"""
from __future__ import annotations

import pathlib

import pytest

from tbot.compute.forecast import (
    COVERAGE,
    HORIZONS,
    band_for,
    explain_miss,
    forecast_from_bars,
    trailing_volatility,
)


def test_a_band_breathes_with_the_regime_not_a_fixed_percentage():
    """A fixed +/-0.8% is right at one volatility and wrong at every other."""
    quiet = band_for(spot=100.0, volatility=0.0005, horizon_min=5.0)
    wild = band_for(spot=100.0, volatility=0.0020, horizon_min=5.0)
    assert wild.fraction == pytest.approx(4 * quiet.fraction)
    assert wild.high > quiet.high


def test_the_band_widens_with_the_horizon_but_slower_than_time():
    """Sub-linear, as diffusion is. Doubling the clock does not double the range."""
    b5 = band_for(spot=100.0, volatility=0.001, horizon_min=5.0)
    b30 = band_for(spot=100.0, volatility=0.001, horizon_min=30.0)
    assert b30.fraction > b5.fraction
    assert b30.fraction < b5.fraction * 6


def test_a_90_band_is_wider_than_an_80_band():
    b80 = band_for(spot=100.0, volatility=0.001, nominal=0.80)
    b90 = band_for(spot=100.0, volatility=0.001, nominal=0.90)
    assert b90.fraction > b80.fraction


def test_every_fitted_horizon_reports_what_it_actually_delivered():
    """The nominal figure is a claim; the realised figure is a measurement.

    The first fit of this model claimed 80% and delivered 67.8% -- too narrow,
    which is the direction that surprises a reader more often than promised.
    """
    for h in HORIZONS:
        b80 = band_for(spot=100.0, volatility=0.001, horizon_min=h, nominal=0.80)
        assert b80.realised is not None
        assert 0.75 <= b80.realised <= 0.85, (
            f"the {h}min 80% band delivered {b80.realised:.1%}; a band that "
            f"claims 80% and delivers far from it is worse than no band")
        b90 = band_for(spot=100.0, volatility=0.001, horizon_min=h, nominal=0.90)
        assert 0.86 <= b90.realised <= 0.94


def test_an_interpolated_horizon_claims_no_coverage_it_never_measured():
    """Borrowing a neighbour's verification would be inventing a measurement."""
    b = band_for(spot=100.0, volatility=0.001, horizon_min=22.0)
    assert b is not None and b.realised is None
    assert 22.0 not in COVERAGE


# ------------------------------------------------------- unknown is not zero
def test_too_little_history_gives_no_volatility_rather_than_a_default():
    assert trailing_volatility([100.0] * 5) is None
    assert trailing_volatility([]) is None


def test_a_flat_series_has_no_measurable_volatility():
    """Zero movement is not a volatility of zero -- it is an unusable window."""
    assert trailing_volatility([100.0] * 50) is None


def test_no_band_without_a_measurable_volatility():
    assert band_for(spot=100.0, volatility=0.0) is None
    assert band_for(spot=0.0, volatility=0.001) is None
    assert band_for(spot=100.0, volatility=0.001, horizon_min=0) is None
    assert forecast_from_bars([]) is None


# --------------------------------------------------------- the miss report
def test_a_small_move_is_reported_as_unknowable_not_as_an_error():
    """Half of all wrong calls are moves too small to call OR to trade.

    Measured: 50.2% of 96,551 wrong-sign calls were below the median move.
    Reporting those as model failures would be reporting noise as a defect.
    """
    b = band_for(spot=100.0, volatility=0.001, horizon_min=5.0)
    r = explain_miss(b, 100.02, median_move=0.0013)
    assert r.category == "unknowable"
    assert "too small" in r.detail


def test_breaking_the_band_is_reported_as_the_tail_it_is():
    """An 80% band is built to break 20% of the time; that is not a failure."""
    b = band_for(spot=100.0, volatility=0.001, horizon_min=5.0)
    r = explain_miss(b, 100.0 * (1 + b.fraction * 2), median_move=0.0001)
    assert r.category == "expected_tail"
    assert r.outside_band is True


def test_a_move_inside_the_band_is_the_range_holding():
    b = band_for(spot=100.0, volatility=0.001, horizon_min=5.0)
    r = explain_miss(b, 100.0 * (1 + b.fraction / 2), median_move=0.0001)
    assert r.category == "genuine"
    assert r.outside_band is False


# ------------------------------------------------------------ the guardrail
def test_the_module_never_predicts_direction():
    """The tempting version of this feature is measurably worse than a coin.

    0.5019 accuracy against a 0.5051 base rate, Brier 0.250134 against 0.250000
    for a flat 0.5, reliability slope 0.208 -- five times overconfident, and at
    a predicted 0.4415 the realised frequency was 0.5200. Read out of the source
    so the module cannot quietly grow a direction call with a confidence beside
    it, which is the one shape this research forbids.
    """
    src = pathlib.Path(
        __import__("tbot.compute.forecast", fromlist=["x"]).__file__).read_text()
    code = "\n".join(line for line in src.splitlines()
                     if not line.strip().startswith("#"))
    body = code.split('"""', 2)[-1]          # past the module docstring
    for banned in ("p_up", "prob_up", "direction=", "predict_direction",
                   "def direction"):
        assert banned not in body, (
            f"forecast.py has grown {banned!r}; direction was measured at worse "
            f"than a coin and this module exists to report magnitude only")


def test_the_band_is_symmetric_because_direction_is_unknown():
    """Any asymmetry would be a direction call wearing a range's clothes."""
    b = band_for(spot=200.0, volatility=0.001, horizon_min=15.0)
    assert (b.high - b.spot) == pytest.approx(b.spot - b.low)
