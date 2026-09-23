"""Strategy specifications and the Arena pipeline.

Follows the seven steps in `docs/strategy-arena-guide.md`, with the adaptations
the options data forced. The guide's own most important rule is enforced
structurally rather than by convention:

> AI creates the rules. The backtesting engine calculates the results.

A :class:`StrategySpec` therefore contains **only** declarative rules. It has no
place to put a result, so a language model proposing a strategy has no way to
assert how it performed. Every number comes from the engine.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from enum import StrEnum

from tbot.research.metrics import MIN_SAMPLE, Metrics

__all__ = [
    "RANK_WEIGHTS",
    "Category",
    "Evaluation",
    "Horizon",
    "StrategySpec",
    "Verdict",
    "correlation",
    "diversity_check",
    "eliminate",
    "rank",
]


class Category(StrEnum):
    MOMENTUM = "momentum"
    TREND = "trend"
    BREAKOUT = "breakout"
    MEAN_REVERSION = "mean_reversion"
    VOLATILITY = "volatility"
    EVENT = "event"
    FLOW = "flow"
    GAMMA = "gamma"
    MULTI_FACTOR = "multi_factor"
    SCHEDULE = "schedule"
    """A rule whose entry is a time of session rather than a market state.

    Added rather than filed under ``EVENT``, which means a scheduled *news*
    event -- an earnings date, a Fed meeting -- and carries the opposite
    handling: `confidence.explain` blocks a reading whose timing is SCHEDULED
    because the market has already priced the uncertainty. A clock entry is not
    that. Sharing the label would have made the two indistinguishable on the
    leaderboard and in `diversity_check`, which is where a category is read.
    """


class Horizon(StrEnum):
    INTRADAY = "intraday"
    SWING = "swing"


@dataclass(frozen=True, slots=True)
class StrategySpec:
    """A fully specified, testable rule set.

    The four options fields at the end are the guide's template extended for
    contracts. Without them the same "rule" can mean a $95 lottery ticket or a
    $1,973 near-the-money contract, which are not the same strategy.
    """

    strategy_id: str
    name: str
    category: Category
    horizon: Horizon
    entry_rule: str
    exit_rule: str
    stop_rule: str
    take_profit_rule: str
    filters: str
    position_sizing: str
    when_not_to_trade: str
    hypothesis: str
    why_edge: str
    main_risk: str
    # Options-specific, added because the guide assumes a directional instrument.
    delta_min: float = 0.40
    delta_max: float = 0.65
    dte_min: int = 1
    dte_max: int = 45
    max_spread_fraction: float = 0.05
    min_open_interest: int = 200
    spread_width_min: float | None = None
    spread_width_max: float | None = None
    params: dict = field(default_factory=dict)

    @property
    def is_spread_strategy(self) -> bool:
        return self.spread_width_min is not None

    def params_hash(self) -> str:
        """Stable hash over the whole declarative spec, for versioning."""
        payload = json.dumps(asdict(self), sort_keys=True, default=str)
        return hashlib.sha256(payload.encode()).hexdigest()[:16]

    def is_testable(self) -> tuple[bool, list[str]]:
        """The guide's testability checklist, enforced.

        A vague rule cannot be falsified, so it is rejected before it can
        consume evaluation budget.
        """
        problems: list[str] = []
        vague = ("maybe", "some", "good", "strong", "looks", "feels", "probably", "tbd")
        for label, text in (
            ("entry", self.entry_rule), ("exit", self.exit_rule),
            ("stop", self.stop_rule), ("take profit", self.take_profit_rule),
        ):
            if not text or len(text.strip()) < 10:
                problems.append(f"{label} rule is not specified")
            elif any(w in text.lower() for w in vague):
                problems.append(f"{label} rule uses subjective language")
        if self.delta_min >= self.delta_max:
            problems.append("delta band is inverted")
        if self.dte_min > self.dte_max:
            problems.append("days-to-expiry band is inverted")
        if self.is_spread_strategy and (self.spread_width_max or 0) <= (self.spread_width_min or 0):
            problems.append("spread width band is inverted")
        return (not problems, problems)


class Verdict(StrEnum):
    KEEP = "keep"
    REVIEW = "review"
    ELIMINATE = "eliminate"


@dataclass(frozen=True, slots=True)
class Evaluation:
    spec: StrategySpec
    metrics: Metrics
    verdict: Verdict = Verdict.REVIEW
    reasons: list[str] = field(default_factory=list)
    score: float | None = None

    def summary(self) -> str:
        return f"{self.spec.strategy_id:<10} {self.verdict:<9} {self.metrics.summary()}"


def eliminate(
    metrics: Metrics,
    *,
    min_expectancy: float = 0.0,
    min_profit_factor: float = 1.2,
    max_drawdown_limit: float = 0.35,
    min_sample: int = MIN_SAMPLE,
) -> tuple[Verdict, list[str]]:
    """Step 3 of the Arena: remove the weak ones.

    An insufficient sample is **review**, not elimination. Discarding a strategy
    for lack of evidence is as wrong as promoting one; it simply has not been
    tested enough yet.
    """
    reasons: list[str] = []
    if metrics.insufficient or metrics.n_trades < min_sample:
        return Verdict.REVIEW, [f"insufficient sample ({metrics.n_trades} < {min_sample})"]

    if metrics.expectancy is not None and metrics.expectancy <= min_expectancy:
        reasons.append(f"expectancy ${metrics.expectancy:.2f} not positive")
    if metrics.profit_factor is not None and metrics.profit_factor < min_profit_factor:
        reasons.append(f"profit factor {metrics.profit_factor:.2f} below {min_profit_factor}")
    if metrics.max_drawdown is not None and metrics.max_drawdown > max_drawdown_limit:
        reasons.append(f"drawdown {metrics.max_drawdown:.0%} above {max_drawdown_limit:.0%}")
    if metrics.expectancy_ci and metrics.expectancy_ci[0] <= 0:
        reasons.append("expectancy interval includes zero")

    return (Verdict.ELIMINATE if reasons else Verdict.KEEP), reasons


# The guide's weights, unchanged.
RANK_WEIGHTS = {
    "performance": 0.30,
    "risk_adjusted": 0.25,
    "consistency": 0.20,
    "drawdown": 0.15,
    "robustness": 0.10,
}


def _normalise(values: list[float]) -> list[float]:
    """Scale to 0..1 across the field. An infinite value is the limit at that
    end -- +inf scores 1.0 and -inf 0.0 -- and the finite ones are scaled among
    themselves."""
    if not values:
        return []
    finite = [v for v in values if math.isfinite(v)]
    lo, hi = (min(finite), max(finite)) if finite else (0.0, 0.0)

    def one(v: float) -> float:
        if v == math.inf:
            return 1.0
        if v == -math.inf:
            return 0.0
        return 0.5 if hi == lo else (v - lo) / (hi - lo)

    return [one(v) for v in values]


def _risk_adjusted(metrics: Metrics) -> float:
    """The Sharpe to rank on. ``None`` from `compute_metrics` on a full sample
    means every trade returned the same P&L: the ratio is undefined, not zero,
    and its limit is +inf for a positive mean and -inf for a negative one.
    Reading it as 0.0 ranked the steadiest winner below a noisy one."""
    if metrics.sharpe is not None:
        return metrics.sharpe
    mean = metrics.expectancy or 0.0
    return math.inf if mean > 0 else -math.inf if mean < 0 else 0.0


def rank(
    evaluations: list[Evaluation],
    *,
    robustness: dict[str, float] | None = None,
    min_sample: int = MIN_SAMPLE,
) -> list[Evaluation]:
    """Step 5: score survivors on the guide's weights.

    Anything below the sample floor is excluded rather than ranked. A leaderboard
    that mixes a 200-trade record with an 8-trade record is worse than no
    leaderboard, because the eye goes to the top row.

    Anything `eliminate` removed is excluded too. Filtering on sample size alone
    scored a book that had just been eliminated for losing money and put it in
    the ranked prefix of the lab leaderboard; its row is still shown, unscored,
    with its verdict.
    """
    robustness = robustness or {}
    eligible = [
        e for e in evaluations
        if e.verdict is not Verdict.ELIMINATE
        and not e.metrics.insufficient and e.metrics.n_trades >= min_sample
    ]
    if not eligible:
        return []

    perf = _normalise([e.metrics.total_pnl for e in eligible])
    risk = _normalise([_risk_adjusted(e.metrics) for e in eligible])
    cons = _normalise([e.metrics.win_rate or 0.0 for e in eligible])
    # 0.0 is a measured drawdown -- equity that never fell -- and `or 1.0` read
    # it as a 100% one, the worst in the field. Only a missing figure takes 1.0.
    draw = _normalise([-(1.0 if e.metrics.max_drawdown is None
                         else e.metrics.max_drawdown) for e in eligible])
    robu = _normalise([robustness.get(e.spec.strategy_id, 0.5) for e in eligible])

    scored = []
    for i, e in enumerate(eligible):
        score = (
            perf[i] * RANK_WEIGHTS["performance"]
            + risk[i] * RANK_WEIGHTS["risk_adjusted"]
            + cons[i] * RANK_WEIGHTS["consistency"]
            + draw[i] * RANK_WEIGHTS["drawdown"]
            + robu[i] * RANK_WEIGHTS["robustness"]
        )
        scored.append(Evaluation(spec=e.spec, metrics=e.metrics, verdict=e.verdict,
                                 reasons=e.reasons, score=score))
    return sorted(scored, key=lambda e: -(e.score or 0.0))


def correlation(a: list[float], b: list[float]) -> float | None:
    """Pearson correlation, or ``None`` when it cannot be computed."""
    n = min(len(a), len(b))
    if n < 3:
        return None
    a, b = a[:n], b[:n]
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b, strict=True))
    da = sum((x - ma) ** 2 for x in a) ** 0.5
    db = sum((y - mb) ** 2 for y in b) ** 0.5
    if da == 0 or db == 0:
        return None
    return num / (da * db)


def diversity_check(
    returns_by_strategy: dict[str, list[float]], *, threshold: float = 0.8
) -> list[tuple[str, str, float]]:
    """Step 6: find finalists that are one strategy wearing several costumes.

    Returns highly correlated pairs. Five finalists that move together are not
    five strategies, and treating them as diversification is how a portfolio
    concentrates risk while believing it has spread it.
    """
    names = sorted(returns_by_strategy)
    pairs: list[tuple[str, str, float]] = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            c = correlation(returns_by_strategy[a], returns_by_strategy[b])
            if c is not None and c >= threshold:
                pairs.append((a, b, c))
    return sorted(pairs, key=lambda p: -p[2])
