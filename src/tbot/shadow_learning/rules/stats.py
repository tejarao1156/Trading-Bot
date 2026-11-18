"""Statistics for the rule loop (LEARNING-LOOP, task T1.6, 17 Nov 2026).

Pure functions on a series of session nets: standard library plus numpy, no network, no
database, no clock. Everything that draws at random takes a seed and gives the same
answer for the same seed. The module reads and writes nothing, so a restart changes
nothing. It touches no venue.

**What it holds** (the register findings in brackets are in plan section 11):

* S6 statistic: a one-sided *studentised bootstrap-t* p for "the mean is above zero"
  (``studentised_bootstrap_p``) and a moving-block version for dependent sessions
  (``moving_block_bootstrap_p``). ``decision_p`` picks between them: above a lag-1
  autocorrelation of 0.1 in size it returns the larger p of the two (R3c-S6). The
  Newey-West t is reported beside it (``newey_west_t``).
* S5 safety net: an any-time confidence sequence (``confidence_sequence``), the normal
  mixture of Howard, Ramdas, McAuliffe and Sekhon (2021), spent at 2.5 percent in total
  (so a two-sided 97.5 percent sequence), with the variance floored by the caller
  (R3c-B5). ``futility`` is the S5 check at the 50th exposure session, made once.
* Reporting: ``smallest_detectable_effect`` with Student t quantiles, not the normal ones
  (R3c-N10), ``wilson_interval`` and ``deflated_sharpe_shown``.
* ``canary``: before the first S6 judgement, the S6 decision is run on 10,000 null series
  of each skewed or stacked shape, and must false-pass 46 times or fewer (R3c-S7). Only a
  complete run (all four shapes, 10,000 series, the S6 level) can pass.

**Re-exports, by import only:** ``holm_adjust``, ``MIN_INDEPENDENT`` and
``MIN_TRADING_DAYS``. This module must not import the research replay tier; the isolation
test fails if it does, and ``tests/test_rules_stats_parity.py`` checks the two agree.

**The four things (CLAUDE.md).** *Writer:* none; these are functions. *Reader:* the stage
gates S5 and S6 of the nightly loop (task T3.2, not built yet) and the history screen
(T2.6): until they land, each public function has a ``# pending LEARNING-LOOP`` line in
``scripts/dead_symbols_baseline.txt``. *Restart:* nothing is held. *Venue:* none.

**Refusal.** A series that cannot support a statistic raises ``StatsRefused`` with the
reason. A missing value (``None``, NaN, infinite) is refused, never read as zero. The one
expected "not yet" state, a confidence sequence before its 30th session, returns a result
with the reason and no bounds.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np

from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.research.event_study import holm_adjust
from tbot.research.readiness import MIN_TRADING_DAYS
from tbot.research.trials import deflated_sharpe, sharpe_estimate_variance

__all__ = [
    "AUTOCORRELATION_THRESHOLD",
    "CANARY_MAX_FALSE_PASSES",
    "CANARY_SERIES",
    "CANARY_SHAPES",
    "CARRIED_HETEROSKEDASTIC",
    "CS_ALPHA_TOTAL",
    "CS_LEVEL",
    "CS_MIN_OBSERVATIONS",
    "CS_RHO_VARIANCES",
    "LEFT_SKEW",
    "MIN_INDEPENDENT",
    "MIN_TRADING_DAYS",
    "RIGHT_SKEW",
    "RULE_IID",
    "RULE_LARGER_OF_IID_AND_BLOCK",
    "S6_ALPHA_ONE_SIDED",
    "S6_JUDGEMENTS",
    "S6_RESAMPLES",
    "STACKED_LOTS",
    "CanaryResult",
    "ConfidenceSequence",
    "DecisionP",
    "DeflatedSharpeShown",
    "DetectableEffect",
    "StatsRefused",
    "canary",
    "canary_verdict",
    "confidence_sequence",
    "decision_p",
    "deflated_sharpe_shown",
    "false_pass_allowance",
    "futility",
    "holm_adjust",
    "lag1_autocorrelation",
    "moving_block_bootstrap_p",
    "newey_west_t",
    "null_series",
    "smallest_detectable_effect",
    "student_t_quantile",
    "student_t_sf",
    "studentised_bootstrap_p",
    "wilson_interval",
]

# ------------------------------------------------------------------ constants
S6_JUDGEMENTS = 14
"""At most 14 judgements by any route in the period (plan section 4, T3.2)."""
S6_ALPHA_ONE_SIDED = 0.05 / S6_JUDGEMENTS
"""The S6 level: one family-wise budget of 5 percent split over 14 judgements."""
S6_RESAMPLES = 20_000
"""The S6 statistic uses at least this many resamples (T1.6). Tests use fewer."""

AUTOCORRELATION_THRESHOLD = 0.1
"""Above this size of lag-1 autocorrelation, the block bootstrap is read too (R3c-S6)."""
DEFAULT_BLOCK = 5
DEFAULT_NEWEY_WEST_LAG = 5

RULE_IID = "iid"
RULE_LARGER_OF_IID_AND_BLOCK = "larger of iid and block"

CS_MIN_OBSERVATIONS = 30
"""No confidence-sequence bound is shown before the 30th exposure session (R3c-B5)."""
CS_ALPHA_TOTAL = 0.025
"""The error the normal-mixture sequence spends, in total over both sides. The mixture is
symmetric, so this one number also bounds either side alone: the chance that the upper
bound is ever below the true mean is at most 2.5 percent, and so is the lower bound's."""
CS_LEVEL = 1.0 - CS_ALPHA_TOTAL
"""So the sequence is a two-sided 97.5 percent one, not a 95 percent one."""
CS_RHO_VARIANCES = 10.0
"""The mixture parameter rho is this many session variances (written into the registration)."""

