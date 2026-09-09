"""One chain fetch, read once, shared by everything that decides on it.

The Strategy Lab runs several books against the same instant of market data. The
obvious implementation gives each book the snapshot and lets it work — and that
is wrong twice over.

**It is slow in the place that matters.** Measured on the live Cboe chain,
2026-09-08: 4,704 quotes, of which 742 sit within 45 days and 25% of spot. The
gamma flip alone reprices the whole book at 25 spot levels for each of four
minimum-days-to-expiry floors, and ``assess_volatility`` walks every quotable
contract. Doing that once per book multiplies the expensive half of the cycle by
the number of books, inside a 60-second budget that already spends 15 minutes'
worth of Cboe delay before it starts.

**It lets the books disagree about what they saw.** Two books scoring the same
contract from separately-computed gamma and volatility readings are not running
the same experiment, and the difference between them stops being the strategy.

So the reading happens once, here, and is handed to every consumer: the live
proposer and each lab book alike. What varies between books is what they do with
it, never what they saw.

:meth:`MarketView.affordable` is the other half. It applies every **hard**
constraint — tenor, cost, liquidity, delta — *before* any scoring, and it is the
single implementation of that filter. The rule is the repository's own, paid for
twice: ranking first and filtering second put contracts the account could never
afford at the top of every list, and a proposer whose liquidity test disagreed
with R3's proposed a contract the risk engine rejected on every cycle.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass, field

from tbot.compute.confidence import ConfidenceReading, DataAccuracy, assess_data, explain
from tbot.compute.contracts import ContractRow, week_table
from tbot.compute.flow import is_unusual
from tbot.compute.gex import RegimeRead, read_gamma_regime
from tbot.compute.polarity import direction_for_cluster
from tbot.compute.regime import Regime
from tbot.compute.repricer import VolSurface, build_surface
from tbot.compute.timeto import market_date
from tbot.compute.volatility import Richness, VolReading, assess_volatility, realised_vol
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.events import classify_timing, is_in_event_window
from tbot.data.news import NewsCluster, score_cluster
from tbot.risk.rules import passes_liquidity

__all__ = [
    "MarketView",
    "build_view",
    "chart_only_reading",
    "hourly_sigma",
    "structural_reading",
]

NEWS_FLOOR = 0.40
"""Cluster confidence below which news carries no view.

