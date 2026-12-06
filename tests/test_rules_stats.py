"""Tests for the rule loop's statistics module (LEARNING-LOOP task T1.6).

Each test is named after the mistake it prevents. Every hand-computed figure is worked
out in the comment above the assertion, so a reader can check it without the code.
Parity with the existing helpers lives in ``tests/test_rules_stats_parity.py``.
"""

from __future__ import annotations

import ast
import math
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from tbot.shadow_learning.rules import stats as rs

HERE = Path(__file__).resolve()
SRC_TBOT = HERE.parents[1] / "src" / "tbot"
STATS_SOURCE = SRC_TBOT / "shadow_learning" / "rules" / "stats.py"


def _noise(n: int, seed: int, *, loc: float = 0.0, scale: float = 1.0) -> np.ndarray:
    return loc + scale * np.random.RandomState(seed).standard_normal(n)


def _ar1(n: int, phi: float, seed: int) -> np.ndarray:
    eps = np.random.RandomState(seed).standard_normal(n + 50)
    out = np.empty(n + 50)
    out[0] = eps[0]
    for i in range(1, n + 50):
        out[i] = phi * out[i - 1] + eps[i]
    return out[50:]


# =========================================================== lag-1 autocorrelation
def test_lag1_autocorrelation_of_one_to_five_is_point_four():
    # mean 3; deviations -2 -1 0 1 2; lagged products 2 + 0 + 0 + 2 = 4; squares sum 10.
    assert rs.lag1_autocorrelation([1, 2, 3, 4, 5]) == pytest.approx(0.4)


def test_an_alternating_series_was_read_as_positively_autocorrelated():
    # deviations +1 -1 +1 -1 (mean 0): products -1 -1 -1 = -3; squares sum 4.
    assert rs.lag1_autocorrelation([1, -1, 1, -1]) == pytest.approx(-0.75)


def test_an_autocorrelated_series_read_as_independent():
    r1 = rs.lag1_autocorrelation(_ar1(5000, 0.6, seed=11))
    assert 0.55 < r1 < 0.65


@pytest.mark.parametrize("bad", [[1.0, 2.0], [3.0, 3.0, 3.0], [1.0, float("nan"), 2.0],
                                 [1.0, None, 2.0], [[1.0, 2.0, 3.0]]])
def test_a_lag1_autocorrelation_was_invented_for_input_that_cannot_support_one(bad):
    with pytest.raises(rs.StatsRefused):
        rs.lag1_autocorrelation(bad)


@pytest.mark.parametrize("bad", [["1.5", "2.5", "3.5"], [True, False, True, True],
                                 [1.0, True, 2.0, 3.0], np.array([True, False, True]),
                                 np.array(["1.0", "2.0", "3.0"]),
                                 np.array([1.0, None, 3.0], dtype=object),
                                 [1.0, b"2", 3.0], 5.0, {"a": 1.0, "b": 2.0, "c": 3.0}])
def test_a_series_of_strings_or_booleans_was_read_as_numbers(bad):
    with pytest.raises(rs.StatsRefused):
        rs.lag1_autocorrelation(bad)
    with pytest.raises(rs.StatsRefused):
        rs.studentised_bootstrap_p(bad, resamples=100, seed=1)
    with pytest.raises(rs.StatsRefused):
        rs.futility(bad)


def test_integers_and_numpy_floats_are_numbers():
    assert rs.lag1_autocorrelation([1, 2, 3, 4, 5]) == pytest.approx(0.4)
    assert rs.lag1_autocorrelation(np.array([1, 2, 3, 4, 5], dtype=np.int32)) == \
        pytest.approx(0.4)
    assert rs.lag1_autocorrelation(np.float32(v) for v in range(1, 6)) == pytest.approx(0.4)


# =========================================================== Newey-West
def test_newey_west_t_lag_one_matches_the_hand_value():
    # x = 1..5: mean 3, gamma0 = 10/5 = 2, gamma1 = 4/5 = 0.8, Bartlett weight at lag 1
    # with lag 1 is 1 - 1/2 = 0.5, so S = 2 + 2 * 0.5 * 0.8 = 2.8 and t = 3 / sqrt(S / 5).
    assert rs.newey_west_t([1, 2, 3, 4, 5], lag=1) == pytest.approx(3 / math.sqrt(2.8 / 5))


def test_newey_west_t_lag_two_matches_the_hand_value():
    # gamma2 = ((-2)(0) + (-1)(1) + (0)(2)) / 5 = -0.2; weights 2/3 and 1/3:
    # S = 2 + 2 * (2/3 * 0.8 + 1/3 * -0.2) = 2.93333...; t = 3 / sqrt(S / 5).
    s = 2 + 2 * (2 / 3 * 0.8 + 1 / 3 * -0.2)
    assert rs.newey_west_t([1, 2, 3, 4, 5], lag=2) == pytest.approx(3 / math.sqrt(s / 5))


def test_newey_west_t_at_lag_zero_is_the_plain_t_with_the_population_variance():
    x = [1.0, 4.0, 2.0, 8.0, 5.0, 3.0]
    mean = sum(x) / len(x)
    gamma0 = sum((v - mean) ** 2 for v in x) / len(x)
    assert rs.newey_west_t(x, lag=0) == pytest.approx(mean / math.sqrt(gamma0 / len(x)))


def test_a_positively_autocorrelated_series_was_given_the_same_t_as_an_independent_one():
    x = _ar1(400, 0.5, seed=3) + 0.1
    iid_t = float(np.mean(x) / (np.std(x, ddof=1) / math.sqrt(x.size)))
    assert rs.newey_west_t(x, lag=5) < iid_t


@pytest.mark.parametrize("lag", [-1, 5, 6])
def test_a_newey_west_lag_that_the_series_cannot_support_was_accepted(lag):
    with pytest.raises(rs.StatsRefused):
        rs.newey_west_t([1.0, 2.0, 4.0, 3.0, 5.0], lag=lag)