CANARY_SERIES = 10_000
CANARY_MAX_FALSE_PASSES = 46
LEFT_SKEW = "left_skew"
RIGHT_SKEW = "right_skew"
STACKED_LOTS = "stacked_lots"
CARRIED_HETEROSKEDASTIC = "carried_heteroskedastic"
CANARY_SHAPES = (LEFT_SKEW, RIGHT_SKEW, STACKED_LOTS, CARRIED_HETEROSKEDASTIC)

_CHUNK = 250
"""Rows drawn at a time. Fixed, so a seed and a resample count fix the whole result."""
_MAX_SEED = 2**32
_ALLOWANCE_CONFIDENCE = 0.95
_STACK_SHARED_VARIANCE = 0.5
_CARRIED_SHARE = 0.2
_CANARY_MIN_LENGTH = 10


class StatsRefused(ValueError):
    """The input cannot support the statistic. The message says why."""


# ------------------------------------------------------------------ input checks
def _series(x: Any, *, minimum: int, what: str) -> np.ndarray:
    """``x`` as a one-dimensional float array, or a refusal.

    Only real numbers are accepted. Strings, bytes and booleans are refused before any
    conversion, because ``float("1.5")`` and ``float(True)`` both succeed and would turn
    a text or a flag into a net. A missing value (``None``, NaN, infinity) is refused.
    """
    if isinstance(x, np.ndarray):
        if x.dtype.kind not in "iuf":
            raise StatsRefused(f"{what}: the series holds {x.dtype} values, not numbers")
        arr = x.astype(float, copy=False)
    else:
        try:
            items = list(x)
        except TypeError as err:
            raise StatsRefused(f"{what}: the series is not a sequence ({err})") from err
        for item in items:
            if item is None:
                raise StatsRefused(f"{what}: the series holds a missing value; "
                                   "a gap is not read as zero")
            if isinstance(item, (bool, np.bool_, str, bytes)):
                raise StatsRefused(f"{what}: the series holds {item!r}, which is not a number")
        try:
            arr = np.asarray(items, dtype=float)
        except (TypeError, ValueError) as err:
            raise StatsRefused(f"{what}: the series is not numbers ({err})") from err
    if arr.ndim != 1:
        raise StatsRefused(f"{what}: the series must be one-dimensional, got {arr.ndim}")
    if arr.size < minimum:
        raise StatsRefused(f"{what}: needs at least {minimum} values, got {arr.size}")
    if not np.all(np.isfinite(arr)):
        raise StatsRefused(f"{what}: the series holds a missing or infinite value; "
                           "a gap is not read as zero")
    return arr


def _whole(value: Any, *, name: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, np.integer)):
        raise StatsRefused(f"{name} must be a whole number, got {value!r}")
    if value < minimum:
        raise StatsRefused(f"{name} must be at least {minimum}, got {value}")
    return int(value)


def _seed(seed: Any) -> int:
    value = _whole(seed, name="seed", minimum=0)
    if value >= _MAX_SEED:
        raise StatsRefused(f"seed must be below {_MAX_SEED}, got {value}")
    return value


def _positive(value: Any, *, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float, np.floating, np.integer)):
        raise StatsRefused(f"{name} must be a number, got {value!r}")
    number = float(value)
    if not math.isfinite(number) or number <= 0.0:
        raise StatsRefused(f"{name} must be a positive finite number, got {value!r}")
    return number


def _open_unit(value: Any, *, name: str) -> float:
    number = _positive(value, name=name)
    if number >= 1.0:
        raise StatsRefused(f"{name} must be strictly between 0 and 1, got {value!r}")
    return number


