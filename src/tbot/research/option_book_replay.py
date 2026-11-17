"""Replay the live exit ladder over the option book **this bot recorded itself**.

**The question.** The exit *shape* is the only thing this account has ever
earned money from: winners run to a target, losers are cut by a ratcheting stop,
and a 30.8% win rate clears a 23.8% break-even by about seven points. Thirteen
round trips puts that seven points about half a standard error from zero, so
nobody knows whether the shape is real.

:mod:`tbot.research.intraday_exit_replay` was built to answer it and **cannot**,
for a reason worth stating precisely: the Databento CSVs it reads carry an
integer ``instrument_id`` and no contract identity, so it runs on fixture
identity and :func:`~tbot.research.intraday_exit_replay.summarise` correctly
refuses to publish any statistic at all. Its last line is ``NO FINDING: contract
identity is 'fixture', ...``.

**The bot's own recorded option book does not have that problem.** Every row it
has written since 2026-09-16 carries a real OCC symbol and the ledger's fills
carry the same ones. So the measurement the OPRA replay could not make is
available for nothing: take the contract the account *actually bought*, at the
instant it *actually bought it*, walk the live exit rules forward over the
recorded book, and set what the ladder would have done beside what the bot did.

**It reuses the ladder rather than re-implementing it.**
:class:`tbot.research.intraday_exit_replay.ExitLadder` is the one copy of the
decide-here, fill-next state machine and it is what this module drives. Two exit
replays that drift apart is exactly the two-copies defect this repository keeps
paying for.

The mistake that would have made every number here a fabrication
----------------------------------------------------------------

**A recorded quote is stamped when it was captured, not when it was true.**
``snapshot_ts`` is the cycle's capture time; the quote inside it came off a feed
about **fifteen minutes** behind the market, which is the whole reason
:mod:`tbot.compute.freshmark` exists. Indexing the book by ``snapshot_ts`` and
pricing exits off it -- which the first draft of this module did -- sells a
position at the price it had fifteen minutes earlier while buying it at the
price the account really paid.

**What that cost, stated exactly rather than as a slogan, and reproduced.** The
first draft sold TSLA260921C00375000 into a $1.48 bid at an instant the market
for it was $0.76, and over the covered trips it reported a ladder-minus-bot
difference of **+$37.00** where the correctly clocked replay reports
**+$51.00**. That +$37.00 was re-measured against the real ledger on 2026-09-19
by forcing :attr:`BookQuote.effective_at` back to ``taken_at`` and re-running:
total +$37.00, mean +$3.36, 0.35 SE from zero, largest trip +$73.00. It
reproduces to the cent.
:func:`test_a_recorded_quote_is_placed_when_it_was_true_not_when_it_was_captured`
guards the fix on fixtures, where the defect is reinstated without touching a
ledger. The
direction of that gap is not the point and neither figure is significant. The
point is that the fills were taken at prices that did not exist when they were
taken, so the run had measured the shape of a lag rather than the shape of an
exit -- and on a different sample the same defect lands the other way.

**Measured, not assumed, and recomputable.** Every observation here is placed
at ``ingest_ts - data_age_s`` -- the row's *own* stated age, measured from the instant
this machine received it (see :attr:`BookQuote.effective_at` for why not from
``snapshot_ts``) -- and that
placement is corroborated out of sample against the account's 22 real fills (11
entries at the ask, 11 exits at the bid). This table **used to be prose**: the
figures were right but no code produced them, and the "930 s" in particular
appeared nowhere in this repository except in the sentence claiming it.
:func:`alignment_check` computes it now; ``--alignment`` prints it. Reproduced
2026-09-19:

===============================  ==========  ========  ==========
alignment                        median|err| mean|err| max|err|
===============================  ==========  ========  ==========
capture time (``snapshot_ts``)      $0.39      $0.366     $0.94
the row's own ``data_age_s``        $0.02      $0.028     $0.07
fixed lag, 900 s                    $0.02      $0.029     $0.09
===============================  ==========  ========  ==========

A 19x reduction in error. **The 930 s did not survive being computed**: on a 5 s
grid the mean error is minimised across a flat band from **925 s to 935 s**, and
quoting one second inside it was a precision 22 fills cannot support. The band
straddles the 900 s the rows declare, which is the point; nothing in the shipped
path is fitted, since it reads each row's own ``data_age_s``.

Signed, the fills sit a median **+$0.01 above** the aligned ask on entry and
**-$0.01 below** the aligned bid on exit -- both in the direction crossing a
spread puts them, which is the shape a correct alignment must have.

``data_age_s`` is an **assumption**: ``age_is_measured`` is false on every row
and ``publisher_stamped`` is false on every row, so no vendor stamped these
quotes. The table above is what makes the assumption usable -- it is checked
against fills the book never saw, rather than believed.

On that clock the book is a clean tape. Counted 2026-09-19 over the seven
traded contract-days, on the placed clock and inside regular hours:
**384-388 observations per traded contract**, median gap **60.1 s**, p90
102.6-111.8 s, max 184.1-191.2 s, and **zero** rows refused for being
undateable or for not advancing.

Those maxima are not trivia. The degraded threshold is 3 cycles = 180 s, so the
two contract-days' worst gaps are **both over it**, and that is where the two
DEGRADED windows come from. See :meth:`RecordedExitStudy.degradation`, which
prints the paired difference with those windows excluded as well as with them
in -- +$9.00 against +$51.00.

What is on disk, measured 2026-09-19
------------------------------------

**Do not read a count out of this paragraph; run** ``--census``. It was written
here as "157 files, 1,702,060 rows", which was true when it was taken and stale
within the hour: recounted the same evening the store held 159 files and then
161, 1,704,192 rows, because the recorder never stopped. :func:`store_census`
reads parquet footers only -- it does not materialise 1.7 million rows to count
them -- and stamps the instant it counted.

What does not drift is the shape. Partitions are ``date=YYYY-MM-DD``, Eastern,
from 2026-09-16. For each of the contracts the account traded on 09-17 and 09-18
the book holds **1,138-1,233 snapshots per contract-day, 100% two-sided**
(counted 2026-09-19), at a capture cadence whose median gap is 60.18 s.

**The files are two widths, currently a 151/10 split.** ``quoted_at``,
``quote_age_s`` and ``field_sources`` were added hours ago, and
``pq.read_table(path, schema=SCHEMA)`` fills them as NULL on a file written
before they existed. They are read as ``None`` here and never as ``0.0``: a
quote whose age nobody measured is not a quote that is zero seconds old. On this
disk today every one of the three is null on every row, **including in the wide
files** -- so the webull overlay's provenance columns exist and are empty, and
that is reported rather than assumed either way.

Displayed sizes are absent on ``nasdaq_chain`` and present on ``cboe_delayed``:
measured, 150 of the 1,233 snapshots on a traded contract-day carry a bid and
ask size and the other 1,083 carry neither. Absent is ``None`` everywhere here.
Reading it as zero once made every order in this project look unfillable.

The five disciplines this measurement stands or falls on
--------------------------------------------------------

*Sell at the bid.* The ladder's exit fills at the recorded **bid**, never the
mid. A mid-to-mid replay hands back half the round-trip spread, measured on the
OPRA book at 16-21% of mid, which is the same order as the entire margin under
test.

*Fill on the NEXT observation.* A decision taken on one observation fills on the
following one, about a minute later on this cadence. Same-bar fills are the most
common way a backtest invents an edge and would be especially flattering here,
because the exits are triggered by the very prices they would fill at.
:class:`~tbot.research.intraday_exit_replay.ExitLadder` enforces it for both
callers.

*No lookahead of any kind.* The ladder is handed observations in ascending
quote-time order and is never handed the outcome. The two diagnostics this
module reports about the bot's real exit are accumulated in the *same forward
pass* and passed to nothing.

*The entry is the account's own fill, on both arms.* The bot really paid
``entry_price`` at ``opened_at``, and that number sits a median $0.01 *above*
the book's aligned ask -- so using it is, if anything, the more conservative of
the two available entries, and it makes the exit the only thing the two arms
differ in. The consequence is stated where it bites: in the
:class:`~tbot.research.intraday_exit_replay.ReplayTrade` rows this module
builds, ``entry_ask`` and ``entry_mid`` are **both** that fill, so
``ReplayTrade.friction`` counts the exit half-spread alone. The entry spread was
paid in reality and is inside the fill price; the ledger cannot decompose it back
out, and inventing the decomposition from another source's mid would be a blend.

*The 2 uncovered round trips stay in the denominator.* The book begins
2026-09-16; the trips opened 2026-09-14 and 2026-09-15 have none. They are
reported as **uncovered**, by name, with the dollars the bot booked on them, and
never quietly dropped -- a sample that silently drops what it cannot see is a
flattering sample.

What this is NOT, stated before any number it produces
------------------------------------------------------

* **It does not reproduce the fifteen-minute decision handicap.** Live *saw*
  each of these quotes about 900 s after it was true and corrected it towards
  the underlying's live print with :mod:`tbot.compute.freshmark` before the exit
  rules read it. This module places each decision at the instant its quote was
  true, so it measures the exit rules against a correctly-clocked tape and not
  against the degraded view live actually had. Reproducing that view would mean
  pairing a stale mark with a live fill, which is the exact mismatch freshmark
  exists to remove and which produced the fabricated +$37 above.
* **It says nothing about contract selection.** The entry is the account's own,
  so a ladder that wins here has not been shown to make the live system
  profitable; it has been shown to manage the positions the live system opened.
* **Eleven round trips is below the sample floor of thirty.**
  :func:`~tbot.research.intraday_exit_replay.summarise` refuses to publish a win
  rate and :attr:`RecordedExitStudy.ladder_stats` prints the same arithmetic
  under the word INSUFFICIENT, with its Wilson bound and its standard error
  attached. Refusing to conclude is a valid outcome and is the correct one here.
* **Two sessions is not a sample of sessions.** Every covered trip is from
  2026-09-17 or 2026-09-18, and trips inside one session share its regime almost
  completely, so the effective sample is nearer two *sessions* than it is to the
  number of trips.

Upstream and downstream, named before this is called finished
------------------------------------------------------------

*The writer, and the cycle it runs on.* Two of them.
:class:`tbot.storage.option_book.OptionBookRecorder` writes the parquet from
``Application._record_history``, which runs after ``engine.tick`` has returned,
once every ``cycle_seconds`` (60). The ledger's fills are written by the engine
as they fill, and paired into round trips by
:func:`tbot.storage.roundtrips.load_round_trips` -- the repository's one
pairing, called rather than re-written here.

*The reader, and where it is visible.* ``scripts/replay_recorded_book_exits.py``
prints the whole study and returns a non-zero code while it is below its sample
floor. ``test_the_recorded_book_replay_is_actually_called_by_something`` walks
that script's AST, so deleting the call breaks the build rather than leaving a
subsystem nobody reaches.

*Across a restart.* Nothing. This module holds no state, caches nothing and
writes nothing: every run recomputes from the disk as it stands. A restart
changes only that the recorded book is larger than it was.

*Which venue is asking.* Every :class:`TripReplay` carries ``actual_venue``,
every :class:`VenueArm` is one venue and they are never summed, and
:attr:`RecordedExitStudy.ladder_venues` names the tiers the ladder's own entries
were filled at.

It costs nothing and reaches nothing. Every byte is already on this disk,
written by the bot; the ledger is opened **read-only**. No vendor, no network,
no billable endpoint.
"""

from __future__ import annotations

import bisect
import dataclasses
import datetime as dt
import logging
import math
import sqlite3
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq

from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.market_calendar import ET, can_submit_order
from tbot.research.intraday_exit_replay import (
    DATA_END,
    ExitLadder,
    MarginArithmetic,
    MarginReport,
    ReplayConfig,
    ReplayTrade,
    margin_arithmetic,
    round_trip_fees,
    summarise,
)
from tbot.research.metrics import MIN_SAMPLE
from tbot.risk.exits import ExitRules, SpotTrail, donchian_trend_verdict
from tbot.storage.option_book import DIR_NAME, SCHEMA
from tbot.storage.roundtrips import (
    RECORDED,
    SIMULATED_VENUES,
    UNKNOWN,
    RoundTrip,
    load_round_trips,
    tier_of,
)

log = logging.getLogger(__name__)

__all__ = [
    "BOOK_COLUMNS",
    "DECLARED_DELAY_S",
    "DIVERGENCES",
    "IDENTITY",
    "MIXED_SOURCES",
    "REALTIME_RECORDED",
    "RECORDED_DELAYED",
    "AlignmentReport",
    "BookQuote",
    "BookSnapshot",
    "ClockErrors",
    "Observation",
    "PairedDifference",
    "RecordedExitStudy",
    "StoreCensus",
    "TripReplay",
    "VenueArm",
    "alignment_check",
    "book_dates_on_disk",
    "build_study",
    "dominant_session_source",
    "iter_book_snapshots",
    "load_ledger_round_trips",
    "minute_closes_from_spot",
    "observations_for",
    "paired_difference",
    "replay_recorded_exits",
    "replay_round_trip",
    "single_source_snapshots",
    "store_census",
]

PIPELINE_CHECK_NOTICE = (
    "PIPELINE CHECK, NOT A FINDING: this run's fill model is the OPTIMISTIC "
    "one (the whole lot fills at the printed bid, uncapped by displayed "
    "size -- see fill_assumption()) and every decision is priced with "
    "roughly a 900s information advantage over what the live bot actually "
    "saw (see freshness_handicap()). Reaching the sample floor of 30 "
    "removes neither bias. This output proves the pipeline runs correctly "
    "end to end -- the live exit function, the live fee schedule, driven "
    "over the account's own recorded fills -- and it is never a measurement "
    "of the ladder's edge. docs/audit/BEFORE-AFTER-REPLAY.md independent "
    "review #2 is the review that found this label missing; see "
    "test_the_optimistic_replay_was_read_as_a_finding."
)
"""Printed first, every run, by :meth:`RecordedExitStudy.header` -- both the
``--brief`` and the full ``describe()`` paths call ``header()`` before
anything else, so this notice reaches a reader whether or not the run
happens to clear the sample floor. It does not live only on the INSUFFICIENT
branch: a run that clears n=30 is exactly as biased by an uncapped bid fill
and a 900s lookahead as one that does not, and CLAUDE.md section 8 requires
saying so plainly rather than letting a large-enough n read as a finding.
"""

IDENTITY = "bot_ledger"
"""The identity tier every row here carries.

The contract is named by the OCC symbol the account's own fill record and its
own recorded book agree on. Not a vendor's instrument map and not a fixture --
see :data:`tbot.research.intraday_exit_replay.IDENTITY_TIERS`.
"""

RECORDED_DELAYED = "recorded_delayed"
"""Price tier: a real printed quote whose age was assumed, not measured.

Assigned to a single-source window in which at least one observation's age was
a source's own **declared** delay (``BookQuote.age_is_measured`` false or
unknown) rather than a vendor's own stamp -- historically ~900 s behind the
tape on ``cboe_delayed`` and ``nasdaq_chain``. This is the conservative default
for a single-source window: a window is promoted to :data:`REALTIME_RECORDED`
only when *every* observation the ladder read carried a measured age, and
unknown is not zero.

Weaker than ``recorded`` (:data:`REALTIME_RECORDED`, a real-time consolidated
BBO) and stronger than ``modelled`` (a price nobody quoted). Never blended with
either.
"""