# =========================================================== studentised bootstrap
def test_a_clearly_positive_series_gets_the_smallest_p_the_resamples_can_give():
    x = _noise(40, 1, loc=1.0, scale=0.1)
    # t is near 60; no resample reaches it, so p = 1 / (resamples + 1) exactly.
    assert rs.studentised_bootstrap_p(x, resamples=999, seed=5) == pytest.approx(1 / 1000)


def test_a_clearly_negative_series_was_given_a_small_one_sided_p():
    x = _noise(40, 1, loc=-1.0, scale=0.1)
    # every resample t is above this very negative observed t, so p = (1 + B) / (B + 1).
    assert rs.studentised_bootstrap_p(x, resamples=999, seed=5) == 1.0


def test_the_bootstrap_p_changed_between_two_runs_with_the_same_seed():
    x = _noise(60, 2, loc=0.1)
    a = rs.studentised_bootstrap_p(x, resamples=2000, seed=77)
    b = rs.studentised_bootstrap_p(x, resamples=2000, seed=77)
    c = rs.studentised_bootstrap_p(x, resamples=2000, seed=78)
    assert a == b
    assert a != c


def test_the_less_alternative_is_the_mirror_of_the_greater_one():
    x = _noise(50, 4, loc=0.1)
    greater = rs.studentised_bootstrap_p(x, resamples=1500, seed=9)
    less_of_negated = rs.studentised_bootstrap_p(-x, resamples=1500, seed=9,
                                                 alternative="less")
    assert greater == less_of_negated


def test_a_normal_null_was_rejected_more_often_than_five_percent_by_the_bootstrap_p():
    rng = np.random.RandomState(2026)
    sims, rejected = 1000, 0
    for i in range(sims):
        x = rng.standard_normal(40)
        if rs.studentised_bootstrap_p(x, resamples=999, seed=i) <= 0.05:
            rejected += 1
    rate = rejected / sims
    # binomial sd at 0.05 over 1,000 runs is 0.0069; three and a half sd either side.
    assert 0.026 < rate < 0.074, rate


@pytest.mark.parametrize("kwargs", [{"resamples": 0, "seed": 1}, {"resamples": 100, "seed": -1},
                                    {"resamples": 100, "seed": 2**32},
                                    {"resamples": True, "seed": 1},
                                    {"resamples": 100, "seed": 1, "alternative": "two-sided"}])
def test_a_bootstrap_setting_that_cannot_be_honoured_was_clamped(kwargs):
    with pytest.raises(rs.StatsRefused):
        rs.studentised_bootstrap_p(_noise(20, 1), **kwargs)


@pytest.mark.parametrize("bad", [[1.0], [2.0, 2.0, 2.0], [1.0, float("inf"), 2.0],
                                 [1.0, None, 2.0]])
def test_a_bootstrap_p_was_invented_for_a_series_that_cannot_support_one(bad):
    with pytest.raises(rs.StatsRefused):
        rs.studentised_bootstrap_p(bad, resamples=100, seed=1)


def test_a_resample_was_divided_by_the_sample_spread_instead_of_its_own(monkeypatch):
    """The studentised statistic divides each resample's centred mean by that resample's
    own spread. Hand case: x = 1..5 has mean 3, sd 1.5811, t = 3 / (1.5811 / sqrt 5) =
    4.243. Four fake resamples all sit 0.5 above the mean, with spreads 0.1, 1, 10, 100:
    their t* are 11.18, 1.118, 0.112 and 0.011, so exactly one reaches 4.243 and
    p = (1 + 1) / (4 + 1) = 0.4. Dividing by the sample spread instead gives t* = 0.707
    for all four, none reaches it, and p = 0.2."""
    centre = 3.0
    monkeypatch.setattr(rs, "_resample_stats", lambda x, **k: (
        np.full(4, centre + 0.5), np.array([0.1, 1.0, 10.0, 100.0])))
    assert rs.studentised_bootstrap_p([1, 2, 3, 4, 5], resamples=4, seed=1) == pytest.approx(0.4)


# =========================================================== moving-block bootstrap
def test_a_block_of_one_is_the_plain_bootstrap():
    x = _noise(60, 5, loc=0.1)
    assert rs.moving_block_bootstrap_p(x, block=1, resamples=1500, seed=3) == \
        rs.studentised_bootstrap_p(x, resamples=1500, seed=3)


def test_the_iid_bootstrap_called_an_autocorrelated_null_an_edge_too_often():
    """With lag-1 autocorrelation 0.5 the iid resampling reads noise as signal; the block
    resampling keeps the dependence and rejects less often."""
    iid_hits = block_hits = 0
    sims = 400
    for i in range(sims):
        x = _ar1(100, 0.5, seed=1000 + i)
        iid_hits += rs.studentised_bootstrap_p(x, resamples=399, seed=i) <= 0.05
        block_hits += rs.moving_block_bootstrap_p(x, block=5, resamples=399, seed=i) <= 0.05
    assert iid_hits / sims > block_hits / sims + 0.02, (iid_hits, block_hits)


def test_a_block_longer_than_the_series_was_accepted():
    with pytest.raises(rs.StatsRefused):
        rs.moving_block_bootstrap_p([1.0, 2.0, 3.0], block=4, resamples=100, seed=1)
    with pytest.raises(rs.StatsRefused):
        rs.moving_block_bootstrap_p([1.0, 2.0, 3.0], block=0, resamples=100, seed=1)


def test_the_block_bootstrap_drops_the_tail_of_the_last_block_not_the_series_length():
    """Hand case. x has 7 values and the block is 5, so a resample is two blocks cut back
    to 7 values; each block starts at 0, 1 or 2 with equal chance, so there are exactly
    nine equally likely resamples. Their mean is the centre, and t* is each one's centred
    mean over its own spread. The observed t is 0.156 and 4 of the nine t* reach it, so
    p = 4/9. A resampler that built one block of 5 values, or never started a block at the
    last position, reaches none of them and gives p near 0."""
    x = np.array([1.1, 0.1, 2.6, -5.0, 0.2, 0.7, 1.3])
    p = rs.moving_block_bootstrap_p(x, block=5, resamples=20_000, seed=2)
    assert p == pytest.approx(4 / 9, abs=0.02)


