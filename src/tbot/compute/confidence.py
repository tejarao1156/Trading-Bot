"""What the confidence rate means, and what it tells you to buy.

A number between 0 and 1 is useless unless it says what to do. This module turns
the news confidence score into a **stated recommendation** and, separately,
reports how much the underlying data can be trusted.

The two are deliberately kept apart:

* **Confidence** answers "how sure are we of the direction?" It comes from the
  news: who reported it, how many independent outlets agree, how fresh it is.
* **Data accuracy** answers "how sure are we of the numbers?" It comes from the
  feeds: how stale the chain is, whether independent sources agree on open
  interest and volume, how much of the book carries usable greeks.

A high confidence on bad data is not a trade. Both must clear their thresholds,
and the recommendation says which one is holding it back.
"""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

from tbot.compute.timeto import market_date
from tbot.config import DEFAULTS
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.events import Timing

log = logging.getLogger(__name__)

__all__ = [
    "BANDS",
    "DEFAULT_BAND",
    "TENOR_FLOOR_DTE",
    "Action",
    "Band",
    "ConfidenceReading",
    "DataAccuracy",
    "TradeableBand",
    "assess_data",
    "band_for",
    "explain",
]


class Band(StrEnum):
    NONE = "none"           # below 0.40
    WATCH = "watch"         # 0.40 - 0.60
    LEAN = "lean"           # 0.60 - 0.75
    ACT = "act"             # 0.75 - 0.90
    STRONG = "strong"       # 0.90 and above


class Action(StrEnum):
    IGNORE = "ignore"
    WATCH = "watch"
    SMALL = "small"         # half size, tighter delta
    NORMAL = "normal"
    BLOCKED = "blocked"     # something else is stopping it


@dataclass(frozen=True, slots=True)
class BandSpec:
    """A confidence band and the language that goes with it.

    ``delta_min``/``delta_max`` are **displayed, not applied**. Nothing in the
    decision path reads them: the delta band the bot actually trades comes from
    ``single_leg_delta_min``/``max`` in the config, applied by
    ``MarketView.affordable`` before scoring. The only reader is
    ``/api/confidence``, which renders this table, so the panel advertises a
    band the engine does not use. Removing the fields means changing that
    endpoint; recorded here rather than left to be rediscovered.
    """

    band: Band
    floor: float
    action: Action
    size_multiplier: float
    delta_min: float
    delta_max: float
    meaning: str


# The thresholds are conventions, chosen so the language is consistent, not
# discoveries. What makes them meaningful is that each carries a stated action.
BANDS: list[BandSpec] = [
    BandSpec(Band.STRONG, 0.90, Action.NORMAL, 1.00, 0.45, 0.65,
             "A tier-one source, corroborated and fresh. Act at full size."),
    BandSpec(Band.ACT, 0.75, Action.NORMAL, 1.00, 0.40, 0.60,
             "Multiple independent outlets agree and the news is recent. Act."),
    BandSpec(Band.LEAN, 0.60, Action.SMALL, 0.50, 0.40, 0.55,
             "Enough to lean on at half size. One more source would settle it."),
    BandSpec(Band.WATCH, 0.40, Action.WATCH, 0.0, 0.0, 0.0,
             "Real but thin. Watch for corroboration; do not trade it."),
    BandSpec(Band.NONE, 0.0, Action.IGNORE, 0.0, 0.0, 0.0,
             "Not enough to act on. Usually a single low-reliability source."),
]


def band_for(confidence: float, *,
            learned: Mapping[str, float] | None = None) -> BandSpec:
    """Which band a confidence score falls into.

    ``learned`` is optional and ``None`` by default -- every existing caller
    that does not pass it gets exactly the frozen ``BANDS`` priors, unchanged.
    When given (``calibration.band_floors``, keyed by ``str(Band)``), a
    band's own learned floor is used in place of its prior for the
    comparison. Without this, 30+ graded lessons could move a band's floor
    in ``calibration.py`` and the display could even show the moved number
    (``/api/confidence``), while every classification through this function
    -- the one thing a floor is *for* -- went on reading the unmoved prior
    forever (BLIND-RUN-REST3 survivor learning-core#8).
    """
    for spec in BANDS:
        floor = (learned.get(str(spec.band), spec.floor)
                 if learned is not None else spec.floor)
        if confidence >= floor:
            return spec
    return BANDS[-1]


