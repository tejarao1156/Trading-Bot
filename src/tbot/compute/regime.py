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

import datetime as dt
from dataclasses import dataclass, field
from enum import StrEnum

from tbot.compute.indicators import MacdResult, macd, rsi
from tbot.data.bars import BarSeries

__all__ = ["MAX_MISSED_BARS", "Extension", "Momentum", "Regime", "read_regime"]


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
    source: str | None = None
    """Which feed the bars came from, e.g. ``"webull, real time"``; ``None`` when
    the caller did not say. Carried on every reading -- the unreadable ones too,
    since a chart that cannot be read is exactly when an operator asks whose bars
    they were -- and shown by :meth:`describe`. It never enters a threshold."""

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

        Overbought continuing higher was the only rule to clear its interval,
        and it did not survive out of sample.

        **There is no "down" leg, and there never should have been.** Falling
        momentum with an oversold RSI used to read "down", justified by the row
        that says buying oversold measured *inverse* at a 40% up-rate against a
        50% base. That is the ``RSI < 25, 5m, overlapping`` row: n=140 with
        overlapping windows, which is exactly the sample the method above
        discards, because overlapping windows count one move many times and its
        n is not the n it claims. The oversold row that survives the method says
        the opposite — 56.0% up over 50 independent observations against a 48.7%
        base — so the chart was declaring a direction its own measurement
        contradicts, and `conviction.chart_path` turned that into a put at up to
        0.90 strength. Nothing adapts below its sample floor, and nothing at all
        trades on the sample the study threw away.

        `factor()` still penalises a "down" view arriving from the news path on
        an oversold, falling chart. Judging a direction and originating one are
        different jobs, and only the second was unsupported.

        **What the missing leg costs, which was never written down.** Two of
        the three evidence paths take their direction from here and from
        nothing else -- `marketview.structural_reading` returns None without
        one, and `marketview.chart_only_reading` does too -- so both are
        structurally long-only. An up view has three routes to the act
        threshold; a down view has exactly one, a clustered headline above the
        0.40 news floor carrying bearish polarity. docs/gaps.md 6 records "six
        trades, **every one a call**, no put has ever been bought" and concludes
        that "cannot be bought or coded -- only traded". Two thirds of it *is*
        coded, and a record collected this way cannot contain the falling tape
        the readiness gate would otherwise treat it as evidence about.

        That is a reason to record the conditioning, not a reason to invent the
        leg: `decision.score_contract` writes "this is an up-chart observation
        and not a two-sided one" onto every signal a chart read carried, and
        `test_the_chart_can_only_ever_originate_an_up_view_and_the_record_must_say_so`
        fails the build if either half stops being true. A down leg arrives
        when a measurement supports one and not before.

        **Where that line can be read, precisely.** It goes into
        `ContractSignal.reasons`, which `/api/signals` serves whole
        (web/api.py:2620) and which nothing else consumes: `renderSignals` in
        web/static/index.html does not touch `reasons` -- the word does not
        appear in that file -- and no writer under learning/ or risk/ persists
        it. So the conditioning is inspectable over the API and invisible on
        the page, and an operator reading the dashboard alone will not see it.
        That is a gap in the dashboard, recorded here as one; it is not a claim
        that the page shows it.

        So this is deliberately weak evidence, and the honest statement is that
        **the chart has no measured standalone edge here**. It supplies a
        direction only where momentum and extension agree on the one measured
        side, it is capped well below the news path wherever it is used, and
        every outcome is recorded so the learning loop can confirm or kill it.
        Full details in `docs/research/indicator-edge-measured.md`.
        """
        if not self.is_known:
            return "unclear"
        if self.momentum is Momentum.RISING and self.extension is Extension.OVERBOUGHT:
            return "up"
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
            # The reason, not a guess at it. There are two ways to be unreadable
            # -- too few bars and bars too far behind -- and an operator staring
            # at "not enough bars" while the feed is frozen is being told the
            # wrong thing about which fault to chase.
            return ("chart unreadable: " + (self.notes[0] if self.notes
                                            else "not enough bars")
                    + self._from())
        r = f"RSI {self.rsi:.0f}" if self.rsi is not None else "RSI n/a"
        return (
            f"{r} ({self.extension}), momentum {self.momentum}"
            + (f", just crossed {self.just_crossed}" if self.just_crossed else "")
            + f", from {self.bars_used} five-minute bars"
            + self._from()
        )

    def _from(self) -> str:
        return f" ({self.source})" if self.source else ""


MIN_BARS = 200
"""Five-minute bars needed before the chart is read at all.