REALTIME_RECORDED = "recorded"
"""Price tier: a real-time consolidated BBO, never blended with a delayed one.

Assigned to a single-source window in which every observation the ladder read
carried a vendor-measured age (``BookQuote.age_is_measured`` true) rather than
a source's own declared delay -- for example ``webull_chain``, which stamps
``quoted_at`` on every row it answers.

**The mistake this replaces (F13,**
``docs/audit/DESIGN-webull-only-2026-09-27.md``\\ **).** The first draft
labelled every single-source window ``recorded_delayed``, "~900 s behind the
tape", whatever the source. A genuinely real-time recorded book was therefore
reported under the same label as a feed running on an assumed fifteen-minute
lag -- understating how fresh it actually was, and making a
``recorded_delayed`` tier mean two different things depending on which source
happened to be the only one in the window.
:func:`test_a_realtime_recorded_book_was_labelled_fifteen_minutes_late` guards
the fix: it reinstates the unconditional label and watches the test fail.

The string value ``"recorded"`` matches
:data:`tbot.research.intraday_exit_replay._PRICE_TIERS`, which already ranks
it above ``recorded_delayed`` and admits it to
:data:`tbot.research.intraday_exit_replay.PUBLISHABLE_PRICE` -- both were
written in anticipation of this tier and need no change here.
"""

MIXED_SOURCES = "mixed_sources"
"""Price tier for a window whose observations did not all come from one source.

The recorder alternates between ``nasdaq_chain`` and ``cboe_delayed`` as the
cycle's router picks a winner, so one round trip's window can span both. Each
*snapshot* is one source -- checked, not assumed, by
:func:`iter_book_snapshots` -- but a window spanning two is reported at this
weaker tier rather than averaged. ``_weakest`` in the summariser ranks any label
it does not know below every label it does, and this one is deliberately not in
its ladder.
"""

BOOK_COLUMNS: tuple[str, ...] = (
    "snapshot_key", "occ_symbol", "expiry", "right", "strike",
    "bid", "ask", "bid_size", "ask_size", "mid",
    "theta", "delta", "greeks_source",
    "snapshot_ts", "ingest_ts", "market_date", "source", "spot",
    "underlying_realtime", "data_age_s", "age_is_measured", "assumed_delay_s",
    "quote_age_s", "field_sources", "recorded_at",
    # LEARNING-LOOP T1.4: what the recorder wrote and this replay used to drop.
    "open_interest", "open_interest_known", "iv", "iv_known", "gamma",
    "vega", "vega_known", "quoted_at", "publisher_stamped",
)
"""The columns this replay reads. Parquet reads only these chunks off disk.

``recorded_at`` is here because de-duplication needs it, not because anything
below reads it: compaction writes the merged file **before** it deletes the
parts it came from -- deliberately, so an interruption loses nothing -- and the
cost of that ordering is a window in which both copies exist.
"""

_DEGRADED_CYCLE_MULTIPLE = 3.0
"""How many cycles of silence make a replay window degraded.

Read against the configured ``cycle_seconds`` rather than typed as a number of
seconds, so a bot reconfigured to a different cadence does not silently change
what "degraded" means. Three is two whole missed cycles plus the jitter on the
third: the measured median gap on the quote clock is 60.1 s and the p90 is
103-112 s, so a window this flags is silent well past anything normal cadence
produces.

Periods when the system was degraded are excluded from a *learning* statistic,
and this study publishes that exclusion rather than arguing it away.

**The sentence that used to be here was wrong, and flatteringly so.** It said
"excluding one window of eleven leaves ten and this study refuses to conclude at
either count", so a reader was told the rule changed one observation. The code's
own run against this disk flags **two** windows, not one -- and both of them
favour the ladder. Measured 2026-09-19 on the 11 covered trips: max gaps 191 s
and 184 s against this 180 s threshold, carrying -$4.00 and +$46.00, so +$42.00
of a +$51.00 headline sits inside the windows the rule says to drop. Excluding
them takes the paired total to +$9.00, the mean to +$1.00 a trip and t from
0.45 SE to 0.09 SE.

So no count is written here any more and none is argued from. Every run
computes the flagged set, prints the paired difference **both** ways -- full and
degraded-excluded -- and prints what share of the total the flagged windows
carry. See :meth:`RecordedExitStudy.degradation`. The verdict is unchanged at
either count, and it is *stronger* at the excluded one; that is exactly why the
excluded one has to be on the page.
"""


# ------------------------------------------------------------------ one row
@dataclass(frozen=True, slots=True)
class BookQuote:
    """One contract at one recorded snapshot, with its provenance attached.

    Absent is ``None`` everywhere and never zero. ``nasdaq_chain`` publishes no
    displayed sizes at all -- measured, 150 of the 1,233 snapshots on a traded
    contract-day carry them and the rest do not -- and reading that as a size of
    zero once made every order in this project look unfillable.
    """

    occ_symbol: str
    snapshot_key: str
    taken_at: dt.datetime
    """The snapshot's own stamp, ``snapshot_ts``. Not when the quote was true.

    On ``nasdaq_chain`` this is the cycle's capture instant. On
    ``cboe_delayed`` it is **the vendor's file-header stamp**, and the file
    reaches this machine later: measured read-only on the live store
    2026-09-23, ``ingest_ts - snapshot_ts`` on Cboe had a median of 46.4 s on
    2026-09-21 and 49.2 s on 2026-09-22. So it is not a capture time on every
    source. :attr:`ingest_ts` is."""

    source: str
    expiry: dt.date
    right: str
    strike: float
    bid: float | None
    ask: float | None
    bid_size: float | None
    ask_size: float | None
    recorded_mid: float | None
    theta: float | None = None
    delta: float | None = None
    greeks_source: str | None = None
    spot: float | None = None
    underlying_realtime: bool | None = None
    data_age_s: float | None = None
    """How old the source said this quote was, in seconds. See
    :attr:`effective_at`; ``None`` where the row does not say."""

    age_is_measured: bool | None = None
    assumed_delay_s: float | None = None
    quote_age_s: float | None = None
    """The venue overlay's own stamp as an age, or ``None`` on a file written
    before the column existed. Never 0.0 -- a quote whose age nobody measured is
    not a quote that is zero seconds old. Distinct from :attr:`data_age_s`,
    which is the snapshot's own claim about the whole book."""

    field_sources: str | None = None
    """``field=source;...`` for any value on this row that did not come from
    ``source``. ``None`` or empty on a row no overlay touched."""

    ingest_ts: dt.datetime | None = None
    """When this machine **received** the snapshot. The clock ``data_age_s``
    is measured from, and the clock "what live had in hand" is read on.

    ``None`` only on a row that does not carry it. Measured read-only on the
    live store 2026-09-23: 0 nulls across all 230 files, read from the parquet
    footers."""

    # ---- LEARNING-LOOP T1.4: columns the recorder writes and this class dropped.
    #
    # Each number travels with the flag that qualifies it, exactly as
    # ``intraday_exit_replay._recorded_quote`` pairs them on an ``OptionQuote``.
    # ``None`` is "the row does not say" and is never read as zero. A stored 0.0
    # beside a False flag is the recorder's absent-data placeholder; both are
    # passed on untouched, because the flag is what says it is not a measurement.
    # The ``long_term`` picker refuses a quote whose ``open_interest_known`` is
    # not true, so a replay that drops the pair refuses every recorded row.

    open_interest: float | None = None
    open_interest_known: bool | None = None
    iv: float | None = None
    iv_known: bool | None = None
    """Whether anybody solved ``iv``. ``None`` on a file written before the column."""

    gamma: float | None = None
    vega: float | None = None
    vega_known: bool | None = None
    quoted_at: dt.datetime | None = None
    """When the venue says this contract's overlaid fields were true, or ``None``."""

    publisher_stamped: bool | None = None
    """Whether the quote carries its publisher's own stamp, or ``None`` if not said."""

    @property
    def effective_at(self) -> dt.datetime | None:
        """The instant this quote was **true**, or ``None`` if the row cannot say.

        ``ingest_ts - data_age_s``. This is the single most consequential line
        in the module: placing a row at capture time instead puts every price
        fifteen minutes in the past and manufactures the margin under test --
        see the module docstring for the $37 it invented.

        **From ``ingest_ts``, never from ``snapshot_ts``.** ``data_age_s`` is
        ``(ingest_ts - snapshot_ts) + assumed_delay_s``
        (``ChainSnapshot.data_age_s``), so it is an age *at ingest*. The old
        code subtracted it from ``snapshot_ts`` instead, which on Cboe is the
        vendor's header stamp, not a capture instant: for a fixed
        ``assumed_delay_s`` that collapses to
        ``snapshot_ts - data_age_s == true_at - (ingest_ts - snapshot_ts)``,
        where ``true_at`` is the instant this module's own arithmetic calls
        true (``snapshot_ts - assumed_delay_s``). Every Cboe row therefore
        landed *before* that instant by exactly the ingest lag -- provably,
        by the algebra above, and independent of whether
        ``assumed_delay_s`` itself is the right number. It also made the
        placement depend on which duplicate copy of a key survived: two
        cycles that saw one header stamp carried different ages, and the
        reader kept the newest copy while compaction kept the oldest.
        ``test_a_cboe_row_lands_on_the_same_instant_however_its_duplicate_key_is_kept``
        guards both: that the placement no longer moves with the ingest lag,
        and that either duplicate copy lands on the same instant.

        **What is still open.** ``assumed_delay_s`` (900 s, set on
        ``ChainSnapshot``, outside this module) is itself an assumption this
        file does not verify. A review dated 2026-09-23 scored this formula
        and the old one against 42 live fills with a fixed-lag scan from
        ``snapshot_ts`` and found the error minimised near 960-970 s rather
        than 900 s -- and on that reading the old formula's *extra*
        subtraction happened to land closer to that calibration than this one
        does (about 20 s short of it, against about 65 s short here). That
        does not undo the lookahead this fix removes: both readings still
        place a Cboe row from a fixed offset off ``snapshot_ts``, and only the
        old one additionally moved with the ingest lag on top of that offset,
        which is the defect this property no longer has. But it does mean
        900 s has not been shown to be the right offset, this module makes no
        claim that it is, and that question belongs in ``ChainSnapshot``, not
        here.

        ``None`` rather than a fallback: a quote with no stated age, or no
        ingest stamp to measure it from, cannot be placed on a clock. Placing
        it at capture time would be assuming it was live, which is the
        optimistic direction and the one this record exists to make impossible.
        """
        if self.data_age_s is None or self.ingest_ts is None:
            return None
        return self.ingest_ts - dt.timedelta(seconds=float(self.data_age_s))

    @property
    def two_sided(self) -> bool:
        return (self.bid is not None and self.ask is not None
                and self.ask >= self.bid)

    @property
    def mid(self) -> float | None:
        """The recorded mid, or ``None`` where there is no two-sided market.

        The writer already refuses to invent a mid for a one-sided or crossed
        quote; this refuses a second time rather than trusting the column,
        because a mid that outlives the bid it was struck from is a price nobody
        quoted and the exit rules would manage a position against it.
        """
        if not self.two_sided:
            return None
        return self.recorded_mid

    @property
    def spread(self) -> float | None:
        if not self.two_sided:
            return None
        return self.ask - self.bid                   # type: ignore[operator]

    @property
    def sizes_known(self) -> bool:
        return self.bid_size is not None and self.ask_size is not None

    @property
    def overlaid(self) -> bool:
        return bool(self.field_sources)


@dataclass(frozen=True, slots=True)
class BookSnapshot:
    """One cycle's recording: one source, one capture, the contracts it held."""

    taken_at: dt.datetime
    snapshot_key: str
    source: str
    session_date: dt.date
    quotes: Mapping[str, BookQuote]

    def get(self, occ_symbol: str) -> BookQuote | None:
        return self.quotes.get(occ_symbol)


@dataclass(frozen=True, slots=True)
class Observation:
    """One contract's quote, placed at the instant it was true.

    The unit the ladder walks. ``at`` is :attr:`BookQuote.effective_at` and the
    sequence handed to :func:`replay_round_trip` is sorted on it and strictly
    advancing -- never on ``taken_at``, which is fifteen minutes later.
    """

    at: dt.datetime
    quote: BookQuote

    @property
    def source(self) -> str:
        return self.quote.source


# ------------------------------------------------------------- the streamer
def book_dates_on_disk(root: str | Path) -> list[dt.date]:
    """Eastern dates the recorded book holds a partition for, in order."""
    base = Path(root) / DIR_NAME
    if not base.is_dir():
        return []
    out: list[dt.date] = []
    for child in sorted(base.iterdir()):
        if not child.is_dir() or not child.name.startswith("date="):
            continue
        try:
            out.append(dt.date.fromisoformat(child.name[5:]))
        except ValueError:
            log.warning("option book: ignoring %s, not a date partition",
                        child.name)
    return sorted(out)


def _partition_files(root: Path, day: dt.date) -> list[Path]:
    directory = Path(root) / DIR_NAME / f"date={day.isoformat()}"
    if not directory.is_dir():
        return []
    return sorted([*directory.glob("book-*.parquet"),
                   *directory.glob("part-*.parquet")])