TENOR_FLOOR_DTE = 1
"""The shortest tenor the engine will buy: never an option expiring today.

R18, applied in ``app._candidate_universe`` as ``tenor_floor = 1`` before the
funnel ranks anything. It is a literal there and a literal here because it is
not a config row; if it ever becomes one, both read the row.
"""


@dataclass(frozen=True, slots=True)
class TradeableBand:
    """The contracts the engine may actually buy, as a filter.

    "Rank only what you can buy" applied to *scoring* rather than to ranking.
    ``assess_data``'s greek term used to be computed over the whole chain,
    including the deep-in-the-money and far-wing rows the option book
    structurally refuses -- rows whose missing greeks cost nothing, because no
    candidate was ever going to come from them.

    The numbers come from the same config keys ``_candidate_universe`` passes
    to ``MarketView.affordable_funnel``, never copied as literals: an operator
    who narrows ``single_leg_delta_min`` must not leave the data score
    measuring a band the engine stopped trading.

    **What this band deliberately is not.** Affordability and liquidity are
    also hard constraints on a candidate, and they are not here. They are facts
    about the account and the spread rather than about whether the *data*
    describes a contract, and folding a $98 cash balance into a data-quality
    score would make the number move for reasons that have nothing to do with
    the feed.
    """

    dte_min: int
    dte_max: int
    abs_delta_min: float
    abs_delta_max: float

    @classmethod
    def from_config(cls, config: Mapping | None = None) -> TradeableBand:
        cfg = DEFAULTS if config is None else config
        return cls(
            dte_min=TENOR_FLOOR_DTE,
            dte_max=int(cfg.get("max_dte", DEFAULTS["max_dte"])),
            abs_delta_min=float(cfg.get("single_leg_delta_min",
                                        DEFAULTS["single_leg_delta_min"])),
            abs_delta_max=float(cfg.get("single_leg_delta_max",
                                        DEFAULTS["single_leg_delta_max"])),
        )

    def holds(self, q: OptionQuote, asof: dt.date) -> bool:
        """Whether one contract is inside the band on ``asof``.

        The market's date, Eastern, supplied by the caller -- never
        ``date.today()``. At 21:34 Eastern the UTC date is already tomorrow and
        every tenor here would be a day short.
        """
        dte = (q.expiry - asof).days
        if not (self.dte_min <= dte <= self.dte_max):
            return False
        d = abs(q.delta)
        return self.abs_delta_min <= d <= self.abs_delta_max

    def select(self, quotes: list[OptionQuote], asof: dt.date) -> list[OptionQuote]:
        return [q for q in quotes if self.holds(q, asof)]

    def describe(self) -> str:
        return (f"{self.dte_min}-{self.dte_max} days, "
                f"|delta| {self.abs_delta_min:.2f}-{self.abs_delta_max:.2f}")


DEFAULT_BAND = TradeableBand.from_config()
"""The band the shipped configuration trades, so every caller scores one book.

``assess_data`` has five call sites, four of them in the dashboard, and they do
not all hold the live config. A default read from ``config.DEFAULTS`` means the
panel and the engine agree unless the operator has tuned a key -- and the one
caller that *does* hold the tuned config (``app.publish_view``) passes it, so
they agree then too.
"""


