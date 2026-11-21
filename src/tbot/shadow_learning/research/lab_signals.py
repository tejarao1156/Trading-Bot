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

**One of these is not a rule at all.** :func:`clock` reads no market state and
has no opinion; it returns the side its book was *told* to buy, at a stated
constant, because a scheduled book's trigger is the clock and the shared scorer
still needs a reading to multiply. It is in this registry so that ``signal``
stays one piece of data the trial registry and the specification can be written
from -- not because it is comparable evidence. Everything that keeps it from
being read as evidence is in :data:`CLOCK_READING` and in `lab_schedule`.
"""

from __future__ import annotations

import dataclasses
import inspect

from tbot.compute.confidence import ConfidenceReading, explain
from tbot.compute.conviction import (
    chart_path,
    combine_paths,
    reading_path,
)
from tbot.compute.gex import GammaRegime
from tbot.compute.marketview import MarketView, chart_only_reading
from tbot.compute.regime import Extension, read_regime

__all__ = [
    "CLOCK_READING",
    "LAB_ONLY_SIGNALS",
    "SIGNALS",
    "SILENCE_ERROR",
    "SILENCE_OFF",
    "SILENCE_READ",
    "SILENCE_RULE_CODES",
    "SILENCE_UNKNOWN_CODES",
    "clock",
    "invert_reading",
    "opposite",
    "reading_for",
    "silence_reason",
]

def _rsi_strength(rsi: float) -> float:
    """How far RSI is into its extreme, on `chart_path`'s own scale.

    Deliberately the same curve `compute/conviction.chart_path` uses --
    ``min(0.90, 0.20 + |rsi-50|/50 * 0.90)`` -- so a lab signal reading the same
    instrument produces a comparable number rather than a differently-shaped
    one. A book competing against the desk on a scale of its own would be
    measuring the scale.
    """
    return min(0.90, 0.20 + (abs(rsi - 50.0) / 50.0) * 0.90)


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
def conviction(view: MarketView, *, chart_cap: float) -> ConfidenceReading | None:
    """The desk's own reading, combined by the desk's rule under the caller's chart cap.

    The control -- and it is the desk's *rule*, not the desk's *number*. The
    chart cap is whatever the caller passes, and the two callers pass different
    ones. The signal desk passes `decision_levels`' cap, which with money at
    risk is `effective_chart_cap(live_money=True)`, at most 0.35. The lab
    passes its own, and `app.py` builds it with 1.0 whenever ``learning_mode``
    is on, deliberately, because its broker is the internal simulator. So the
    lab's control is "conviction, chart uncapped": on the live configuration
    it clears chart-only cycles the desk refuses, and its record is evidence
    about the rule with the chart unbounded, not about what the desk did.
    ``chart_cap`` is required for that reason -- a caller that forgets it gets
    a TypeError rather than an uncapped chart it never asked for.

    It It returns the **combined** conviction rather than the raw
    `view.reading`, and that is the fix for the defect that made the whole lab
    read as one strategy.

    The desk's strength does not live in the reading. `view.reading` supplies a
    direction and, when the chart carried it, only a 0.20 floor; the real number
    comes from `score_contract` building `news_path(reading)` beside
    `chart_path(regime)` and taking the stronger. So a lab that wanted each book
    scored on its own single path had two bad choices: pass the chart to every
    book, which let it out-vote every signal, or pass it to none, which left the
    control unable to trade at all.

    Doing the combination here removes the choice. Every book returns one
    reading carrying its own full conviction, `_run_entries` passes
    ``regime=None`` for all of them, and inversion then works uniformly --
    including for this book's mirror, which previously had its direction flipped
    and then flipped back by the chart path it was still being given.
    """
    reading = view.reading
    if reading is None:
        return None
    # The reading's OWN provenance, never an assumption. This hardcoded
    # `news_path`, which is the exact bug `conviction.reading_path`'s docstring
    # records as already fixed *there* -- and the copy here kept it.
    #
    # It is not merely a labelling error. `INSTRUMENT_READ_BY` maps both
    # `chart` and `structure` onto the chart instrument while `news` is its
    # own, so calling a chart-carried reading "news" made
    # `_one_per_instrument` keep it *and* `chart_path` as two independent
    # witnesses -- one chart read corroborating itself, which is the failure
    # `combine_paths` and that map exist to prevent.
    #
    # Measured at the live pairing (chart_cap 0.32, act_threshold 0.40, a
    # chart-carried reading of 0.20, Regime RSI 72 RISING+OVERBOUGHT):
    #
    #     mislabelled "news"  0.4560  news+chart  agreed   -> CLEARS the bar
    #     true provenance     0.3200  chart       single   -> does not
    #
    # 1.43x, and it flipped the decision. Fixing this makes `conviction` fire
    # LESS often, which is the direction a correctness fix should move in.
    # Written as the desk writes it (`decision.py:579`), character for
    # character in meaning, because the property under test is that this book
    # builds its paths as the desk builds them (the chart cap is the caller's;
    # see the docstring). A conservative variant here --
    # folding an unknown provenance onto "chart" rather than "news" -- would be
    # safer in isolation and would silently make the control book measure a
    # different rule than the one that trades, which is the failure
    # `test_the_lab_and_the_desk_close_on_the_same_predicate` already caught
    # twice for the exit path.
    paths = [reading_path(reading.confidence, reading.direction, reading.band,
                          name=getattr(reading, "carried_by", "news") or "news")]
    if view.chart is not None:
        paths.append(chart_path(view.chart, cap=chart_cap))
    c = combine_paths(paths)
    if c.direction not in ("up", "down"):
        return None
    return dataclasses.replace(reading, confidence=round(c.score, 4),
                               direction=c.direction,
                               reasons=[*reading.reasons, c.why])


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

    Scored at `chart_path`'s own strength, not at the floor
    `chart_only_reading` returns. The floor exists because on the desk the
    strength arrives separately, from `chart_path`; a book given only the floor
    would supply a direction and borrow its conviction from whatever else was
    passed alongside -- which is precisely what let the desk's chart out-vote
    every book in the lab.
    """
    reading = chart_only_reading(view.chart, view.accuracy)
    if reading is None:
        return None
    path = chart_path(view.chart)
    if path.direction not in ("up", "down"):
        return None
    return dataclasses.replace(reading, confidence=round(path.score, 4),
                               direction=path.direction,
                               reasons=[*reading.reasons, path.why])


