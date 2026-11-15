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

**Entry candidates are priced against the same 900-second-old book that the exit
path corrects, and until now nothing corrected them.** ``shift_marks`` was
called with ``only=set(held)``, so the freshness correction reached the book the
bot already owned and never the book it was about to buy. Measured on the live
Nasdaq chain, 2026-09-10 18:24 UTC, book $365.3975 against a live $366.05:

* **The ranking does not move at all.** Scored through the real
  ``rank_contracts`` and ``apply_volatility``, the largest change in confidence
  across every contract present in both runs was **0.000000**. That is not luck.
  ``score_contract`` reads volume, open interest, tenor, side and the evidence
  paths; it never reads a premium, a mid or a cost, so a correction to the mark
  is arithmetically invisible to it. The gap is smaller than it looks in exactly
  the place people look first.
* **The tradeable set barely moves.** Of 185 candidates under the $800 cap, the
  correction removes 2 and would admit 4 more — about 1% either way.
* **The entry limit moves by more than the entire cost budget.** Of the 185, 34
  sit inside freshmark's 0.30-0.65 delta band, and their limits are wrong by a
  median of **$25.08 per contract**, p90 $34.18, max $40.76 — against a median
  round-trip friction of **$10.00** on the same contracts. On 19 of the 34 the
  stale limit sits *below* the true live ask, which is the flattered entry the
  operator saw on 2026-09-09: $2.83 paid for a contract then worth $3.085.

So the correction belongs on the **price**, not on the score. Measured over 724
regular-session fifteen-minute pairs from 2026-09-07, the underlying's move
clears freshmark's $0.25 minimum on 80.2% of cycles, median $0.64 and p90 $2.11
— worth $30.44 and $100.22 a contract at a delta-0.475 candidate.

Two rules keep that from becoming a loosening, and both are the repository's own
pessimism rather than new policy:

* :meth:`MarketView.entry_cost` takes the **worse** of the recorded and
  corrected cost, so the affordability cap can only ever remove a contract the
  correction has made expensive, never admit one it has made look cheap. The
  fill may still be struck against the recorded ask, so a cap relaxed on a
  modelled price would be a cap relaxed on a price nothing has to honour.
* :func:`entry_limit` takes the **worse** (higher) of the recorded and corrected
  ask, mirroring ``SimulatedBroker._fill_price`` exactly. The correction can
  therefore make a buy limit *reach* the market and can never make it rest
  short — "round in the direction that fills" — and because the simulator
  charges the worse of the same two views, it can never buy a flattered fill
  either. Measured today: 19 of 185 limits raised, median $25.29, 166 untouched.

And one guard keeps the raise from becoming a bypass. :func:`entry_limit`
returns a **larger** number than ``marketable_limit`` cleared, so it re-applies
that method's own fair-value ceiling to the price it actually issues. The two
are not redundant: the repricer's buffer already carries one standard deviation
of underlying move over the age of the book, so a correction inside one sigma
lands inside the band and passes, and only a move past it -- a gap open, a
halt-reopen, a news print -- is refused. Measured on the 2026-09-03 capture at
900 seconds of staleness, the guard refuses nothing at the p25, median, p75 and
p90 fifteen-minute moves, and at $5.00 and $12.32 it refuses six limits that
would each have been offered $57 to $312 a contract above the repricer's own
fair value -- 1.2x to 6.8x an entire $15-46 round trip.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
import statistics as st
from dataclasses import dataclass, field

from tbot.compute.confidence import (
    ConfidenceReading,
    DataAccuracy,
    TradeableBand,
    assess_data,
    explain,
)
from tbot.compute.contracts import ContractRow, week_table
from tbot.compute.flow import is_unusual
from tbot.compute.freshmark import Mark, refusal_reason, shift_marks
from tbot.compute.gex import RegimeRead, read_gamma_regime
from tbot.compute.polarity import direction_for_cluster
from tbot.compute.regime import Regime
from tbot.compute.repricer import RepricedQuote, VolSurface, build_surface, round_to_tick
from tbot.compute.timeto import market_date
from tbot.compute.volatility import (
    CHEAP_FACTOR,
    TRADING_DAYS,
    Richness,
    VolReading,
    assess_volatility,
    reading_dte,
    realised_vol,
)
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.events import classify_timing, is_in_event_window
from tbot.data.news import NewsCluster, score_cluster
from tbot.risk.cost_gate import passes_cost_gate
from tbot.risk.rules import passes_liquidity

