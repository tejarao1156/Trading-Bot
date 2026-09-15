"""Per-contract confidence: from news, flow and precedent to a single trade.

This is the piece the operator described: take the contract list, combine the
news confidence with what the volume says and with how this kind of news has
moved the stock before, and at a high enough score buy or sell one contract.

The score is a product, not a sum, so any weak component holds the whole thing
down:

    contract_confidence = news x flow x precedent x regime x gamma x data_quality

A product is the right shape because these are not independent votes to be
averaged. Strong news on a contract nobody is trading is not a trade. Perfect
flow on stale data is not a trade. Every factor must be present.

The operator's stated goal is to make money and, more importantly, not to lose
it. So every default here refuses rather than trades: unknown factors resolve to
neutral or worse, never to favourable, and a factor that cannot be computed
blocks rather than being skipped.

**Nothing in the score reads a price, and the freshness correction deliberately
does not change that.** The option book is fifteen minutes old and
``compute/freshmark.py`` corrects a mark towards the live underlying; the
question that had to be asked before wiring that into the candidate path was
whether it moves the ranking. Measured on the live Nasdaq chain, 2026-09-10, a
$0.65 move against 185 candidates scored through ``rank_contracts`` and
``apply_volatility``: the largest change in confidence across every contract in
both runs was **0.000000**.

That is structural rather than a quiet day. Every factor above is built from
volume, open interest, tenor, side, the evidence paths and the data score — a
mark is not an argument to any of them, and ``ContractRow.premium`` and
``.cost`` are never read here. So the correction reaches the *price* path
(``MarketView.entry_cost`` and ``marketview.entry_limit``, where it is worth a
measured $25.29 a contract) and reaches this module only as ``mark_basis``, a
recorded fact about what the decision was taken on. A regression test asserts
the score is bit-identical with and without it, because the day someone adds a
premium term here is the day the correction silently becomes a scoring input.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import statistics as st
from dataclasses import dataclass, field

from tbot.compute.confidence import Action, ConfidenceReading, DataAccuracy
from tbot.compute.contracts import ContractRow
from tbot.compute.conviction import (
    INSTRUMENT_READ_BY,
    Conviction,
    chart_path,
    combine_paths,
    reading_path,
)
from tbot.compute.freshmark import Mark
from tbot.compute.gex import GammaRegime, RegimeRead
from tbot.compute.regime import Regime
from tbot.learning.precedent import Precedent

__all__ = ["ACT_THRESHOLD", "GAMMA_DAMPED_FACTOR", "MIN_FLOW_PEERS",
           "TYPICAL_VOL_OI_BY_DTE", "ContractSignal", "apply_volatility",
           "flow_baselines", "rank_contracts", "score_contract",
           "tenor_bucket", "typical_vol_oi"]

# The operator's number: at 75% the bot trades one contract.
ACT_THRESHOLD = 0.75
# Below this the contract is not even shown as a candidate.
SHOW_THRESHOLD = 0.35


TYPICAL_VOL_OI_BY_DTE: tuple[tuple[int, float], ...] = (
    (1, 3.00),
    (7, 2.10),
    (21, 0.59),
    (45, 0.34),
    (10_000, 0.30),
)
"""Median volume over open interest, by days to expiry. Measured, not assumed.

The ratio falls with tenor **by construction** and the fall is steep: volume is
one day's trading while open interest accumulates over the contract's whole
life, so a month-dated contract starts every session with weeks of inventory in
its denominator. Measured on the live chain across contracts this account can
actually buy:

    2-7 days   median 2.10
    8-21 days  median 0.59
    22-45 days median 0.34

A fixed threshold therefore reads tenor rather than activity: a 30-day contract
at 0.60 is twice as busy as its peers and scored "quiet", while a 3-day contract
at 1.5 is *below* its peers and scored "fresh positioning". The bias runs
directly against the per-contract budget being raised to reach longer-dated
contracts, whose whole appeal is a third of the decay rate.

So the comparison is against a contract's own tenor. The question worth asking
is whether this contract is unusually active for its expiry, and a raw ratio
cannot answer it.