def mean_reversion(view: MarketView, *, rsi_low: float = 30.0,
                   rsi_high: float = 70.0) -> ConfidenceReading | None:
    """The textbook playbook: buy oversold, sell overbought.

    RSI at or below ``rsi_low`` (30 by default) reads up; at or above
    ``rsi_high`` (70 by default) reads down. This is deliberately the
    **opposite** of what :func:`momentum` expresses, and deliberately the
    opposite of what this repository measured: buying oversold came back at a
    40.0% up-rate over 140 five-minute observations against a 50.2% base.

    It is here because that measurement is the argument for running it as an
    experiment rather than the argument for asserting it. The classic rule is
    what most published playbooks teach; if it loses on this symbol the way the
    bar study says it should, the inverted book beside it is the one that
    profits, and either way the run produces a graded answer rather than a
    remembered one.

    CONSOLE-RELIABILITY (13 Nov 2026): ``rsi_low``/``rsi_high`` default to
    exactly the two numbers this function used to hard-code, so every existing
    caller (`tests/test_strategy_lab.py`'s own direct calls, every real-desk
    dispatch through `reading_for` before this) keeps its exact prior behavior
    unless it explicitly asks for something else. The real, live-tunable values
    now flow in through `reading_for`'s own dispatch (see that function's
    docstring), never read from config here directly -- this stays a pure
    function of its arguments, the same discipline every other signal in this
    module already holds to.
    """
    chart = view.chart
    if chart is None or not getattr(chart, "is_known", False):
        return None
    r = getattr(chart, "rsi", None)
    if r is None:
        return None
    if r <= rsi_low:
        direction = "up"
    elif r >= rsi_high:
        direction = "down"
    else:
        return None
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    # Its own strength, on `chart_path`'s scale. RSI 70 and RSI 90 are not the
    # same claim, and a signal that returned one number for both would be
    # supplying a direction and borrowing its conviction from somewhere else --
    # which is exactly what let the desk's chart out-vote every book.
    #
    # `carried_by="chart"`, stated, because `explain` defaults to "news".
    # `score_contract` names this reading's evidence path after that label and
    # `combine_paths` holds only chart-instrument paths under the chart cap, so
    # an RSI rule labelled news went uncapped: at the live pairing (bar 0.40,
    # cap 0.32, RSI 82) it proposed at 0.7151 where `momentum`, reading the
    # same chart, was held to 0.32 -- and four such orders filled at webull on
    # 2026-09-18. See tests/test_lab_signal_provenance.py.
    return explain(_rsi_strength(r), direction=direction, timing="unscheduled",
                   components={}, sources=[f"RSI {r:.0f}"], data=view.accuracy,
                   carried_by="chart")