def iter_book_snapshots(root: str | Path, *,
                        symbols: Sequence[str] | None = None,
                        start: dt.date | None = None,
                        end: dt.date | None = None,
                        skipped: list[tuple[dt.date, Path]] | None = None,
                        recorded_by: dt.datetime | None = None,
                        frozen_counts: dict[str, int] | None = None,
                        ) -> Iterator[BookSnapshot]:
    """Stream the recorded book, one snapshot at a time, in **capture** order.

    ``symbols`` is pushed down into parquet, so a run that wants a handful of
    contracts reads their column chunks and not the 1.7 million rows around
    them. ``start`` and ``end`` are **Eastern market dates**, both inclusive,
    because that is how a session is named everywhere else here.

    **What is held in memory, exactly.** One Eastern date of the requested
    contracts, because a snapshot's rows are spread across the day's files and
    the files are named by content digest rather than by time, so nothing can be
    yielded in order until the day has been read. For the round trips this
    module measures that is six contracts over one day: counted 2026-09-19,
    6,834 rows on 09-17 and 7,398 on 09-18.

    **Passing no ``symbols`` is expensive, and this docstring understated it by
    a factor of forty.** It claimed "15,637 to 18,690 rows", which is the size
    of the *largest single file* on a partition and not of a day: recounted
    2026-09-19, a whole Eastern date of the recorded band is **329,253 to
    684,104 rows**, and the count grows with the band. Pass ``symbols``.

    Two integrity checks, both counted rather than assumed:

    * **One source per snapshot.** A ``snapshot_key`` carrying more than one
      ``source`` is refused entirely -- not averaged, not resolved by majority.
      Two providers once disagreed about the same day's volume by a factor of
      three. Measured on this disk: 0 of 1,252 snapshots on 2026-09-18 mix.
    * **De-duplicated on ``(snapshot_key, occ_symbol)``**, keeping the most
      recently recorded copy, which closes the window compaction deliberately
      leaves open between writing a merged file and deleting its parts.

    Yields in capture order. **A caller that needs the quotes in the order the
    market made them must use :func:`observations_for`**, which re-places each
    row at :attr:`BookQuote.effective_at`; capture order is fifteen minutes
    later and is not a market clock.

    ``skipped``, when given, receives ``(partition date, path)`` for every
    file that could not be read. A skipped file used to be a log line and
    nothing else, so a study run on part of the book printed exactly what one
    run on all of it prints. :func:`build_study` passes one and reports it.

    ``recorded_by`` (LEARNING-LOOP T3.1, the frozen input) drops every row the
    recorder wrote AFTER that instant, by the row's own ``recorded_at``. A re-run
    on the same cutoff then reads the same rows however many rows were appended
    later. A row with no ``recorded_at`` cannot be shown to be early enough; it
    is kept (the older files carry none) and counted, never silently trusted.
    ``frozen_counts``, when given, receives ``rows_after_cutoff`` and
    ``rows_without_recorded_at``. With ``recorded_by`` left ``None`` nothing
    changes.
    """
    root = Path(root)
    if recorded_by is not None and recorded_by.tzinfo is None:
        raise ValueError("recorded_by must be timezone-aware")
    wanted = list(symbols) if symbols else None
    filters = [("occ_symbol", "in", wanted)] if wanted else None
    for day in book_dates_on_disk(root):
        if start is not None and day < start:
            continue
        if end is not None and day > end:
            continue
        # (snapshot_key, occ) -> (recorded_at, row); the natural key, kept at
        # its newest copy.
        rows: dict[tuple[str, str], tuple[dt.datetime | None, dict]] = {}
        for path in _partition_files(root, day):
            try:
                table = pq.read_table(path, schema=SCHEMA,
                                      columns=list(BOOK_COLUMNS),
                                      filters=filters)
            except Exception as exc:
                # A file this reader cannot parse is reported and skipped. The
                # alternative -- raising -- turns one bad file into "there is no
                # research data", which is the worse of the two failures.
                log.warning("option book replay: skipping unreadable %s (%s: %s)",
                            path, type(exc).__name__, exc)
                if skipped is not None:
                    skipped.append((day, path))
                continue
            data = table.to_pydict()
            for i in range(table.num_rows):
                row = {name: data[name][i] for name in BOOK_COLUMNS}
                key = (row["snapshot_key"], row["occ_symbol"])
                previous = rows.get(key)
                at = row["recorded_at"]
                if recorded_by is not None:
                    if at is None:
                        if frozen_counts is not None:
                            frozen_counts["rows_without_recorded_at"] = (
                                frozen_counts.get("rows_without_recorded_at", 0) + 1)
                    elif at > recorded_by:
                        if frozen_counts is not None:
                            frozen_counts["rows_after_cutoff"] = (
                                frozen_counts.get("rows_after_cutoff", 0) + 1)
                        continue
                if previous is None or _newer(at, previous[0]):
                    rows[key] = (at, row)
        yield from _snapshots_from(rows.values(), day)


def _newer(a: dt.datetime | None, b: dt.datetime | None) -> bool:
    """Is ``a`` the later stamp? An absent stamp never displaces a present one."""
    if a is None:
        return False
    if b is None:
        return True
    return a > b


def _snapshots_from(rows: Iterable[tuple[dt.datetime | None, dict]],
                    day: dt.date) -> Iterator[BookSnapshot]:
    grouped: dict[str, list[dict]] = {}
    for _recorded_at, row in rows:
        grouped.setdefault(row["snapshot_key"], []).append(row)
    ordered: list[tuple[dt.datetime, str]] = []
    for key, batch in grouped.items():
        sources = {r["source"] for r in batch}
        if len(sources) > 1:
            # Never mix sources inside one snapshot. Refused whole rather than
            # resolved: the rule exists because two providers disagreed about
            # the same day's volume by a factor of three, and picking one of
            # them here would be this module deciding which was right.
            log.warning("option book replay: snapshot %s mixes sources %s; "
                        "refused", key, sorted(sources))
            continue
        ordered.append((batch[0]["snapshot_ts"], key))
    for taken_at, key in sorted(ordered):
        batch = grouped[key]
        quotes = {r["occ_symbol"]: _quote(r) for r in batch}
        yield BookSnapshot(taken_at=_utc(taken_at), snapshot_key=key,
                           source=batch[0]["source"],
                           session_date=batch[0]["market_date"] or day,
                           quotes=quotes)


def _utc(ts: dt.datetime) -> dt.datetime:
    """Every timestamp is timezone-aware. A naive one is an error, not UTC."""
    if ts.tzinfo is None:
        raise ValueError(f"recorded timestamp {ts!r} is naive; the option book "
                         f"writes tz-aware stamps and a naive one is corrupt")
    return ts.astimezone(dt.UTC)


def _quote(row: Mapping[str, object]) -> BookQuote:
    return BookQuote(
        occ_symbol=str(row["occ_symbol"]),
        snapshot_key=str(row["snapshot_key"]),
        taken_at=_utc(row["snapshot_ts"]),          # type: ignore[arg-type]
        source=str(row["source"]),
        expiry=row["expiry"],                       # type: ignore[arg-type]
        right=str(row["right"]),
        strike=float(row["strike"]),                # type: ignore[arg-type]
        bid=row["bid"],                             # type: ignore[arg-type]
        ask=row["ask"],                             # type: ignore[arg-type]
        bid_size=row["bid_size"],                   # type: ignore[arg-type]
        ask_size=row["ask_size"],                   # type: ignore[arg-type]
        recorded_mid=row["mid"],                    # type: ignore[arg-type]
        theta=row["theta"],                         # type: ignore[arg-type]
        delta=row["delta"],                         # type: ignore[arg-type]
        greeks_source=row["greeks_source"],         # type: ignore[arg-type]
        spot=row["spot"],                           # type: ignore[arg-type]
        underlying_realtime=row["underlying_realtime"],   # type: ignore[arg-type]
        data_age_s=row["data_age_s"],               # type: ignore[arg-type]
        age_is_measured=row["age_is_measured"],     # type: ignore[arg-type]
        assumed_delay_s=row["assumed_delay_s"],     # type: ignore[arg-type]
        quote_age_s=row["quote_age_s"],             # type: ignore[arg-type]
        field_sources=row["field_sources"],         # type: ignore[arg-type]
        ingest_ts=(None if row.get("ingest_ts") is None
                   else _utc(row["ingest_ts"])),     # type: ignore[arg-type]
        open_interest=row.get("open_interest"),       # type: ignore[arg-type]
        open_interest_known=row.get("open_interest_known"),   # type: ignore[arg-type]
        iv=row.get("iv"),                             # type: ignore[arg-type]
        iv_known=row.get("iv_known"),                 # type: ignore[arg-type]
        gamma=row.get("gamma"),                       # type: ignore[arg-type]
        vega=row.get("vega"),                         # type: ignore[arg-type]
        vega_known=row.get("vega_known"),             # type: ignore[arg-type]
        quoted_at=(None if row.get("quoted_at") is None
                   else _utc(row["quoted_at"])),      # type: ignore[arg-type]
        publisher_stamped=row.get("publisher_stamped"),   # type: ignore[arg-type]
    )


@dataclass(frozen=True, slots=True)
class _Placed:
    """What :func:`observations_for` produced, and what it had to refuse."""

    observations: tuple[Observation, ...]
    undateable: int
    """Rows with no ``data_age_s``, which cannot be placed on a clock at all."""

    out_of_order: int
    """Rows whose quote time did not advance on the one before. Dropped rather
    than re-ordered into a fill that could see a price it had already used."""


def observations_for(snapshots: Iterable[BookSnapshot], occ_symbol: str,
                     ) -> _Placed:
    """One contract's quotes, placed at the instants they were **true**.

    Sorted on :attr:`BookQuote.effective_at` and strictly advancing. A row that
    cannot say when it was true is refused, not placed at capture time: assuming
    a quote was live is the optimistic direction, and it is the direction that
    fabricated a $37 edge in this module's first draft.

    Counted 2026-09-19 over the seven traded contract-days: 384-388
    observations inside regular hours, median gap 60.1 s, p90 102.6-111.8 s,
    max 184.1-191.2 s, and **zero** refused for either reason. Those maxima sit
    above the 180 s degraded threshold, which is where this study's two DEGRADED
    windows come from.
    """
    placed: list[Observation] = []
    undateable = 0
    for snap in snapshots:
        quote = snap.get(occ_symbol)
        if quote is None:
            continue
        at = quote.effective_at
        if at is None:
            undateable += 1
            continue
        placed.append(Observation(at=at, quote=quote))
    placed.sort(key=lambda o: o.at)
    kept: list[Observation] = []
    out_of_order = 0
    for obs in placed:
        if kept and obs.at <= kept[-1].at:
            out_of_order += 1
            continue
        kept.append(obs)
    return _Placed(observations=tuple(kept), undateable=undateable,
                   out_of_order=out_of_order)


def dominant_session_source(snapshots: Iterable[BookSnapshot]) -> str | None:
    """Which source won most of these snapshots' cycles, or ``None`` if empty.

    DESIGN-exits-v2.md section 5: "Use whichever source won most of the
    session's cycles in chain_summary; the rows of the other source are
    dropped, never merged (CLAUDE.md section 2)." :func:`iter_book_snapshots`
    already refuses to mix sources *inside* one snapshot; this is that rule's
    session-level twin. A session's own *cycles* still alternate providers
    (the router picks a winner each cycle, see :data:`MIXED_SOURCES`), so an
    arms replay that reads every snapshot in a session regardless of source is
    blending two feeds across one session -- the mistake
    ``test_the_replay_blended_two_chain_sources_in_one_session`` pins.

    Ties are broken by source name, so the choice is a deterministic function
    of the day's rows rather than of the order this generator happened to
    yield them in.
    """
    counts: dict[str, int] = {}
    for snap in snapshots:
        counts[snap.source] = counts.get(snap.source, 0) + 1
    if not counts:
        return None
    top = max(counts.values())
    return min(s for s, c in counts.items() if c == top)


def single_source_snapshots(
        snapshots: Iterable[BookSnapshot],
        ) -> tuple[str | None, list[BookSnapshot]]:
    """One session's snapshots, filtered to the single source that won it.

    Returns ``(None, [])`` when ``snapshots`` is empty -- a session with no
    recording is a gap, not a source to pick (design section 5: "09-23 has no
    partition; record it as a gap"). Never drops silently: the caller reports
    the winning source and the count of rows the other source(s) contributed
    (``len(all) - len(kept)``), because a session where the loser was 40% of
    the cycles is a different kind of evidence than one where it was 1%.
    """
    all_snaps = list(snapshots)
    source = dominant_session_source(all_snaps)
    if source is None:
        return None, []
    return source, [s for s in all_snaps if s.source == source]


def minute_closes_from_spot(
        readings: Sequence[tuple[dt.datetime, float | None]], *,
        max_gap_s: float = 90.0,
        ) -> list[tuple[dt.datetime, float]]:
    """1-minute closes built from a recorded underlying spot tape.

    DESIGN-exits-v2.md section 5: "A minute with no reading within 90s is a
    missing bar, never filled forward." ``readings`` is any timestamped spot
    series -- this replay's own recorded book carries ``BookQuote.spot`` on
    every row -- in whatever order it arrived; entries with a ``None`` price
    are dropped (unknown is not zero, CLAUDE.md section 2: a missing spot is
    not a spot of zero).

    Returns one ``(minute_start, close)`` pair for each minute that has a
    reading within ``max_gap_s`` seconds of that minute's own close
    (``minute_start + 60s``), taking the reading nearest the close. A minute
    with nothing that close is **absent from the result** -- there is no
    entry for it at all, carried-forward or otherwise. A caller feeding this
    into :func:`tbot.risk.exits.donchian_trend_verdict` therefore sees a
    shorter bar series across a gap, never a flat run of repeated closes,
    which is what "filled forward" would look like and exactly what a flat
    trend reading as "no signal" instead of "no data" would hide. See
    ``test_the_replay_filled_a_missing_minute_forward``.

    The returned stamp is ``minute_start`` -- the bar's **open**, the same
    convention :class:`tbot.data.bars.BarSeries` uses everywhere else in this
    codebase -- even though the price itself is drawn from a reading near the
    minute's *close* (``minute_start + 60s``). A caller must therefore treat
    a pair as unusable until its own close has actually happened, i.e. gate
    on ``ts + 60s <= at``, never ``ts <= at`` -- see :func:`_closed_before`,
    which both of this module's consumers use, and
    ``test_a_forming_minute_bar_was_visible_before_its_own_close``.
    """
    by_minute: dict[dt.datetime, list[tuple[dt.datetime, float]]] = {}
    for ts, price in readings:
        if price is None or not math.isfinite(price):
            continue
        minute = ts.replace(second=0, microsecond=0)
        by_minute.setdefault(minute, []).append((ts, price))
    out: list[tuple[dt.datetime, float]] = []
    for minute in sorted(by_minute):
        boundary = minute + dt.timedelta(seconds=60)
        nearest_ts, nearest_px = min(
            by_minute[minute], key=lambda r: abs((r[0] - boundary)
                                                  .total_seconds()))
        if abs((nearest_ts - boundary).total_seconds()) > max_gap_s:
            continue
        out.append((minute, nearest_px))
    return out


def _closed_before(pairs: Sequence[tuple[dt.datetime, float]],
                    at: dt.datetime, *, interval_s: float = 60.0,
                    ) -> list[tuple[dt.datetime, float]]:
    """The ``(bar_ts, value)`` pairs whose bar has actually closed by ``at``.

    ``bar_ts`` is the bar's **open**, the same convention
    :class:`tbot.data.bars.BarSeries` uses throughout this codebase
    (``BarSeries.closed_only``, ``bars.py:225-248``): a bar stamped ``T``
    covers ``[T, T + interval_s)`` and its close is knowable only once ``at``
    has reached ``T + interval_s`` -- never at ``T`` itself.
    :func:`minute_closes_from_spot` stamps each pair with the minute it
    covers (its open), so gating on ``ts <= at`` -- what both of this
    module's consumers did -- treats a bar as closed for the entire
    ``[T, T + interval_s)`` window it is still forming in, up to
    ``interval_s`` seconds of look-ahead. See
    ``test_a_forming_minute_bar_was_visible_before_its_own_close`` (and, for
    the sigma consumer, ``test_a_forming_minute_bar_inflated_the_sigma_sample_count``).
    """
    boundary = dt.timedelta(seconds=interval_s)
    return [(ts, px) for ts, px in pairs if ts + boundary <= at]


