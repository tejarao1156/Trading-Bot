"""The direction generators the lab's books compete on, and their mirrors.

Until now the three books differed only in *economics* — tenor, cost cap, hold,
target — while every one of them expressed the same direction, taken from the
desk's own conviction model. That answers "which contract should this thesis
buy" and cannot answer "is this thesis worth anything", because there was only
ever one thesis in the room.

Each function here turns one :class:`MarketView` into a
:class:`ConfidenceReading` or ``None``. ``None`` means *this strategy has no
view right now*, which is a valid and frequent answer; it is never a neutral
default, and a book with no view opens nothing rather than opening something at
a floor confidence.

**Every rule below is a hypothesis, not an edge.** The repository's own
measurement over 4,626 five-minute and 5,085 hourly bars found that of 42
indicator rules, exactly one survived once overlapping windows were removed —
which is what chance alone predicts at that count. These are written down so
they can be graded and killed, and the readiness gate is what decides. See
``docs/research/indicator-edge-measured.md``.

**What adding them costs, stated rather than hidden.** Every configuration
enters the trial registry, and the benchmark an observed Sharpe must beat grows
with the count: Bailey et al. give the expected *maximum* in-sample Sharpe from
N worthless strategies, and it rises monotonically in N. Ten more books make
every book's bar higher, including the control's. That is the correct trade —
a strategy that is never run is never falsified — but it is a trade, and the
leaderboard reports N beside every result so the reader can apply it.

**On inversion.** ``invert`` expresses the opposite side at the same confidence
and through the same gate, so a book and its mirror trade on exactly the same
cycles in opposite directions. It is the direct test of "if it reliably loses,
do the opposite" — and the answer is not free. Both sides pay the spread and
both sides pay theta, so a strategy and its mirror can, and usually do, both
lose: measured on this chain a round trip costs 2.8% of premium, so the mirror
of a book losing 2% is not a book making 2%, it is a book losing about 0.8%.
Inversion is only worth taking when the parent's loss is larger than the round
trip that produced it, and that is exactly what the gate measures.
"""

from __future__ import annotations

import dataclasses

from tbot.compute.confidence import ConfidenceReading, explain
from tbot.compute.gex import GammaRegime
from tbot.compute.marketview import MarketView, chart_only_reading

__all__ = [
    "SIGNALS",
    "invert_reading",
    "opposite",
    "reading_for",
]

# A floor, not a forecast. The contract-level scoring in `score_contract` does
# the real work; these paths supply a direction and the weakest confidence that
# can still reach the book's threshold once the quality terms have multiplied.
_FLOOR = 0.20


def opposite(direction: str) -> str:
    """The other side, and ``"unclear"`` stays unclear.

    An inverted book must never manufacture a view where the parent had none.
    Mapping "unclear" onto a side would give the mirror trades the original
    never took, and the two would stop being comparable.
    """
    return {"up": "down", "down": "up"}.get(direction, "unclear")


def invert_reading(reading: ConfidenceReading | None) -> ConfidenceReading | None:
    """The same conviction, the other side.

    Confidence, band and action are carried over untouched on purpose. The
    mirror is a test of the *direction*, so anything else that differed would
    make the comparison read on two variables at once.
    """
    if reading is None:
        return None
    flipped = opposite(reading.direction)
    if flipped == "unclear":
        return None
    return dataclasses.replace(
        reading, direction=flipped,
        reasons=[*reading.reasons,
                 f"inverted: the parent read {reading.direction}"],
    )


# ------------------------------------------------------------------ signals
def conviction(view: MarketView) -> ConfidenceReading | None:
    """The desk's own reading: a corroborated story, else structure, else chart.

    The control. Every other book is measured against this one, so it must be
    the live path unchanged rather than a reimplementation of it.
    """
    return view.reading


def momentum(view: MarketView) -> ConfidenceReading | None:
    """The chart alone, with momentum and extension agreeing.

    `Regime.direction` is strict — rising *and* overbought, or falling *and*
    oversold — so an ordinary session produces nothing here. That is the point:
    measured live at RSI 50.9 the chart says "unclear", and a book that traded
    on that would be trading on noise with a number attached.

    Hypothesis: an extended move that is still extending continues far enough,
    often enough, to pay for the spread. The one rule that cleared its interval
    in the repository's own measurement was RSI > 70 continuing higher, at 67.3%
    over 52 independent observations against a 48.7% base — and it did not
    survive out of sample, which is why this is a book and not a change to the
    desk.
    """
    return chart_only_reading(view.chart, view.accuracy)


