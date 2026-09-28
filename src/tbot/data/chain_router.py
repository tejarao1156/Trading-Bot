"""Chain source selection by measured quality, not by preference order.

The problem this solves was measured live, six minutes into a session: Yahoo
returned 1,005 contracts of which **52 had a two-sided quote**, while Cboe
returned 4,854 of which 4,516 did. Same instrument, same minute, an 87-fold
difference in usable rows. A fixed source order would have run the bot on the
worse one all day.

So sources are tried in order and the first that clears a quality bar wins. If
none does, the best available is returned and clearly marked poor rather than
being silently trusted.

Sources are never blended. Two providers disagreed on the same day's volume by a
factor of three, so a snapshot carries exactly one source.

**Comparing is not blending.** The router also cross-checks a second source
periodically, and that distinction matters: the snapshot handed downstream still
comes from exactly one provider, but we now know whether an independent one
agrees with it.

That check was missing and it was expensive. ``assess_data`` has always accepted
``sources_agreeing`` and ``cross_source_error``, and nothing ever passed them, so
the agreement term sat at its single-source default of 0.85 on every cycle
forever. Since data quality is a **multiplier** on a confidence score that must
clear 0.75, that permanent 15% haircut on a fifth of the score cost about 0.03 of
the achievable ceiling — and the bot placed **zero orders in four days**. The
agreement was measurable the whole time: Cboe and Nasdaq were compared by hand
over 2,348 shared contracts and differed by a median of **$0.000**.
"""

from __future__ import annotations

import datetime as dt
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from tbot.compute.confidence import TradeableBand, assess_data
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import age_at_least_s

log = logging.getLogger(__name__)

__all__ = ["CROSS_CHECK_MAX_AGE_GAP_S", "MIN_AGREEMENT_OVERLAP", "Agreement",
           "ChainAttempt", "ChainRouter", "ChainSelection", "SourceNotDue",
           "compare_snapshots"]


CROSS_CHECK_MAX_AGE_GAP_S = 120.0
"""How far apart two books' ceiling ages may be and still be cross-checked.

Design §2 (G3, "cross-check fix"). A chosen book can be a few seconds old --
Webull, real-time -- while a partner sits at its measured floor, delayed
fifteen minutes: a delayed Webull measured 901-915s in the sandbox (design
§2, "Delayed (sandbox measured 901-915)"; the earlier revision of this
paragraph attributed that measurement to Cboe, which the design does not --
provenance travels with a figure, and that one had drifted from its source).
Comparing a 3-second
book with a 900-second one measures roughly fifteen minutes of TSLA moving,
not whether the two sources agree about the same instant, and
``compare_snapshots`` cannot tell the difference -- it reads two mid prices
and reports whatever gap it finds as ``cross_source_error``, which
``assess_data`` then charges straight to the agreement term: 10% error zeroes
a fifth of the data score, and that score multiplies a confidence that must
clear 0.75. A real-time book would be paying for a THIS-BOOK's-OWN designed
delay, disagreeing with nobody.

120 seconds because the two live floors this router already knows are
0s (real-time) and ~900s (both measured Cboe alternatives), so a gap that
size is unambiguously "these are different instants", not vendor noise --
and because it is well inside ``cross_check_every_s`` (600s), so an
ordinary cross-check between two books of comparable age is untouched: **a
delayed Webull against Cboe is still compared** (design §2), since both
measure near the same ~900s floor and their gap stays under this bound.

This follows the existing past-ceiling skip immediately below it
(``chain_router.py:883-890`` at the time of writing): that one refuses a
partner whose OWN age is stale nonsense; this one refuses a partner whose
age merely differs too much from the book actually being priced, whether or
not either side is individually stale.
"""


class SourceNotDue(Exception):
    """Raised by a fetcher when the rate limiter says not to ask yet.

    Distinct from every other failure on purpose. Nothing was asked, so the
    source has neither answered nor failed, and recording it as a failure is how
    a healthy feed acquires a failure history it never earned.

    That is not hypothetical here. A dead *critical* source holds the capability
    ladder at L2_DEFENSIVE, whose `may_open` is False, so a mislabelled skip
    stops the bot opening any position at all -- which is exactly what a
    deliberately disabled Yahoo was already doing through the same mechanism.
    """


@dataclass(frozen=True, slots=True)
class ChainAttempt:
    """What one source gave us, and how good it was."""

    name: str
    ok: bool
    skipped: bool = False
    replayed: bool = False
    """The body was re-parsed from what this source last returned;
    nothing was asked of it this cycle. Neither a success nor a
    failure, so the health loop treats it like `skipped`."""
    """Whether the source was never asked, as opposed to asked and failing."""

    tradeable: int = 0
    """Contracts in this snapshot the account could actually buy.

    Measured at the 2026-09-08 open: Cboe offered 4,704 contracts of which 245
    were tradeable, and Nasdaq offered 154 of which **none** were. Nasdaq scored
    0.87 against Cboe's 0.61 -- fresher, and 100% two-sided because the handful
    it returned were all liquid -- so the router chose the snapshot with nothing
    in it the bot could buy, and the flow factor came back None.
    """

    contracts: int = 0
    quotable: int = 0
    quality: float = 0.0

    age_s: float | None = None
    """The age **the source itself presented**, and nothing else: ``data_age_s``.

    Recorded, not derived. It is the publisher's stamp where there is one and
    the source's declared delay where there is not, and ``age_measured`` says
    which -- but either way it is the vendor's account of its own book.

    **It has a consumer outside this module and that is why it is spelled out
    here.** ``app.py`` turns it into ``now - age_s`` and hands that to
    ``SourceHealth.record_success`` as ``content_ts``, a field documented as
    "the newest content this source published". So whatever is put in here is
    written into the health record, served as ``/api/health``'s ``staleness_s``,
    and judged against that source's cadence.

    It briefly carried the calendar-floored age instead, and the consequence was
    MEASURED at Friday 22:21 ET: ``age_s`` 900 -> 22,860, and the health
    record's ``last_content_ts`` moved from 22:06 to 16:00:00 -- the exchange
    close, a calendar artefact, presented as a publisher timestamp. Provenance
    travels with every result and tiers are never blended; a modelled figure is
    never quoted as a recorded one. The floor lives in ``ceiling_age_s``.
    """

    ceiling_age_s: float | None = None
    """The same age floored by the exchange calendar -- what the ceiling judged.

    **Derived, not recorded**, which is the whole reason it is a separate field.
    ``market_calendar.age_at_least_s`` raises the vendor's claim to at least the
    time since the last close, so out of session this is hours where ``age_s``
    is the stamped 900. That is the honest figure for *ranking and display* and
    it is the wrong figure for a content timestamp, because no publisher said
    it.

    Before the floor it is also raised to ``priced_age_s`` where this tree
    solved the book's greeks -- the instant ``quotes_struck_at`` dated its
    quotes to -- which is the worse-of R9 reads through ``quote_age_for``. See
    ``ChainRouter._ceiling_age``.

    In session the two are equal by construction: measured over all 6,159 rows
    of the live ``chain_summary`` read-only at 2026-09-21T02:32Z, 0 of its 1,901
    in-session rows change under the floor. The pricing-instant raise is the
    one in-session exception, and only inside open+0-15m on a solved book:
    that is where the struck instant is the previous close.
    """

    age_measured: bool = False
    error: str = ""

    beyond_ceiling: bool = False
    """Whether this snapshot is older than the router will price from at all.

    A scoring dimension could never express this. ``assess_data`` clamps its
    freshness term at zero past ``max_staleness_s``, so quality gives the same
    answer for a book 21 minutes old and one 21 hours old, and the ranking below
    it is contract count -- which the older book usually wins.
    """

    volume_unknown: int = 0
    open_interest_unknown: int = 0
    """Quoted rows for which the source published no figure at all.

    Measured on the live Nasdaq chain of 2026-09-09: 36.8% of 2,201 quoted rows
    for volume and 28.9% for open interest. Each becomes a conservative zero in
    the quote, which every consumer reads safely, and until this counter nothing
    anywhere said the zeros were ours. A source that answers with two thirds of
    its liquidity figures missing is a different source from one that answers in
    full, and the reader of `/api/confidence` should be able to see which.
    """

    @property
    def quotable_share(self) -> float:
        return self.quotable / self.contracts if self.contracts else 0.0

    def describe(self) -> str:
        if self.skipped:
            return f"{self.name}: not asked ({self.error})"
        if not self.ok:
            return f"{self.name}: failed ({self.error})"
        unpublished = ""
        if self.quotable and (self.volume_unknown or self.open_interest_unknown):
            unpublished = (
                f", volume unpublished on {self.volume_unknown / self.quotable:.0%}"
                f" and open interest on "
                f"{self.open_interest_unknown / self.quotable:.0%}")
        past = ""
        if self.beyond_ceiling:
            # The FLOORED age, because that is the one the ceiling refused on,
            # and the vendor's own claim beside it: out of session they differ
            # by a factor of 25 and a reader shown only one of them cannot tell
            # which number did the refusing. Provenance travels with the result.
            floored = self.ceiling_age_s
            if floored is None:
                floored = self.age_s or 0.0
            past = (f", {floored / 3600.0:.1f}h old -- past the freshness "
                    f"ceiling, not priced from")
            if self.age_s is not None and floored > self.age_s + 1:
                past += (f" (floored by the calendar and the pricing instant; "
                         f"the source claimed "
                         f"{self.age_s / 60:.0f}m)")
        return (
            f"{self.name}: {self.contracts} contracts, "
            f"{self.quotable_share:.0%} two-sided, {self.tradeable} tradeable, "
            f"quality {self.quality:.0%}"
            + ("" if self.age_measured else ", age assumed")
            + unpublished + past
        )