__all__ = [
    "EntryLimit",
    "MarketView",
    "build_view",
    "chart_only_reading",
    "entry_limit",
    "hourly_sigma",
    "structural_reading",
    "trimmed_realised_vol",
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


def trimmed_realised_vol(closes: list[float], window: int = 21) -> float | None:
    """The same 21-day estimate with its single most extreme day removed.

    Not a better estimate of volatility and not offered as one. It exists to be
    *disagreed with*: two defensible readings of the same window, and where
    they reach different verdicts about whether an option is cheap, the verdict
    belongs to one day rather than to the market. This repository's own rule is
    that a source which contradicts itself has the contradiction recorded
    rather than resolved by preference.

    **The history guard is the same one** ``realised_vol`` uses -- ``window +
    1`` closes -- and it has to be. It was written one observation wider, on
    the reasoning that "a window that has only just enough returns has none to
    spare", and that reasoning does not hold: at ``window + 1`` closes there
    are ``window`` returns, dropping one leaves ``window - 1``, and the return
    floor below accepts anything above ``window // 2``. What the extra
    observation actually bought was a silent hole: at exactly the minimum
    history ``realised_vol`` produced a CHEAP verdict and the check on it
    returned ``None``, so the guard did not run and nothing said so. It also
    made the control test vacuous --
    ``test_the_trimming_guard_runs_wherever_the_estimate_it_checks_does``
    fails the build if the two guards drift apart again.

    The return floor is one higher than ``realised_vol``'s, and that one *is*
    the trimming: after a day is dropped the estimate must still rest on as
    many returns as the untrimmed one needs.

    ``None`` rather than a number: an estimate that cannot be checked is not a
    checked estimate.
    """
    if len(closes) < window + 1:
        return None
    rets = [
        math.log(closes[i] / closes[i - 1])
        for i in range(len(closes) - window, len(closes))
        if closes[i - 1] > 0 and closes[i] > 0
    ]
    if len(rets) < window // 2 + 1:
        return None
    middle = st.median(rets)
    worst = max(range(len(rets)), key=lambda i: abs(rets[i] - middle))
    kept = [r for i, r in enumerate(rets) if i != worst]
    return st.pstdev(kept) * math.sqrt(TRADING_DAYS)


def _cheap_survives_trimming(vols: dict[dt.date, VolReading],
                             closes: list[float] | None,
                             window: int = 21,
                             ) -> tuple[dict[dt.date, VolReading], str | None]:
    """Refuse a CHEAP verdict that one day in the window owns.

    ``realised_vol`` is a 21-observation close-to-close standard deviation with
    no outlier handling and no exclusion of the event that caused the move. One
    large day enters the window, stays for 21 sessions and then leaves in a
    single day -- and it is *one scalar shared by every expiry*, so the whole
    term structure flips at once. It gates the only volatility judgement this
    system makes: ``Richness.CHEAP`` is the sole volatility precondition of
    :func:`structural_reading`, and ``buyer_factor``'s 1.10 is the only
    multiplier above 1.0 anywhere in the pipeline.

    So the permissive reading is at its most permissive in the month after a
    volatility event -- exactly when implied is falling because the event has
    passed and forward realised is about to collapse. That is the post-event
    long-premium trade, and it is the regime the six-trade record contains none
    of.

    Measured with the repository's own ``realised_vol`` against this capture's
    6-day expiry at 44.6% implied:

        21 ordinary 2.0% days           realised 31.7%   premium +12.8   RICH
        the same window, one -12% day   realised 53.1%   premium  -8.6   CHEAP
        that window, outlier removed    realised 31.8%   premium +12.8   RICH

    One day flips the gate and it stays flipped for 21 sessions. Date it: Tesla
    Q3 2026 earnings sit in this repository's own calendar at 2026-10-21 16:05
    ET and the blackout ends the next day, so on 2026-10-23 the gap is day one
    of the window, the front implied has crushed, and an upward gap leaves the
    five-minute chart rising and overbought.

    Only CHEAP is checked, and deliberately. RICH and FAIR discourage or do
    nothing, and a contaminated window that reads RICH is refusing a trade for
    a bad reason rather than taking one -- that is the safe side, and this
    repository does not loosen a gate to make it symmetrical. Where the verdict
    does not survive, ``realised`` is reported as **absent**: unknown is not
    favourable, ``Richness.UNKNOWN`` is documented as "not enough data to say,
    which is not fair", and ``buyer_factor`` already answers a neutral 1.0 to
    it.
    """
    trimmed = trimmed_realised_vol(closes or [], window)
    if trimmed is None:
        return vols, None
    refused: list[VolReading] = []
    out: dict[dt.date, VolReading] = {}
    for expiry, reading in vols.items():
        if (reading.richness is Richness.CHEAP
                and dataclasses.replace(
                    reading, realised=trimmed).richness is not Richness.CHEAP):
            refused.append(reading)
            out[expiry] = dataclasses.replace(reading, realised=None)
        else:
            out[expiry] = reading
    if not refused:
        return out, None
    raw = refused[0].realised or 0.0
    # What the guard measured and nothing more. This sentence used to end "a
    # +X% gap wider than the 5% fair band the verdict is drawn against", which
    # the code does not guarantee: the branch above fires whenever raw clears
    # the band and trimmed does not, so `raw - trimmed` is positive and can be
    # arbitrarily small. Reproduced at implied 40.0%, raw 45.01%, trimmed
    # 45.00% -- the note read "a +0.0% gap wider than the 5% fair band" and
    # that string reached the cycle result. Requiring the gap to exceed the
    # band instead would be the other repair and it is the wrong one: it lets
    # through every CHEAP verdict a *small* contamination owns, which is a
    # loosening of the only volatility gate this system has.
    note = (
        f"{len(refused)} of {len(vols)} expiries read cheap only because of "
        f"one day in the 21-session window: realised {raw:.1%} raw against "
        f"{trimmed:.1%} with that day removed, a {raw - trimmed:+.1%} "
        f"difference that is enough to move the verdict off cheap. Their "
        f"realised baseline is reported as unknown, so the structural thesis "
        f"refuses rather than treating it as favourable")
    return out, note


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
        min(0.80, 0.80 * front.buyer_factor / CHEAP_FACTOR, ceiling),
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

    marks: dict[str, Mark] = field(default_factory=dict)
    """Every quoted contract's mark, corrected where freshmark permits it.

    Computed once for the **whole** book rather than for the held names alone.
    That is the change: ``shift_marks`` reached the exit path through
    ``only=set(held)``, so a candidate was ranked, priced and bought against a
    book fifteen minutes old while the position it became was marked against a
    corrected one.

    It runs **unconditionally, for every caller**, including the Strategy Lab,
    the dashboard and the backtest, which pass no correction inputs and get a
    complete set of recorded marks — so the cost is paid on every view and is
    stated rather than assumed. Controlled, same snapshot and same code path
    with the correction on and off, median of 7 over the 4,720-quote 2026-09-03
    capture: the whole-book ``shift_marks`` walk is **4.4 ms**, and
    ``build_view`` end to end is **175 ms either way** — the difference is
    below the run-to-run noise, because the volatility surface fit dominates
    the method. A reviewer measured the same comparison on other hardware at
    10.2 ms and +3 ms; both are immaterial against a 60-second cycle and a
    15-second ingest budget, and neither is the ~2 s figure that would make
    this a question. The dictionary itself is one entry per quoted contract.

    Every quoted contract is present whether or not it was corrected, so a
    reader never has to guess why one is missing — a contract outside the delta
    band, and every contract on a cycle a guard refused, comes back with
    ``basis="recorded"`` on the book's own mid. That is the safe state and it is
    the common one: measured today, 226 of 2,390 marks were corrected, and on
    the 146 of 852 snapshots Cboe won, none were.
    """

    correction_refused_because: str | None = None
    """Why no mark on this snapshot could be corrected, in words, or ``None``.

    freshmark's own sentence, from :func:`freshmark.refusal_reason`, so the
    view, the loop's log line and the dashboard cannot drift apart about why the
    correction is off. "A feature that is silently off is the defect, not the
    silence around it" — and on this source it is off often: Cboe's underlying
    is measured to be as delayed as its own book, and Cboe won 146 of 852
    snapshots today.
    """

    notes: list[str] = field(default_factory=list)

    @property
    def has_direction(self) -> bool:
        return self.reading is not None and self.reading.direction in ("up", "down")

    def quote(self, occ_symbol: str) -> OptionQuote | None:
        return self.quotes.get(occ_symbol)

    def mark(self, occ_symbol: str) -> Mark | None:
        """This contract's mark, corrected if it could be, or ``None``.

        ``None`` means the book does not quote it at all — a distinct answer
        from "quoted, and not corrected", which comes back as a :class:`Mark`
        with ``basis="recorded"``. Unknown is not zero and it is not a recorded
        price either.

        There is deliberately **no fallback** that manufactures a mark from
        ``quotes`` when :attr:`marks` has none. It used to have one, reachable
        by nothing: :func:`build_view` calls ``shift_marks`` over the whole
        book, and ``shift_marks`` returns a :class:`Mark` for every quote that
        has a mid, so the two collections cannot disagree about which contracts
        are priced. Held by
        ``test_a_mark_must_exist_for_every_quote_so_none_can_only_mean_unquoted``.
        A second, untested way to produce a mark is a second answer to "what is
        this contract worth", and the one thing it added -- an
        ``effective_age_s`` copied from the snapshot on a code path no caller
        reaches -- was a staleness figure nothing checked.
        """
        return self.marks.get(occ_symbol)

    def entry_cost(self, row: ContractRow) -> float:
        """What one contract costs, on the **worse** of the two views.

        The recorded cost when nothing was corrected, and otherwise the higher
        of the recorded and the corrected — never the lower.

        The asymmetry is the point. A correction that makes a contract look
        cheaper has not made it affordable: the fill is priced against the worse
        of the same two views by ``SimulatedBroker``, and on a venue it is
        priced by the venue. Admitting a contract on a modelled price nothing
        has to honour is the "cost gates everything" rule loosened by a model,
        which is the one direction this repository never moves.

        Measured on the live chain: the worse-of rule removes 2 of 185
        candidates whose true price has passed the $800 cap, and declines to
        re-admit the 4 the correction says have fallen under it.
        """
        mark = self.marks.get(row.occ_symbol)
        if mark is None or not mark.is_modelled:
            return row.cost
        return max(row.cost, mark.value * 100.0)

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
        apply_cost_gate: bool = False,
    ) -> tuple[list[ContractRow], dict[str, int]]:
        """:meth:`affordable`, and a count of what each stage removed.

        ``apply_cost_gate`` adds R6's friction line (:func:`tbot.risk.cost_gate.passes_cost_gate`,
        the arithmetic the risk engine runs) as one more hard constraint BEFORE the ``limit``
        truncates and before anything downstream ranks (QUICK-PROFIT-2, F3): a contract whose
        round trip is over the smaller of the quick-profit tier and the ladder's +50% of its
        premium, over the multiple, is refused by R6 on every cycle, and ranking it first
        spends the one open slot on a certain refusal. What it removes is counted separately,
        as ``cost_gated``, so "why is it not trading" can name it. Off by default for the
        callers whose rules are their own (the Strategy Lab's books judge each candidate at
        their own configuration through R6); the live proposer's universe passes it on.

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
        funnel = {"near": 0, "in_tenor": 0, "affordable": 0, "quoted": 0,
                  # Of the contracts the cap removed, how many the *recorded*
                  # book could have afforded and only the correction could not.
                  # Without it the panel says "no contract at or under $800"
                  # about a contract the book prints at $780, which is a
                  # specific, plausible and wrong answer -- the exact failure
                  # this funnel was built to end. A modelled price is never
                  # reported as a recorded one, on the diagnostic either.
                  "priced_out_by_correction": 0,
                  # Of the contracts that cleared liquidity and the delta band, how many
                  # R6's friction line removes (only counted when `apply_cost_gate`).
                  "cost_gated": 0}
        for row in self.rows:
            funnel["near"] += 1
            if not (dte_min <= row.dte <= dte_max):
                continue
            funnel["in_tenor"] += 1
            # `entry_cost`, not `row.cost`: the cap binds on the worse of the
            # recorded and the freshness-corrected price, so the correction can
            # remove a contract it has made expensive and can never admit one it
            # has made look cheap. Identical to `row.cost` whenever nothing was
            # corrected, which is every existing caller and every cycle where a
            # guard refuses.
            if self.entry_cost(row) > max_cost:
                if row.cost <= max_cost:
                    funnel["priced_out_by_correction"] += 1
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
            if apply_cost_gate and not passes_cost_gate(
                    row.friction, row.ask, config,
                    floor_cost=self.entry_cost(row)):
                funnel["cost_gated"] += 1
                continue
            out.append(row)
            if len(out) >= limit:
                break
        return out, funnel


@dataclass(frozen=True, slots=True)
class EntryLimit:
    """A buy limit, and whether a model moved it.

    The same reason :class:`freshmark.Mark` carries a basis: a bare float cannot
    say whether the number was struck by the market or produced by arithmetic,
    and this one is written into an ``OrderIntent`` and from there into the
    order record the learning loop reads. "A limit derived from a modelled price
    must be recorded as such."
    """

    price: float
    basis: str
    """``"recorded"`` — the book's own ask. ``"shifted"`` — the correction moved it."""

    recorded: float
    """The limit the recorded book alone would have produced, always."""

    shift: float = 0.0
    """Dollars per share the limit was raised. Zero on a recorded basis."""

    @property
    def is_modelled(self) -> bool:
        return self.basis != "recorded"