def test_a_block_resample_was_shorter_than_the_series():
    """7 values, block 5: two blocks of 5 cut back to 7, never one block of 5."""
    x = np.arange(7.0)
    means, _ = rs._resample_stats(x, resamples=500, seed=3, block=5)
    # a resample of seven whole numbers has a sum that is a whole number
    assert np.allclose(means * 7, np.round(means * 7), atol=1e-9)
    index = rs._resample_indices(np.random.RandomState(3), 200, 7, 5)
    assert index.shape == (200, 7)


def test_the_last_block_start_was_never_drawn():
    """With n = 7 and block 5 the starts are 0, 1 and 2; start 2 reads the last value."""
    index = rs._resample_indices(np.random.RandomState(4), 600, 7, 5)
    assert set(np.unique(index[:, 0])) == {0, 1, 2}
    assert set(np.unique(index[:, 5])) == {0, 1, 2}
    assert int(index.max()) == 6


def test_a_block_resample_was_not_made_of_runs_of_consecutive_values():
    x = np.arange(10.0)
    index = rs._resample_indices(np.random.RandomState(5), 3000, 10, 4)
    assert index.shape == (3000, 10)
    for lo, hi in ((0, 4), (4, 8), (8, 10)):  # 3 blocks of 4, the last cut back to 2
        assert np.all(np.diff(index[:, lo:hi], axis=1) == 1), (lo, hi)
    assert int(index.min()) == 0 and int(index.max()) == 9
    # every resample is read from x, so its values are the indices themselves
    means, _ = rs._resample_stats(x, resamples=20_000, seed=6, block=4)
    # the largest mean takes all three blocks from the last start, 6: 6 7 8 9 6 7 8 9 6 7
    assert float(means.max()) == pytest.approx(np.mean([6, 7, 8, 9, 6, 7, 8, 9, 6, 7]))
    assert float(means.min()) == pytest.approx(np.mean([0, 1, 2, 3, 0, 1, 2, 3, 0, 1]))


def test_the_block_bootstrap_was_centred_on_the_sample_mean_not_its_own_expected_mean():
    """The overlapping-block resample mean is not unbiased: values near either end are
    drawn less often. For x = 0..9 and block 4 the expected resample mean is 4.3, not the
    sample mean 4.5 (positions 0-3 take offsets 0-3 of a window of 7 starts: 3, 4, 5, 6;
    counts 3, 3, 2, 2 over ten positions give (9 + 12 + 10 + 12) / 10)."""
    x = np.arange(10.0)
    assert rs._bootstrap_centre(x, 4) == pytest.approx(4.3)
    assert rs._bootstrap_centre(x, 1) == x.mean()
    means, _ = rs._resample_stats(x, resamples=20_000, seed=7, block=4)
    assert float(means.mean()) == pytest.approx(4.3, abs=0.04)


def test_the_expected_block_mean_matches_a_brute_force_enumeration():
    import itertools

    x = np.array([2.0, -1.0, 5.0, 0.5, 3.0, -2.0, 1.0, 4.0])
    block = 3  # 3 blocks of 3 cut back to 8 values, starts 0..5
    runs = []
    for starts in itertools.product(range(len(x) - block + 1), repeat=3):
        runs.append(np.concatenate([x[s:s + block] for s in starts])[:len(x)].mean())
    assert rs._bootstrap_centre(x, block) == pytest.approx(float(np.mean(runs)))


# =========================================================== decision rule
def test_the_decision_used_the_iid_rule_for_an_independent_series():
    x = _noise(80, 6, loc=0.15)
    assert abs(rs.lag1_autocorrelation(x)) <= 0.1
    d = rs.decision_p(x, resamples=800, seed=4)
    assert d.rule == rs.RULE_IID
    assert d.p == d.p_iid
    assert d.p_block is None
    assert d.newey_west_t is None


def test_the_decision_trusted_the_iid_p_alone_for_an_autocorrelated_series():
    x = _ar1(120, 0.5, seed=21) + 0.1
    assert rs.lag1_autocorrelation(x) > 0.1
    d = rs.decision_p(x, resamples=800, seed=4)
    assert d.rule == rs.RULE_LARGER_OF_IID_AND_BLOCK
    assert d.p_block is not None
    assert d.p == max(d.p_iid, d.p_block)
    assert d.newey_west_t is not None


def test_a_negative_autocorrelation_did_not_switch_to_the_block_bootstrap():
    x = np.array([1.0, -1.0] * 40) + _noise(80, 9, scale=0.1) + 0.05
    assert rs.lag1_autocorrelation(x) < -0.1
    assert rs.decision_p(x, resamples=500, seed=1).rule == rs.RULE_LARGER_OF_IID_AND_BLOCK


@pytest.mark.parametrize(("p_iid", "p_block", "expected"),
                         [(0.01, 0.03, 0.03), (0.04, 0.02, 0.04), (0.02, 0.02, 0.02)])
def test_the_decision_p_is_the_larger_of_the_two_when_autocorrelation_is_high(
        monkeypatch, p_iid, p_block, expected):
    monkeypatch.setattr(rs, "lag1_autocorrelation", lambda x: 0.3)
    monkeypatch.setattr(rs, "studentised_bootstrap_p", lambda x, **k: p_iid)
    monkeypatch.setattr(rs, "moving_block_bootstrap_p", lambda x, **k: p_block)
    d = rs.decision_p(_noise(30, 1), resamples=100, seed=1)
    assert d.p == expected


def test_the_decision_p_ran_with_fewer_resamples_than_s6_requires_by_default(monkeypatch):
    seen = {}

    def fake(x, **kwargs):
        seen.update(kwargs)
        return 0.5

    monkeypatch.setattr(rs, "studentised_bootstrap_p", fake)
    monkeypatch.setattr(rs, "lag1_autocorrelation", lambda x: 0.0)
    rs.decision_p(_noise(30, 1), seed=1)
    assert seen["resamples"] == rs.S6_RESAMPLES == 20_000


