"""Technical regime: what the 5-minute chart says, used as a filter.

Indicators are **not** entries here, and the reason is evidence rather than
taste. Marshall, Cahan and Cahan tested 7,846 technical rules on 5-minute data
and none survived data-snooping correction once costs were included; Sullivan,
Timmermann and White and Bajgrowicz and Scaillet reached the same conclusion on
daily data. A bot that entered on a relative-strength threshold would be trading
a documented non-edge.

What they are good for is **agreement**. A news signal pointing up while momentum
is falling and the stock is already extended is a worse trade than the same news
with the chart behind it. So the regime produces a multiplier on confidence,
bounded tightly in both directions, and never a signal of its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from tbot.compute.indicators import MacdResult, macd, rsi
from tbot.data.bars import BarSeries

__all__ = ["Extension", "Momentum", "Regime", "read_regime"]


class Momentum(StrEnum):
    RISING = "rising"
    FALLING = "falling"
    FLAT = "flat"
    UNKNOWN = "unknown"


class Extension(StrEnum):
    OVERSOLD = "oversold"
    OVERBOUGHT = "overbought"
    NEUTRAL = "neutral"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class Regime:
    """The chart's current state, and what it does to a directional view."""

    momentum: Momentum
    extension: Extension
    rsi: float | None
    macd_line: float | None
    macd_signal: float | None
    macd_histogram: float | None
    bars_used: int
    just_crossed: str | None = None      # "up" | "down" | None
    notes: list[str] = field(default_factory=list)

    @property
    def is_known(self) -> bool:
        return self.momentum is not Momentum.UNKNOWN

    @property
    def direction(self) -> str:
        """A directional read from the chart, or ``"unclear"``.

        **Momentum, not mean reversion**, and that ordering is measured rather
        than chosen. Over 4,626 five-minute bars (85 days) and 5,085 hourly bars
        (3 years), signalling on a bar's close and measuring from the next
        bar's open, with overlapping windows removed:

        | Rule | Independent n | Up-rate | Base |
        |---|---|---|---|
        | RSI > 70, 5m, 12 bars ahead | 52 | **67.3%** | 48.7% |
        | RSI < 30, 5m, 12 bars ahead | 50 | 56.0% | 48.7% |
        | RSI < 25, 5m, overlapping | 140 | **40.0%** | 50.2% |
        | MACD histogram crosses up, 5m | 136 | 42.6% | 48.7% |
        | MACD histogram crosses up, 1h | 160 | 48.1% | 50.9% |

        Buying oversold — the textbook reading — measured *inverse* on
        five-minute bars, at a 40% up-rate against a 50% base. Overbought
        continuing higher was the only rule to clear its interval, and it did
        not survive out of sample.

        So this is deliberately weak evidence, and the honest statement is that
        **the chart has no measured standalone edge here**. It is allowed to
        supply a direction only when momentum and extension agree, it is capped
        well below the news path wherever it is used, and every outcome is
        recorded so the learning loop can confirm or kill it. Full details in
        `docs/research/indicator-edge-measured.md`.
        """
        if not self.is_known:
            return "unclear"
        if self.momentum is Momentum.RISING and self.extension is Extension.OVERBOUGHT:
            return "up"
        if self.momentum is Momentum.FALLING and self.extension is Extension.OVERSOLD:
            return "down"
        return "unclear"

    def factor(self, direction: str) -> tuple[float, str]:
        """A multiplier on confidence, between 0.75 and 1.10.

        Bounded hard in both directions. The chart cannot rescue a weak signal
        and must not be able to veto a strong one, because on this evidence it
        is a tiebreaker rather than a forecast.
        """
        if not self.is_known:
            return 1.0, "not enough bars to read the chart"
        if direction not in ("up", "down"):
            return 1.0, "no direction to check the chart against"

        agrees = (
            (direction == "up" and self.momentum is Momentum.RISING)
            or (direction == "down" and self.momentum is Momentum.FALLING)
        )
        against = (
            (direction == "up" and self.momentum is Momentum.FALLING)
            or (direction == "down" and self.momentum is Momentum.RISING)
        )

        # Buying into an already-extended move is the case the chart is best at
        # flagging, so it carries the larger penalty.
        stretched = (
            (direction == "up" and self.extension is Extension.OVERBOUGHT)
            or (direction == "down" and self.extension is Extension.OVERSOLD)
        )

        if stretched and against:
            return 0.75, (
                f"chart is against it: momentum {self.momentum} and already "
                f"{self.extension}"
            )
        if stretched:
            return 0.85, f"already {self.extension}, so the move may be late"
        if against:
            return 0.88, f"momentum is {self.momentum}, against a {direction} view"
        if agrees and self.just_crossed == ("up" if direction == "up" else "down"):
            return 1.10, f"momentum just turned {self.momentum} in the same direction"
        if agrees:
            return 1.05, f"momentum is {self.momentum}, with the view"
        return 1.0, "chart is neutral on this"

    def describe(self) -> str:
        if not self.is_known:
            return "chart unreadable: not enough bars"
        r = f"RSI {self.rsi:.0f}" if self.rsi is not None else "RSI n/a"
        return (
            f"{r} ({self.extension}), momentum {self.momentum}"
            + (f", just crossed {self.just_crossed}" if self.just_crossed else "")
            + f", from {self.bars_used} five-minute bars"
        )