**This table is now the fallback, not the baseline.** Every figure in it is a
whole prior session's volume, and it is divided into a numerator that is
cumulative-to-now, so before mid-afternoon it reads the clock rather than the
contract -- see :func:`flow_baselines`, which measures the same quantity
across the contracts being ranked in the snapshot at hand. The table stands in
only where a tenor bucket is too thin to take a median from.
"""


def typical_vol_oi(dte: int) -> float:
    """Median volume-to-open-interest for contracts of this tenor."""
    for ceiling, value in TYPICAL_VOL_OI_BY_DTE:
        if dte <= ceiling:
            return value
    return TYPICAL_VOL_OI_BY_DTE[-1][1]


def tenor_bucket(dte: int) -> int:
    """Which row of :data:`TYPICAL_VOL_OI_BY_DTE` this tenor belongs to.

    The same boundaries as :func:`typical_vol_oi`, read off the same tuple, so
    the same-day baseline and the fallback it replaces cannot come to disagree
    about which contracts are comparable.
    """
    for ceiling, _value in TYPICAL_VOL_OI_BY_DTE:
        if dte <= ceiling:
            return ceiling
    return TYPICAL_VOL_OI_BY_DTE[-1][0]


MIN_FLOW_PEERS = 8
"""Contracts a tenor bucket needs before its own median may be the baseline.

A floor rather than a preference. With two contracts in a bucket the median is
half the contract being scored, so it reads 1.0x "ordinary" by construction and
measures nothing; the comparison only means something against a population the
scored contract is a small part of. Measured on the 2026-09-03 capture under an
$800 cap, the four buckets held 25, 5, 28 and 16 affordable candidates, so
three of four take their own median and the 2-7 day bucket falls back.