@pytest.mark.parametrize(("lag1", "rule"), [(0.1, rs.RULE_IID), (-0.1, rs.RULE_IID),
                                            (0.1000001, rs.RULE_LARGER_OF_IID_AND_BLOCK),
                                            (-0.1000001, rs.RULE_LARGER_OF_IID_AND_BLOCK)])
def test_an_autocorrelation_of_exactly_one_tenth_was_called_above_one_tenth(
        monkeypatch, lag1, rule):
    monkeypatch.setattr(rs, "lag1_autocorrelation", lambda x: lag1)
    monkeypatch.setattr(rs, "studentised_bootstrap_p", lambda x, **k: 0.01)
    monkeypatch.setattr(rs, "moving_block_bootstrap_p", lambda x, **k: 0.02)
    assert rs.decision_p(_noise(30, 1), resamples=100, seed=1).rule == rule


# =========================================================== confidence sequence
def test_a_confidence_sequence_started_at_session_two_retired_a_no_edge_rule():
    """Under 30 observations the sequence returns no bound at all, for every n."""
    x = _noise(60, 12, scale=0.01)
    for n in range(0, 30):
        cs = rs.confidence_sequence(x[:n], variance_floor=1.0)
        assert cs.lower is None and cs.upper is None, n
        assert cs.refusal is not None and "30" in cs.refusal, n
        assert cs.n == n
    first = rs.confidence_sequence(x[:30], variance_floor=1.0)
    assert first.refusal is None
    assert first.lower is not None and first.upper is not None


def test_the_confidence_sequence_matches_the_hand_computed_normal_mixture_radius():
    # variance used = floor 1 (the series is far quieter); rho = 10; each side at 0.025:
    # radius = sqrt((n + 10) * ln((n + 10) / (10 * 0.025^2))) = sqrt(40 * ln 6400) at n = 30
    # = sqrt(40 * 8.764053) = 18.7233, and the interval is the mean +/- radius / n.
    x = _noise(30, 13, scale=0.001)
    cs = rs.confidence_sequence(x, variance_floor=1.0)
    half = 18.7233 / 30
    assert cs.variance_used == 1.0
    assert cs.rho == pytest.approx(10.0)
    assert cs.upper - cs.mean == pytest.approx(half, abs=2e-4)
    assert cs.mean - cs.lower == pytest.approx(half, abs=2e-4)


def test_the_confidence_sequence_matches_the_hand_computed_radius_at_one_hundred():
    # n = 100, variance 1, rho = 10, a = 0.025: u = sqrt(110 * ln(110 / (10 * 0.025^2)))
    # = sqrt(110 * ln 17600) = sqrt(110 * 9.775654) = sqrt(1075.322) = 32.7921, so the
    # half width is 0.327921. (The value 42.7557 would need a = 0.00082 or n = 168.)
    x = _noise(100, 21, scale=0.001)
    cs = rs.confidence_sequence(x, variance_floor=1.0)
    assert cs.upper - cs.mean == pytest.approx(0.327921, abs=2e-6)
    assert cs.mean - cs.lower == pytest.approx(0.327921, abs=2e-6)


def test_a_97_5_percent_sequence_was_labelled_95_percent():
    """A symmetric mixture at a = 0.025 spends 2.5 percent in total, so the sequence is a
    two-sided 97.5 percent one (and at most 2.5 percent for either side alone)."""
    assert rs.CS_ALPHA_TOTAL == 0.025
    assert rs.CS_LEVEL == 0.975
    doc = rs.confidence_sequence.__doc__ or ""
    assert "97.5" in doc
    assert "two-sided 95" not in doc


def test_a_plug_in_variance_alone_narrowed_the_sequence_below_the_floor():
    quiet = _noise(40, 14, scale=0.05)
    wide = rs.confidence_sequence(quiet, variance_floor=4.0)
    narrow = rs.confidence_sequence(quiet, variance_floor=0.0001)
    assert wide.variance_used == 4.0
    assert narrow.variance_used == pytest.approx(float(np.var(quiet, ddof=1)))
    assert wide.upper - wide.lower > 10 * (narrow.upper - narrow.lower)


def test_a_noisy_series_used_the_floor_instead_of_its_own_larger_variance():
    noisy = _noise(40, 15, scale=3.0)
    cs = rs.confidence_sequence(noisy, variance_floor=1.0)
    assert cs.variance_used == pytest.approx(float(np.var(noisy, ddof=1)))
    assert cs.variance_used > 1.0


def test_the_variance_floor_was_optional_so_a_caller_could_forget_it():
    with pytest.raises(TypeError):
        rs.confidence_sequence(_noise(40, 1))  # type: ignore[call-arg]


@pytest.mark.parametrize("floor", [0.0, -1.0, float("nan"), float("inf"), None])
def test_a_variance_floor_that_is_not_a_positive_number_was_accepted(floor):
    with pytest.raises(rs.StatsRefused):
        rs.confidence_sequence(_noise(40, 1), variance_floor=floor)


def test_a_series_with_a_missing_value_was_given_a_confidence_sequence():
    x = [0.1] * 40
    x[7] = None  # type: ignore[call-overload]
    with pytest.raises(rs.StatsRefused):
        rs.confidence_sequence(x, variance_floor=1.0)


def test_a_strong_edge_clears_zero_in_the_sequence():
    x = _noise(100, 16, loc=1.0)
    cs = rs.confidence_sequence(x, variance_floor=1.0)
    assert cs.lower > 0


def _crossings(paths: np.ndarray, floor: float, start: int = 30) -> tuple[int, int]:
    """Paths whose sequence ever excluded zero from above (mean seen too high) and below."""
    high = low = 0
    for path in paths:
        went_high = went_low = False
        for n in range(start, path.size + 1):
            cs = rs.confidence_sequence(path[:n], variance_floor=floor)
            if cs.lower > 0:
                went_high = True
            if cs.upper < 0:
                went_low = True
            if went_high and went_low:
                break
        high += went_high
        low += went_low
    return high, low