def mean_reversion(view: MarketView) -> ConfidenceReading | None:
    """The textbook playbook: buy oversold, sell overbought.

    RSI at or below 30 reads up; at or above 70 reads down. This is deliberately
    the **opposite** of what :func:`momentum` expresses, and deliberately the
    opposite of what this repository measured: buying oversold came back at a
    40.0% up-rate over 140 five-minute observations against a 50.2% base.

    It is here because that measurement is the argument for running it as an
    experiment rather than the argument for asserting it. The classic rule is
    what most published playbooks teach; if it loses on this symbol the way the
    bar study says it should, the inverted book beside it is the one that
    profits, and either way the run produces a graded answer rather than a
    remembered one.
    """
    chart = view.chart
    if chart is None or not getattr(chart, "is_known", False):
        return None
    r = getattr(chart, "rsi", None)
    if r is None:
        return None
    if r <= 30.0:
        direction = "up"
    elif r >= 70.0:
        direction = "down"
    else:
        return None
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    return explain(_FLOOR, direction=direction, timing="unscheduled",
                   components={}, sources=[f"RSI {r:.0f}"], data=view.accuracy)


def macd_cross(view: MarketView) -> ConfidenceReading | None:
    """A fresh MACD histogram crossover, in the direction of the cross.

    `Regime.just_crossed` is the bar the sign changed on, so this fires on the
    event rather than on the state — a distinction the bar study cared about,
    since a rule that fires every bar the histogram is positive is not the same
    rule as one that fires when it turns.

    Hypothesis: the turn marks the start of a leg long enough to pay for the
    spread. Measured against it: histogram crossing up came back at 42.6% over
    136 five-minute observations and 48.1% over 160 hourly, against bases of
    48.7% and 50.9%. Both are below their base, which is an argument for the
    mirror rather than for the rule, and the mirror is running beside it.
    """
    chart = view.chart
    if chart is None or not getattr(chart, "is_known", False):
        return None
    crossed = getattr(chart, "just_crossed", None)
    if crossed not in ("up", "down"):
        return None
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    return explain(_FLOOR, direction=crossed, timing="unscheduled",
                   components={}, sources=["MACD crossover"], data=view.accuracy)


def negative_gamma(view: MarketView) -> ConfidenceReading | None:
    """The chart's direction, taken only while dealers are short gamma.

    Below the zero-gamma level dealer hedging runs *with* the move — selling
    into weakness, buying into strength — so a directional read has the flow
    behind it. Above it hedging runs against the move and price is pinned, which
    is where a momentum book should be quiet.

    So this is not a separate direction: it is :func:`momentum` with a regime
    filter, and the pair measures whether the filter is worth anything. If the
    two books converge to the same numbers the filter is noise; if the filtered
    one is better, the flip is doing work.

    Refuses when the gamma read has no flip level or the profile covers too
    little of the book to locate one. An unknown flip is unknown, never
    "assume positive".
    """
    gamma = view.gamma
    if gamma is None or gamma.flip is None:
        return None
    if gamma.regime is not GammaRegime.NEGATIVE:
        return None
    return chart_only_reading(view.chart, view.accuracy)


SIGNALS = {
    "conviction": conviction,
    "momentum": momentum,
    "mean_reversion": mean_reversion,
    "macd_cross": macd_cross,
    "negative_gamma": negative_gamma,
}
"""Every direction generator a book may name, by name.

A registry rather than a chain of ``if``s so that a book's ``signal`` is data,
which is what lets the specification be written down, registered as a trial and
compared. A name absent from here is a configuration error and raises: silently
falling back to the control would mean a book reporting results for a strategy
it never ran.
"""


def reading_for(view: MarketView, signal: str, *,
                invert: bool = False) -> ConfidenceReading | None:
    """One book's direction for this cycle, mirrored if the book is a mirror."""
    try:
        fn = SIGNALS[signal]
    except KeyError:
        raise KeyError(
            f"unknown lab signal {signal!r}; known: {sorted(SIGNALS)}") from None
    reading = fn(view)
    return invert_reading(reading) if invert else reading