Below the floor the measured table is used and the reason line says so. That is
the conservative direction -- the table reads quiet for most of the session, so
falling back withholds confidence rather than granting it.
"""


def flow_baselines(rows) -> dict[int, tuple[float, int]]:
    """Median volume-to-open-interest per tenor bucket, in **this** snapshot.

    The baseline `_flow_factor` divides by used to be
    :data:`TYPICAL_VOL_OI_BY_DTE`, a constant measured on one live chain in one
    commit authored at 04:30 ET -- before the bell, so every figure in it is a
    whole prior session's volume. Two things follow, and both were live.

    **It measured the clock.** ``ContractRow.volume`` is cumulative-to-now, so
    dividing a same-day numerator by a full-day denominator makes the ratio
    scale with the fraction of the session that has printed. Measured on the
    2026-09-03 capture, stamped **09:48:11 ET** -- the time of day this desk's
    only working strategy fires -- over the affordable, R3-liquid candidates
    under an $800 cap: **67 of 74 scored the 0.55 floor and read "quiet"**, 6
    read 0.70 and 1 read 0.85, on a book where the same contracts will read
    1.0x their baseline by the close. The 0.95 rung was unreachable before
    mid-afternoon. Flow is a multiplier on a product that must clear 0.44, so
    pinning it at 0.55 instead of 0.85 cut every score by 35% and pushed the
    desk toward the last hour of the session -- where a 2.0-hour maximum hold
    cannot complete and the modal exit becomes the bell rather than the thesis.

    **It was pro-cyclical.** The numerator is today's volume; the denominator,
    open interest, is T-1 and unfixable, because OCC publishes once daily
    before the open (docs/gaps.md 2.3). So on a session when market-wide option
    volume trebles, every ``vol_oi`` in the book rises together against a
    denominator that cannot move until tomorrow, and a constant baseline cannot
    absorb it. Measured on the real scorer: the same contract, the same story,
    the same chart, every volume multiplied by three -- flow 0.70 "ordinary
    activity" and hold became flow 0.95 "heavy fresh positioning" and buy. The
    one factor whose job is to discriminate *between* contracts stopped
    discriminating on the day the tape was most chaotic, and simultaneously
    raised the whole book.

    A same-day cross-section answers the question the docstring always claimed
    to be asking -- "is this contract unusually active *today*, for its tenor"
    -- and answers it identically at 09:50 and 15:30, because a market-wide
    factor divides out of a ratio whose denominator moved with it. On the same
    capture the rungs become 23 / 21 / 11 / 19 across 0.55 / 0.70 / 0.85 /
    0.95, which is a factor that separates contracts rather than one that
    reports the hour.

    The population is whatever :func:`rank_contracts` was given -- the
    affordable, liquid, in-band candidates, which is the set being ranked and
    therefore the set the comparison is about. Contracts with no open interest
    to divide by contribute nothing to the median rather than a zero.
    """
    by_bucket: dict[int, list[float]] = {}
    for r in rows:
        if r.vol_oi is None or r.open_interest <= 0:
            continue
        by_bucket.setdefault(tenor_bucket(r.dte), []).append(r.vol_oi)
    return {b: (st.median(v), len(v)) for b, v in by_bucket.items()}


def _flow_factor(row: ContractRow, direction: str, *,
                 peers: tuple[float, int] | None = None) -> tuple[float, str]:
    """What this contract's own activity says, between 0 and 1.

    Volume above open interest means fresh positioning rather than existing
    holders trading among themselves. A call carries an upward lean and a put a
    downward one, but flow never says who opened the position or why, so the
    factor is capped well below 1 and a contract on the wrong side of the view
    is penalised rather than merely ignored.

    Measured **relative to the contract's own tenor** -- see
    `TYPICAL_VOL_OI_BY_DTE` for why a raw ratio scores expiry rather than
    activity -- and, where there are enough of them, relative to that tenor's
    contracts **in this snapshot**: ``peers`` is ``(median vol/OI, how many)``
    from :func:`flow_baselines`. Without it the measured table stands in, which
    is the answer a caller holding one contract can honestly give, and the
    reason line names which of the two was used.
    """
    if row.vol_oi is None or row.open_interest <= 0:
        return 0.5, "no open interest to compare volume against"
    agrees = (direction == "up" and row.right == "C") or \
             (direction == "down" and row.right == "P")
    if not agrees:
        return 0.35, f"a {row.right} does not express a {direction} view"

    if peers is not None and peers[1] >= MIN_FLOW_PEERS and peers[0] > 0:
        baseline, n = peers
        against = (f"the {baseline:.2f} median of {n} comparable contracts in "
                   f"this snapshot")
    else:
        baseline, against = typical_vol_oi(row.dte), f"the usual at {row.dte}d"
    relative = row.vol_oi / baseline if baseline > 0 else 0.0
    how = f"{row.vol_oi:.1f}x open interest, {relative:.1f}x {against}"
    if relative >= 2.0:
        return 0.95, f"volume is {how} -- heavy fresh positioning"
    if relative >= 1.2:
        return 0.85, f"volume is {how} -- fresh positioning"
    if relative >= 0.5:
        return 0.70, f"volume is {how} -- ordinary activity"
    return 0.55, f"volume is only {how} -- quiet"


def _precedent_factor(p: Precedent | None, direction: str) -> tuple[float, str]:
    """What history says about this kind of news, between 0 and 1.

    Absent or thin history returns exactly 1.0: it neither helps nor hurts. That
    is deliberate. A class the bot has never seen must not be treated as
    favourable, and must not be treated as disqualifying either.
    """
    if p is None:
        return 1.0, "no precedent recorded for this event class"
    if not p.sufficient:
        return 1.0, f"only {p.sample} past instances, too few to draw on"
    if not p.trustworthy:
        return 1.0, f"{p.sample} instances, shown but not acted on"
    if p.direction == direction:
        return p.confidence_adjustment, (
            f"history agrees: {p.up_rate:.0%} of {p.sample} moved {p.direction}"
        )
    if p.direction == "unclear":
        return 0.95, f"history is mixed across {p.sample} instances"
    return 0.70, (
        f"history disagrees: {p.sample} past instances mostly moved {p.direction}"
    )


GAMMA_DAMPED_FACTOR = 0.90
"""What a certain positive-gamma book costs a long-premium trade.