def test_the_confidence_sequence_excluded_the_true_mean_more_than_five_percent_normal():
    paths = np.random.RandomState(515).standard_normal((2000, 100))
    high, low = _crossings(paths, floor=1.0)
    assert (high + low) / 2000 < 0.05, (high, low)
    assert high / 2000 < 0.025 and low / 2000 < 0.025, (high, low)


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_the_confidence_sequence_excluded_the_true_mean_too_often_on_skewed_nets(sign):
    """The plug-in-only sequence falsely retired 28.6 percent of skewed nets (R3c-B5);
    with the floor it must stay far under the 2.5 percent a side."""
    gamma = np.random.RandomState(616).standard_gamma(1.0, size=(1000, 100))
    paths = sign * (gamma - 1.0)
    high, low = _crossings(paths, floor=1.0)
    assert (high + low) / 1000 < 0.05, (high, low)
    assert low / 1000 < 0.025 and high / 1000 < 0.025, (high, low)


def test_a_plug_in_only_sequence_falsely_promoted_a_left_skewed_no_edge_rule():
    """The mistake the floor fixes (R3c-B5): with a tiny floor the variance is the
    sample's own, a skewed net's early quiet stretch narrows the interval, and the lower
    bound clears zero on more than the 2.5 percent a side the sequence promises."""
    paths = -(np.random.RandomState(616).standard_gamma(1.0, size=(1000, 100)) - 1.0)
    high, _low = _crossings(paths, floor=1e-9)
    assert high / 1000 > 0.025, high


@pytest.mark.parametrize(("floor", "at_least"), [(0.5, 0.025), (0.25, 0.035)])
def test_a_variance_floor_below_the_true_variance_was_called_safe(
        floor, at_least):
    """The promise needs the floor to be a pre-registered upper bound of the true session
    variance. Right-skewed null nets of unit variance, floored at half and at a quarter of
    it: the false retire rate (upper bound below the true mean of zero, ever, from the 30th
    to the 100th session) is above 2.5 percent. At the full variance it is 0.1 percent
    (test above). Do not weaken the floor."""
    paths = np.random.RandomState(616).standard_gamma(1.0, size=(2000, 100)) - 1.0
    _high, low = _crossings(paths, floor=floor)
    assert low / 2000 > at_least, low


# =========================================================== futility
def test_futility_fired_before_the_fiftieth_session():
    assert rs.futility([-1.0] * 49) is False
    assert rs.futility([-1.0] * 50) is True


@pytest.mark.parametrize(("mean", "expected"), [(-0.01, True), (0.0, True), (0.01, False)])
def test_futility_is_a_mean_at_or_below_zero(mean, expected):
    x = np.array([1.0, -1.0] * 25)  # mean exactly 0
    assert rs.futility(x + mean) is expected


def test_futility_judged_the_whole_growing_series_not_the_first_fifty_sessions():
    """Re-applied nightly 50 -> 100 the old rule retired 39.6 percent of Sharpe-0.1 rules
    against 24.1 percent for the single check. The check is the mean of the first `at`."""
    good_start_bad_finish = [1.0] * 50 + [-5.0] * 50  # first 50 positive, whole mean < 0
    assert float(np.mean(good_start_bad_finish)) < 0
    assert rs.futility(good_start_bad_finish) is False
    bad_start_good_finish = [-1.0] * 50 + [5.0] * 50  # first 50 negative, whole mean > 0
    assert rs.futility(bad_start_good_finish) is True


def test_futility_changed_its_answer_as_more_sessions_arrived():
    first_fifty = list(_noise(50, 31, loc=-0.05))
    answer = rs.futility(first_fifty)
    for extra in (1, 10, 80):
        assert rs.futility(first_fifty + [3.0] * extra) is answer
        assert rs.futility(first_fifty + [-3.0] * extra) is answer


def test_futility_reads_the_at_argument():
    assert rs.futility([-1.0] * 20, at=20) is True
    assert rs.futility([-1.0] * 19, at=20) is False


@pytest.mark.parametrize("bad", [[1.0, None, -1.0] * 20, [1.0, float("nan")] * 30])
def test_futility_was_answered_for_a_series_with_a_missing_value(bad):
    with pytest.raises(rs.StatsRefused):
        rs.futility(bad)


# =========================================================== smallest detectable effect
def test_a_plain_z_was_used_where_a_t_quantile_was_needed():
    # t table, df = 29: t(0.95) = 1.6991 and t(0.80) = 0.8542, so the effect at sd 1 is
    # (1.6991 + 0.8542) / sqrt(30) = 0.46617. The normal quantiles (1.6449 + 0.8416)
    # would give 0.45396, about 2.7 percent too small at thirty sessions.
    sde = rs.smallest_detectable_effect(1.0, 30, alpha_one_sided=0.05, power=0.8)
    assert sde.effect == pytest.approx(0.46617, abs=3e-5)
    assert sde.effect > (1.6449 + 0.8416) / math.sqrt(30) + 0.005
    # the printed result carries what it used, so the figure can be shown with its test
    assert sde.alpha_one_sided == 0.05 and sde.power == 0.8
    assert sde.n == 30 and sde.df == 29
    assert sde.t_alpha == pytest.approx(1.6991, abs=1e-4)
    assert sde.t_power == pytest.approx(0.8542, abs=1e-4)


def test_the_smallest_detectable_effect_scales_with_sd_and_shrinks_with_n():
    base = rs.smallest_detectable_effect(1.0, 30, alpha_one_sided=0.05, power=0.8).effect
    assert rs.smallest_detectable_effect(2.0, 30, alpha_one_sided=0.05, power=0.8).effect == \
        pytest.approx(2 * base)
    assert rs.smallest_detectable_effect(1.0, 120, alpha_one_sided=0.05,
                                         power=0.8).effect < base