@dataclass(frozen=True, slots=True)
class DataAccuracy:
    """How much the numbers behind a decision can be trusted."""

    score: float                     # 0 to 1
    staleness_s: float
    greek_coverage: float
    """Share of the TRADEABLE BAND carrying a gamma somebody computed.

    Two changes from what this field used to hold, both PRD T6, and the
    docstring is here because the name did not change and the meaning did.

    **It is scored over the band, not the whole chain.** Measured on ONE live
    2,293-contract book of 2026-09-19 -- the PRD's own reading, ``T6``, and a
    single snapshot rather than a distribution: whole-book gamma coverage
    82.60%, but inside the band the engine may actually buy it was 533 of 533,
    100.00%. Scoring the rows the risk engine forbids buying charged the data
    score for gaps that could never reach a decision. The whole-book figure is
    still reported, in :attr:`greek_coverage_book`, so nothing that wants the
    old question has to recompute it.

    **One book is one book**, and the distribution is a separate artefact:
    ``docs/measurements/t6_greek_term_over_the_recorded_book.json``, regenerated
    read-only by ``scripts/measure_t6_greek_term.py`` over every snapshot in the
    operator's store. Read it before quoting a figure from this paragraph. What
    that replay can and cannot reach is itself split: the band term is EXACT
    (the traded band is a strict subset of the recording band the option-book
    parquet holds), and the pre-T6 whole-book term is NOT RECONSTRUCTIBLE AT
    ALL -- the parquet never held the far-wing rows, and
    ``chain_summary.contracts_usable`` is ``len(snap.quotable())``, not
    ``usable_for_gex()``. An earlier revision of this file quoted a before/after
    distribution over 2,963 snapshots that was this paragraph's 0.732 held
    constant across all of them; it is retracted in that artefact, with the
    reproduction that identifies it.

    **It is gamma alone.** It used to be ``usable_for_gex()``, which is
    ``gamma > 0 AND open_interest > 0`` -- so roughly a third of what was
    reported as a missing *greek* was a missing *open interest* wearing a
    greek's name, and the dashboard blamed the wrong input. Open interest is
    reported separately, in :attr:`positionable_share`. ``usable_for_gex`` is
    unchanged and still requires both: GEX legitimately needs them.

    **The honest caveat, because 0.25 of the score rests on it.** On a book
    this repository solves itself, delta and gamma come from the *same*
    implied-volatility solve: a row whose solve failed carries ``delta = 0.0``
    and is therefore already outside the band's delta floor. So on the Nasdaq
    feed this term is close to tautological and will read ~1.00 almost always
    -- and that much IS a distribution rather than one book: band gamma
    coverage is 1.0000 with minimum equal to median equal to maximum on every
    recorded snapshot of both feeds (``exact.traded_band_gamma`` in the
    artefact above, which is the half of that replay needing no assumption).
    It still discriminates where it can actually differ -- a vendor book like
    Cboe publishes delta and gamma as independent columns, and a feed that
    ships partial greeks, an empty band or a book of wings will move it.
    A term that reads 1.00 because everything buyable is covered is the true
    answer to the question asked; it is not evidence that the feed is good.
    """
    quotable_share: float            # share with a two-sided market
    sources_agreeing: int = 1
    cross_source_error: float | None = None    # relative disagreement, if measured
    notes: list[str] = field(default_factory=list)

    staleness_is_measured: bool = False
    """Whether :attr:`staleness_s` is a measurement or the source's assumption.

    False on every snapshot in the live store. This is the one place that
    census is written down in full; everywhere else in the tree points here.

    Queried read-only 2026-09-19T19:35Z: ``age_is_measured`` is 0 on **all
    6,159 rows** of ``chain_summary``, and ``nasdaq_chain``'s ``data_age_s`` is
    exactly 900 on **all 5,417** of its own. The zero is the load-bearing part;
    the totals move every cycle the bot runs and are dated for that reason, not
    for decoration. (``cboe_delayed`` is 900 on *none* of its 741: Cboe's own
    header lag is added to the assumed delay, so its age varies without any of
    it being measured. Varying is not measured.)

    **Scope, because the earlier wording was wrong.** This says "the live
    store", which begins 2026-09-14, and NOT "every snapshot this bot has ever
    taken". Checked against the pre-Webull archive
    (``tbot.sqlite3.bak-pre-webull-20260914T033517``, 2026-09-04 to
    2026-09-14): 293 ``nasdaq_chain`` rows written between 13:32Z and 21:27Z on
    2026-09-09 carry ``age_is_measured = 1``, and 3,137 older rows carry NULL
    from before the column existed. Those 293 are not a counter-example, they
    are the bug ``e1a8506`` fixed at 21:51Z that same day -- a delayed option
    book stamped with the underlying's real-time equity clock, reporting itself
    25.6s old against a true 947s, a 37x understatement. A measurement that was
    wrong is not a measurement, and an unqualified "ever" that a five-day table
    cannot support is the same kind of claim this attribute exists to stop.

    An assumption read back as a measurement is the "a 200 response is not
    health" mistake, and 35% of this score rests on it.

    **Not** named ``age_is_measured``. Three things in this tree could carry
    that name -- ``ChainSnapshot.age_is_measured`` (the publisher stamped the
    book), ``OptionQuote.has_vendor_stamp`` (a second source stamped one
    contract), and this (the age the score was computed at is a measurement) --
    and two of them were being served to the dashboard under the same JSON key
    on ``/api/market`` and ``/api/confidence``. They are different questions
    and disagree in every combination.

    It turns True only when a venue stamp actually *binds* -- which, by the
    conservative rule in :func:`assess_data`, means the measurement came back
    worse than the assumption. A measurement that came back better is recorded
    in :attr:`measured_age_s` and does not move the score, because a stamp
    covering the contracts under consideration is not a statement about the
    2,273 rows nobody stamped.
    """

    measured_age_s: float | None = None
    """The oldest venue-stamped age **inside the tradeable band**, or ``None``.

    Recorded whether or not it bound, so "we measured 60s and still scored the
    book at 900s" is visible rather than being a silent discard.

    **Scored over the band, not the whole chain** (design
    DESIGN-webull-primary-chain.md §2, G3 "data score fix"), for the same
    reason :attr:`greek_coverage` is: a warm sweep can hold rows up to five
    minutes older than the hot ones, and those wing rows -- far outside the
    delta band the engine may buy -- carry their own stamps for R9 and for
    the research record. Before this fix the book-level oldest stamp
    (:attr:`ChainSnapshot.measured_age_s`, computed over every row) aged the
    WHOLE score even when the stale row was one nobody could ever buy. When
    the band selects nothing this falls back to that whole-book figure --
    the conservative direction, because the whole book's oldest stamp can
    only be the same age or older than the band's.
    """

    measured_age_contracts: int = 0
    """How many contracts, INSIDE THE BAND, carried that stamp. Context for
    the number above: a measurement over 4 rows and one over 400 are not the
    same evidence. Falls back to the whole-book count alongside
    :attr:`measured_age_s` when the band is empty."""

    greeks_from_overlay: int = 0
    """Rows whose greeks came from a second source, filled into a gap.

    Provenance travels with the result. The snapshot's ``greeks_source`` says
    ``"solved"`` for the whole Nasdaq book; this says how many of those rows
    are not."""

    greek_coverage_book: float = 0.0
    """The same gamma question asked of the WHOLE chain, reported not scored.

    Kept because a reader of the old field was asking "how complete is this
    book", and that question still has an answer: it is just not the question
    the trade score should be charged for. Rendered into
    :attr:`notes` beside the band figure, so the two are never seen apart."""

    positionable_share: float | None = None
    """Share of the band whose open interest was PUBLISHED and positive.

    ``None``, not ``0.0``, when no band was scored -- the share of nothing is
    not zero. Split out of the greek term so the dashboard stops reporting an
    absent open interest as an absent greek. Deliberately **not** in the score:
    open interest is T-1 by OPRA's design and no feed can fix it, so charging
    the data score for it would charge it for the weather.

    "Published and positive" is two conditions and they are different: Nasdaq
    ships ``--`` on 28.9% of quoted rows (measured 2026-09-09), which
    ``open_interest_known`` records as a substitution, while a published zero
    is a measurement of a contract nobody holds."""

    band_contracts: int = 0
    """How many contracts the band selected. Context, and the fallback flag.

    A coverage of 100% over four rows and over 533 are not the same evidence.
    Zero means the band selected nothing and the score fell back to the
    whole-book metric, which is stated in :attr:`notes` rather than left to be
    inferred from a field nobody reads."""

    band: str = ""
    """The band those figures were measured over, in words. Empty when none was.

    Provenance travels with the result: "100% covered" means nothing without
    "of what", and the band is an operator-tunable config row rather than a
    constant."""

    @property
    def is_tradeable(self) -> bool:
        return self.score >= 0.60

    @property
    def label(self) -> str:
        if self.score >= 0.85:
            return "good"
        if self.score >= 0.60:
            return "usable"
        return "poor"


