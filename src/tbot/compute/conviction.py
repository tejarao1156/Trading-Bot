"""Where a trade's conviction comes from, and which evidence carried it.

Confidence used to be a single product::

    confidence = news x flow x precedent x regime x data

Every term is at most 1.0, so **every term is a veto**. News entered as a
multiplier, which meant a perfect technical setup with no headline scored
``0.19 x 0.95 x 1.0 x 0.90 = 0.16`` against a threshold of 0.75 and could never
trade. The operator asked for gamma exposure, MACD and RSI to drive decisions
and the architecture structurally forbade it: news was not an input, it was a
gate.

Measured, that gate is closed nearly all the time. Tesla files an 8-K a median
of 21 days apart, and the only sources that reach ``c = 1.0`` on their own are
tier one -- SEC, NHTSA, a trading halt. Everything else needs corroboration
across independent outlets, which on a live 466-item corpus produced seven
corroborated clusters, all of them hours to weeks old. On a median day there is
no tradeable news at all, so on a median day the bot did nothing. Four days of
running produced zero orders.

So conviction now comes from **paths**, each of which must stand on its own:

* the **news** path -- a corroborated story with a direction, scored ``R x C x D``
* the **chart** path -- momentum and extension agreeing, from MACD and RSI

A path only participates if it has evidence and a direction. Absent evidence is
absent: it does not become 1.0 (which would be a silent pass) and it does not
become 0.0 (which would be a silent veto). This is the same discipline the data
layer follows -- unknown is not zero.

**Why the strongest path rather than the product.** The product asks "is every
kind of evidence strong", which is the wrong question: a clear technical setup
during a quiet news week is a real signal, and demanding a headline as well
throws it away. Taking the strongest asks "is any kind of evidence strong",
which is what a desk actually does.

**What that costs, stated plainly.** Two chances to clear one threshold roughly
doubles the false-positive rate -- this is multiple-hypothesis testing and
pretending otherwise is how backtests invent edges. Two things pay for it. Each
path's outcomes are recorded and graded *separately*, so the learning loop can
kill a path that does not work rather than averaging it into one number that
hides it. And the chart path is capped below the action threshold outside
learning mode, because of what follows.

**The chart path has no measured standalone edge, and this module must not
pretend otherwise.** Over 4,626 five-minute and 5,085 hourly TSLA bars, 42
indicator rules were tested signalling on a bar's close and filling at the next
bar's open; with overlapping windows removed, exactly **one** survived, which is
what chance predicts. Buying oversold measured *inverse* -- a 40% up-rate
against a 50% base. The operator's own prior lab ran 92 backtests with zero
winners at -18.9%.

Building a strategy on that evidence because it was asked for would be dishonest.
Refusing to measure it would be equally dishonest, and it is not what was asked
for either. So the chart path trades **in learning mode**, where no money is at
risk and every outcome is recorded, and ``PROMOTED_PATHS`` governs which paths
may clear the threshold when money is real. A path is promoted by the readiness
gate -- thirty observations, a Wilson lower bound above the breakeven win rate,
net positive after commission and slippage -- and by nothing else. That is the
loop: measure it, then let the measurement decide.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

__all__ = [
    "CHART_CAP_RATIO",
    "CHART_CAP_WHEN_LIVE",
    "INSTRUMENT_READ_BY",
    "Conviction",
    "EvidencePath",
    "chart_path",
    "combine_paths",
    "effective_chart_cap",
    "held_under_chart_cap",
    "news_path",
    "reading_path",
]

INSTRUMENT_READ_BY: dict[str, str] = {
    "news": "news",
    "chart": "chart",
    "structure": "chart",
}
"""What each path name actually reads, for the independence test below.

``structure`` is listed as a chart read because that is where its *direction*
comes from: :func:`tbot.compute.marketview.structural_reading` requires
``Regime.direction`` and returns ``None`` without it. Treating it as an
independent witness let one chart read corroborate itself -- see
:func:`combine_paths`.