@pytest.mark.parametrize("kwargs", [
    {"sd": 0.0, "n": 30}, {"sd": -1.0, "n": 30}, {"sd": float("nan"), "n": 30},
    {"sd": 1.0, "n": 1}, {"sd": 1.0, "n": 0},
    {"sd": 1.0, "n": 30, "alpha_one_sided": 0.0}, {"sd": 1.0, "n": 30, "alpha_one_sided": 1.0},
    {"sd": 1.0, "n": 30, "power": 0.0}, {"sd": 1.0, "n": 30, "power": 1.0},
])
def test_a_smallest_detectable_effect_was_given_for_arguments_that_cannot_have_one(kwargs):
    args = {"alpha_one_sided": 0.05, "power": 0.8, **kwargs}
    sd, n = args.pop("sd"), args.pop("n")
    with pytest.raises(rs.StatsRefused):
        rs.smallest_detectable_effect(sd, n, **args)


@pytest.mark.parametrize(("p", "df", "expected"), [
    (0.975, 10, 2.2281), (0.975, 29, 2.0452), (0.95, 29, 1.6991), (0.995, 29, 2.7564),
    (0.80, 29, 0.8542), (0.5, 7, 0.0), (0.025, 29, -2.0452)])
def test_student_t_quantile_matches_the_published_table(p, df, expected):
    assert rs.student_t_quantile(p, df) == pytest.approx(expected, abs=1e-4)


@pytest.mark.parametrize(("t", "df", "expected"), [
    (2.2281, 10, 0.025), (2.0452, 29, 0.025), (1.6991, 29, 0.05), (0.0, 7, 0.5),
    (-2.2281, 10, 0.975), (-1.6991, 29, 0.95), (63.657, 1, 0.005)])
def test_the_t_survival_function_disagreed_with_the_published_table(t, df, expected):
    """The learner's session-clustered test takes its p from this, so a tail that is wrong on the
    left, or at one degree of freedom, would give it a p that is too kind or too harsh."""
    assert rs.student_t_sf(t, df) == pytest.approx(expected, abs=2e-4)


@pytest.mark.parametrize(("p", "df"), [(0.9, 4), (0.975, 14), (0.6, 29), (0.01, 3)])
def test_the_t_survival_function_was_not_the_inverse_of_the_quantile(p, df):
    assert rs.student_t_sf(rs.student_t_quantile(p, df), df) == pytest.approx(1.0 - p, abs=1e-9)


@pytest.mark.parametrize("t", [float("nan"), float("inf"), True, "2"])
def test_a_t_survival_value_was_returned_for_a_statistic_that_is_not_a_number(t):
    with pytest.raises(rs.StatsRefused):
        rs.student_t_sf(t, 10)


@pytest.mark.parametrize(("p", "df"), [(0.0, 5), (1.0, 5), (-0.1, 5), (0.5, 0), (0.5, 2.5)])
def test_a_t_quantile_was_returned_for_arguments_outside_its_domain(p, df):
    with pytest.raises(rs.StatsRefused):
        rs.student_t_quantile(p, df)


# =========================================================== Wilson interval
def test_wilson_interval_matches_the_hand_value_for_eight_of_ten():
    # p = 0.8, z = 1.96: denominator 1 + 3.8416 / 10 = 1.38416; centre (0.8 + 0.19208) /
    # 1.38416 = 0.71673; margin 1.96 * sqrt(0.016 + 3.8416 / 400) / 1.38416 = 0.22657.
    lo, hi = rs.wilson_interval(8, 10, z=1.96)
    assert lo == pytest.approx(0.4902, abs=1e-4)
    assert hi == pytest.approx(0.9433, abs=1e-4)


def test_wilson_interval_stays_inside_zero_and_one_at_the_edges():
    lo, hi = rs.wilson_interval(0, 25, z=1.96)
    assert lo == 0.0 and 0 < hi < 0.2
    lo, hi = rs.wilson_interval(25, 25, z=1.96)
    assert hi == 1.0 and 0.8 < lo < 1


@pytest.mark.parametrize(("k", "n", "z"), [(0, 0, 1.96), (-1, 10, 1.96), (11, 10, 1.96),
                                           (3, 10, 0.0), (3, 10, float("nan")), (1.5, 10, 1.96)])
def test_a_wilson_interval_was_returned_for_counts_that_cannot_have_one(k, n, z):
    with pytest.raises(rs.StatsRefused):
        rs.wilson_interval(k, n, z=z)


# =========================================================== re-exports
def test_the_reexports_are_the_originals_not_copies():
    from tbot.learning import evidence
    from tbot.research import event_study, readiness

    assert rs.holm_adjust is event_study.holm_adjust
    assert rs.MIN_INDEPENDENT is evidence.MIN_INDEPENDENT and rs.MIN_INDEPENDENT == 30
    assert rs.MIN_TRADING_DAYS is readiness.MIN_TRADING_DAYS and rs.MIN_TRADING_DAYS == 15


def test_a_deflated_sharpe_was_shown_without_the_number_of_trials_it_was_deflated_by():
    from tbot.research import trials

    shown = rs.deflated_sharpe_shown(0.3, 14, 100)
    variance = trials.sharpe_estimate_variance(0.3, 100)
    assert shown.probability == trials.deflated_sharpe(0.3, 14, 100, variance=variance)
    assert shown.n_trials == 14 and shown.n_observations == 100
    assert shown.variance == variance
    assert shown.role == "shown, never a gate"


def test_a_realistic_session_sharpe_was_shown_as_no_skill_by_a_unit_variance():
    """Sharpe 0.2 a session over 100 sessions and 14 trials. With the default variance of
    1.0 the benchmark is about 1.7 a session and the answer is 0.0, 'no skill'. The sampling
    variance of one estimate (0.0103, sd 0.10) puts the benchmark near 0.17 and the answer
    near 0.6."""
    from tbot.research import trials

    shown = rs.deflated_sharpe_shown(0.2, 14, 100)
    assert 0.4 < shown.probability < 0.9
    assert trials.deflated_sharpe(0.2, 14, 100) < 1e-6  # what a unit variance would show
    assert shown.variance == pytest.approx(1.02 / 99)
    explicit = rs.deflated_sharpe_shown(0.2, 14, 100, variance=1.0)
    assert explicit.probability == trials.deflated_sharpe(0.2, 14, 100, variance=1.0)
    assert explicit.variance == 1.0