def _band_coverage(snap: ChainSnapshot, band: TradeableBand
                   ) -> tuple[list[OptionQuote], str]:
    """The band's rows, and why there are none when there are none.

    Separated and guarded because this is the one part of the score that needs
    a calendar and a per-contract tenor. ``assess_data`` is handed stand-in
    snapshots by several tests and by the dashboard's degraded paths, and a
    quality score that raises would take the cycle with it -- a cycle never
    raises. The failure answer is the empty band, which falls back to the
    whole-book metric this function replaced: the conservative direction,
    because the whole book always scores lower.
    """
    try:
        asof = market_date(snap.snapshot_ts)
        return band.select(snap.quotes, asof), ""
    except Exception as exc:                     # a calendar failure is not a band
        log.warning("the tradeable band could not be read off this snapshot: "
                    "%s: %s", type(exc).__name__, exc)
        return [], f"{type(exc).__name__}"


def assess_data(snap: ChainSnapshot, *, max_staleness_s: float = 1200.0,
                cross_source_error: float | None = None,
                sources_agreeing: int = 1,
                band: TradeableBand | None = None) -> DataAccuracy:
    """Score the quality of one chain snapshot.

    Four things degrade it, each measured rather than assumed: age, how much of
    the book has usable greeks, how much has a two-sided market, and whether an
    independent source agrees.

    **The greek term is scored over the band the engine may buy** (PRD T6), not
    over the whole chain. ``band`` of ``None`` means :data:`DEFAULT_BAND`, the
    shipped configuration; ``app.publish_view`` passes the live one so a tuned
    delta floor moves the score with it. When the band selects nothing -- a
    stand-in snapshot in a test, a book of wings, a calendar that cannot answer
    -- this falls back to the old whole-book ``usable_for_gex`` metric and says
    so in ``notes``. That direction is deliberate: the whole book always scores
    at or below the band, so the fallback can never flatter a snapshot.

    **"Measured rather than assumed" was not true of the first of the four**,
    and had never been true. ``data_age_s`` is the source's declared delay --
    exactly 900 on all 5,417 Nasdaq rows of the live store, with
    ``age_is_measured`` 0 on all 6,159 of its snapshots (queried read-only
    2026-09-19T19:35Z; see :attr:`DataAccuracy.staleness_is_measured` for the
    scope of that census). A second source that stamps its rows can now supply a real
    number for the contracts under consideration, and this function takes **the
    worse of the two** -- unconditionally, for every stamped row, whether or
    not that row had a gap the overlay filled. That qualifier is not
    decoration: an earlier draft of :func:`tbot.data.quote_overlay.apply_overlay`
    attached the stamp only alongside a fill, so on a source that publishes
    everything nothing was ever stamped and this paragraph was simply false.

    Worse-of, rather than simply preferring the measurement, because the only
    source in this tree that stamps anything answers twenty symbols a request:
    2,293 contracts would be 115 requests and 25.6 seconds of a 60-second
    cycle, so the stamp will always cover a sample.

    **The measurement itself is read over the tradeable band, not the whole
    chain** (design DESIGN-webull-primary-chain.md §2, G3). A source that
    sweeps a wider "warm" universe for research and GEX can stamp rows well
    outside the band the engine may buy, up to several minutes older than the
    hot rows it prices from. Taking the oldest stamp across the WHOLE book,
    as this once did, let a wing row nobody could ever purchase set the age
    -- and therefore the freshness term -- for a book whose tradeable rows
    were actually current. See :attr:`DataAccuracy.measured_age_s`.

    **What the asymmetry is, precisely.** It is a rule about what to do when an
    assumption is contradicted, NOT an inference about the chosen source's
    clock. A second venue saying its own numbers for a contract are 23,400
    seconds old does not prove Nasdaq's bid and ask for that contract are, and
    this function does not claim it does: what it claims is that a 900-second
    assumption which a second venue's evidence contradicts is no longer worth
    scoring at, and the conservative resolution of a contradiction is the worse
    number. The opposite move has no such defence -- a sample cannot show that
    the 2,273 rows nobody stamped are fresher than their source says, and a
    freshness term that accepted it would import optimism from twenty rows into
    a score that multiplies every rating. That is why the direction is fixed
    rather than symmetric, and why :attr:`DataAccuracy.staleness_is_measured`
    turns True only when the measurement binds.
    """
    notes: list[str] = []
    total = max(len(snap.quotes), 1)
    quotable = len(snap.quotable()) / total

    band = DEFAULT_BAND if band is None else band
    in_band, band_error = _band_coverage(snap, band)
    # The whole-book answer to the same question, reported rather than scored.
    # Gamma alone: `usable_for_gex` is gamma AND open interest, and blending
    # the two is what made the dashboard report a missing open interest as a
    # missing greek.
    greeks_book = sum(1 for q in snap.quotes if q.gamma > 0) / total
    positionable: float | None = None
    if in_band:
        greeks = sum(1 for q in in_band if q.gamma > 0) / len(in_band)
        positionable = sum(1 for q in in_band
                           if q.open_interest_known and q.open_interest > 0
                           ) / len(in_band)
        notes.append(
            f"greek coverage {greeks:.0%} over the {len(in_band)} contract(s) "
            f"inside the tradeable band ({band.describe()}); the whole "
            f"{len(snap.quotes)}-row book is {greeks_book:.0%}, and open "
            f"interest is published and positive on {positionable:.0%} of the "
            f"band")
    else:
        # Unknown is not zero, and an empty band is not a covered one: the old
        # whole-book metric is kept verbatim so the fallback is the behaviour
        # that existed before the band did, rather than a new number.
        greeks = len(snap.usable_for_gex()) / total
        notes.append(
            f"no contract is inside the tradeable band ({band.describe()}), so "
            f"greek coverage is scored over the whole {len(snap.quotes)}-row "
            f"book on gamma and open interest together"
            + (f" (the band could not be read: {band_error})" if band_error else ""))

    assumed_age = snap.data_age_s
    # Scored over the BAND, exactly as the greek term above is (G3 "data
    # score fix"): a warm-sweep wing row nobody can buy must not age the
    # whole book's freshness term just because it carries its own, older,
    # vendor stamp. `OptionQuote.measured_age_s` is per-contract already, so
    # the band-scoped oldest-stamp is computed the same way
    # `ChainSnapshot.measured_age_s` computes the whole-book one -- the
    # OLDEST rather than the median, for the same conservative reason: a
    # sample cannot claim the band is fresher than its worst stamped row.
    #
    # An empty band falls back to the whole book, in the one direction that
    # cannot flatter a snapshot: the whole book's oldest stamp is always the
    # same age or older than the band's, because the band is a subset of it.
    if in_band:
        band_ages = [q.measured_age_s(snap.ingest_ts) for q in in_band
                    if q.quoted_at is not None]
        measured_age = max(band_ages) if band_ages else None
        stamped = len(band_ages)
    else:
        measured_age = getattr(snap, "measured_age_s", None)
        stamped = getattr(snap, "measured_age_contracts", 0)
    age = assumed_age
    # The BOOK-level flag: whether the publisher stamped the snapshot. A
    # different question from the two below, which is why they no longer
    # share a name. See `OptionQuote.has_vendor_stamp`.
    age_measured = bool(getattr(snap, "age_is_measured", False))
    if measured_age is not None:
        if measured_age > assumed_age:
            age = measured_age
            age_measured = True
            notes.append(
                f"{stamped} stamped contract(s) measure {measured_age / 60:.0f} "
                f"minutes, worse than the {assumed_age / 60:.0f} assumed; the "
                f"measurement binds")
        else:
            notes.append(
                f"{stamped} stamped contract(s) measure {measured_age:.0f}s, "
                f"better than the {assumed_age:.0f}s assumed; recorded but not "
                f"used, because a sample cannot speak for the unstamped book")

    freshness = max(0.0, 1.0 - age / max(max_staleness_s, 1.0))
    if age > max_staleness_s:
        notes.append(f"snapshot is {age / 60:.0f} minutes old")
    if greeks < 0.5:
        notes.append(f"only {greeks:.0%} of the scored contracts carry a gamma")
    if quotable < 0.7:
        notes.append(f"only {quotable:.0%} has a two-sided quote")

    agreement = 1.0
    if cross_source_error is not None:
        agreement = max(0.0, 1.0 - cross_source_error / 0.10)   # 10% error -> zero
        if cross_source_error > 0.05:
            notes.append(
                f"independent sources disagree by {cross_source_error:.0%}"
            )
    elif sources_agreeing < 2:
        notes.append("only one source; no cross-check available")
        agreement = 0.85

    # `getattr` because this function is handed stand-in snapshots by several
    # tests and by the dashboard's degraded paths, and a quality score that
    # raises would take the cycle with it.
    overlaid_greeks = 0
    for q in snap.quotes:
        source_of = getattr(q, "source_of", None)
        if source_of is not None and source_of("delta") is not None:
            overlaid_greeks += 1
    if overlaid_greeks:
        notes.append(
            f"{overlaid_greeks} row(s) carry greeks filled from another source, "
            f"labelled per field rather than blended into the book's own")

    score = 0.35 * freshness + 0.25 * greeks + 0.20 * quotable + 0.20 * agreement
    return DataAccuracy(
        score=round(min(max(score, 0.0), 1.0), 3),
        staleness_s=age,
        greek_coverage=round(greeks, 3),
        quotable_share=round(quotable, 3),
        sources_agreeing=sources_agreeing,
        cross_source_error=cross_source_error,
        notes=notes,
        staleness_is_measured=age_measured,
        measured_age_s=measured_age,
        measured_age_contracts=stamped,
        greeks_from_overlay=overlaid_greeks,
        greek_coverage_book=round(greeks_book, 3),
        positionable_share=None if positionable is None else round(positionable, 3),
        band_contracts=len(in_band),
        band=band.describe() if in_band else "",
    )