This table is also what the chart ceiling is applied through. It has to be:
holding the function named :func:`chart_path` while a second reading of the
same bars entered under the name ``structure`` capped nothing at all. See
:func:`held_under_chart_cap`.
"""

CHART_CAP_RATIO = 0.80
"""The chart's ceiling as a fraction of whatever threshold is acting.

0.80 is not a new number: it is what the original pair already was. 0.60 against
the operator's 0.75 is exactly 0.80 of it, and writing the ratio down is what
makes the relationship survive a change of threshold. See
:func:`effective_chart_cap`.

Strictly below 1.0 is the whole content of it. A ratio of 1.0 would let the
chart clear the bar alone on an exactly-maximal reading, and
:func:`combine_paths` returns a lone path's score unchanged -- so on a cycle
where the chart is the only path with a direction, its score *is* the
conviction.
"""

CHART_CAP_WHEN_LIVE = 0.60
"""Ceiling on the chart path once real money is at risk.

**The invariant is the relationship, not this number.** The cap must sit
strictly below whatever threshold is acting, because the chart cannot open a
position on its own until the readiness gate has promoted it -- it may raise a
trade another path was already close on, which is the tiebreaker role its own
measurement supports, and 1 of 42 indicator rules surviving over 4,626
five-minute bars is the measurement.

0.60 was written against the operator's 0.75 and is 0.80 of it. That pairing
broke the moment the acting threshold moved: with the learning threshold at
0.44 -- which is the only workable one, since the six real trades in the ledger
scored 0.5264-0.5500 against a ceiling of 0.621 with perfect news -- a cap of
0.60 sits *above* the bar, and a chart-only cycle could open a position alone
while the docstring said it could not. :func:`effective_chart_cap` computes the
cap from the threshold in force so the two cannot drift apart again, and this
stays as the default ceiling rather than as the guarantee.

Which mode the bot is in does not enter it. It used to: the cap was lifted
whenever ``learning_mode`` was on, and learning mode is on permanently at the
operator's request, so the ceiling that exists for real money was off while real
money was at risk. ``dry_run`` is the flag that says whether money can move, and
it is the one this is read against.
"""


def effective_chart_cap(*, act_threshold: float, live_money: bool,
                        configured: float | None = None) -> float:
    """The chart's ceiling for one configuration, below the bar by construction.

    ``live_money`` is ``not dry_run`` -- whether an order can actually reach a
    venue -- and nothing else. With no money at risk the cap is lifted to 1.0,
    because the point of running uncapped is to accumulate the thirty graded
    outcomes the readiness gate needs before it can rule on the chart path at
    all, and refusing to measure it would be as dishonest as trusting it.

    With money at risk the answer is the lower of the configured ceiling and
    :data:`CHART_CAP_RATIO` of the acting threshold. The second term is what
    makes the invariant hold *whatever the threshold is*: a configuration that
    lowers the bar to 0.44 cannot leave a 0.60 ceiling standing above it, and an
    operator who raises the ceiling by hand cannot raise it past the bar.

    Non-finite or non-positive inputs land on the refusing side and produce the
    ratio of the threshold, never the configured value: a cap that cannot be
    computed must not default to the permissive answer.
    """
    if not live_money:
        return 1.0
    if not math.isfinite(act_threshold) or act_threshold <= 0:
        # No usable bar to sit below. The chart contributes nothing rather than
        # everything -- an uncomputable ceiling is not an absent one.
        return 0.0
    ceiling = CHART_CAP_RATIO * act_threshold
    if configured is None or not math.isfinite(configured) or configured <= 0:
        return ceiling
    return min(float(configured), ceiling)

CONFLICT_PENALTY = 0.70
"""Applied to the stronger path when two paths point opposite ways.