@dataclass(frozen=True, slots=True)
class Agreement:
    """How closely an independent source agreed, and when we last asked.

    ``error`` is the median relative difference in mid price across contracts
    both sources quote. ``None`` means no comparison has succeeded yet, which is
    reported as unknown rather than as agreement.
    """

    error: float | None
    compared: int = 0
    against: str = ""
    at: dt.datetime | None = None

    expired: bool = False
    """Whether this is an aged-out measurement rather than a current one.

    An expired agreement carries ``error=None``, because the number is what
    downstream acts on and there is no current one: it reached ``assess_data``
    as ``cross_source_error`` and bought back a penalty nobody had re-measured.
    The rest of the record survives so the staleness is visible instead of the
    check simply reading as "never done".
    """

    chosen: str = ""
    """The source this measurement was taken FOR -- the other half of the pair.

    Without it a measurement was not keyed to anything, so when the choice
    changed inside the refresh interval the new winner inherited a comparison
    between two other books, and could even be named as its own partner.
    ``ChainRouter`` reports an agreement only for the source it was taken for.
    """

    def age_s(self, now: dt.datetime) -> float | None:
        return None if self.at is None else (now - self.at).total_seconds()

    def is_fresh(self, now: dt.datetime, max_age_s: float) -> bool:
        age = self.age_s(now)
        return age is not None and age <= max_age_s

    def describe(self) -> str:
        if self.expired:
            return (f"{self.against} last agreed across {self.compared} shared "
                    f"contracts, but that check is too old to count")
        if self.error is None:
            return "no cross-check yet"
        return (f"{self.against} agrees to {self.error:.2%} "
                f"across {self.compared} shared contracts")


@dataclass(frozen=True, slots=True)
class ChainSelection:
    """The chosen snapshot, plus every source that was tried."""

    snapshot: ChainSnapshot | None
    chosen: str | None
    quality: float
    attempts: list[ChainAttempt] = field(default_factory=list)
    below_bar: bool = False
    agreement: Agreement | None = None

    beyond_ceiling: bool = False
    """Every source was older than ``ChainRouter.max_age_s``, and this is the
    freshest of them, returned because no chain at all is worse.

    Never a silent condition: it reaches ``/api/blockers`` through
    :meth:`summary`, which that endpoint already renders as the data factor's
    "why", and through each attempt's ``describe()`` in ``chain_attempts``.
    """

    age_s: float | None = None
    """The chosen snapshot's own age. ``None`` when nothing was chosen."""

    ceiling_s: float | None = None
    """The ceiling in force, so the summary can name the number it breached."""

    @property
    def ok(self) -> bool:
        return self.snapshot is not None

    @property
    def sources_agreeing(self) -> int:
        """How many independent sources back this snapshot.

        Two only when a comparison actually succeeded. An unknown cross-check is
        one source, never two — unknown is not agreement.
        """
        if self.agreement is None or self.agreement.error is None:
            return 1
        return 2

    def summary(self) -> str:
        if not self.ok:
            return "no chain source answered: " + "; ".join(
                a.describe() for a in self.attempts
            )
        if self.beyond_ceiling:
            age = self.age_s or 0.0
            note = (f" -- BUT its book is {age / 3600:.1f}h old, past the "
                    f"{(self.ceiling_s or 0.0) / 60:.0f}-minute ceiling, so no "
                    f"source is fresh enough to open on")
        elif self.below_bar:
            note = " (below the quality bar, used anyway)"
        else:
            note = ""
        cross = f"; {self.agreement.describe()}" if self.agreement else ""
        return f"using {self.chosen} at {self.quality:.0%} quality{note}{cross}"


MIN_AGREEMENT_OVERLAP = 30
"""Shared contracts a cross-check needs before its median is a finding.

The repository's sample floor -- nothing adapts below thirty observations -- and
there was none here: a partner with ONE quotable contract in common returned
``(0.0, 1)``, the router stored it, and ``sources_agreeing`` went to 2, lifting
``assess_data``'s agreement term from 0.85 to 1.0 on a median of one. Yahoo was
measured at 52 two-sided rows of 1,005, so that is the partner that does it.

It does not bind on the pair it exists for: Cboe and Nasdaq were compared by
hand over 2,348 shared contracts.
"""