def _rolling_sigma_1m(closes: Sequence[tuple[dt.datetime, float]],
                      at: dt.datetime, *, window: int = 30,
                      ) -> tuple[float | None, int]:
    """The sample stdev of 1-minute log returns, using only bars **closed**
    at or before ``at`` -- point-in-time, never the whole session, and never
    a bar still forming (CLAUDE.md section 5: "a backtest may only read what
    had already resolved" and "signals fire on a bar's close").

    Mirrors :func:`tbot.risk.exits.realised_vol`'s de-annualised, per-minute
    convention (design section 2.2: ``sigma_1m``), computed here rather than
    called there because that function reads a live ``BarSeries``, not a
    replay's own precomputed close list -- the caller passes ``window`` as
    :attr:`ExitRules.trail_min_sample` so a run under the sample floor
    reports the same floor :func:`tbot.risk.exits.trail_distance` itself
    enforces, on the same clock.

    Returns ``(None, n)`` when fewer than two returns are available to take a
    stdev of at all -- unknown is not zero, and a single return has no spread
    to measure.
    """
    usable = [px for ts, px in _closed_before(closes, at)]
    tail = usable[-(window + 1):] if window > 0 else usable
    returns = [math.log(tail[i] / tail[i - 1]) for i in range(1, len(tail))
              if tail[i - 1] > 0 and tail[i] > 0]
    n = len(returns)
    if n < 2:
        return None, n
    mean = sum(returns) / n
    variance = sum((x - mean) ** 2 for x in returns) / (n - 1)
    return math.sqrt(variance), n


# --------------------------------------------------------------- the ledger
def load_ledger_round_trips(sqlite_path: str | Path | None = None,
                            ) -> tuple[list[RoundTrip], list[dict]]:
    """The account's own round trips, read **read-only**, and their orphans.

    :func:`tbot.storage.roundtrips.load_round_trips` is the repository's one
    pairing of fills into round trips and it is what is called here. A second
    pairing written for a research module is precisely the mistake the OPRA
    replay's docstring records at length: an ad-hoc one collapsed a contiguous
    run of same-side fills into one averaged lot, turned three wins into one, and
    reported eleven trips whose total P&L agreed to the cent.

    ``mode=ro`` because a study must not be able to write the ledger it measures.
    """
    path = Path(sqlite_path or load_config()["sqlite_path"])
    # Percent-encoded by as_uri(). "file:{path}?mode=ro" unencoded let a '#'
    # in the path end the URI there: '?mode=ro' was lost and SQLite created a
    # different, empty file read-write where the path had been cut, and the
    # study reported 0 trips as if it were the ordinary refusal. A missing file
    # still raises here, exactly as it did before: mode=ro never creates one.
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    try:
        return load_round_trips(conn)
    finally:
        conn.close()


# ------------------------------------------------------------- one round trip
@dataclass(frozen=True, slots=True)
class TripReplay:
    """One ledger round trip, and what the exit ladder would have done instead.

    Every inferential field is ``None`` when the recording could not answer,
    never a zero and never a carried-forward price.
    """

    # ---- the round trip, from the ledger ----
    occ_symbol: str
    quantity: int
    opened_at: dt.datetime
    session_date: dt.date
    entry_price: float
    """The account's real fill. The entry on **both** arms of the comparison."""

    actual_closed_at: dt.datetime
    actual_exit_price: float
    actual_reason: str
    actual_detail: str
    actual_fees: float
    actual_net: float
    """The ledger's own arithmetic at the ledger's own fees. The baseline."""

    actual_venue: str | None

    # ---- coverage ----
    covered: bool
    uncovered_reason: str = ""

    # ---- which tier the bot's arm is, per half ----
    tier: str = UNKNOWN
    """:func:`tbot.storage.roundtrips.tier_of` of the round trip: ``recorded``,
    ``simulated``, ``mixed`` (the halves ran at two venues) or ``unknown``.

    The paired difference subtracts the bot's exit from the ladder's, so a
    simulator exit and a venue exit in one sum is the tier blend
    :meth:`RecordedExitStudy.by_venue` refuses. The headline is one tier and
    the others are printed apart. The same function ``pnl_summary`` uses, so
    the rule lives in one place."""

    entry_venue: str | None = None
    exit_venue: str | None = None
    """The two halves' venues, kept apart because the clock check scores each
    fill on its own and a simulator fill was priced off this very book."""

    lost_files: int = 0
    """Book files in this trip's session partition that could not be read.

    Non-zero makes the window DEGRADED: a study run on part of the book
    otherwise prints exactly what one run on all of it prints."""

    # ---- what the ladder did ----
    ladder_exit_at: dt.datetime | None = None
    ladder_exit_bid: float | None = None
    ladder_exit_mid: float | None = None
    """The recorded mid at the fill observation. Reported, never filled at.

    It exists so ``ReplayTrade.friction`` can count the half-spread the exit
    actually crossed; the money always comes from :attr:`ladder_exit_bid`.
    """

    ladder_reason: str | None = None
    ladder_detail: str | None = None
    ladder_fees: float | None = None
    ladder_net: float | None = None
    ladder_decided_at: dt.datetime | None = None
    """The observation the decision was taken on. Always strictly before the
    fill, which is what :class:`ExitLadder` is there to guarantee."""

    ladder_is_data_end: bool = False
    """The book ran out while the position was open. Not a decision the ladder
    made, so it is excluded from every statistic and reported separately."""

    actual_net_at_measured_fees: float | None = None
    """The bot's own gross, re-charged at the measured $0.0575 schedule.

    The ladder arm is charged the measured $0.0575/contract schedule and the
    ledger booked less, so a straight difference of the two nets would be partly
    a difference of fee schedules. This is the fee-neutral baseline;
    :attr:`actual_net` stays as the ledger recorded it.

    **Audited 2026-09-19, because "the ledger booked $0.08 at the old $0.0375
    rate" was a recollection.** All thirteen round trips do round to $0.08 --
    the range is $0.0792 to $0.0833, median $0.0802 -- but the $0.0375 is the
    **buy leg only**. Every buy in the ledger is a flat $0.0375; every sell is
    $0.0417 to $0.0458, because the sell carries a price-scaled regulatory
    component the buy does not. Rounding to the cent hid a leg that is not flat.
    """

    # ---- provenance of everything the ladder read ----
    observations_read: int = 0
    observations_undateable: int = 0
    observations_out_of_order: int = 0
    sources: tuple[str, ...] = ()
    greeks_sources: tuple[str, ...] = ()
    price_provenance: str = RECORDED_DELAYED
    sizes_known_observations: int = 0
    age_measured_observations: int = 0
    assumed_delay_s: tuple[float, ...] = ()
    overlaid_observations: int = 0
    realtime_underlying_observations: int = 0
    theta_observations: int = 0
    max_gap_s: float | None = None
    median_gap_s: float | None = None
    degraded: bool = False
    staleness_bid_moves: tuple[float, ...] = ()
    """How much fresher this replay's tape is than the one live read, in dollars.

    One entry per observation the ladder was handed: ``|bid(now) - bid(what
    live had in hand at this instant)|``, where "what live had in hand" is the
    latest row whose **ingest** stamp is at or before this observation's quote
    time. Both stamps come off the row, so nothing here assumes a flat 900 s.

    This is the size of the single largest structural asymmetry in the design,
    and it used to be disclosed in words and never measured. It is an upper
    bound on the per-decision advantage rather than the realised one: the
    ladder profits from the difference only when an exit rule reads it.
    """

    fill_bid_size: float | None = None
    """Displayed bid size at the observation the ladder filled on, or ``None``.

    ``None`` on the 1,083-of-1,233 snapshots that carry no size at all. Kept so
    the optimistic assumption this replay makes -- the whole lot fills at the
    printed bid -- is reported per trip rather than left silent.
    """

    # ---- diagnostics the ladder was never shown ----
    book_ask_at_entry: float | None = None
    book_mid_at_entry: float | None = None
    book_bid_at_actual_exit: float | None = None
    book_at_actual_exit_at: dt.datetime | None = None

    @property
    def ladder_closed(self) -> bool:
        return self.ladder_exit_bid is not None and not self.ladder_is_data_end

    @property
    def fill_size_covers_quantity(self) -> bool | None:
        """Did the displayed bid cover the lot? ``None`` where nobody said.

        Unknown is not yes. A ``None`` here is the 1,083-of-1,233 case and it
        is what makes the fill assumption optimistic rather than checked.
        """
        if self.fill_bid_size is None:
            return None
        return self.fill_bid_size >= float(self.quantity)

    @property
    def entry_vs_book_ask(self) -> float | None:
        """Real fill minus the book's aligned ask. Positive is the conservative
        direction: the account paid more than the printed offer."""
        if self.book_ask_at_entry is None:
            return None
        return self.entry_price - self.book_ask_at_entry

    @property
    def exit_vs_book_bid(self) -> float | None:
        """Real exit fill minus the book's aligned bid at that instant."""
        if self.book_bid_at_actual_exit is None:
            return None
        return self.actual_exit_price - self.book_bid_at_actual_exit

    @property
    def delta_vs_actual(self) -> float | None:
        """Ladder minus bot, both at the measured fee schedule."""
        if self.ladder_net is None or self.actual_net_at_measured_fees is None:
            return None
        return self.ladder_net - self.actual_net_at_measured_fees

    def to_replay_trade(self) -> ReplayTrade | None:
        """The shape the shared summariser consumes, or ``None`` when uncovered.

        ``instrument_id=None``: this record is keyed by OCC symbol and has no
        vendor instrument id, and a zero there would read like one that was
        looked up. ``entry_ask`` and ``entry_mid`` are both the account's real
        fill -- see the module docstring on what that does to ``friction``.
        """
        if not self.covered or self.ladder_exit_bid is None:
            return None
        assert self.ladder_exit_at is not None
        return ReplayTrade(
            occ_symbol=self.occ_symbol, instrument_id=None,
            contracts=self.quantity, opened_at=self.opened_at,
            closed_at=self.ladder_exit_at,
            entry_ask=self.entry_price, entry_mid=self.entry_price,
            exit_bid=self.ladder_exit_bid,
            exit_mid=(self.ladder_exit_mid
                      if self.ladder_exit_mid is not None
                      else self.ladder_exit_bid),
            exit_reason=(DATA_END if self.ladder_is_data_end
                         else str(self.ladder_reason)),
            exit_detail=str(self.ladder_detail or ""),
            fees=float(self.ladder_fees or 0.0),
            identity_provenance=IDENTITY,
            price_provenance=self.price_provenance)

    def _when(self, ts: dt.datetime) -> str:
        """A time, with its date whenever it is not the entry's session.

        The time alone made a next-morning sale read as a sale before the
        purchase: "bought at 2026-09-21 09:49:10 ET / bot: sold at 09:32:41".
        """
        fmt = ("%H:%M:%S" if market_date(ts) == self.session_date
               else "%Y-%m-%d %H:%M:%S")
        return ts.astimezone(ET).strftime(fmt)

    def describe(self) -> str:
        head = (f"{self.occ_symbol} x{self.quantity} bought {self.entry_price:.2f} "
                f"at {self.opened_at.astimezone(ET):%Y-%m-%d %H:%M:%S} ET")
        bot = (f"  bot:    sold {self.actual_exit_price:.2f} at "
               f"{self._when(self.actual_closed_at)} "
               f"({self.actual_reason}) net {self.actual_net:+.2f} "
               f"[fee-neutral {_money(self.actual_net_at_measured_fees)}]")
        if not self.covered:
            return f"{head}\n{bot}\n  ladder: UNCOVERED -- {self.uncovered_reason}"
        if self.ladder_exit_bid is None:
            return (f"{head}\n{bot}\n  ladder: never closed over "
                    f"{self.observations_read} placed observations")
        tag = " (data_end, EXCLUDED)" if self.ladder_is_data_end else ""
        # The size at the fill, said here rather than only in the aggregate:
        # "sizes known on N" reports the input, not the assumption taken from
        # it, and the assumption is that the whole lot filled regardless.
        size = ("displayed bid size unknown, whole lot ASSUMED filled"
                if self.fill_bid_size is None
                else f"displayed bid size {self.fill_bid_size:g} against "
                     f"{self.quantity}")
        ladder = (f"  ladder: sold {self.ladder_exit_bid:.2f} at the BID at "
                  f"{self._when(self.ladder_exit_at)}"      # type: ignore[arg-type]
                  f" ({self.ladder_reason}){tag} net {_money(self.ladder_net)}"
                  f"  delta {_money(self.delta_vs_actual)}"
                  f"  [{size}]")
        check = (f"  clock check: the account's fill sits "
                 f"{_money(self.entry_vs_book_ask)} against the book's aligned "
                 f"ask at entry and {_money(self.exit_vs_book_bid)} against its "
                 f"aligned bid at the real exit")
        prov = (f"  read {self.observations_read} observations, sources "
                f"{'+'.join(self.sources) or 'none'}, greeks "
                f"{'+'.join(self.greeks_sources) or 'none'}, tier "
                f"{self.price_provenance}, sizes known on "
                f"{self.sizes_known_observations}, age measured on "
                f"{self.age_measured_observations}, gap median "
                f"{_secs(self.median_gap_s)} max {_secs(self.max_gap_s)}"
                + ("  DEGRADED" if self.degraded else ""))
        return f"{head}\n{bot}\n{ladder}\n{check}\n{prov}"


def _pct(values: Sequence[float], p: float) -> float | None:
    """The ``p``-quantile by nearest rank. ``None`` on an empty sample.

    Nearest rank rather than an interpolation: an interpolated quantile of
    twenty observations is a number no observation took, and every figure this
    module publishes is one the tape actually printed.
    """
    if not values:
        return None
    ordered = sorted(values)
    index = min(int(p * (len(ordered) - 1) + 0.5), len(ordered) - 1)
    return ordered[index]


def _money(value: float | None) -> str:
    return "unknown" if value is None else f"{value:+.2f}"


def _secs(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.0f}s"