One notch, and a stated assumption rather than a measurement. There is no
resolved-trade sample to fit a curve to -- nothing adapts below thirty
observations -- so this is deliberately a single flat discount that is smaller
than the volatility re-weight's own 0.70 floor, chosen to be able to withdraw a
marginal trade and unable to do anything else. When thirty reflections have
resolved with the regime recorded on each, it can be measured; until then it
must not be tuned, because tuning it against ten trades is how an invented edge
gets into the product.
"""


def _gamma_factor(gamma: RegimeRead | None) -> tuple[float, str]:
    """What dealer positioning says about *buying premium*, between 0.90 and 1.0.

    `read_gamma_regime` ran on every cycle and reached no live decision: its
    only consumers were two paper lab books and one line of an LLM prompt. This
    is where it belongs, and the reading's own docstring says why -- it "bears
    on whether buying premium makes sense and on how wide a target is realistic
    -- never on which way to bet". Every order the proposer writes is a
    `Side.BUY`, a call on an up view or a put on a down one, so "is buying
    premium sensible in this book" is a question with the same answer for every
    candidate and no directional content at all.

    **It cannot supply direction, structurally.** This function is handed the
    regime read and nothing else: no direction, no contract, no side. There is
    no argument through which a view on which way the stock goes could be
    expressed, which is the same enforcement the model boundary uses -- by
    signature and by test, not by convention.

    **It cannot create a trade.** The ceiling is exactly 1.0. A positive-gamma
    book discounts a long-premium trade because dealer hedging damps realised
    movement, which is the thing the trade needs. A negative-gamma book is
    *recorded* and priced at neutral rather than rewarded: paying a bonus for it
    would let a volatility reading push a contract over the act threshold, and
    there is no measured basis for one. That is the asymmetry `apply_volatility`
    already has, for the same reason.

    Three readings score neutral, each for a stated reason rather than silently:

    * **Absent** -- the caller supplied no read. An unobserved volatility regime
      is not evidence against a trade, so it is 1.0, and the absence is written
      into the reasons so an unwired caller is visible on the dashboard instead
      of looking like a determined neutral.
    * **Undetermined** -- the flip band straddles spot. `read_gamma_regime`
      refuses to guess there and so does this.
    * **Contradicted** -- the flip level and the net GEX sign disagree, as they
      did on 2026-09-04 when spot sat 0.7% above the flip while net GEX was
      -$101.8M. `RegimeRead.is_certain` already refuses to resolve that by
      preference; charging one side of it here would resolve it by the back
      door.
    """
    if gamma is None:
        return 1.0, "no gamma regime read supplied; dealer positioning not priced"
    if gamma.regime is GammaRegime.UNKNOWN:
        return 1.0, f"gamma regime undetermined, not priced: {gamma.describe()}"
    if not gamma.agrees:
        return 1.0, (
            f"gamma regime not priced: the flip says {gamma.regime} while net GEX "
            f"is ${gamma.net_gex / 1e6:+.0f}M -- the two measures disagree")
    if gamma.regime is GammaRegime.POSITIVE:
        return GAMMA_DAMPED_FACTOR, (
            f"positive gamma ({abs(gamma.distance or 0):.1%} above the flip at "
            f"${gamma.flip:.2f}): dealers dampen moves, so premium bought here has "
            f"to work against the hedging")
    return 1.0, (
        f"negative gamma ({abs(gamma.distance or 0):.1%} below the flip at "
        f"${gamma.flip:.2f}): dealers amplify moves, recorded but not rewarded")


def _capped(conviction: Conviction, ceiling: float) -> Conviction:
    """Hold the conviction under the capability ladder's ceiling.

    The ceiling used to be applied inside ``score_cluster`` alone, which scores
    **news**. So on an L3_REDUCED cycle -- ceiling 0.75, the ladder's own
    statement that this system is not fit to be confident -- the chart path was
    uncapped and still reached 0.884 at RSI 88, and a degraded bot opened a
    position on the one path that had no ceiling at all. Applied to the combined
    score rather than per path, because two agreeing paths each at the ceiling
    combine above it.
    """
    if ceiling >= 1.0 or conviction.score <= ceiling:
        return conviction
    return dataclasses.replace(
        conviction, score=ceiling,
        why=f"{conviction.why}; held at the {ceiling:.0%} capability ceiling")


@dataclass(frozen=True, slots=True)
class ContractSignal:
    """One contract, scored, with every factor visible."""

    row: ContractRow
    direction: str
    confidence: float
    news_factor: float
    flow_factor: float
    precedent_factor: float
    regime_factor: float
    data_factor: float
    action: str
    quantity: int
    conviction_factor: float = 1.0
    """The strongest evidence path's score -- what actually entered the product.

    Distinct from ``news_factor``, which stays the raw news reading. When the
    chart carries a trade the two differ sharply (0.78 against 0.19), and
    recording only the news would make the decision unreadable afterwards.
    """

    gamma_factor: float = 1.0
    """What the gamma regime charged this long-premium trade, 0.90 to 1.0.

    Recorded on every signal, like every other factor, so a decision can be read
    back to the evidence that made it. 1.0 means neutral *for a stated reason* --
    absent, undetermined, or contradicted -- and the reason is in ``reasons``.
    """

    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    carried_by: str = "news"
    """Which evidence path produced the conviction: news, chart, or both.

    Recorded on every signal and carried into the reflection, so the learning
    loop grades the paths separately. Without it they average into one number and
    a path that never works cannot be told from one that always does -- which is
    the whole cost of allowing more than one route to the threshold.
    """

    agreement: str = "single"
    """Whether the paths agreed, conflicted, or only one had a view."""

    mark_basis: str = "recorded"
    """Which view of the book this candidate was priced against.

    ``"recorded"`` — the book's own mid, fifteen minutes old. ``"shifted"`` —
    freshmark corrected it towards the live underlying. Recorded rather than
    inferred, and recorded on the signal rather than only on the order, because
    the dashboard's signals panel and the decision record are where "why did it
    buy that" is answered afterwards, and neither could previously say whether
    the price behind a candidate was one the market printed.

    It changes no factor and no score — see this module's own docstring, and the
    regression test that asserts the score is bit-identical either way.
    """

    mark_shift: float = 0.0
    """Dollars per share the correction moved this contract's mark. Zero when
    the basis is recorded."""

    @property
    def is_actionable(self) -> bool:
        return self.action in ("buy", "sell") and not self.blockers

    def describe(self) -> str:
        if self.blockers:
            return f"{self.row.strike:.0f}{self.row.right}: blocked, {self.blockers[0]}"
        return (
            f"{self.row.strike:.0f}{self.row.right} exp {self.row.expiry} "
            f"{self.confidence:.0%} -> {self.action} {self.quantity}"
        )


def score_contract(
    row: ContractRow,
    reading: ConfidenceReading,
    *,
    precedent: Precedent | None = None,
    regime: Regime | None = None,
    data: DataAccuracy | None = None,
    gamma: RegimeRead | None = None,
    act_threshold: float = ACT_THRESHOLD,
    chart_cap: float = 1.0,
    mark: Mark | None = None,
    flow_peers: tuple[float, int] | None = None,
) -> ContractSignal:
    """Score one contract against every evidence path that has a view.

    ``chart_cap`` bounds what **any chart read** may contribute, whatever the
    path carrying it is called -- see
    :func:`~tbot.compute.conviction.held_under_chart_cap`. It is 1.0 with no
    money at risk, where the point is to find out whether the chart works, and
    :func:`~tbot.compute.conviction.effective_chart_cap` of the acting
    threshold once money is real, where the measured evidence says the chart
    may act as a tiebreaker and must not open a position alone.

    ``gamma`` is the book's dealer-positioning read. It is a *quality* term on
    the trade -- whether buying premium makes sense in this book -- and never a
    view on direction; see :func:`_gamma_factor`. Omitting it scores 1.0 and
    says so in the reasons.

    ``flow_peers`` is this contract's tenor bucket as it stands in the snapshot
    being ranked -- ``(median vol/OI, how many contracts)`` from
    :func:`flow_baselines`, which :func:`rank_contracts` computes once per
    cycle. Omitting it falls back to the measured table, which is the honest
    answer for a caller holding one contract and no population: a baseline
    cannot be derived from a sample of one.

    ``mark`` is this contract's freshness-corrected mark, and it is **recorded,
    never scored**. It enters no factor and no product; it sets ``mark_basis``
    and one line of ``reasons`` so a decision can be read back to the view of
    the book it was taken on. Structurally recorded rather than by convention:
    the value is used in exactly one expression below and it is a string.
    """
    reasons: list[str] = []
    blockers: list[str] = list(reading.blockers)

    # News is evidence, not a gate. It used to enter the product as a multiplier,
    # so a clear technical setup during a quiet news week scored 0.16 against a
    # 0.75 threshold and could never trade -- and Tesla files an 8-K a median of
    # 21 days apart, so that was most days. See compute/conviction.py.
    news = reading.confidence
    # The reading enters under its OWN provenance. It used to enter as "news"
    # whatever produced it, so a structural thesis -- which has no headline at
    # all, and takes its direction from the chart -- was scored as an
    # independent news witness beside `chart_path` and recorded as
    # `carried_by="news+chart"`. `combine_paths` now refuses to let two readings
    # of one instrument corroborate each other.
    paths = [reading_path(news, reading.direction, reading.band,
                          name=getattr(reading, "carried_by", "news") or "news")]
    if regime is not None:
        paths.append(chart_path(regime, cap=chart_cap))
    # `chart_cap` goes to `combine_paths` as well as to `chart_path`, and the
    # second one is the one that binds. Capping the function called
    # `chart_path` capped nothing: `structural_reading` reads the same bars,
    # enters here under the name "structure" at up to 0.80, and
    # `_one_per_instrument` keeps the STRONGER of the two readings of one
    # instrument -- so the capped path was discarded and the uncapped one
    # survived. Measured at the shipped live pairing (0.44 bar, 0.35 cap, data
    # 0.841, RSI 72, cheap front): 0.2796 and a hold through the chart path,
    # 0.6392 and a BUY through the structural one, from the same chart.
    conviction = _capped(combine_paths(paths, chart_cap=chart_cap),
                         getattr(reading, "ceiling", 1.0))
    direction = conviction.direction
    reasons.append(conviction.why)

    # What a chart-carried direction is conditioned on, recorded on the signal
    # because nothing else records it. `Regime.direction` returns "up" or
    # "unclear" and has no "down" leg -- correctly, since the leg it used to
    # have rested on the overlapping-window sample the bar study discards,
    # while the independent sample says oversold goes *up* 56.0% of 50
    # observations against a 48.7% base. The consequence was never written
    # down: both non-news paths take their direction from here, so an up view
    # has three routes to the threshold and a down view has exactly one, a
    # clustered headline above the 0.40 news floor with bearish polarity.
    # docs/gaps.md 6 records "every one a call, no put has ever been bought"
    # and concludes it "cannot be bought or coded -- only traded". Two thirds
    # of it is coded, and without this line the readiness gate would promote a
    # book that has never been tested against a falling tape on a sample that
    # could not contain one.
    #
    # `carried_by` is a single path name for "single" and "conflicted" and a
    # join for "agreed", so a lookup that misses is exactly the case where an
    # independent witness also held the direction and the conditioning does not
    # apply.
    if (direction in ("up", "down")
            and INSTRUMENT_READ_BY.get(conviction.carried_by) == "chart"):
        reasons.append(
            "the chart can only ever originate an up view, so this is an "
            "up-chart observation and not a two-sided one")

    flow, flow_why = _flow_factor(row, direction, peers=flow_peers)
    reasons.append(flow_why)

    prec, prec_why = _precedent_factor(precedent, direction)
    reasons.append(prec_why)

    if regime is None:
        reg, reg_why = 1.0, "no chart read available"
    elif conviction.counts_the_chart:
        # The chart has already moved this score, so applying `regime.factor` on
        # top counts one reading of one instrument twice. Measured on a live
        # example: the chart supplied "RSI 82, momentum and extension agree" for
        # a conviction of 0.78, and the same chart then multiplied by 0.85 for
        # "already overbought, so the move may be late" -- one reading both
        # raising and lowering one score.
        #
        # `regime.factor` asks "the direction came from somewhere else -- does
        # the chart agree?", which is a question with no meaning when the chart
        # is where the direction came from.
        #
        # The test is `counts_the_chart` rather than the carrying path's name,
        # because a *disagreeing* chart is counted too and the name does not say
        # so. Measured: news at 0.90 against a directional chart at RSI 18 was
        # discounted to 0.63 by CONFLICT_PENALTY and then multiplied by 0.88
        # again for "momentum is falling, against a up view" -- 0.616 of the
        # news score from one observation of one instrument, priced twice.
        reg = 1.0
        reg_why = ("chart already counted as the conviction"
                   if conviction.agreement != "conflicted" else
                   "chart already counted: the conviction was discounted for "
                   "the disagreement")
    else:
        reg, reg_why = regime.factor(direction)
    reasons.append(reg_why)

    # Computed from the regime read alone, deliberately: it is handed no
    # direction and no contract, so it cannot express a view on which way the
    # stock goes even by mistake.
    gam, gam_why = _gamma_factor(gamma)
    reasons.append(gam_why)

    data_factor = data.score if data is not None else 0.5
    if data is None:
        reasons.append("no data-quality assessment; assumed poor")
    else:
        reasons.append(f"data accuracy {data.score:.0%} ({data.label})")
        if not data.is_tradeable:
            blockers.append(f"data accuracy {data.score:.0%} is too low to price a trade")

    # The conviction replaces news in the product. Everything after it is a
    # *quality* term -- can this contract be traded, and is the data good enough
    # -- rather than another independent opinion about direction.
    confidence = min(1.0, conviction.score * flow * prec * reg * gam * data_factor)

    # Recorded after the product is closed, deliberately: there is no line above
    # this one where a mark could reach a factor, and putting the read here
    # makes that visible rather than merely true.
    if mark is not None and mark.is_modelled:
        reasons.append(
            f"priced on a mark corrected {mark.shift:+.2f} towards the live "
            f"underlying (modelled, not recorded; the score does not use it)")
    elif mark is not None:
        reasons.append(f"priced on the book's recorded mid, "
                       f"{mark.effective_age_s / 60:.0f} minutes old")

    if direction not in ("up", "down"):
        blockers.append("no clear direction")
    if reading.action is Action.BLOCKED:
        blockers.append("risk reading blocked this")
    if row.friction is None:
        blockers.append("friction not computable from this quote")

    if blockers or confidence < act_threshold:
        action, quantity = "hold", 0
        if not blockers and confidence < act_threshold:
            reasons.append(
                f"{confidence:.0%} is below the {act_threshold:.0%} threshold to act"
            )
    else:
        # One contract. Size comes from the threshold being cleared, not from
        # how far above it the score sits: a 92% score is not four times better
        # than a 78% one, and treating it that way is how positions get large.
        action = "buy" if direction == "up" else "sell"
        quantity = 1

    return ContractSignal(
        row=row, direction=direction, confidence=round(confidence, 4),
        news_factor=round(news, 4),
        conviction_factor=round(conviction.score, 4),
        flow_factor=round(flow, 4),
        precedent_factor=round(prec, 4), regime_factor=round(reg, 4),
        gamma_factor=round(gam, 4), data_factor=round(data_factor, 4),
        action=action, quantity=quantity, reasons=reasons, blockers=blockers,
        carried_by=conviction.carried_by, agreement=conviction.agreement,
        mark_basis=mark.basis if mark is not None else "recorded",
        mark_shift=round(mark.shift, 4) if mark is not None else 0.0,
    )


def rank_contracts(
    rows: list[ContractRow],
    reading: ConfidenceReading,
    *,
    precedent: Precedent | None = None,
    regime: Regime | None = None,
    data: DataAccuracy | None = None,
    gamma: RegimeRead | None = None,
    act_threshold: float = ACT_THRESHOLD,
    show_threshold: float = SHOW_THRESHOLD,
    chart_cap: float = 1.0,
    marks: dict[str, Mark] | None = None,
) -> list[ContractSignal]:
    """Score every contract, best first, dropping the hopeless ones.

    ``gamma`` is one read of the whole book, so it is the same for every row; it
    is passed down rather than applied here so that the factor and its reason
    are recorded on each signal beside the others.

    ``marks`` is :attr:`MarketView.marks`, the freshness-corrected book. It is
    carried for provenance and changes no score and no order: measured on the
    live chain over 185 candidates, the largest change in confidence from
    supplying it was 0.000000, and a regression test holds that at zero.
    """
    # One pass over the rows that are about to be ranked, before any of them is
    # scored. This is the same-day answer to "what is usual for this tenor",
    # and it has to be computed from the population rather than looked up: the
    # table it replaces was measured over whole prior sessions, so at 09:48 ET
    # it put 67 of 74 affordable candidates on the "quiet" floor and the one
    # per-contract term in the product stopped separating contracts at all.
    baselines = flow_baselines(rows)
    signals = [
        score_contract(r, reading, precedent=precedent, regime=regime, data=data,
                       gamma=gamma, act_threshold=act_threshold,
                       chart_cap=chart_cap,
                       flow_peers=baselines.get(tenor_bucket(r.dte)),
                       mark=marks.get(r.occ_symbol) if marks else None)
        for r in rows
    ]
    signals = [s for s in signals if s.confidence >= show_threshold or s.is_actionable]
    signals.sort(key=lambda s: -s.confidence)
    return signals


def apply_volatility(
    signals: list[ContractSignal],
    vols: dict[dt.date, object] | None,
    *,
    act_threshold: float = ACT_THRESHOLD,
) -> list[ContractSignal]:
    """Re-weight ranked signals by how the option is priced against realised.

    Applied after ranking rather than inside :func:`score_contract`, which sees
    one contract at a time and has no view of the term structure. Bounded
    0.70-1.10 by ``VolReading.buyer_factor``, so it can discourage or mildly
    encourage and never carry a trade alone. Measured 2026-09-04: the zero-day
    contract carried a 13.5-point volatility premium over realised while every
    expiry from five days out was priced below it.

    ``act_threshold`` is a parameter, and it is the reason this function moved
    here from the application wiring. ``action`` is a stored field rather than a
    property, so it has to be recomputed alongside the confidence that produced
    it — replacing one without the other leaves a downgraded signal still saying
    "buy", the worst possible direction for that error. But the recompute was
    hardcoded to the live ``ACT_THRESHOLD`` of 0.75 while ``rank_contracts`` had
    been called at the learning threshold of 0.55, so the two disagreed by
    exactly the range the learning run exists to explore: a signal scored 0.60,
    ranked "buy", then re-weighted by a cheap expiry to 0.66 and silently turned
    back to "hold". It only bit where a volatility factor actually applied,
    which is precisely the CHEAP front expiry the structural thesis is built
    around. One threshold, passed in by the caller that chose it.

    The re-weighting can withdraw an action and never create one: a signal that
    failed its own threshold on the evidence is not lifted over it by a
    relative-value multiplier capped at 1.10. That asymmetry is deliberate and
    unchanged.
    """
    out: list[ContractSignal] = []
    for sig in signals:
        vol = vols.get(sig.row.expiry) if vols else None
        if vol is None:
            out.append(sig)
            continue
        f = vol.buyer_factor
        if f == 1.0:
            out.append(sig)
            continue
        conf = round(min(1.0, sig.confidence * f), 4)
        if sig.blockers or conf < act_threshold:
            action, quantity = "hold", 0
        else:
            action, quantity = sig.action, sig.quantity
        out.append(dataclasses.replace(
            sig, confidence=conf, action=action, quantity=quantity,
            reasons=[*sig.reasons, f"volatility {vol.richness} ({f:.2f}x)"],
        ))
    out.sort(key=lambda s: -s.confidence)
    return out
