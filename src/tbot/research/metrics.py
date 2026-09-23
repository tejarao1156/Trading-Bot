"""Performance metrics, computed honestly.

Two rules run through every function here:

* **Refuse below the sample floor.** A win rate from eight trades is noise. Every
  statistic reports its sample size, and anything under the floor returns
  ``None`` with a reason rather than a number that will be quoted later as if it
  meant something (EC-49, EC-116).
* **A point estimate without an interval is misleading.** Hit rates carry Wilson
  intervals and expectancy carries a bootstrap interval, because the whole
  difficulty of this project is telling a real edge from a lucky run.
"""

from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass

__all__ = [
    "MIN_SAMPLE",
    "Metrics",
    "TradeResult",
    "compute_metrics",
    "max_drawdown",
    "wilson_interval",
]

# Below this, no statistic is published. Chosen because separating a 55% hit
# rate from 50% needs far more than a handful of trades, and this project
# generates one to two trades a day.
MIN_SAMPLE = 30


@dataclass(frozen=True, slots=True)
class TradeResult:
    """One closed round trip, net of every cost."""

    pnl: float                 # dollars, after fees and spread
    gross_pnl: float           # before costs, for attribution
    friction: float
    fees: float
    held_s: float
    provenance: str = "M"      # R recorded, Q quoted EOD, T trade bars, M modelled

    @property
    def is_win(self) -> bool:
        return self.pnl > 0


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval for a proportion.

    Used rather than the normal approximation because at these sample sizes the
    normal interval is wrong, and can even extend below zero.
    """
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def max_drawdown(equity: list[float]) -> float:
    """Largest peak-to-trough decline, as a positive fraction."""
    if not equity:
        return 0.0
    peak = equity[0]
    worst = 0.0
    for value in equity:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst


@dataclass(frozen=True, slots=True)
class Metrics:
    """A strategy's record. ``None`` means the sample was too small to say."""

    n_trades: int
    provenance: str
    insufficient: bool
    reason: str = ""
    total_pnl: float = 0.0
    gross_pnl: float = 0.0
    total_friction: float = 0.0
    total_fees: float = 0.0
    win_rate: float | None = None
    win_rate_ci: tuple[float, float] | None = None
    expectancy: float | None = None
    expectancy_ci: tuple[float, float] | None = None
    profit_factor: float | None = None
    sharpe: float | None = None
    max_drawdown: float | None = None
    avg_win: float | None = None
    avg_loss: float | None = None

    @property
    def cost_share(self) -> float | None:
        """What fraction of gross profit was consumed by trading costs.

        The headline number for this project: measured friction runs 15% to 46%
        of a $100 target, so this is where an apparent edge disappears.
        """
        if self.gross_pnl == 0:
            return None
        return (self.total_friction + self.total_fees) / abs(self.gross_pnl)

    def summary(self) -> str:
        if self.insufficient:
            return f"n={self.n_trades} INSUFFICIENT ({self.reason})"
        lo, hi = self.win_rate_ci
        # A record with no losing trade has no profit factor to divide out, and
        # formatting that `None` as a number raised on exactly the record that
        # looks best. Undefined prints as undefined.
        pf = "n/a" if self.profit_factor is None else f"{self.profit_factor:.2f}"
        dd = "n/a" if self.max_drawdown is None else f"{self.max_drawdown:.1%}"
        return (
            f"n={self.n_trades} [{self.provenance}] "
            f"pnl=${self.total_pnl:,.0f} "
            f"win={self.win_rate:.0%} ({lo:.0%}-{hi:.0%}) "
            f"exp=${self.expectancy:,.2f} "
            f"pf={pf} "
            f"dd={dd}"
        )


def compute_metrics(
    trades: list[TradeResult],
    *,
    min_sample: int = MIN_SAMPLE,
    starting_equity: float = 2000.0,
    bootstrap: int = 1000,
    seed: int = 7,
) -> Metrics:
    """Summarise a set of closed trades.

    Provenance is taken from the trades and **never blended**: a set mixing
    modelled and recorded prices is reported at the weakest tier present, so a
    headline metric can never be flattered by synthetic fills (EC-48).
    """
    n = len(trades)
    tiers = {t.provenance for t in trades}
    # Weakest tier wins: M is weaker than T, which is weaker than Q and R.
    order = ["M", "T", "Q", "R"]
    provenance = min(tiers, key=lambda t: order.index(t) if t in order else 0) if tiers else "M"

    if n < min_sample:
        return Metrics(
            n_trades=n, provenance=provenance, insufficient=True,
            reason=f"{n} trades is below the floor of {min_sample}",
            total_pnl=sum(t.pnl for t in trades),
            gross_pnl=sum(t.gross_pnl for t in trades),
            total_friction=sum(t.friction for t in trades),
            total_fees=sum(t.fees for t in trades),
        )

    pnls = [t.pnl for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]

    equity = [starting_equity]
    for p in pnls:
        equity.append(equity[-1] + p)

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    rng = random.Random(seed)
    means = []
    for _ in range(bootstrap):
        sample = [pnls[rng.randrange(n)] for _ in range(n)]
        means.append(sum(sample) / n)
    means.sort()
    ci = (means[int(0.025 * bootstrap)], means[int(0.975 * bootstrap) - 1])

    sd = statistics.pstdev(pnls) if n > 1 else 0.0
    sharpe = (statistics.fmean(pnls) / sd * math.sqrt(252)) if sd > 0 else None

    return Metrics(
        n_trades=n,
        provenance=provenance,
        insufficient=False,
        total_pnl=sum(pnls),
        gross_pnl=sum(t.gross_pnl for t in trades),
        total_friction=sum(t.friction for t in trades),
        total_fees=sum(t.fees for t in trades),
        win_rate=len(wins) / n,
        win_rate_ci=wilson_interval(len(wins), n),
        expectancy=statistics.fmean(pnls),
        expectancy_ci=ci,
        profit_factor=(gross_win / gross_loss) if gross_loss > 0 else None,
        sharpe=sharpe,
        max_drawdown=max_drawdown(equity),
        avg_win=statistics.fmean(wins) if wins else None,
        avg_loss=statistics.fmean(losses) if losses else None,
    )