@pytest.mark.parametrize(("n_trials", "n_obs"), [(0, 100), (14, 1), (14, 0)])
def test_a_deflated_sharpe_of_no_data_was_shown_as_zero(n_trials, n_obs):
    """``deflated_sharpe`` returns 0.0 for these, which reads as 'proved no skill'."""
    with pytest.raises(rs.StatsRefused):
        rs.deflated_sharpe_shown(0.3, n_trials, n_obs)


# =========================================================== canary
def test_the_canary_allowance_is_forty_six_in_ten_thousand_at_the_s6_level():
    assert rs.S6_ALPHA_ONE_SIDED == 0.05 / 14
    assert rs.CANARY_SERIES == 10_000
    assert rs.false_pass_allowance(10_000, rs.S6_ALPHA_ONE_SIDED) == 46
    assert rs.CANARY_MAX_FALSE_PASSES == 46


def test_the_allowance_is_the_ninety_fifth_percentile_of_a_binomial():
    # n = 200 at 0.05 / 14: P(0) = 0.489, P(<=1) = 0.836, P(<=2) = 0.967 -> allow 2.
    assert rs.false_pass_allowance(200, rs.S6_ALPHA_ONE_SIDED) == 2
    # Bin(100, 0.5): P(<=57) = 0.9334 and P(<=58) = 0.9557, so the smallest k at 0.95 is 58.
    assert rs.false_pass_allowance(100, 0.5) == 58


@pytest.mark.parametrize(("count", "passes"), [(0, True), (46, True), (47, False), (500, False)])
def test_a_canary_with_forty_seven_false_passes_was_called_a_pass(count, passes):
    result = rs.canary_verdict({**dict.fromkeys(rs.CANARY_SHAPES, 0), rs.LEFT_SKEW: count},
                               series_per_shape=10_000, alpha_one_sided=rs.S6_ALPHA_ONE_SIDED)
    assert result.shape_passed[rs.LEFT_SKEW] is passes
    assert result.shape_passed[rs.RIGHT_SKEW] is True
    assert result.rule_met is passes
    assert result.complete is True
    assert result.passed is passes
    assert result.allowance == 46


def test_a_canary_that_failed_one_shape_was_called_a_pass_overall():
    counts = {rs.LEFT_SKEW: 3, rs.RIGHT_SKEW: 90, rs.STACKED_LOTS: 5,
              rs.CARRIED_HETEROSKEDASTIC: 0}
    result = rs.canary_verdict(counts, series_per_shape=10_000,
                               alpha_one_sided=rs.S6_ALPHA_ONE_SIDED)
    assert result.shape_passed == {rs.LEFT_SKEW: True, rs.RIGHT_SKEW: False,
                                   rs.STACKED_LOTS: True, rs.CARRIED_HETEROSKEDASTIC: True}
    assert result.rule_met is False
    assert result.passed is False


def _verdict(counts=None, *, series=10_000, alpha=rs.S6_ALPHA_ONE_SIDED):
    counts = dict.fromkeys(rs.CANARY_SHAPES, 0) if counts is None else counts
    return rs.canary_verdict(counts, series_per_shape=series, alpha_one_sided=alpha)


def test_a_full_size_canary_on_all_four_shapes_within_the_allowance_is_complete_and_passes():
    result = _verdict(dict.fromkeys(rs.CANARY_SHAPES, 46))
    assert result.complete is True and result.rule_met is True and result.passed is True
    assert result.incomplete_reasons == ()


@pytest.mark.parametrize(("name", "kwargs", "reason"), [
    ("subset", {"counts": {rs.LEFT_SKEW: 0, rs.RIGHT_SKEW: 0}}, "shapes"),
    ("one shape", {"counts": {rs.LEFT_SKEW: 0}}, "shapes"),
    ("unknown extra", {"counts": {**dict.fromkeys(rs.CANARY_SHAPES, 0), "sideways": 0}},
     "shapes"),
    ("unknown instead", {"counts": {rs.LEFT_SKEW: 0, rs.RIGHT_SKEW: 0, rs.STACKED_LOTS: 0,
                                    "sideways": 0}}, "shapes"),
    ("tiny count", {"series": 100}, "series"),
    ("one short of full size", {"series": 9_999}, "series"),
    ("another level", {"alpha": 0.05 / 10}, "level"),
])
def test_a_canary_that_was_not_the_full_registered_run_was_called_a_pass(name, kwargs, reason):
    result = _verdict(**kwargs)
    assert result.rule_met is True, name  # every counted shape is within its allowance
    assert result.complete is False, name
    assert result.passed is False, name
    assert any(reason in why for why in result.incomplete_reasons), (name, result)


@pytest.mark.parametrize(("shape", "variance"), [
    (rs.LEFT_SKEW, 1.0), (rs.RIGHT_SKEW, 1.0),
    # lots of unit variance sharing half their variance: 2 lots sum to 3, 3 lots to 6,
    # and the two counts are equally likely, so the mean variance is 4.5.
    (rs.STACKED_LOTS, 4.5),
    # 80 percent of sessions at variance 1 and 20 percent at 2: 0.8 + 0.4 = 1.2.
    (rs.CARRIED_HETEROSKEDASTIC, 1.2)])
def test_every_null_shape_has_mean_zero_and_its_stated_variance(shape, variance):
    x = rs.null_series(shape, count=2000, length=100, seed=1)
    assert x.shape == (2000, 100)
    assert abs(float(x.mean())) < 0.03
    assert float(x.var()) == pytest.approx(variance, rel=0.06)