MIN_BARS = 200
"""Five-minute bars needed before the chart is read at all.

Above the 180-bar warm-up, so a published value has some history behind it, and
below the 235 the permitted source returns after a holiday Monday. It was 260,
which is more than that source can supply on a short week -- so the chart went
silent for whole sessions and said "not enough bars", which reads exactly like a
data outage and was actually a constant.
"""


def read_regime(
    series: BarSeries,
    *,
    rsi_period: int = 14,
    oversold: float = 30.0,
    overbought: float = 70.0,
    flat_band: float = 0.02,
) -> Regime:
    """Read the chart. Returns an explicitly unknown regime when it cannot."""
    # Gap-adjusted, because `regular_session()` alone leaves the overnight move
    # sitting in the series as a single five-minute bar. See
    # `BarSeries.gap_adjusted`: the largest boundary measured on the live feed
    # was -3.77% against a median real bar of 0.104%, and both indicators here
    # are recursive, so it propagates.
    #
    # The adjustment is anchored on the newest bar, so `spot`-like reads of the
    # last close are unaffected -- but nothing in this function takes a price
    # from the series anyway. It differences it.
    regular = series.regular_session().gap_adjusted()
    closes = regular.closes()
    if len(closes) < MIN_BARS:
        return Regime(
            momentum=Momentum.UNKNOWN, extension=Extension.UNKNOWN,
            rsi=None, macd_line=None, macd_signal=None, macd_histogram=None,
            bars_used=len(closes),
            notes=[f"only {len(closes)} bars; recursive indicators need 250 to converge"],
        )

    r_values = rsi(closes, rsi_period)
    m: MacdResult = macd(closes)
    latest_rsi = next((v for v in reversed(r_values) if v is not None), None)
    hist = next((v for v in reversed(m.histogram) if v is not None), None)
    line = next((v for v in reversed(m.macd) if v is not None), None)
    signal = next((v for v in reversed(m.signal) if v is not None), None)

    extension = Extension.NEUTRAL
    if latest_rsi is not None:
        if latest_rsi <= oversold:
            extension = Extension.OVERSOLD
        elif latest_rsi >= overbought:
            extension = Extension.OVERBOUGHT

    momentum = Momentum.FLAT
    if hist is not None:
        if hist > flat_band:
            momentum = Momentum.RISING
        elif hist < -flat_band:
            momentum = Momentum.FALLING

    crossed = None
    last = len(m.histogram) - 1
    if m.crossed_up(last):
        crossed = "up"
    elif m.crossed_down(last):
        crossed = "down"

    return Regime(
        momentum=momentum, extension=extension,
        rsi=round(latest_rsi, 2) if latest_rsi is not None else None,
        macd_line=round(line, 4) if line is not None else None,
        macd_signal=round(signal, 4) if signal is not None else None,
        macd_histogram=round(hist, 4) if hist is not None else None,
        bars_used=len(closes),
        just_crossed=crossed,
    )