@dataclass(frozen=True, slots=True)
class ConfidenceReading:
    """The full answer: how sure, why, and what to do about it."""

    confidence: float
    band: Band
    action: Action
    direction: str
    timing: Timing
    size_multiplier: float
    meaning: str
    reasons: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    data: DataAccuracy | None = None
    suggestion: dict | None = None

    carried_by: str = "news"
    """Which path produced this reading: ``news``, ``structure`` or ``chart``.

    Recorded at the moment the belief is formed. Scoring assumed "news" for
    every reading, so a structural thesis -- which has no headline at all -- was
    entered into the conviction as a news path and recorded as one.
    """

    ceiling: float = 1.0
    """The capability ladder's confidence ceiling, travelling with the reading.

    It used to be applied only inside ``score_cluster``, which scores news. On a
    DEGRADED cycle (ceiling 0.75) the chart path was therefore uncapped and
    could still reach 0.88, so the one number the ladder uses to say "this
    system is not fit to be confident" bound exactly one of the three paths that
    can open a position. Carried here so it binds all of them.
    """

    @property
    def is_actionable(self) -> bool:
        return self.action in (Action.SMALL, Action.NORMAL) and not self.blockers


def explain(
    confidence: float,
    *,
    direction: str,
    timing: Timing,
    components: dict[str, float] | None = None,
    sources: list[str] | None = None,
    data: DataAccuracy | None = None,
    in_event_window: str | None = None,
    carried_by: str = "news",
    ceiling: float = 1.0,
    learned: Mapping[str, float] | None = None,
) -> ConfidenceReading:
    """Turn a score into a stated recommendation, with its reasoning visible.

    ``learned``: see :func:`band_for`. ``None`` by default, so every caller
    that does not pass it -- including the research lab -- classifies
    against the frozen priors exactly as before; this fix's scope is the
    dashboard's own reading, not the lab's grading criteria.
    """
    spec = band_for(confidence, learned=learned)
    reasons: list[str] = []
    blockers: list[str] = []

    if components:
        r, c, d = components.get("R"), components.get("C"), components.get("D")
        if r is not None:
            reasons.append(f"best source reliability {r:.2f}")
        if c is not None:
            reasons.append(
                f"corroboration {c:.2f}"
                + (f" across {len(sources)} independent sources" if sources else "")
            )
        if d is not None:
            reasons.append(f"recency {d:.2f}")

    action = spec.action
    size = spec.size_multiplier

    # Scheduled news is already priced. Acting into it means paying a premium
    # that collapses whatever happens.
    #
    # The blocker is unconditional on the band, and that is a fix rather than a
    # tightening. It used to be raised only when the band's own action was
    # already SMALL or NORMAL, so a scheduled cluster scoring under the 0.60
    # LEAN floor produced a reading with an empty `blockers` list -- and
    # `score_contract` copies exactly that list. A 0.45 scheduled story
    # therefore reached the conviction model with nothing stopping it, where a
    # strong chart carried it over the threshold and the bot bought into a
    # foreseeable event. The band decides how much conviction there is; it says
    # nothing about whether the event was already priced.
    if timing is Timing.SCHEDULED:
        blockers.append(
            "scheduled event: the market has already priced the uncertainty"
        )
        if action in (Action.SMALL, Action.NORMAL):
            action, size = Action.WATCH, 0.0
    # Unknown timing is not "unscheduled". `classify_timing` returns UNKNOWN for
    # a headline it could not place, and UNCLASSIFIED is kept out of both timing
    # sets because calling it unforeseen "would be inventing a fact". This
    # function checked only SCHEDULED, so an UNKNOWN reading came back identical
    # to an UNSCHEDULED one with nothing recording that "not already priced" was
    # assumed rather than measured. The assumption is now stated.
    #
    # Stated, deliberately not enforced. A blocker here would be copied by
    # `score_contract` and refuse every unclassified story; capping the action
    # or size would change no order (the order path reads only BLOCKED from the
    # reading, and every entry is one contract) and would break the pinned
    # equivalence in `test_the_reclassified_classes_change_no_trading_
    # behaviour`. `==` rather than `is`: several callers pass timing as a plain
    # string, and "unknown" is the same StrEnum value.
    if timing == Timing.UNKNOWN:
        reasons.append(
            "timing unknown: treated as unscheduled, but whether the event was "
            "already priced is not known")
    if in_event_window:
        blockers.append(f"inside the blackout window for {in_event_window}")
        action, size = Action.BLOCKED, 0.0
    if data is not None and not data.is_tradeable:
        blockers.append(f"data accuracy {data.score:.2f} is too low to price a trade")
        action, size = Action.BLOCKED, 0.0
    if direction not in ("up", "down"):
        blockers.append("no clear direction")
        action, size = Action.WATCH, 0.0

    return ConfidenceReading(
        confidence=round(confidence, 3),
        band=spec.band,
        action=action,
        direction=direction,
        timing=timing,
        size_multiplier=size,
        meaning=spec.meaning,
        reasons=reasons,
        blockers=blockers,
        data=data,
        carried_by=carried_by,
        ceiling=ceiling,
    )