def test_the_skewed_nulls_have_the_stated_skewness_and_sign():
    def skew(a: np.ndarray) -> float:
        v = a.ravel()
        return float(np.mean((v - v.mean()) ** 3) / np.var(v) ** 1.5)

    left = rs.null_series(rs.LEFT_SKEW, count=4000, length=100, seed=2)
    right = rs.null_series(rs.RIGHT_SKEW, count=4000, length=100, seed=3)
    assert skew(left) == pytest.approx(-2.0, abs=0.15)
    assert skew(right) == pytest.approx(2.0, abs=0.15)
    assert float(left.max()) <= 1.0 + 1e-9  # a gamma(1) mirrored about its mean
    assert float(right.min()) >= -1.0 - 1e-9


def test_stacked_lots_are_correlated_within_a_session_and_the_carried_shape_is_heavier():
    stacked = rs.null_series(rs.STACKED_LOTS, count=3000, length=100, seed=4)
    assert float(np.mean(stacked**4) / np.mean(stacked**2) ** 2) > 3.2  # fat tailed
    carried = rs.null_series(rs.CARRIED_HETEROSKEDASTIC, count=3000, length=100, seed=5)
    kurt = float(np.mean(carried**4) / np.mean(carried**2) ** 2)
    assert 3.05 < kurt < 3.8  # a mixture of two variances: heavier than normal
    assert float(np.var(carried)) > 1.1  # some sessions carry doubled variance


def test_a_null_series_was_not_reproducible_from_its_seed():
    a = rs.null_series(rs.STACKED_LOTS, count=5, length=20, seed=9)
    b = rs.null_series(rs.STACKED_LOTS, count=5, length=20, seed=9)
    c = rs.null_series(rs.STACKED_LOTS, count=5, length=20, seed=10)
    assert np.array_equal(a, b) and not np.array_equal(a, c)


def test_an_unknown_null_shape_was_generated_anyway():
    with pytest.raises(rs.StatsRefused):
        rs.null_series("sideways", count=5, length=20, seed=1)


def test_the_canary_counts_every_series_a_stub_decision_passes():
    result = rs.canary(series_per_shape=30, length=40, resamples=999, seed=1,
                       decide=lambda series, seed: 0.0)
    assert result.false_passes == dict.fromkeys(rs.CANARY_SHAPES, 30)
    assert result.rule_met is False
    assert result.passed is False
    assert result.series_per_shape == 30


def test_the_canary_counts_nothing_when_a_stub_decision_never_passes():
    result = rs.canary(series_per_shape=30, length=40, resamples=999, seed=1,
                       decide=lambda series, seed: 1.0)
    assert result.false_passes == dict.fromkeys(rs.CANARY_SHAPES, 0)
    assert result.rule_met is True
    assert result.complete is False  # 30 series is not the registered run
    assert result.passed is False


def test_the_canary_decision_sees_each_series_once_with_its_own_seed():
    seen: list[tuple[int, int]] = []

    def decide(series: np.ndarray, seed: int) -> float:
        seen.append((len(series), seed))
        return 1.0

    rs.canary(series_per_shape=6, length=25, resamples=999, seed=3, decide=decide,
              shapes=(rs.LEFT_SKEW, rs.RIGHT_SKEW))
    assert len(seen) == 12
    assert {length for length, _ in seen} == {25}
    assert len({seed for _, seed in seen}) == 12


def test_the_real_s6_decision_at_a_small_count_is_deterministic_and_applies_the_rule():
    first = rs.canary(series_per_shape=60, length=100, resamples=999, seed=7)
    again = rs.canary(series_per_shape=60, length=100, resamples=999, seed=7)
    assert first == again
    assert set(first.false_passes) == set(rs.CANARY_SHAPES)
    assert first.allowance == rs.false_pass_allowance(60, rs.S6_ALPHA_ONE_SIDED)
    for shape, count in first.false_passes.items():
        assert first.shape_passed[shape] is (count <= first.allowance)
    assert first.rule_met is all(first.shape_passed.values())
    assert first.complete is False and first.passed is False  # 60 series is a test run


def test_a_canary_with_resamples_too_few_to_ever_reach_the_level_was_run():
    # p can never be below 1 / (resamples + 1); at 0.05 / 14 that needs 280 resamples.
    with pytest.raises(rs.StatsRefused, match="resolution"):
        rs.canary(series_per_shape=5, length=30, resamples=199, seed=1)


@pytest.mark.parametrize("kwargs", [{"series_per_shape": 0}, {"length": 4},
                                    {"shapes": ("sideways",)}, {"shapes": ()}])
def test_a_canary_setting_that_cannot_run_was_run_anyway(kwargs):
    base = {"series_per_shape": 5, "length": 30, "resamples": 999, "seed": 1}
    with pytest.raises(rs.StatsRefused):
        rs.canary(**{**base, **kwargs})


# =========================================================== the loop's isolation
def test_the_statistics_module_imported_something_that_can_place_an_order():
    code = (
        "import sys\n"
        "import tbot.shadow_learning.rules.stats\n"
        "bad = sorted(m for m in sys.modules if m in ('tbot.engine', 'tbot.app', "
        "'tbot.capital', 'tbot.storage.config_sync', 'tbot.research.replay_tier') "
        "or (m.startswith('tbot.broker.') and m not in ('tbot.broker.base', "
        "'tbot.broker.fees')) or m.startswith('tbot.web'))\n"
        "print(bad)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                          timeout=180, check=False)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip().splitlines()[-1] == "[]", done.stdout


def test_the_statistics_module_names_the_replay_tier():
    """The guard fails any src module that imports or names it; neither is allowed here."""
    tree = ast.parse(STATS_SOURCE.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert not any("replay_tier" in a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert "replay_tier" not in (node.module or "")
            assert not any("replay_tier" in a.name for a in node.names)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert node.value != "tbot.research.replay_tier"
    assert "replay_tier" not in STATS_SOURCE.read_text(encoding="utf-8")
