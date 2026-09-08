"""Is the option expensive or cheap, relative to how much the stock actually moves?

This is the first question a premium *buyer* should ask and the one the bot was
not asking. Every other signal is about direction. This one is about whether the
trade is worth making at all, because a long option can be directionally right
and still lose when the move it needed was already in the price.

Measured on TSLA, 2026-09-04, spot $353.75, against 21-day realised volatility
of 43.1%:

| Expiry | Days | Implied | vs realised |
|---|---|---|---|
| 2026-09-04 | 0 | **62.5%** | **+19.4%** |
| 2026-09-09 | 5 | 34.3% | -8.8% |
| 2026-09-11 | 7 | 38.5% | -4.6% |
| 2026-09-18 | 14 | 39.1% | -4.0% |
| 2026-10-02 | 28 | 39.6% | -3.4% |

The zero-day contract carried a 19-point volatility premium while everything
from a week out was priced *below* recent realised movement. That is a large,
actionable difference, and it points the opposite way to intuition: the cheapest
contracts in dollars are the most expensive in volatility.

This matters especially here because the $150 per-contract cap pushes the
affordable set toward short-dated contracts, which is exactly where the premium
is richest.

**What this is not.** Trailing realised volatility does not predict future
realised volatility. Volatility clusters and mean-reverts, so this is a relative
value reading, not a forecast, and it is treated as a size-and-selection input
rather than a directional signal.
"""

from __future__ import annotations

import datetime as dt
import math
import statistics as st
from dataclasses import dataclass
from enum import StrEnum

from tbot.data.chain import ChainSnapshot

__all__ = [
    "Richness",
    "VolReading",
    "assess_volatility",
    "realised_vol",
]

TRADING_DAYS = 252

# A contract inside this band of realised volatility is fairly priced. Outside
# it, the difference is large enough to act on. Deliberately wide: the estimate
# on both sides is noisy, and a tight band would manufacture signals.
FAIR_BAND = 0.05


class Richness(StrEnum):
    """How the option is priced against how the stock has actually moved."""

    RICH = "rich"          # implied well above realised: a buyer overpays
    FAIR = "fair"
    CHEAP = "cheap"        # implied below realised: favourable for a buyer
    UNKNOWN = "unknown"    # not enough data to say, which is not "fair"


@dataclass(frozen=True, slots=True)
class VolReading:
    """Implied against realised for one expiry."""

    expiry: dt.date
    dte: int
    implied: float | None
    realised: float | None
    contracts: int

    @property
    def premium(self) -> float | None:
        """Volatility points the buyer pays over recent realised movement."""
        if self.implied is None or self.realised is None:
            return None
        return self.implied - self.realised

    @property
    def richness(self) -> Richness:
        p = self.premium
        if p is None:
            return Richness.UNKNOWN
        if p > FAIR_BAND:
            return Richness.RICH
        if p < -FAIR_BAND:
            return Richness.CHEAP
        return Richness.FAIR

    @property
    def buyer_factor(self) -> float:
        """Multiplier for a long-premium trade, bounded 0.70 to 1.10.

        Bounded because the input is a noisy relative-value estimate, not a
        measured edge. It may discourage or mildly encourage; it must never
        carry a trade on its own. ``UNKNOWN`` returns 1.0, the neutral value,
        because an absent reading is not evidence against the trade — the rule
        is that unknown is not zero.
        """
        r = self.richness
        if r is Richness.UNKNOWN or r is Richness.FAIR:
            return 1.0
        if r is Richness.CHEAP:
            return 1.10
        # Rich: scale the penalty with how rich, floored at 0.70.
        return max(0.70, 1.0 - (self.premium or 0.0))

    def describe(self) -> str:
        if self.implied is None:
            return f"{self.expiry} ({self.dte}d): no implied volatility"
        if self.realised is None:
            return f"{self.expiry} ({self.dte}d): implied {self.implied:.1%}, no realised baseline"
        return (f"{self.expiry} ({self.dte}d): implied {self.implied:.1%} vs realised "
                f"{self.realised:.1%}, {self.premium:+.1%} — {self.richness}")


def realised_vol(closes: list[float], window: int = 21) -> float | None:
    """Annualised close-to-close volatility over the trailing ``window`` bars.

    Returns ``None`` rather than a number when there is not enough history. A
    volatility computed from four observations is not a small sample, it is a
    different quantity, and reporting it as though it were the same is how a
    thin estimate becomes a confident trade.
    """
    if len(closes) < window + 1:
        return None
    rets = [
        math.log(closes[i] / closes[i - 1])
        for i in range(len(closes) - window, len(closes))
        if closes[i - 1] > 0 and closes[i] > 0
    ]
    if len(rets) < window // 2:
        return None
    return st.pstdev(rets) * math.sqrt(TRADING_DAYS)


def assess_volatility(
    snap: ChainSnapshot,
    asof: dt.date,
    *,
    daily_closes: list[float] | None = None,
    window: int = 21,
    near_spot: float = 0.02,
    max_dte: int = 45,
) -> dict[dt.date, VolReading]:
    """Implied against realised, per expiry.

    Implied volatility is taken from contracts within ``near_spot`` of the money,
    because that is where the surface is best behaved and where the number a
    buyer actually pays lives. The median is used rather than the mean so one
    stale wing quote cannot move the reading.
    """
    rv = realised_vol(daily_closes or [], window)
    buckets: dict[dt.date, list[float]] = {}
    for q in snap.quotable():
        if not q.is_standard or q.iv is None or q.iv <= 0:
            continue
        if not snap.spot or abs(q.strike - snap.spot) / snap.spot > near_spot:
            continue
        dte = (q.expiry - asof).days
        if dte < 0 or dte > max_dte:
            continue
        buckets.setdefault(q.expiry, []).append(q.iv)

    return {
        e: VolReading(expiry=e, dte=(e - asof).days,
                      implied=st.median(ivs), realised=rv, contracts=len(ivs))
        for e, ivs in sorted(buckets.items())
    }
