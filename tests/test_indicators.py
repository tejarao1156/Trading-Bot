"""Indicator correctness and the one-bar execution shift.

RSI is checked against an independently derived Wilder series computed in the
test itself, not against remembered figures. An earlier draft quoted published
values from memory and two of them were wrong; the code was not.
"""
import numpy as np
import pytest

from tbot.compute.indicators import (
    MACD_WARMUP,
    RSI_WARMUP,
    ema,
    macd,
    rsi,
    shift_for_execution,
)
from tbot.compute.regime import Extension, Momentum, Regime

WILDER = [
    44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08,
    45.89, 46.03, 45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64,
    46.21, 46.25, 45.71, 46.45, 45.78, 45.35, 44.03, 44.18, 44.22, 44.57,
    43.42, 42.66, 43.13,
]


def _reference_rsi(vals, period=14):
    """Wilder smoothing derived independently of the module under test."""
    n = len(vals)
    diffs = [0.0] + [vals[i] - vals[i - 1] for i in range(1, n)]
    gain = [max(d, 0.0) for d in diffs]
    loss = [max(-d, 0.0) for d in diffs]
    g = [None] * n
    ls = [None] * n
    g[period] = sum(gain[1 : period + 1]) / period
    ls[period] = sum(loss[1 : period + 1]) / period
    for i in range(period + 1, n):
        g[i] = (g[i - 1] * (period - 1) + gain[i]) / period
        ls[i] = (ls[i - 1] * (period - 1) + loss[i]) / period
    out = [None] * n
    for i in range(period, n):
        out[i] = 100.0 if ls[i] == 0 else 100.0 - 100.0 / (1.0 + g[i] / ls[i])
    return out


def test_rsi_matches_an_independent_wilder_implementation():
    mine = rsi(WILDER, 14, warmup=14)
    ref = _reference_rsi(WILDER, 14)
    for i in range(14, len(WILDER)):
        assert mine[i] == pytest.approx(ref[i], abs=1e-9)


def test_rsi_first_value_is_the_classic_figure():
    """Wilder's own first published value for this series."""
    assert rsi(WILDER, 14, warmup=14)[14] == pytest.approx(70.46, abs=0.01)


def test_rsi_warmup_suppresses_unconverged_values():
    """EC-56: a half-converged recursive average must not be published."""
    assert all(v is None for v in rsi(WILDER, 14, warmup=14)[:14])
    assert all(v is None for v in rsi(WILDER, 14))
    assert RSI_WARMUP == 180


def test_the_warmup_is_long_enough_to_have_converged_and_no_longer():
    """250 was conservative by argument; 180 is conservative by measurement.

    Feeding progressively fewer of the same 235 live five-minute bars and
    comparing the final value against the full series: 200 bars agree to five
    decimal places, 180 differ by 0.00001 of an RSI point, and even 120 differ
    by 0.0013 -- against thresholds set at 70 and 30.

    The length is not free. The permitted intraday source offers a five-day
    window at most: 390 bars on a normal week and 235 after a holiday Monday.
    At 250 the chart went unavailable for whole sessions, reported as "not
    enough bars to read the chart" and indistinguishable from an outage. On
    2026-09-08 RSI was 74.6, above its threshold, and the chart could not say so.
    """
    import random

    rng = random.Random(20260908)
    series = [350.0]
    for _ in range(600):
        series.append(max(1.0, series[-1] * (1 + rng.gauss(0, 0.002))))

    reference = rsi(series, 14, warmup=50)[-1]
    from_warmup = rsi(series[-(RSI_WARMUP + 20):], 14, warmup=RSI_WARMUP)[-1]
    assert from_warmup is not None
    assert abs(from_warmup - reference) < 0.05, (
        "the warm-up must be long enough that the value has converged"
    )

    # And short enough to be reachable from a holiday-shortened window.
    assert RSI_WARMUP < 235, "a five-day window after a holiday Monday"


def test_rsi_bounds():
    r = [v for v in rsi(WILDER * 20, 14, warmup=14) if v is not None]
    assert all(0.0 <= v <= 100.0 for v in r)


def test_rsi_is_100_when_there_are_no_losses():
    rising = [100.0 + i for i in range(60)]
    assert rsi(rising, 14, warmup=14)[-1] == pytest.approx(100.0)


def test_rsi_is_zero_when_there_are_no_gains():
    falling = [200.0 - i for i in range(60)]
    assert rsi(falling, 14, warmup=14)[-1] == pytest.approx(0.0)