Above the 180-bar warm-up, so a published value has some history behind it, and
below the 235 the permitted source returns after a holiday Monday. It was 260,
which is more than that source can supply on a short week -- so the chart went
silent for whole sessions and said "not enough bars", which reads exactly like a
data outage and was actually a constant.
"""


MAX_MISSED_BARS = 3
"""Regular-session bars that may be missing before the chart reads as absent.

Three, which is the 900 seconds the trading loop already allows its bar cache,
expressed in the units that actually matter. The loop's own bound measures the
*fetch*, so a vendor that answers 200 with a window that has stopped advancing
reads as perfectly fresh; this one measures the newest bar against the exchange
calendar, so a stall is visible whether or not the request succeeded.

Absent rather than stale, deliberately: the conviction model treats an absent
chart as no evidence and a stale one as evidence, and a confident number
computed from old bars is worse than no number.
"""


def read_regime(
    series: BarSeries,
    *,
    now: dt.datetime | None = None,
    rsi_period: int = 14,
    oversold: float = 30.0,
    overbought: float = 70.0,
    flat_band: float = 0.02,
    source: str | None = None,
) -> Regime:
    """Read the chart. Returns an explicitly unknown regime when it cannot.

    ``now`` is the clock the chart is read against, defaulting to the current
    instant. It decides two things that a pure function of the series cannot:
    which bar has finished forming, and whether the series is still describing
    this market.

    ``source`` names the feed the series came from and is stamped on the result,
    unreadable ones included. It is a label only: no threshold reads it.
    """
    now = now or dt.datetime.now(dt.UTC)

    # The newest row of a live 5D window is a partial bar: the permitted source
    # re-fetches while the market is open, so its high, low and close are still
    # moving. Signals fire on a bar's close and fill on the next, and reading
    # the forming bar is a same-bar fill wearing a different hat -- the value it
    # produces is not the value that bar will end on. `shift_for_execution`
    # exists to prevent exactly this and had no caller anywhere in the tree.
    regular = series.regular_session().closed_only(now)

    # Bar time, not fetch time. A cached series whose vendor stopped advancing
    # answers every request with a 200, so the loop's fetch-age bound reads
    # fresh while the bars are hours behind. Elapsed session time, so this does
    # not fire overnight or at a weekend, when nothing was due to print.
    missed = regular.missed_bars(now)
    if missed > MAX_MISSED_BARS:
        return Regime(
            momentum=Momentum.UNKNOWN, extension=Extension.UNKNOWN,
            rsi=None, macd_line=None, macd_signal=None, macd_histogram=None,
            bars_used=len(regular),
            notes=[f"{missed} five-minute bars missing since the newest one; "
                   f"the chart is absent rather than stale"],
            source=source,
        )

    # Gap-adjusted, because `regular_session()` alone leaves the overnight move
    # sitting in the series as a single five-minute bar. See
    # `BarSeries.gap_adjusted`: the largest boundary measured on the live feed
    # was -3.77% against a median real bar of 0.104%, and both indicators here
    # are recursive, so it propagates.
    #
    # The adjustment is anchored on the newest bar, so `spot`-like reads of the
    # last close are unaffected -- but nothing in this function takes a price
    # from the series anyway. It differences it.
    regular = regular.gap_adjusted()
    closes = regular.closes()
    if len(closes) < MIN_BARS:
        return Regime(
            momentum=Momentum.UNKNOWN, extension=Extension.UNKNOWN,
            rsi=None, macd_line=None, macd_signal=None, macd_histogram=None,
            bars_used=len(closes),
            # The gate's own constant, so the explanation cannot drift from
            # the threshold again: this said 250 while the gate was 200.
            notes=[f"only {len(closes)} bars; the chart needs {MIN_BARS} "
                   f"for the recursive indicators to converge"],
            source=source,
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
        source=source,
    )