def compare_snapshots(
    a: ChainSnapshot, b: ChainSnapshot, *, min_mid: float = 0.20,
    min_overlap: int = MIN_AGREEMENT_OVERLAP,
) -> tuple[float | None, int]:
    """Median relative mid difference across contracts both sources quote.

    Returns ``(None, 0)`` when there is nothing comparable, rather than a
    flattering zero — no overlap is not agreement. Below ``min_overlap`` shared
    contracts it returns ``(None, n)``: insufficient, never a finding, with the
    count kept so the refusal says how short it was.

    Contracts cheaper than ``min_mid`` are excluded. A one-cent difference on a
    five-cent quote is a 20% "disagreement" that says nothing about whether the
    sources are consistent; it is the tick size, not an error. The exclusion
    keeps the measure about the contracts the bot would actually trade.
    """
    by_symbol = {q.occ_symbol: q for q in b.quotable()}
    errors: list[float] = []
    for q in a.quotable():
        other = by_symbol.get(q.occ_symbol)
        if other is None or q.mid is None or other.mid is None:
            continue
        if q.mid < min_mid or other.mid < min_mid:
            continue
        errors.append(abs(q.mid - other.mid) / q.mid)
    if not errors:
        return None, 0
    if len(errors) < min_overlap:
        return None, len(errors)
    errors.sort()
    return errors[len(errors) // 2], len(errors)


@dataclass
class ChainRouter:
    """Picks the best available chain source each cycle."""

    fetchers: list[tuple[str, Callable[[dt.datetime], ChainSnapshot | None]]]
    min_quality: float = 0.70
    min_quotable_share: float = 0.30

    tradeable_band: TradeableBand | None = None
    """The operator's actual tradeable band, for ``assess_data``'s greek term.

    ``None`` means ``assess_data``'s own default (``DEFAULT_BAND``, the
    shipped configuration) -- unchanged behaviour for every caller that does
    not set this. Source selection is supposed to score the same band the
    engine buys from (design DESIGN-webull-primary-chain.md §2, G3;
    ``assess_data``'s own docstring: "``app.publish_view`` passes the live
    one so a tuned delta floor moves the score with it"), but this router's
    own call was never one of the callers that did -- an operator who
    narrowed ``single_leg_delta_min`` had source selection still scored
    against the wider shipped band (BLIND-RUN-REST3 survivor
    compute-market#18). Set at construction from the live config to close
    that gap for this caller too.
    """

    deadline_s: float = 12.0
    """Total wall-clock this router may spend across ALL sources in one cycle.

    Each source already carries its own timeout -- Nasdaq's is 40 seconds -- but
    nothing bounded the loop that tries them one after another, so the worst
    case was the sum of every source's patience. Measured on the live log:

        chain fetch, when it breached the 15s ingest budget
        min 15.1s   median 27.2s   p90 72.6s   MAX 139.5s

    A 139-second chain fetch inside a 60-second cycle is the failure this
    repository has already paid for once, when honouring a crawl delay with
    `time.sleep` made 8 of 22 cycles take 601 seconds and the dashboard reported
    the bot as not running.

    It is worse than a slow cycle. `Engine.run_once` drops the NEWS poll when
    the chain has eaten the ingest budget -- deliberately, because a price is
    load-bearing and a headline is not -- so an unbounded chain silently starves
    the news path. 666 INGEST_SLOW refusals are on the live ledger, and news is
    the binding factor keeping every trade below its bar.

    Twelve seconds, inside the 15s ingest budget, so a normal cycle still polls
    news. When the budget is spent the router stops asking and returns the best
    source it already has: a slightly worse chain now beats a better one after
    the cycle is over.
    """

    min_tradeable: int = 20
    """Contracts the account can actually buy before a source is preferred.

    Freshness and a high two-sided share are not the same as usefulness. At the
    2026-09-08 open Nasdaq returned 154 contracts, all two-sided, scoring 0.87
    against Cboe's 0.61 -- and **none of them** cleared the affordability and
    liquidity gates, while Cboe's older snapshot held 245 that did. The router
    took the fresher one and handed the proposer a chain with nothing in it.

    This is the standing rule about ranking, applied one level up: apply the
    hard constraints before scoring, never after. A source that answers is not
    a source that is usable, and a source that is *usable* is not a source that
    contains anything you can buy.

    Twenty rather than one, so a source scraping past on a couple of contracts
    does not win on freshness alone. When no source clears it, the one with the
    most tradeable contracts is used and the selection is flagged below_bar.
    """

    max_age_s: float = 1200.0
    """The age past which a snapshot cannot win the selection at all.

    Measured on the live store read-only at 2026-09-21T02:35Z: 6,159 rows of
    `chain_summary`, one per recorded selection, over two weeks. The
    router had no ceiling: it scored sources and preferred the best, and age
    entered only through ``assess_data``'s freshness term, which is the *last*
    tiebreaker and is clamped at zero past 1,200s. Past that clamp quality
    cannot tell a 21-minute book from a 21-hour one, so the effective ranking
    among stale sources was contract count -- and the staler source usually has
    more contracts, because it is the one with the whole day's book in it.

    What that bought, at 2026-09-14T07:57:30Z: ``cboe_delayed`` selected
    carrying ``data_age_s`` of **75,564s, 21.0 hours**, with 4,738 contracts.
    The cycle before (07:56:30Z) and the cycle after (07:58:32Z) both selected
    ``nasdaq_chain`` at 900s. This was not the "only source answering" case --
    Nasdaq answered every single minute either side and lost on depth. Of the 65
    selections past 1,200s, **40 had a different source answering inside the
    ceiling in the adjacent cycle**. A 21-hour-old option book is not a degraded
    price; it is a different market.

    **Why 1,200 and not some other number.** It is not a new opinion about
    staleness. It is ``max_chain_staleness_s``, the figure
    ``risk.rules.r9_quote_freshness`` already refuses an entry on, and
    ``OrderIntent.quote_age_s`` is ``ChainSnapshot.quote_age_for(quote)``,
    which is the worse of ``data_age_s``, ``priced_age_s`` and any
    per-contract vendor stamp. The ceiling reads the same worse-of the first
    two -- it read ``data_age_s`` alone until 2026-09-23, and at 09:35 ET that
    let it prefer, as inside the ceiling, a Nasdaq book R9 refused as 17.6
    hours old -- so the book-level half of the gate is never *older* than the
    figure this ceiling uses. Per-contract stamps stay the gate's alone: a
    stamp on twenty rows says nothing about which BOOK to prefer.

    **The age compared against it is the calendar-floored one**, not the raw
    ``data_age_s``. ``data_age_s`` is a stamped constant -- 900 on every row of
    every source the live store holds -- so out of session it is not an age at
    all, it is a vendor policy: at 22:21 ET the header read "15m old" beside a
    price frozen since the 16:00 close, 6.4 hours, understated 25x. The floor
    comes from ``market_calendar.age_at_least_s``, the same function
    ``web.api._age_at_least_s`` reads. In session the floor is inert by
    construction and this behaves exactly as it did: measured over the live
    store read-only at 2026-09-21T02:32Z, 0 of its 1,901 in-session rows change
    under it. (This said 1,902. The in-session count is 1,901 on that read
    and on the page's, and one site was refreshed without the other --
    which is the defect `test_a_figure_from_the_live_store_carries_the_
    instant_it_was_measured` now fails the build for.)

    **R9 does not read that floor yet, so the mirror above is not whole
    today.** An earlier draft of this docstring asserted that it did, in the
    present tense, and that was simply false: ``grep -n age_at_least_s
    src/tbot/risk/rules.py`` returns nothing. ``r9_quote_freshness`` reads
    ``OrderIntent.quote_age_s``, which is ``ChainSnapshot.quote_age_for(quote)``
    -- and that returns ``data_age_s`` unchanged for an unstamped row, which
    today is every row in the store. So out of session this ceiling is
    **stricter** than the gate it claims to mirror: the router refuses to
    prefer a book that R9 would still let through on the vendor's 900.

    Stricter is the safe direction, and it is still a drift. It is written here
    rather than left to be discovered. PRD 4.3 puts the R9 half in this same
    block, and it is being done on the risk branch, which owns
    ``risk/rules.py``; a second branch editing that file is how a clean night
    becomes a bad merge.
    ``test_the_ceiling_does_not_claim_a_mirror_that_r9_has_not_got`` fails the
    build the moment R9 starts reading the floor, so this paragraph cannot
    outlive the divergence it describes.

    It also has a floor it must clear. Both live sources sit at 900s by
    construction -- Cboe's free feed is delayed exactly fifteen minutes, and
    Nasdaq publishes no stamp so it carries a 900s assumed delay -- and the
    measured age distribution is p50 900s, p90 917s, p95 944s, p99 1,221s. Any
    ceiling at or below 900 would refuse every source on every cycle. 1,200 is
    the lowest already-justified value above that floor and it binds on 1.1% of
    cycles.

    **The degraded mode, stated.** When no source clears the ceiling the
    freshest one is still returned, flagged ``beyond_ceiling`` and ``below_bar``
    and saying its age in ``summary()``. Refusing everything would be worse than
    the defect: the chain also marks open positions and feeds the exit rules, so
    a bot with no book cannot value what it already holds, and the capability
    ladder would read a chain outage rather than a stale chain. Nothing is lost
    by admitting it either -- R9 already refuses to open on a book this old, so
    the flagged snapshot can mark and exit but cannot enter.

    **Out of session every source takes that path**, because out of session
    every source *is* past the ceiling -- the market shut hours ago and no book
    is younger than that. That is the honest reading and it is also the one the
    marks need: the fallback still hands back a snapshot, so a held contract can
    still be valued overnight, and it is flagged rather than trusted. The
    fallback's own ranking is by floored age and then by what the account could
    buy and the measured quality, never by position in the source list: out of
    session the floor is identical across sources, so a bare age comparison
    would have quietly made the first-listed source win -- "choose between
    alternatives by measured quality every cycle, never by position in a list",
    reintroduced by the tie the floor creates.

    Zero or less disables the ceiling, following ``deadline_s``. Nothing sets
    that; it exists so a test can isolate the old behaviour.

    **This changes what may be TRADED, not only what is preferred**, and the
    distinction was got wrong once already. On the 65 breach cycles the ceiling
    swaps a 75,564-second book -- which R9's freshness gate refuses -- for a
    900-second one, which R9 passes. Entries that were previously impossible
    become possible. That is the intended direction, because the 900s book is
    the honest one, but it is a trading-path change and must not be described as
    cosmetic.
    """

    count_tradeable: Callable[[ChainSnapshot], int] | None = None
    """How to count what the account could buy. Supplied by the caller.

    The router does not know the operator's budget, premium floor or open
    interest minimum, and should not: those live in config and in the risk
    rules. Passing the counter in keeps the router about choosing between
    sources. Absent, the count is unknown and the gate does not bind -- unknown
    is not zero, and refusing every source because nobody said how to count
    would be worse than the defect this fixes.
    """
    last: ChainSelection | None = None

    source_wins: dict[str, int] = field(default_factory=dict)
    """How many cycles each fetcher has been the chosen chain, by name.

    The defect this exists for: the router has three separate return paths
    in ``fetch`` (a source clearing the bar immediately, the best of a
    ranked cycle, and the beyond-ceiling fallback -- see ``max_age_s``), and
    every one of them could pick Cboe with nothing anywhere counting it. An
    operator watching the dashboard during a run of fallback cycles had no
    way to see that the SAME source kept winning by default rather than by
    measured quality, because ``ChainAttempt.describe()`` reports one
    cycle at a time and nothing accumulated across cycles.

    **Written by** ``_record_counts``, called from every one of those three
    return paths, once per ``fetch()`` call -- the trading loop's own cycle,
    typically every 60 seconds. **Read by** ``/api/blockers``'s
    ``chain_source_wins`` field (``web/api.py``), rendered in the dashboard's
    blockers panel (``renderBlockers`` in ``web/static/index.html``).
    **Across a restart** this resets to ``{}``: in-memory only, exactly like
    ``partner_benched_until`` and ``partner_strikes`` above, so a fresh
    process reports no history rather than a stale one. **Per-venue**: this
    router is one instance per process, not per venue, so there is no venue
    to disambiguate.

    **Never mutated in place.** ``/api/blockers`` reads this dict from the
    dashboard's own thread while ``_record_counts`` writes it from the
    trading-loop thread, with no lock between them -- the same shape as
    every other cross-thread field this class already exposes (``last``,
    ``agreement``), and they have always been safe because each cycle swaps
    in a whole, frozen replacement rather than mutating what a reader might
    be iterating. ``source_wins[name] += 1`` in place would put a
    long-lived, growing dict under a concurrent reader's iteration for the
    first time in this class -- see ``_record_counts``.
    """

    refusals: dict[str, dict[str, int]] = field(default_factory=dict)
    """Source name -> {reason bucket: count}, for every attempt that was not
    the winner.

    The other half of the same defect: a source that answered but lost --
    skipped for the deadline, failed outright, past the freshness ceiling, or
    simply outranked -- left no record of *why* it kept losing, which is the
    question an operator watching a Cboe-only run actually has. Buckets are
    coarse on purpose (``"not_asked"``, ``"failed"``, ``"beyond_ceiling"``,
    ``"below_bar"`` -- see ``_refusal_bucket``): this is a dashboard counter,
    not a replacement for ``ChainAttempt.describe()``'s per-cycle detail,
    which is still served in full as ``chain_attempts``.

    Same writer, same reader, same restart behaviour and the same
    never-mutated-in-place rule as ``source_wins`` -- see its docstring.
    """

    cross_check_every_s: float = 600.0
    """How often to ask a second source purely to cross-check.

    Ten minutes, not every cycle. The chosen source is fetched every 60 seconds
    because the bot prices from it; a second source is fetched only to answer
    "does an independent provider agree", and that answer is stable — measured
    at a $0.000 median difference. Asking every cycle would double the request
    load on providers whose terms we are already careful about, to refresh a
    number that barely moves.
    """

    agreement_max_age_s: float = 1200.0
    """How long a successful cross-check may still be reported as current.

    It was forever. Once the partner source stopped answering -- Yahoo returned
    429 on every request for a whole day, and this bot has run on one chain
    source before -- the router went on reporting two sources agreeing on the
    strength of a comparison between two books that no longer existed. That is
    worth 0.03 of the confidence ceiling every cycle, from `assess_data`'s
    agreement term, and confidence must clear 0.75 to act.

    Twice the 600s refresh interval, so one failed refresh does not discard a
    measurement, and equal to ``max_chain_staleness_s``: a cross-check is a
    statement about two chains, and it should not outlive the age at which the
    bot refuses to price from a chain at all.
    """

    agreement: Agreement | None = None
    """The most recent successful cross-check, carried forward between checks.

    Carried forward, not reported forward: `_reported_agreement` decides whether
    it is still current. This field keeps its original timestamp so a failing
    cross-check is retried on the next cycle rather than every ten minutes.
    """

    publish_chosen: Callable[[ChainSnapshot], None] | None = None
    """Called with the winning snapshot *before* the cross-check runs.

    Some sources need a spot price to parse at all — Nasdaq publishes no
    underlying price with its chain, so its client takes one from the caller.
    Without this hook that source could never be the cross-check partner on the
    first cycle after a restart, because the only spot available came from a
    snapshot that did not exist yet. Publishing the winner first breaks that
    circularity honestly: the comparison uses a real spot from a real snapshot
    taken moments earlier, not a guess.
    """

    partner_cooldown_s: float = 600.0
    """How long a cross-check partner that overran the budget is not asked.

    The cross-check interval, so a partner that overran while SUCCEEDING loses
    nothing: its agreement was due again no sooner than this anyway. A partner
    that overran while failing -- the hung host -- costs one client timeout per
    bench rather than one per cycle. See ``_judge_partner_time``.
    """

    partner_cooldown_max_s: float = 3600.0
    """The cap on a bench that doubles on each consecutive overrun: a partner
    that hangs every time it is asked converges on one overrun an hour."""

    partner_benched_until: dict[str, dt.datetime] = field(default_factory=dict)
    """Cross-check partner -> the cycle time before which it is not asked.

    The cross-check's alone: a benched partner is still a candidate SOURCE in
    ``fetch``, so the bench can never cost the cycle its chain. In memory only,
    so across a restart the first cycle may pay one overrun again.
    """

    partner_strikes: dict[str, int] = field(default_factory=dict)
    """Consecutive overruns per partner; cleared by an answer inside the budget."""

    rank_every_cycle: bool = False
    """Ask every fetcher every cycle and pick the best by measured quality,
    instead of stopping at the first one that clears the bar.

    **Off by default.** The default first-past-the-bar order is itself a
    "choose by position in a list" violation of the standing rule this
    module's own docstring states -- but every existing caller of this
    router, and every fetcher before Webull, is a fallback source meant to
    be asked RARELY: ``test_the_cross_check_is_not_run_every_cycle`` pins
    exactly that shape for a plain two-source router, asserting a partner is
    fetched only once every ``cross_check_every_s``. Flipping the default
    would ask that partner as a full CANDIDATE every cycle for every caller
    this router already has, not only for the one pair this flag exists for.
    Requirement zero: nothing may degrade the app, off by default, and with
    it off the router must behave exactly as it did before this field
    existed -- see
    ``test_the_router_ranked_by_position_unless_told_to_rank_every_cycle.py::
    test_the_default_reproduces_first_past_the_bar_exactly``.

    **On**, for the router design §9-D1/D2 builds from
    ``[webull_chain, cboe_delayed]``: "Webull and Cboe are each asked every
    cycle their own cadence allows; the router picks the better measured
    book. No 'ask Webull first, fall back to Cboe' ordering." (G4 sets this
    when it wires the armed router; it is not read anywhere in this module
    except here.)

    With it on, every fetcher is tried every cycle (subject to
    ``deadline_s``, exactly as today), and the winner is the highest-ranked
    ONE, whether or not it individually clears ``min_quality`` /
    ``min_quotable_share`` / ``min_tradeable`` -- a source that clears the
    full bar always outranks one that does not, and among sources that tie
    on that, the existing tiebreak stands: what the account can buy, then
    measured quality. Never by which fetcher happened to be asked first.
    """

    def fetch(self, now: dt.datetime) -> ChainSelection:
        """Try each source until one is good enough.

        A source that answers but is unusable does not stop the search: at the
        open, one provider had 5% two-sided quotes while another had 93%.

        With ``rank_every_cycle`` (off by default -- see its docstring),
        "good enough" stops meaning "the first one that clears the bar" and
        starts meaning "every source is asked, and the best measured one
        wins" -- every fetcher below is tried each cycle, subject to
        ``deadline_s`` exactly as today.
        """
        attempts: list[ChainAttempt] = []
        # Populated only in `rank_every_cycle` mode, where the loop below
        # already asks and scores every fetcher: keyed by name, so
        # `_cross_check` can reuse a snapshot it already has for THIS `now`
        # instead of asking the fetcher a second time. Off by default this
        # stays empty and `_cross_check` behaves exactly as before -- see
        # `test_off_still_matches_the_pinned_cross_check_cadence`.
        #
        # The value is `None` for a fetcher that was asked and had nothing to
        # show -- raised, returned `None`, or declared itself not due -- and
        # a real snapshot for one that answered. Both are "already asked this
        # cycle", and `_cross_check` must not ask either kind again: before
        # this fix only a SUCCESS was recorded here, so a fetcher that timed
        # out, or raised `SourceNotDue`, was asked once by the ranking loop
        # and asked AGAIN by `_cross_check` a moment later for the exact same
        # `now` -- the WB-3 review fix (`test_rank_every_cycle_did_not_
        # double_fetch_the_losing_source`) closed this for the success case
        # and left the failure cases open (verifier round1, B2): a timing-out
        # Cboe paid its timeout twice inside one cycle's budget.
        asked_this_cycle: dict[str, ChainSnapshot | None] = {}
        best: tuple[tuple[bool, int, float], ChainSnapshot, str] | None = None
        # Tracked apart from `best` on purpose. A snapshot past the ceiling is
        # not a worse candidate, it is not a candidate: it may only be used when
        # there is nothing else at all, and then the question is which is
        # closest to now, not which is deepest.
        #
        # Keyed `(age, -tradeable, -quality)` and taken at the minimum, so the
        # freshest still wins outright and only a *tie* on age falls through to
        # what the account can buy and then to measured quality. The tie is not
        # hypothetical since the ceiling began reading the calendar floor: out
        # of session every source floors to the same number, so a bare age
        # comparison would have handed the selection to whichever source happens
        # to be listed first -- which is the one thing this module exists to
        # stop doing.
        stalest_fallback: tuple[
            tuple[float, int, float], ChainSnapshot, str, float] | None = None
        started = time.monotonic()

        for name, fetch in self.fetchers:
            # Checked BEFORE asking, never after: a source that has not been
            # called cannot overrun. Recorded as skipped rather than failed,
            # because being out of time is not a verdict on the provider.
            if self.deadline_s > 0 and time.monotonic() - started > self.deadline_s:
                attempts.append(ChainAttempt(
                    name, False, skipped=True,
                    error=f"router out of time ({self.deadline_s:.0f}s)"))
                continue
            try:
                snap = fetch(now)
            except SourceNotDue as exc:
                # Not asked, so not a verdict on the source -- but WHY it was
                # not asked is the fetcher's to say, and it said it. This wrote
                # "not due yet" for every skip, so /api/blockers showed
                # "nasdaq_chain: not asked (not due yet)" while `app._nasdaq`
                # raised "switched off: api.nasdaq.com/robots.txt ..." --
                # measured live -- and an open Cboe breaker, the only armed
                # chain source, would have read as waiting its turn. Stale
                # data must be visibly stale; a degraded source visibly so.
                attempts.append(ChainAttempt(name, False, skipped=True,
                                             error=_not_due_reason(exc)))
                if self.rank_every_cycle:
                    # Not due is still "asked": the fetcher was consulted for
                    # THIS `now` and had nothing to hand back. Recording
                    # `None` stops `_cross_check` asking it again in the same
                    # cycle, which would only earn a second `SourceNotDue`.
                    asked_this_cycle[name] = None
                continue
            except Exception as exc:
                attempts.append(ChainAttempt(name, False, error=f"{type(exc).__name__}"))
                if self.rank_every_cycle:
                    # The failure itself is the reason not to ask again: a
                    # host that just timed out is not made faster by a second
                    # call inside the same cycle's budget (B2).
                    asked_this_cycle[name] = None
                continue
            if snap is None or not snap.quotes:
                attempts.append(ChainAttempt(name, False, error="no data"))
                if self.rank_every_cycle:
                    asked_this_cycle[name] = None
                continue

            if self.rank_every_cycle:
                # This fetcher has now been asked for `now` -- record what it
                # returned so `_cross_check` never asks it again this cycle.
                asked_this_cycle[name] = snap

            accuracy = assess_data(snap, band=self.tradeable_band)
            tradeable = self._tradeable(snap)
            quotable = snap.quotable()
            # The age the ceiling judges, and it is the one R9 judges: the
            # vendor's claim floored by the exchange calendar. `data_age_s` is
            # a stamped constant, so out of session it says 900 about a book
            # that has not moved since the close. See `max_age_s`.
            age = self._ceiling_age(snap, now)
            within_ceiling = self.max_age_s <= 0 or age <= self.max_age_s
            attempt = ChainAttempt(
                name=name, ok=True, contracts=len(snap.quotes),
                quotable=len(quotable), quality=accuracy.score,
                tradeable=tradeable,
                # Two ages, and they are not interchangeable. `age_s` is what
                # the SOURCE said; `ceiling_age_s` is that floored by the
                # calendar, which is what the ceiling just judged. `app.py`
                # derives a publisher content timestamp from the first, so a
                # calendar figure put there is a tier blend -- see `age_s`.
                age_s=float(snap.data_age_s), ceiling_age_s=age,
                age_measured=snap.age_is_measured,
                beyond_ceiling=not within_ceiling,
                replayed=getattr(snap, "replayed", False),
                volume_unknown=sum(1 for q in quotable if not q.volume_known),
                open_interest_unknown=sum(
                    1 for q in quotable if not q.open_interest_known),
            )
            attempts.append(attempt)

            if not within_ceiling:
                # A hard constraint, applied before scoring rather than after.
                # It cannot be expressed as a score: quality is flat past the
                # freshness clamp, so the day-old book wins on depth.
                key = (age, -tradeable, -accuracy.score)
                if stalest_fallback is None or key < stalest_fallback[0]:
                    stalest_fallback = (key, snap, name, accuracy.score)
                continue

            clears_bar = (accuracy.score >= self.min_quality
                         and attempt.quotable_share >= self.min_quotable_share
                         and tradeable >= self.min_tradeable)
            # Ranked on clearing the full bar first, then on the hard
            # affordability gate ("rank only what you can buy" applied one
            # level up, CLAUDE.md), and only THEN on measured quality, with
            # raw tradeable count as the final tiebreak.
            #
            # `clears_bar` leads the tuple so a source that clears every gate
            # always outranks one that does not, in EITHER mode below: with
            # `rank_every_cycle` off, nothing that reaches this line can ever
            # have `clears_bar=False` and survive to be compared here anyway
            # (a clearer returns immediately, just below), so the leading
            # element is inert there.
            #
            # `tradeable >= self.min_tradeable` is next: it is the hard
            # constraint CLAUDE.md says must be applied BEFORE scoring, not
            # folded into it, because a source with nothing tradeable is
            # useless regardless of how good its quality score reads.
            #
            # Quality comes before raw tradeable count -- this is the fix,
            # not the original shape. It used to be `tradeable` third and
            # `accuracy.score` last, so once both sources cleared the
            # affordability gate the tiebreak was still the raw COUNT, and a
            # one-contract difference (routine: hot coverage may run as low
            # as 0.90, and Webull selects on an ESTIMATED delta) decided the
            # winner ahead of a real quality gap. MEASURED in the verifier's
            # probe (round1, B1): with `rank_every_cycle=True`, a 3s-old book
            # scoring 0.96 with 349 tradeable contracts LOST to a 300s-old
            # book scoring 0.873 with 350 -- one more tradeable contract beat
            # eight points of measured quality. Design §9-D2: "the router
            # picks the better measured book", not the one with marginally
            # more of what a delta estimate happened to count that cycle.
            # Once both sides have already cleared `min_tradeable`, MORE
            # tradeable contracts is not evidence of a BETTER book; a higher
            # score is.
            rank = (clears_bar, tradeable >= self.min_tradeable,
                    accuracy.score, tradeable)
            if best is None or rank > best[0]:
                best = (rank, snap, name, clears_bar)

            if clears_bar and not self.rank_every_cycle:
                self._cross_check(snap, name, now, started)
                self.last = ChainSelection(
                    snap, name, accuracy.score, attempts,
                    agreement=self._reported_agreement(now, name),
                    age_s=age, ceiling_s=self.max_age_s)
                self._record_cycle_counts(attempts, name)
                return self.last

        if best is not None:
            # Either nothing cleared the bar (the only way to reach here with
            # `rank_every_cycle` off -- see the comment above), or every
            # fetcher was ranked and this is the overall winner. Returned
            # either way, flagged `below_bar` only when it did not itself
            # clear every gate, so the capability ladder and the confidence
            # score can react rather than the bot silently trading on the
            # worst available data.
            rank, snap, name, clears_bar = best
            self._cross_check(snap, name, now, started,
                              already_fetched=asked_this_cycle)
            self.last = ChainSelection(
                # `rank[2]` is `accuracy.score` -- read positionally out of
                # the tuple rather than recomputed, so this can never drift
                # from what `rank` was actually compared on. It moved from
                # index 3 to index 2 when the rank tuple's tiebreak order
                # changed (B1: quality now outranks raw tradeable count), and
                # reading the old index here would have quietly reported the
                # WINNING source's tradeable COUNT as its quality score.
                snap, name, rank[2], attempts, below_bar=not clears_bar,
                agreement=self._reported_agreement(now, name),
                age_s=self._ceiling_age(snap, now), ceiling_s=self.max_age_s)
            self._record_cycle_counts(attempts, name)
            return self.last

        if stalest_fallback is None:
            self.last = ChainSelection(None, None, 0.0, attempts,
                                       ceiling_s=self.max_age_s)
            self._record_cycle_counts(attempts, None)
            return self.last

        # Every source is past the ceiling. The freshest of them is handed on
        # so marks and exits still have a book, flagged so nothing reads it as a
        # price. No cross-check: comparing a day-old book against a live one
        # measures the day, not the sources, and that number is carried forward
        # for ten minutes into cycles that may have a perfectly fresh chain.
        key, snap, name, score = stalest_fallback
        age = key[0]
        self.last = ChainSelection(
            snap, name, score, attempts, below_bar=True, beyond_ceiling=True,
            # `None`, not the carried-forward measurement. The comment above
            # says no cross-check is run here; passing the previous one anyway
            # contradicted it, and let a 21-hour book inherit
            # `sources_agreeing = 2` and a near-zero cross-source error from a
            # comparison made against a book that no longer exists. A panel
            # reporting two sources agreeing about a day-old chain is the
            # "dashboard that looks fine while the feed is dead", in the branch
            # that exists precisely because the feed is dead.
            agreement=None,
            age_s=age, ceiling_s=self.max_age_s)
        self._record_cycle_counts(attempts, name)
        return self.last

    def _reported_agreement(self, now: dt.datetime,
                            chosen_name: str) -> Agreement | None:
        """The cross-check, if it is still about the market being priced.

        Past ``agreement_max_age_s`` the measurement is handed on with its error
        removed rather than dropped, so the dashboard says the check went stale
        instead of saying it never happened.

        **And only if it is about the book being priced.** A measurement taken
        with another source chosen is a statement about two other books, and it
        is not reported at all: the triage probe printed "using yahoo at 96%
        quality; nasdaq agrees to 0.00%" -- a cboe/nasdaq comparison credited
        to yahoo, sources_agreeing=2 -- and, with two sources, "using nasdaq
        ...; nasdaq agrees", a source vouching for itself. ``None`` rather than
        an expired record, because "last agreed ... too old to count" would
        still name a pair that has nothing to do with this selection.
        """
        if self.agreement is None or self.agreement.chosen != chosen_name:
            return None
        if self.agreement.error is None:
            return self.agreement
        if self.agreement.is_fresh(now, self.agreement_max_age_s):
            return self.agreement
        return replace(self.agreement, error=None, expired=True)

    @staticmethod
    def _ceiling_age(snap: ChainSnapshot, now: dt.datetime) -> float:
        """The age ``max_age_s`` is compared against. One definition, one place.

        The vendor's ``data_age_s`` floored by the exchange calendar, which is
        the same number ``risk.rules.r9_quote_freshness`` and the dashboard
        header read -- ``market_calendar.age_at_least_s``. A ceiling that
        differs from the gate it claims to mirror is a silent divergence, and
        that claim is written out in ``max_age_s`` above.

        Never raises, and falls back to the raw claim: a router that throws
        costs the cycle its chain, and a chain nobody can mark is worse than one
        whose age is the vendor's assumption.

        **The claim is the worse of ``data_age_s`` and ``priced_age_s``**, the
        same worse-of ``ChainSnapshot.quote_age_for`` hands R9. It read
        ``data_age_s`` alone, and in the first fifteen minutes of a session the
        two disagree by a day: at 09:35 ET a Nasdaq book declares 900s while
        its quotes were struck at the previous close, ``priced_age_s``
        63,300s (triage probe on ``parse_nasdaq``). The router preferred that
        book as inside the ceiling, with no staleness clause on
        ``/api/blockers``, and R9 then refused every entry on it. The raise
        only ever raises -- ``priced_age_s`` is ``None`` where nothing here
        solved greeks (Cboe) and 900 in session past the opening window -- so
        no ordinary cycle's choice moves.

        ``ChainAttempt.age_s`` keeps the vendor's own ``data_age_s``: that one
        becomes a publisher content timestamp in ``app.py`` and a figure this
        tree derived must never be written there.
        """
        claimed = float(snap.data_age_s)
        try:
            priced = snap.priced_age_s
            if priced is not None and float(priced) > claimed:
                claimed = float(priced)
        except Exception:
            pass                # the declared age, as before; never raise
        try:
            floored = age_at_least_s(claimed, now,
                                     measured=bool(snap.age_is_measured))
        except Exception:
            return claimed
        return claimed if floored is None else float(floored)

    def _tradeable(self, snap: ChainSnapshot) -> int:
        """How many contracts the account could buy from this snapshot.

        Never raises: a counter that fails must not cost the cycle its chain.
        An uncountable snapshot returns 0 and therefore loses to any source that
        could be counted, which is the conservative direction.
        """
        if self.count_tradeable is None:
            return self.min_tradeable      # unknown does not bind the gate
        try:
            return int(self.count_tradeable(snap))
        except Exception:
            return 0

    # ------------------------------------------------------------ win/refusal counters
    def _record_cycle_counts(
        self, attempts: list[ChainAttempt], winner: str | None,
    ) -> None:
        """Update ``source_wins`` / ``refusals`` for one completed ``fetch()``.

        Called from every return path in ``fetch`` -- the early clears-bar
        return, the ranked-best return, the no-source-at-all return, and the
        beyond-ceiling fallback return -- so none of them can again pick a
        source with nothing counting it. ``winner`` is ``None`` only when no
        source answered at all, in which case every attempt is a refusal and
        nothing wins.
        """
        if winner is not None:
            self._safe_record(winner=winner)
        for a in attempts:
            if a.name == winner:
                continue
            self._safe_record(refused=a.name, reason=_refusal_bucket(a))

    def _safe_record(self, *, winner: str | None = None,
                     refused: str | None = None, reason: str | None = None) -> None:
        """However ``_record_counts`` fails, the cycle keeps its chain.

        These two dicts are dashboard diagnostics, not the trading path, and
        CLAUDE.md is explicit that a cycle never raises. Whatever goes wrong
        recording a win or a refusal -- a bad reason string, a future
        refactor that makes ``_record_counts`` throw -- must never cost
        ``fetch()`` its return value. The wrapping happens here, at the call
        site, rather than inside ``_record_counts`` itself, so it holds no
        matter what ``_record_counts`` does or is replaced with --
        ``test_a_counter_that_raises_never_costs_the_cycle_its_chain``
        proves this by replacing ``_record_counts`` outright.
        """
        try:
            self._record_counts(winner=winner, refused=refused, reason=reason)
        except Exception:
            log.exception("chain_router: failed to record source counts "
                          "(winner=%r refused=%r reason=%r)",
                          winner, refused, reason)

    def _record_counts(self, *, winner: str | None = None,
                       refused: str | None = None, reason: str | None = None) -> None:
        """Update ``source_wins`` / ``refusals`` by whole-dict reassignment.

        **Never mutates in place.** ``/api/blockers`` reads these two dicts
        from the dashboard's own thread while this runs on the trading-loop
        thread, with no lock between them -- exactly the shape ``.last`` and
        ``.agreement`` already have, and they have always been safe cross-
        thread reads because each cycle swaps in a whole, frozen replacement
        rather than mutating what a reader might be iterating.
        ``source_wins[name] += 1`` in place would put a long-lived, growing
        dict under a concurrent reader's ``dict(...)`` copy for the first
        time in this class: a reader's copy landing mid-mutation raises
        ``RuntimeError: dictionary changed size during iteration``, and
        ``test_the_blockers_endpoint_survives_a_concurrent_writer_without_
        locking`` reproduces exactly that when this method is changed back
        to mutate in place.
        """
        if winner is not None:
            updated_wins = dict(self.source_wins)
            updated_wins[winner] = updated_wins.get(winner, 0) + 1
            self.source_wins = updated_wins
        if refused is not None:
            bucket = reason or "unknown"
            updated_refusals = {src: dict(reasons)
                                for src, reasons in self.refusals.items()}
            per_source = dict(updated_refusals.get(refused, {}))
            per_source[bucket] = per_source.get(bucket, 0) + 1
            updated_refusals[refused] = per_source
            self.refusals = updated_refusals

    # ----------------------------------------------------------------- cross-check
    def _cross_check(self, chosen: ChainSnapshot, chosen_name: str,
                     now: dt.datetime, started: float | None = None,
                     already_fetched: dict[str, ChainSnapshot | None] | None = None
                     ) -> None:
        """Ask a different source whether it agrees, at most every ten minutes.

        Never raises and never changes the chosen snapshot. A cross-check that
        fails leaves the previous measurement in place with its own timestamp, so
        a stale agreement can be recognised as stale rather than mistaken for a
        fresh one.

        A measurement is reused only for the source it was taken for. With a
        different source chosen, the stored one compares two other books, so a
        fresh check runs now -- and when the previous winner still answers, the
        new pair is measured on this same cycle.

        ``started`` is ``fetch``'s own monotonic start, and ``deadline_s`` binds
        here exactly as it binds in ``fetch``: checked before each partner is
        asked, never after. This loop checked nothing, so a cycle whose winner
        had already spent the 12s budget still asked a partner, which ran to its
        own client timeout -- 40s for Nasdaq -- and a failed check stores
        nothing, so it repeated every cycle: the 139-second chain fetch
        ``deadline_s`` exists to stop, reintroduced after the loop it bounds.
        Out of time is not a verdict on anyone, so nothing is recorded.

        That check alone does not close it. With a fast winner nothing is spent
        when this loop starts, so the partner is asked and hangs regardless; the
        second half is ``_judge_partner_time``, which benches a partner whose
        call ran past the budget left so it is not asked again next cycle.

        ``already_fetched`` is ``rank_every_cycle``'s own ranking loop handing
        over what it already asked THIS ``now``: a name present there was
        already asked a moment ago in ``fetch``, so asking it again here would
        burn a second request for a comparison that needs nothing new -- the
        review finding this parameter exists to close (WB-3, ``test_rank_
        every_cycle_did_not_double_fetch_the_losing_source``).

        A present value is one of two things, and both mean "do not call the
        fetcher again": a real snapshot, already scored a moment ago and
        reused as-is here with no new call, no deadline check (nothing is
        being asked, so nothing can overrun) and no bench judged (a snapshot
        that already exists cannot have hung); or ``None``, meaning the
        ranking loop asked this fetcher for THIS ``now`` and it raised, timed
        out, returned nothing, or declared itself not due -- in which case
        there is nothing to compare and the name is skipped outright, exactly
        as if it had failed here a second time, without paying for that
        second failure (verifier round1, B2: before this, a losing fetcher
        that raised was asked AGAIN by this method every cycle, so a timing
        -out Cboe paid its timeout twice inside one cycle's budget).
        """
        if (self.agreement is not None
                and self.agreement.chosen == chosen_name
                and self.agreement.is_fresh(now, self.cross_check_every_s)):
            return
        if self.publish_chosen is not None:
            try:
                self.publish_chosen(chosen)
            except Exception:
                return          # a hook must never break the cycle
        for name, fetch in self.fetchers:
            if name == chosen_name:
                continue
            if already_fetched is not None and name in already_fetched:
                other = already_fetched[name]
                if other is None:
                    # Already asked this cycle by the ranking loop, and it had
                    # nothing to show -- a raise, a timeout, `None`, or
                    # `SourceNotDue`. Asking again would only pay for the same
                    # failure twice inside one cycle's budget (B2).
                    continue
            else:
                if (started is not None and self.deadline_s > 0
                        and time.monotonic() - started > self.deadline_s):
                    return
                until = self.partner_benched_until.get(name)
                if until is not None and now < until:
                    continue    # overran recently: not asked, not waited on
                asked_at = time.monotonic()
                try:
                    other = fetch(now)
                except Exception:
                    continue
                finally:
                    self._judge_partner_time(name, now, started, asked_at)
            if other is None or not other.quotes:
                continue
            if self.max_age_s > 0 and self._ceiling_age(other, now) > self.max_age_s:
                # The partner is past the ceiling, so the difference between
                # the two books is mostly the hours between them. Recording it
                # as a source disagreement would charge `assess_data` for the
                # time gap -- 10% error zeroes a fifth of the data score -- and
                # the number is carried forward for ten minutes into cycles
                # whose own chain is perfectly fresh.
                continue
            gap = abs(self._ceiling_age(chosen, now) - self._ceiling_age(other, now))
            if gap > CROSS_CHECK_MAX_AGE_GAP_S:
                # Both sides can be well inside the ceiling and still be
                # measuring different instants -- a real-time Webull book a
                # few seconds old against a Cboe book at its measured 900s
                # floor. That gap is market movement, not disagreement between
                # sources, and charging it to the agreement term would zero it
                # for a partner that never disagreed about anything. See
                # `CROSS_CHECK_MAX_AGE_GAP_S`. A delayed Webull against Cboe
                # -- both near the same floor -- is still compared.
                continue
            error, compared = compare_snapshots(chosen, other)
            if error is None:
                continue
            self.agreement = Agreement(error=error, compared=compared,
                                       against=name, at=now, chosen=chosen_name)
            return

    def _judge_partner_time(self, name: str, now: dt.datetime,
                            started: float | None, asked_at: float) -> None:
        """Bench a cross-check partner whose call ran past the budget left.

        The check-before-asking in ``_cross_check`` binds only once the budget
        is already spent. With a fast winner -- the normal case, Cboe answering
        or replaying in milliseconds -- nothing is spent when the check starts,
        so a hanging partner was asked and ran to its own client timeout (40s
        for Nasdaq, 20s for Yahoo), returned nothing, stored nothing, and was
        asked again the next cycle. Triage's probe: a 0.5s partner against a
        0.1s deadline, 2 asks in 2 cycles, every fetch 5x its budget.

        Nothing here can cut a fetcher off mid-call: fetchers take no timeout,
        and abandoning one on a thread would leave it running into the next
        cycle against the same HTTP client. So the first overrun is paid, once,
        and the partner is then not asked for ``partner_cooldown_s``, doubling
        on each consecutive overrun up to ``partner_cooldown_max_s``. An answer
        inside the budget clears the bench. Out of time is judged against what
        was LEFT when the partner was asked, so a partner is benched only when
        its own call is what took the cycle past ``deadline_s``.

        Never raises: this runs in a ``finally`` on the live chain stage.
        """
        try:
            if self.deadline_s <= 0:
                return
            spent = time.monotonic() - asked_at
            left = (self.deadline_s if started is None
                    else self.deadline_s - (asked_at - started))
            if spent <= left:
                self.partner_benched_until.pop(name, None)
                self.partner_strikes.pop(name, None)
                return
            strikes = self.partner_strikes.get(name, 0) + 1
            self.partner_strikes[name] = strikes
            bench = min(self.partner_cooldown_s * 2 ** (strikes - 1),
                        self.partner_cooldown_max_s)
            self.partner_benched_until[name] = now + dt.timedelta(seconds=bench)
            log.warning(
                "chain cross-check: %s took %.1fs with %.1fs of the %.0fs "
                "budget left; not asking it to cross-check for %.0fs "
                "(overrun %d in a row)", name, spent, max(left, 0.0),
                self.deadline_s, bench, strikes)
        except Exception:
            pass                # the bench is a courtesy; never the cycle's end


def _not_due_reason(exc: SourceNotDue) -> str:
    """What a skipped source's attempt says, taken from the fetcher that skipped it.

    ``fetch_chain`` raises ``SourceNotDue(spec.name)`` for a genuine crawl-delay
    skip, and a bare identifier is a name, not a reason: "cboe_delayed: not
    asked (cboe_delayed)" would say less than the text it replaced. So an empty
    message or a bare name keeps the old "not due yet"; anything with words in
    it -- "switched off: ... robots.txt ...", "cdn.cboe.com: breaker open" -- is
    the reason, verbatim.
    """
    reason = str(exc).strip()
    if not reason or reason.isidentifier():
        return "not due yet"
    return reason


def _refusal_bucket(a: ChainAttempt) -> str:
    """Coarse reason a losing attempt is filed under in ``ChainRouter.refusals``.

    Deliberately coarse -- four buckets, not the free-text ``describe()`` --
    because this feeds a per-source, per-reason *count* meant to answer "why
    does this source keep losing", not to reproduce the one-cycle detail
    ``chain_attempts`` already serves in full.
    """
    if a.skipped:
        return "not_asked"
    if not a.ok:
        return "failed"
    if a.beyond_ceiling:
        return "beyond_ceiling"
    return "below_bar"