def test_ema_seeds_with_a_simple_mean():
    vals = [1.0, 2.0, 3.0, 4.0, 5.0]
    e = ema(vals, 3)
    assert e[:2] == [None, None]
    assert e[2] == pytest.approx(2.0)          # mean of 1,2,3
    k = 2 / 4
    assert e[3] == pytest.approx(4.0 * k + 2.0 * (1 - k))


def test_ema_returns_all_none_when_too_short():
    assert ema([1.0, 2.0], 5) == [None, None]


def test_macd_histogram_is_macd_minus_signal():
    m = macd(WILDER * 20, warmup=0)
    for i, s in enumerate(m.signal):
        if s is not None:
            assert m.histogram[i] == pytest.approx(m.macd[i] - s)


def test_macd_warmup_is_enforced():
    m = macd(WILDER * 20)
    assert all(v is None for v in m.macd[:MACD_WARMUP])


def test_macd_rejects_inverted_periods():
    with pytest.raises(ValueError):
        macd(WILDER, fast=26, slow=12)


def test_macd_cross_detection():
    m = macd(list(np.concatenate([np.linspace(100, 80, 400), np.linspace(80, 120, 400)])), warmup=0)
    ups = [i for i in range(len(m.macd)) if m.crossed_up(i)]
    downs = [i for i in range(len(m.macd)) if m.crossed_down(i)]
    assert ups, "a sustained reversal should produce an upward cross"
    assert not (set(ups) & set(downs))


def test_execution_shift_moves_every_signal_one_bar_forward():
    """EC-41: filling on the signal bar manufactures returns that do not exist."""
    signals = [False, True, False, True]
    assert shift_for_execution(signals) == [False, False, True, False]


def test_execution_shift_preserves_length():
    signals = [True] * 10
    assert len(shift_for_execution(signals)) == 10
    assert shift_for_execution(signals)[0] is False


# ------------------------------------------------ the direction rule's evidence
def _regime(momentum, extension, rsi):
    return Regime(momentum=momentum, extension=extension, rsi=rsi,
                  macd_line=0.1, macd_signal=0.0, macd_histogram=0.1,
                  bars_used=390)


def test_the_down_leg_rested_on_the_sample_the_bar_study_discards():
    """The chart declared "down" on evidence its own method throws away.

    ``Regime.direction`` read falling momentum plus an oversold RSI as "down",
    and the docstring's justification for it was "buying oversold measured
    *inverse* ... at a 40% up-rate against a 50% base". That 40% is the
    ``RSI < 25, 5m, overlapping`` row -- n=140 with overlapping windows, which
    the study's stated method ("with overlapping windows removed") discards, and
    overlapping windows count one move many times.

    The row that survives that method says the opposite:

        RSI < 30, 5m, 12 bars ahead | n=50 independent | 56.0% up | 48.7% base

    So on the only oversold sample the study accepts, the stock went *up*
    slightly more often than its base rate. The chart was declaring a direction
    that its own measurement contradicts, and `conviction.chart_path` turns that
    into a put with strength up to 0.90 at RSI 10.

    The overbought leg is left alone: n=52 independent, 67.3% against a 48.7%
    base, the one rule that cleared its interval. Weak, capped and recorded --
    but measured, and measured in the direction it is used.
    """
    oversold = _regime(Momentum.FALLING, Extension.OVERSOLD, rsi=12.0)
    assert oversold.is_known, "the chart is still readable; it just has no view"
    assert oversold.direction == "unclear"

    overbought = _regime(Momentum.RISING, Extension.OVERBOUGHT, rsi=88.0)
    assert overbought.direction == "up", "the measured leg must survive"


def test_the_chart_still_penalises_a_down_view_it_will_not_originate():
    """Declining to *originate* "down" is not declining to judge one.

    `factor()` is handed a direction from somewhere else -- news, usually -- and
    an oversold chart under falling momentum is still the "already extended"
    case it is best at flagging. Removing the leg from `direction` must not
    quietly neuter the filter, which is the part with a role the measurement
    supports.
    """
    oversold = _regime(Momentum.FALLING, Extension.OVERSOLD, rsi=12.0)
    factor, why = oversold.factor("down")
    assert factor < 1.0 and "oversold" in why
    assert oversold.factor("up")[0] < 1.0, "momentum is against an up view"