Not a gate on trading — the structural and chart paths exist for exactly the
quiet-news case — only the bar a story has to clear before it is allowed to
supply the direction.
"""

SESSION_HOURS = 6.5
"""Regular-session hours, the divisor that turns an annual volatility into an
hourly one. Deliberately the nominal session rather than the one in progress:
an early close shortens the day without slowing the arithmetic of a move."""


def hourly_sigma(spot: float, annual_vol: float | None) -> float | None:
    """One standard deviation of underlying movement over one trading hour.

    ``None`` when there is no volatility estimate, never a default. This number
    decides whether a book's profit target is reachable inside its holding
    window, and a guessed one would make an unreachable target look routine.

    Measured 2026-09-08: spot $356.55 against 21-day realised volatility of
    48.8% gives $4.30. The repository's earlier figure, measured directly from
    five-minute bars on a 43.1% day, was $3.49 where this expression gives
    $3.76. The 7% gap is recorded rather than reconciled: one is a realised
    estimate scaled by the square root of time and the other is an observed
    hourly dispersion, and they are not the same quantity.
    """
    if annual_vol is None or annual_vol <= 0 or spot <= 0:
        return None
    return spot * annual_vol / math.sqrt(252.0 * SESSION_HOURS)


def structural_reading(vols: dict[dt.date, VolReading], chart: Regime | None,
                       accuracy: DataAccuracy | None, *,
                       ceiling: float = 1.0,
                       in_event_window: str | None = None,
                       ) -> ConfidenceReading | None:
    """A thesis built from market structure alone, when there is no news.

    Deliberately hard to satisfy, and capped well below what news can reach.
    Three conditions must all hold, which follows the Arena guide's shape — a
    stack of gates, not a blended score — rather than letting a weak reading
    accumulate its way into a trade:

    1. The front expiry must be **cheap** against realised volatility. A buyer
       paying a premium needs a reason, and "no news" is not one.
    2. The chart must give a direction. It may not originate a trade on its own —
       measured over 4,626 five-minute and 5,085 hourly bars, 42 rules produced
       exactly one survivor once overlapping windows were removed, which is what
       chance alone predicts — but it is the only directional input available
       here, so without it there is nothing to express.
    3. The data must be good enough to trust at all.

    The ceiling is 0.80. That is not a tuned value: it is below the 0.90 STRONG
    band, so a structural thesis can never reach full size, and above the 0.75
    act threshold, so it can trade when everything aligns.

    ``ceiling`` is the capability ladder's, and ``in_event_window`` the blackout
    the caller has already resolved. Both used to reach the news path only, so a
    degraded bot inside an earnings blackout could still open a structural
    position: neither the ladder's ceiling nor the blackout knew this path
    existed.
    """
    if accuracy is None or not accuracy.is_tradeable:
        return None
    if chart is None:
        return None
    direction = chart.direction if hasattr(chart, "direction") else None
    if direction not in ("up", "down"):
        return None
    front = next(iter(vols.values()), None) if vols else None
    if front is None or front.richness is not Richness.CHEAP:
        return None
    return explain(
        min(0.80, 0.80 * front.buyer_factor / 1.10, ceiling),
        direction=direction, timing="unscheduled", components={},
        sources=["market structure"], data=accuracy,
        in_event_window=in_event_window, carried_by="structure",
        ceiling=ceiling,
    )


def chart_only_reading(chart: Regime | None,
                       accuracy: DataAccuracy | None, *,
                       ceiling: float = 1.0,
                       in_event_window: str | None = None,
                       ) -> ConfidenceReading | None:
    """A reading carried by the chart alone, for the quiet-news case.

    Deliberately thin. It supplies a *direction* and a low confidence, and the
    real scoring happens in `score_contract`, where the conviction model weighs
    the chart against whatever else has a view and the capability ceiling and
    the learning-mode cap both apply.

    Returns None unless the chart genuinely has a view. `Regime.direction` is
    strict -- momentum and extension must agree -- so an ordinary session
    produces nothing here, which is correct: measured live at RSI 50.9 the
    chart says "unclear", and a bot that traded on that would be trading on
    noise with a number attached.
    """
    if accuracy is None or not accuracy.is_tradeable:
        return None
    direction = getattr(chart, "direction", None) if chart is not None else None
    if direction not in ("up", "down"):
        return None
    return explain(
        min(0.20, ceiling),   # a floor, not a forecast: score_contract does the work
        direction=direction, timing="unscheduled", components={},
        sources=["chart"], data=accuracy,
        in_event_window=in_event_window, carried_by="chart", ceiling=ceiling,
    )


@dataclass(frozen=True, slots=True)
class MarketView:
    """Everything derivable from one snapshot, computed once.

    Frozen because it is shared. A book that could edit the view would be
    editing what every other book sees, and the difference between two books
    would stop being their rules.
    """

    now: dt.datetime
    asof: dt.date
    snapshot: ChainSnapshot
    accuracy: DataAccuracy
    gamma: RegimeRead
    chart: Regime | None
    vols: dict[dt.date, VolReading]
    surface: VolSurface
    """The volatility surface, fitted once.

    Every consumer that reprices a quote needs one, and fitting it walks the
    whole book solving implied volatilities. Building it per book -- or once in
    the proposer and again in the lab -- is the same waste the rest of this
    class exists to remove."""

    rows: tuple[ContractRow, ...]
    quotes: dict[str, OptionQuote]
    reading: ConfidenceReading | None = None
    cluster: NewsCluster | None = None
    carried_by: str = "none"
    """Which path supplied the direction: news, structure, chart, or none.

    Recorded at the moment the belief is formed. Inferring it afterwards from
    the factor values would be a reconstruction, and a reconstruction of the
    thing being measured is not a measurement.
    """

    realised_vol: float | None = None
    sigma_hourly: float | None = None
    unusual: frozenset[str] = field(default_factory=frozenset)
    """Contracts meeting the public unusual-activity rule, from
    :func:`tbot.compute.flow.is_unusual`. Recorded against every lab decision
    rather than scored on: flow already enters the product through
    ``_flow_factor``, and counting it twice would be double-weighting one
    observation."""

    notes: list[str] = field(default_factory=list)

    @property
    def has_direction(self) -> bool:
        return self.reading is not None and self.reading.direction in ("up", "down")

    def quote(self, occ_symbol: str) -> OptionQuote | None:
        return self.quotes.get(occ_symbol)

    def affordable(
        self,
        *,
        config: dict,
        max_cost: float,
        dte_min: int = 0,
        dte_max: int = 45,
        delta_min: float | None = None,
        delta_max: float | None = None,
        limit: int = 400,
    ) -> list[ContractRow]:
        """Contracts that clear every hard constraint, best-traded first.

        Hard constraints are applied **before** the ``limit`` truncates, not
        after, and that ordering is the whole point of the method. The
        repository has paid for the other order twice. Ranking first and
        filtering for affordability second put contracts the account could never
        buy at the top of every list and left 23 affordable contracts in the
        delta band unexamined for a full session. Separately, a proposer whose
        liquidity test was a copy of R3's rather than R3's own predicate ranked
        and proposed a contract the risk engine rejected on every single cycle,
        against a 30-second deadline.

        So the delta band is here too, even though R4 checks it again later: a
        candidate that R4 will certainly reject is a slot a tradeable one never
        gets. ``passes_liquidity`` is R3's own predicate, imported rather than
        reimplemented.

        Measured on the live chain 2026-09-08, spot $356.55: of 742 rows inside
        45 days and 25% of spot, 38 survive at 1-7 days under a $400 cap, 45 at
        8-21 days under $700, and 55 at 22-45 days under $1,000. All three are
        comfortably under the default limit, so the truncation binds on nothing
        once the hard constraints have run — which is exactly why it must run
        last.
        """
        rows, _funnel = self.affordable_funnel(
            config=config, max_cost=max_cost, dte_min=dte_min, dte_max=dte_max,
            delta_min=delta_min, delta_max=delta_max, limit=limit)
        return rows

    def affordable_funnel(
        self,
        *,
        config: dict,
        max_cost: float,
        dte_min: int = 0,
        dte_max: int = 45,
        delta_min: float | None = None,
        delta_max: float | None = None,
        limit: int = 400,
    ) -> tuple[list[ContractRow], dict[str, int]]:
        """:meth:`affordable`, and a count of what each stage removed.

        One implementation, two answers. The counts exist because "why is it not
        trading" is the one panel whose entire job is naming the true
        constraint, and it was naming the wrong one: a flat "no contract at or
        under $X" whatever the cause. Measured at the 2026-09-08 open, on the
        chain the bot was holding, there were 115 contracts in the window and
        **51 under the cap** -- affordability was not binding at all, and the
        liquidity gate had removed the rest. On that panel a specific, plausible
        and wrong answer is worse than none.

        Computing those counts separately would mean a second copy of this
        filter, and a diagnostic that drifts from the thing it diagnoses
        eventually explains a decision that was never made. So the survivors and
        the funnel come from the same loop, and the caller takes whichever it
        needs.
        """
        out: list[ContractRow] = []
        funnel = {"near": 0, "in_tenor": 0, "affordable": 0, "quoted": 0}
        for row in self.rows:
            funnel["near"] += 1
            if not (dte_min <= row.dte <= dte_max):
                continue
            funnel["in_tenor"] += 1
            if row.cost > max_cost:
                continue
            funnel["affordable"] += 1
            quote = self.quotes.get(row.occ_symbol)
            if quote is None:
                continue
            funnel["quoted"] += 1
            if not passes_liquidity(quote, config):
                continue
            if delta_min is not None or delta_max is not None:
                d = abs(row.delta)
                if delta_min is not None and d < delta_min:
                    continue
                if delta_max is not None and d > delta_max:
                    continue
            out.append(row)
            if len(out) >= limit:
                break
        return out, funnel


def build_view(
    snapshot: ChainSnapshot,
    clusters: list[NewsCluster] | None = None,
    *,
    now: dt.datetime | None = None,
    max_dte: int = 45,
    near_spot: float = 0.25,
    chart: Regime | None = None,
    daily_closes: list[float] | None = None,
    confidence_ceiling: float = 1.0,
    cross_source_error: float | None = None,
    sources_agreeing: int = 1,
) -> MarketView:
    """Read one snapshot completely, once.

    ``now`` defaults to the snapshot's own ingest time rather than the wall
    clock, deliberately: the proposer clocks off ``ingest_ts`` because news
    published after the snapshot is news from the proposer's future, and a view
    that dated itself differently would judge the same cluster's recency by a
    different clock than the decision does.

    The direction resolves through three paths in order — a corroborated story,
    then a structural thesis, then the chart alone — each with a lower ceiling
    than the last. News is a contributor rather than a gate: it used to be a
    gate, and since Tesla files an 8-K a median of 21 days apart, that meant
    nothing could trade on most days however strongly everything else lined up.
    """
    at = now or snapshot.ingest_ts
    asof = market_date(snapshot.snapshot_ts)
    notes: list[str] = []

    accuracy = assess_data(snapshot, cross_source_error=cross_source_error,
                           sources_agreeing=sources_agreeing)
    gamma = read_gamma_regime(snapshot, asof)
    vols = assess_volatility(snapshot, asof, daily_closes=daily_closes)
    rv = realised_vol(daily_closes or [], 21)
    if rv is None:
        notes.append("no realised-volatility baseline; target reachability is "
                     "unmeasurable and scores neutral rather than favourable")

    # One table, unbounded, so every consumer filters the same population. The
    # limit lives in `affordable`, after the hard constraints, never here.
    rows = tuple(week_table(snapshot, asof, max_dte=max_dte,
                            limit=len(snapshot.quotes) or 1, near_spot=near_spot))
    surface = build_surface(snapshot, asof)
    quotes = {q.occ_symbol: q for q in snapshot.quotes}

    window = is_in_event_window(at)
    best: ConfidenceReading | None = None
    best_cluster: NewsCluster | None = None
    for cluster in clusters or []:
        score = score_cluster(cluster, at, ceiling=confidence_ceiling)
        if score.confidence < NEWS_FLOOR:
            continue
        direction = direction_for_cluster(cluster)
        if direction == "unclear":
            continue
        reading = explain(
            score.confidence, direction=direction,
            timing=classify_timing(cluster, now=at),
            components=score.components, sources=sorted(cluster.origins),
            data=accuracy, in_event_window=window.name if window else None,
            carried_by="news", ceiling=confidence_ceiling,
        )
        if best is None or reading.confidence > best.confidence:
            best, best_cluster = reading, cluster

    # The blackout and the capability ceiling reach every path, not just news.
    # They used to be arguments to this one `explain` call, so a structural or
    # chart-carried cycle -- which is most cycles, since Tesla files an 8-K a
    # median of 21 days apart -- was neither capped by the ladder nor stopped by
    # an earnings blackout.
    blackout = window.name if window else None
    carried_by = "news"
    if best is None:
        best, best_cluster, carried_by = structural_reading(
            vols, chart, accuracy, ceiling=confidence_ceiling,
            in_event_window=blackout), None, "structure"
    if best is None:
        best, carried_by = chart_only_reading(
            chart, accuracy, ceiling=confidence_ceiling,
            in_event_window=blackout), "chart"
    if best is None:
        carried_by = "none"
        notes.append(f"no news cluster above the {NEWS_FLOOR:.0%} floor, no "
                     f"structural thesis, and no chart direction")

    return MarketView(
        now=at, asof=asof, snapshot=snapshot, accuracy=accuracy, gamma=gamma,
        chart=chart, vols=vols, surface=surface, rows=rows, quotes=quotes,
        reading=best,
        cluster=best_cluster, carried_by=carried_by, realised_vol=rv,
        sigma_hourly=hourly_sigma(snapshot.spot, rv),
        unusual=frozenset(q.occ_symbol for q in snapshot.quotes if is_unusual(q)),
        notes=notes,
    )