def replay_round_trip(trip: RoundTrip,
                      snapshots: Iterable[BookSnapshot],
                      *,
                      rules: ExitRules | None = None,
                      degraded_gap_s: float = 180.0,
                      underlying_closes: Sequence[tuple[dt.datetime, float]]
                      | None = None,
                      ) -> TripReplay:
    """Walk the live exit ladder forward from one real entry, over real quotes.

    ``snapshots`` is the recorded book for ``trip``'s Eastern session;
    :func:`observations_for` re-places this contract's rows at the instants they
    were true and this walks that sequence once, forwards.

    The ladder is handed observations strictly after the entry fill and only
    inside the regular session, because a fill outside the session is not a fill.

    **What the ladder is never handed:** the trip's exit. The two diagnostics
    about it are accumulated here, in this same pass, and passed to nothing.

    ``underlying_closes`` -- G-R's arms replay (``scripts/replay_exits_v2.py``)
    -- is the session's own 1-minute underlying closes, from
    :func:`minute_closes_from_spot` (never filled forward). When given, it
    feeds both the trail's volatility term (a rolling stdev of the last
    :attr:`ExitRules.trail_min_sample` log returns, recomputed as of each
    observation's own clock -- never the whole session's, which would leak
    the future into an early decision) and, while ``rules.trend_mode`` is not
    ``"off"``, :func:`tbot.risk.exits.donchian_trend_verdict`. ``None`` (the
    default) leaves both unset, exactly reproducing this function's
    pre-existing behaviour -- Requirement Zero.
    """
    r = rules or ExitRules()
    placed = observations_for(snapshots, trip.occ_symbol)
    session = market_date(trip.opened_at)
    ladder: ExitLadder | None = None
    trail = SpotTrail()
    seed_from = trip.opened_at - dt.timedelta(minutes=SpotTrail.WINDOW_MIN * 2)

    # What live had in hand, indexed by INGEST stamp: live standing at wall
    # clock T could read only quotes this machine had already received, so the
    # freshest thing it held was the latest row with ingest_ts <= T. Not
    # taken_at: on Cboe that is the vendor's header stamp and the file lands
    # a median 46-49 s later, so indexing on it credited live with rows it did
    # not have yet and understated the handicap. Built once, from the rows'
    # own stamps, so nothing here assumes a flat 900 s.
    # key= on the stamp alone: a one-sided quote's bid is None, and two rows
    # sharing a stamp would otherwise make the tuple comparison fall through
    # to comparing None with a float and raise.
    live_view = sorted(((o.quote.ingest_ts, o.quote.bid)
                        for o in placed.observations
                        if o.quote.ingest_ts is not None),
                       key=lambda pair: pair[0])
    live_times = [t for t, _bid in live_view]
    staleness: list[float] = []

    read = 0
    sources: list[str] = []
    greeks: list[str] = []
    sized = aged = overlaid = realtime = with_theta = 0
    delays: list[float] = []
    observed_at: list[dt.datetime] = []
    exit_at: dt.datetime | None = None
    exit_bid: float | None = None
    exit_mid: float | None = None
    fill_bid_size: float | None = None
    reason: str | None = None
    detail: str | None = None
    decided_at: dt.datetime | None = None
    pending_since: dt.datetime | None = None
    last_two_sided: tuple[dt.datetime, float, float] | None = None
    entry_view: BookQuote | None = None
    exit_view: tuple[dt.datetime, float] | None = None

    for obs in placed.observations:
        quote, at = obs.quote, obs.at
        # The trail is fed from the snapshot's own recorded spot, at the instant
        # that spot was true. `underlying_realtime` is null or false on every row
        # on this disk, so the recording never claims the spot is fresher than
        # the book it travels with, and putting the two on one clock is what the
        # record itself says.
        if at >= seed_from:
            trail.note(quote.spot, at)

        if at <= trip.opened_at:
            # Diagnostic only, never handed to the ladder: a reading of the book
            # at the instant the bot bought, which the ladder has no business
            # seeing and no use for -- the entry is the account's own fill.
            entry_view = quote
        if at <= trip.closed_at and quote.bid is not None:
            exit_view = (at, quote.bid)

        if at <= trip.opened_at or exit_bid is not None:
            # Before the entry, or the ladder is finished; keep walking only so
            # the two diagnostics above can finish their own pass.
            continue
        if market_date(at) != session:
            # The ladder manages the session the position was opened in and no
            # other. The day after is read for the diagnostics only, because the
            # bot's own exit can land there. Handing it to the ladder sold a
            # Thursday position at Friday's bid when Thursday's recording
            # stopped early, and counted it as a decided exit. Live flattens at
            # the close (SESSION_END), so a position still open when the
            # session's recording ends is DATA_END, whatever the weekday.
            continue
        allowed, _why = can_submit_order(at)
        if not allowed:
            continue                     # outside the session there is no fill
        if ladder is None:
            ladder = ExitLadder(entry_price=trip.entry_price,
                                opened_at=trip.opened_at, expiry=quote.expiry,
                                occ_symbol=trip.occ_symbol, rules=r)
        read += 1
        observed_at.append(at)
        sources.append(quote.source)
        if quote.greeks_source:
            greeks.append(quote.greeks_source)
        sized += 1 if quote.sizes_known else 0
        aged += 1 if quote.age_is_measured else 0
        overlaid += 1 if quote.overlaid else 0
        realtime += 1 if quote.underlying_realtime else 0
        with_theta += 1 if quote.theta is not None else 0
        if quote.assumed_delay_s is not None:
            delays.append(float(quote.assumed_delay_s))
        if quote.mid is not None and quote.bid is not None:
            last_two_sided = (at, quote.bid, quote.mid)
        if quote.bid is not None:
            # The handicap live carried and this replay does not, in dollars.
            i = bisect.bisect_right(live_times, at) - 1
            if i >= 0 and live_view[i][1] is not None:
                staleness.append(abs(quote.bid - live_view[i][1]))

        trend_verdict = None
        if underlying_closes is not None and r.trend_mode != "off":
            # _closed_before, not `ts <= at`: a bar stamped `ts` covers
            # [ts, ts+60s) and donchian_trend_verdict's own contract requires
            # "closed bars only" (exits.py:1259) -- `ts <= at` fed it the
            # newest bar for the full 60s it was still forming, up to a
            # minute of look-ahead. See
            # test_a_forming_minute_bar_was_visible_before_its_own_close.
            trend_verdict = donchian_trend_verdict(
                occ_symbol=trip.occ_symbol,
                closes=_closed_before(underlying_closes, at),
                opened_at=trip.opened_at, n=r.trend_donchian_n, rules=r)
        sigma_1m = sigma_n = None
        if underlying_closes is not None and r.trailing_enabled:
            sigma_1m, sigma_n = _rolling_sigma_1m(
                underlying_closes, at, window=r.trail_min_sample)
        step = ladder.observe(
            at, quote, trend=trail.trend(at), theta=quote.theta,
            abs_delta=None if quote.delta is None else abs(quote.delta),
            spot=quote.spot, sigma_1m=sigma_1m,
            sigma_1m_sample_count=sigma_n or 0, spread=quote.spread,
            one_sided=not quote.two_sided,
            quote_age_s=quote.quote_age_s, trend_verdict=trend_verdict)
        if step.filled:
            exit_at, exit_bid, exit_mid = at, quote.bid, quote.mid
            fill_bid_size = quote.bid_size
            reason, detail = step.reason, step.detail
            decided_at, pending_since = pending_since, None
        elif step.decided:
            pending_since = at
            reason, detail = step.reason, step.detail
        elif step.managed:
            pending_since = None

    if read == 0:
        return _uncovered(trip, reason=(
            "the recorded book places no quote of this contract inside the "
            "regular session after the fill"), placed=placed)

    forced = False
    if exit_bid is None and last_two_sided is not None:
        # The book ran out while the position was open. The live bot flattens,
        # so nothing may be carried -- but "the recording stopped" is not a
        # decision the exit ladder made, and it is excluded from every statistic
        # rather than counted as a win or a loss.
        exit_at, exit_bid, exit_mid = last_two_sided
        reason, forced = DATA_END, True
        detail = ("forced at the last two-sided observation; the recording ran "
                  "out, the ladder did not decide")

    # Measured from the ENTRY, not only between observations. A recording
    # silent for the first 89 minutes after the fill used to come back with a
    # 60 s max gap and was not flagged, which is the hour the exit rules matter
    # most. No trailing gap is needed: a window the ladder closed ends on its
    # fill observation, and one it did not is DATA_END and in no statistic.
    stamps = [trip.opened_at, *observed_at]
    gaps = sorted((stamps[i + 1] - stamps[i]).total_seconds()
                  for i in range(len(stamps) - 1))
    ladder_fees = ladder_net = None
    if exit_bid is not None and exit_at is not None:
        buy, sell = round_trip_fees(market_date(exit_at), trip.quantity, exit_bid)
        ladder_fees = buy + sell
        ladder_net = ((exit_bid - trip.entry_price) * 100.0 * trip.quantity
                      - ladder_fees)
    fee_buy, fee_sell = round_trip_fees(
        market_date(trip.closed_at), trip.quantity, trip.exit_price)
    unique_sources = tuple(sorted(set(sources)))
    max_gap = gaps[-1] if gaps else None
    if len(unique_sources) > 1:
        # Each *snapshot* is one source (checked in iter_book_snapshots), but a
        # window spanning two providers is reported at the weaker tier rather
        # than averaged -- see MIXED_SOURCES.
        price_provenance = MIXED_SOURCES
    elif read > 0 and aged == read:
        # Every observation the ladder actually read carried a vendor-measured
        # age, not a source's declared delay: a real-time consolidated BBO.
        # F13: this used to be RECORDED_DELAYED unconditionally, whatever the
        # source, mislabelling a real-time recorded book (e.g. webull_chain)
        # as fifteen minutes late.
        price_provenance = REALTIME_RECORDED
    else:
        # The conservative default. Unknown is not zero: at least one
        # observation's age was assumed rather than measured, so the window is
        # not claimed to be real-time.
        price_provenance = RECORDED_DELAYED
    return TripReplay(
        occ_symbol=trip.occ_symbol, quantity=trip.quantity,
        opened_at=trip.opened_at, session_date=market_date(trip.opened_at),
        entry_price=trip.entry_price,
        actual_closed_at=trip.closed_at, actual_exit_price=trip.exit_price,
        actual_reason=str(trip.why_sold.get("reason", "unknown")),
        actual_detail=str(trip.why_sold.get("detail", "")),
        actual_fees=trip.fees, actual_net=trip.net, actual_venue=trip.venue,
        actual_net_at_measured_fees=trip.gross - (fee_buy + fee_sell),
        covered=True, tier=tier_of(trip), entry_venue=trip.entry_venue,
        exit_venue=trip.exit_venue,
        ladder_exit_at=exit_at, ladder_exit_bid=exit_bid,
        ladder_exit_mid=exit_mid,
        ladder_reason=reason, ladder_detail=detail,
        ladder_fees=ladder_fees, ladder_net=ladder_net,
        ladder_decided_at=None if forced else decided_at,
        ladder_is_data_end=forced,
        observations_read=read,
        observations_undateable=placed.undateable,
        observations_out_of_order=placed.out_of_order,
        sources=unique_sources,
        greeks_sources=tuple(sorted(set(greeks))),
        price_provenance=price_provenance,
        sizes_known_observations=sized, age_measured_observations=aged,
        assumed_delay_s=tuple(sorted(set(delays))),
        overlaid_observations=overlaid,
        realtime_underlying_observations=realtime,
        theta_observations=with_theta,
        max_gap_s=max_gap,
        median_gap_s=(gaps[len(gaps) // 2] if gaps else None),
        degraded=bool(max_gap is not None and max_gap > degraded_gap_s),
        staleness_bid_moves=tuple(staleness),
        fill_bid_size=(fill_bid_size if not forced else None),
        book_ask_at_entry=entry_view.ask if entry_view else None,
        book_mid_at_entry=entry_view.mid if entry_view else None,
        book_bid_at_actual_exit=exit_view[1] if exit_view else None,
        book_at_actual_exit_at=exit_view[0] if exit_view else None)


def _uncovered(trip: RoundTrip, *, reason: str,
               placed: _Placed | None = None) -> TripReplay:
    """A round trip the recording cannot speak to. Kept, never dropped."""
    fee_buy, fee_sell = round_trip_fees(
        market_date(trip.closed_at), trip.quantity, trip.exit_price)
    return TripReplay(
        occ_symbol=trip.occ_symbol, quantity=trip.quantity,
        opened_at=trip.opened_at, session_date=market_date(trip.opened_at),
        entry_price=trip.entry_price,
        actual_closed_at=trip.closed_at, actual_exit_price=trip.exit_price,
        actual_reason=str(trip.why_sold.get("reason", "unknown")),
        actual_detail=str(trip.why_sold.get("detail", "")),
        actual_fees=trip.fees, actual_net=trip.net, actual_venue=trip.venue,
        actual_net_at_measured_fees=trip.gross - (fee_buy + fee_sell),
        covered=False, uncovered_reason=reason, tier=tier_of(trip),
        entry_venue=trip.entry_venue, exit_venue=trip.exit_venue,
        observations_undateable=placed.undateable if placed else 0,
        observations_out_of_order=placed.out_of_order if placed else 0)


# ------------------------------------------------ what is actually on disk
@dataclass(frozen=True, slots=True)
class StoreCensus:
    """A count of the recorded book, taken at a stated instant.

    **Every figure about this store used to be frozen in the module docstring**
    -- "157 files, 1,702,060 rows", "151 of 157 are 39 columns and 6 are 42" --
    stamped with the day they were taken and correct on that day. The recorder
    is still running, so they were stale within the hour: recounted at 2026-09-19
    17:55 ET the same store held 159 files, 1,703,126 rows and a 151/8 split.
    Numbers a reader cannot recompute are numbers that quietly rot, so the count
    is a function now and the docstring points at it.
    """

    taken_at: dt.datetime
    root: Path
    files: int
    rows: int
    widths: Mapping[int, int]
    """Column count -> how many files have it. Files written before a column
    existed are narrower; ``pq.read_table(path, schema=SCHEMA)`` fills the
    missing ones with NULL, which is read as ``None`` and never as ``0.0``."""

    dates: tuple[dt.date, ...]

    def describe(self) -> str:
        widths = ", ".join(f"{n} file(s) at {w} columns"
                           for w, n in sorted(self.widths.items()))
        return (
            f"recorded option book at {self.root}\n"
            f"  counted {self.taken_at.astimezone(ET):%Y-%m-%d %H:%M:%S} ET "
            f"-- the recorder is still running, so a later count is larger\n"
            f"  {self.files:,} file(s), {self.rows:,} row(s), "
            f"{len(self.dates)} date partition(s): "
            f"{', '.join(d.isoformat() for d in self.dates) or 'none'}\n"
            f"  {widths or 'no files'}")


def store_census(root: str | Path) -> StoreCensus:
    """Count the recorded book without reading a single row of it.

    Parquet footers carry the row count and the schema, so this is metadata
    only: it does not materialise 1.7 million rows to say how many there are.
    """
    base = Path(root)
    files = rows = 0
    widths: dict[int, int] = {}
    for day in book_dates_on_disk(base):
        for path in _partition_files(base, day):
            try:
                meta = pq.read_metadata(path)
            except Exception as exc:
                log.warning("option book census: skipping unreadable %s (%s)",
                            path, exc)
                continue
            files += 1
            rows += meta.num_rows
            widths[meta.num_columns] = widths.get(meta.num_columns, 0) + 1
    return StoreCensus(taken_at=dt.datetime.now(dt.UTC), root=base / DIR_NAME,
                       files=files, rows=rows, widths=widths,
                       dates=tuple(book_dates_on_disk(base)))


# --------------------------------------------- is the book on the right clock
@dataclass(frozen=True, slots=True)
class ClockErrors:
    """One candidate clock, scored against fills the book never saw."""

    label: str
    lag_s: float | None
    """Seconds subtracted from every capture stamp, or ``None`` for the shipped
    placement, which uses each row's own ``data_age_s``."""

    n: int
    median: float
    mean: float
    worst: float

    def describe(self) -> str:
        return (f"  {self.label:<34} n={self.n:<3} median ${self.median:.2f}  "
                f"mean ${self.mean:.3f}  worst ${self.worst:.2f}")


@dataclass(frozen=True, slots=True)
class AlignmentReport:
    """The out-of-sample check that decides whether anything else here means
    anything, computed rather than quoted.

    **This table was prose.** The module docstring published "$0.39 median
    |err| at capture time against $0.02 aligned, and a best free lag of 930 s"
    with no code and no test behind any of it, and 930 never appeared in the
    repository as anything but that sentence. Reproduced 2026-09-19: capture
    time is $0.385 and the shipped placement is $0.02, so the two figures hold.
    The 930 does not survive contact with a finer grid -- see :attr:`best`.
    """

    rows: tuple[ClockErrors, ...]
    best: ClockErrors | None
    best_plateau: tuple[float, float] | None
    """Lowest and highest fixed lag achieving :attr:`best`'s mean error.

    A single best lag quoted to the second is a precision 22 fills cannot
    support: the minimum is flat across a band, and the band is what is honest.
    """

    simulated_fills: int = 0
    """Fills left out because the simulator made them. It priced them off the
    same live chain this book recorded, so they are not out of sample."""

    unknown_venue_fills: int = 0
    """Fills left out because no venue is stated. Unknown is not "real"."""

    def describe(self) -> str:
        lines = ["alignment against the account's own fills, which the book "
                 "never saw (entries at the ask, exits at the bid):"]
        lines += [r.describe() for r in self.rows]
        if self.simulated_fills or self.unknown_venue_fills:
            lines.append(
                f"  excluded: {self.simulated_fills} simulated fill(s), priced "
                f"by the simulator off this same book, and "
                f"{self.unknown_venue_fills} at no stated venue -- neither is "
                f"out of sample")
        if self.best is not None:
            band = ""
            if self.best_plateau is not None:
                lo, hi = self.best_plateau
                band = (f" (flat from {lo:.0f}s to {hi:.0f}s -- a single best "
                        f"lag to the second is precision this sample cannot "
                        f"support)")
            lines.append(
                f"  the free parameter minimising mean |error| lands at "
                f"{self.best.lag_s:.0f}s{band}, against the {DECLARED_DELAY_S:.0f}s "
                f"the rows themselves declare")
        lines.append("  NOTE: this is a check of the CLOCK, not of the study. "
                     "A misaligned book would show dollars here rather than "
                     "cents; a correct one says nothing about whether the exit "
                     "ladder has an edge.")
        return "\n".join(lines)


DECLARED_DELAY_S = 900.0
"""The delay the rows themselves declare, in seconds. Never fitted.

The shipped code uses each row's own ``data_age_s`` and fits nothing; this
constant exists so :class:`AlignmentReport` can say what the fitted lag is
being compared against, and so the number stops being a literal in prose.
"""


def alignment_check(trips: Sequence[RoundTrip], *,
                    parquet_dir: str | Path,
                    grid: Sequence[float] = tuple(
                        float(x) for x in range(600, 1301, 5)),
                    ) -> AlignmentReport:
    """Score candidate clocks against the account's 22 real fills.

    For each round trip the book covers, take the quote the book would have
    shown at the instant of the entry and of the exit under a given clock, and
    compare it to what the account actually paid and received. The book never
    saw those fills, so this is out of sample.

    **Only a venue's fills.** A simulator fill was priced off the same live
    chain the recorder captured, so it agrees with the book because it came
    from the book. Scoring it beside webull fills made the clock look better
    than it is. Each half is judged on its own venue, so a webull entry sold
    by the simulator still scores its entry.
    """
    root = Path(parquet_dir)
    have = set(book_dates_on_disk(root))
    by_day: dict[dt.date, list[RoundTrip]] = {}
    for trip in trips:
        day = market_date(trip.opened_at)
        if day in have:
            by_day.setdefault(day, []).append(trip)

    simulated = unknown = 0
    for trip in (t for day in by_day.values() for t in day):
        for venue in (trip.entry_venue, trip.exit_venue):
            real = _real_venue(venue)
            if real is None:
                unknown += 1
            elif not real:
                simulated += 1

    # (trip, quotes) once, then every clock is scored off the same rows.
    windows: list[tuple[RoundTrip, list[BookQuote]]] = []
    for day in sorted(by_day):
        wanted = sorted({t.occ_symbol for t in by_day[day]})
        session = list(iter_book_snapshots(
            root, symbols=wanted, start=day, end=day + dt.timedelta(days=1)))
        for trip in by_day[day]:
            windows.append((trip, [q for snap in session
                                   if (q := snap.get(trip.occ_symbol))
                                   is not None]))

    def errors(lag_s: float | None) -> list[float]:
        out: list[float] = []
        for trip, quotes in windows:
            placed: list[tuple[dt.datetime, BookQuote]] = []
            for quote in quotes:
                at = (quote.effective_at if lag_s is None
                      else quote.taken_at - dt.timedelta(seconds=lag_s))
                if at is not None:
                    placed.append((at, quote))
            placed.sort(key=lambda pair: pair[0])
            for when, paid, side, venue in (
                    (trip.opened_at, trip.entry_price, "ask", trip.entry_venue),
                    (trip.closed_at, trip.exit_price, "bid", trip.exit_venue)):
                if not _real_venue(venue):
                    continue
                seen = [q for at, q in placed if at <= when]
                if not seen:
                    continue
                printed = getattr(seen[-1], side)
                if printed is not None:
                    out.append(abs(paid - printed))
        return out

    def score(label: str, lag_s: float | None) -> ClockErrors | None:
        errs = errors(lag_s)
        if not errs:
            return None
        return ClockErrors(label=label, lag_s=lag_s, n=len(errs),
                           median=_pct(errs, 0.5) or 0.0,
                           mean=sum(errs) / len(errs), worst=max(errs))

    rows = [r for r in (
        score("capture time (snapshot_ts)", 0.0),
        score("the row's own data_age_s", None),
        score(f"fixed lag, {DECLARED_DELAY_S:.0f}s", DECLARED_DELAY_S),
    ) if r is not None]

    fitted = [r for r in (score(f"fixed {lag:.0f}s", lag) for lag in grid)
              if r is not None]
    best = min(fitted, key=lambda r: r.mean) if fitted else None
    plateau = None
    if best is not None:
        flat = [r.lag_s for r in fitted
                if abs(r.mean - best.mean) < 1e-9 and r.lag_s is not None]
        plateau = (min(flat), max(flat)) if flat else None
    return AlignmentReport(rows=tuple(rows), best=best, best_plateau=plateau,
                           simulated_fills=simulated,
                           unknown_venue_fills=unknown)


def _real_venue(venue: str | None) -> bool | None:
    """Was this fill made at a venue? ``None`` when no venue is stated.

    ``SIMULATED_VENUES`` is the one list of simulated venue names, shared with
    ``tier_of`` and the API, so this cannot drift from them.
    """
    name = (venue or "").strip().lower()
    if not name:
        return None
    return name not in SIMULATED_VENUES


# ------------------------------------------------------------- the whole study
DIVERGENCES: tuple[str, ...] = (
    "Every observation is placed at ingest_ts - data_age_s, the instant the "
    "quote was TRUE, never at the capture stamp. Capture-time indexing prices "
    "an exit fifteen minutes in the past against a real-time entry; this "
    "module's first draft did that and filled at prices that did not exist "
    "when they were taken, reporting the same eleven trips at +$37.00 against "
    "the correctly clocked +$51.00. data_age_s is an ASSUMPTION "
    "(age_is_measured is false on every row), corroborated out of sample "
    "against the account's 22 real fills: median |error| $0.02 aligned, "
    "against $0.39 at capture time.",
    "This does NOT reproduce the fifteen-minute decision handicap live carried, "
    "and it is the LARGEST structural asymmetry in the design. Live saw each "
    "quote ~900s after it was true and corrected it with tbot.compute.freshmark "
    "before the exit rules read it; here the ladder decides at the instant the "
    "quote was true. Measured rather than merely disclosed -- "
    "RecordedExitStudy.freshness_handicap() prints it every run as "
    "|bid now - bid live had in hand at that instant|, both stamps read off the "
    "rows. Measured 2026-09-19 over 587 decisions: median $10.00 a contract, "
    "p90 $37.00, max $82.00. That is an upper bound on the per-decision "
    "advantage and not the realised one, but the median alone is twice the "
    "+$4.64-a-trip paired difference this study reports, so the asymmetry is "
    "larger than the effect.",
    "Displayed size NEVER constrains a fill here, and the assumption applied is "
    "the OPTIMISTIC one: the whole lot fills at the printed bid. It is not "
    "conservative and it is stated rather than left silent -- 1,083 of the "
    "1,233 snapshots on a traded contract-day carry no size at all, so there is "
    "nothing to cap against, and reading the absent size as zero would make "
    "every fill impossible instead. RecordedExitStudy.fill_assumption() reports "
    "how many fills had a known size and whether it covered the lot; measured "
    "2026-09-19 it was known on 0 of 11. Exposure is one contract on every "
    "replayed lot.",
    "ReplayTrade.friction on this study's rows counts the EXIT half-spread "
    "alone, so the reported friction is about half the real round-trip cost. "
    "to_replay_trade() sets entry_ask and entry_mid both to the account's own "
    "fill: the entry spread was really paid and is inside that price, the "
    "ledger cannot decompose it back out, and inventing the decomposition from "
    "another source's mid would be a blend of tiers. The P&L is unaffected -- "
    "it is computed from the fill and the exit bid -- but any friction figure "
    "read off this report is an exit-side one.",
    "The entry is the account's OWN fill on both arms: the contract, the "
    "instant and the price all come from the ledger. So this measures the exit "
    "ladder and nothing else -- it says nothing about whether the bot picks "
    "good contracts, and a ladder that wins here has not been shown to make the "
    "live system profitable.",
    "Exits fill at the recorded BID on the NEXT observation after the decision, "
    "never on the one that triggered it. The bot's own exits filled at a venue; "
    "measured, its fills sit a median $0.01 below this book's aligned bid, so "
    "the two arms are close but are not the same book.",
    "theta is the book's own, and on nasdaq_chain rows greeks_source is "
    "'solved' -- this project's own inversion, not a vendor's number. That is "
    "what the live engine passed to should_exit on those cycles, so it is what "
    "is passed here; the provenance travels on every trip rather than being "
    "flattened into the price tier.",
    "Only the regular session is walked, from the exchange calendar. The book "
    "records around the clock; an order stamped outside the session cannot be "
    "submitted, so a fill there would be a fill that could not happen.",
    "Fees are the measured $0.0575/contract schedule on the ladder arm. The "
    "ledger booked less -- audited 2026-09-19 across all 13 round trips: "
    "$0.0792-$0.0833, median $0.0802, being a flat $0.0375 on every buy and "
    "$0.0417-$0.0458 on every sell, the sell carrying a price-scaled regulatory "
    "component. So the bot's arm is ALSO reported re-charged at the measured "
    "schedule -- otherwise part of the difference between the two arms would be "
    "a difference of fee schedules rather than of exits.",
    "Recording gaps are measured per window against 3x the configured cycle, "
    "flagged per trip, counted in the header, and the paired difference is "
    "published BOTH ways -- the full sample and the degraded-excluded one, "
    "which is what CLAUDE.md's rule 5 asks for. Neither is hidden behind the "
    "other and the run prints what share of the total the flagged windows "
    "carry. An earlier version of this note said \"excluding one window "
    "of eleven leaves ten\"; the code flagged two, both favouring the "
    "ladder, so the count is now computed on every run and never written "
    "here. Measured "
    "2026-09-19: 2 of 11, carrying +$42.00 of the +$51.00 total, and excluding "
    "them gives +$9.00 at 0.09 SE from zero instead of +$51.00 at 0.45 SE.",
    "No lesson, reflection or calibration store is read at any point, so there "
    "is no point-in-time gate to get wrong here. The only inputs are the "
    "ledger's fills and the recorded book.",
    "Every covered trip is from 2026-09-17 or 2026-09-18. Trips inside one "
    "session share its regime almost completely, so the effective sample is "
    "nearer two sessions than eleven trips.",
    "summarise()'s identity gate was WIDENED for this study: "
    "PUBLISHABLE_IDENTITY went from {'vendor_map'} to {'bot_ledger', "
    "'vendor_map'}, by the author who needed it to pass. The justification is "
    "that 'bot_ledger' is the OCC symbol the account's own fill record and its "
    "own recorded book agree on, which is a stronger identity than a vendor's "
    "instrument map and not a weaker one. 'fixture' stays permanently out and "
    "is guarded by test. Stated here because a loosened guard on the one "
    "function whose job is refusing should never be something a reader has to "
    "find in a diff.",
    "summarise() gated identity tier and the sample floor and NOT price tier, "
    "and every one of this study's real windows is 'mixed_sources'. Confirmed "
    "by reinstating: a 34-trade mixed_sources sample came back "
    "published=True. Nothing was hidden -- the tier travelled onto the report "
    "and onto every trip -- but nothing hidden is not nothing published, and "
    "the hole became reachable the day 'bot_ledger' joined "
    "PUBLISHABLE_IDENTITY. It is now CLOSED: PUBLISHABLE_PRICE refuses "
    "'modelled' and every unranked tier, 'mixed_sources' included, so this "
    "study's own last line is a price-tier refusal rather than a sample-floor "
    "one. It would refuse at n=3,000.",
)
"""Every place this study knowingly differs from what the live path did.

Carried onto the :class:`~tbot.research.intraday_exit_replay.MarginReport` and
printed with every result, because the reader of a divergence note is exactly
the person who cannot check it against the code.
"""


@dataclass(frozen=True, slots=True)
class VenueArm:
    """One venue's round trips, kept apart from every other venue's.

    **The ledger's thirteen round trips are not one tier.** One of them is a
    *simulator* trip from a book that was replaced on 2026-09-14, worth
    -$65.08, and the other twelve are webull, worth +$169.03. Adding them
    produces the +$103.95 that appears on the dashboard, and that number is a
    blend of a simulated fill and twelve real ones. Provenance travels with
    every result and tiers are never blended, so this study reports each venue
    on its own line and never adds across them into a headline.
    """

    venue: str
    trips: int
    covered: int
    net: float
    covered_net: float
    stats: MarginArithmetic | None
    reason: str
    covered_stats: MarginArithmetic | None
    covered_reason: str
    ladder_closed: int = 0
    """How many of this venue's trips the ladder closed. The set
    :attr:`covered_net` and :attr:`covered_stats` are computed over, which is
    NOT :attr:`covered`: a covered trip whose book ran out is DATA_END. The
    line used to print the covered count beside the ladder-closed dollars, so
    "1 covered (covered alone $+0.00)" described a trip that booked +$49.92."""


def _headline(closed: Sequence[TripReplay],
              ) -> tuple[str | None, tuple[TripReplay, ...]]:
    """The one tier the paired headline is computed over, and its trips.

    One tier present: that tier, whatever it is. Several: ``recorded``, the
    venue tier, and every other tier is printed apart and never added.
    Several and none of them recorded: no headline at all, which is the rule
    ``pnl_summary`` follows for the same case.
    """
    tiers = sorted({t.tier for t in closed})
    if len(tiers) <= 1:
        return (tiers[0] if tiers else None), tuple(closed)
    if RECORDED in tiers:
        return RECORDED, tuple(t for t in closed if t.tier == RECORDED)
    return None, ()


@dataclass(frozen=True, slots=True)
class PairedDifference:
    """Ladder minus bot, trip by trip, and whether the total survives one trip.

    **This is the statistic this study is actually shaped for**, and comparing
    the two arms' win rates is not. The arms are *paired*: the same contract,
    bought at the same instant for the same price, differing only in how it was
    sold. Two independent win rates throw that pairing away and buy an error bar
    several times wider than the design supports.

    :attr:`leave_one_out_low` and :attr:`leave_one_out_high` are the whole total
    recomputed with each single trip removed in turn. At this sample size that
    is not a refinement, it is the headline: a total whose sign flips when a
    single one of :attr:`n` observations is dropped has not measured anything,
    and the number of trips it takes to flip it is the most honest summary
    available.

    **No count is ever written into this class as a word.** ``n`` is a fact
    about one afternoon's recording -- it was 11, it is 9 once the DEGRADED
    windows come out, and the recorder is still running -- so every count in
    :meth:`describe` is read off the object.
    """

    n: int
    mean: float
    sd: float
    standard_error: float
    total: float
    t: float | None
    """``mean / standard_error``. ``None`` when every difference is identical,
    which has no standard error rather than a standard error of zero."""

    largest_symbol: str
    largest_delta: float
    leave_one_out_low: float
    leave_one_out_high: float
    ladder_better: int
    bot_better: int
    ties: int

    @property
    def sign_survives_one_trip(self) -> bool:
        """Does the total keep its sign however one trip is dropped?"""
        # Signed against the total, so a leave-one-out total of exactly $0 is
        # a lost sign in both directions. `(low > 0) == (high > 0)` read $0 as
        # negative, so -5, +5, -5 (drop a -5 and the total is $0) "survived".
        if self.total == 0:
            return False
        sign = 1.0 if self.total > 0 else -1.0
        return (self.leave_one_out_low * sign > 0
                and self.leave_one_out_high * sign > 0)

    def describe(self, *, min_sample: int = MIN_SAMPLE,
                 title: str = "PAIRED DIFFERENCE, ladder minus bot") -> str:
        """The statistic, with every count read from this object.

        **No sample size is ever written into this string as a word.** The
        first version interpolated ``self.n`` in the header and then finished
        with "a description of eleven paired outcomes", so at n=9 it published
        "9 observations ... a description of eleven paired outcomes" -- a
        statistic string stating a sample size it was not computed on. The
        recorder is still running, so n=11 is a fact about one afternoon and
        not about this class.
        """
        t_text = ("undefined" if self.t is None
                  else f"{self.t:.2f} SE from zero")
        survives = ("the sign SURVIVES dropping any single trip"
                    if self.sign_survives_one_trip
                    else "the sign DOES NOT survive dropping a single trip")
        lines = [
            f"{title}, on the same {self.n} entries",
            f"  total ${self.total:+,.2f}, mean ${self.mean:+,.2f} a trip, "
            f"sd ${self.sd:,.2f}, standard error ${self.standard_error:,.2f} "
            f"({t_text})",
            f"  ladder better on {self.ladder_better}, bot better on "
            f"{self.bot_better}, level on {self.ties}",
            f"  largest single trip: {self.largest_symbol} "
            f"${self.largest_delta:+,.2f}",
            f"  leave-one-out total ranges ${self.leave_one_out_low:+,.2f} to "
            f"${self.leave_one_out_high:+,.2f} -- {survives}",
        ]
        if self.n < min_sample:
            lines.append(f"  INSUFFICIENT: {self.n} observations against a "
                         f"floor of {min_sample}. This is a description of "
                         f"{self.n} paired outcomes, not an estimate of an "
                         f"edge.")
        return "\n".join(lines)


def paired_difference(trips: Sequence[TripReplay]) -> PairedDifference | None:
    """The per-trip difference between the two arms, or ``None`` below n=2.

    ``None`` rather than a zero standard error: one observation has a mean and
    no spread, and reporting it with an error bar of nothing is the shape of
    claim this repository has a rule against.
    """
    pairs = [(t.occ_symbol, t.delta_vs_actual) for t in trips
             if t.delta_vs_actual is not None]
    if len(pairs) < 2:
        return None
    deltas = [d for _s, d in pairs]
    n = len(deltas)
    total = sum(deltas)
    mean = total / n
    var = sum((d - mean) ** 2 for d in deltas) / (n - 1)
    sd = var ** 0.5
    se = sd / (n ** 0.5)
    biggest = max(pairs, key=lambda p: abs(p[1]))
    outs = [total - d for d in deltas]
    return PairedDifference(
        n=n, mean=mean, sd=sd, standard_error=se, total=total,
        t=(mean / se if se > 0 else None),
        largest_symbol=biggest[0], largest_delta=biggest[1],
        leave_one_out_low=min(outs), leave_one_out_high=max(outs),
        ladder_better=sum(1 for d in deltas if d > 0),
        bot_better=sum(1 for d in deltas if d < 0),
        ties=sum(1 for d in deltas if d == 0))


@dataclass(frozen=True, slots=True)
class RecordedExitStudy:
    """The answer, its error bar, and the reason the error bar is the answer."""

    trips: tuple[TripReplay, ...]
    book_dates: tuple[dt.date, ...]
    ladder_report: MarginReport
    ladder_stats: MarginArithmetic | None
    ladder_stats_reason: str
    actual_by_venue: tuple[VenueArm, ...]
    """The account's own round trips, per venue, never summed across them.

    There is deliberately no all-venue headline on this object. The ledger's
    thirteen trips are one simulator trip and twelve webull ones, and the
    +$103.95 that comes of adding them is a blend of a simulated fill with
    twelve real ones.
    """

    paired: PairedDifference | None = None
    orphan_fills: int = 0
    min_sample: int = MIN_SAMPLE
    divergences: tuple[str, ...] = DIVERGENCES
    degraded_gap_s: float = 180.0
    """The silence that makes a window DEGRADED, in seconds.

    Carried onto the result rather than left in :func:`build_study`, so the
    report can print the threshold beside the gaps it judged. It is
    ``cycle_seconds * _DEGRADED_CYCLE_MULTIPLE``, read from live config.
    """

    ladder_stats_excluding_degraded: MarginArithmetic | None = None
    ladder_stats_excluding_degraded_reason: str = ""
    """:attr:`ladder_stats` with every DEGRADED window dropped. Rule 5 used to
    be applied to the paired total and to nothing else, so the per-arm block
    held windows the rule excludes and said nothing about it."""

    skipped_files: tuple[str, ...] = ()
    """Book files in a traded session's partitions that could not be read."""

    @property
    def headline_tier(self) -> str | None:
        """The tier :attr:`paired` is computed over. See :func:`_headline`."""
        return _headline(self.ladder_closed)[0]

    @property
    def headline_closed(self) -> tuple[TripReplay, ...]:
        """The ladder-closed trips of :attr:`headline_tier`, and no others."""
        return _headline(self.ladder_closed)[1]

    @property
    def held_apart(self) -> dict[str, tuple[TripReplay, ...]]:
        """Ladder-closed trips of every other tier, per tier. Never summed."""
        kept = set(map(id, self.headline_closed))
        out: dict[str, list[TripReplay]] = {}
        for t in self.ladder_closed:
            if id(t) not in kept:
                out.setdefault(t.tier, []).append(t)
        return {tier: tuple(rows) for tier, rows in sorted(out.items())}

    @property
    def covered(self) -> tuple[TripReplay, ...]:
        return tuple(t for t in self.trips if t.covered)

    @property
    def uncovered(self) -> tuple[TripReplay, ...]:
        return tuple(t for t in self.trips if not t.covered)

    @property
    def ladder_closed(self) -> tuple[TripReplay, ...]:
        return tuple(t for t in self.covered if t.ladder_closed)

    @property
    def degraded_closed(self) -> tuple[TripReplay, ...]:
        """The closed windows a recording gap flagged. Never a hardcoded count."""
        return tuple(t for t in self.ladder_closed if t.degraded)

    @property
    def paired_excluding_degraded(self) -> PairedDifference | None:
        """The paired difference with every DEGRADED window dropped.

        CLAUDE.md rule 5 -- "periods when the system was degraded are excluded"
        -- applied rather than argued about. This is published beside
        :attr:`paired` on every run, because the note that used to stand here
        asserted the exclusion cost one window of eleven when the code flagged
        two, and both of the two favoured the ladder.
        """
        return paired_difference(
            [t for t in self.headline_closed if not t.degraded])

    @property
    def insufficient(self) -> bool:
        """True whenever the closed sample is below the floor. It always is."""
        return len(self.ladder_closed) < self.min_sample

    def freshness_handicap(self) -> str:
        """How much fresher this tape is than the one live read. In dollars.

        **The largest structural asymmetry in this design, measured rather than
        disclosed.** Live saw each quote about 900 s after it was true and
        corrected it with :mod:`tbot.compute.freshmark` before the exit rules
        ran; this replay places every decision at the instant its quote was
        true. That was stated in two divergence notes and in the module
        docstring and was never given a size, which left the reader unable to
        weigh it against a +$4.64-a-trip paired difference.

        It is an **upper bound** on the per-decision advantage, not the
        realised one: the ladder banks the difference only where an exit rule
        reads it. Stated as a bound deliberately -- the conservative direction
        for a figure that makes this study's own result look smaller.
        """
        moves = [m for t in self.covered for m in t.staleness_bid_moves]
        if not moves:
            return ("freshness handicap: no observation could be paired with "
                    "what live held at the same instant, so the advantage is "
                    "UNMEASURED on this run -- not zero")
        median, p90, worst = _pct(moves, 0.5), _pct(moves, 0.9), max(moves)
        paired = self.paired
        note = ""
        if paired is not None and paired.mean != 0:
            note = (f"\n  for scale, the paired difference this study reports "
                    f"is ${paired.mean:+,.2f} a trip, against a median "
                    f"per-decision information advantage of "
                    f"${(median or 0.0) * 100.0:,.2f} a contract")
        return (
            f"freshness handicap NOT reproduced, and here is its size "
            f"(n={len(moves)} decisions):\n"
            f"  |bid now - bid live had in hand| median "
            f"${(median or 0.0) * 100.0:,.2f} a contract, p90 "
            f"${(p90 or 0.0) * 100.0:,.2f}, max ${worst * 100.0:,.2f}\n"
            f"  this is an UPPER BOUND on the advantage per decision, not the "
            f"realised one: the ladder banks it only where an exit rule reads "
            f"it{note}")

    def fill_assumption(self) -> str:
        """What this replay assumes about size, stated because it is optimistic.

        Absent data gets a conservative assumption *that is stated*. The
        assumption here is not conservative -- the whole lot fills at the
        printed bid, uncapped -- because 1,083 of 1,233 snapshots carry no size
        at all and there is nothing to cap against. Saying so is the part that
        was missing; reading the absent size as zero would make every fill
        impossible, which is the mistake at the other end.
        """
        closed = self.ladder_closed
        known = [t for t in closed if t.fill_bid_size is not None]
        short = [t for t in known if t.fill_size_covers_quantity is False]
        lots = sorted({t.quantity for t in closed})
        lines = [
            "FILL ASSUMPTION, stated because it is the OPTIMISTIC one:",
            "  every ladder exit fills its whole lot at the printed bid. "
            "Displayed size never constrains a fill here, because the "
            "recorder's dominant source publishes none",
            f"  the displayed bid size was known on {len(known)} of "
            f"{len(closed)} fill(s); on the rest it is None and is NOT read "
            f"as zero",
        ]
        if short:
            lines.append(
                f"  {len(short)} fill(s) took more than the displayed size: "
                + ", ".join(f"{t.occ_symbol} wanted {t.quantity} against "
                            f"{t.fill_bid_size:g}" for t in short))
        elif known:
            lines.append("  where it was known it covered the lot on every "
                         "one of them")
        lines.append(
            f"  exposure: every replayed lot is "
            f"{'/'.join(str(q) for q in lots) or 'no'} contract(s), so a size "
            f"cap could only bind on a displayed bid smaller than that")
        return "\n".join(lines)

    def degradation(self) -> str:
        """What the recording gaps are worth, and the total without them.

        Every number here is computed from the run. The share in particular:
        an earlier draft of this module put a count in prose, the count was
        wrong, and it was wrong in the direction that kept the flattering
        total on the page.
        """
        # Over the headline's own trips, so the share printed is a share of
        # the total printed beside it and never of a different population.
        population = self.headline_closed
        flagged = tuple(t for t in population if t.degraded)
        full = self.paired
        kept = self.paired_excluding_degraded
        head = (f"DEGRADED WINDOWS (recording gap over "
                f"{self.degraded_gap_s:.0f}s = "
                f"{_DEGRADED_CYCLE_MULTIPLE:.0f} cycles, or a book file that "
                f"could not be read)")
        if not flagged:
            return (f"{head}\n  none of the {len(population)} closed "
                    f"window(s) is flagged, so excluding the degraded ones "
                    f"changes nothing")
        lines = [head]
        carried = 0.0
        for t in flagged:
            delta = t.delta_vs_actual
            carried += delta or 0.0
            lost = (f", lost {t.lost_files} unreadable book file(s)"
                    if t.lost_files else "")
            lines.append(f"  {t.occ_symbol} max gap {_secs(t.max_gap_s)}"
                         f"{lost}, ladder minus bot {_money(delta)}")
        lines.append(
            f"  {len(flagged)} of {len(population)} closed window(s) "
            f"flagged, carrying ${carried:+,.2f}"
            + ("" if full is None else
               f" of the ${full.total:+,.2f} full paired total"
               + ("" if full.total == 0 else
                  f", {carried / full.total:.0%} of it")))
        if kept is None:
            lines.append("  EXCLUDING them leaves fewer than two paired trips, "
                         "so there is no arithmetic to publish without them")
            return "\n".join(lines)
        lines.append("")
        lines.append(kept.describe(
            min_sample=self.min_sample,
            title="PAIRED DIFFERENCE excluding DEGRADED windows "
                  "(CLAUDE.md rule 5)"))
        return "\n".join(lines)

    def header(self) -> str:
        cov, unc = self.covered, self.uncovered
        closed = self.ladder_closed
        forced = [t for t in cov if t.ladder_is_data_end]
        degraded = [t for t in cov if t.degraded]
        mixed = [t for t in cov if t.price_provenance == MIXED_SOURCES]
        # Once per contract-day. Every trip on one contract-day is replayed over
        # the same rows, so each carries the same refusal counts, and adding
        # them per trip reported one undateable row as two.
        refused = {(t.occ_symbol, t.session_date):
                   (t.observations_undateable, t.observations_out_of_order)
                   for t in self.trips}
        lines = [
            PIPELINE_CHECK_NOTICE,
            "",
            f"{len(self.trips)} ledger round trips; the recorded book covers "
            f"{len(cov)} of them and {len(unc)} are UNCOVERED and kept in the "
            f"denominator, never dropped",
            f"recorded book partitions on disk: "
            f"{', '.join(d.isoformat() for d in self.book_dates) or 'none'}",
            f"the ladder closed {len(closed)} of the {len(cov)} covered trips; "
            f"{len(forced)} ran out of book (data_end, excluded from every "
            f"statistic)",
            f"{len(mixed)} covered window(s) read more than one source and are "
            f"reported at the weaker '{MIXED_SOURCES}' tier, never averaged; "
            f"{len(degraded)} flagged DEGRADED on a recording gap",
            f"{sum(u for u, _o in refused.values())} row(s) "
            f"refused for having no stated age and "
            f"{sum(o for _u, o in refused.values())} for not "
            f"advancing on the quote clock",
        ]
        if self.skipped_files:
            lines.append(
                f"{len(self.skipped_files)} book file(s) could not be read and "
                f"were skipped; every window in their session is DEGRADED: "
                f"{', '.join(self.skipped_files)}")
        if self.orphan_fills:
            lines.append(f"{self.orphan_fills} unpaired fill(s) in the ledger, "
                         f"reported by load_round_trips and not replayed")
        return "\n".join(lines)

    def clock_check(self) -> str:
        """How well the placed book matches fills it never saw.

        The one number that says whether anything below means anything: if the
        book were misaligned, these gaps would be dollars rather than cents.
        """
        # A venue's fills only: a simulator fill was priced off this same book,
        # so scoring it is not out of sample. See alignment_check.
        ent = sorted(t.entry_vs_book_ask for t in self.covered
                     if t.entry_vs_book_ask is not None
                     and _real_venue(t.entry_venue))
        ext = sorted(t.exit_vs_book_bid for t in self.covered
                     if t.exit_vs_book_bid is not None
                     and _real_venue(t.exit_venue))
        if not ent or not ext:
            return ("clock check: the book placed no quote beside a real fill, "
                    "so the alignment is UNVERIFIED on this run")
        return (
            f"clock check, against fills the book never saw:\n"
            f"  entry: account fill - aligned ask, n={len(ent)}, median "
            f"{ent[len(ent) // 2]:+.2f}, worst {max(abs(x) for x in ent):.2f}\n"
            f"  exit:  account fill - aligned bid, n={len(ext)}, median "
            f"{ext[len(ext) // 2]:+.2f}, worst {max(abs(x) for x in ext):.2f}\n"
            f"  a median in cents is what a correct placement looks like; "
            f"capture-time placement measures $0.39 -- recompute both, and "
            f"the lag that minimises the error, with --alignment")

    def money(self) -> str:
        """What each arm came to, in dollars, over the trips both could price."""
        closed = self.headline_closed
        bot = sum(t.actual_net for t in closed)
        neutral = sum(t.actual_net_at_measured_fees or 0.0 for t in closed)
        ladder = sum(t.ladder_net or 0.0 for t in closed)
        uncovered_bot = sum(t.actual_net for t in self.uncovered)
        kept = [t for t in closed if not t.degraded]
        kept_bot = sum(t.actual_net_at_measured_fees or 0.0 for t in kept)
        kept_ladder = sum(t.ladder_net or 0.0 for t in kept)
        difference = ladder - neutral
        scale = ("" if difference == 0 else
                 f", {abs(uncovered_bot) / abs(difference):.1f}x the "
                 f"difference this study measures")
        apart = self.held_apart
        tier = ("" if self.headline_tier is None
                else f" (tier '{self.headline_tier}')")
        held = ("" if not apart else
                "\n  held apart and NOT added above, a different tier each: "
                + ", ".join(f"'{k}' {len(v)} trip(s)" for k, v in apart.items()))
        return (
            f"over the {len(closed)} trips both arms could price{tier}:\n"
            f"  bot, as the ledger booked it     ${bot:+,.2f}\n"
            f"  bot, at the measured fee rate    ${neutral:+,.2f}\n"
            f"  exit ladder, selling at the bid  ${ladder:+,.2f}\n"
            f"  difference (ladder - bot)        ${difference:+,.2f}\n"
            f"  the same difference over the {len(kept)} window(s) left after "
            f"DEGRADED ones are excluded (CLAUDE.md rule 5): "
            f"${kept_ladder - kept_bot:+,.2f}\n"
            f"  the {len(self.uncovered)} uncovered trip(s) the bot booked at "
            f"${uncovered_bot:+,.2f}{scale}, and no statistic anywhere in this "
            f"study includes them{held}")

    @property
    def ladder_venues(self) -> tuple[str, ...]:
        """Which venues the ladder's entries were filled at.

        The exits all come from one recorded book, but the entry price on every
        trip is a venue fill, so the venue is part of what the ladder arm is
        made of. A consumer of a per-venue number has to know which venue is
        asking, and an arm spanning two says so rather than averaging them.
        """
        return tuple(sorted({t.actual_venue or "unknown"
                             for t in self.ladder_closed}))

    def by_venue(self) -> str:
        """The account's own record, one venue at a time. Never a sum.

        ``/api/pnl``'s +$103.95 headline is 1 simulator round trip at -$65.08
        added to 12 webull ones at +$169.03. Adding a simulated fill to a real
        one is the tier blend CLAUDE.md names, so this prints the lines and
        refuses to print their total.
        """
        lines = ["THE BOT, per venue -- these are NOT added together"]
        for arm in self.actual_by_venue:
            lines.append(
                f"  {arm.venue}: {arm.trips} trip(s), {arm.covered} covered, "
                f"{arm.ladder_closed} closed by the ladder, ${arm.net:+,.2f} "
                f"(ladder-closed alone ${arm.covered_net:+,.2f})")
            for label, stats, why in (("all", arm.stats, arm.reason),
                                      ("ladder-closed only", arm.covered_stats,
                                       arm.covered_reason)):
                if stats is None:
                    lines.append(f"    {label}: NO ARITHMETIC: {why}")
                    continue
                lines.append(f"    {label}:")
                lines.append("      "
                             + stats.describe().replace("\n", "\n      "))
                if stats.n < self.min_sample:
                    lines.append(f"      INSUFFICIENT: {stats.n} observations "
                                 f"against a floor of {self.min_sample}.")
        if len(self.actual_by_venue) > 1:
            lines.append("  no all-venue total is published: a simulator fill "
                         "and a venue fill are different tiers")
        return "\n".join(lines)

    def verdict(self) -> str:
        """The finding, or the refusal. Below the floor it is the refusal."""
        apart = self.held_apart
        title = "PAIRED DIFFERENCE, ladder minus bot"
        if self.headline_tier is not None:
            title += f", tier '{self.headline_tier}'"
        if self.paired is not None:
            paired = self.paired.describe(min_sample=self.min_sample,
                                          title=title)
        elif apart and self.headline_tier is None:
            paired = (f"{title}\n  NO SINGLE-TIER HEADLINE: the ladder-closed "
                      f"trips span {len(apart)} tiers and none is recorded, so "
                      f"each is printed apart and none is added")
        else:
            paired = (f"{title}\n  NO ARITHMETIC: fewer than two trips have a "
                      f"number on both arms")
        blocks = [paired]
        for other, rows in apart.items():
            label = (f"HELD APART, tier '{other}' -- never added to the "
                     f"headline above")
            diff = paired_difference(rows)
            blocks.append(
                diff.describe(min_sample=self.min_sample, title=label)
                if diff is not None else
                f"{label}\n  {len(rows)} trip(s), NO ARITHMETIC: fewer than "
                f"two")
        venues = self.ladder_venues
        tier = ("" if not venues
                else f" (entries filled at {venues[0]})" if len(venues) == 1
                else f" (entries BLEND {len(venues)} venue tiers: "
                     f"{', '.join(venues)})")
        flagged = [t for t in self.ladder_closed if t.degraded]
        includes = (f", INCLUDES {len(flagged)} DEGRADED window(s)"
                    if flagged else "")
        ladder = [_stats_block(f"EXIT LADDER over the recorded book{tier}"
                               f"{includes}",
                               self.ladder_stats, self.ladder_stats_reason,
                               self.min_sample)]
        summary = self.ladder_report.summary()
        if flagged:
            ladder.append(_stats_block(
                "EXIT LADDER excluding DEGRADED windows (CLAUDE.md rule 5)",
                self.ladder_stats_excluding_degraded,
                self.ladder_stats_excluding_degraded_reason, self.min_sample))
            summary = (f"the summary below INCLUDES {len(flagged)} DEGRADED "
                       f"window(s); the block above is the same arithmetic "
                       f"without them\n{summary}")
        return "\n\n".join([
            *blocks,
            self.degradation(),
            _UNPAIRED_WARNING,
            *ladder,
            self.by_venue(),
            summary,
        ])

    def describe(self) -> str:
        blocks = [self.header(), "", self.clock_check(), "",
                  self.freshness_handicap(), "", self.fill_assumption(), "",
                  self.money(), "", self.verdict(), "", "PER TRIP", ""]
        blocks.extend(t.describe() for t in self.trips)
        blocks.extend(["", "DIVERGENCES FROM THE LIVE PATH"])
        blocks.extend(f"* {d}" for d in self.divergences)
        return "\n".join(blocks)


_UNPAIRED_WARNING = (
    "THE TWO WIN RATES BELOW ARE NOT THE COMPARISON. The blocks that follow "
    "are two UNPAIRED win rates over the same entries -- the exit ladder's and "
    "the account's -- and subtracting one margin from the other throws away "
    "the pairing and buys an error bar several times wider than the design "
    "supports. Each is a description of one arm on its own. The paired "
    "difference above is the statistic this study is shaped for, and it is the "
    "only one of the three that answers 'did the ladder do better on the same "
    "trades'."
)
"""Printed between the paired block and the per-arm blocks, every run.

Both arms' blocks are already stamped INSUFFICIENT, but "+25.0 points +/-15.0
against +17.6 +/-14.5" reads far more decisively than "+$51.00, 0.45 SE from
zero" and a reader who takes the difference of two margins has done the
comparison :class:`PairedDifference`'s own docstring calls the wrong one.
"""


def _stats_block(label: str, stats: MarginArithmetic | None, why: str,
                 min_sample: int) -> str:
    if stats is None:
        return f"{label}\n  NO ARITHMETIC: {why}"
    verdict = ("INSUFFICIENT" if stats.n < min_sample
               else "at or above the sample floor")
    note = (f"  {verdict}: {stats.n} observations against a floor of "
            f"{min_sample}. These are descriptive statistics of what happened, "
            f"not an estimate of a population.")
    return f"{label}\n  " + stats.describe().replace("\n", "\n  ") + "\n" + note


def replay_recorded_exits(*,
                          parquet_dir: str | Path | None = None,
                          sqlite_path: str | Path | None = None,
                          rules: ExitRules | None = None,
                          config: ReplayConfig | None = None,
                          min_sample: int = MIN_SAMPLE,
                          ) -> RecordedExitStudy:
    """Replay every ledger round trip the recorded book can speak to.

    Reads the account's own fills and the account's own book. No vendor, no
    network, no billable endpoint: every byte is already on this disk.

    The two halves are split at :func:`build_study` so the arithmetic can be
    exercised on constructed round trips without a ledger file to build. This
    function is the one that reads the account's, and it is what the script
    calls.
    """
    cfg = config or ReplayConfig.from_live_config()
    live = dict(cfg.live)
    root = Path(parquet_dir or live.get("parquet_dir")
                or load_config()["parquet_dir"])
    trips, orphans = load_ledger_round_trips(sqlite_path)
    return build_study(trips, parquet_dir=root, orphan_fills=len(orphans),
                       rules=rules, config=cfg, min_sample=min_sample)


def build_study(trips: Sequence[RoundTrip], *,
                parquet_dir: str | Path,
                orphan_fills: int = 0,
                rules: ExitRules | None = None,
                config: ReplayConfig | None = None,
                min_sample: int = MIN_SAMPLE,
                ) -> RecordedExitStudy:
    """Replay a known set of round trips over a recorded book. Pure of the ledger.

    Every round trip handed in comes back in :attr:`RecordedExitStudy.trips`,
    covered or not. A trip the book cannot see is reported as uncovered with the
    dollars the account booked on it and is **never dropped**: a sample that
    silently drops what it cannot see is a flattering sample.
    """
    cfg = config or ReplayConfig.from_live_config()
    live = dict(cfg.live)
    root = Path(parquet_dir)
    cycle_s = float(live.get("cycle_seconds", 60) or 60)
    degraded_gap_s = cycle_s * _DEGRADED_CYCLE_MULTIPLE
    dates = book_dates_on_disk(root)
    have = set(dates)

    by_day: dict[dt.date, list[RoundTrip]] = {}
    out: list[TripReplay] = []
    for trip in trips:
        day = market_date(trip.opened_at)
        if day not in have:
            out.append(_uncovered(trip, reason=(
                f"the recorded book has no partition for {day.isoformat()}; "
                f"it begins {dates[0].isoformat() if dates else 'nowhere'}")))
            continue
        by_day.setdefault(day, []).append(trip)

    skipped: list[tuple[dt.date, Path]] = []
    for day in sorted(by_day):
        wanted = sorted({t.occ_symbol for t in by_day[day]})
        # Read the day once for every contract traded on it rather than once per
        # trip: several trips share a contract-day, and the partition is the
        # expensive half.
        #
        # The day after is read too, for the diagnostics alone: the bot's own
        # exit can land on it and the clock check reads the book there. The
        # LADDER never walks it -- replay_round_trip stops at the end of the
        # entry's session, because nothing else did: a recording that stopped
        # early sold a Thursday position at Friday's bid.
        lost_before = len(skipped)
        session = list(iter_book_snapshots(
            root, symbols=wanted, start=day, end=day + dt.timedelta(days=1),
            skipped=skipped))
        lost = sum(1 for d, _p in skipped[lost_before:] if d == day)
        for trip in by_day[day]:
            replayed = replay_round_trip(trip, session, rules=rules,
                                         degraded_gap_s=degraded_gap_s)
            if lost and replayed.covered:
                # Part of this session's book was never read, so its gaps and
                # its exit are measured on a partial tape. An outage of the
                # input is degraded exactly as an outage of the recorder is.
                replayed = dataclasses.replace(replayed, lost_files=lost,
                                               degraded=True)
            out.append(replayed)

    ladder_trades = [t for t in (r.to_replay_trade() for r in out)
                     if t is not None]
    report = summarise(ladder_trades, sessions=tuple(sorted(by_day)),
                       config=cfg, divergences=DIVERGENCES,
                       min_sample=min_sample)
    closed = [t for t in out if t.ladder_closed]
    ladder_stats, ladder_why = margin_arithmetic(
        [t.ladder_net for t in closed if t.ladder_net is not None])
    clean_stats, clean_why = margin_arithmetic(
        [t.ladder_net for t in closed
         if t.ladder_net is not None and not t.degraded])
    # Per venue, never summed across. A simulator round trip and a venue round
    # trip are different tiers, and the ledger holds one of the first.
    per_venue: dict[str, list[TripReplay]] = {}
    for replayed in out:
        per_venue.setdefault(replayed.actual_venue or "unknown",
                             []).append(replayed)
    arms = []
    for venue in sorted(per_venue):
        rows = per_venue[venue]
        covered_rows = [t for t in rows if t.ladder_closed]
        stats, why = margin_arithmetic([t.actual_net for t in rows])
        cov_stats, cov_why = margin_arithmetic(
            [t.actual_net for t in covered_rows])
        arms.append(VenueArm(
            venue=venue, trips=len(rows),
            covered=sum(1 for t in rows if t.covered),
            net=sum(t.actual_net for t in rows),
            covered_net=sum(t.actual_net for t in covered_rows),
            stats=stats, reason=why,
            covered_stats=cov_stats, covered_reason=cov_why,
            ladder_closed=len(covered_rows)))
    return RecordedExitStudy(
        trips=tuple(out), book_dates=tuple(dates), ladder_report=report,
        ladder_stats=ladder_stats, ladder_stats_reason=ladder_why,
        actual_by_venue=tuple(arms),
        # One tier, never a sum across them: see _headline.
        paired=paired_difference(_headline(closed)[1]),
        orphan_fills=orphan_fills, min_sample=min_sample,
        degraded_gap_s=degraded_gap_s,
        ladder_stats_excluding_degraded=clean_stats,
        ladder_stats_excluding_degraded_reason=clean_why,
        skipped_files=tuple(sorted({str(p) for _d, p in skipped})))