A penalty rather than a veto. Two disagreeing sources are genuinely less
informative than one source alone -- if the chart says down while the news says
up, something is unresolved and the position should be smaller or not taken --
but a disagreement is not proof the stronger evidence is wrong.
"""


@dataclass(frozen=True, slots=True)
class EvidencePath:
    """One independent route to a directional view.

    ``score`` is only meaningful alongside ``direction``. A path with no
    direction does not participate at all, rather than participating at zero:
    "I have no view" and "I have a view worth nothing" are different statements
    and the second one is a claim.
    """

    name: str
    score: float
    direction: str
    why: str

    @property
    def reads(self) -> str:
        """The instrument behind this path.

        Two paths that read the same instrument are one observation however
        differently they are named, and :func:`combine_paths` refuses to let
        them corroborate each other.
        """
        return INSTRUMENT_READ_BY.get(self.name, self.name)

    @property
    def is_directional(self) -> bool:
        return self.direction in ("up", "down") and self.score > 0.0


@dataclass(frozen=True, slots=True)
class Conviction:
    """The strongest available evidence, and an audit trail of the rest."""

    score: float
    direction: str
    carried_by: str
    """Which path produced the score.

    Recorded on every decision and every reflection so the learning loop grades
    the paths separately. Without this the two paths average into one number and
    a path that never works is indistinguishable from one that always does.
    """

    agreement: str
    """``"agreed"``, ``"conflicted"``, or ``"single"``."""

    paths: list[EvidencePath] = field(default_factory=list)
    why: str = ""

    @property
    def is_actionable(self) -> bool:
        return self.direction in ("up", "down") and self.score > 0.0

    @property
    def counts_the_chart(self) -> bool:
        """Whether a chart read has already moved this score, either way.

        True when the chart carried it, when the chart corroborated it, and when
        the chart *disagreed* with it -- a conflict is already priced by
        ``CONFLICT_PENALTY``. Callers use it to avoid applying ``Regime.factor``
        on top, which would count one reading of one instrument twice.
        """
        return any(p.reads == "chart" and p.is_directional for p in self.paths)


def reading_path(confidence: float, direction: str, band: str = "", *,
                 name: str = "news") -> EvidencePath:
    """A :class:`~tbot.compute.confidence.ConfidenceReading` as an evidence path.

    ``name`` is the reading's own provenance, not an assumption. It used to be
    hardcoded to ``"news"``, so a structural or chart-carried reading entered the
    conviction under the news name and every downstream record -- the decision,
    the reflection, the calibrator's per-path grading -- credited news for a
    trade no headline had any part in.
    """
    note = f"{name} {confidence:.0%}" + (f" ({band})" if band else "")
    return EvidencePath(name, max(0.0, confidence), direction, note)


def news_path(confidence: float, direction: str, band: str = "") -> EvidencePath:
    """The corroborated-story route: ``R x C x D`` with a polarity."""
    return reading_path(confidence, direction, band, name="news")


def chart_path(regime, *, cap: float = 1.0) -> EvidencePath:
    """The momentum route, from MACD and RSI on intraday bars.

    Returns a non-directional path when there are not enough bars to read the
    chart, which is the state the bot has actually been in: intraday bars were
    unavailable, so this path contributed nothing and said so. That is the
    correct behaviour for missing data -- it is not a neutral 1.0 that quietly
    passes, and it is not a 0.0 that quietly vetoes.

    ``Regime.direction`` is deliberately strict: it returns a direction only when
    momentum and extension agree, so an ambiguous chart produces no view rather
    than a weak one.
    """
    if regime is None or not getattr(regime, "is_known", False):
        return EvidencePath("chart", 0.0, "unclear", "no chart read available")

    direction = regime.direction
    if direction not in ("up", "down"):
        return EvidencePath("chart", 0.0, "unclear",
                            "chart has no clear direction")

    # Strength from how far RSI is into its extreme, since that is the one thing
    # in the measured table that ever separated from its base rate. Deliberately
    # modest: the strongest possible chart read is worth less than a corroborated
    # tier-one headline, because that is what the measurement supports.
    rsi = getattr(regime, "rsi", None)
    if rsi is None:
        strength = 0.50
        detail = "momentum and extension agree"
    else:
        # 70 -> 0.56, 80 -> 0.74, capped at 0.90 from RSI ~88.9; mirrored below
        # 50: 30 -> 0.56, 20 -> 0.74, capped at 0.90 from RSI ~11.1. These are
        # scores before ``cap`` (chart_cap) is applied. The anchors are read
        # back and checked by tests/test_conviction_chart_strength_doc.py.
        edge = abs(rsi - 50.0) / 50.0             # 0 at neutral, 1.0 at 0 or 100
        strength = min(0.90, 0.20 + edge * 0.90)
        detail = f"RSI {rsi:.0f}, momentum and extension agree"

    hist = getattr(regime, "macd_histogram", None)
    if hist is not None and getattr(regime, "just_crossed", None) == direction:
        # A fresh crossover in the same direction is the one confirmation worth
        # having; it is not additional independent evidence, so it is small.
        strength = min(0.95, strength + 0.05)
        detail += ", fresh MACD crossover"

    return EvidencePath("chart", min(strength, cap), direction, detail)


def held_under_chart_cap(paths, cap: float) -> list[EvidencePath]:
    """Every path that *reads the chart* held under ``cap``, whatever its name.

    The cap used to be applied to the function called :func:`chart_path` and to
    nothing else, and that is not where the risk lives. ``structural_reading``
    takes its direction from ``Regime.direction`` -- it returns ``None`` without
    one, and :data:`INSTRUMENT_READ_BY` says so -- but it enters
    ``score_contract`` under its own name at up to 0.80 while ``chart_path``
    entered beside it capped at 0.35. :func:`_one_per_instrument` then correctly
    recognised the two as one instrument and kept the **stronger**, which was
    the uncapped one, and :func:`combine_paths` returns a lone path's score
    unchanged. The cap was computed, passed down, and discarded by a ``max()``.

    Measured against the shipped live pairing -- act_threshold 0.44, chart_cap
    0.35, ``dry_run`` False, data accuracy 0.841 -- on one chart at RSI 72 with
    a front expiry priced 9 volatility points under realised:

        via ``chart_only_reading``   conviction 0.35, confidence 0.2796, hold
        via ``structural_reading``   conviction 0.80, confidence 0.6392, BUY

    The identical chart read was worth 2.3x more by being relabelled, and the
    only extra condition on the second route is a volatility comparison with no
    directional content at all. 0.6392 is 45% above the bar and above the 0.621
    ceiling ``/api/blockers`` reports for a *perfect* news story, on a signal
    the repository measured at 1 of 42 indicator rules surviving over 4,626
    bars -- which is what chance predicts.

    The cap holds the score and never the view: a capped path that still has a
    direction still counts as a chart read, so ``Regime.factor`` is not charged
    on top of it.

    **A cap of exactly zero is not handled here, and must not be.** It was, and
    the claim written down for it -- "a path capped to zero stops being
    directional, which is the refusing side" -- is the opposite of what happens
    when the chart is the *disagreeing* witness.
    ``EvidencePath.is_directional`` requires ``score > 0.0``, so a zeroed chart
    drops out of ``live`` altogether and :data:`CONFLICT_PENALTY` is never
    applied: the witness is not discounted, it is deleted. Measured with news
    0.60 up against a chart-instrument path at 0.80 down:

        cap 1.00   conviction 0.5600 down, conflicted
        cap 0.35   conviction 0.4200 up,   conflicted
        cap 0.00   conviction 0.6000 up,   single

    Capping harder raised the conviction above its uncapped value and flipped
    its direction, in the one branch :func:`effective_chart_cap` reaches only
    when the acting threshold is non-finite or non-positive under live money --
    the fail-safe written to "land on the refusing side".
    :func:`combine_paths` refuses outright in that case instead; see there.
    """
    if cap >= 1.0:
        return list(paths)
    out: list[EvidencePath] = []
    for p in paths:
        if p.reads != "chart" or p.score <= cap:
            out.append(p)
            continue
        out.append(EvidencePath(
            p.name, max(0.0, cap), p.direction,
            f"{p.why}; held at the {cap:.0%} chart cap"))
    return out


def _one_per_instrument(paths) -> list[EvidencePath]:
    """The strongest path per instrument, in the order the instruments arrived.

    The structural thesis takes its direction from ``Regime.direction``, so
    pairing it with :func:`chart_path` as an *independent* second path counted
    the same bars twice. Measured through ``structural_reading`` at RSI 82 on a
    cheap front expiry: the reading scored 0.80, ``chart_path`` scored 0.776,
    and the noisy-OR combination returned **0.955** -- one instrument read twice
    and treated as two witnesses, above the 0.90 STRONG floor the structural
    ceiling of 0.80 exists to stay under.
    """
    best: dict[str, EvidencePath] = {}
    for p in paths:
        held = best.get(p.reads)
        if held is None or p.score > held.score:
            best[p.reads] = p
    return list(best.values())


def combine_paths(paths: list[EvidencePath], *,
                  chart_cap: float = 1.0) -> Conviction:
    """The strongest directional evidence, with disagreement priced in.

    Agreement between paths is treated as genuine corroboration -- news and price
    action are independent observations of the same market -- and combined with
    the same noisy-OR the news corroboration model uses, so two moderate
    agreeing signals are worth more than either alone without ever exceeding 1.0.

    Disagreement takes the stronger path and penalises it. Both are recorded
    either way, so a decision can always be read back to the evidence that made
    it.

    **Two readings of one instrument are one observation.** Corroboration here
    means independent observations, and paths that share an instrument are not
    independent however differently they are named -- so only the strongest of
    each instrument scores, while every path stays in the audit trail.

    ``chart_cap`` is applied here rather than inside :func:`chart_path`, and
    for the same reason: the ceiling belongs to the *instrument*, so a path
    that reads the chart under another name is held by it too. See
    :func:`held_under_chart_cap` for what the other arrangement cost. 1.0 is a
    no-op, which is what :func:`effective_chart_cap` returns whenever no money
    can move.

    **A cap of zero refuses rather than deleting the witness.** Holding a path
    at 0.0 makes it non-directional, so it leaves ``live`` and its
    disagreement stops being priced -- capping the chart *harder* then raised
    the conviction and flipped its direction (0.6000 up at cap 0.00 against
    0.4200 up at 0.35 and 0.5600 down uncapped). A zero cap is not "the chart
    contributes a little less"; it is :func:`effective_chart_cap`'s fail-safe
    for an acting threshold it could not compute, and on a cycle where the bar
    itself is unusable a chart that holds a direction is a reason to stand
    still rather than a term to drop. Nothing is carried.
    """
    if chart_cap <= 0.0 and any(p.reads == "chart" and p.is_directional
                                for p in paths):
        why = ("; ".join(p.why for p in paths)
               + "; the chart may contribute nothing on this cycle and it "
                 "holds a direction, so nothing is carried")
        return Conviction(0.0, "unclear", "none", "single", list(paths), why)
    paths = held_under_chart_cap(paths, chart_cap)
    live = _one_per_instrument(p for p in paths if p.is_directional)
    if not live:
        why = "; ".join(p.why for p in paths) or "no evidence"
        return Conviction(0.0, "unclear", "none", "single", list(paths), why)

    best = max(live, key=lambda p: p.score)
    if len(live) == 1:
        return Conviction(best.score, best.direction, best.name, "single",
                          list(paths), best.why)

    agreeing = [p for p in live if p.direction == best.direction]
    opposing = [p for p in live if p.direction != best.direction]

    if not opposing:
        combined = 1.0
        for p in agreeing:
            combined *= 1.0 - p.score
        score = 1.0 - combined
        names = "+".join(p.name for p in agreeing)
        why = " and ".join(p.why for p in agreeing) + " (independent agreement)"
        return Conviction(min(score, 1.0), best.direction, names, "agreed",
                          list(paths), why)

    other = max(opposing, key=lambda p: p.score)
    score = best.score * CONFLICT_PENALTY
    why = (f"{best.why} but {other.why} points {other.direction}; "
           f"discounted for conflicting evidence")
    return Conviction(score, best.direction, best.name, "conflicted",
                      list(paths), why)