# ------------------------------------------------------------------ Student t
def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the incomplete beta function (modified Lentz)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 2000):
        m2 = 2 * m
        step = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + step * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + step / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        step = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + step * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + step / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-16:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    """The regularised incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
                     + a * math.log(x) + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def _t_upper_tail(t: float, df: int) -> float:
    """P(T > t) for t >= 0 and ``df`` degrees of freedom."""
    return 0.5 * _betainc(df / 2.0, 0.5, df / (df + t * t))


def student_t_sf(t: float, df: int) -> float:
    """The survival function P(T > ``t``) of Student's t with ``df`` degrees of freedom, for any
    real ``t`` (the exact incomplete-beta tail, never a normal approximation). A statistic that is
    not finite is refused: an infinite t is a p of 0 or 1 only by a decision the caller makes."""
    if isinstance(t, bool) or not isinstance(t, (int, float, np.floating)) or not math.isfinite(t):
        raise StatsRefused(f"t must be a finite number, got {t!r}")
    df = _whole(df, name="degrees of freedom", minimum=1)
    tail = _t_upper_tail(abs(float(t)), df)
    return tail if t >= 0.0 else 1.0 - tail


def student_t_quantile(p: float, df: int) -> float:
    """The t with P(T <= t) = ``p`` for Student's t with ``df`` degrees of freedom.

    Exact (a bisection on the incomplete beta function), never the normal quantile: at
    30 sessions the 97.5th percentile is 2.045, not 1.960 (R3c-N10).
    """
    if isinstance(p, bool) or not isinstance(p, (int, float, np.floating)):
        raise StatsRefused(f"p must be a number, got {p!r}")
    if not 0.0 < float(p) < 1.0:
        raise StatsRefused(f"p must be strictly between 0 and 1, got {p!r}")
    df = _whole(df, name="degrees of freedom", minimum=1)
    p = float(p)
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -student_t_quantile(1.0 - p, df)
    upper = 1.0 - p
    lo, hi = 0.0, 1.0
    while _t_upper_tail(hi, df) > upper and hi < 1e12:
        hi *= 2.0
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if _t_upper_tail(mid, df) > upper:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


# ------------------------------------------------------------------ dependence
def lag1_autocorrelation(x: Sequence[float] | np.ndarray) -> float:
    """The lag-1 sample autocorrelation: sum of lagged deviation products over the sum of
    squared deviations, both about the sample mean."""
    arr = _series(x, minimum=3, what="lag-1 autocorrelation")
    dev = arr - arr.mean()
    denom = float(np.dot(dev, dev))
    if denom == 0.0:
        raise StatsRefused("lag-1 autocorrelation: the series is constant, so it has no "
                           "variation to correlate")
    return float(np.dot(dev[1:], dev[:-1]) / denom)


def newey_west_t(x: Sequence[float] | np.ndarray, *, lag: int = DEFAULT_NEWEY_WEST_LAG) -> float:
    """The t of "mean is zero" with a Newey-West (Bartlett kernel) long-run variance.

    ``S = g0 + 2 * sum_{l=1..lag} (1 - l / (lag + 1)) * g_l`` with ``g_l`` the lag-``l``
    autocovariance divided by n, and ``t = mean / sqrt(S / n)``. No small-sample factor.
    """
    arr = _series(x, minimum=2, what="Newey-West t")
    lag = _whole(lag, name="lag", minimum=0)
    n = arr.size
    if lag >= n:
        raise StatsRefused(f"Newey-West t: a lag of {lag} needs more than {lag} values, "
                           f"got {n}")
    dev = arr - arr.mean()
    long_run = float(np.dot(dev, dev)) / n
    for step in range(1, lag + 1):
        gamma = float(np.dot(dev[step:], dev[:-step])) / n
        long_run += 2.0 * (1.0 - step / (lag + 1.0)) * gamma
    if not long_run > 0.0:
        raise StatsRefused("Newey-West t: the long-run variance is not positive "
                           f"({long_run!r}); the series has no usable variation")
    return float(arr.mean() / math.sqrt(long_run / n))


# ------------------------------------------------------------------ bootstrap
def _resample_indices(rng: np.random.RandomState, rows: int, n: int,
                      block: int) -> np.ndarray:
    """``rows`` resamples as index rows, each ``n`` long.

    A resample is ``ceil(n / block)`` blocks of ``block`` consecutive positions, each
    started uniformly at ``0 .. n - block``, cut back to ``n`` positions (the last block
    is cut, never the whole resample shortened). A block of 1 draws exactly what the
    replay tier's interval draws for the same seed.
    """
    blocks = -(-n // block)
    starts = rng.randint(0, n - block + 1, size=(rows, blocks))
    return (starts[:, :, None] + np.arange(block)).reshape(rows, blocks * block)[:, :n]


def _bootstrap_centre(x: np.ndarray, block: int) -> float:
    """The exact expected mean of a resample, ``E*[mean*]``.

    For a block of 1 this is the sample mean. For longer blocks it is not: positions near
    either end are drawn less often, and the last block is cut back, so the expected
    resample mean differs a little from the sample mean. Position ``j`` of a resample reads
    ``x[start + j % block]`` with the start uniform on ``0 .. n - block``, so its expected
    value is the mean of the window ``x[j % block : j % block + n - block + 1]``.
    """
    n = int(x.size)
    if block == 1:
        return float(x.mean())
    windows = n - block + 1
    total = np.concatenate(([0.0], np.cumsum(x)))
    offsets = np.arange(block)
    window_means = (total[offsets + windows] - total[offsets]) / windows
    positions = np.bincount(np.arange(n) % block, minlength=block)
    return float(np.dot(positions, window_means) / n)


def _resample_stats(x: np.ndarray, *, resamples: int, seed: int,
                    block: int) -> tuple[np.ndarray, np.ndarray]:
    """Mean and sample SD of every resample of ``x`` (see ``_resample_indices``).

    ``RandomState`` is used because its stream is frozen across numpy releases.
    """
    n = int(x.size)
    rng = np.random.RandomState(seed)
    means = np.empty(resamples)
    sds = np.empty(resamples)
    for start in range(0, resamples, _CHUNK):
        rows = min(_CHUNK, resamples - start)
        sample = x[_resample_indices(rng, rows, n, block)]
        means[start:start + rows] = sample.mean(axis=1)
        sds[start:start + rows] = sample.std(axis=1, ddof=1)
    return means, sds


def _studentise(numerator: np.ndarray, standard_error: np.ndarray) -> np.ndarray:
    """numerator / standard_error, with a resample of no spread read at its limit.

    A resample whose values are all equal has a zero standard error. Its t is plus or
    minus infinity when the numerator is not zero and 0 when it is, never NaN.
    """
    t = np.zeros_like(numerator)
    spread = standard_error > 0.0
    t[spread] = numerator[spread] / standard_error[spread]
    off_centre = ~spread & (numerator != 0.0)
    t[off_centre] = np.sign(numerator[off_centre]) * np.inf
    return t


def _bootstrap_t_p(x: Sequence[float] | np.ndarray, *, resamples: int, seed: int, block: int,
                   alternative: str, what: str) -> float:
    arr = _series(x, minimum=2, what=what)
    resamples = _whole(resamples, name="resamples", minimum=1)
    seed = _seed(seed)
    block = _whole(block, name="block", minimum=1)
    if alternative not in ("greater", "less"):
        raise StatsRefused(f"alternative must be 'greater' or 'less', got {alternative!r}")
    n = arr.size
    if block > n:
        raise StatsRefused(f"{what}: a block of {block} is longer than the {n} values")
    sd = float(arr.std(ddof=1))
    if sd == 0.0:
        raise StatsRefused(f"{what}: the series is constant, so the studentised statistic "
                           "is undefined")
    root_n = math.sqrt(n)
    observed = float(arr.mean()) / (sd / root_n)
    means, sds = _resample_stats(arr, resamples=resamples, seed=seed, block=block)
    resampled = _studentise(means - _bootstrap_centre(arr, block), sds / root_n)
    if alternative == "greater":
        beyond = int(np.count_nonzero(resampled >= observed))
    else:
        beyond = int(np.count_nonzero(resampled <= observed))
    return (1 + beyond) / (resamples + 1)


def studentised_bootstrap_p(x: Sequence[float] | np.ndarray, *, resamples: int, seed: int,
                            alternative: str = "greater") -> float:
    """One-sided p that the mean of ``x`` is above zero (``alternative="greater"``) or
    below it (``"less"``), by the studentised bootstrap-t.

    The observed ``t = mean / (sd / sqrt(n))`` is compared with the ``t*`` of each
    resample, ``t* = (mean* - mean) / (sd* / sqrt(n))``: the resample is centred on the
    sample mean, so it stands for a world where the mean is zero, and each resample is
    divided by its own spread. ``p = (1 + #{t* at least t}) / (resamples + 1)``, so p is
    never zero and its smallest value is ``1 / (resamples + 1)``.
    """
    return _bootstrap_t_p(x, resamples=resamples, seed=seed, block=1,
                          alternative=alternative, what="studentised bootstrap p")


def moving_block_bootstrap_p(x: Sequence[float] | np.ndarray, *, block: int = DEFAULT_BLOCK,
                             resamples: int, seed: int) -> float:
    """The same one-sided p, resampling overlapping blocks of ``block`` consecutive values.

    Blocks keep the dependence between neighbouring sessions, so the spread of the
    resampled mean grows with autocorrelation. The statistic is the same as in
    ``studentised_bootstrap_p`` (each resample is divided by its own plain spread), so
    the two p values differ only by the resampling. A block of 1 is that function.

    The resamples are centred on the exact expected resample mean (``_bootstrap_centre``),
    not on the sample mean: with overlapping blocks the two differ a little, and centring
    on the sample mean would shift every t* by that difference.
    """
    return _bootstrap_t_p(x, resamples=resamples, seed=seed, block=block,
                          alternative="greater", what="moving-block bootstrap p")


@dataclass(frozen=True, slots=True)
class DecisionP:
    """The p the S6 gate reads, and how it was reached.

    ``p_block`` and ``newey_west_t`` are ``None`` when the autocorrelation was not above
    the threshold and the block bootstrap was not run: not run is not zero.
    """

    p: float
    rule: str
    lag1: float
    p_iid: float
    p_block: float | None
    newey_west_t: float | None


def decision_p(x: Sequence[float] | np.ndarray, *, resamples: int = S6_RESAMPLES,
               seed: int, block: int = DEFAULT_BLOCK) -> DecisionP:
    """The S6 p. If ``|lag-1 autocorrelation| > 0.1``, the larger p of the iid bootstrap
    and the moving-block bootstrap; otherwise the iid bootstrap p. Says which was used.

    ``resamples`` defaults to the S6 count (20,000); the seed is part of the registration,
    so the same series always gets the same p."""
    arr = _series(x, minimum=3, what="decision p")
    lag1 = lag1_autocorrelation(arr)
    p_iid = studentised_bootstrap_p(arr, resamples=resamples, seed=seed)
    if abs(lag1) > AUTOCORRELATION_THRESHOLD:
        p_block = moving_block_bootstrap_p(arr, block=block, resamples=resamples, seed=seed)
        nw = newey_west_t(arr) if arr.size > DEFAULT_NEWEY_WEST_LAG else None
        return DecisionP(max(p_iid, p_block), RULE_LARGER_OF_IID_AND_BLOCK, lag1,
                         p_iid, p_block, nw)
    return DecisionP(p_iid, RULE_IID, lag1, p_iid, None, None)


# ------------------------------------------------------------------ confidence sequence
def _mixture_radius(n: int, variance: float, *, alpha: float) -> float:
    """The normal-mixture boundary ``u(V) = sqrt((V + rho) * ln((V + rho) / (rho * a^2)))``
    for the sum of ``n`` sub-Gaussian terms, with ``V = n * variance`` and
    ``rho = CS_RHO_VARIANCES * variance`` (Howard et al. 2021). It is the level at which
    the mixture martingale ``sqrt(rho / (V + rho)) * exp(S^2 / (2 (V + rho)))`` reaches
    ``1 / a``. That martingale is symmetric in ``S``, so by Ville's inequality the event
    that ``|S|`` ever reaches ``u`` has probability at most ``a`` in total, over both
    sides together."""
    v_plus_rho = (n + CS_RHO_VARIANCES) * variance
    rho = CS_RHO_VARIANCES * variance
    return math.sqrt(v_plus_rho * math.log(v_plus_rho / (rho * alpha**2)))


@dataclass(frozen=True, slots=True)
class ConfidenceSequence:
    """The any-time interval for the mean after ``n`` sessions.

    Before the 30th session every field but ``n`` and ``refusal`` is ``None`` and
    ``refusal`` says why.
    """

    n: int
    mean: float | None
    lower: float | None
    upper: float | None
    variance_used: float | None
    rho: float | None
    refusal: str | None


def confidence_sequence(x: Sequence[float] | np.ndarray, *,
                        variance_floor: float) -> ConfidenceSequence:
    """Two-sided 97.5 percent normal-mixture confidence sequence for the mean of ``x``.

    The interval is ``mean +/- u / n`` with ``u`` from ``_mixture_radius`` at
    ``a = CS_ALPHA_TOTAL = 0.025``. The mixture is symmetric, so ``a`` is spent once over
    both sides together: the chance that the interval ever excludes the true mean is at
    most 2.5 percent, so it is a two-sided 97.5 percent sequence, and the chance that the
    upper bound is ever below the true mean (a false retire) is at most 2.5 percent, and
    likewise for the lower bound. In practice it is far lower (about 0.25 percent a side
    on normal nets in the tests), because the bound is conservative.

    The variance is ``max(sample variance, variance_floor)`` and ``rho`` is 10 times it
    (R3c-B5). **The guarantee holds only if ``variance_floor`` is a pre-registered upper
    bound of the true session variance.** A plug-in variance alone, estimated from the same
    data, falsely retired 8.5 percent of null rules and 28.6 percent on skewed nets, and a
    floor below the true variance does the same in part (a floor at half the true variance
    gave 2.7 percent a side on right-skewed nets in the tests; see
    ``test_a_variance_floor_below_the_true_variance_was_called_safe``). Register the floor
    before any data is read, and do not lower it afterwards.

    ``variance_floor`` is required and has no default: a caller must state it. Before the
    30th observation the result carries a refusal and no bounds.
    """
    floor = _positive(variance_floor, name="variance_floor")
    arr = _series(x, minimum=0, what="confidence sequence")
    n = int(arr.size)
    if n < CS_MIN_OBSERVATIONS:
        return ConfidenceSequence(
            n, None, None, None, None, None,
            f"insufficient: {n} observations, the sequence starts at the "
            f"{CS_MIN_OBSERVATIONS}th")
    mean = float(arr.mean())
    variance = max(float(arr.var(ddof=1)), floor)
    radius = _mixture_radius(n, variance, alpha=CS_ALPHA_TOTAL) / n
    return ConfidenceSequence(n, mean, mean - radius, mean + radius, variance,
                              CS_RHO_VARIANCES * variance, None)


def futility(x: Sequence[float] | np.ndarray, *, at: int = 50) -> bool:
    """The S5 futility check: True once ``at`` exposure sessions are in and the mean
    session net of the **first ``at``** of them is at or below zero. Before ``at`` sessions
    it is False: nothing is decided yet.

    It is one check at the ``at``-th session, so it is idempotent: calling it every night
    after that returns the same answer, whatever arrives later. (Judging the whole growing
    series each night retired 39.6 percent of Sharpe-0.1 rules against 24.1 percent for
    the single check the plan prices.)
    """
    at = _whole(at, name="at", minimum=1)
    arr = _series(x, minimum=0, what="futility")
    return bool(arr.size >= at and float(arr[:at].mean()) <= 0.0)


# ------------------------------------------------------------------ reporting
@dataclass(frozen=True, slots=True)
class DetectableEffect:
    """A smallest detectable effect with the test it serves, so it can be printed with
    the figures it was built from: ``t_alpha`` and ``t_power`` are the t quantiles used
    (the t analogues of the z of 2.69 for S6 and 1.28 for S2)."""

    effect: float
    sd: float
    n: int
    df: int
    alpha_one_sided: float
    power: float
    t_alpha: float
    t_power: float


def smallest_detectable_effect(sd: float, n: int, *, alpha_one_sided: float,
                               power: float) -> DetectableEffect:
    """The mean net a test with this one-sided level and power can just detect:
    ``effect = (t(1 - alpha, n - 1) + t(power, n - 1)) * sd / sqrt(n)``.

    Student t quantiles, not normal ones (R3c-N10): the normal pair is 2.7 percent too
    small at 30 sessions. It is the usual noncentrality approximation of the exact power.
    """
    sd = _positive(sd, name="sd")
    n = _whole(n, name="n", minimum=2)
    alpha = _open_unit(alpha_one_sided, name="alpha_one_sided")
    power = _open_unit(power, name="power")
    df = n - 1
    t_alpha = student_t_quantile(1.0 - alpha, df)
    t_power = student_t_quantile(power, df)
    return DetectableEffect((t_alpha + t_power) * sd / math.sqrt(n), sd, n, df, alpha, power,
                            t_alpha, t_power)


def wilson_interval(k: int, n: int, *, z: float) -> tuple[float, float]:
    """The Wilson score interval for ``k`` successes in ``n`` trials, at normal quantile
    ``z``. Refuses ``n = 0``: no trials is not the interval 0 to 1 to anyone reading it.
    The ends are held to [0, 1] only to absorb rounding."""
    n = _whole(n, name="n", minimum=1)
    k = _whole(k, name="k", minimum=0)
    if k > n:
        raise StatsRefused(f"k ({k}) cannot exceed n ({n})")
    z = _positive(z, name="z")
    p = k / n
    denom = 1.0 + z * z / n
    centre = (p + z * z / (2.0 * n)) / denom
    margin = z * math.sqrt(p * (1.0 - p) / n + z * z / (4.0 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


@dataclass(frozen=True, slots=True)
class DeflatedSharpeShown:
    """A deflated Sharpe probability, with the N it was deflated by and the variance of
    the Sharpe estimates it used (R3c-N10)."""

    probability: float
    n_trials: int
    n_observations: int
    variance: float
    role: str = "shown, never a gate"


def deflated_sharpe_shown(observed: float, n_trials: int, n_observations: int, *,
                          skew: float = 0.0, kurtosis: float = 3.0,
                          variance: float | None = None) -> DeflatedSharpeShown:
    """The deflated Sharpe (``tbot.research.trials.deflated_sharpe``), shown beside a
    result. **Shown, never a gate**: no stage of the loop reads it to decide anything.

    ``observed`` is the Sharpe per session (mean over SD of session net). The variance of
    Sharpe estimates across trials defaults to the sampling variance of one estimate,
    ``sharpe_estimate_variance(observed, n_observations, skew, kurtosis)``, as that
    function's own docstring prescribes for a per-observation Sharpe. The unit variance
    that ``deflated_sharpe`` defaults to is for a standardised Sharpe; on a per-session one
    it puts the benchmark near 1.7 and shows 0.0 ("no skill") for any realistic record.

    The original answers 0.0 for fewer than 2 observations or 1 trial; that would read as
    "no skill", so this refuses instead.
    """
    n_trials = _whole(n_trials, name="n_trials", minimum=1)
    n_observations = _whole(n_observations, name="n_observations", minimum=2)
    if variance is None:
        variance = sharpe_estimate_variance(observed, n_observations, skew=skew,
                                            kurtosis=kurtosis)
    else:
        variance = _positive(variance, name="variance")
    probability = deflated_sharpe(observed, n_trials, n_observations, skew=skew,
                                  kurtosis=kurtosis, variance=variance)
    return DeflatedSharpeShown(probability, n_trials, n_observations, variance)


# ------------------------------------------------------------------ canary
def null_series(shape: str, *, count: int, length: int, seed: int) -> np.ndarray:
    """``count`` series of ``length`` sessions, each with a true mean of exactly zero.

    * ``left_skew`` / ``right_skew``: a gamma with shape 1 (skewness 2) shifted to mean
      0, mirrored for the left tail. Unit variance, skewness -2 or +2.
    * ``stacked_lots``: each session is the sum of 2 or 3 lots (equally likely), each lot
      a right-skewed unit-variance net that shares half its variance with the others.
    * ``carried_heteroskedastic``: normal sessions, a fifth of them with doubled variance
      (a carried lot).
    """
    count = _whole(count, name="count", minimum=1)
    length = _whole(length, name="length", minimum=1)
    seed = _seed(seed)
    if shape not in CANARY_SHAPES:
        raise StatsRefused(f"unknown null shape {shape!r}; known: {', '.join(CANARY_SHAPES)}")
    rng = np.random.RandomState(seed)
    if shape == LEFT_SKEW:
        return 1.0 - rng.standard_gamma(1.0, size=(count, length))
    if shape == RIGHT_SKEW:
        return rng.standard_gamma(1.0, size=(count, length)) - 1.0
    if shape == STACKED_LOTS:
        shared = rng.standard_gamma(1.0, size=(count, length)) - 1.0
        own = rng.standard_gamma(1.0, size=(count, length, 3)) - 1.0
        lots = np.where(rng.randint(2, 4, size=(count, length)) == 3, 3, 2)
        total = np.zeros((count, length))
        weight = math.sqrt(1.0 - _STACK_SHARED_VARIANCE)
        for i in range(3):
            lot = math.sqrt(_STACK_SHARED_VARIANCE) * shared + weight * own[:, :, i]
            total += np.where(lots > i, lot, 0.0)
        return total
    normal = rng.standard_normal((count, length))
    carried = rng.uniform(size=(count, length)) < _CARRIED_SHARE
    return normal * np.where(carried, math.sqrt(2.0), 1.0)


def false_pass_allowance(series: int, alpha_one_sided: float) -> int:
    """The most false passes a sound S6 decision may show in ``series`` null series: the
    95th percentile of a binomial with ``series`` trials and chance ``alpha_one_sided``
    (the smallest k with P(count <= k) at least 0.95). It is 46 for 10,000 series at
    0.05 / 14, the figure the plan names (R3c-S7).

    This is a one-sided test at 5 percent, so a calibrated decision fails a shape 3.97
    percent of the time by chance alone (P(count > 46) = 1 - 0.9603), and a run with four
    shapes fails at least one about 15 percent of the time. A failure is therefore not
    proof of a defect; a second run under a different seed is the first thing to do, and
    the seed of every run that counts is part of the registration.
    """
    series = _whole(series, name="series", minimum=1)
    alpha = _open_unit(alpha_one_sided, name="alpha_one_sided")
    log_q = math.log1p(-alpha)
    log_ratio = math.log(alpha) - log_q
    log_pmf = series * log_q
    cumulative = math.exp(log_pmf)
    count = 0
    while cumulative < _ALLOWANCE_CONFIDENCE and count < series:
        count += 1
        log_pmf += math.log((series - count + 1) / count) + log_ratio
        cumulative += math.exp(log_pmf)
    return count


@dataclass(frozen=True, slots=True)
class CanaryResult:
    """The canary's false passes per null shape and its verdict.

    ``rule_met``: every counted shape is within the allowance. ``complete``: the run was
    the registered one (all four shapes and no other, at least 10,000 series per shape, at
    the S6 level); ``incomplete_reasons`` says what fell short. ``passed`` is
    ``complete and rule_met``: a subset of shapes, an unknown shape or a small test run can
    meet the rule but never passes.
    """

    series_per_shape: int
    alpha_one_sided: float
    allowance: int
    false_passes: dict[str, int]
    shape_passed: dict[str, bool]
    rule_met: bool
    complete: bool
    incomplete_reasons: tuple[str, ...]
    passed: bool


def canary_verdict(false_passes: Mapping[str, int], *, series_per_shape: int,
                   alpha_one_sided: float) -> CanaryResult:
    """Apply the pass rule: a shape meets it with at most ``false_pass_allowance`` false
    passes (46 in 10,000 series). The canary passes only if the run is complete (all four
    ``CANARY_SHAPES``, no other, ``series_per_shape >= CANARY_SERIES``, ``alpha_one_sided``
    equal to the S6 level) and every shape meets the rule."""
    allowance = false_pass_allowance(series_per_shape, alpha_one_sided)
    if not false_passes:
        raise StatsRefused("canary verdict: no shapes were counted")
    counts: dict[str, int] = {}
    for shape, count in false_passes.items():
        counts[shape] = _whole(count, name=f"false passes for {shape}", minimum=0)
        if counts[shape] > series_per_shape:
            raise StatsRefused(f"{shape}: {counts[shape]} false passes in only "
                               f"{series_per_shape} series")
    shape_passed = {shape: count <= allowance for shape, count in counts.items()}
    reasons: list[str] = []
    if set(counts) != set(CANARY_SHAPES):
        missing = sorted(set(CANARY_SHAPES) - set(counts))
        unknown = sorted(set(counts) - set(CANARY_SHAPES))
        reasons.append(f"shapes: missing {missing}, unknown {unknown}; "
                       f"the run needs exactly {list(CANARY_SHAPES)}")
    if series_per_shape < CANARY_SERIES:
        reasons.append(f"series: {series_per_shape} per shape, the run needs at least "
                       f"{CANARY_SERIES}")
    if not math.isclose(alpha_one_sided, S6_ALPHA_ONE_SIDED, rel_tol=1e-12):
        reasons.append(f"level: {alpha_one_sided!r} is not the S6 level {S6_ALPHA_ONE_SIDED!r}")
    rule_met = all(shape_passed.values())
    complete = not reasons
    return CanaryResult(series_per_shape, alpha_one_sided, allowance, counts, shape_passed,
                        rule_met, complete, tuple(reasons), complete and rule_met)


def _s6_decide(resamples: int) -> Callable[[np.ndarray, int], float]:
    def decide(series: np.ndarray, seed: int) -> float:
        return decision_p(series, resamples=resamples, seed=seed).p
    return decide


def canary(*, series_per_shape: int = CANARY_SERIES, length: int = 100,
           resamples: int = S6_RESAMPLES, seed: int = 20261117,
           alpha_one_sided: float = S6_ALPHA_ONE_SIDED,
           shapes: Sequence[str] = CANARY_SHAPES,
           decide: Callable[[np.ndarray, int], float] | None = None) -> CanaryResult:
    """Run the S6 decision on null series of each shape and count the false passes.

    A series "passes" when the decision p is at or below ``alpha_one_sided``. Every series
    has a true mean of zero, so every pass is false. The canary must be run before the
    first S6 judgement, at the full 10,000 series, and passes when each shape shows 46 or
    fewer false passes. A smaller ``series_per_shape`` (for tests) uses the matching
    binomial allowance, meets ``rule_met`` at most, and never ``passed``: only the
    complete run passes (see ``CanaryResult``). ``decide(series, seed) -> p`` stands in for
    the S6 decision in tests. Slow at full size: 40,000 decisions of ``resamples``
    resamples, about an hour. The seed is part of the registration, and the 46 rule fails a
    calibrated decision on a shape 4 percent of the time (``false_pass_allowance``).
    """
    series_per_shape = _whole(series_per_shape, name="series_per_shape", minimum=1)
    length = _whole(length, name="length", minimum=_CANARY_MIN_LENGTH)
    resamples = _whole(resamples, name="resamples", minimum=1)
    seed = _seed(seed)
    alpha = _open_unit(alpha_one_sided, name="alpha_one_sided")
    if not shapes:
        raise StatsRefused("canary: no shapes to run")
    unknown = [s for s in shapes if s not in CANARY_SHAPES]
    if unknown:
        raise StatsRefused(f"canary: unknown null shapes {unknown}")
    if 1.0 / (resamples + 1) > alpha:
        raise StatsRefused(f"canary: {resamples} resamples give a p resolution of "
                           f"{1.0 / (resamples + 1):.5f}, coarser than the level "
                           f"{alpha:.5f}; no series could ever pass")
    decision = decide or _s6_decide(resamples)
    counts: dict[str, int] = {}
    for shape_index, shape in enumerate(shapes):
        series = null_series(shape, count=series_per_shape, length=length,
                             seed=(seed + 7919 * shape_index) % _MAX_SEED)
        base = (seed + 1_000_003 * (shape_index + 1)) % _MAX_SEED
        counts[shape] = sum(
            1 for i in range(series_per_shape)
            if decision(series[i], (base + i) % _MAX_SEED) <= alpha)
    return canary_verdict(counts, series_per_shape=series_per_shape, alpha_one_sided=alpha)