def macd_cross(view: MarketView, *, floor: float = _FLOOR) -> ConfidenceReading | None:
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

    CONSOLE-RELIABILITY (13 Nov 2026): ``floor`` defaults to the module-level
    ``_FLOOR`` this function used to read directly -- every existing caller
    keeps its exact prior behavior unless it explicitly overrides this. See
    :func:`mean_reversion`'s own docstring for why this stays a pure function
    of its arguments, not a config reader.
    """
    chart = view.chart
    if chart is None or not getattr(chart, "is_known", False):
        return None
    crossed = getattr(chart, "just_crossed", None)
    if crossed not in ("up", "down"):
        return None
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    # Strength from the size of the turn, not merely that one happened. The
    # histogram is in price units, so it is scaled against a 1.0 reference and
    # capped at the same 0.90 ceiling the chart path uses -- a crossover is a
    # weaker claim than an extended RSI, and the measurement agrees: 42.6% over
    # 136 five-minute observations against a 48.7% base.
    hist = abs(float(getattr(chart, "macd_histogram", 0.0) or 0.0))
    strength = min(0.75, floor + min(1.0, hist) * 0.55)
    # The MACD histogram is the chart: labelled so, for the reason recorded in
    # `mean_reversion` -- unlabelled, it took `explain`'s "news" default and
    # the chart cap never saw it.
    return explain(strength, direction=crossed, timing="unscheduled",
                   components={}, sources=["MACD crossover"], data=view.accuracy,
                   carried_by="chart")


def rsi_macd_loose(view: MarketView) -> ConfidenceReading | None:
    """RSI extreme plus a fresh MACD agreement, at a loosened RSI band.

    FREQUENCY-SCALING (6 Nov 2026): the live `macd_rsi` strategy requires RSI
    <=30 (call) or >=70 (put), the MACD histogram on the matching side of
    zero, AND a fresh cross (`just_crossed`) in the matching direction, plus
    an ADX-flatness filter -- and it has fired exactly once, ever, in this
    repository's shadow record (`docs/audit/research/
    shadow-trade-frequency-scaling-2026-11-06.md`). This book tests whether
    that silence is an RSI-band problem: the same RSI+MACD-agreement rule,
    loosened to RSI<=35 / RSI>=65.

    **Stated honestly, not hidden: this is NOT a faithful replica of the live
    rule.** `Regime` (this module's only market-state input) carries no ADX
    value at all, so the live rule's flatness filter cannot be reproduced
    here -- this book answers "does loosening the RSI band alone help",
    never "does the live rule, loosened, help". Finding that gap was part of
    investigating this book, not an oversight to paper over.
    """
    chart = view.chart
    if chart is None or not getattr(chart, "is_known", False):
        return None
    r = getattr(chart, "rsi", None)
    if r is None:
        return None
    crossed = getattr(chart, "just_crossed", None)
    hist = getattr(chart, "macd_histogram", None)
    if r <= 35.0 and crossed == "up" and (hist or 0.0) < 0.0:
        direction = "up"
    elif r >= 65.0 and crossed == "down" and (hist or 0.0) > 0.0:
        direction = "down"
    else:
        return None
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    # Strength from how far into the loosened band RSI sits, on the same
    # scale `mean_reversion` uses for its own RSI-only reading -- comparable
    # across books reading the same instrument, not a new scale of its own.
    return explain(_rsi_strength(r), direction=direction, timing="unscheduled",
                   components={}, sources=[f"RSI {r:.0f}", "MACD agreement"],
                   data=view.accuracy, carried_by="chart")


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
    return momentum(view)


_WALL_AVOID_FLOOR = 0.005
"""The minimum distance-from-flip treated as "clear of the wall", as a fraction of spot.

Stated rather than fit: :attr:`RegimeRead.uncertainty` (the flip estimate's own width as a
fraction of spot) is the natural scale -- when the flip's own measurement band is wide, "near"
should be wide too -- but on a day the band collapses to near zero this floor keeps "near" from
also collapsing to a razor's edge no real fill could respect. 0.5% of spot on a ~$350 book is
about $1.75, the same order of magnitude as the bid-ask on a round lot of TSLA shares; nothing
about this number came from grading candidate values against this book's own results.
"""


def momentum_wall_avoid(view: MarketView) -> ConfidenceReading | None:
    """:func:`momentum`'s own reading, refused whenever spot sits close to the gamma flip.

    AUDIT-2026-11-07 (professional-practice comparison): this repo's own gamma machinery
    (``compute/gex.py``) is computed every cycle and fed into :func:`negative_gamma`, which uses
    it to try to *predict direction* -- and that use already measured weak (``T05``, 3% credence,
    this book's own sibling `G_neggamma` exists to keep testing it). Using the SAME data to *avoid*
    trading near a gamma wall or flip point, as a pure risk control rather than a direction call,
    has never been tried here. This book is that test: it reads :func:`momentum` exactly as
    `D_momentum` does, and additionally refuses whenever the current spot-to-flip distance is
    inside the flip's own measured uncertainty band (or :data:`_WALL_AVOID_FLOOR`, whichever is
    wider) -- the premise being that price action gets less predictable, not more, right at the
    level where dealer hedging flow is about to flip sign.

    Refuses outright (returns ``None``, never a guess) when the gamma read carries no flip level
    at all -- an unlocatable wall cannot be avoided, and "assume clear" would silently turn this
    into plain `momentum` on exactly the cycles this book exists to tell apart from it.

    **Not claimed: that avoiding the wall helps.** This is a stated hypothesis the leaderboard will
    grade like every other book here, not a result -- paired with no mirror of its own, since
    inverting a risk-avoidance filter (trading only NEAR the wall) is a different, specific claim
    this book was not asked to test.
    """
    gamma = view.gamma
    if gamma is None or gamma.flip is None or gamma.distance is None:
        return None
    near = max(gamma.uncertainty or 0.0, _WALL_AVOID_FLOOR)
    if abs(gamma.distance) <= near:
        return None
    return momentum(view)


CLOCK_READING = 0.50
"""What a clock-triggered book puts in the confidence field, and it is not one.

A number is required because the shared scorer multiplies a reading by flow,
precedent, the regime and data quality; the alternative was a second scoring
path for scheduled books, and a book with its own scorer would be testing its
scorer. So this is a constant, it is **stated rather than measured**, and three
things make it impossible for it to pretend otherwise.

It cannot decide anything. Every contract in a scheduled book's band receives
exactly this reading, so it cancels out of the ordering entirely: what actually
ranks the candidates is `_flow_factor`, `apply_volatility` and reachability. And
`lab_gates.SCHEDULED` sets the act threshold to 0.0, so the product it feeds is
compared against nothing -- the clock already decided.

It cannot be read as conviction. The reading is carried by ``"clock"``, which
travels through `combine_paths` into `ContractSignal.carried_by`, onto the
journal row and onto `LabTrade.carried_by`; the trade also carries
``trigger="clock"`` outright. A record that says a clock bought it cannot later
be quoted as a signal that predicted something.

0.50 rather than 0.90 or 1.0 because those are claims. 0.50 is `Band`'s own
midpoint and the honest description of a rule with no directional evidence at
all: the book asserts *when*, not *how sure*.
"""


def clock(view: MarketView, *, side: str) -> ConfidenceReading | None:
    """The side this book was told to buy, at a stated non-measurement.

    No market state is read except the one thing that must be: data quality. A
    book that cannot price a contract must not buy one, and `assess_data`'s
    tradeable test is the same gate every other signal here passes through --
    so a scheduled book goes quiet on a degraded feed exactly as the rest do,
    and the heartbeat records why.

    Returns ``None`` rather than a blocked reading when the data is unusable, so
    the caller's ``no_signal`` path reports the real constraint. The *schedule*
    is checked by the caller before this is ever called; this function has no
    view of the clock and cannot acquire one, which is what keeps the trigger in
    one place.
    """
    # The side is checked first, and the order matters: a side that is not a
    # side is a programming error, and validating it after the market check
    # would let a misconfigured book look like a quiet one on every degraded
    # feed and raise only on the good ones.
    if side not in ("C", "P"):
        raise ValueError(f"a scheduled side must be 'C' or 'P', not {side!r}")
    if view.accuracy is None or not view.accuracy.is_tradeable:
        return None
    direction = "up" if side == "C" else "down"
    return explain(
        CLOCK_READING, direction=direction, timing="unscheduled", components={},
        sources=["the clock"], data=view.accuracy, carried_by="clock")


SIGNALS = {
    "conviction": conviction,
    "momentum": momentum,
    "mean_reversion": mean_reversion,
    "macd_cross": macd_cross,
    "negative_gamma": negative_gamma,
    "clock": clock,
}
"""Every direction generator a book may name, by name.

A registry rather than a chain of ``if``s so that a book's ``signal`` is data,
which is what lets the specification be written down, registered as a trial and
compared. A name absent from here is a configuration error and raises: silently
falling back to the control would mean a book reporting results for a strategy
it never ran.

**This dict is not lab-only.** `tbot.shadow_learning.compute.signal_desk.LIVE_SIGNALS` is
derived directly from its keys (`tuple(name for name in SIGNALS if name !=
"clock")`), so the live/shadow desk's own five sub-signals ARE this dict's
keys minus "clock" -- a name added here becomes a sixth real sub-signal the
live desk tries to propose on, not a lab-only experiment. A signal meant for
Strategy Lab alone belongs in :data:`LAB_ONLY_SIGNALS` instead.
"""

LAB_ONLY_SIGNALS = {
    "rsi_macd_loose": rsi_macd_loose,
    "momentum_wall_avoid": momentum_wall_avoid,
}
"""Direction generators Strategy Lab may use that the live desk never sees.

Kept apart from :data:`SIGNALS` on purpose (see that dict's own docstring):
`signal_desk.LIVE_SIGNALS` reads `SIGNALS`' keys directly, so anything
registered there becomes a real sixth sub-signal on the live/shadow desk,
not a Lab-only test. A book naming one of these is a Lab-only experiment,
reached through :func:`reading_for`'s own fallback, never through the desk.
"""


def reading_for(view: MarketView, signal: str, *, invert: bool = False,
                chart_cap: float = 1.0, side: str | None = None,
                mean_reversion_rsi_low: float = 30.0,
                mean_reversion_rsi_high: float = 70.0,
                macd_cross_floor: float = _FLOOR,
                ) -> ConfidenceReading | None:
    """One book's full conviction for this cycle, mirrored if it is a mirror.

    Every signal returns a reading carrying its **own** strength, so the caller
    scores it as a single evidence path. See :func:`conviction` for why that
    matters.

    ``side`` is required by, and only by, ``"clock"``: a scheduled book's
    direction is declared rather than read, so it has to arrive from the book.
    Passing it for any other signal is a caller error and raises, rather than
    being ignored -- a silently dropped argument is how a book ends up running
    a configuration it does not describe.

    CONSOLE-RELIABILITY (13 Nov 2026): ``mean_reversion_rsi_low``/
    ``mean_reversion_rsi_high``/``macd_cross_floor`` default to exactly the
    values those two functions themselves default to -- unused by every other
    signal, and unused by `mean_reversion`/`macd_cross` themselves unless this
    caller explicitly wants a tuned value. The live desk's own call site
    (`signal_desk.py`) reads the real config value and passes it here; every
    other caller (Strategy Lab, every existing test) is unaffected.
    """
    try:
        fn = SIGNALS[signal]
    except KeyError:
        lab_only = LAB_ONLY_SIGNALS.get(signal)
        if lab_only is None:
            raise KeyError(
                f"unknown lab signal {signal!r}; known: "
                f"{sorted(SIGNALS)} (live desk) or "
                f"{sorted(LAB_ONLY_SIGNALS)} (lab only)") from None
        if side is not None:
            raise ValueError(f"signal {signal!r} reads its own direction; a "
                             f"side cannot be imposed on it") from None
        reading = lab_only(view)
        return invert_reading(reading) if invert else reading
    if signal == "clock":
        if side is None:
            raise ValueError("the 'clock' signal has no view of its own: the "
                             "book must supply the side it was told to buy")
        reading = fn(view, side=side)
    elif side is not None:
        raise ValueError(f"signal {signal!r} reads its own direction; a side "
                         f"cannot be imposed on it")
    elif signal == "conviction":
        reading = fn(view, chart_cap=chart_cap)
    elif signal == "mean_reversion":
        reading = fn(view, rsi_low=mean_reversion_rsi_low, rsi_high=mean_reversion_rsi_high)
    elif signal == "macd_cross":
        reading = fn(view, floor=macd_cross_floor)
    else:
        reading = fn(view)
    return invert_reading(reading) if invert else reading


# ------------------------------------------------------------------ why a signal read nothing (S-C7)
SILENCE_READ = "read"
"""Not a silence: the signal had a reading this cycle. It is a code so one count says "silent X of Y cycles"."""

SILENCE_OFF = "off"
"""The signal's own switch (``signal_desk_<name>_enabled``) is off: it was not asked, so it was not silent."""

SILENCE_ERROR = "error"
"""The signal raised. A fault in the signal is not the rule saying no."""

SILENCE_RULE_CODES = (
    "rsi_below_overbought",
    "momentum_not_rising",
    "no_reading",
    "combined_unclear",
    "gamma_not_negative",
    "rsi_inside_band",
    "no_cross_on_last_closed_bar",
)
"""Reasons that say the RULE looked at good data and said no. The text of each carries the figure that said it."""

SILENCE_UNKNOWN_CODES = (
    "chart_unknown",
    "data_not_tradeable",
    "gamma_unknown",
    SILENCE_ERROR,
    "unexplained",
)
"""Reasons that are NOT the rule saying no (CLAUDE.md section 2: unknown is not zero). An unreadable chart, data that
was not tradeable, a gamma read with no flip level, a signal that raised, and a ``None`` no reason here explains
(``unexplained``: a rule changed without its reason)."""

def _regime_line(name: str) -> float | None:
    """The chart's own line (``overbought`` or ``flat_band``), read from ``read_regime``'s signature, the one place it is
    written, so a text that quotes a line cannot quote an old one. Read when a reason is built, never at import: this module
    is imported by the desk and so by the application, and a record-only feature must not be able to stop the bot from
    starting if a parameter is renamed. ``None`` when it cannot be read (the text then names the line without a number)."""
    try:
        return float(inspect.signature(read_regime).parameters[name].default)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def _fmt(value: object, spec: str = ".3f") -> str:
    try:
        return format(float(value), spec) if value is not None else "n/a"
    except (TypeError, ValueError):
        return "n/a"


def _chart_problem(chart) -> tuple[str, str] | None:
    """``chart_unknown`` when there is no chart or it could not be read, with the chart's own note."""
    if chart is None:
        return "chart_unknown", "no chart read this cycle"
    if not getattr(chart, "is_known", False):
        notes = getattr(chart, "notes", None) or []
        return "chart_unknown", "chart unreadable: " + (str(notes[0]) if notes else "not enough bars")
    return None


def _data_problem(accuracy) -> tuple[str, str] | None:
    if accuracy is None or not getattr(accuracy, "is_tradeable", False):
        score = getattr(accuracy, "score", None)
        return "data_not_tradeable", f"the data was not tradeable (data score {_fmt(score, '.2f')}, under the tradeable line)"
    return None


def _momentum_silence(view) -> tuple[str, str] | None:
    """Why :func:`momentum` read nothing, or ``None`` when it reads. The checks run in the order the function runs
    them: the data first (``chart_only_reading``), then the chart's direction, then the chart path."""
    problem = _data_problem(view.accuracy)
    if problem is not None:
        return problem
    chart = view.chart
    if chart is not None and getattr(chart, "direction", None) in ("up", "down"):
        path = chart_path(chart)
        if path.direction in ("up", "down"):
            return None
        return "unexplained", f"the chart read {chart.direction} but its path read {path.direction}"
    problem = _chart_problem(chart)
    if problem is not None:
        return problem
    rsi = getattr(chart, "rsi", None)
    if rsi is None:
        return "chart_unknown", "the chart carried no RSI value"
    if chart.extension is not Extension.OVERBOUGHT:
        line = _regime_line("overbought")
        where = "at its own overbought line" if line is None else f"at RSI {line:.0f} or more"
        return ("rsi_below_overbought",
                f"RSI {rsi:.0f} ({chart.extension}); the chart reads up only {where} with rising momentum")
    band = _regime_line("flat_band")
    needs = "more than the chart's own flat band" if band is None else f"more than +{band}"
    return ("momentum_not_rising",
            f"RSI {rsi:.0f} is overbought but momentum is {chart.momentum} (MACD histogram "
            f"{_fmt(getattr(chart, 'macd_histogram', None), '+.3f')}; rising needs {needs})")


def _negative_gamma_silence(view) -> tuple[str, str] | None:
    gamma = view.gamma
    if gamma is None:
        return "gamma_unknown", "no gamma read this cycle"
    if gamma.flip is None:
        return "gamma_unknown", "the gamma read has no flip level"
    if gamma.regime is not GammaRegime.NEGATIVE:
        return "gamma_not_negative", f"gamma regime {gamma.regime}, flip {_fmt(gamma.flip, '.2f')}"
    return _momentum_silence(view)


def _mean_reversion_silence(view, low: float, high: float) -> tuple[str, str] | None:
    problem = _chart_problem(view.chart)
    if problem is not None:
        return problem
    rsi = getattr(view.chart, "rsi", None)
    if rsi is None:
        return "chart_unknown", "the chart carried no RSI value"
    if rsi <= low or rsi >= high:
        return _data_problem(view.accuracy)
    return ("rsi_inside_band",
            f"RSI {rsi:.0f}; it reads at {low:.0f} or less (up) or {high:.0f} or more (down)")


def _macd_cross_silence(view) -> tuple[str, str] | None:
    problem = _chart_problem(view.chart)
    if problem is not None:
        return problem
    if getattr(view.chart, "just_crossed", None) not in ("up", "down"):
        return ("no_cross_on_last_closed_bar",
                "the MACD histogram did not change sign on the last closed bar (histogram "
                f"{_fmt(getattr(view.chart, 'macd_histogram', None), '+.3f')})")
    return _data_problem(view.accuracy)


def _conviction_silence(view, chart_cap: float) -> tuple[str, str] | None:
    reading = view.reading
    if reading is None:
        news = ("no news cluster" if getattr(view, "cluster", None) is None
                else "a news cluster exists but gave no reading")
        chart = _momentum_silence(view)
        if chart is None:
            return "no_reading", f"{news} and no chart-only reading"
        code, text = chart
        if code in SILENCE_UNKNOWN_CODES:
            return code, f"no reading; {text}"
        return code, f"{news} and the chart has no view: {text}"
    paths = [reading_path(reading.confidence, reading.direction, reading.band,
                          name=getattr(reading, "carried_by", "news") or "news")]
    if view.chart is not None:
        paths.append(chart_path(view.chart, cap=chart_cap))
    combined = combine_paths(paths)
    if combined.direction in ("up", "down"):
        return None
    return "combined_unclear", f"the evidence paths combined to {combined.direction} ({combined.why})"


def silence_reason(view: MarketView, signal: str, *, chart_cap: float = 1.0,
                   mean_reversion_rsi_low: float = 30.0,
                   mean_reversion_rsi_high: float = 70.0) -> tuple[str, str]:
    """``(code, text)``: why ``reading_for(view, signal)`` returns nothing, or ``("read", ...)`` when it returns a
    reading (S-C7, record only).

    Written beside the signals, and from the same predicates in the same order, so the reason and the rule cannot
    drift apart (``tests/test_signal_desk_silence.py`` runs both over a grid of charts, gamma reads and data
    qualities and fails when one says silent and the other does not). The arguments are the ones the desk passes
    ``reading_for``. **Unknown is not silent:** an unreadable chart, untradeable data and a gamma read with no flip
    level have codes of their own (:data:`SILENCE_UNKNOWN_CODES`); a ``None`` that no check here explains is
    ``unexplained``, never "the rule said no". The text carries the figure that said no (an RSI, a histogram, a
    regime). Only the desk's five signals have a reason; any other name raises ``KeyError``, as ``reading_for``
    does for an unknown one. Pure; reads the view and changes nothing."""
    if signal == "conviction":
        found = _conviction_silence(view, chart_cap)
    elif signal == "momentum":
        found = _momentum_silence(view)
    elif signal == "mean_reversion":
        found = _mean_reversion_silence(view, mean_reversion_rsi_low, mean_reversion_rsi_high)
    elif signal == "macd_cross":
        found = _macd_cross_silence(view)
    elif signal == "negative_gamma":
        found = _negative_gamma_silence(view)
    else:
        raise KeyError(f"no silence reason for {signal!r}; the desk's signals are conviction, momentum, "
                       "mean_reversion, macd_cross and negative_gamma")
    return found if found is not None else (SILENCE_READ, "the signal had a reading")
