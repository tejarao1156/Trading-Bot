"""Technical indicators, computed to the standard Wilder/TA-Lib conventions.

These are **filters, not entries**. The literature is clear that intraday moving
average and relative-strength rule grids do not survive data-snooping correction
once costs are included, so nothing here is treated as a signal on its own. The
value is conditional: an indicator state combined with an event class, measured
out of sample.

Two conventions matter enough to state explicitly, because a silent difference
would corrupt five years of labels (EC-56):

* **Relative strength index uses Wilder smoothing**, seeded with a simple mean of
  the first ``period`` changes. Some libraries seed differently and diverge for
  hundreds of bars.
* **Warm-up is enforced, not assumed.** Values before ``min_periods`` are
  ``None`` rather than a partially converged number that looks usable.
"""

from __future__ import annotations

from dataclasses import dataclass

__all__ = [
    "MACD_WARMUP",
    "RSI_WARMUP",
    "MacdResult",
    "ema",
    "macd",
    "rsi",
    "shift_for_execution",
]

# Recursive indicators need a burn-in before they agree across implementations.
# These are the bar counts below which a value is not published.
#
# 180, not the 250 this started at, and the difference is measured rather than
# argued. Feeding progressively fewer of the same 235 live five-minute bars and
# comparing the final value against the full series:
#
#     bars fed    RSI        diff        MACD histogram   diff
#     235         74.6441    -           0.384458         -
#     200         74.6441    0.00000     0.384458         0.000000
#     180         74.6441    0.00001     0.384451         0.000007
#     150         74.6440    0.00014     0.384511         0.000053
#     120         74.6454    0.00129     0.384585         0.000127
#
# Convergence is complete by 180 and the residual at 120 is 0.0013 of an RSI
# point, against thresholds set at 70 and 30. So 250 bought nothing.
#
# It cost a great deal, though. The permitted intraday source offers a five-day
# window at most, which is 390 bars on a normal week and **235 after a holiday
# Monday**. At 250 the chart therefore went unavailable for the whole session on
# exactly the days the window was short -- reported honestly as "not enough bars
# to read the chart", and indistinguishable from a data outage. On 2026-09-08
# RSI was 74.6, above its threshold, and the chart could not say so.
RSI_WARMUP = 180
MACD_WARMUP = 180


def ema(values: list[float], period: int) -> list[float | None]:
    """Exponential moving average, seeded with a simple mean of the first window."""
    if period <= 0:
        raise ValueError("period must be positive")
    out: list[float | None] = [None] * len(values)
    if len(values) < period:
        return out
    k = 2.0 / (period + 1.0)
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1.0 - k)
        out[i] = prev
    return out


def rsi(values: list[float], period: int = 14, warmup: int = RSI_WARMUP) -> list[float | None]:
    """Relative strength index with Wilder smoothing.

    Values before ``warmup`` bars are ``None``: a recursive average has not
    converged, and publishing a half-converged number invites a backtest to
    trade on an artefact.
    """
    n = len(values)
    out: list[float | None] = [None] * n
    if n <= period:
        return out

    gains = losses = 0.0
    for i in range(1, period + 1):
        change = values[i] - values[i - 1]
        gains += max(change, 0.0)
        losses += max(-change, 0.0)
    avg_gain = gains / period
    avg_loss = losses / period

    def _value(g: float, loss: float) -> float:
        if loss == 0:
            return 100.0
        rs = g / loss
        return 100.0 - (100.0 / (1.0 + rs))

    if period >= warmup:
        out[period] = _value(avg_gain, avg_loss)

    for i in range(period + 1, n):
        change = values[i] - values[i - 1]
        avg_gain = (avg_gain * (period - 1) + max(change, 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + max(-change, 0.0)) / period
        if i >= warmup:
            out[i] = _value(avg_gain, avg_loss)
    return out


@dataclass(frozen=True, slots=True)
class MacdResult:
    macd: list[float | None]
    signal: list[float | None]
    histogram: list[float | None]

    def crossed_up(self, i: int) -> bool:
        """Signal-line cross from below, evaluated on closed bars only."""
        if i < 1:
            return False
        a, b = self.histogram[i - 1], self.histogram[i]
        return a is not None and b is not None and a <= 0 < b

    def crossed_down(self, i: int) -> bool:
        if i < 1:
            return False
        a, b = self.histogram[i - 1], self.histogram[i]
        return a is not None and b is not None and a >= 0 > b


def macd(
    values: list[float],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
    warmup: int = MACD_WARMUP,
) -> MacdResult:
    """Moving average convergence divergence (12, 26, 9 by default)."""
    if fast >= slow:
        raise ValueError("fast period must be shorter than slow")
    n = len(values)
    fast_e = ema(values, fast)
    slow_e = ema(values, slow)
    line: list[float | None] = [
        (f - s) if (f is not None and s is not None) else None
        for f, s in zip(fast_e, slow_e, strict=True)
    ]

    defined = [(i, v) for i, v in enumerate(line) if v is not None]
    sig: list[float | None] = [None] * n
    hist: list[float | None] = [None] * n
    if len(defined) >= signal:
        idxs = [i for i, _ in defined]
        vals = [v for _, v in defined]
        sig_vals = ema(vals, signal)
        for pos, i in enumerate(idxs):
            if sig_vals[pos] is not None:
                sig[i] = sig_vals[pos]
                hist[i] = line[i] - sig_vals[pos]

    for i in range(min(warmup, n)):
        line[i] = sig[i] = hist[i] = None
    return MacdResult(macd=line, signal=sig, histogram=hist)


def shift_for_execution(signals: list[bool]) -> list[bool]:
    """Move every signal one bar forward.

    A signal computed on a bar's close cannot be executed at that same close.
    Filling on the signal bar is the single most common way a backtest
    manufactures returns that do not exist (EC-41).

    The output has exactly one flag per input bar. An empty series returns an
    empty list: `[False, *[][:-1]]` is `[False]`, a bar that does not exist.
    """
    return [False, *signals[:-1]] if signals else []
