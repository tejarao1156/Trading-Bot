"""Parity of the rule loop's statistics with the helpers the repository already has.

Where the new module computes the same thing as ``tbot.research.replay_tier`` (the
Student-t tail and the bootstrap draw) or ``tbot.research.metrics`` (the Wilson interval),
the two must agree. Scipy is the independent reference for the t quantile. Tests may
import the replay tier; the source of ``stats.py`` may not (see the isolation test in
``tests/test_rules_stats.py``).
"""

from __future__ import annotations

import math

import numpy as np
import pytest
from scipy import stats as sp

from tbot.research import metrics, replay_tier
from tbot.shadow_learning.rules import stats as rs


@pytest.mark.parametrize("df", [1, 2, 5, 10, 29, 59, 99, 399])
@pytest.mark.parametrize("p_two_sided", [0.5, 0.2, 0.1, 0.05, 0.01, 0.00714, 0.001])
def test_the_t_quantile_agrees_with_the_replay_tiers_abs_bar_and_with_scipy(df, p_two_sided):
    mine = rs.student_t_quantile(1.0 - p_two_sided / 2.0, df)
    assert mine == pytest.approx(replay_tier.student_t_abs_bar(p_two_sided, df), rel=1e-9)
    assert mine == pytest.approx(float(sp.t.ppf(1.0 - p_two_sided / 2.0, df)), rel=1e-8)


@pytest.mark.parametrize("df", [3, 12, 29, 150])
@pytest.mark.parametrize("p", [0.55, 0.8, 0.9, 0.99, 0.9990])
def test_the_t_quantile_round_trips_through_the_replay_tiers_tail(df, p):
    q = rs.student_t_quantile(p, df)
    assert replay_tier.student_t_two_sided_p(q, df) == pytest.approx(2.0 * (1.0 - p), rel=1e-8)
    assert rs.student_t_quantile(1.0 - p, df) == pytest.approx(-q, rel=1e-12)


def test_the_normal_approximation_was_used_for_thirty_windows():
    """Same mistake the replay tier names: at 30 windows t = 2.05 is p = 0.050, not 0.040."""
    assert rs.student_t_quantile(0.975, 29) == pytest.approx(2.0452, abs=1e-4)
    assert rs.student_t_quantile(0.975, 29) > 1.96 + 0.08


@pytest.mark.parametrize("n", [5, 30, 101])
@pytest.mark.parametrize("seed", [0, 7, 2026])
def test_the_bootstrap_draws_the_same_resamples_as_the_replay_tiers_interval(n, seed):
    """Same seed, same chunking, same ``RandomState`` stream: the same resample means,
    so the percentile interval of those means is the replay tier's interval."""
    x = np.random.RandomState(seed + 100).standard_normal(n) + 0.2
    draws = 1000
    means, _sds = rs._resample_stats(x, resamples=draws, seed=seed, block=1)
    ordered = np.sort(means)
    lo = ordered[math.floor(0.025 * draws)]
    hi = ordered[min(draws - 1, math.ceil(0.975 * draws) - 1)]
    assert (float(lo), float(hi)) == replay_tier.bootstrap_interval(
        x, draws=draws, seed=seed, level=0.95)


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_the_studentised_bootstrap_p_agrees_with_the_student_t_p_on_normal_data(seed):
    """On normal data the bootstrap-t and the exact t test answer the same question."""
    x = np.random.RandomState(seed).standard_normal(120) * 2.0 + 0.25
    t = float(x.mean() / (x.std(ddof=1) / math.sqrt(x.size)))
    exact_one_sided = 0.5 * replay_tier.student_t_two_sided_p(abs(t), x.size - 1)
    exact = exact_one_sided if t >= 0 else 1.0 - exact_one_sided
    boot = rs.studentised_bootstrap_p(x, resamples=20_000, seed=11)
    assert boot == pytest.approx(exact, abs=0.012)


@pytest.mark.parametrize(("k", "n"), [(0, 5), (1, 5), (8, 10), (30, 61), (59, 60), (60, 60),
                                      (3, 400), (200, 400)])
@pytest.mark.parametrize("z", [1.0, 1.96, 2.576])
def test_the_wilson_interval_agrees_with_the_existing_helper(k, n, z):
    assert rs.wilson_interval(k, n, z=z) == pytest.approx(metrics.wilson_interval(k, n, z),
                                                          abs=1e-12)


@pytest.mark.parametrize("n", [2, 10, 30, 100, 250])
@pytest.mark.parametrize(("alpha", "power"), [(0.05, 0.8), (0.05 / 14, 0.8), (0.10, 0.9)])
def test_the_smallest_detectable_effect_is_the_t_formula_with_scipy_quantiles(n, alpha, power):
    sd = 1.7
    reference = (sp.t.ppf(1 - alpha, n - 1) + sp.t.ppf(power, n - 1)) * sd / math.sqrt(n)
    assert rs.smallest_detectable_effect(sd, n, alpha_one_sided=alpha, power=power).effect == \
        pytest.approx(float(reference), rel=1e-8)


def test_the_reexported_floors_are_the_replay_tiers_floors():
    assert rs.holm_adjust is replay_tier.holm_adjust
    assert rs.MIN_INDEPENDENT == replay_tier.MIN_INDEPENDENT == 30
    assert rs.MIN_TRADING_DAYS == replay_tier.MIN_TRADING_DAYS == 15


def test_the_newey_west_t_at_a_long_lag_on_independent_data_is_near_the_plain_t():
    x = np.random.RandomState(5).standard_normal(4000) + 0.03
    plain = float(x.mean() / (x.std(ddof=1) / math.sqrt(x.size)))
    assert rs.newey_west_t(x, lag=5) == pytest.approx(plain, rel=0.06)