def entry_limit(repriced: RepricedQuote, mark: Mark | None, *,
                max_cost: float | None = None,
                crossing: float = 1.0) -> EntryLimit | None:
    """The buy limit for one candidate, corrected for a book 900 seconds old.

    ``repriced.marketable_limit("buy")`` is asked first and its refusals are
    kept whole: a contract the market is asking above fair value for, or one
    whose band is wider than its own premium, is still refused here. This only
    ever moves a limit that was going to be issued anyway.

    **The limit is the worse — the higher — of the recorded and the corrected
    ask**, which is the same rule and the same direction as
    ``SimulatedBroker._fill_price``. Three things follow, and each is why the
    asymmetry is there rather than a plain shift:

    * A correction that says the contract is now *dearer* raises the limit, so
      the order reaches the market instead of resting a quarter short. That is
      the case worth money: measured on the live chain 2026-09-10, 19 of 185
      candidates had a limit below the true live ask by a median of **$25.29**,
      against a **$10.00** median round-trip friction on the same contracts —
      253% of a whole round trip, and the mechanism behind the operator's
      $2.83-for-$3.085 fill.
    * A correction that says the contract is now *cheaper* changes nothing. It
      cannot, honestly: the simulator prices that leg at the worse of the two
      views and would charge the recorded ask anyway, so lowering the limit
      would only make the order rest for a price nothing will fill at. 166 of
      185 limits were untouched today for exactly this reason.
    * Neither direction can buy a flattered fill. The limit and the fill are
      computed from the same two views by the same rule, which is the property
      that failed when the exit trigger was corrected and its fill was not.

    ``max_cost`` is the per-contract cap, and it binds on the price actually
    offered rather than on the recorded ask — otherwise a raised limit would be
    a cap quietly loosened by a model. Measured: exactly the 2 contracts the
    worse-of cost rule drops from the candidate set are the 2 whose raised limit
    would have breached the $800 cap, so the two guards agree rather than
    overlapping by accident.

    ``None`` for every refusal, which is a normal outcome on a thin book.
    """
    base = repriced.marketable_limit("buy", crossing=crossing)
    if base is None:
        return None
    if mark is None or not mark.is_modelled:
        return _capped(EntryLimit(price=base, basis="recorded", recorded=base),
                       max_cost)
    # The correction moves the level of the book; the width is a recorded fact
    # about it and is untouched. So the corrected ask is the corrected mid plus
    # the same half-spread the recorded limit was built from, and R6's friction
    # -- the whole spread -- is arithmetically unchanged. Measured across every
    # in-band candidate on the live chain: the largest change in round-trip
    # friction was $0.0000000000.
    half = (repriced.stale_ask - repriced.stale_bid) / 2.0
    needed = mark.value + half * crossing
    if needed <= base:
        return _capped(EntryLimit(price=base, basis="recorded", recorded=base),
                       max_cost)
    # Rounded up, like the recorded limit it replaces, because a buy limit
    # rounded to the nearest tick lands a cent short and rests forever.
    price = round_to_tick(needed, "up")
    # **The repricer's fair-value ceiling is re-checked, because this function
    # raises a number that had already passed it.**
    #
    # `marketable_limit` refuses a buy above `theo + buffer` and then re-checks
    # after rounding, in its own words, "rounding up must not push a buy above
    # fair value". Handing back a *larger* price without that check reopens the
    # gate it exists to be, in the only direction this feature ever moves.
    #
    # It is not redundant with the buffer, and the arithmetic says why. The
    # buffer is `max(half_spread, floor) + |delta| * sigma_move + model_error`,
    # and its middle term is one standard deviation of underlying move over the
    # age of the book -- exactly the uncertainty this correction resolves. So a
    # measured move inside one sigma lands the corrected ask inside the band the
    # buffer had already allowed for, and nothing is refused. A move past it
    # lands outside, and outside means the linear delta shift is now the only
    # thing carrying the limit, against a `theo` struck at the book's own spot
    # on a surface fifteen minutes old. That is not a better price, it is a
    # price the repricer declines to stand behind.
    #
    # Measured on the 2026-09-03 capture at 900s staleness, the real proposer
    # pricing block, $800 cap:
    #
    #     move  $0.33 (p25)     9 limits raised   0 above the ceiling
    #     move  $0.65 (median)  9                 0
    #     move  $1.23 (p75)     8                 0
    #     move  $2.11 (p90)     7                 0
    #     move  $5.00           5                 5, by $57-$92 a contract
    #     move $12.32 (max)     1                 1, by $312 a contract
    #
    # So it costs nothing on an ordinary day and fires on the gap open, the
    # halt-reopen and the news print -- where a stale surface is least
    # trustworthy and $57-$312 is 1.2x to 6.8x an entire $15-46 round trip.
    #
    # `None` rather than a limit clamped to the ceiling: a clamped limit would
    # rest below the true live ask and never fill, which is the defect this
    # whole function exists to remove. "The honest answer is not to trade."
    if price > repriced.band[1]:
        return None
    return _capped(EntryLimit(price=price, basis="shifted", recorded=base,
                              shift=round(price - base, 4)), max_cost)


def _capped(limit: EntryLimit, max_cost: float | None) -> EntryLimit | None:
    """Refuse a limit that offers more than the per-contract cap allows."""
    if max_cost is not None and limit.price * 100.0 > max_cost:
        return None
    return limit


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
    spot_disagreement: float | None = None,
    correction_now: dt.datetime | None = None,
    band: TradeableBand | None = None,
    earnings_mode: str = "full",
    news_cluster_enabled: bool = True,
) -> MarketView:
    """Read one snapshot completely, once.

    ``earnings_mode`` is the caller's EFFECTIVE ``earnings_blackout_mode``
    (``tbot.data.events.earnings_blackout_mode``; R17-SAME-DAY). It is passed to
    the one window reader so the thesis paths see the same earnings blackout R17
    does; the default ``"full"`` is the wide window every caller saw before.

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

    ``spot_disagreement`` is dollars between the snapshot's own live underlying
    print and an *independent* real-time source. It is the one input the
    snapshot cannot supply itself, and it is the freshness correction's switch:
    ``None`` means uncorroborated, which freshmark refuses rather than assumes
    good, so a caller that passes nothing gets recorded marks for the whole book
    and the behaviour that existed before this argument did. That default is
    deliberate — a modelled mark on an unchecked spot is measured to be worse
    than a stale recorded one past $0.75 of error.

    Everything else the correction needs comes from the snapshot: ``live_spot``
    is :attr:`ChainSnapshot.correction_spot`, which is ``None`` on a source
    whose underlying is as delayed as its own book, so Cboe declines
    structurally rather than by a caller remembering to. ``correction_now`` is
    the wall clock the session guards are read against; it defaults to ``now``,
    and exists because ``now`` may be a snapshot's ingest time in a replay while
    the warmup and close guards are questions about the real session.

    ``news_cluster_enabled`` (2026-11-02, SENSITIVITY-1102, paper only, the
    operator's own words: "Can you remove that news and just work on just the
    graphs? ... we can ignore news for now") changes which of the three paths
    above is TRIED FIRST, not the fallback logic itself. ``False`` skips the
    news-scoring loop entirely -- ``best``/``best_cluster`` start and stay
    ``None`` whatever ``clusters`` holds -- so execution falls straight
    through to the existing ``structural_reading`` call and then
    ``chart_only_reading``, exactly as already written for a cycle with no
    qualifying cluster. The blackout and the capability ceiling below still
    reach every path, not just news, same as always; this argument changes
    none of that. Left room, deliberately not built yet, for a future "sudden
    news" override the operator explicitly asked not to build now.
    """
    at = now or snapshot.ingest_ts
    asof = market_date(snapshot.snapshot_ts)
    notes: list[str] = []

    # `band` is the contracts the risk engine may actually buy, and the greek
    # term of the data score is measured over them rather than over the whole
    # chain (PRD T6). `None` falls back to `DEFAULT_BAND`, the shipped config;
    # the live caller passes the tuned one, so an operator who narrows
    # `single_leg_delta_min` does not leave the score measuring a band the
    # engine stopped trading.
    accuracy = assess_data(snapshot, cross_source_error=cross_source_error,
                           sources_agreeing=sources_agreeing, band=band)

    # Read here rather than beside the mark correction below, because the gamma
    # map now needs them too. They describe one thing -- whether there is a live
    # underlying print this snapshot may be measured against -- and two
    # consumers of that answer must not compute it twice.
    clock = correction_now or at
    live_spot = snapshot.correction_spot
    live_age = (max(0.0, (clock - snapshot.liveness_ts).total_seconds())
                if snapshot.liveness_ts else None)

    # The gamma map is struck at the live print when the same guard that lets
    # freshmark shift a mark says it can be trusted -- one computer of the
    # decision. Every gamma is recomputed there, so this no longer mixes two
    # spots.
    #
    # `book_age_s` is deliberately not passed, and this is the one place in the
    # file where that is right. The book's own age is the *decay* guard: it
    # bounds what a correction omits by sliding a mark without ageing the
    # option. Nothing is slid here -- every gamma is recomputed from scratch at
    # `gamma_spot` -- so the question is only whether the live print may be
    # believed, which is what the remaining guards answer. It differs from the
    # marks' decision solely on a book past MAX_BOOK_AGE_S, an hour, where the
    # marks refuse and the map still strikes live.
    gamma_spot = snapshot.correction_spot
    if gamma_spot is None or refusal_reason(
            book_spot=snapshot.spot, live_spot=gamma_spot,
            spot_disagreement=spot_disagreement, live_spot_age_s=live_age,
            now=clock) is not None:
        gamma_spot = snapshot.spot
    gamma = read_gamma_regime(snapshot, asof, spot=gamma_spot)
    # Read to the window the bot may BUY in (`reading_dte`): an expiry past the old 45-day
    # default had no reading, and the drive's rich-expiry skip took an absent reading for
    # "not rich" (FRIDAY-MODE item 6).
    vols = assess_volatility(snapshot, asof, daily_closes=daily_closes,
                             max_dte=reading_dte(max_dte))
    # A CHEAP verdict that does not survive removing the single most extreme
    # day of the window is not a CHEAP verdict. The check runs here, on the one
    # dictionary every consumer shares, rather than inside `structural_reading`
    # -- `apply_volatility`'s 1.10 and the model-veto fallback in `app.py` read
    # the same readings, and a guard that only one of three callers gets is a
    # guard that the other two will be found without.
    vols, contaminated = _cheap_survives_trimming(vols, daily_closes)
    if contaminated is not None:
        notes.append(contaminated)
    rv = realised_vol(daily_closes or [], 21)
    if rv is None:
        notes.append("no realised-volatility baseline; target reachability is "
                     "unmeasurable and scores neutral rather than favourable")

    # One table, unbounded, so every consumer filters the same population. The
    # limit lives in `affordable`, after the hard constraints, never here.
    # `admit_unknown_volume`: a vendor blank is not a zero, and R3 -- the one
    # liquidity rule -- never reads volume, so a blank must not become a hidden
    # constraint on what may be ranked (see `week_table`).
    rows = tuple(week_table(snapshot, asof, max_dte=max_dte,
                            limit=len(snapshot.quotes) or 1, near_spot=near_spot,
                            admit_unknown_volume=True))
    surface = build_surface(snapshot, asof)
    quotes = {q.occ_symbol: q for q in snapshot.quotes}

    # The freshness correction, for the WHOLE book rather than the held names.
    # It reached the exit path through `shift_marks(only=set(held))` and never
    # the entry path, so a candidate was ranked and bought against a book
    # fifteen minutes old while the position it became was marked against a
    # corrected one. Controlled cost, correction on against off on the same
    # 4,720-quote snapshot, median of 7: the walk is 4.4 ms and `build_view`
    # is 175 ms either way -- see `MarketView.marks`.
    #
    # `correction_spot`, never `spot` or `underlying_last`: a source that has
    # measured its own underlying to be as delayed as its book contributes no
    # live price at all, so Cboe refuses here structurally rather than by
    # coincidence of two equal numbers. Every other guard -- the 0.30-0.65 delta
    # band, the $0.75 disagreement veto, the $0.25 minimum move, warmup and
    # close -- stays inside freshmark, which is the single computer of the
    # decision, so this view and the loop's log line cannot disagree about it.
    # `book_age_s` is not optional in spirit. `shift_marks` always passes it,
    # so a reporting caller that omits it says the correction is live on a cycle
    # where the marks were refused for the book's own age -- the one direction
    # of drift this pair of functions exists to prevent.
    refused = snapshot.correction_unavailable_reason or refusal_reason(
        book_spot=snapshot.spot, live_spot=live_spot,
        spot_disagreement=spot_disagreement, live_spot_age_s=live_age,
        now=clock, book_age_s=snapshot.data_age_s)
    marks = shift_marks(
        snapshot.quotes, book_spot=snapshot.spot, live_spot=live_spot,
        book_age_s=snapshot.data_age_s, now=clock,
        spot_disagreement=spot_disagreement, only=None,
        live_spot_age_s=live_age if live_age is not None else float("nan"))

    window = is_in_event_window(at, earnings_mode=earnings_mode)
    best: ConfidenceReading | None = None
    best_cluster: NewsCluster | None = None
    # `news_cluster_enabled` (SENSITIVITY-1102): skip the loop entirely, not
    # merely its contribution, so a cluster that would have cleared the floor
    # cannot win by being scored and then discarded -- it is never scored at
    # all, and `best`/`best_cluster` fall through to the structural and
    # chart-only paths below exactly as an empty `clusters` list already does.
    if news_cluster_enabled:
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
        marks=marks, correction_refused_because=refused,
        notes=notes,
    )
