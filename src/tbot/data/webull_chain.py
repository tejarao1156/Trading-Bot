"""Webull as a primary option-chain source, built from a reader alone.

**What this module is not allowed to be.** A pure builder: no ``webull.*`` SDK
import, no ``tbot.broker`` import, and the literal name of the credentialed
reader module never appears here -- its own safety test greps ``src/`` for
that name and allows exactly two hits (itself, and the one line in ``app.py``
that constructs it), and this file must never be a third. Everything
network-shaped -- HTTP, the per-host breaker, the SDK client -- lives in the
reader this module is handed. This file decides *which* contracts to ask
about, *how many requests* that costs against a 6-second cycle budget, and
*how to assemble* the answers into one :class:`~tbot.data.chain.ChainSnapshot`,
never *how* to ask.

**The reader is a duck type, not an import.** :class:`ChainReader` below is a
``typing.Protocol`` describing four methods -- ``snapshot`` (already built into
the credentialed reader), ``list_contracts``, ``stock_snapshot`` and
``breaker_reason`` -- and this module never imports a concrete class that
implements it. A fake built for a test and the real credentialed reader satisfy
the same shape without either knowing the other exists.
``docs/audit/DESIGN-webull-primary-chain.md`` section 6 calls this "the
reader protocol" and G1 implements it; this file is coded and tested against
a fake from the first line.

**Two tiers, because one request cannot cover a chain.** The venue caps a
request at 20 symbols (F2/F4 of the design), and the traded delta band alone is
hundreds of contracts. *Hot* is the tradeable band, asked every cycle, plus
every held position regardless of where its delta has drifted -- a position
already open must never go unquoted because its delta wandered out of the
scanning band. *Warm* is the wider research band, both legs of every strike
GEX needs, swept a handful of batches at a time -- whatever the hot band
leaves of the endpoint's rate limit -- so a full pass takes several cycles
rather than one that blows the budget (see :data:`WARM_REQUESTS_PER_CYCLE`).

**Every field in the assembled book comes from Webull alone.** "Never mix
sources inside one snapshot" -- no other provider's value is ever borrowed
into this book, and Webull is the only option source there is. A failed batch
leaves its contracts missing, not filled from anywhere else, and a hot
coverage below 90% throws the whole cycle away rather than shipping a half
book.

**Two facts this module treats as settled, and why.**

Webull stamps every row it answers with ``quote_time`` (that is the whole
reason this project reads it as a *primary* source rather than an overlay --
see the credentialed reader module's own docstring for the measurement; this
file does not cite that module by name, for the reason given above). That
stamp is a real, per-row measurement. The venue also *declares* a staleness
in minutes (``delay_minutes``: 15 on the free tier, 0 on a real-time
entitlement) -- metadata about an entitlement tier, but the design's own
section 10 (added the same day as this module and marked **"binding on
G1/G2"**) settles that it is evidence about staleness too, not something a
fresher-looking stamp gets to silently overrule: **N1, decided at WB-2 round
3, is the book's age is the WORSE of the measured median hot-row age and any
declared delay**, never the measured stamp alone. Design section 1's prose
describes the same worse-of choice as ``snapshot_ts = min(median quote_time,
ingest_ts - declared_delay_s)``; this module reaches the identical age
without rewriting ``snapshot_ts`` itself (:func:`WebullChainBuilder.
_worse_of_measured_and_declared` expresses the worse-of through
``publisher_stamped`` and ``assumed_delay_s`` instead -- the same two fields
every other source in ``chain.py`` already uses to compute ``data_age_s``),
so ``snapshot_ts`` stays the true measured stamp, never fabricated, for
every other reader of it: R9's per-row scoring, the spot-parity instant, and
this book's own log line. With no declared delay present the measured age
stands alone. When the two disagree by more than 60 seconds the cycle logs
it either way, win or lose. A declared number is a vendor's claim about
itself; a per-row stamp is an observation -- and N1's choice is that the
*worse* of a claim and an observation is what a risk system should carry,
the same conservative instinct this codebase already applied to the Cboe
file header (``chain.CBOE_DELAY_S``). The resulting book also carries an
explicit ``age_basis`` field (N2) stating in words which of the two actually
decided the final age, ``"measured_stamps"`` or ``"declared_delay"``, so a
reader is never left inferring that from the *size* of ``assumed_delay_s``
alone -- a small excess (the declared delay barely losing to a nearly-as-old
measured stamp) looks, from ``publisher_stamped`` alone, exactly like a book
that was never stamped at all and fell back to the full declared figure.

**The listing schema is asserted, not verified.** F9 in the design says
plainly "I have not read [Webull's OpenAPI market-data terms]", and the same is
true of the listing endpoint's exact field names -- there is no captured
payload for it anywhere in this tree, unlike the option snapshot row (the
credentialed reader module's own ``LIVE_ROW`` fixture). Four of the design's
section 1 fields --
``root_symbol``, ``def_type``, ``multiplier``, ``status`` -- are read from a
*raw* listing row exactly as named there. The fifth, ``expiration_date``, is
deliberately **not** read as a separate field: the contract's identity (root,
expiry, right, strike) always comes from its own OCC ``symbol`` field via
:func:`tbot.data.chain.parse_occ_symbol` -- the one parser every other
producer in this tree already agrees on -- rather than trusting a second,
differently-formatted date string for the same fact, one more thing to get
wrong against an unread schema. If the real listing payload names the other
four fields differently, :func:`_listing_kept` is the one place that changes.
"""

from __future__ import annotations

import collections
import concurrent.futures as cf
import contextlib
import datetime as dt
import fcntl
import json
import logging
import math
import os
import stat
import statistics
import tempfile
import time
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

from tbot.compute.greeks import bs_delta
from tbot.compute.parity import implied_spot
from tbot.compute.timeto import market_date, years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote, parse_occ_symbol
from tbot.data.chain_router import SourceNotDue
from tbot.data.quote import MAX_CLOCK_AHEAD_S

log = logging.getLogger(__name__)

__all__ = [
    "BUDGET_S",
    "CHAIN_CONCURRENCY",
    "CHAIN_RETRIES",
    "CHAIN_TIMING_RECORD",
    "COLD_IV",
    "COLD_SKEW_MARGIN_IV",
    "DELTA_CACHE_MAX_AGE_S",
    "HOT_MIN_COVERAGE",
    "LATE_WAKE_S",
    "LISTING_MAX_AGE_S",
    "LISTING_REQUESTS_PER_60S",
    "LONG_REQUEST_S",
    "MAX_STOCK_PRINT_REALTIME_AGE_S",
    "SLOW_READ_LINE_S",
    "SNAPSHOT_REQUESTS_PER_60S",
    "SOURCE_NAME",
    "STAMPED",
    "STAMPED_IN_THE_FUTURE",
    "STOCK_SNAPSHOT_REQUESTS_PER_60S",
    "SYMBOLS_PER_REQUEST",
    "UNSTAMPED",
    "WAKE_TICK_S",
    "WARM_CLEAN_MAX_PRE_WARM_S",
    "WARM_MAX_AGE_S",
    "WARM_PRIORITY_BATCHES",
    "WARM_PRIORITY_FALLBACK",
    "WARM_REQUESTS_FALLBACK",
    "WARM_REQUESTS_PER_CYCLE",
    "WATCH_NOISE_RESERVE",
    "WATCH_SCANS_REMEMBERED",
    "WATCH_UNKNOWN_SCAN_REQUESTS",
    "ChainReader",
    "HeldQuoteVerdict",
    "ListingRow",
    "SelectionBand",
    "StockPrint",
    "Universe",
    "VendorQuote",
    "WatchRefresh",
    "WebullChainBuilder",
    "judge_held_quote",
    "select_universe",
    "usable_quote_stamp",
    "watch_share",
]

SOURCE_NAME = "webull_chain"
"""Deliberately not the overlay's stored field-source id (see
:mod:`tbot.data.quote_overlay`): a primary book's source and an overlay's
source must stay two different words -- a per-contract record cannot tell
"the whole row" from "one field this vendor filled in" apart if both write
the same string."""

SYMBOLS_PER_REQUEST = 20
"""The venue's hard per-request cap, measured on the credentialed reader
module (HTTP 417 past 20). Requests are built to this size here, in the
builder, rather than trusted to the reader's own chunking -- see
:data:`BUDGET_S` for why."""

BUDGET_S = 10.0
"""Wall-clock seconds this builder may spend fetching in one cycle.

Checked *before* each request, never after -- the same rule
``chain_router.ChainRouter.fetch`` already applies to the router's own
deadline. A source that is asked and does not answer within its slice cannot
be made to stop mid-request, so the guard is on the *next* request, not the
one in flight.

**Raised from 9.0, 3 Nov 2026, after-close** (read-only diagnosis:
``docs/audit/research/webull-chain-timeout-2026-11-03.md``). The 9 s figure
was sized against a 21-batch hot band, measured 24 Sep 2026 (WB-2 verifier
round 4). By 3 Nov the hot band had grown to 25-27 batches (495-541 symbols
logged across the day) -- not a config change; `select_universe`'s own
`hot_max_dte` stayed at the default 45 days, so this is calendar drift (more
distinct weekly expiries fall inside a fixed 45-day window six weeks later).
At the venue's worst measured per-request latency (231ms, recorded next to
the credentialed reader's own request cap), 26-27 batches alone take about
6.0-6.2 s, leaving under 3 s of margin at the old 9.0 s budget against a
3.0 s read timeout (the credentialed reader's own pinned read timeout) --
margin thin enough that any single failure, or any per-batch latency a
little above the 231ms design figure, could exhaust the budget before the
sweep finishes.
10.0 s buys one more full second of room against exactly that -- real, bounded
by the cross-constant test below, but modest, not a guarantee that any given
cycle with a failure now clears the 90% floor.

**Not claimed: this is the fix for 3 Nov's degradation.** That day's 252
below-floor cycles were logged with only 28 explicit "snapshot failed"
timeouts between them (ruled out as the main driver: the option endpoint's
own breaker never opened -- zero "breaker open" lines that day, and
`BREAKER_THRESHOLD` is 3 -- and the rolling 60 s request limiter was never
exhausted either -- zero "rate limit spent" lines). Most of that day's
refusals (236 of 252) sat well under the 85% a single absorbed timeout would
explain, which this budget bump does nothing for. The remaining, unmeasured
possibility -- that real per-batch latency in production runs materially
above the 231ms design figure -- needs `scripts/measure_webull_chain.py
--cycles 30` run in-session (per its own documented usage), not a guess made
after close against stale logs that do not record successful-request timing.

Ten seconds is what the ingest arithmetic can still afford, not what the
request cap could use. The 60-per-60-s cap (:data:`SNAPSHOT_REQUESTS_PER_60S`)
is the binding limit on a fast cycle and this budget the binding one on a
slow cycle. The engine's ingest stage is 15 s (``Engine.ingest_deadline_s``)
and the news stage inside it may take 5 (``news_stage_deadline_s``): 10 + 5 =
15 leaves the news poll its turn with zero spare seconds -- the nominal sum,
not a hard wall. ``budget_left()`` is checked *before* each request and never
pre-empts one in flight (this docstring's own opening line): a request
dispatched one instant before the budget runs out can still cost its own
full read timeout, so the real worst case for one cycle's chain fetch is this
budget plus one such timeout, not the budget alone -- true at the old 9.0 s
figure too (worst case 12.0 s against a 9.0 s nominal), one second larger now
than before this change. This was never bounded by a test and still is not;
the router's own 12-second ``deadline_s`` -- the only fetcher's deadline now
that this is the sole option source -- does not catch it either, because that
check only skips a fetcher not yet called, and there is no second fetcher
left to skip. 10 stays under that ``deadline_s`` only nominally, by the same
margin as before. This is the ceiling, not a rounder number chosen for
convenience: 11 would leave the news poll short even nominally.
``test_the_chain_budget_left_no_time_for_news`` fails the build if either sum
is broken, which is how an unnoticed change here would surface before the
news poll started being dropped.
"""

CHAIN_CONCURRENCY = 6
"""How many option-snapshot requests one :meth:`WebullChainBuilder._ask` call keeps in flight
at once (LEARNING-LOOP R4, 17 Nov 2026).

**Why.** Since 10 Nov the live chain refused 79 to 92 percent of the in-session minutes. A
cycle has 15 to 19 batches of :data:`SYMBOLS_PER_REQUEST`, the batches went one after another,
a batch took 0.6 to 0.7 s and a read timeout took 3.0 s, and the cycle's budget is
:data:`BUDGET_S` (10 s). The loop ran out of time before it asked the whole hot band: the log's
"c of the selected symbols were actually dispatched" had c at 60 to 200 of about 365. With 6 in
flight, 19 batches at 0.8 s need about 3 s, not 15.

**3 became 6 at 15:41 ET the same day.** The operator, buying Webull's Premium plan, wrote at
15:41 ET "I'll get you the premium with that. Maybe you can hit multiple times and get most of the
things right." (see :data:`SNAPSHOT_REQUESTS_PER_60S`, raised from 60 to 240 by the same words;
an earlier version of this note said "15:25 ET", which was wrong). The first design was 3 in flight
and one retry.

**What it does.** The dispatcher (the thread that runs ``_ask``) sends the batches in their
existing order, up to this many at a time, each on a worker thread. The dispatcher alone checks
the budget, checks and records in the rate limiter, and counts each outcome toward the reader's
breaker, IN SEND ORDER. A worker only sends one request. A batch that came back with nothing
because it TIMED OUT is asked again, up to :data:`CHAIN_RETRIES` times, after every fresh batch
has gone, each retry counted in the window like any request, and only while the budget, the
window, ``request_cap`` and the breaker allow. Nothing new is sent once the window is spent or
the breaker is open. The book is assembled in batch order, so the same answers give the same
book as one request at a time.

**The wait is bounded.** A request is dispatched only while ``budget_left() > 0``, checked
right before it leaves and after any wait for a free lane. Every request ends by its own read
timeout. So the call returns at most one request's worst case after the last dispatch, the
same bound as before (the budget plus one timeout); requests in flight overlap, their times do
not add.

**Rollback.** R4 is removed completely: a fast-forward of the live branch to the prepared revert
branch ``ll/r4-rollback`` (it takes back every R4 commit, the caps included), then a restart. The
command and its conditions: ``docs/PLAN-2026-11-17-NIGHT-REVIEW-AND-NEXT.md`` section 5.3. It is
NOT "set this constant to 1": at 1, ``_ask`` is the old loop (one request at a time, on the loop's
own thread, no pool and no retry; tests run at 1 unless they ask), but the pool code, the breaker
lock, the reader's two new calls, the two log lines and the 240 caps stay in the build.

**Not locked to paper in code.** The operator authorised R4 on a paper account; nothing enforces
it. This is a module-level constant, not a config dial: no settings-table row, no ``TBOT_*``
variable, and nothing in ``enforce_profile``, ``PROD_PINNED`` or ``PROD_CEILINGS`` reads it, like
:data:`SNAPSHOT_REQUESTS_PER_60S`. A prod profile or a real-money venue's credentials would run the
6 exactly as paper does. The builder's ``concurrency`` argument overrides it per builder (a whole
number from 1 to 8; anything else is refused with a reason, never moved into range).

**Not claimed:** that it restores 90 percent hot coverage. Nothing here has run against the
vendor from more than one thread; the 3 s timeouts cluster in life and the model assumes they
do not; the vendor may queue or throttle parallel requests on one key. The measurement is the
next session, by the data-quality monitor. The window is :data:`SNAPSHOT_REQUESTS_PER_60S`
(240 a minute, 80 percent of 300), and a 429 still opens the breaker for 900 s.
"""

CHAIN_RETRIES = 2
"""How many times a batch whose request TIMED OUT and returned nothing is asked again (LEARNING-
LOOP R4; 2 from 15:41 ET on 17 Nov 2026, the first design was 1). Each retry is a request: it is
counted in the window and the cycle's counters, and goes only while the budget, the window,
``request_cap`` and the breaker allow. No other failure is retried. Retries run only when
:data:`CHAIN_CONCURRENCY` is above 1; at 1 the old loop runs and asks nothing twice. The worst
cycle sends 19 hot batches and 2 retries of each, 57 requests, inside :data:`SNAPSHOT_REQUESTS_
PER_60S`. The rollback is R4's complete removal (see :data:`CHAIN_CONCURRENCY`), not this
constant; 0 keeps the pool and drops the retries. A module constant with no settings row and no
prod pin, so NOT locked to paper in code, like :data:`CHAIN_CONCURRENCY`."""

_MAX_CHAIN_CONCURRENCY = 8
"""The most requests a builder may keep in flight. A value above it is refused. More than a
handful in flight is outside anything R4 was reasoned for, whatever the window allows."""

CHAIN_TIMING_RECORD = True
"""Record the chain read's timing, and nothing else (F-N4 step 1, 21 Nov 2026).

**Named after what nobody could say.** On 18 Nov 2026 at 15:03 ET one read took 103.9 s and stopped the
loop for 118 s with no line from any thread. Three requests of nine failed in the same second, which
fits a paused process and fits a resolver that recovered. No per-request time exists. The record is
one INFO line a read (``webull_chain: snapshot timing: ...``): the read seconds, the pool seconds,
the per-request seconds, the slowest request, and the WAKE LAG -- the dispatcher's blocking wait is
cut into :data:`WAKE_TICK_S` slices, and a slice that returns late means no thread of this process
ran for about that long (the wall clock column tells a sleep from a pause).

**It sends no request, changes no decision and edits no existing line.** The recorder is a proxy
around the lanes whose every call returns what the wrapped call returned; its own bookkeeping sits
inside ``try/except``. The sliced wait returns the set the plain wait returns. ``False`` is the plain
code: no proxy, no line, ``cf.wait`` called once with no timeout, as R4 wrote it (it is also the
rollback, with a restart). A module constant, not a settings row: not locked to paper in code.

**Not claimed:** that it bounds any read (nothing does); that one night shows a hang (the log has
one in about four sessions); that a pause outside the pool wait is seen (the listing, the stock print,
the bars step and the held read are not covered).
"""

WAKE_TICK_S = 1.0
"""How long one slice of the dispatcher's wait is (see :data:`CHAIN_TIMING_RECORD`). ``None`` or 0 is
the plain wait."""

LATE_WAKE_S = 1.5
"""A slice that returns more than this many seconds later than its tick is a LATE WAKE: counted, and
written as one WARNING at once. The measured lag is the pause less up to one tick."""

LONG_REQUEST_S = 5.0
"""One request's worst case on paper (2 s connect + 3 s read): the line counts requests over it."""

SLOW_READ_LINE_S = 15.0
"""A read with no option request is still written when it took longer than this (the engine's own
"ingest over budget" line says only the total)."""

_MAX_CHAIN_RETRIES = 4
"""The most retries a builder may be given per batch. A value above it is refused."""

_RATE_LIMIT_KIND = "rate_limit"
"""The ``kind`` the reader gives a request the venue answered with HTTP 429. This module may not import
the credentialed reader, so it keeps its own copy of the word; ``tests/test_webull_chain_rate_limit_stop.py``
fails the build if the copy and the reader's own constant ever differ. Read by :meth:`WebullChainBuilder.
_ask_parallel`: a finished request of this kind stops every further send of that call (item 13, 18 Nov 2026)."""

HOT_MIN_COVERAGE = 0.90
"""Below this fraction of the hot band answered, the cycle is refused outright
rather than shipped as a partial book. A half-answered hot band is not "the
chain minus some rows" -- the missing rows are exactly the ones a slow or
struggling venue is least able to answer, which is not a random sample."""

WARM_REQUESTS_PER_CYCLE = 9
"""The most warm batches (of :data:`SYMBOLS_PER_REQUEST`) asked on a CLEAN read, stalest first
(**R1 step 1, 26 Nov 2026: 9, it was 6**). A ceiling, not a rate: warm gets only what the hot band leaves
of :data:`SNAPSHOT_REQUESTS_PER_60S` and of the read's budget. A read is CLEAN when every option-snapshot
request it sent before the warm pass (the cold probe and the hot band, retries included) was answered
and the builder read each outcome (no timeout, connection error, server error, unclassified failure, 429 or worker
that raised; at least one outcome read), the stock print and the listing page, if asked, came back, no 429 has been
seen by this process (fix round 1), and the read has not used more than :data:`WARM_CLEAN_MAX_PRE_WARM_S` before the warm pass.
On any other read the warm pass is :data:`WARM_REQUESTS_FALLBACK` batches, split
:data:`WARM_PRIORITY_FALLBACK` to the window, exactly as before step 1 (a slow day's limit is the
vendor, not the cap, and more requests there go into a host that is failing). **Rollback, ONE edit (fix round 1,
26 Nov 2026):** this one number back to 6, then a restart. :data:`WARM_PRIORITY_BATCHES` may stay at 7: a cap that is
not above :data:`WARM_REQUESTS_FALLBACK` means step 1 is off, the builder says so once at INFO when it is made, and every read
asks today's 6 and 4 (the code of 25 Nov). The first build bounded the share by the cap and raised ``ValueError`` at
boot for that one edit. A pair that does not fit in any other way (a share above the cap, a value that is not a whole number)
is said once at WARNING and the fallback counts are used. Module-level, not a config dial: no settings row, no ``TBOT_*``
variable, and not locked to paper in code. History: at 582 measured warm contracts (F4) the warm tier is 30 batches --
about five cycles at six. Under the sandbox figure of 24 a 60 s window, a 21-batch hot band left 3, so the same
sweep took about ten cycles (WB-2 verifier round 4 measured 21 hot + 3 warm in steady state on the
fixture); at 60 it left 39 and the six-batch ceiling still bound."""

WARM_REQUESTS_FALLBACK = 6
"""The warm batches a read asks when it is NOT known to be clean (**R1 step 1, 26 Nov 2026**): an option request
failed before the warm pass, or an outcome could not be read (the one-at-a-time path, a reader without the
ordered calls, a replaced ``_ask``). Today's 6 exactly: the count of every read before step 1. Never above
:data:`WARM_REQUESTS_PER_CYCLE` (the smaller of the two applies, so a rollback of that constant to 6 leaves
both equal). Unknown is not clean."""

WARM_PRIORITY_FALLBACK = 4
"""Of the :data:`WARM_REQUESTS_FALLBACK` batches, how many go to the priority window on a read that is not
known to be clean: today's 4/2 of the 20 Nov 2026 build (N5), **never 5/1**. The priority share is an absolute
number of batches, not a fraction of the cap: scaled from 7 of 9, six batches would split 5/1 and quietly move
the old split (the review brief of step 1, section 6.2)."""

WARM_CLEAN_MAX_PRE_WARM_S = 4.0
"""The most seconds a read may have used BEFORE its warm pass and still get the clean counts (**R1 step 1, fix round 1, 26 Nov 2026**).
The guard counted failed requests only, and a read whose answers were all slow but all arrived paid a whole extra round for the 3
extra batches (25 Nov 2026, 09:58 to 10:32 ET: 35 reads, none with a failed request, read time median 5.3 s and at most 16.6 s; the review's
model: the extras add up to 4.7 s on such a read, 0.2 s on a fast one). A read that has used more than this (the clock of the builder, from the start of the read to the
moment the warm pass is decided, the listing, the stock print and the probe included) keeps :data:`WARM_REQUESTS_FALLBACK` and
:data:`WARM_PRIORITY_FALLBACK`, and the record says ``slow_read``. **Where 4.0 comes from:** the bot's log of 24 and 25 Nov 2026 (the two normal days,
388 and 389 reads): read time p50 1.65 and 1.70 s, p90 3.5 and 4.7 s; the time before the warm pass, estimated as the read less the
warm round (the log has no time for the hot pass alone), was over 4.0 s on 1.5 to 3.9 percent (24 Nov) and 7.5 to 10.8 percent (25 Nov) of the reads, and over
3.0 s on 3.6 to 13.7 and 12.1 to 19.8 percent: 3.0 would hold back the step on too many normal reads, 4.0 is 40 percent of the 10 s budget. A read at
exactly this number is clean (the test is ``>``). **Rollback of this gate alone:** a very large number (the gate never fires). Module-level: no
settings row, no ``TBOT_*`` variable, not locked to paper in code."""

_BUILTIN_WARM_FALLBACK = (6, 4)
"""Today's warm counts (the batches, and how many are for the priority window), kept as a literal that no module constant can change: the builder
uses it when :data:`WARM_REQUESTS_FALLBACK` or :data:`WARM_PRIORITY_FALLBACK` is not a usable pair (fix round 1, SF1)."""

WARM_PRIORITY_BATCHES = 7
"""Of the :data:`WARM_REQUESTS_PER_CYCLE` (9) warm batches a CLEAN read may ask, how many are RESERVED for the
priority class of the warm tier (item 9b, 18 Nov 2026): the contracts a caller's own window names, today
``long_term``'s pick window (:class:`SelectionBand` ``priority_*``). The other two go to the rest of the
warm tier. Both classes are still asked stalest first, an empty class gives its slots to the other, and the
total never exceeds the warm cap.

**7 since R1 step 1 (26 Nov 2026), on a clean read only.** The priority share goes from 4 to 7 and the cap from 6 to 9;
the rest keeps its two batches. A read that is not clean asks :data:`WARM_PRIORITY_FALLBACK` (4) of
:data:`WARM_REQUESTS_FALLBACK` (6) as before. Why: on a normal day (24 and 25 Nov) the window (``long_term``'s 14 to 90 days, which in the warm tier
is 22 days out and more, ``abs(delta)`` 0.08 to 0.65, a last cached ask up to $12.50) is more than four batches of 20 once the
dear contracts are moved out of it, so it was read every second read and 40 to 47 percent of its rows in the recorded
book were a copy from the read before
(``docs/audit/research/more-tesla-data-2026-11-26.md``, sections 4 and 7). Seven batches (140 symbols) cover it each read.
**Rollback:** :data:`WARM_REQUESTS_PER_CYCLE` back to 6 is the one edit (then a restart); this number may stay.
**Not claimed: that it lowers the age of the rows a trade reads** (the picker's quote was already 3 to 5 s old at the median);
it is aimed at the learning record, and the live figure is the first session's ``warm counts`` and ``warm priority`` lines.

**4 since the 20 Nov 2026 build (N5), 3 before.** Item 9b shipped 3/3 on 18 Nov and named 4/2 as the
fallback (R3's advice: change this one number). Measured on 19 Nov (09:31 to 10:49, 70 ``warm priority``
lines): the median of the per-read 90th percentile of the window's age by the vendor stamp was 487 s (367 s
before 10:06, 605 s after), against R9's 300 s; the ``fetched p90`` followed it within 10 s, so the cause is the
rotation and not a vendor stamp that stopped moving; and 42 percent of the reads after 10:06 asked no priority
symbol at all, because the hot band took the whole 10 s budget before the warm pass. The brief's model
(``docs/audit/research/chain-read-deadline-and-warm-split-2026-11-19.md`` section 4.3; calibrated at 3/3: 360 s
against 367 s measured, 645 s against 605 s) puts the window's 90th percentile at about 265 s at 4/2 when
every read asks the warm tier, and about 480 s when only 58 percent do. **Not claimed: that 4/2 clears 300 s.**
It is expected to help, not to clear 300 s in the minutes the hot band takes the budget (the binding input is
the share of reads that reach the warm pass, which no split changes). **The price:** the rest class (about 724
symbols: wings and GEX strikes) is swept 40 a read instead of 60, so the model holds about 62 to 36 percent of it
inside the 15 minute retention (:data:`WARM_MAX_AGE_S`) against 77 to 54 percent at 3/3. A row the cache dropped
is a missing strike, not a stale one. **What reads the warm rows** (traced 18 Nov 2026): GEX
(``gex.priced_rows``) takes each row's own implied volatility, strike, side, expiry and the T-1 open interest
and recomputes gamma at the book's spot; the volatility surface (``repricer.build_surface``) takes each row's
implied volatility and moneyness; neither reads the quote stamp or filters on age, and the builder's own
at-the-money volatility per expiry is a median over the cached rows within 10 percent of spot. **Rollback:** this
one number back to 3, then a restart (two pinned tests move with it). Module-level, not a config dial, and not
locked to paper in code (a prod profile pins ``long_term_enabled`` off, so the priority window is empty there,
but nothing here reads the profile)."""

WARM_MAX_AGE_S = 900.0
"""A warm row is dropped from the cache once we have held it this long,
measured from when WE fetched it, never from the vendor's own ``quote_time``
(F2.1, architect decision 2026-09-24 -- see :meth:`WebullChainBuilder.
_prune_warm_cache`). Fifteen minutes: long enough that one missed sweep does
not empty the wing, short enough that a genuinely stalled sweep stops
contributing to GEX rather than reporting a week-old wing as this cycle's.
A dropped row is never shown younger than it is either way: the row a
caller reads still carries its true vendor stamp via :func:`_stamped`,
which this constant's retention decision never touches."""

SNAPSHOT_REQUESTS_PER_60S = 240
"""Requests to the option-SNAPSHOT endpoint permitted in any rolling
60-second window, hot and warm combined.

**Raised from 60 to 240, 17 Nov 2026, words written at 15:41 ET, by operator decision,
authorised on a paper account (LEARNING-LOOP R4).** The operator, told the limits (this
code's own cap of 60 a minute from his 27/28 Oct instruction, 300 on his current plan, 1,500
on Premium) and asked at 15:29 ET whether to raise the cap step by step (60, then 120, then
300), wrote at 15:41 ET: "I'll get you the premium with that. Maybe you can hit multiple
times and get most of the things right." (an earlier version of this note said "about 15:25
ET", which was wrong). 240 is 80 percent of Webull's documented production limit of 300 per
60 s per endpoint for the Non-Display tier, raised on 17 Oct 2026
(https://developer.webull.com/apis/docs/changelog/), reached in one step, not 120 first.
**Evidence added, 17 Nov 2026, 17:04 ET:** the operator's own Webull rate-limit page shows
1,500 requests a minute for option snapshots and for the option contract list. **The cap stays
240 anyway.** This is the FIRST step; the next step needs a measured day with no 429 (the
data-quality monitor reads it from the bot's own log) and the operator's word. **Rollback:** R4
is removed completely by a fast-forward of the live branch to the prepared revert branch
``ll/r4-rollback`` (caps included: they go back to 60, the 27/28 Oct state described below; 48
is the state before it), then a restart; setting this constant back to 60 by hand would leave
the rest of R4 in. It is a module-level constant: no settings-table row, no ``TBOT_*`` variable
and no prod pin, so it is NOT locked to paper in code and a real-money venue's credentials
would inherit the 240 unless this is revisited. **The risk is
the same one, only further from zero:** a 429 opens the reader's breaker for
900 s, a quarter hour with no option book and every held position unpriced; with
:data:`CHAIN_CONCURRENCY` requests in flight and retries, the cap is a ceiling the
scan can now reach in seconds, and a second process on the key (a restart's
outgoing process, a blue-green candidate) still sums past it. Nothing here has run
against the vendor at this rate.

What follows is the 27/28 Oct 2026 text, kept as the history of the decision it
records; where it says 60 or 48, read "the value at that date".

The earlier statement of the figure: Webull's confirmed production limit
is 60 per 60 s per ``app_key`` per endpoint
(``docs/audit/webull-rate-limits-2026-09-27.md``, quoting the vendor's rate
limit page; 30 in sandbox).

**Set to the full confirmed 60, with no margin left below it, by operator
decision (27/28 Oct 2026).** The operator's own message was terse and
typo-laden -- "puy 60 hitd prt min as max" -- read in good faith as "put 60
hits per min as max": the rate-limit figure he had said earlier he would
supply ("I will give you rate limit... once I give you you can start on
it"). This constant held 48 (80% of the confirmed 60 -- the same margin the
sandbox-sized 24-of-30 kept) from WO-E (commit ``e5053c1``) until this
decision; the 80%-margin framing is retired, not extended, by his explicit
instruction to use the full number, "60 as max".

**Not claimed: this is free of risk.** The 12 requests of margin below 60
that the previous value kept existed to cover exactly what is now
unguarded: the vendor not saying whether its window is rolling or fixed, any
request that lands later than the instant it was counted at, and -- the
category of risk :class:`_RollingRequestLimiter`'s own docstring reasons
about, and that ``docs/audit/WEBULL-ARMING-READINESS-2026-09-25.md`` item
N11 reasoned about for the live reader and the measurement tool specifically
-- a second concurrent caller on the same ``app_key`` and endpoint (a
restart's old process still finishing, a blue-green candidate, a stray
second reader) landing inside this process's own count. N11's own arithmetic
only came out "under the production 60" because both sides of that overlap
were bounded by the then-current, far smaller cap (24); at today's 60, with
zero margin, the same overlap is unguarded -- any such overlap, any clock
skew between this process and the vendor's own window, or the window being
fixed rather than rolling, can now trip a 429 with no slack at all. A 429
opens the reader's breaker for 900 s (the credentialed reader's
``BREAKER_COOLDOWN_S``): a quarter hour with no option book and every held
position unpriced. (Design D4 recommended 120 s; that was never
implemented.) Only a 429, and any failure that is not purely a timeout,
still costs the full 900 s: since group O-B a run made ONLY of read or
connect timeouts waits 30 s, doubling to the same 900 s cap, and then sends a
single probe, so three slow reads at the open (1 Oct 2026, 09:30:09-:13) no
longer blind the chain for sixteen minutes; the probes stay far inside this cap
(``tests/test_the_open_time_breaker.py``).

This applies to both rate-capped option endpoints: this constant (the
option-SNAPSHOT endpoint) and :data:`LISTING_REQUESTS_PER_60S` (the
option-contract-LIST endpoint) -- tracked in separate ledgers, raised to the
same full 60 by the same decision.

So this cap is meant to stay under the limit, not merely to survive tripping
it; the breaker is a second line of defence, not a plan -- and at 60, with no
margin, that second line is all that is left once the first is spent.

Measured on 2026-09-28 at the previous figure of 24: every in-session cycle
logged "rolling 60s rate limit spent; 2-3 of 6 batches left unasked".

Overridable per :class:`WebullChainBuilder`'s constructor, exactly like
:data:`BUDGET_S` and :data:`HOT_MIN_COVERAGE`; this module reads no config
file itself, staying usable against a fixture with no application wired up
at all, the same reason :data:`COLD_IV`'s docstring gives.

Checked hot batch by hot batch, then warm batch by warm batch, in the same
call order :meth:`WebullChainBuilder._fetch_uncached` already asks them in --
so the hot band, asked first every cycle, always gets first claim on
whatever this window allows, and warm gets only what is left, never the
other way around.

**Rollback.** This is a module-level constant, not a config dial: no
settings-table row and no ``TBOT_*`` environment variable is involved. To
roll back, set this constant and :data:`LISTING_REQUESTS_PER_60S` back to 48
in this file (``src/tbot/data/webull_chain.py``) and restart; there is no row
to clear and nothing a ``config_sync`` run touches. Evidence trail:
``docs/audit/webull-rate-limits-2026-09-27.md`` (the confirmed vendor figures)
and commit ``e5053c1`` ("WO-E: production request cap (48/60s)...", the
commit that first set 48)."""

STOCK_SNAPSHOT_REQUESTS_PER_60S = 30
"""Requests to the STOCK-snapshot endpoint the held-position watch may send in any rolling 60 s
(HELD-WATCH-A), tracked in its own ledger file beside the option one.

The endpoint is separate and has its own confirmed 60 per 60 s per ``app_key``. The scan's own
once-a-cycle print does not pass through any limiter and so is not in this ledger; 30 is half the
vendor's figure, which leaves that print, a second process on the key, and the watch's own twelve a
minute (its ceiling) inside it with room to spare."""

WATCH_NOISE_RESERVE = 8
"""Requests of the option window the held-position watch leaves free beyond the scan's own
(HELD-WATCH-A): the overlap of one cycle's tail with the next one's head, which the design note
measured at about 14 at the 99th percentile and 8 comfortably covers once the warm sweep yields."""

WATCH_SCANS_REMEMBERED = 3
"""How many of the scan's last request counts the watch's reservation reads the LARGEST of. One
short cycle (a breaker, a timeout, a cut batch) says little about what the next full one will ask,
so a single small count must not open the door to the watch."""

WATCH_UNKNOWN_SCAN_REQUESTS = 40
"""The scan's own request count the held read assumes while no scan has asked yet, with ``held_read_keep_trying`` ON
(HELD-READ-EVERY-5S, 22 Nov 2026). After a restart the count is unknown, and the idle-gap watch skipped every tick
until a scan had asked ("the watch is not asked to guess"). Now it assumes the scan's measured worst case, about 40
requests (27 median, 33 at the 99th percentile on 20 Nov), so the watch's share is still sized from what the scan needs
and the held read does not wait for a scan. With the flag OFF the watch skips, as before."""

LISTING_REQUESTS_PER_60S = 240
"""The same cap, tracked independently, for the option-contract-LIST
endpoint. Raised from 60 to 240 on 17 Nov 2026 by the same operator decision that
raised :data:`SNAPSHOT_REQUESTS_PER_60S` (see that constant's own docstring for his
words, the 300-per-endpoint production limit it is 80 percent of, the risk, the
fact that this is the first step, the 17:04 ET page that shows 1,500 a minute for this
endpoint while the cap stays 240, and the rollback, R4's complete removal; both
constants move together). The text below is the 27/28 Oct 2026 record, kept as
history: it was confirmed 60 per 60 s in production then, and was raised to the full
confirmed 60 by the operator decision (27/28 Oct 2026) that first raised
:data:`SNAPSHOT_REQUESTS_PER_60S`, with the same margin removed -- see
that constant's own docstring for the operator's words, the risk this drops,
and the rollback (both constants move together). Webull limits each endpoint
separately (design section 10), so a busy cold listing page-through must
never spend the snapshot endpoint's budget, and a snapshot-heavy cycle must
never starve a listing refresh of its own allowance -- and a listing that
pages hundreds of times (a runaway cursor, a corrupt response) is capped
exactly like every other endpoint rather than trusted to the wall-clock
budget alone."""

LISTING_MAX_AGE_S = 4 * 3600.0
"""A persisted listing this old, even on today's market date, is not reused
without a refresh. Four hours: long enough that a restart mid-session does not
pay for a full re-page, short enough that a listing loaded before the open
does not go the whole session without seeing a contract added intraday."""

DELTA_CACHE_MAX_AGE_S = 600.0
"""A contract's last observed delta is trusted for universe selection only
this fresh (ten minutes, per the design's section 1), measured from when WE
fetched the answer that observed it -- never from the vendor's own
``quote_time`` (F2.1, architect decision 2026-09-24: retention is by
arrival, see :meth:`WebullChainBuilder._learn_deltas`). Older than this, the
selection falls back to a Black-Scholes estimate rather than trusting a delta
that predates the current market by an unknown, possibly large move.
:func:`_estimate_delta`'s ``max_age_s`` parameter lets a caller that wants
the best-ever-observed delta regardless of freshness -- :meth:`WebullChainBuilder.
_tradeable_band`, for the coverage figure -- pass ``None`` instead."""

_WARM_LISTING_PAGES_PER_CYCLE = 2
"""Pages of a listing refresh fetched per cycle while an older listing keeps
serving requests. Small on purpose: a warm refresh must never compete with the
hot band for the cycle's budget."""

MAX_STOCK_PRINT_REALTIME_AGE_S = 30.0
"""How old the stock print's own stamp may be, in seconds, and still be labelled real-time (``ChainSnapshot.underlying_realtime``).

True at or under this age, False past it, None when the vendor sent no usable stamp. That label sets ``correction_available``, so it decides
whether a held mark may be corrected toward the book's own print; the number is the exits' 30-second bound for a fresh quote.

History: this module used to import the number as ``MAX_PYTH_STAMP_AGE_S`` from ``tbot.data.spot``, where it was the age bound of a Pyth
price (measured 14 Sep 2026: p50 0.56 s, max 1.09 s, so 30 s is about 27 times the worst reading seen). The Pyth source was removed on
26 Nov 2026 (P1). The value did not change and is kept here under a name of its own, so removing the source did not move the label
(``tests/test_pyth_is_gone.py`` pins the label at 30.0 s and at 30.001 s)."""

_AGE_CONTRADICTION_S = 60.0
"""A measured stamp age and a declared delay further apart than this are a
contradiction the cycle logs, whichever of the two wins (design section 1)."""

_SPOT_PAIRING_MAX_AGE_S = 60.0
"""When parity refuses, the stock print may be the book's spot only when the
hot book AND the print are each at most this old (design section 1, "stock
price only when the book's median age <= 60 s"; the print's own age is the
same rule from the other side)."""

_PRIOR_SPOT_MAX_AGE_S = 300.0
"""How old the previous book's spot may be and still steer SELECTION when
this cycle's stock snapshot fails (design section 1, "under 5 min old"). It
never reaches a book."""

COLD_IV = 0.76
"""The volatility used to estimate delta when nothing else is known -- no
cached vendor delta and no median at-the-money IV from a prior cycle.

**Measured, not assumed**, against the captured 2026-09-03 Cboe book
(``tests/fixtures/tsla_chain_20260903.json.gz``), the same book the design's
F2-F4 facts are measured against. Holding the reference spot and the delta
band fixed and sweeping the assumed volatility from 0.30 to 1.20 in the
selection formula :func:`_estimate_delta` uses, 0.75 leaves one contract of
the fixture's 350-contract trade band (``TSLA260904C00400000``, a same-week
expiry whose delta is most sensitive to the volatility guess) outside the
selected hot band; 0.76 is the first two-decimal step that covers all 350.
``tests/test_webull_chain_builder.py::test_contracts_the_account_can_buy_were_left_out_of_the_quoted_band``
reproduces the sweep's boundary directly: 0.76 must cover the trade band and
0.75 must not, so a change to this constant that drifts back below the
measured floor fails the build rather than silently narrowing the cold-start
band.

This is a single day's book (n=1) on one underlying and is stated as such --
the same caution the design gives every other n=1 figure. It matters only for
the rare case this module has no better information at all: the very first
cycle after a restart, before any vendor delta or vendor IV has ever been
observed.
"""

COLD_SKEW_MARGIN_IV = 0.04
"""Added to a *learned* at-the-money IV before it estimates any other
contract's delta -- never added to the flat :data:`COLD_IV` fallback, which
stays a fit in its own right.

**Why a learned ATM figure needs a margin at all.** This underlying's
volatility skews with moneyness: the wings trade at a higher implied vol than
the at-the-money strike, so a Black-Scholes delta estimated from the bare ATM
figure alone systematically UNDERSTATES a wing's true delta and drops it out
of the hot band -- exactly the "rank only what you can buy" mistake
(CLAUDE.md), reached from the direction of a cold-start estimate rather than a
post-ranking filter.

**Measured, the same way as** :data:`COLD_IV`, **against the same captured
2026-09-03 book** (``tests/fixtures/tsla_chain_20260903.json.gz``, design
section 5.2): probing the at-the-money call and put per expiry and using that
expiry's own IV with no margin at all covers 364 of the 350-contract trade
band's needs but still leaves 11 tradeable contracts unselected, to the skew
above; +0.04 is the smallest 0.01 step, swept from 0.00, that covers all 350.
``tests/test_webull_chain_cold_start.py::
test_the_cold_probe_left_tradeable_contracts_out_of_the_band`` reproduces that
boundary directly, so a change to this margin that drifts back toward 0.00
fails the build rather than silently reopening the same 11-contract gap.

This is a single day's book (n=1) and is stated as such, the same caution
:data:`COLD_IV`'s own docstring gives.
"""


_LEDGER_MAX_FUTURE_S = 120.0
"""How far ahead of the asking instant a ledger entry may be stamped and still
count. A request dispatched late in a cycle is stamped up to :data:`BUDGET_S`
after the cycle's ``now``; anything past this is a clock that stepped, not a
request, and is ignored rather than held against the window."""

_LEDGER_RETENTION_S = 60.0 + _LEDGER_MAX_FUTURE_S
"""How long an entry stays in the ledger file and in memory, by the pruning
process's own clock. The COUNT still uses the 60 s window; this is only how
long a send is kept so that a writer whose clock runs up to
:data:`_LEDGER_MAX_FUTURE_S` ahead cannot prune it while a slower clock (and
the vendor) still count it."""

_LEDGER_FAR_FUTURE_S = 86400.0
"""An entry stamped further ahead than this is junk and is never kept."""

_LEDGER_BLIND_WINDOW_S = 60.0
"""How long a limiter that has NEVER read the ledger and finds it unreadable treats the
window as full. It is the vendor's own window: another writer's sends, which this process
cannot see, can all have been made inside the last 60 s. Spent once per process, until
one read succeeds (see :class:`_RollingRequestLimiter`)."""

RATE_LEDGER_ENV = "TBOT_CHAIN_RATE_DIR"
"""Names the directory holding the shared request ledger. Read at builder
construction; the default is ``~/.trading-bot/webull-rate``."""


def _default_rate_ledger_dir() -> Path | None:
    """Where the per-key request ledger lives when the caller names no place.

    Deliberately not under the bot's data directory: a blue-green candidate
    boots with its own, and the window it must respect is the live bot's.
    Returns ``None`` (in-memory counting only) when no home can be found --
    construction is on the boot path and must not raise."""
    env = os.environ.get(RATE_LEDGER_ENV)
    if env:
        return Path(env)
    try:
        return Path.home() / ".trading-bot" / "webull-rate"
    except (RuntimeError, KeyError):
        return None


class _RollingRequestLimiter:
    """Caps requests to ONE Webull endpoint at N per rolling 60-second window.

    Design section 10: Webull limits "per app_key per endpoint per 60 s", not
    per cycle and not per process lifetime -- a limiter keyed to "this cycle"
    would let a burst of short cycles blow straight through it. Honoured by
    NOT ASKING, never by sleeping (CLAUDE.md, "honour a crawl delay by not
    asking, never by waiting" -- the same rule for the same reason: a
    ``time.sleep`` here would stall the whole trading loop, not just this
    source). A caller whose window is exhausted gets ``0`` back and must
    leave the rest for a later cycle or a later window, exactly like
    :data:`BUDGET_S`'s own "checked before each request, never after".

    Keyed off each call's own ``now`` -- the cycle's wall-clock instant, the
    same one :meth:`WebullChainBuilder.fetch` is handed -- rather than the
    :data:`BUDGET_S` monotonic clock -- but callers pass the instant a request
    is actually dispatched (:meth:`WebullChainBuilder._dispatch_instant`: the
    cycle's ``now`` plus the seconds this cycle has spent), not the cycle's
    ``now`` itself. With a 9-second budget a request can leave 9 seconds after
    the ``now`` it was counted at, and 60 late requests counted at the cycle
    start would be forgotten 9 seconds early: the next cycle would see an empty
    window while the vendor's still held them.

    **The window is the vendor's, so it is shared by every process on the
    key.** Webull counts per ``app_key``, not per process. A restart (launchd
    brings a crashed bot back within seconds) or a blue-green candidate booted
    beside the running bot each start with an empty in-memory list, and at a
    cap of 60 (the operator's 27/28 Oct 2026 decision, no margin left below
    the vendor's own ceiling -- see :data:`SNAPSHOT_REQUESTS_PER_60S`) two
    such lists sum past 60 the moment either one is near its own full window:
    the second process's cold first cycle (about 28 requests) lands on top of
    the first one's steady 27-60, and at the previous cap of 48 that overlap
    still had 12 requests of room; at 60 it has none. A
    429 then opens the reader's breaker for 900 s, which is a quarter hour with
    no option book. So every send is also written to a small ledger file, in a
    directory that does NOT depend on the bot's data directory (a candidate
    boots with its own), and every ``remaining`` re-reads it: a second process
    sees what the first one spent.

    **The one hard requirement: this process never exceeds its own cap, in
    any state of any file.** Two collections are kept and never confused.
    ``_own`` is every send THIS process made; nothing a file holds can remove
    an entry from it, only the entry's own age. ``_foreign`` is the sends of
    other writers that the ledger showed us; the ledger tags each entry with
    its writer, so our own sends read back from the file are skipped rather
    than counted twice, and a foreign entry, once seen, stays counted until it
    ages out whatever the file later says (another writer's clock may have
    pruned it from the file; the vendor has not forgotten it). Memory and file
    are pruned by AGE, whoever wrote an entry, but only of entries older than
    the window plus the clock-skew allowance (:data:`_LEDGER_RETENTION_S`), so
    a writer whose clock runs ahead cannot remove a send the slower clock
    still counts, and never of entries that merely look like the future to the
    writer. The count is ``own + foreign``. The
    failure this replaced: the file REPLACED memory on every read, so a ledger
    that could be read but not written (a full disk, a read-only directory)
    made every send forgettable, and a second writer with an older clock
    pruned the first one's sends out of the file; either lifted the cap to 600
    requests in 22 s. If the two ever disagree the cost is counting a send
    twice, never forgetting one.

    **It never waits.** The write takes the ledger's lock with ``LOCK_NB``; if
    another process holds it (a test process that bot_guard has stopped can
    hold it indefinitely) the write is skipped and the send stays counted from
    memory, and the next write carries every live own send, so the file
    catches up. Reads take no lock: the file is replaced atomically, never
    edited in place.

    Degraded mode, stated: a ledger that cannot be read, parsed, locked or
    written leaves this limiter counting its own sends in memory exactly as it
    did before the ledger existed -- one process stays under its cap, and only
    the cross-process guarantee is lost, with one warning logged. It never
    raises (a cycle never raises, and construction is on the boot path). An
    entry stamped later than the largest skew one wall clock can produce is
    ignored rather than counted, so a clock stepped backwards cannot hold the
    window shut. What this does NOT cover: a process running code from before
    the ledger existed writes nothing to it, so the one restart that deploys
    this change cannot see the outgoing process's sends. And the
    check-then-record pair is not one atomic step across processes, so two
    processes deciding in the same few milliseconds can each pass by one
    request. At the previous cap (48) the 12 requests of margin under the
    vendor's 60 covered that; at this constant's current value (60, no
    margin left below the vendor's own ceiling) nothing covers it -- a race
    decided in the same few milliseconds can now trip a 429, which is the
    unguarded exposure the operator's 27/28 Oct 2026 decision accepted (see
    :data:`SNAPSHOT_REQUESTS_PER_60S`).

    **One exception to "counts from memory", and it is a blind window.** A
    limiter that has NEVER read the ledger successfully and finds it
    unreadable (not UTF-8, not parseable, not a list, a directory, permission
    denied, or not a regular file -- a FIFO would hang the read, so anything
    that is not a regular file is unreadable without being opened) cannot see
    what the other writers on the key have sent, and an empty window is not
    "nothing was sent" but "not known" (probe P5 of the WO-E-NR2 review:
    another process had sent 40, this one started over an unreadable file and
    sent 48 more in seven seconds, 88 in one true window against the vendor's
    60). So :meth:`remaining` answers 0 until :data:`_LEDGER_BLIND_WINDOW_S`
    after the first such failure, judged on the ``now`` the caller passes and
    not on a clock of its own; after that it counts its own sends from memory
    as above, and its first :meth:`record` repairs the file. A MISSING file is
    a first run (nobody has sent yet), not an unreadable one, and so is a path
    under something that is not a directory: no one can have written there.
    Once ANY read has succeeded, a later unreadable file keeps the behaviour
    above, with no blind window. The window is spent once per process until a
    successful read and never re-armed: a limiter blind for ever would never
    send, never write and never repair the file. A ``now`` that steps back
    inside the skew allowance (:data:`_LEDGER_MAX_FUTURE_S`) stays blind; one
    that steps back further is not "inside" the window, so a clock corrected
    by an hour cannot leave the process blind for the hour.
    """

    __slots__ = ("_blind_from", "_ever_read", "_foreign", "_limit", "_own", "_path",
                 "_warned", "_writer")

    def __init__(self, limit: int, ledger_path: Path | None = None) -> None:
        self._limit = int(limit)
        self._path = ledger_path
        self._own: list[dt.datetime] = []
        # (unix stamp, writer id) -> how many such sends other writers made.
        # A count, not a set: one writer can send twice in the same instant,
        # and a re-read of the same file must not count an entry twice.
        self._foreign: dict[tuple[float, str], int] = {}
        self._writer = uuid.uuid4().hex
        self._warned = False
        # Has any read of the ledger succeeded (a missing file is a successful
        # read of an empty ledger)? Until one has, an unreadable file means the
        # other writers are unknown.
        self._ever_read = False
        # The instant (unix, the caller's `now`) of the first unreadable ledger
        # this limiter met. Set once and never re-armed; it blinds the limiter
        # only while `_ever_read` is False (see `_blind`).
        self._blind_from: float | None = None

    def remaining(self, now: dt.datetime) -> int:
        self._absorb_ledger(now)
        if self._blind(now):
            return 0
        used = len(self._live_own(now)) + len(self._live_foreign(now))
        return max(0, self._limit - used)

    def _blind(self, now: dt.datetime) -> bool:
        """Is this the one blind window of a limiter that has never read the ledger?"""
        if self._ever_read or self._blind_from is None:
            return False
        t = now.timestamp()
        return (self._blind_from - _LEDGER_MAX_FUTURE_S <= t
                < self._blind_from + _LEDGER_BLIND_WINDOW_S)

    def record(self, now: dt.datetime) -> None:
        # Counted first, in memory, before any file is touched: nothing below
        # may fail in a way that forgets this send.
        self._own.append(now)
        self._own = self._retained_own(now)
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with open(self._path.with_suffix(".lock"), "a") as lock:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    log.debug("webull_chain: rate ledger lock busy; "
                              "counted from memory, write deferred")
                    return
                try:
                    self._absorb_ledger(now)
                    self._write_ledger(now)
                finally:
                    fcntl.flock(lock, fcntl.LOCK_UN)
        except Exception as exc:  # a cycle never raises
            self._warn(f"could not write {self._path} ({type(exc).__name__})")

    @staticmethod
    def _window(now: dt.datetime) -> tuple[float, float]:
        """(oldest stamp still inside the window, latest stamp believable)."""
        t = now.timestamp()
        return (t - 60.0, t + _LEDGER_MAX_FUTURE_S)

    def _retained_own(self, now: dt.datetime) -> list[dt.datetime]:
        """Own sends kept in memory: the window plus the skew a slower clock
        may still count them for, so the FILE can carry them that long. The
        count itself (:meth:`_live_own`) still uses the 60 s window. One
        consequence for a readable file: a send stamped ahead of the asking
        instant (a late dispatch) no longer makes this process forget an older
        send still inside the window, so a count can be higher than it used to
        be in that case, never lower."""
        t = now.timestamp()
        return [s for s in self._own
                if t - _LEDGER_RETENTION_S < s.timestamp() <= t + _LEDGER_MAX_FUTURE_S]

    def _live_own(self, now: dt.datetime) -> list[dt.datetime]:
        start, latest = self._window(now)
        return [t for t in self._own if start < t.timestamp() <= latest]

    def _live_foreign(self, now: dt.datetime) -> list[tuple[float, str]]:
        start, latest = self._window(now)
        return [key for key, n in self._foreign.items()
                if start < key[0] <= latest for _ in range(n)]

    def _absorb_ledger(self, now: dt.datetime) -> None:
        """Add what other writers sent to ``_foreign``; never touch ``_own``.

        MERGES, never replaces. A missing file is a process nobody has sent
        from yet, not an error. An entry that is not a stamp is skipped, not
        the whole file. A file that cannot be read or parsed AT ALL (not
        UTF-8, nested past the parser's depth, not a regular file, anything
        else) is unreadable: warn once and count from memory; it never raises
        into a cycle. The first time it is unreadable for a limiter that has
        never read the ledger, the one blind window opens (see the class)."""
        if self._path is None:
            return
        try:
            readable = self._merge_file()
        except Exception as exc:  # a cycle never raises
            self._warn(f"could not read {self._path} ({type(exc).__name__})")
            readable = False
        if readable:
            self._ever_read = True
        elif self._blind_from is None:
            # The first failure, once. Whether it makes the limiter blind is
            # decided in `_blind`, which a successful read (before or after)
            # switches off.
            self._blind_from = now.timestamp()
        self._prune_foreign(now)

    def _merge_file(self) -> bool:
        """``True`` when the ledger was read (a missing one is read as empty),
        ``False`` when it exists and could not be."""
        assert self._path is not None
        try:
            mode = os.stat(self._path).st_mode
        except (FileNotFoundError, NotADirectoryError):
            return True
        if not stat.S_ISREG(mode):
            # Not opened: a FIFO with no writer blocks `open` for ever, and a
            # character device never ends.
            self._warn(f"{self._path} is not a regular file")
            return False
        try:
            raw = self._path.read_text()
        except FileNotFoundError:  # removed between the stat and the read
            return True
        try:
            entries = json.loads(raw)
        except (ValueError, RecursionError):
            self._warn(f"{self._path} is not a list of timestamps")
            return False
        if not isinstance(entries, list):
            self._warn(f"{self._path} is not a list of timestamps")
            return False
        seen: dict[tuple[float, str], int] = {}
        for item in entries:
            try:
                if isinstance(item, (list, tuple)) and len(item) == 2:
                    stamp, writer = float(item[0]), str(item[1])
                else:
                    stamp, writer = float(item), ""  # a bare stamp: older format
                dt.datetime.fromtimestamp(stamp, dt.UTC)  # rejects nan/inf/huge
            except (ValueError, TypeError, OverflowError, OSError, RecursionError):
                continue
            if writer != self._writer:
                seen[(stamp, writer)] = seen.get((stamp, writer), 0) + 1
        for key, n in seen.items():
            self._foreign[key] = max(self._foreign.get(key, 0), n)
        return True

    def _prune_foreign(self, now: dt.datetime) -> None:
        """Forget other writers' entries by AGE, whoever wrote them.

        Without this a second writer that never stops added a key per send for
        ever (23,040 after eight hours). Kept: anything the window plus the
        skew allowance could still count. Entries stamped past what one wall
        clock can produce never count; they are bounded to one file's worth,
        furthest ahead dropped first, so a clock a day ahead cannot grow
        memory either."""
        t = now.timestamp()
        oldest, believable = t - _LEDGER_RETENTION_S, t + _LEDGER_MAX_FUTURE_S
        kept = {k: n for k, n in self._foreign.items()
                if oldest < k[0] <= t + _LEDGER_FAR_FUTURE_S}
        budget = 10 * max(1, self._limit)
        for key in sorted(k for k in kept if k[0] > believable):
            if budget >= kept[key]:
                budget -= kept[key]
            else:
                del kept[key]
        self._foreign = kept

    def _write_ledger(self, now: dt.datetime) -> None:
        """Rewrite the file as every retained foreign entry plus every retained
        own send. Pruned only of what is older than the window PLUS the skew
        allowance by this clock: a writer whose clock runs ahead must not
        remove a send the slower clock still counts, and an entry that looks
        like the future to this clock is kept, because it may be the present
        to the clock that wrote it. The count cap never displaces this
        process's own sends."""
        assert self._path is not None
        t = now.timestamp()
        keep_from = t - _LEDGER_RETENTION_S
        keep_until = t + _LEDGER_FAR_FUTURE_S  # beyond it is junk
        mine = [[s.timestamp(), self._writer] for s in self._own
                if s.timestamp() > keep_from]
        cap = 10 * max(1, self._limit)
        others = [[stamp, writer] for (stamp, writer), n in self._foreign.items()
                  if keep_from < stamp <= keep_until for _ in range(n)]
        room = max(0, cap - len(mine))
        if len(others) > room:
            # What can still be counted outranks what cannot yet; within each,
            # the newest present first and the nearest future first.
            believable = t + _LEDGER_MAX_FUTURE_S
            others.sort(key=lambda e: (e[0] > believable,
                                       e[0] if e[0] > believable else -e[0], e[1]))
            others = others[:room]
        entries = sorted(mine + others)
        payload = json.dumps(entries)
        fd, tmp = tempfile.mkstemp(dir=str(self._path.parent),
                                   prefix=".webull_rate_", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                f.write(payload)
            os.replace(tmp, self._path)
        except Exception:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise

    def _warn(self, what: str) -> None:
        if not self._warned:
            self._warned = True
            log.warning(
                "webull_chain: shared rate ledger unavailable: %s; counting "
                "this process's own requests only", what)


# --------------------------------------------------------------- the reader
class StockPrint:
    """The underlying's own last print, per the reader.

    Not a dataclass decorated at class scope with the others below because it
    is also the shape :meth:`ChainReader.stock_snapshot` promises to return --
    kept here, next to that protocol, so the two are read together.
    """

    __slots__ = ("ask", "bid", "open", "price", "quote_time", "regular_trade_at")

    def __init__(self, *, price: float, bid: float | None, ask: float | None,
                 quote_time: dt.datetime | None, open: float | None = None,
                 regular_trade_at: dt.datetime | None = None) -> None:
        if quote_time is not None and quote_time.tzinfo is None:
            # A naive datetime is an error here, not a default to UTC --
            # guessing a zone is how a session ends up an hour wrong, and nothing
            # downstream should be left to guess it either.
            raise ValueError(
                "webull chain: a stock print's quote_time must be "
                "timezone-aware")
        if regular_trade_at is not None and regular_trade_at.tzinfo is None:
            raise ValueError(
                "webull chain: a stock print's regular_trade_at must be "
                "timezone-aware")
        self.price = price
        self.bid = bid
        self.ask = ask
        self.quote_time = quote_time
        # Carried by the hand-off and read by nothing in this module: the
        # snapshot's `open` and the time of the last regular-session trade it
        # came with, kept so the print has the same shape as the reader's own
        # (the credentialed reader's module is never named here: its safety
        # test greps `src/` for that name). The book is built from `price` and
        # `quote_time` alone (`test_the_chain_book_changed_when_the_print_
        # carried_an_open`); the open is judged by `vendor_open_reading`.
        self.open = open
        self.regular_trade_at = regular_trade_at


class VendorQuote(Protocol):
    """What :meth:`ChainReader.snapshot` answers with, per symbol.

    Structural, not imported: the credentialed reader's own ``Snapshot``
    dataclass already has exactly this shape (``quote``, ``quote_time``,
    ``delay_minutes``), and importing it would be the one import this module
    is built to never make. Anything with these three attributes satisfies
    this without inheriting from anything.
    """

    quote: OptionQuote
    quote_time: dt.datetime | None
    delay_minutes: float | None


class ChainReader(Protocol):
    """The four operations this builder needs, exactly as design section 6
    names them. G1 implements this on the credentialed reader; every test here
    implements it on a fake.

    **Two more calls, optional (R4, 17 Nov 2026).** ``snapshot_attempt(symbols)`` sends ONE
    request of at most :data:`SYMBOLS_PER_REQUEST` symbols and returns an attempt (it has
    ``answers``, a dict keyed by symbol, and ``timed_out``, a bool) without counting anything
    toward the reader's breaker; it must be safe from several threads. ``settle_snapshot_
    attempt(attempt)`` counts one attempt toward the breaker; the builder calls it from ONE
    thread, in the order the requests were sent. A reader that has both can be asked several
    batches at once (:data:`CHAIN_CONCURRENCY`). A reader without them is always asked one
    batch at a time, by ``snapshot`` alone. They are not part of the structural type below
    because a duck-typed fake with the four calls above must keep satisfying it."""

    def snapshot(self, symbols: list[str]) -> dict[str, VendorQuote]:
        """Quotes for these OCC symbols, keyed by symbol. Never raises."""
        ...

    def list_contracts(
        self, underlying: str, pagination_key: str | None
    ) -> tuple[list[dict[str, Any]], str | None] | None:
        """One page of the listing, and the key for the next one (``None``
        when this was the last page), or ``None`` when the page could not be
        read. Never raises."""
        ...

    def stock_snapshot(self, symbol: str) -> StockPrint | None:
        """The underlying's own last print, or ``None`` when unavailable.
        Never raises."""
        ...

    def breaker_reason(self) -> str | None:
        """Why this reader is not being asked right now, or ``None`` when it
        is available. Never raises."""
        ...


# ------------------------------------------------------------------ listing
@dataclass(frozen=True, slots=True)
class ListingRow:
    """One contract as the listing describes it, identity only.

    Everything this builder needs to decide whether to *ask about* a contract;
    the market data itself comes back separately from :meth:`ChainReader.
    snapshot`. ``root``, ``expiry``, ``right`` and ``strike`` are read from the
    row's own OCC symbol via :func:`~tbot.data.chain.parse_occ_symbol` -- the
    one parser every producer in this tree already agrees on -- rather than
    from a second, differently-formatted field for the same fact.
    """

    occ_symbol: str
    root: str
    expiry: dt.date
    right: str
    strike: float


def _listing_row(raw: Mapping[str, Any]) -> ListingRow | None:
    symbol = str(raw.get("symbol") or "").strip()
    if not symbol:
        return None
    try:
        root, expiry, right, strike = parse_occ_symbol(symbol)
    except ValueError:
        return None
    return ListingRow(occ_symbol=symbol, root=root, expiry=expiry, right=right,
                       strike=strike)


def _listing_kept(raw: Mapping[str, Any], row: ListingRow, today: dt.date,
                   underlying: str) -> bool:
    """The design's section 1 filter: standard, listed, the right root, not
    already expired against the market's own date."""
    if not row.root.isalpha() or row.root.upper() != underlying.upper():
        # A non-alphabetic root is an adjusted series (EC-20 elsewhere in this
        # tree): its deliverable is not 100 shares, and it is never traded or
        # counted here. See OptionQuote.is_standard.
        return False
    if str(raw.get("root_symbol") or "").strip().upper() != underlying.upper():
        return False
    if str(raw.get("def_type") or "").strip().upper() != "STANDARD":
        return False
    try:
        if float(raw.get("multiplier")) != 100.0:
            return False
    except (TypeError, ValueError):
        return False
    if str(raw.get("status") or "").strip().upper() != "LISTING":
        return False
    return not row.expiry < today


# --------------------------------------------------------------- selection
@dataclass(frozen=True, slots=True)
class SelectionBand:
    """The delta and DTE windows that split a listing into hot and warm.

    The hot band is the traded band (``config.single_leg_delta_min/max``
    0.08-0.65) widened for delta drift between cycles. The warm band starts
    from the recorded research band (``config.option_book_min/max_abs_delta``
    0.02-0.70), with its floor widened further, to 0.007, for the same reason
    the hot band already carries a margin: estimated delta, not vendor delta,
    decides selection until a contract has actually been answered once, and a
    flat-volatility Black-Scholes estimate is a worse guess than the vendor's
    own (skewed) one, worst exactly where it matters for GEX -- the most
    delta-sensitive, nearest-dated contracts.

    **0.007, not 0.02, and measured the same way as :data:`COLD_IV`.** Run
    the full cold-start-and-warm-sweep scenario against the captured
    2026-09-03 book (the same fixture COLD_IV is measured on) and sweep this
    floor down from the recorded 0.02: at 0.02 the reconstructed gamma flip
    misses the design's G2 acceptance gate (design section 6, "within $2 of
    $343.53") by $2.39, because 40 of 992 both-legs contracts -- 18 of them
    the single most delta-sensitive next-day-expiry contract -- are never
    selected into either tier at all, so no vendor delta for them is ever
    observed to correct the estimate on a later cycle.

    Round 5 re-measured it. The round-4 floor, 0.01, cleared the gate ($1.80)
    only while the warm pass overwrote each expiry's at-the-money IV with a
    median over the in-the-money warm legs alone (see ``_learn_atm_iv``): a
    defect whose side effect was a higher, wider cold estimate. With the IV
    taken over every near-the-money row held, as the design specifies ("that
    expiry's median at-the-money IV from the last Webull book"), 0.01 gives a
    $2.33 gap after 8 cycles and $2.06 in steady state; 0.008 gives $2.05 and
    $2.07; 0.007 is the first step of 0.001 that clears it -- $1.81 after 8
    cycles, $1.85 at 12, 20 and 30 (measured with the acceptance scenario
    below). It costs 10 more warm contracts (930 against 920 in steady
    state). This is the smallest floor the fixture measures to work, not an
    arbitrarily wide margin, and it is one book (n=1): a fit to that book,
    stated as such, the same discipline :data:`COLD_IV`'s own docstring
    describes.
    ``tests/test_webull_chain_builder.py::test_a_full_cold_start_and_warm_sweep_reproduce_the_measured_book``
    is what locks this: it asserts the design's own $2 bound directly (not a
    widened one), so a change to this floor that drifts back toward 0.02
    fails the build rather than silently reopening the gap. A caller that
    wants the exact config values passes them in; nothing here reads
    ``config.py``, so this module stays usable against a fixture with no
    application wired up at all.
    """

    hot_delta_min: float = 0.06
    hot_delta_max: float = 0.70
    hot_max_dte: int = 45
    warm_delta_min: float = 0.007
    warm_delta_max: float = 0.70
    warm_max_dte: int = 60
    priority_min_dte: int | None = None
    priority_max_dte: int | None = None
    priority_delta_min: float | None = None
    priority_delta_max: float | None = None
    priority_max_ask: float | None = None
    """**The priority class of the warm tier (item 9b, 18 Nov 2026).** A window of days to expiry and
    ``abs(delta)`` inside the warm tier, handed in by the caller (``app.py`` passes ``long_term``'s pick
    window: ``long_term_min_dte`` to ``long_term_max_dte`` and ``single_leg_delta_min`` to ``_max``); this
    module reads no config. A warm contract inside it is asked before the rest of the warm tier, with a
    reserved share of the warm batches (:data:`WARM_PRIORITY_BATCHES`). All four, or none: none is the
    tier as it was (one class, stalest first). A partial window is refused with a reason, never
    completed; an inverted one (min above max) holds no contract, which is the tier as it was. The
    delta is the builder's best known ``abs(delta)``: the vendor delta it still holds (it keeps one
    :data:`DELTA_CACHE_MAX_AGE_S`, 600 s, after the answer arrived), else the Black-Scholes estimate. It
    changes the ORDER of warm requests only: never the hot band, never what is a hot contract, never
    the request count.

    **``priority_max_ask`` (N23 P3, 20 Nov 2026): the class leaves out contracts the account cannot afford.**
    A price a share (``app.py`` passes ``long_term_max_cost_per_contract / 100 x 1.25``, 12.5 for the 1,000
    dollar cap; this module reads no config). A window contract whose LAST CACHED answer, received within
    :data:`WARM_MAX_AGE_S`, had an ask above it goes to the rest class instead of the priority one. A contract
    with no cached answer, a row older than the retention, and a row with no ask stay in: unknown is not dear.
    On 19 Nov about 107 of the window's 215 symbols were at or under 12.5. It changes the ORDER of warm
    requests only: no new request, never the hot band, never the 90 percent floor. A contract that was dear a
    few minutes ago and is cheap now waits for the rest class to reach it (about 12 reads) or for its row to
    pass 900 s. ``None`` (the default) is the 9b order. Valid only with the window."""

    def __post_init__(self) -> None:
        window = (self.priority_min_dte, self.priority_max_dte,
                  self.priority_delta_min, self.priority_delta_max)
        given = [v is not None for v in window]
        if any(given) and not all(given):
            raise ValueError("SelectionBand: the priority window is all four of priority_min_dte, "
                             "priority_max_dte, priority_delta_min, priority_delta_max, or none")
        if isinstance(self.priority_min_dte, bool) or isinstance(self.priority_max_dte, bool):
            raise ValueError("SelectionBand: priority_min_dte and priority_max_dte are whole days")
        if self.priority_max_ask is not None:
            cap = self.priority_max_ask
            if (isinstance(cap, bool) or not isinstance(cap, (int, float))
                    or not math.isfinite(cap) or not cap > 0):
                raise ValueError("SelectionBand: priority_max_ask is a positive, finite price a share, "
                                 f"not {cap!r}")
            if not any(given):
                raise ValueError("SelectionBand: priority_max_ask needs the priority window")
        # An INVERTED window (min above max) is not refused: nothing can be inside it, so it names no
        # contract and the warm tier is as it was. A boot must not fail on two dials that each pass
        # their own bounds (`long_term_min_dte` 100, `long_term_max_dte` 14 find no contract either).

    @property
    def has_priority(self) -> bool:
        """True when a priority window was given."""
        return self.priority_min_dte is not None


@dataclass(frozen=True, slots=True)
class Universe:
    """What one cycle should ask about: two ordered tiers, no overlap."""

    hot: tuple[ListingRow, ...] = ()
    warm: tuple[ListingRow, ...] = ()


_DEFAULT_BAND = SelectionBand()
"""A module-level singleton so it can serve as an immutable default argument
without ruff's B008 (which cannot know a frozen dataclass has no mutable
state to leak between calls)."""


def _estimate_delta(
    row: ListingRow, ref_spot: float, now: dt.datetime,
    last_delta: Mapping[str, tuple[float, dt.datetime]],
    atm_iv_by_expiry: Mapping[dt.date, float],
    max_age_s: float | None = DELTA_CACHE_MAX_AGE_S,
) -> float | None:
    """``abs(delta)``, from a fresh cached vendor value or a Black-Scholes
    estimate. ``None`` only when the estimate itself cannot be computed (a
    non-finite spot or strike), never a substituted zero -- a contract this
    function cannot judge is left out of both tiers rather than kept on a
    guessed zero delta, which would silently exclude it from every band.

    ``max_age_s`` gates how fresh a cached delta must be (against ``now``
    minus the arrival instant :meth:`WebullChainBuilder._learn_deltas`
    recorded) before it is trusted over the Black-Scholes fallback --
    :data:`DELTA_CACHE_MAX_AGE_S` for actual selection (the default), and
    ``None`` (never expires) for :meth:`WebullChainBuilder._tradeable_band`,
    which measures whether a contract IS tradeable on the best information
    ever observed, not whether THIS cycle's selection pass trusted a fresh
    enough delta to have found it (F2.1, WB-2 verifier P2).
    """
    cached = last_delta.get(row.occ_symbol)
    if cached is not None:
        value, observed_at = cached
        if max_age_s is None or (
                now - observed_at).total_seconds() <= max_age_s:
            return abs(value)
    t = years_to_expiry(now, row.expiry)
    # A LEARNED at-the-money figure -- from a prior cycle's answers or this
    # cycle's own cold probe -- gets the skew margin (see COLD_SKEW_MARGIN_IV's
    # own docstring): the wings trade at a higher implied vol than the money,
    # so the bare ATM number alone understates a wing's delta. The flat
    # COLD_IV fallback is a fit in its own right and never gets this margin
    # added on top.
    atm_iv = atm_iv_by_expiry.get(row.expiry)
    sigma = (atm_iv + COLD_SKEW_MARGIN_IV
             if atm_iv is not None and atm_iv > 0 else COLD_IV)
    try:
        d = bs_delta(ref_spot, row.strike, t, sigma, row.right)
    except (ValueError, ZeroDivisionError, OverflowError):
        return None
    if d != d:  # NaN: a guard written as a comparison, per this repo's own rule
        return None
    return abs(d)


def select_universe(
    listing: Sequence[ListingRow],
    ref_spot: float,
    atm_iv_by_expiry: Mapping[dt.date, float],
    now: dt.datetime,
    held: Iterable[str],
    band: SelectionBand = _DEFAULT_BAND,
    last_delta: Mapping[str, tuple[float, dt.datetime]] | None = None,
    underlying: str = "TSLA",
) -> Universe:
    """Split a listing into the hot and warm tiers for this cycle.

    Pure: no network, no clock beyond the ``now`` it is handed, so it can be
    tested against a captured listing rather than against a vendor. Held
    positions enter the hot tier first, regardless of their current delta or
    DTE -- a contract already owned must never go unquoted because its delta
    drifted out of the scanning band (design section 1, "the held open
    positions first"). That includes a held contract the listing does not
    carry at all (a status other than LISTING, or a schema drift under this
    module's unread-schema caveat): its identity comes from its own OCC
    symbol, exactly as a listing row's does. Two exceptions, both because
    the contract cannot belong in this book: a root other than
    ``underlying`` (or a non-standard one), and an expiry before the
    market's own date. Everything else is ordered by days to expiry, then
    closeness to the reference spot, then symbol, so the order is
    deterministic and cheap contracts near the money are asked about first
    when the cycle runs short on budget.
    """
    last_delta = last_delta or {}
    asof = market_date(now)
    held_set = frozenset(held)

    hot_rows: list[ListingRow] = []
    seen: set[str] = set()
    for row in listing:
        # Not before the market's own date: yesterday's in-memory listing
        # keeps serving while today's refresh pages (design section 1), so
        # an expired contract can be in `listing`, and asking about it only
        # spends a hot slot no answer can fill.
        if (row.occ_symbol in held_set and row.occ_symbol not in seen
                and row.expiry >= asof):
            hot_rows.append(row)
            seen.add(row.occ_symbol)
    for sym in sorted(held_set - seen):
        row = _listing_row({"symbol": sym})
        if (row is None or not row.root.isalpha()
                or row.root.upper() != underlying.upper()
                or row.expiry < asof):
            continue
        hot_rows.append(row)
        seen.add(row.occ_symbol)

    candidates: list[ListingRow] = []
    for row in listing:
        if row.occ_symbol in seen:
            continue
        dte = (row.expiry - asof).days
        if not (0 <= dte <= band.hot_max_dte):
            continue
        delta = _estimate_delta(row, ref_spot, now, last_delta,
                                atm_iv_by_expiry)
        if delta is None:
            continue
        if band.hot_delta_min <= delta <= band.hot_delta_max:
            candidates.append(row)
    candidates.sort(
        key=lambda r: ((r.expiry - asof).days, abs(r.strike - ref_spot),
                      r.occ_symbol))
    for row in candidates:
        hot_rows.append(row)
        seen.add(row.occ_symbol)

    # Warm: both legs of every strike where either leg's estimated delta is in
    # the wider research band -- GEX needs the in-the-money leg of a pair
    # whose OTM leg is what a delta filter alone would have kept (design
    # section 1, "widened to both legs because GEX needs the in-the-money
    # legs").
    pairs: dict[tuple[dt.date, float], list[ListingRow]] = {}
    for row in listing:
        dte = (row.expiry - asof).days
        if not (0 <= dte <= band.warm_max_dte):
            continue
        pairs.setdefault((row.expiry, row.strike), []).append(row)

    warm_rows: list[ListingRow] = []
    for legs in pairs.values():
        qualifies = False
        for leg in legs:
            d = _estimate_delta(leg, ref_spot, now, last_delta,
                                atm_iv_by_expiry)
            if d is not None and band.warm_delta_min <= d <= band.warm_delta_max:
                qualifies = True
                break
        if not qualifies:
            continue
        for leg in legs:
            if leg.occ_symbol not in seen:
                warm_rows.append(leg)
    warm_rows.sort(
        key=lambda r: ((r.expiry - asof).days, abs(r.strike - ref_spot),
                      r.occ_symbol))
    return Universe(hot=tuple(hot_rows), warm=tuple(warm_rows))


# ----------------------------------------------------------------- helpers
def _median_ts(stamps: Sequence[dt.datetime]) -> dt.datetime | None:
    """The median of a list of timestamps, biased older on a tie.

    ``statistics.median`` cannot average two ``datetime`` objects (it divides
    by two, which ``datetime`` does not support), and averaging would invent a
    moment nobody stamped in any case. On an even count this returns the
    *earlier* of the two middle values -- the conservative direction, matching
    every other "worse of two readings" choice in this codebase.
    """
    if not stamps:
        return None
    ordered = sorted(stamps)
    mid = len(ordered) // 2
    if len(ordered) % 2 == 1:
        return ordered[mid]
    return ordered[mid - 1]


def _mean_finite(values: Iterable[float]) -> float | None:
    values = [v for v in values if v == v]  # drop NaN
    return statistics.fmean(values) if values else None


def _usable_stamp(stamp: dt.datetime | None,
                  ingest_ts: dt.datetime) -> dt.datetime | None:
    """``stamp`` unless it cannot be a statement about the past, else ``None``.

    A vendor stamp more than :data:`~tbot.data.quote.MAX_CLOCK_AHEAD_S` ahead
    of this machine's clock is a broken clock on one side or the other -- or a
    zone written as UTC, the shape ``ops-time-config#3`` already met -- not the
    freshest quote there could be. Clamping it to age zero (which
    :attr:`ChainSnapshot.data_age_s` still does, for ordinary skew) turned a
    book of unknown age into a book of age 0 that R9 and the router ceiling
    both passed (DATA-AGE F2, the blind audit of 2026-10-13, confirmed by an
    independent refuter; no live row on record carries one). The bound is the
    repo's own, the one ``quote.py`` and ``spot.py`` apply to a stock print.

    ``None`` means *unstamped*, and an unstamped row is aged at the book's
    oldest stamp by :meth:`ChainSnapshot.quote_age_for` -- never at zero. A
    naive stamp is unusable for the same reason it is an error everywhere else
    in this tree: it has no instant, and guessing one is how a session ends up
    an hour wrong.
    """
    if stamp is None:
        return None
    if stamp.tzinfo is None:
        return None
    if (stamp - ingest_ts).total_seconds() > MAX_CLOCK_AHEAD_S:
        return None
    return stamp


def _stamped(answer: VendorQuote,
             ingest_ts: dt.datetime | None = None) -> OptionQuote:
    """``answer.quote`` carrying the vendor's own ``quote_time`` as
    :attr:`~tbot.data.chain.OptionQuote.quoted_at`.

    A primary source stamps every row it answers about with its own
    measurement, never with the instant a caller happened to read it back
    from a cache -- see the module docstring's note on ``quoted_at``. The
    reader's own ``.quote`` is expected unstamped (``quoted_at=None``), the
    same object shape the credentialed reader module's own row parser already
    returns; this is the one place that attaches the stamp.

    With ``ingest_ts``, a stamp :func:`_usable_stamp` refuses (ahead of the
    clock, or naive) is not attached, and the row comes back unstamped -- the
    wrong stamp is not carried on the quote under another name either.
    """
    if answer.quote_time is None:
        return answer.quote
    stamp = (answer.quote_time if ingest_ts is None
             else _usable_stamp(answer.quote_time, ingest_ts))
    if stamp is None:
        if answer.quote.quoted_at is not None:
            return replace(answer.quote, quoted_at=None)
        return answer.quote
    if answer.quote.quoted_at == stamp:
        return answer.quote
    return replace(answer.quote, quoted_at=stamp)


def _provenance(quote: OptionQuote, fetched_at: dt.datetime | None, carried: bool) -> OptionQuote:
    """``quote`` with N22 (a)'s record-only provenance: the start instant of the read that fetched the
    answer (:attr:`OptionQuote.fetched_at`), and whether the row is a copy carried from an earlier read.
    Changes no price, size, greek or stamp."""
    if quote.fetched_at == fetched_at and quote.carried == carried:
        return quote
    return replace(quote, fetched_at=fetched_at, carried=carried)


def _book_scope(selected: Iterable[str], held: Iterable[str]) -> str:
    """``"full"`` when every symbol the read selected (hot band and warm tier) is held in the book it
    shipped, ``"partial"`` when any is not (DATA-2, record only).

    Held means answered in this read or carried from an earlier one, the book's own rows: a symbol
    asked and not answered, or never asked this read and not cached, is missing. Out of session the
    warm cache is empty and one 120-symbol slice is asked, so the book is partial; in session the cache
    makes it partial less often, not never. The word describes the book and carries no threshold: how
    partial is ``contracts_seen`` beside it. Symbols are compared as strings, so a malformed row cannot
    raise into the cycle."""
    return "full" if set(selected) <= set(held) else "partial"


# ------------------------------------------------------- the held-position watch
@dataclass(frozen=True, slots=True)
class WatchRefresh:
    """What one :meth:`WebullChainBuilder.refresh` did and what it read (HELD-WATCH-A).

    ``skipped`` is ``None`` when every request went out; otherwise it is the reason the first one
    that did not was held back, in words (with ``option_requests`` 0 and ``answers`` empty when
    nothing was asked at all). A skip is never an error and never a wait: the watch skips and the
    next tick tries. Every number a later reader audits the cadence and the budget from is
    here, so the recorder writes a fact and not an inference.
    """

    asked_at: dt.datetime
    """Wall clock: the instant the first option request was dispatched (the caller's own)."""
    received_at: dt.datetime | None
    """Wall clock: when the last option answer was in hand. ``None`` when none was asked."""
    answers: Mapping[str, VendorQuote]
    """The held rows the venue answered (only contracts that were asked), two-sided or not; read
    them with :func:`judge_held_quote`."""
    stock: StockPrint | None
    option_requests: int
    stock_requests: int
    skipped: str | None
    window_used: int
    """Requests in the shared option-snapshot window after this call, every process on the key
    (the cap minus the limiter's ``remaining``). ``-1`` when it was never read."""
    window_cap: int
    k_last: int | None
    """The scan's own option-request count the reservation used: the largest of its last
    :data:`WATCH_SCANS_REMEMBERED` scans that asked anything. ``None`` before the first scan."""
    watch_in_window: int
    """This process's watch requests in the last 60 s, counting this call's."""
    share: int | None
    """The most the watch may have in a window right now:
    ``max(0, min(ceiling, cap - k_last - reserve))`` (:func:`watch_share`). ``None`` when no scan
    has run."""
    purpose: str = "held"
    stock_skipped: str | None = None
    """Why TSLA's print was not asked on a tick that otherwise went out (the option request
    returned nothing, a request's worst case no longer fit, the stock window was spent), or
    ``None`` when it was asked or was not wanted."""


def watch_share(k_last: int, ceiling: int, cap: int, reserve: int) -> int:
    """The most option requests the watch may have in any rolling 60 s: the headline rule.

    ``max(0, min(ceiling, cap - k_last - reserve))``. ``k_last`` is the scan's own count, so the
    watch is sized from what the scan needs and never the reverse; ``reserve`` is the overlap
    noise left free. Pure, and pinned by ``test_the_watch_took_the_scan_s_request_budget``: K 21,
    27, 29, 34 and 41 at the shipped numbers give 12, 12, 11, 6 and 0. A negative figure is a
    scan that wants more than the window leaves: nothing, never "minus one".
    """
    return max(0, min(int(ceiling), int(cap) - int(k_last) - int(reserve)))


def usable_quote_stamp(answer: VendorQuote, received_at: dt.datetime) -> dt.datetime | None:
    """The venue's own stamp of ``answer``, or ``None`` when it cannot be a statement about the
    past: absent, naive, or ahead of ``received_at`` by more than the repo's skew bound
    (:data:`~tbot.data.quote.MAX_CLOCK_AHEAD_S`). The same rule the scan applies to a row, so
    the watch and the book cannot disagree about which stamp counts. ``None`` is *unknown*,
    never "just now"."""
    return _usable_stamp(answer.quote_time, received_at)


STAMPED = "stamped"
UNSTAMPED = "unstamped"
STAMPED_IN_THE_FUTURE = "future"
"""How a held quote's own stamp reads (:attr:`HeldQuoteVerdict.stamp`): the venue dated the last
change to it, it did not (absent or naive), or it dated it ahead of this machine's clock by more
than the repo's skew bound (:data:`~tbot.data.quote.MAX_CLOCK_AHEAD_S`) -- a wrong stamp, whose
age is unknown, never "now"."""


@dataclass(frozen=True, slots=True)
class HeldQuoteVerdict:
    """What the watch may say about one held contract's answer (HELD-WATCH-A)."""

    mark: float | None
    """The mid to publish, or ``None``: a GAP, never a price."""
    stamp: str
    stamp_at: dt.datetime | None
    """The venue's stamp of the last change to the quote, aware; ``None`` unless ``stamped``."""
    age_s: float | None
    """``received_at - stamp_at``, never negative; ``None`` unless ``stamped``."""
    gap: str | None
    """Why there is no mark, in words, or ``None`` when there is one."""


def judge_held_quote(answer: VendorQuote, received_at: dt.datetime,
                     max_age_s: float) -> HeldQuoteVerdict:
    """Turn one answered held contract into what may be published, by the one rule.

    **A one-sided or crossed quote is not a mark.** :attr:`OptionQuote.mid` is ``None`` for a zero
    or missing bid, a zero ask, a crossed market and a NaN; such a row is a gap rather than the
    ask, the bid or zero. The watch only publishes, but a published number is read by a person
    deciding whether to sell, and ``UNPRICEABLE`` sells a lot outright the day an engine acts on
    one: a blink must be a gap, never a price.

    **A quote whose own stamp is older than ``max_age_s`` is not a mark either.** The caller
    passes the exits' own fresh-bid bound (``ExitRules.trail_max_quote_age_s``, the one number
    ``quick_profit_bid`` refuses a bid older than): what the exit rules would not sell off is not
    shown as live. The snapshot's receipt time says when this machine ASKED, not when the market
    was last true; the venue's stamp of the last change is the only measured evidence of the
    content's age, and "a measurement makes the book look older, never younger". ``max_age_s``
    that is not a number refuses everything (a missing bound must never be an infinite one).

    An unstamped quote, and one stamped in the future, are published with the receipt age and
    SAID to be what they are (:attr:`stamp`): their age is unknown, which is not the same as zero.

    It is the recorded mid, with no correction toward the underlying: a book seconds old has no
    age to correct, and a modelled number on a fresh book would be invention.
    """
    raw = getattr(answer, "quote_time", None)
    if raw is None or getattr(raw, "tzinfo", None) is None:
        stamp, stamp_at = UNSTAMPED, None
    elif (raw - received_at).total_seconds() > MAX_CLOCK_AHEAD_S:
        stamp, stamp_at = STAMPED_IN_THE_FUTURE, None
    else:
        stamp, stamp_at = STAMPED, raw
    age_s = (None if stamp_at is None
             else max(0.0, (received_at - stamp_at).total_seconds()))
    try:
        mid = answer.quote.mid
    except Exception:
        mid = None
    if mid is None or mid != mid or not mid > 0:
        return HeldQuoteVerdict(None, stamp, stamp_at, age_s,
                                "no two-sided quote (a zero or missing bid or ask, crossed, "
                                "or not a number)")
    if age_s is not None and not age_s <= max_age_s:
        return HeldQuoteVerdict(
            None, stamp, stamp_at, age_s,
            f"the quote's own stamp is {age_s:.0f}s old, past the {max_age_s:.0f}s the exits "
            f"accept for a fresh bid")
    return HeldQuoteVerdict(float(mid), stamp, stamp_at, age_s, None)


# ------------------------------------------------------------------ parallel batches
_UNSET: Any = object()


class _ThreadLanes:
    """Up to ``width`` option-snapshot requests in flight, each on a worker thread.

    The one place this module starts threads. A new one is made for each ``_ask`` call and
    closed before it returns, so no worker outlives the call: the held-position watch (the
    same thread, between cycles) never shares the rate limiter or the reader with one. Tests
    replace it with a stand-in that runs on a clock they move by hand
    (:attr:`WebullChainBuilder._new_lanes`).

    **The wake lag (F-N4 step 1).** With :data:`CHAIN_TIMING_RECORD` on, :meth:`wait_first` blocks in
    slices of :data:`WAKE_TICK_S` and returns exactly the set the plain wait returns. A slice that
    TIMED OUT is one sample: how much later than its tick it returned, on the monotonic clock and on
    the wall clock; so is a slice that ended on a finished request but returned later than its tick
    (a pause that ended with an answer), while one that ended inside its tick is not a sample. This
    thread is the dispatcher, so a slice that returns 90 s late is the whole process not running
    (nothing else could have kept it from waking); a slow request leaves the wake on time. With the
    record off, or ``tick_s`` None or 0, the wait is the plain
    ``cf.wait(futures, return_when=FIRST_COMPLETED)`` with no timeout, as R4 wrote it.
    """

    def __init__(self, width: int, *, tick_s: Any = _UNSET,
                 now: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time,
                 waiter: Callable[..., Any] | None = None) -> None:
        self._pool = cf.ThreadPoolExecutor(max_workers=width, thread_name_prefix="chain-batch")
        if tick_s is _UNSET:
            tick_s = WAKE_TICK_S if CHAIN_TIMING_RECORD else None
        self._tick_s = tick_s
        self._now = now
        self._wall = wall
        self._wait = waiter or cf.wait
        self._samples = 0
        self._lag_max: float | None = None
        self._wall_max: float | None = None
        self._late = 0

    def start(self, fn: Callable[..., Any], *args: Any) -> cf.Future:
        return self._pool.submit(fn, *args)

    def wait_first(self, futures: set[cf.Future]) -> set[cf.Future]:
        """Block until at least one of these is done, and return the ones that are."""
        tick = self._tick_s
        if not tick:
            done, _pending = self._wait(futures, return_when=cf.FIRST_COMPLETED)
            return done
        while True:
            m0, w0 = self._now(), self._wall()
            done, pending = self._wait(futures, timeout=tick, return_when=cf.FIRST_COMPLETED)
            # Every slice is timed, the one that ends on an answer too (S1 of the review of 22 Nov
            # 2026): a pause that ended with a request finishing in the same instant is the 18 Nov
            # shape, and returning before the sample hid it in a quarter of real stops.
            self._note_wake(m0, w0, tick, answered=bool(done) or not pending)
            if done or not pending:
                return done

    def _note_wake(self, m0: float, w0: float, tick: float, *, answered: bool = False) -> None:
        """One slice: how late it returned. A fault here costs the sample and nothing else.

        A slice that TIMED OUT is always a sample. A slice that ended because a request finished
        (``answered``) is a sample only when it returned later than its tick: ended inside the tick
        no wake was due, so there is nothing to be late for and no false positive."""
        try:
            lag = max(0.0, (self._now() - m0) - tick)
            wall_lag = max(0.0, (self._wall() - w0) - tick)
            if answered and lag == 0.0 and wall_lag == 0.0:
                return
            self._samples += 1
            self._lag_max = lag if self._lag_max is None else max(self._lag_max, lag)
            self._wall_max = wall_lag if self._wall_max is None else max(self._wall_max, wall_lag)
            if max(lag, wall_lag) > LATE_WAKE_S:
                self._late += 1
                log.warning("webull_chain: the dispatcher's wait returned %.1fs late (wall clock %.1fs "
                            "late); the process did not run for about that long (a pause or a sleep)",
                            lag, wall_lag)
        except Exception:
            pass

    def wake_report(self) -> tuple[int, float | None, float | None, int]:
        """``(samples, monotonic lag max, wall lag max, late wakes)``; the lags are ``None`` with no
        sample: unknown is not zero."""
        return self._samples, self._lag_max, self._wall_max, self._late

    def close(self) -> None:
        """Wait for every request in flight (each ends by its own read timeout), then stop."""
        self._pool.shutdown(wait=True)


@dataclass
class _ReadTiming:
    """What one read's option requests cost, kept for the one timing line (F-N4 step 1).

    Written by :class:`_TimedLanes` on the dispatcher thread only (a worker only sends a request) and
    read by :meth:`WebullChainBuilder._snapshot_timing_text`. In memory, reset at the top of every
    read; never stored, never read by a decision."""

    started: float
    sent: int = 0
    pool_s: float | None = None
    watched: bool = False
    wake_samples: int = 0
    wake_lag_max_s: float | None = None
    wake_wall_max_s: float | None = None
    late_wakes: int = 0
    # (ticket, symbols, kind, attempt, sent offset in s, seconds), one per request picked up
    picked: list[tuple[int, int, str, int, float, float]] = field(default_factory=list)


class _TimedLanes:
    """A proxy around the lanes ``_ask_parallel`` uses: it stamps each request when it is sent and
    when the dispatcher picks it up, and changes nothing.

    Every method returns exactly what the wrapped call returned (and raises what it raises). The
    proxy's own bookkeeping sits inside ``try/except``, so a fault in it (a clock that raises, a
    result it cannot read) loses a sample and cannot reach the read: it is a proxy, and not three
    edits inside the dispatcher, because a fault inside the dispatcher would raise into ``fetch`` and
    cost the cycle its book. It owns no pool and submits nothing."""

    def __init__(self, inner: Any, clock: Callable[[], float], sink: _ReadTiming) -> None:
        self._inner = inner
        self._clock = clock
        self._sink = sink
        self._sent_at: dict[cf.Future, tuple[int, int, int, float]] = {}
        self._attempts: dict[int, int] = {}
        try:
            self._opened = clock()
            sink.watched = True
        except Exception:
            self._opened = None

    def start(self, fn: Callable[..., Any], *args: Any) -> cf.Future:
        future = self._inner.start(fn, *args)
        try:
            batch = args[0] if args else ()
            attempt = self._attempts.get(id(batch), 0) + 1
            self._attempts[id(batch)] = attempt
            self._sink.sent += 1
            self._sent_at[future] = (self._sink.sent, len(batch), attempt, self._clock())
        except Exception:
            pass
        return future

    def wait_first(self, futures: set[cf.Future]) -> set[cf.Future]:
        done = self._inner.wait_first(futures)
        try:
            seen = self._clock()
            for future in done:
                ticket, n, attempt, sent_at = self._sent_at.pop(future)
                try:
                    attempt_result = future.result()
                except Exception:
                    attempt_result = None
                self._sink.picked.append(
                    (ticket, n, _outcome_kind(attempt_result), attempt,
                     max(0.0, sent_at - self._sink.started), max(0.0, seen - sent_at)))
        except Exception:
            pass
        return done

    def close(self) -> None:
        try:
            self._inner.close()
        finally:
            self._note_close()

    def _note_close(self) -> None:
        try:
            if self._opened is not None:
                self._sink.pool_s = (self._sink.pool_s or 0.0) + max(0.0, self._clock() - self._opened)
            report = getattr(self._inner, "wake_report", None)
            if callable(report):
                samples, lag_max, wall_max, late = report()
                sink = self._sink
                sink.wake_samples += samples
                sink.late_wakes += late
                if lag_max is not None:
                    sink.wake_lag_max_s = max(sink.wake_lag_max_s or 0.0, lag_max)
                if wall_max is not None:
                    sink.wake_wall_max_s = max(sink.wake_wall_max_s or 0.0, wall_max)
        except Exception:
            pass


def _outcome_kind(attempt: Any) -> str:
    """The reader's own word for how a request ended: ``ok``, ``empty``, ``raised`` (a worker that
    raised returned ``None``), or the failure's ``kind`` (``timeout``, ``rate_limit``,
    ``connection``, ``server``, ``unclassified``). Never exception text."""
    if attempt is None:
        return "raised"
    kind = getattr(attempt, "kind", None)
    if isinstance(kind, str) and kind:
        return kind
    return "ok" if getattr(attempt, "answers", None) else "empty"


def _checked_chain_retries(value: object) -> int:
    """``value`` as a whole number from 0 to :data:`_MAX_CHAIN_RETRIES`, or ``ValueError``.
    Refused with a reason, never clamped."""
    if (not isinstance(value, int) or isinstance(value, bool)
            or not 0 <= value <= _MAX_CHAIN_RETRIES):
        raise ValueError(
            f"webull chain: retries must be a whole number from 0 to "
            f"{_MAX_CHAIN_RETRIES}, not {value!r}")
    return value


def _checked_warm_priority_batches(value: object) -> int:
    """``value`` as a whole number from 0 to :data:`WARM_REQUESTS_PER_CYCLE`, or ``ValueError``.
    Refused with a reason, never clamped."""
    if (not isinstance(value, int) or isinstance(value, bool)
            or not 0 <= value <= WARM_REQUESTS_PER_CYCLE):
        raise ValueError(
            f"webull chain: warm priority batches must be a whole number from 0 to "
            f"{WARM_REQUESTS_PER_CYCLE}, not {value!r}")
    return value


def _whole_count(value: object) -> bool:
    """A whole number of batches: an int that is not a bool, and not negative."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _resolve_warm_counts() -> tuple[int, int, int, int, list[tuple[int, str]]]:
    """The four warm-count constants, read once, as ``(clean cap, clean priority, fallback cap, fallback priority, notes)``.

    **Fix round 1 (26 Nov 2026, SF1): no setting of these constants may stop the boot.** The first build bounded the priority share by the
    clean cap and raised ``ValueError`` from :class:`WebullChainBuilder` (which ``build()`` makes with no ``try``), so the one edit the
    rollback names (``WARM_REQUESTS_PER_CYCLE`` back to 6, with the share left at 7) left a bot that could not start. Now: a fallback
    pair that is not whole numbers with the share inside the cap is replaced by :data:`_BUILTIN_WARM_FALLBACK` (6 and 4), with a
    WARNING; a clean pair that is not whole numbers, or whose share is above its cap while the cap is above the fallback cap, is replaced
    by the fallback pair, with a WARNING; a clean cap that is not above the fallback cap is step 1 OFF (the documented rollback): the
    fallback pair, clipped to that cap, applies to every read, with an INFO. A pair that fits is used as written, and the fallback is
    then never above it (``min`` of each), as before. ``notes`` is ``(logging level, text)`` for the builder to write once."""
    notes: list[tuple[int, str]] = []
    fb_cap, fb_prio = WARM_REQUESTS_FALLBACK, WARM_PRIORITY_FALLBACK
    if not (_whole_count(fb_cap) and _whole_count(fb_prio) and fb_prio <= fb_cap):
        notes.append((logging.WARNING,
                      f"WARM_REQUESTS_FALLBACK {fb_cap!r} and WARM_PRIORITY_FALLBACK {fb_prio!r} are not whole numbers with the share "
                      f"inside the cap; today's {_BUILTIN_WARM_FALLBACK[0]} and {_BUILTIN_WARM_FALLBACK[1]} are used for them"))
        fb_cap, fb_prio = _BUILTIN_WARM_FALLBACK
    cap, prio = WARM_REQUESTS_PER_CYCLE, WARM_PRIORITY_BATCHES
    if not (_whole_count(cap) and _whole_count(prio)):
        notes.append((logging.WARNING,
                      f"WARM_REQUESTS_PER_CYCLE {cap!r} and WARM_PRIORITY_BATCHES {prio!r} are not whole numbers; step 1 is off: every "
                      f"read asks {fb_cap} batches, {fb_prio} for the window"))
        return fb_cap, fb_prio, fb_cap, fb_prio, notes
    if cap <= fb_cap and prio > cap:
        notes.append((logging.INFO,
                      f"WARM_REQUESTS_PER_CYCLE ({cap}) is not above WARM_REQUESTS_FALLBACK ({fb_cap}): step 1 is off. Every read asks "
                      f"{cap} batches, {min(fb_prio, cap)} for the window (the code of 25 Nov)"))
        return cap, min(fb_prio, cap), cap, min(fb_prio, cap), notes
    if prio > cap:
        notes.append((logging.WARNING,
                      f"WARM_PRIORITY_BATCHES ({prio}) is above WARM_REQUESTS_PER_CYCLE ({cap}); step 1 is off until the file is fixed: every "
                      f"read asks {fb_cap} batches, {fb_prio} for the window"))
        return fb_cap, fb_prio, fb_cap, fb_prio, notes
    return cap, prio, min(fb_cap, cap), min(fb_prio, prio), notes


def _percentile(sorted_values: Sequence[float], q: float) -> float | None:
    """The nearest-rank ``q`` quantile (0 < q <= 1) of an already sorted list, or ``None`` when it
    is empty. Nearest rank, so the figure is always a value that was observed."""
    if not sorted_values:
        return None
    permille = round(q * 1000)               # whole numbers: no float error in ceil(q * n)
    rank = max(1, (permille * len(sorted_values) + 999) // 1000)
    return sorted_values[min(rank, len(sorted_values)) - 1]


def _checked_chain_concurrency(value: object) -> int:
    """``value`` as a whole number from 1 to :data:`_MAX_CHAIN_CONCURRENCY`, or ``ValueError``.

    An int and not a bool: ``int(2.5)`` is 2 and ``int(True)`` is 1, so a value that is not a
    whole number would run a different setting from the one written. Refused with a reason,
    never clamped."""
    if (not isinstance(value, int) or isinstance(value, bool)
            or not 1 <= value <= _MAX_CHAIN_CONCURRENCY):
        raise ValueError(
            f"webull chain: concurrency must be a whole number from 1 to "
            f"{_MAX_CHAIN_CONCURRENCY}, not {value!r}")
    return value


# ------------------------------------------------------------------ builder
class WebullChainBuilder:
    """Builds one :class:`~tbot.data.chain.ChainSnapshot` per cycle from a
    :class:`ChainReader`, and nothing else.

    One instance is meant to live for the process's lifetime and be handed
    straight into :attr:`tbot.data.chain_router.ChainRouter.fetchers` as
    ``(SOURCE_NAME, builder.fetch)`` -- ``fetch`` takes only ``now``, matching
    that list's ``Callable[[datetime], ChainSnapshot | None]`` shape, so
    everything else this needs (the reader, the data directory, which
    positions are held) is supplied here at construction.
    """

    def __init__(
        self, reader: ChainReader, data_dir: str | Path, *,
        underlying: str = "TSLA",
        band: SelectionBand = _DEFAULT_BAND,
        held_provider: Callable[[], Iterable[str]] | None = None,
        warm_suspend_held_provider: Callable[[], Iterable[str]] | None = None,
        budget_s: float = BUDGET_S,
        hot_min_coverage: float = HOT_MIN_COVERAGE,
        warm_requests_per_cycle: int | None = None,
        warm_max_age_s: float = WARM_MAX_AGE_S,
        listing_max_age_s: float = LISTING_MAX_AGE_S,
        snapshot_requests_per_60s: int = SNAPSHOT_REQUESTS_PER_60S,
        listing_requests_per_60s: int = LISTING_REQUESTS_PER_60S,
        rate_ledger_dir: str | Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], dt.datetime] = lambda: dt.datetime.now(dt.UTC),
        suspend_warm_while_held: bool = False,
        watch_max_requests_per_60s: int = 12,
        watch_noise_reserve: int = WATCH_NOISE_RESERVE,
        stock_requests_per_60s: int = STOCK_SNAPSHOT_REQUESTS_PER_60S,
        concurrency: int | None = None,
        retries: int | None = None,
        warm_priority_batches: int | None = None,
    ) -> None:
        self._reader = reader
        # 9b: of the warm batches a cycle may ask, how many are reserved for the band's priority
        # class (`band.has_priority`). `None` reads the module constant NOW, like the two above.
        #
        # R1 step 1 (26 Nov 2026): TWO pairs of warm counts. The CLEAN pair (cap, priority share) is for a read
        # whose option requests before the warm pass all succeeded and were all read; the FALLBACK pair is
        # today's 6 and 4, for every other read (see `_warm_counts_for_this_read`). A number handed to the
        # constructor is the caller's own: it applies to BOTH pairs and the guard never widens it (the tests and
        # the research tools pass them). With the module constants rolled back to 6 and 4, the two pairs are
        # equal. All four are read NOW, so the rollback (edit the constants, restart) needs nothing else.
        #
        # Fix round 1 (SF1): the four constants are resolved by `_resolve_warm_counts`, which never raises: a pair that does not
        # fit is said ONCE here (INFO for the documented one-edit rollback, WARNING for anything else) and the fallback counts
        # apply. A number handed to the constructor is still checked and still raises: that is a caller's mistake, not a file edit.
        clean_cap, clean_priority, fallback_cap, fallback_priority, constant_notes = _resolve_warm_counts()
        for level, text in constant_notes:
            log.log(level, "webull_chain: warm constants: %s", text)
        self._warm_priority_batches = (
            clean_priority if warm_priority_batches is None else _checked_warm_priority_batches(warm_priority_batches))
        self._warm_priority_fallback = (
            self._warm_priority_batches if warm_priority_batches is not None else fallback_priority)
        # R4: how many option-snapshot requests `_ask` keeps in flight. `None` reads the module
        # constant NOW, so the rollback (the constant at 1, then a restart) needs nothing else.
        self._chain_concurrency = _checked_chain_concurrency(
            CHAIN_CONCURRENCY if concurrency is None else concurrency)
        # The lanes `_ask` uses when more than one request may be in flight; a test sets it.
        self._chain_retries = _checked_chain_retries(
            CHAIN_RETRIES if retries is None else retries)
        self._new_lanes: Callable[[int], Any] = _ThreadLanes
        self._ordered_warned = False
        self._data_dir = Path(data_dir)
        self._underlying = underlying
        self._band = band
        self._held_provider = held_provider
        # LONG-TERM-WARM (4 Nov 2026): `None` (every other construction -- the tests, the
        # research replays, and this builder before tonight) falls back to `held_provider`'s own
        # set below, so nothing but the one call site that passes this changes behaviour. app.py
        # passes `held_provider`'s set MINUS any long-term lot: see its own call site for why.
        self._warm_suspend_held_provider = warm_suspend_held_provider
        self._budget_s = float(budget_s)
        self._hot_min_coverage = float(hot_min_coverage)
        self._warm_requests_per_cycle = int(clean_cap if warm_requests_per_cycle is None else warm_requests_per_cycle)
        self._warm_requests_fallback = (
            self._warm_requests_per_cycle if warm_requests_per_cycle is not None else fallback_cap)
        self._warm_max_age_s = float(warm_max_age_s)
        self._listing_max_age_s = float(listing_max_age_s)
        self._clock = clock
        self._wall_clock = wall_clock

        # -- per-endpoint rolling 60s rate limits (design section 10) --
        # The window is per app_key, so it is shared through a ledger that
        # any other process on this machine (a restart, a blue-green
        # candidate) reads too. See `_RollingRequestLimiter`.
        ledger_dir = (Path(rate_ledger_dir) if rate_ledger_dir is not None
                      else _default_rate_ledger_dir())
        self._snapshot_limiter = _RollingRequestLimiter(
            snapshot_requests_per_60s,
            None if ledger_dir is None else ledger_dir / "option_snapshot.json")
        self._listing_limiter = _RollingRequestLimiter(
            listing_requests_per_60s,
            None if ledger_dir is None else ledger_dir / "option_list.json")

        # -- the held-position watch (HELD-WATCH-A). The watch reads between cycles through the
        # SAME `_snapshot_limiter` and so the same ledger file the scan counts on (a restart or a
        # blue-green candidate sees one window), and through a stock limiter of its own on the
        # separate stock endpoint. Everything below is memory the watch can lose: after a restart
        # the shared ledger still carries the window, the first scan re-teaches the reservation
        # its request count, and until then the watch is not asked to guess. --
        self._snapshot_cap = int(snapshot_requests_per_60s)
        self._log_snapshot_boot()
        self._stock_limiter = _RollingRequestLimiter(
            stock_requests_per_60s,
            None if ledger_dir is None else ledger_dir / "stock_snapshot.json")
        self._suspend_warm_while_held = bool(suspend_warm_while_held)
        self._watch_cap = int(watch_max_requests_per_60s)
        self._watch_noise = int(watch_noise_reserve)
        self._watch_sends: list[dt.datetime] = []
        self._watch_stock_sends: list[dt.datetime] = []
        # Option requests THIS scan has recorded on `_snapshot_limiter`, reset with
        # `_cycle_requests` but counting only that endpoint (the stock print and the listing are
        # other endpoints, other windows); `_scan_seq` says which scan the count belongs to.
        self._cycle_option_requests = 0
        # R1 step 1: this read's own account of how its option-snapshot requests ENDED, for the warm pass's guard:
        # how many outcomes the dispatcher read and how many of them were failures (anything but an answer, an empty
        # answer included as an answer: the timing line's own "failed" count). A read whose requests were not all read
        # (the one-at-a-time path, a replaced `_ask`) is not known to be clean. Zeroed with `_cycle_option_requests`;
        # independent of CHAIN_TIMING_RECORD (the record's proxy is never read here).
        self._cycle_outcomes_seen = 0
        self._cycle_failed_requests = 0
        # R1 step 1, fix round 1 (N9): requests of the SAME host that are not option snapshots and failed in this read: the stock print that
        # did not come back (the read then goes on with the previous book's spot) and a page of the listing refresh that could not be read.
        # They count as failed requests of the read, for the guard only. Zeroed per read.
        self._cycle_other_failed = 0
        # R1 step 1, fix round 1 (SF2): once ANY request of this host was answered "too many requests" (HTTP 429), the extra warm batches stay off
        # for the life of the process: the warm pass asks the fallback counts on every later read. Memory only; a restart forgets it. Set by the
        # dispatcher when one of this builder's own option requests ends in a 429 (`_note_request_outcome`), and by `_check_reader_rate_limits`
        # when the shared reader's own count of 429s (any request: a held read, an entry read, the stock print, the listing) has risen since
        # the builder was made. `_rate_limits_seen_at_boot` is that count then (None: the reader keeps none).
        self._rate_limit_latched = False
        self._rate_limits_seen_at_boot = self._reader_rate_limits()
        # R4: this scan's own account of how its option-snapshot requests went, for the one log line a
        # read writes (`_log_snapshot_read`): the most requests in flight at once, and the retries sent.
        self._cycle_peak_in_flight = 0
        self._cycle_retries_used = 0
        # F-N4 step 1: this read's request timings, for the one timing line. Record only.
        self._timing = _ReadTiming(0.0)
        self._scan_seq = 0
        self._k_seen_seq = 0
        self._scan_requests: collections.deque[int] = collections.deque(
            maxlen=WATCH_SCANS_REMEMBERED)
        self._warm_suspended = False

        # -- listing state, in memory; the file on disk is the restart path --
        self._listing_rows: list[ListingRow] | None = None
        self._listing_market_date: dt.date | None = None
        self._listing_fetched_at: dt.datetime | None = None
        self._cold_cursor: str | None = None
        self._cold_partial_raw: list[dict[str, Any]] = []
        self._cold_page_n = 0
        self._warm_refresh_market_date: dt.date | None = None
        self._warm_refresh_cursor: str | None = None
        self._warm_refresh_raw: list[dict[str, Any]] = []
        self._warm_refresh_started = False

        # -- per-contract memory, used only to steer next cycle's selection.
        # Pruned every cycle (`_prune_memory`): the builder lives for the
        # whole process, and a map keyed by every contract ever listed grows
        # for as long as the bot runs. --
        self._last_delta: dict[str, tuple[float, dt.datetime]] = {}
        self._atm_iv_by_expiry: dict[dt.date, float] = {}
        # The previous SHIPPED book's spot and the cycle it shipped on: the
        # design's fallback reference for SELECTION when this cycle's stock
        # snapshot fails (section 1). Never copied into a book.
        self._last_book_spot: tuple[float, dt.datetime] | None = None
        # Requests sent this cycle, every endpoint: the per-cycle log line.
        self._cycle_requests = 0
        # `self._clock()` at the start of the cycle now running, or `None`
        # outside one: what turns a cycle's `now` into the instant a request
        # actually leaves (`_dispatch_instant`) for the rate limiters.
        self._cycle_started: float | None = None

        # -- introspection only, for scripts/measure_webull_chain.py (design
        # section 7's arming gate). Never read by `fetch` itself, and never
        # part of the ChainSnapshot the router sees: `ChainSnapshot.quotes`
        # is hot and warm rows mixed with no tag saying which is which, so a
        # measurement that must be restricted to HOT rows (M1) or that needs
        # last cycle's ask/answer counts (M3) has nowhere else to read them
        # from. Reset to None at the start of every cycle `fetch` actually
        # runs (not a memoised repeat), and set once that cycle has asked its
        # hot band -- so a cycle refused on coverage is still observable,
        # and a cycle that raised or returned before asking reads None rather
        # than the previous cycle's counts. --
        self.last_cycle_stats: dict[str, Any] | None = None

        # -- the refusal reason, for a caller (WO-C) that reports it as the
        # source's health detail instead of a bare "no data" (design section
        # 5.3, point 5). Holds the line from the most recent REFUSED cycle
        # (a `None` return from `_fetch_uncached`) and is cleared back to
        # `None` the moment a cycle ships a book -- so a caller reading it
        # right after a success never sees a stale reason from minutes ago.
        # Untouched by a cycle that raises `SourceNotDue`: that is "nothing
        # was asked", a different case entirely, and the router's own
        # `attempt.error` or "not armed" detail covers it instead.
        self.last_refusal: str | None = None

        # -- the warm sweep cache and its staleness clocks. `_warm_last_asked`
        # orders the sweep (stalest-asked first); `_warm_received_at` is when
        # the cached answer ARRIVED, the only honest age for an answer the
        # vendor did not stamp. The two differ whenever a symbol is re-asked
        # and not answered. --
        self._warm_cache: dict[str, VendorQuote] = {}
        self._warm_last_asked: dict[str, dt.datetime] = {}
        self._warm_received_at: dict[str, dt.datetime] = {}
        # N23 P3: how many window contracts the last `_priority_symbols` left to the rest class as dear.
        self._last_prio_dear = 0

        # -- the per-cycle memo (design section 1, "a second fetch(now) with
        # the same now asks nothing") --
        self._memo_now: dt.datetime | None = None
        self._memo_result: ChainSnapshot | None = None
        self._memo_exc: SourceNotDue | None = None

    # -------------------------------------------------------------- fetch
    def fetch(self, now: dt.datetime) -> ChainSnapshot | None:
        """One cycle's book, or ``None`` on a degraded cycle.

        Raises :class:`~tbot.data.chain_router.SourceNotDue` -- the "nothing
        was asked" cases the router must not record as a failure -- when the
        reader's breaker is open (including one that opened on an unreadable
        listing page), when a cold listing ran out of budget or of its
        endpoint's rolling rate limit part-way through paging, and when no
        reference spot exists for selection (this cycle's stock snapshot
        failed and no book has shipped in the last 5 minutes). Raises
        ``ValueError``, before anything is asked, for a naive ``now``: a
        caller bug, not a venue state. The router catches both. Every other
        exception is caught and logged and the cycle returns ``None``: "a
        cycle never raises" applies to this source exactly as to every other.
        """
        if now.tzinfo is None:
            raise ValueError("webull chain: now must be timezone-aware")
        if self._memo_now == now:
            if self._memo_exc is not None:
                raise self._memo_exc
            return self._memo_result
        read_started = self._clock()                 # F-N4 step 1: for the timing line only
        self._timing = _ReadTiming(read_started)
        self.last_cycle_stats = None
        self._cycle_requests = 0
        self._cycle_option_requests = 0
        self._cycle_outcomes_seen = 0
        self._cycle_failed_requests = 0
        self._cycle_other_failed = 0
        self._cycle_peak_in_flight = 0
        self._cycle_retries_used = 0
        self._scan_seq += 1
        try:
            result = self._fetch_uncached(now)
        except SourceNotDue as exc:
            # Memoised too, not only a returned result: the router's own
            # cross-check calls every non-chosen fetcher with the SAME `now`,
            # including one that just raised `SourceNotDue` -- a cold
            # listing that ran out of budget mid-page, or a reference spot
            # that could not be read. Re-fetching from scratch on that second
            # call would resume paging the listing (or re-ask the stock
            # snapshot) all over again: Webull asked twice in one cycle,
            # exactly the mistake this per-cycle memo exists to prevent, just
            # reached from the failure side instead of the success side.
            self._memo_now = now
            self._memo_result = None
            self._memo_exc = exc
            raise
        except Exception as exc:
            log.exception("webull_chain: fetch failed unexpectedly; the "
                          "cycle continues without this source")
            # A refusal from an EARLIER cycle must not be read as the reason
            # this one returned `None` (WO-C verify N7). The type only: the
            # message may carry anything, and the traceback is in the log.
            self.last_refusal = (
                f"fetch failed unexpectedly ({type(exc).__name__}); "
                "see the log")
            result = None
        finally:
            # R4: one line a read, whatever the read's outcome (a book, a refusal, a raise).
            self._log_snapshot_read()
            self._log_snapshot_timing(read_started)
        self._memo_now = now
        self._memo_result = result
        self._memo_exc = None
        return result

    def _fetch_uncached(self, now: dt.datetime) -> ChainSnapshot | None:
        reason = self._reader.breaker_reason()
        if reason is not None:
            raise SourceNotDue(reason)

        started = self._clock()
        self._cycle_started = started
        budget_s = self._budget_s

        def budget_left() -> float:
            return budget_s - (self._clock() - started)

        listing = self._ensure_listing(now, budget_left)
        if listing is None:
            log.warning("webull_chain: no usable listing; refusing the cycle")
            self.last_refusal = "no usable listing"
            return None

        ref_spot, stock_print = self._reference_spot(now, budget_left)
        if ref_spot is None:
            raise SourceNotDue(
                "webull stock snapshot: no reference spot available")
        self._prune_memory(listing, now)

        # The cold-start probe (design section 5.3), BEFORE selection: a
        # freshly learned (and margined -- COLD_SKEW_MARGIN_IV) at-the-money
        # IV lets `select_universe`'s own hot pass estimate a realistic delta
        # for every expiry it covers, instead of the flat COLD_IV guess whose
        # deliberately wide band is what makes a cold restart's hot band too
        # big for the endpoint's rolling rate limit (section 5.1).
        probe_answers = self._probe_atm_iv(listing, ref_spot, now, budget_left)

        held = frozenset(self._held_provider()) if self._held_provider else (
            frozenset())
        # LONG-TERM-WARM: which held symbols should SUSPEND the warm sweep (HELD-WATCH-A,
        # below) is answered separately from which symbols get the unconditional hot-tier
        # guarantee above `select_universe` gives every held position -- the two must never be
        # the same variable. `held` keeps every held symbol, long-term included, so a held
        # long-term lot is still never left unquoted. A separate, narrower provider decides
        # warm suspension so a long-term lot alone does not also starve new long-term candidates
        # (see the suspend check below).
        warm_suspend_held = (
            frozenset(self._warm_suspend_held_provider())
            if self._warm_suspend_held_provider is not None else held)
        universe = select_universe(listing, ref_spot, self._atm_iv_by_expiry,
                                   now, held, self._band, self._last_delta,
                                   underlying=self._underlying)

        hot_symbols = [r.occ_symbol for r in universe.hot]
        # Probe answers join `hot_answers` rather than being asked again here
        # (point 3): only symbols the probe actually ANSWERED are excluded --
        # a probed symbol that got no answer still needs asking, exactly like
        # any other hot candidate nobody has data for yet.
        to_ask = [s for s in hot_symbols if s not in probe_answers]
        asked_answers, hot_dispatched = self._ask(
            to_ask, budget_left, now, request_cap=None)
        hot_answers = {**probe_answers, **asked_answers}
        asked_hot = len(universe.hot)
        # `hot_dispatched` (from `_ask`'s own second return value, previously
        # discarded here) is how many of `to_ask` actually left in a batch
        # this cycle -- it is SMALLER than `len(to_ask)` exactly when the
        # budget or the rolling rate limit cut the loop short. Surfaced on
        # the refusal path below (never changes `coverage` or the floor
        # itself) so a low-coverage cycle's cause -- ran out of time/limit
        # before asking everyone, vs. asked everyone and the vendor did not
        # answer -- is visible in the log instead of indistinguishable
        # (2026-11-04, live-session read-only finding: the two were
        # previously conflated into one number).
        hot_dispatched_total = len(probe_answers) + len(hot_dispatched)
        # Cache whatever was actually observed now, before the coverage
        # check below -- not only on a cycle that goes on to ship a book.
        # A cold start's COLD_IV estimate is deliberately wide (it must
        # COVER the true band, per COLD_IV's own docstring, so it also
        # selects extra contracts beyond it); it only narrows toward a
        # contract's real vendor delta once that contract has actually been
        # answered. A cycle whose hot band is wide enough that the
        # per-endpoint rate limit (B1) leaves it under HOT_MIN_COVERAGE
        # still answered SOME of it -- withholding that observation until
        # the whole cycle also clears the coverage floor would make a
        # cycle that is repeatedly just short of it never converge: nothing
        # it fetches would ever be remembered, so the next cycle re-asks the
        # identical, still-too-wide estimate forever. Harmless (a no-op) when
        # `hot_answers` is empty, so this runs unconditionally.
        self._learn_deltas(hot_answers, received_at=None, now=now)
        self._learn_atm_iv(hot_answers, ref_spot)
        answered_hot = sum(1 for r in universe.hot
                           if r.occ_symbol in hot_answers)
        # `asked_hot == 0` is NOT folded into a `0/0` division reaching a
        # default -- that is exactly the F1 failure this design exists to
        # fix, an optimistic default standing in for missing data (CLAUDE.md
        # "unknown is not zero"). A cycle whose selection produced no hot
        # candidates at all is an anomaly (a listing glitch, a spot glitch,
        # an upstream schema change per this module's own F9 caveat), never
        # a legitimately fully-covered, zero-quote book -- so it is scored
        # as 0% coverage, which the floor below always refuses, rather than
        # crashing on a division or defaulting to 100%. Doing this as ONE
        # check (not a separate early return before this one) means an empty
        # hot band and a partial hot band are refused by the exact same
        # guarded path, before either ever reaches the warm sweep below --
        # the mistake this guards against does not stop at "the final
        # snapshot is None": a cycle that reaches the warm sweep first still
        # spends a request nobody should have spent on an anomalous cycle.
        coverage = (answered_hot / asked_hot) if asked_hot else 0.0
        self.last_cycle_stats = {
            "hot_asked": asked_hot,
            "hot_answered": answered_hot,
            "hot_symbols": frozenset(hot_answers),
            "warm_asked": 0,
            "warm_answered": 0,
            # 9b, the warm tier's priority class. `prio_size` is how many warm contracts the band's
            # priority window named this read (0: it named none, or no window was given), `prio_asked`
            # and `prio_answered` how many of them were asked and answered. All `None`, never `0`,
            # until the warm pass has run (unknown is not zero). `prio_rows` is how many of them
            # the book holds, and the three ages are over those rows by the VENDOR's own stamp at
            # this read's ingest instant, which is what R9 reads (`None` when no row carries a usable
            # stamp). `prio_fetched_p90_s` is the 90th percentile of how long ago those rows
            # ARRIVED (this builder's own clock, `_warm_received_at`), so a vendor stamp that stopped
            # moving (old stamp, recent arrival) can be told from a slow rotation (both old).
            # `prio_unstamped` counts the rows whose stamp could not be used.
            "prio_size": None,
            "prio_asked": None,
            "prio_answered": None,
            "prio_rows": None,
            "prio_age_p50_s": None,
            "prio_age_p90_s": None,
            "prio_age_max_s": None,
            "prio_fetched_p90_s": None,
            "prio_unstamped": None,
            # N23 P3: how many window contracts were left to the rest class because their last cached
            # answer was above the band's `priority_max_ask` (0 with no cap or no window; `None` until
            # the warm pass has run).
            "prio_dear": None,
            # R1 (gap audit rank 7, record only): the warm batches this read sent, how many were
            # answered (at least one row came back) and how many returned NO ROW (a timed-out request,
            # an empty vendor answer or a worker that raised: not told apart), in all and by class. A class counts a batch once if the batch holds any of its
            # symbols, so a batch that straddles the two classes is counted in both and once in the
            # totals. All `None` until the warm pass has run and a book is being shipped (unknown is
            # not zero); see `_log_warm_batches`.
            "warm_batches_sent": None,
            "warm_batches_answered": None,
            "warm_batches_no_row": None,
            "prio_batches_sent": None,
            "prio_batches_no_row": None,
            "rest_asked": None,
            "rest_answered": None,
            "rest_batches_sent": None,
            "rest_batches_no_row": None,
            "rest_rows": None,
            # C5 (review, 20 Nov 2026): what the 4/2 split costs the REST of the warm tier. `warm_tier_size`
            # is how many contracts the selected warm tier has, `warm_rows_held` how many of them the
            # shipped book carries (cached rows included, fresh or carried). Both `None` until the warm pass
            # has run and a book is being shipped; set whether or not the band names a priority window.
            "warm_tier_size": None,
            "warm_rows_held": None,
            # R1 step 1 (26 Nov 2026), record only: which counts this read's warm pass used, and why. `warm_cap_used` is the
            # most warm batches it could ask and `warm_priority_used` how many of them were reserved for the priority window;
            # `warm_regime` is `clean` (9 and 7), `failed_read` (a request failed before the warm pass: an option request, the stock
            # print or a listing page: 6 and 4), `unknown_outcomes` (a request's outcome was not read, or none was: 6 and 4),
            # `slow_read` (every request answered, but the read had already used more than WARM_CLEAN_MAX_PRE_WARM_S: 6 and 4),
            # `rate_limited` (a 429 was seen, in this read or an earlier one, by this builder or by the shared reader: 6 and 4 until
            # the process restarts) or `suspended` (0: the sweep yields to a held lot); `pre_warm_failed_requests` is how many requests
            # failed before the pass, `None` when the outcomes were not all read; `pre_warm_s` is the seconds the read had used before
            # the pass. All `None` until the warm pass is reached (a read the hot floor refuses never reaches it).
            "warm_cap_used": None,
            "warm_priority_used": None,
            "warm_regime": None,
            "pre_warm_failed_requests": None,
            "pre_warm_s": None,
            "listing_size": len(listing),
            # `None`, never `0` (FU-2 round-2 verifier N1, "unknown is not
            # zero"): populated below, once this cycle's own answers have
            # joined `_last_delta` -- coverage against the TRADEABLE band
            # (F2.1) -- but ONLY on a cycle that clears the hot coverage
            # floor below and goes on to ship a book. A refused cycle never
            # reaches that point, and `0` here would read as "nothing is
            # tradeable" rather than "not computed this cycle".
            "tradeable": None,
            "tradeable_answered": None,
            # `None` until the cycle reads its ingest clock: how many answers
            # in the book carried a quote_time that is naive or ahead of this
            # machine's clock by more than `MAX_CLOCK_AHEAD_S`, and so were
            # read as unstamped (DATA-AGE F2). Not "0" on a refused cycle.
            "unusable_stamps_dropped": None,
        }
        if coverage < self._hot_min_coverage:
            if asked_hot == 0:
                log.warning(
                    "webull_chain: hot band asked nothing (0 candidates "
                    "selected); refusing the cycle rather than reporting "
                    "an empty book as fully covered and fresh")
                self.last_refusal = "hot band asked nothing (0 candidates selected)"
            else:
                log.warning(
                    "webull_chain: hot coverage %.0f%% (%d/%d) below the "
                    "%.0f%% floor (%d/%d of the selected symbols were "
                    "actually dispatched this cycle); refusing the cycle "
                    "rather than shipping a partial book", coverage * 100,
                    answered_hot, asked_hot, self._hot_min_coverage * 100,
                    hot_dispatched_total, asked_hot)
                self.last_refusal = (
                    f"hot coverage {coverage * 100:.0f}% "
                    f"({answered_hot}/{asked_hot}, "
                    f"{hot_dispatched_total}/{asked_hot} dispatched)")
            return None

        # Excludes anything the probe (or the hot ask above) already
        # answered: a probe symbol landing in the wider warm band -- an
        # expiry inside both the hot and warm DTE windows -- must not be
        # asked a second time here (point 3 again, from the warm side).
        #
        # 9b (18 Nov 2026): the warm candidates are split into the band's PRIORITY class (a window
        # the caller names; `long_term`'s pick window in app.py) and the rest, each stalest first.
        # With no priority window the first class is empty and `rest_targets` is exactly the old
        # `warm_targets`, so nothing changes for a caller that names none.
        warm_open = [r for r in universe.warm if r.occ_symbol not in hot_answers]
        prio_syms = self._priority_symbols(warm_open, ref_spot, now)
        prio_targets = self._stalest_first(
            [r.occ_symbol for r in warm_open if r.occ_symbol in prio_syms], now)
        rest_targets = self._stalest_first(
            [r.occ_symbol for r in warm_open if r.occ_symbol not in prio_syms], now)
        # HELD-WATCH-A: while a lot is held the warm sweep (wings and GEX only; no exit reads it)
        # yields its batches to the watch, which reads that lot between cycles from the same
        # window. Off by default in the constructor, so every other construction -- the tests, the
        # research replays -- sweeps exactly as before.
        #
        # LONG-TERM-WARM (4 Nov 2026): `warm_suspend_held`, not `held`. The held-watch record
        # this trades away is read-only research evidence
        # (`tests/test_nothing_in_the_trading_path_reads_the_held_watch_record`) -- no live
        # decision depends on it -- while the warm tier is live new-candidate data for every
        # strategy whose own target DTE sits past `hot_max_dte` (long-term's 14-90 days, since
        # tonight's hot-band narrowing to 21 days, LONG-TERM-WARM's own prior entry). Suspending
        # it for the research record's sake was free before tonight, because long-term's whole
        # DTE range sat inside the old `hot_max_dte=45` and never needed the warm tier at all.
        # It is no longer free: the live book showed `warm 0/0` on 155 of 254 cycles today (4 Nov
        # 2026, `logs/tbot.err.log`), each one while a position -- that day, long-term's own
        # first lot -- was held, which would have left long-term unable to find a SECOND
        # candidate (R20/R21 allow more than one open lot) for as long as the first stayed open.
        # app.py's `warm_suspend_held_provider` excludes a long-term-only lot from this check, so
        # the warm sweep (and so long-term's own next candidate) keeps running while nothing but
        # a long-term lot is held, and still suspends -- exactly as before -- the moment any
        # short-dated lot (opening_drive/macd_rsi/strategy_space) is open, preserving the
        # held-watch record for the holds it was actually measured against.
        pre_warm_s = self._clock() - started
        warm_cap, warm_priority_batches, warm_regime, warm_failed = self._warm_counts_for_this_read(pre_warm_s)
        if self._suspend_warm_while_held:
            suspended = bool(warm_suspend_held)
            if suspended:
                warm_cap = 0
                warm_regime = "suspended"
            if suspended != self._warm_suspended:
                self._warm_suspended = suspended
                log.info("webull_chain: warm sweep %s (held_watch_suspend_warm): the held "
                         "position is read between cycles from the same request window",
                         "suspended while a lot is held" if suspended else "resumed, the book is flat")
        self._log_warm_counts(warm_cap, warm_priority_batches, warm_regime, warm_failed, pre_warm_s)
        warm_to_ask = self._warm_slice(prio_targets, rest_targets, warm_cap, warm_priority_batches)
        warm_answers, warm_asked = self._ask(
            warm_to_ask, budget_left, now,
            request_cap=warm_cap)
        # Only the symbols that were actually inside a batch this cycle
        # dispatched to the reader are "just asked" -- `warm_to_ask` is the
        # slice this cycle *intended* to reach, and `_ask` can stop short of
        # it (budget exhausted, or `request_cap` batches already sent). A
        # symbol sliced in but never sent must stay exactly as stale as it
        # was, or `_stalest_first`'s ordering stops distinguishing "answered
        # this cycle" from "merely considered", and the unreached tail is
        # silently, indefinitely starved -- it never gets a cache entry, so
        # WARM_MAX_AGE_S (which only prunes rows that were once cached) never
        # flags the gap either.
        for sym in warm_asked:
            self._warm_last_asked[sym] = now
        self._warm_cache.update(warm_answers)
        for sym in warm_answers:
            self._warm_received_at[sym] = now
        self._prune_warm_cache(frozenset(r.occ_symbol for r in universe.warm),
                               now)
        self.last_cycle_stats["warm_asked"] = len(warm_asked)
        self.last_cycle_stats["warm_answered"] = len(warm_answers)
        self.last_cycle_stats["prio_size"] = len(prio_syms)
        self.last_cycle_stats["prio_dear"] = self._last_prio_dear
        self.last_cycle_stats["warm_tier_size"] = len(universe.warm)
        self.last_cycle_stats["prio_asked"] = sum(1 for s in warm_asked if s in prio_syms)
        self.last_cycle_stats["prio_answered"] = sum(1 for s in warm_answers if s in prio_syms)

        # `hot_answers` was already learned from above, before the coverage
        # check. The warm cache is re-read every cycle, not only when freshly
        # asked, but each cached delta keeps the instant it was FETCHED --
        # never this cycle's `now` and never the vendor's own stamp (F2.1):
        # re-dating it every cycle kept a many-minutes-old delta inside
        # DELTA_CACHE_MAX_AGE_S forever, and keying it to the vendor's stamp
        # on a delayed feed expired it before it was ever used once.
        self._learn_deltas(self._warm_cache,
                           received_at=self._warm_received_at, now=now)
        # At-the-money IV per expiry from EVERY near-the-money row now held:
        # this cycle's hot answers and the warm cache together. A warm-only
        # pass here used to overwrite, per expiry, the median the hot pass
        # had just computed -- discarding this cycle's own observations.
        self._learn_atm_iv({**self._warm_cache, **hot_answers}, ref_spot)

        # Coverage against the TRADEABLE band, not only the selected one
        # (F2.1, CLAUDE.md "rank only what you can buy"): `hot_asked` above
        # counts only what THIS cycle's selection pass, gated by
        # DELTA_CACHE_MAX_AGE_S, decided to ask about. A contract can be
        # genuinely tradeable -- its best ever-observed delta sits inside the
        # hot band -- and still have been missed by that pass (WB-2 verifier
        # P2: 11 of 350 such contracts on a delayed feed, before this
        # module's retention fix). Computed with this cycle's own answers
        # already folded into `_last_delta` above, so it reflects the most
        # informed view available, never a stale one.
        tradeable = self._tradeable_band(listing, ref_spot, now)
        self.last_cycle_stats["tradeable"] = len(tradeable)
        self.last_cycle_stats["tradeable_answered"] = sum(
            1 for sym in tradeable if sym in hot_answers)

        ingest_ts = self._wall_clock()
        # A vendor stamp ahead of this machine's clock by more than the repo's
        # own 30 s skew bound is a WRONG stamp, and a wrong stamp is an
        # unstamped row -- not age zero (DATA-AGE F2). Counted over everything
        # that goes into the book, hot and warm, and recorded: in the cycle
        # stats and in one log line, never dropped in silence.
        warm_only = {sym: a for sym, a in self._warm_cache.items()
                     if sym not in hot_answers}
        unusable_stamps = [
            a.quote_time for a in (*hot_answers.values(), *warm_only.values())
            if a.quote_time is not None
            and _usable_stamp(a.quote_time, ingest_ts) is None]
        self.last_cycle_stats["unusable_stamps_dropped"] = len(unusable_stamps)
        self.last_cycle_stats["warm_rows_held"] = len(warm_only)
        if unusable_stamps:
            aware = [s for s in unusable_stamps if s.tzinfo is not None]
            log.warning(
                "webull_chain: %d row(s) carried a quote_time that is naive or "
                "more than %.0fs ahead of this machine's clock (furthest %s); "
                "read as UNSTAMPED, never as age zero",
                len(unusable_stamps), MAX_CLOCK_AHEAD_S,
                (f"{max((s - ingest_ts).total_seconds() for s in aware):.0f}s"
                 if aware else "n/a"))
        quotable_hot = [a for a in hot_answers.values()
                        if a.quote.mid is not None]
        stamps = [s for a in quotable_hot
                  if (s := _usable_stamp(a.quote_time, ingest_ts)) is not None]
        if stamps:
            snapshot_ts = _median_ts(stamps)
            publisher_stamped, assumed_delay_s, age_basis = (
                self._worse_of_measured_and_declared(
                    quotable_hot, snapshot_ts, ingest_ts))
        else:
            # No quotable hot row carries a vendor quote_time at all.
            # `snapshot_ts = ingest_ts` with `publisher_stamped=True` would
            # report `data_age_s == 0.0` -- an invented, optimistic freshness
            # for a book whose true age was never measured (CLAUDE.md,
            # "unknown is not zero" / "missing data must never become
            # invented data"). Fall back to the venue's own DECLARED delay,
            # carried as a stated assumption via `assumed_delay_s` and
            # `publisher_stamped=False` -- the same mechanism
            # `chain.parse_cboe` already uses for `CBOE_DELAY_S` -- or refuse
            # the cycle outright when even that is unavailable, rather than
            # ship a book with a silently guessed age.
            declared = [a.delay_minutes for a in quotable_hot
                       if a.delay_minutes is not None]
            snapshot_ts = ingest_ts
            if declared:
                publisher_stamped = False
                assumed_delay_s = statistics.median(declared) * 60.0
                age_basis = "declared_delay"
                log.warning(
                    "webull_chain: no quotable hot row carries a quote_time; "
                    "falling back to the declared %.0fs delay as a stated "
                    "assumption rather than reporting zero age",
                    assumed_delay_s)
            else:
                log.warning(
                    "webull_chain: no quotable hot row carries a "
                    "quote_time or a declared delay; refusing the cycle "
                    "rather than reporting an unmeasured book as zero age")
                self.last_refusal = (
                    "no quotable hot row carries a quote_time or a "
                    "declared delay")
                if unusable_stamps:
                    # Say WHY the stamps are gone, because "carries no
                    # quote_time" is what a vendor outage reads as and this is
                    # a clock fault: it reaches /api/health as this line.
                    self.last_refusal += (
                        f" ({len(unusable_stamps)} row(s) carried a "
                        f"quote_time ahead of this machine's clock by more "
                        f"than {MAX_CLOCK_AHEAD_S:.0f}s, or naive, and were "
                        f"dropped as wrong stamps)")
                return None

        measured_age_s = max(0.0, (ingest_ts - snapshot_ts).total_seconds())
        hot_age_s = (measured_age_s if publisher_stamped
                    else measured_age_s + assumed_delay_s)

        # Every row is stamped with the VENDOR's own quote_time, never with
        # `now` or `ingest_ts`: a wing answered five minutes ago carries that
        # five-minute-old stamp forever, not the instant this cycle happened
        # to read it from the cache. `quoted_at` is never restamped on a
        # later cycle either, because the answer object in the warm cache --
        # not the quote alone -- is what a later cycle re-reads, and this
        # function is the only place that turns an answer into a stamped
        # quote.
        #
        # N22 (a), 20 Nov 2026, record only: each row also says whether it was FETCHED in this read or is
        # a copy CARRIED from the warm cache. A hot row, and a warm row answered in this read, were
        # fetched at this read's own START instant (`now`, as `_warm_received_at` is, not the moment the
        # answer arrived); a cached warm row that was not answered now is a copy, and its `fetched_at` is
        # the start of the read that fetched it (`_warm_received_at`, `None` when that is not known:
        # never this read's instant). The vendor stamp above is untouched, and nothing in the decision path
        # reads the two fields.
        hot_quotes = [_provenance(_stamped(a, ingest_ts), now, False)
                      for a in hot_answers.values()]
        warm_quotes = [
            _provenance(_stamped(a, ingest_ts),
                        now if sym in warm_answers else self._warm_received_at.get(sym),
                        sym not in warm_answers)
            for sym, a in warm_only.items()]
        all_quotes = [q for q in (*hot_quotes, *warm_quotes) if q.is_standard]

        spot = implied_spot(hot_quotes, snapshot_ts, reference=ref_spot)
        if spot is None:
            if stock_print is None:
                # The only reference this cycle is a PREVIOUS book's spot,
                # which the design allows for selection only (section 1).
                # Shipping it as this book's spot would present a number
                # from minutes ago as this cycle's underlying.
                log.warning(
                    "webull_chain: parity refused and this cycle has no "
                    "stock print; refusing rather than shipping a previous "
                    "cycle's spot as this book's")
                self.last_refusal = (
                    "parity refused and this cycle has no stock print")
                return None
            print_age_s = (
                (now - stock_print.quote_time).total_seconds()
                if stock_print.quote_time is not None else None)
            if hot_age_s > _SPOT_PAIRING_MAX_AGE_S:
                log.warning(
                    "webull_chain: parity refused and the hot book is "
                    "%.0fs old -- refusing to pair a delayed book with a "
                    "live stock print", hot_age_s)
                self.last_refusal = (
                    f"parity refused and the hot book is {hot_age_s:.0f}s old")
                return None
            if print_age_s is None or print_age_s > _SPOT_PAIRING_MAX_AGE_S:
                # The mirror case: a fresh book and a print that is old, or
                # of unknown age. Two instants in one snapshot either way.
                log.warning(
                    "webull_chain: parity refused and the stock print is %s "
                    "-- refusing to make it a fresh book's spot",
                    "unstamped" if print_age_s is None
                    else f"{print_age_s:.0f}s old")
                self.last_refusal = (
                    "parity refused and the stock print is " + (
                        "unstamped" if print_age_s is None
                        else f"{print_age_s:.0f}s old"))
                return None
            spot = stock_print.price

        # The book's own underlying is THIS cycle's stock print or nothing:
        # unknown is not a previous cycle's print.
        underlying_last = underlying_last_ts = None
        underlying_realtime: bool | None = None
        stock_age_s: float | None = None
        if stock_print is not None:
            underlying_last = stock_print.price
            underlying_last_ts = stock_print.quote_time
            if stock_print.quote_time is not None:
                stock_age_s = (now - stock_print.quote_time).total_seconds()
                if stock_age_s < -MAX_CLOCK_AHEAD_S:
                    # A print stamped ahead of this machine's clock by more
                    # than the skew bound measured nothing, so it is NOT
                    # "measured real-time": `None`, the label for a stamp that
                    # cannot be used. A LABEL only (DATA-AGE F2, refuter §3.4):
                    # `correction_available` reads `is not False`, so `None`
                    # permits exactly what `True` did, the shifted price is
                    # vetoed independently by the spot-disagreement guard, and
                    # the pairing check above still reads the print's own age.
                    underlying_realtime = None
                    log.warning(
                        "webull_chain: the stock print is stamped %.0fs ahead "
                        "of this machine's clock; it is not labelled "
                        "real-time", -stock_age_s)
                else:
                    underlying_realtime = stock_age_s <= MAX_STOCK_PRINT_REALTIME_AGE_S

        self._last_book_spot = (spot, now)
        # A book is shipping: any refusal reason from an earlier cycle is
        # stale the moment this one succeeds (design section 5.3, point 5).
        self.last_refusal = None
        declared = [a.delay_minutes for a in quotable_hot
                    if a.delay_minutes is not None]
        # (FU-2 round-2 verifier B1): computed and tested since F2.1, but
        # unread until this line -- CLAUDE.md, "a component that is built,
        # tested and never called is not a feature". Read from
        # `last_cycle_stats` rather than the local `tradeable`/`sum(...)`
        # above so the two can never drift.
        log.info(
            "webull_chain: hot %d/%d warm %d/%d tradeable %d/%d, "
            "%d requests in %.2fs, "
            "age %.0fs (%s: measured %s, declared %s), stock %s, "
            "spot %.2f",
            answered_hot, asked_hot, len(warm_answers), len(warm_asked),
            self.last_cycle_stats["tradeable_answered"],
            self.last_cycle_stats["tradeable"],
            self._cycle_requests, self._clock() - started, hot_age_s,
            age_basis,
            # An unstamped book has no measured age; its `snapshot_ts` is
            # the ingest instant, so the arithmetic would print "0s".
            (f"{measured_age_s:.0f}s" if stamps else "none"),
            (f"{statistics.median(declared) * 60.0:.0f}s" if declared
             else "none"),
            (f"{stock_age_s:.0f}s" if stock_age_s is not None
             else "unstamped" if stock_print is not None else "none"),
            spot)
        # 9b: the age of the priority rows, on its OWN line. The line above is the data-quality
        # monitor's (`webull_quality_monitor.py`, READ_OK, read for its hot/warm counts, request count
        # and age) and keeps its exact format; this one starts differently and matches none of the
        # monitor's patterns.
        self._log_warm_priority(prio_syms, warm_only, ingest_ts, now)
        # R1: the warm batches this read sent, answered and returned no row, by class, on a line of their own.
        # Record only: it reads what the pass already did and sends nothing.
        self._log_warm_batches(warm_asked, warm_answers, prio_syms, warm_only)

        # DATA-2 (21 Nov 2026), record only: how much of what this read SELECTED the book holds. Pure
        # set arithmetic over symbols already in hand: no request, no clock, nothing the book's rows or
        # any decision reads.
        book_scope = _book_scope(
            (*(r.occ_symbol for r in universe.hot), *(r.occ_symbol for r in universe.warm)),
            (*hot_answers, *warm_only))

        return ChainSnapshot(
            source=SOURCE_NAME,
            snapshot_ts=snapshot_ts,
            ingest_ts=ingest_ts,
            spot=spot,
            quotes=all_quotes,
            publisher_stamped=publisher_stamped,
            assumed_delay_s=assumed_delay_s,
            age_basis=age_basis,
            underlying_last=underlying_last,
            underlying_last_ts=underlying_last_ts,
            underlying_realtime=underlying_realtime,
            greeks_source="vendor",
            book_scope=book_scope,
        )

    # --------------------------------------------------- the held-position watch
    def hold_reason(self) -> str | None:
        """Why the watch must not ask right now, per the reader's breakers, or ``None``.

        ``None`` too when the reader has no watch path at all: that is reported by
        :meth:`refresh` as its own skip, not as a breaker. Never raises.
        """
        try:
            # Presence is asked by name and the call is a plain attribute call, so the
            # call graph sees the reader's method called (a `getattr`ed alias hid all three
            # from `validate_requirements --dead` and the build said so).
            if not callable(getattr(self._reader, "watch_hold_reason", None)):
                return None
            return self._reader.watch_hold_reason()
        except Exception:
            return "the reader's breaker state could not be read"

    def _keeps_trying(self) -> bool:
        """Is the reader's ``held_read_keep_trying`` mode ON (HELD-READ-EVERY-5S)? A reader without the flag, a fake
        or an older one, reads as OFF. Never raises."""
        try:
            reader = self._reader
            return hasattr(reader, "held_keep_trying") and reader.held_keep_trying is True
        except Exception:
            return False

    def watch_gate_reason(self) -> str | None:
        """Why the idle-gap loop must stop for the rest of this gap, or ``None`` (HELD-READ-EVERY-5S).

        With ``held_read_keep_trying`` OFF it is :meth:`hold_reason`, exactly: one open breaker stops the watch for
        the whole gap. With it ON it is ``None``: the loop keeps its 5 s step through a pause and through a wait,
        and a tick that may not send says why on its reading (:meth:`refresh` returns the reader's words as
        ``skipped``), so the held price keeps being asked for the moment the reader lets a request go. The stock
        print keeps the strict gate (:meth:`hold_reason`), and so does the MACD/RSI watcher's chain gate.
        Never raises."""
        if self._keeps_trying():
            return None
        return self.hold_reason()

    def _loop_hold_reason(self) -> str | None:
        """The gate of the held option request in :meth:`refresh`: the reader's watch-loop gate
        (:meth:`WebullQuotes.watch_loop_hold_reason`: the strict one with the mode OFF, the held read's own wait and
        refused-access hold with it ON), or :meth:`hold_reason` for a reader that has none. Never raises."""
        try:
            if callable(getattr(self._reader, "watch_loop_hold_reason", None)):
                return self._reader.watch_loop_hold_reason()
            return self.hold_reason()
        except Exception:
            return "the reader's breaker state could not be read"

    def _scan_reserve(self) -> int | None:
        """The option requests the scan will want next: the largest of its last few counts that
        asked anything, or ``None`` before the first scan has asked.

        Taken lazily, when the watch looks, from the count the finished scan left on
        :attr:`_cycle_option_requests` -- so :meth:`fetch` carries no new branch -- and only
        once per scan (:attr:`_scan_seq`). A scan that asked nothing (a breaker, a cold listing
        out of budget) says nothing about the next one and is not remembered.
        """
        if self._k_seen_seq != self._scan_seq:
            self._k_seen_seq = self._scan_seq
            if self._cycle_option_requests > 0:
                self._scan_requests.append(self._cycle_option_requests)
        return max(self._scan_requests) if self._scan_requests else None

    @staticmethod
    def _in_window(sends: list[dt.datetime], at: dt.datetime) -> int:
        t = at.timestamp()
        # Up to `_LEDGER_MAX_FUTURE_S` ahead still counts (a send stamped by a clock a little
        # ahead is held against the window, the safe direction); beyond that it is a stepped
        # clock, not a send, and the limiter ignores it for the same reason.
        return sum(1 for s in sends
                   if t - 60.0 < s.timestamp() <= t + _LEDGER_MAX_FUTURE_S)

    def refresh(self, symbols: Sequence[str], wall_now: dt.datetime, *,
                purpose: str = "held", with_stock: bool = True,
                budget_s: float | None = None,
                request_worst_s: float = 0.0) -> WatchRefresh:
        """Read these held contracts, and TSLA's print, between two cycles. Never waits.

        **What it is.** The data plane of the held-position watch: one batched option request for
        every symbol (at most :data:`SYMBOLS_PER_REQUEST` each; the paper account's cap of five
        positions is one request) and one stock print on its own endpoint. It reads, and returns
        what it read; it decides nothing and places nothing.

        **The budget it spends is the scan's.** It counts on the SAME :attr:`_snapshot_limiter`
        and so the same ledger file, which is what makes a restart or a blue-green candidate see
        one window. A request goes out only if BOTH hold:

        * the watch's own sends in the last 60 s, with this one, stay within
          ``min(ceiling, cap - K - reserve)``, where ``K`` is the scan's own request count
          (:meth:`_scan_reserve`): the scan asks first every cycle, so the watch is sized from
          what the scan needs, never the reverse;
        * the shared window, every process on the key, still has ``1 + reserve`` free after it,
          which is the same rule seen from the whole window and the one a foreign writer trips.

        A request the rule refuses is SKIPPED -- the next tick tries -- never waited for
        (CLAUDE.md: honour a limit by not asking). It is also skipped, with the reader's own
        words, while any breaker the reader holds is open.

        **Stamps are the wall clock of THIS call.** ``wall_now`` is the caller's real clock and
        later requests in one call are stamped ``wall_now`` plus the monotonic seconds spent in
        THIS call. :meth:`_dispatch_instant` is not used: it adds the seconds since the scan's
        :attr:`_cycle_started`, which :meth:`_fetch_uncached` sets and nothing resets, so
        between cycles it over-stamps by the seconds since the last scan and the window would
        count a send as many seconds younger than it is (``test_the_watch_stamped_a_request_
        with_the_cycle_s_start``).

        **A tick never outlives the gap it was given.** ``budget_s`` is the seconds the caller has
        before its next cycle is due and ``request_worst_s`` the longest one request can take
        (connect plus read timeout). A request is STARTED only if its worst case still fits in
        what is left of the budget; and the stock print is not asked at all on a tick whose
        option request returned nothing (a timeout the tick has already paid for once). With no
        budget the call is unbounded, as it always was.

        Only ``purpose="held"`` exists; any other is a skip, so the entry-ask refresh of the
        design note cannot be reached by accident. A naive ``wall_now`` is a caller bug and
        raises ``ValueError``, as :meth:`fetch` does for its own.
        """
        if wall_now.tzinfo is None:
            raise ValueError("webull chain: wall_now must be timezone-aware")
        t0 = self._clock()
        wanted = list(dict.fromkeys(str(s) for s in symbols if s))

        def result(**kw: Any) -> WatchRefresh:
            base: dict[str, Any] = {
                "asked_at": wall_now, "received_at": None, "answers": {}, "stock": None,
                "option_requests": 0, "stock_requests": 0, "skipped": None,
                "window_used": -1, "window_cap": self._snapshot_cap, "k_last": None,
                "watch_in_window": 0, "share": None, "purpose": purpose}
            base.update(kw)
            return WatchRefresh(**base)

        def elapsed_at() -> dt.datetime:
            return wall_now + dt.timedelta(seconds=max(0.0, self._clock() - t0))

        def no_room() -> str | None:
            """Why one more request's worst case does not fit the caller's gap, or ``None``."""
            if budget_s is None:
                return None
            left_s = budget_s - max(0.0, self._clock() - t0)
            if left_s >= request_worst_s:
                return None
            return (f"less than one request's worst case ({request_worst_s:g}s) is left before "
                    f"the next cycle is due ({max(0.0, left_s):.1f}s)")

        if purpose != "held":
            return result(skipped=f"purpose {purpose!r} is not built; only 'held' is")
        if not callable(getattr(self._reader, "watch_snapshot", None)):
            return result(skipped="the reader has no watch path")
        if not wanted:
            return result(skipped="nothing is held")
        keep = self._keeps_trying()
        why = self._loop_hold_reason()
        if why is not None:
            return result(skipped=why)
        k_last = self._scan_reserve()
        if k_last is None:
            if not keep:
                return result(skipped="no scan has asked yet, so the scan's own request count, "
                                      "which the reservation is sized from, is unknown")
            k_last = WATCH_UNKNOWN_SCAN_REQUESTS      # HELD-READ-EVERY-5S: assume the scan's worst case
        share = watch_share(k_last, self._watch_cap, self._snapshot_cap, self._watch_noise)
        batches = [wanted[i:i + SYMBOLS_PER_REQUEST]
                   for i in range(0, len(wanted), SYMBOLS_PER_REQUEST)]
        answers: dict[str, VendorQuote] = {}
        skipped: str | None = None
        sent = 0
        received_at: dt.datetime | None = None
        batch_asked: set[str] = set()
        for batch in batches:
            late = no_room()
            if late is not None:
                skipped = late
                break
            at = elapsed_at()
            own = self._in_window(self._watch_sends, at)
            if own + 1 > share:
                skipped = (f"the watch's share of the option window is spent ({own} of {share}: "
                           f"cap {self._snapshot_cap} - the scan's {k_last} - reserve "
                           f"{self._watch_noise}, ceiling {self._watch_cap})")
                break
            left = self._snapshot_limiter.remaining(at)
            # HELD-READ-EVERY-5S: with the mode ON the held request needs ONE request of the shared window (the
            # window's own cap is absolute); OFF it leaves the scan its jitter as before.
            needs = 1 if keep else 1 + self._watch_noise
            if left < needs:
                if keep:
                    skipped = (f"the shared option window has {left} of {self._snapshot_cap} left, "
                               f"and a held request needs one")
                else:
                    skipped = (f"the shared option window has {left} of {self._snapshot_cap} left, "
                               f"under the {needs} the watch needs to leave the "
                               f"scan its jitter")
                break
            # Counted BEFORE the request, in memory first, exactly as `_ask` does: nothing
            # below may fail in a way that forgets this send.
            self._snapshot_limiter.record(at)
            self._watch_sends.append(at)
            sent += 1
            try:
                got = self._reader.watch_snapshot(batch)
            except Exception as exc:            # the reader never raises; a fake might
                log.exception("webull_chain: the watch's reader raised")
                skipped = f"the reader raised {type(exc).__name__}"
                break
            # Only what was asked: a venue that returns a contract nobody holds does not get it
            # published (it would sit in the reading's marks, unfiltered and unasked-for).
            batch_asked.update(batch)
            answers.update({sym: ans for sym, ans in got.items() if sym in batch_asked})
            received_at = elapsed_at()
            if keep and not got:
                # HELD-READ-EVERY-5S: a request that failed says how long and why the held price is old
                # (the failure episode), or why the next one waits (a rate limit, a refusal of access)
                words = self._reader.held_status_words() if hasattr(
                    self._reader, "held_status_words") else None
                words = words or self._loop_hold_reason()
                if words:
                    skipped = words
            if self._loop_hold_reason() is not None:
                break                           # that answer failed and shut a breaker: stop
        self._watch_sends = [s for s in self._watch_sends
                             if s.timestamp() > wall_now.timestamp() - 120.0]

        stock: StockPrint | None = None
        stock_sent = 0
        stock_skipped: str | None = None
        if (with_stock and callable(getattr(self._reader, "watch_stock_snapshot", None))
                and self.hold_reason() is None):
            at = elapsed_at()
            own_stock = self._in_window(self._watch_stock_sends, at)
            if sent and not answers:
                # A tick whose option request came back with nothing has paid for a timeout (or
                # met a venue that is not answering well): the stock print waits for the next one.
                stock_skipped = ("the option request returned nothing, so the stock print is "
                                 "not asked on this tick")
            elif no_room() is not None:
                stock_skipped = no_room()
            elif own_stock + 1 > self._watch_cap:
                stock_skipped = (f"the watch's own stock ceiling is spent ({own_stock} of "
                                 f"{self._watch_cap})")
            elif self._stock_limiter.remaining(at) < 1:
                stock_skipped = "the stock endpoint's window is spent"
            else:
                self._stock_limiter.record(at)
                self._watch_stock_sends.append(at)
                stock_sent = 1
                try:
                    stock = self._reader.watch_stock_snapshot(self._underlying)
                except Exception:
                    log.exception("webull_chain: the watch's stock read raised")
                    stock = None
            self._watch_stock_sends = [s for s in self._watch_stock_sends
                                       if s.timestamp() > wall_now.timestamp() - 120.0]
        end = elapsed_at()
        return result(
            received_at=received_at, answers=answers, stock=stock,
            option_requests=sent, stock_requests=stock_sent,
            skipped=skipped,
            window_used=self._snapshot_cap - self._snapshot_limiter.remaining(end),
            k_last=k_last, share=share, stock_skipped=stock_skipped,
            watch_in_window=self._in_window(self._watch_sends, end))

    # ------------------------------------------------------------- asking
    def _dispatch_instant(self, now: dt.datetime) -> dt.datetime:
        """The instant a request made right now leaves, for the rate limiters.

        ``now`` is the cycle's start; a request made late in a slow cycle goes
        out after it, and the vendor counts it when it arrives. Counting it at
        ``now`` would let the window forget it up to :data:`BUDGET_S` seconds
        early. Outside a cycle (a direct call in a test) it is ``now``."""
        if self._cycle_started is None:
            return now
        elapsed = max(0.0, self._clock() - self._cycle_started)
        return now + dt.timedelta(seconds=elapsed)

    def _ask(
        self, symbols: list[str], budget_left: Callable[[], float],
        now: dt.datetime, *, request_cap: int | None,
    ) -> tuple[dict[str, VendorQuote], list[str]]:
        """Answers, and every symbol that was actually inside a dispatched
        batch -- not merely the caller's full candidate list.

        The two differ exactly when a batch loop breaks early (the budget ran
        out, ``request_cap`` batches are already sent, or the endpoint's
        rolling 60-second rate limit is spent): the later batches' symbols
        were never handed to :meth:`ChainReader.snapshot` at all, so a caller
        that needs to know what was *attempted* (as opposed to what was
        merely *selected*) must use the second return value, never the
        length of the list it passed in.

        Callers dispatch the hot band before the warm one every cycle, and
        both draw on the same :attr:`_snapshot_limiter` -- so hot always gets
        first claim on whatever the endpoint's rolling window still allows
        this cycle, and warm gets only what is left (design section 10's
        B1 fix: "hot takes priority, warm gets whatever remains").

        **R4 (17 Nov 2026): one request at a time, or up to** :data:`CHAIN_CONCURRENCY`
        **in flight.** At 1, or with a reader that lacks ``snapshot_attempt`` and
        ``settle_snapshot_attempt``, this is :meth:`_ask_serial`, the loop as it always
        was. Above 1 it is :meth:`_ask_parallel`. The signature and the two return values
        are the same either way (``scripts/measure_webull_chain.py`` overrides this method
        and a test fails the build if the signature drifts).
        """
        if self._chain_concurrency > 1 and self._reader_counts_in_order():
            return self._ask_parallel(symbols, budget_left, now, request_cap=request_cap)
        before = self._cycle_option_requests
        try:
            return self._ask_serial(symbols, budget_left, now, request_cap=request_cap)
        finally:
            # For the read line only; `_ask_serial` itself is untouched by R4.
            if self._cycle_option_requests > before:
                self._cycle_peak_in_flight = max(self._cycle_peak_in_flight, 1)

    def _ask_serial(
        self, symbols: list[str], budget_left: Callable[[], float],
        now: dt.datetime, *, request_cap: int | None,
    ) -> tuple[dict[str, VendorQuote], list[str]]:
        """The loop as it was before R4: one request at a time, on this thread. The rollback
        (:data:`CHAIN_CONCURRENCY` at 1) runs exactly this."""
        out: dict[str, VendorQuote] = {}
        asked: list[str] = []
        batches = [symbols[i:i + SYMBOLS_PER_REQUEST]
                  for i in range(0, len(symbols), SYMBOLS_PER_REQUEST)]
        for requests, batch in enumerate(batches):
            if budget_left() <= 0:
                break
            if request_cap is not None and requests >= request_cap:
                break
            at = self._dispatch_instant(now)
            if self._snapshot_limiter.remaining(at) <= 0:
                # Honoured by not asking, never by sleeping: the unreached
                # batches simply wait for a later cycle, once this rolling
                # window has room again.
                log.warning(
                    "webull_chain: option-snapshot endpoint's rolling "
                    "60s rate limit spent; %d of %d batches left unasked "
                    "this cycle", len(batches) - requests, len(batches))
                break
            asked.extend(batch)
            self._snapshot_limiter.record(at)
            self._cycle_requests += 1
            self._cycle_option_requests += 1
            answered = self._reader.snapshot(batch)
            for sym, ans in answered.items():
                out[sym] = ans
        return out, asked

    def _note_request_outcome(self, attempt: Any) -> None:
        """Count one finished option request for the warm pass's guard (R1 step 1): read, and a failure when it did not
        end in an answer. The rule is the timing line's own (:func:`_outcome_kind`): an ``ok`` answer and an ``empty`` answer
        (a valid reply with nothing in it) are not failures; a timeout, a connection error, a server error, a 429, an
        unclassified failure and a worker that raised (``None``) are. A 429 also latches the extra warm batches off for the life of the
        process (fix round 1, SF2). Called on the dispatcher thread, once per request, for every request ``_ask_parallel`` sends,
        retries included. Never raises: a fault here leaves the outcome UNREAD, which the guard reads as "not known to be clean"."""
        try:
            kind = _outcome_kind(attempt)
            self._cycle_outcomes_seen += 1
            if kind not in ("ok", "empty"):
                self._cycle_failed_requests += 1
            if kind == _RATE_LIMIT_KIND:
                self._latch_rate_limit("one of this read's option requests")
        except Exception:
            pass

    def _reader_rate_limits(self) -> int | None:
        """How many HTTP 429 answers the shared reader says it recorded (``rate_limits_seen``), or ``None`` when it keeps no count (a fake,
        an older reader). Never raises."""
        try:
            count = getattr(self._reader, "rate_limits_seen", None)
        except Exception:
            return None
        return count if isinstance(count, int) and not isinstance(count, bool) else None

    def _check_reader_rate_limits(self) -> None:
        """Latch when the shared reader's count of 429s has risen since this builder was made: a request of ANOTHER caller (a held read, an
        entry read, the stock print, the listing) was told "too many requests", and he was told the extra reading "stops at once on any" such answer."""
        seen, boot = self._reader_rate_limits(), self._rate_limits_seen_at_boot
        if seen is not None and (boot is None or seen > boot):
            self._latch_rate_limit("a request of the shared reader")

    def _latch_rate_limit(self, source: str) -> None:
        """From now on every warm pass asks the fallback counts, until the process restarts; one WARNING when it starts. Never raises."""
        if self._rate_limit_latched:
            return
        self._rate_limit_latched = True
        with contextlib.suppress(Exception):          # a fault in the log must never stop a read
            log.warning("webull_chain: warm counts: Webull answered 'too many requests' (HTTP 429) to %s; from this read on every warm pass asks "
                        "%d batches, %d for the window, and not the clean read's %d and %d, until the process restarts (R1 step 1: the extra "
                        "reading stops at once on any such answer and stays off)", source, self._warm_requests_fallback,
                        self._warm_priority_fallback, self._warm_requests_per_cycle, self._warm_priority_batches)

    def _warm_counts_for_this_read(self, pre_warm_s: float = 0.0) -> tuple[int, int, str, int | None]:
        """The warm pass's counts for THIS read, decided before it runs: ``(batches, priority batches, regime, failed)``.

        **R1 step 1 (26 Nov 2026), with fix round 1.** In this order. ``rate_limited``: a 429 was seen by this builder or by the shared reader, in
        this read or any earlier one (the latch): today's 6 with 4, until the process restarts. ``unknown_outcomes``: some request's outcome was
        not read, or none was (the one-at-a-time path, which cannot see one; a reader without the ordered calls; an ``_ask`` that is replaced and
        counts nothing): today's 6 with 4, and ``failed`` is ``None``, never 0. Unknown is not clean: a read is clean only on POSITIVE evidence,
        at least one outcome read and every request sent read. ``failed_read``: a request failed before the pass (an option request, the stock
        print that did not come back, a listing page that could not be read): today's 6 with 4. ``slow_read``: nothing failed, but the read had
        already used more than :data:`WARM_CLEAN_MAX_PRE_WARM_S`: today's 6 with 4. ``clean``: the clean pair, 9 with 7. Pure over this read's
        counters and the time it was given; the failures of the warm pass itself change nothing here (they come after), and the next read
        starts from zero (the latch aside)."""
        self._check_reader_rate_limits()
        fallback = (self._warm_requests_fallback, self._warm_priority_fallback)
        known = self._cycle_outcomes_seen > 0 and self._cycle_outcomes_seen == self._cycle_option_requests
        failed = (self._cycle_failed_requests + self._cycle_other_failed) if known else None
        if self._rate_limit_latched:
            return fallback[0], fallback[1], "rate_limited", failed
        if not known:
            return fallback[0], fallback[1], "unknown_outcomes", None
        if failed:
            return fallback[0], fallback[1], "failed_read", failed
        if not pre_warm_s <= WARM_CLEAN_MAX_PRE_WARM_S:      # `not <=`: a time that is not a number is not fast
            return fallback[0], fallback[1], "slow_read", 0
        return self._warm_requests_per_cycle, self._warm_priority_batches, "clean", 0

    def _reader_has_ordered_calls(self) -> bool:
        """True when the reader has ``snapshot_attempt`` and ``settle_snapshot_attempt``. Says
        nothing and changes nothing (the boot line asks it; :meth:`_reader_counts_in_order`
        adds the one-time warning)."""
        reader = self._reader
        return (callable(getattr(reader, "snapshot_attempt", None))
                and callable(getattr(reader, "settle_snapshot_attempt", None)))

    def _log_snapshot_boot(self) -> None:
        """The boot line (R4): what this builder will really do with option-snapshot requests.

        Written from the builder's OWN values, once, as the builder is made, so a log reader can
        tell a build that runs the pool from one that fell back to one request at a time.
        ``in flight`` is the number the dispatcher will keep, which is 1 when
        :data:`CHAIN_CONCURRENCY` is 1 or the reader lacks ``snapshot_attempt`` and
        ``settle_snapshot_attempt``; ``retries`` is the number of retries that can really happen,
        which is 0 at 1 in flight (the old loop asks nothing twice); ``cap`` is the option-snapshot
        window, requests a minute. Never raises: a log line must not stop a build."""
        try:
            wide = self._chain_concurrency > 1 and self._reader_has_ordered_calls()
            in_flight = self._chain_concurrency if wide else 1
            retries = self._chain_retries if wide else 0
            note = ""
            if self._chain_concurrency > 1 and not wide:
                note = (f" (configured {self._chain_concurrency}; the reader cannot count in "
                        "send order, so one request at a time)")
            log.info("webull_chain: option snapshots at boot: in flight %d, retries %d, "
                     "cap %d a minute%s", in_flight, retries, self._snapshot_cap, note)
        except Exception:
            log.warning("webull_chain: could not write the option-snapshot boot line")

    def _log_snapshot_read(self) -> None:
        """The read line (R4): how this read's option-snapshot requests went.

        One line a read, written by :meth:`fetch` however the read ended: the most requests in
        flight at once (sent and not yet collected by the dispatcher; 1 on the one-at-a-time
        path), the retries the read used and the option requests it sent, retries included. Without it a log reader cannot tell the pool from the
        old loop. A read that sent no option request (the breaker was open, the listing was
        unreadable) has none to describe and writes nothing. Never raises."""
        try:
            if self._cycle_option_requests <= 0:
                return
            log.info("webull_chain: option snapshots this read: in flight %d, retries used %d, "
                     "requests %d", self._cycle_peak_in_flight, self._cycle_retries_used,
                     self._cycle_option_requests)
        except Exception:
            log.warning("webull_chain: could not write the option-snapshot read line")

    def _snapshot_timing_text(self, elapsed: float) -> str:
        """The timing line's words (F-N4 step 1). Pure over this read's :class:`_ReadTiming`; every
        figure the read did not measure is ``none`` or ``n/a``, never zero."""
        t = self._timing
        picked = sorted(t.picked)
        took = sorted(p[5] for p in picked)
        requests = self._cycle_option_requests
        if t.watched:
            failed = str(sum(1 for p in picked if p[2] not in ("ok", "empty")))
        else:
            failed = "0" if requests <= 0 else "n/a"
        pool = "n/a" if t.pool_s is None else f"{t.pool_s:.2f}s"
        if took:
            spread = (f"p50 {_percentile(took, 0.5):.2f} p90 {_percentile(took, 0.9):.2f} "
                      f"max {took[-1]:.2f}")
            ticket, n, kind, attempt, offset, _secs = max(picked, key=lambda p: (p[5], -p[0]))
            slowest = (f"ticket {ticket} of {t.sent} ({n} symbols, {kind}, attempt {attempt}, "
                       f"sent +{offset:.1f}s)")
        else:
            spread, slowest = "none", "none"
        over = sum(1 for secs in took if secs > LONG_REQUEST_S)
        lag = "none" if t.wake_lag_max_s is None else f"{t.wake_lag_max_s:.2f}s"
        wall = "none" if t.wake_wall_max_s is None else f"{t.wake_wall_max_s:.2f}s"
        return (f"webull_chain: snapshot timing: read {elapsed:.2f}s, pool {pool}, requests {requests} "
                f"(failed {failed}), request seconds {spread}, slowest {slowest}, over "
                f"{LONG_REQUEST_S:g}s {over}, wake samples {t.wake_samples} lag max {lag} wall {wall} "
                f"late {t.late_wakes}")

    def _log_snapshot_timing(self, read_started: float) -> None:
        """The timing line (F-N4 step 1): one INFO line for a read that sent an option request, or
        took more than :data:`SLOW_READ_LINE_S`. It starts ``webull_chain: snapshot timing`` and
        matches none of the data-quality monitor's, the board's, the digest's or the scripts'
        patterns; the three lines they read are not edited. Record only. Never raises."""
        try:
            if not CHAIN_TIMING_RECORD:
                return
            elapsed = max(0.0, self._clock() - read_started)
            if self._cycle_option_requests <= 0 and elapsed <= SLOW_READ_LINE_S:
                return
            log.info("%s", self._snapshot_timing_text(elapsed))
        except Exception:
            log.warning("webull_chain: could not write the snapshot timing line")

    def _reader_counts_in_order(self) -> bool:
        """Does the reader have the two calls the breaker rule needs?

        ``snapshot_attempt`` (send one request, count nothing) and
        ``settle_snapshot_attempt`` (count it, from one thread, in send order). A reader
        without them (a wrapper, a test fake) is asked one request at a time, and the log
        says so once: parallel requests counted in the order they arrive can open the breaker
        where one at a time would not."""
        if self._reader_has_ordered_calls():
            return True
        if not self._ordered_warned:
            self._ordered_warned = True
            log.warning(
                "webull_chain: CHAIN_CONCURRENCY is %d but the reader has no "
                "snapshot_attempt/settle_snapshot_attempt; asking one batch at a time",
                self._chain_concurrency)
        return False

    def _ask_parallel(
        self, symbols: list[str], budget_left: Callable[[], float],
        now: dt.datetime, *, request_cap: int | None,
    ) -> tuple[dict[str, VendorQuote], list[str]]:
        """:meth:`_ask` with up to :attr:`_chain_concurrency` requests in flight (R4).

        **Threads.** This thread, the dispatcher, does everything except the request itself:
        the budget check, the ``request_cap`` check, the breaker check, :attr:`_snapshot_limiter`
        (``remaining`` then ``record``, one step, before the request leaves), the cycle's
        counters, the retry decision and the counting of outcomes toward the reader's breaker.
        A worker thread runs :meth:`ChainReader.snapshot_attempt` and nothing else. So the
        limiter, the counters and every local below are touched by one thread; the worker's
        own state is the reader's (its breaker lock, its client lock).

        **Order.** Fresh batches are dispatched in batch order. A retry waits until every fresh
        batch has gone, so a slow vendor never delays the rest of the band for one batch. Each
        request gets a ticket in dispatch order. Outcomes are counted toward the breaker in
        TICKET order, whatever order they arrive in, and counting stops once the breaker
        opens: what is still in flight behind the opening request keeps its rows but is not
        counted (the old loop would never have sent it, and a stray answer must not close a
        429's 900 seconds). The breaker is therefore told what it was told one request at a
        time, for the same sequence of answers.

        **Retry.** A batch whose request TIMED OUT and returned nothing is asked again, up to
        :attr:`_chain_retries` times (:data:`CHAIN_RETRIES`). A retry is a request: it is
        counted in the window and the cycle's counters like any other, and only goes while the
        budget, the window, ``request_cap`` and the breaker allow. Any other failure, an empty
        answer included, is not retried.

        **Stops.** Nothing new is dispatched once the budget is gone, the window is spent,
        ``request_cap`` requests have gone, the breaker is open, or a finished request was
        answered with a rate limit (HTTP 429). Requests already in flight finish on their own read
        timeout, so the call returns at most one request's worst case after the last dispatch.

        **A rate-limit answer stops the sending at once (item 13, 18 Nov 2026).** The breaker is
        told in TICKET order, so a 429 on request k is not counted until every request before it
        has come back, and until then the breaker is still shut. Before this stop the dispatcher
        sent fresh batches and queued retries in that gap, after the vendor had said stop. Now the
        moment a finished request is a 429, nothing more is dispatched in this call and nothing is
        retried (a retry queued earlier stays unsent). The requests already in flight finish, keep
        their rows, and every outcome, the 429 included, is still counted in send order exactly as
        before, so the breaker is told what it was always told. Not locked to paper in code, like
        the rest of R4.

        **A worker that raises** (``snapshot_attempt`` itself raising: the real reader turns every
        venue failure into an attempt with ``error`` set, so this is a fault in our own code, in
        reading an answer, or an oversize batch) returns no rows for that batch, is not asked
        again and is NOT counted toward the reader's breaker: the breaker means "this host is not
        answering", and a code fault says nothing about the host. Counting would let three such
        faults open a pause that the dashboard reports as an outage. The other tickets are counted
        in send order around it. The log line says so.

        **The result** is assembled in batch order, so the same answers give the same book as
        :meth:`_ask_serial`.
        """
        out: dict[str, VendorQuote] = {}
        asked: list[str] = []
        batches = [symbols[i:i + SYMBOLS_PER_REQUEST]
                   for i in range(0, len(symbols), SYMBOLS_PER_REQUEST)]
        if not batches:
            return out, asked
        width = self._chain_concurrency

        def send(batch: list[str]) -> Any:
            # The worker's whole job. A raise stops here: that batch returns no rows and is NOT
            # counted toward the reader's breaker (see the docstring's "A worker that raises"). Only
            # the type is logged, because the text of an exception from a credentialed call may
            # carry a credential (the reader redacts its own).
            try:
                return self._reader.snapshot_attempt(batch)
            except Exception as exc:
                log.warning("webull_chain: a snapshot batch of %d raised %s; the batch returns "
                            "no rows and is not counted toward the reader's breaker",
                            len(batch), type(exc).__name__)
                return None

        answers: dict[int, dict[str, VendorQuote]] = {}      # batch index -> its rows
        in_flight: dict[cf.Future, tuple[int, int]] = {}     # future -> (ticket, batch index)
        finished: dict[int, Any] = {}                        # ticket -> attempt (None: raised)
        retries: collections.deque[int] = collections.deque()
        retried: dict[int, int] = {}   # batch index -> retries queued so far
        next_fresh = 0          # the next batch that has not been sent
        sent = 0                # requests this call has dispatched, retries included
        next_count = 0          # the next ticket to count toward the breaker
        breaker_opened = False  # once true, nothing more is counted and nothing more is sent
        rate_limited = False    # once true (a finished request was a 429), nothing more is sent
        stop = False
        lanes = self._new_lanes(width)
        if CHAIN_TIMING_RECORD:
            # F-N4 step 1: a proxy that stamps each request and changes nothing (see `_TimedLanes`).
            lanes = _TimedLanes(lanes, self._clock, self._timing)
        try:
            while True:
                while (not stop and len(in_flight) < width
                       and (next_fresh < len(batches) or retries)):
                    # Checked right before the request leaves, after any wait for a free lane.
                    if budget_left() <= 0:
                        stop = True
                        break
                    if request_cap is not None and sent >= request_cap:
                        stop = True
                        break
                    if breaker_opened or self._reader.breaker_reason() is not None:
                        stop = True
                        break
                    at = self._dispatch_instant(now)
                    if self._snapshot_limiter.remaining(at) <= 0:
                        # Honoured by not asking, never by sleeping (see `_ask_serial`).
                        log.warning(
                            "webull_chain: option-snapshot endpoint's rolling "
                            "60s rate limit spent; %d of %d batches left unasked "
                            "this cycle%s", len(batches) - next_fresh, len(batches),
                            f" (and {len(retries)} retries not sent)" if retries else "")
                        stop = True
                        break
                    if next_fresh < len(batches):
                        index = next_fresh
                        next_fresh += 1
                        asked.extend(batches[index])
                    else:
                        index = retries.popleft()
                        self._cycle_retries_used += 1
                    self._snapshot_limiter.record(at)
                    self._cycle_requests += 1
                    self._cycle_option_requests += 1
                    in_flight[lanes.start(send, batches[index])] = (sent, index)
                    sent += 1
                    self._cycle_peak_in_flight = max(self._cycle_peak_in_flight, len(in_flight))
                if not in_flight:
                    break
                done = lanes.wait_first(set(in_flight))
                for fut in sorted(done, key=lambda f: in_flight[f][0]):
                    ticket, index = in_flight.pop(fut)
                    try:
                        attempt = fut.result()
                    except Exception:     # `send` already turns a raise into None
                        attempt = None
                    finished[ticket] = attempt
                    self._note_request_outcome(attempt)
                    if attempt is None:
                        continue
                    if getattr(attempt, "kind", None) == _RATE_LIMIT_KIND and not rate_limited:
                        # The vendor said stop. It is counted later, in send order, like any
                        # outcome; but the sending stops NOW, not when the count reaches it.
                        rate_limited = True
                        stop = True
                        log.warning(
                            "webull_chain: a snapshot request was answered with a rate limit "
                            "(HTTP 429); nothing more is sent this read (%d request(s) still "
                            "in flight, %d retr%s not sent)", len(in_flight), len(retries),
                            "y" if len(retries) == 1 else "ies")
                    if attempt.answers:
                        answers.setdefault(index, {}).update(attempt.answers)
                    elif (attempt.timed_out and not rate_limited
                          and retried.get(index, 0) < self._chain_retries):
                        retried[index] = retried.get(index, 0) + 1
                        retries.append(index)
                while next_count in finished:
                    attempt = finished.pop(next_count)
                    next_count += 1
                    if attempt is None or breaker_opened:
                        continue
                    try:
                        self._reader.settle_snapshot_attempt(attempt)
                        breaker_opened = self._reader.breaker_reason() is not None
                    except Exception as exc:
                        log.warning("webull_chain: could not count a snapshot outcome toward "
                                    "the breaker (%s)", type(exc).__name__)
        finally:
            lanes.close()
        for index in sorted(answers):
            out.update(answers[index])
        return out, asked

    # --------------------------------------------------------- cold probe
    def _missing_atm_expiries(
        self, listing: Sequence[ListingRow], now: dt.datetime,
    ) -> list[dt.date]:
        """Every expiry within :attr:`_band`'s hot DTE window, present in
        today's listing, that this builder has not yet learned an
        at-the-money IV for (design section 5.3, point 1: "any expiry within
        hot_max_dte has no at-the-money IV learned").

        Sorted, so the probe's own request order -- and therefore which
        symbols land in which batch -- is deterministic across identical
        inputs, exactly like :func:`select_universe`'s own ordering.
        """
        asof = market_date(now)
        seen: set[dt.date] = set()
        missing: list[dt.date] = []
        for row in listing:
            if row.expiry in seen:
                continue
            dte = (row.expiry - asof).days
            if not (0 <= dte <= self._band.hot_max_dte):
                continue
            seen.add(row.expiry)
            if row.expiry not in self._atm_iv_by_expiry:
                missing.append(row.expiry)
        return sorted(missing)

    @staticmethod
    def _probe_symbols_for(
        listing: Sequence[ListingRow], expiries: frozenset[dt.date],
        ref_spot: float,
    ) -> list[str]:
        """The OCC symbol(s) at the listed strike nearest ``ref_spot``, for
        every expiry in ``expiries`` -- design section 5.3, point 1: "the
        call and put at the listed strike nearest ref_spot for each such
        expiry". Both legs when the listing carries both at that strike, one
        leg when it does not (an unusual listing is served honestly rather
        than skipped outright)."""
        by_expiry: dict[dt.date, list[ListingRow]] = {}
        for row in listing:
            if row.expiry in expiries:
                by_expiry.setdefault(row.expiry, []).append(row)
        symbols: list[str] = []
        for expiry in sorted(expiries):
            rows = by_expiry.get(expiry)
            if not rows:
                continue
            nearest_strike = min(rows, key=lambda r: abs(r.strike - ref_spot)).strike
            for row in rows:
                if row.strike == nearest_strike:
                    symbols.append(row.occ_symbol)
        return symbols

    def _probe_atm_iv(
        self, listing: Sequence[ListingRow], ref_spot: float, now: dt.datetime,
        budget_left: Callable[[], float],
    ) -> dict[str, VendorQuote]:
        """The cold-start probe (design section 5.3): ask the near-the-money
        legs of every expiry this builder has no at-the-money IV for yet,
        before selection runs, so :func:`select_universe`'s own hot pass
        estimates delta from a real (margined) vendor IV rather than the
        flat :data:`COLD_IV` guess -- the fix for the measured 586-667
        contract cold-start band (design section 5.1) that a 24-request
        rolling cap and a 6-second budget cannot otherwise cover.

        Costs at most two option-snapshot requests on a typical listing (22
        symbols across the expiries inside the hot DTE window, design section
        5.2) -- accounted for against the same rolling 60s limiter and the
        same cycle budget every other request here uses, never a separate
        allowance. Returns every answer it got, keyed by symbol, so the
        caller can fold them into ``hot_answers`` and never ask the same
        symbol again this cycle (point 3).
        """
        missing = self._missing_atm_expiries(listing, now)
        if not missing:
            return {}
        symbols = self._probe_symbols_for(listing, frozenset(missing), ref_spot)
        if not symbols:
            return {}
        answers, _asked = self._ask(symbols, budget_left, now, request_cap=None)
        self._learn_atm_iv(answers, ref_spot)
        still_missing = [e for e in missing if e not in self._atm_iv_by_expiry]
        if still_missing:
            # A refused or partial probe must never guess an IV in silence
            # (CLAUDE.md, "missing data must never become invented data"):
            # COLD_IV remains exactly what it always was, the flat fallback,
            # for every expiry the probe could not learn -- stated here
            # rather than left for a reader to infer from an unfilled map.
            log.warning(
                "webull_chain: cold probe found no usable at-the-money IV "
                "for %d expiry(ies) (%s); COLD_IV %.2f stands as the "
                "estimate there",
                len(still_missing),
                ", ".join(e.isoformat() for e in still_missing[:3]),
                COLD_IV)
        return answers

    def _priority_symbols(self, warm_rows: Sequence[ListingRow], ref_spot: float,
                          now: dt.datetime) -> frozenset[str]:
        """The warm rows inside the band's priority window, or an empty set when it has none.

        Inside the window when the days to expiry (from the market's own date, Eastern) are between
        ``priority_min_dte`` and ``priority_max_dte`` and the best known ``abs(delta)`` is between
        ``priority_delta_min`` and ``priority_delta_max``. The delta is the best one the builder has: the
        vendor delta its cache still holds, else the Black-Scholes estimate at the learned at-the-money
        volatility. The cache is not unlimited: :meth:`_prune_memory` drops each cached delta
        :data:`DELTA_CACHE_MAX_AGE_S` (600 s) after its answer arrived, at the start of every read, so a row
        last answered more than ten minutes ago is classified by the estimate, as :func:`select_universe`
        classifies it. ``max_age_s=None`` here only means this method adds no age limit of its own to what
        the cache holds (the way :meth:`_tradeable_band` reads it). A window row is asked every few
        minutes, so its cached delta is normally the vendor's; a rest row's is often the estimate. A row
        whose delta cannot be estimated is not in the class: unknown is not inside the window (and
        :func:`select_universe` keeps such a row out of both tiers anyway). Never a hot row: the caller
        passes only rows the hot band did not take. Pure."""
        band = self._band
        self._last_prio_dear = 0
        if not band.has_priority:
            return frozenset()
        asof = market_date(now)
        cap = band.priority_max_ask
        out: set[str] = set()
        dear = 0
        for row in warm_rows:
            dte = (row.expiry - asof).days
            if not (band.priority_min_dte <= dte <= band.priority_max_dte):
                continue
            delta = _estimate_delta(row, ref_spot, now, self._last_delta,
                                    self._atm_iv_by_expiry, max_age_s=None)
            if delta is None:
                continue
            if band.priority_delta_min <= delta <= band.priority_delta_max:
                if cap is not None and self._known_dear(row.occ_symbol, cap, now):
                    dear += 1          # N23 P3: it goes to the rest class
                    continue
                out.add(row.occ_symbol)
        self._last_prio_dear = dear
        return frozenset(out)

    def _known_dear(self, symbol: str, cap: float, now: dt.datetime) -> bool:
        """True only when this builder HOLDS an answer for ``symbol`` that arrived within the warm cache's
        retention (:attr:`_warm_max_age_s`, measured from when WE received it, as the prune does) and whose
        ask is above ``cap`` (N23 P3). No cached answer, an answer older than the retention, an arrival we
        did not record, an ask that is not a number and an ask of zero (a one-sided quote) are all UNKNOWN,
        never dear. The cache is pruned after the classification of a read, so a row past the retention can
        still be in it here: its age is checked, not assumed. Pure."""
        answer = self._warm_cache.get(symbol)
        got = self._warm_received_at.get(symbol)
        if answer is None or got is None:
            return False
        if (now - got).total_seconds() > self._warm_max_age_s:
            return False
        ask = getattr(getattr(answer, "quote", None), "ask", None)
        if isinstance(ask, bool) or not isinstance(ask, (int, float)) or not math.isfinite(ask):
            return False
        return ask > cap

    def _warm_slice(self, prio: list[str], rest: list[str], warm_cap: int,
                    priority_batches: int | None = None) -> list[str]:
        """The warm symbols to ask this cycle: at most ``warm_cap`` batches, the priority class first.

        ``prio`` and ``rest`` are each already stalest first. The priority class gets up to its reserved
        share of the batches, the rest gets the others, and an empty or short class gives its unused
        symbols to the other, so the total is ``warm_cap`` batches, never one more. The priority symbols
        come first in the list, so a budget that ends mid-pass cuts the rest before it cuts the priority
        class. With no priority class this is the old ``rest[:warm_cap * SYMBOLS_PER_REQUEST]``.

        **The share is an absolute number of batches** (R1 step 1, 26 Nov 2026): ``priority_batches``, at most
        ``warm_cap``. It is NOT scaled from a pair of constants any more: scaled from 7 of 9, a read of 6 batches
        would split 5/1 and quietly move today's 4/2. ``None`` is today's share on a read that is not known to be
        clean (:attr:`_warm_priority_fallback`: 4, or the caller's own number), so a caller that passes no share
        gets the split every read had before step 1."""
        cap_syms = warm_cap * SYMBOLS_PER_REQUEST
        share = self._warm_priority_fallback if priority_batches is None else priority_batches
        reserved = max(0, min(share, warm_cap))
        prio_take = min(len(prio), reserved * SYMBOLS_PER_REQUEST)
        rest_take = min(len(rest), cap_syms - prio_take)
        prio_take = min(len(prio), cap_syms - rest_take)
        return prio[:prio_take] + rest[:rest_take]

    def _log_warm_priority(self, prio_syms: frozenset[str], warm_only: Mapping[str, VendorQuote],
                           ingest_ts: dt.datetime, now: dt.datetime) -> None:
        """Record, and log on its own line, how old the priority rows in this book are (9b).

        Two ages. The VENDOR-stamp age is ``ingest_ts`` minus the row's own stamp, the age R9 reads for
        the contract; a row that carries no usable stamp is counted as unstamped and left out of the
        percentiles (never zero). The FETCHED age is ``now`` minus the instant this builder received the
        row (``_warm_received_at``): it says how long the rotation left the row, whatever its stamp says,
        so a vendor stamp that stopped moving (old stamp, recent fetch) can be told from a slow rotation
        (both old). A row with no recorded arrival has no fetched age and is left out of that figure.
        Written once a read that shipped a book, and only when the band names a priority window and some
        warm row is inside it. Never raises."""
        try:
            stats = self.last_cycle_stats
            if stats is None or not prio_syms:
                return
            rows = {s: a for s, a in warm_only.items() if s in prio_syms}
            ages: list[float] = []
            for a in rows.values():
                stamp = _usable_stamp(a.quote_time, ingest_ts)
                if stamp is not None:
                    ages.append(max(0.0, (ingest_ts - stamp).total_seconds()))
            ages.sort()
            fetched = sorted(max(0.0, (now - got).total_seconds()) for s in rows
                             if (got := self._warm_received_at.get(s)) is not None)
            p50, p90 = _percentile(ages, 0.5), _percentile(ages, 0.9)
            oldest = ages[-1] if ages else None
            fetched_p90 = _percentile(fetched, 0.9)
            stats["prio_rows"] = len(rows)
            stats["prio_age_p50_s"], stats["prio_age_p90_s"], stats["prio_age_max_s"] = p50, p90, oldest
            stats["prio_fetched_p90_s"] = fetched_p90
            stats["prio_unstamped"] = len(rows) - len(ages)

            def show(v: float | None) -> str:
                return "none" if v is None else f"{v:.0f}s"

            # Appended (C5): the line keeps every earlier field in its place; the last two say how many
            # warm rows the whole book holds of the tier, the price of the split to the rest class.
            held, tier = stats.get("warm_rows_held"), stats.get("warm_tier_size")
            log.info(
                "webull_chain: warm priority: asked %d of %d, rows held %d of %d, age (vendor "
                "stamp) p50 %s p90 %s max %s, fetched p90 %s, unstamped %d, warm rows held %s of %s",
                stats["prio_asked"] or 0, len(prio_syms), len(rows), len(prio_syms), show(p50),
                show(p90), show(oldest), show(fetched_p90), len(rows) - len(ages),
                "none" if held is None else held, "none" if tier is None else tier)
        except Exception:
            log.warning("webull_chain: could not write the warm priority line")

    def _log_warm_counts(self, warm_cap: int, priority_batches: int, regime: str, failed: int | None,
                         pre_warm_s: float | None = None) -> None:
        """Record, and log on its own line, which counts this read's warm pass used and why (R1 step 1, record only).

        Written once a read that reaches the warm pass, before the pass runs, and kept in ``last_cycle_stats``
        (``warm_cap_used``, ``warm_priority_used``, ``warm_regime``, ``pre_warm_failed_requests``). The line starts
        ``webull_chain: warm counts this read`` and matches none of the data-quality monitor's patterns; the three lines
        the monitor reads and ``hot coverage`` are untouched. It sends no request and decides nothing: the counts were
        decided by :meth:`_warm_counts_for_this_read`. Never raises."""
        try:
            stats = self.last_cycle_stats
            if stats is not None:
                stats["warm_cap_used"] = warm_cap
                stats["warm_priority_used"] = min(priority_batches, warm_cap)
                stats["warm_regime"] = regime
                stats["pre_warm_failed_requests"] = failed
                stats["pre_warm_s"] = pre_warm_s
            log.info("webull_chain: warm counts this read: batches %d, priority %d, regime %s, option requests "
                     "before the warm pass %d, failed %s, elapsed before the warm pass %.1fs", warm_cap,
                     min(priority_batches, warm_cap), regime, self._cycle_option_requests,
                     "n/a" if failed is None else failed, pre_warm_s if pre_warm_s is not None else float("nan"))
        except Exception:
            log.warning("webull_chain: could not write the warm counts line")

    def _log_warm_batches(self, warm_asked: Sequence[str], warm_answers: Mapping[str, VendorQuote],
                          prio_syms: frozenset[str], warm_only: Mapping[str, VendorQuote]) -> None:
        """Record, and log on its own line, which warm batches returned no row (R1, record only).

        The warm pass asks its symbols in batches of :data:`SYMBOLS_PER_REQUEST`, the priority class
        first. ``warm_asked`` is every symbol of every batch that was really sent, in batch order, so
        slicing it by the batch size gives the batches back. A batch is ANSWERED when any of its
        symbols came back, and returned NO ROW when none did. That is the shape of a timed-out request,
        but it is also an empty (valid) vendor answer and a worker that raised: this method cannot tell
        them apart, so the line says "no row returned" and not "lost" or "timed out". A batch with at
        least one row is answered, however many of its symbols are missing. The existing
        ``warm priority`` line says how many priority symbols were asked and how many rows are held;
        it cannot say whether the ones not answered came from a batch that returned nothing, which is
        the question the rotation and the 4/2 split are judged on (``docs/research/stale-candidates-and-between-cycle-exits-
        2026-11-19.md``, R1). A class counts a batch once if the batch holds any of its symbols, so a
        batch that straddles the two classes is counted in both, and once in the totals.
        ``rest rows`` and ``priority rows`` are the warm rows the shipped book holds of each class.

        The three lines the data-quality monitor reads and ``hot coverage`` are untouched, and this one
        starts ``webull_chain: warm batches`` and matches none of the monitor's patterns. It sends no
        request, changes no order of asking and never raises."""
        try:
            stats = self.last_cycle_stats
            if stats is None:
                return
            batches = [list(warm_asked[i:i + SYMBOLS_PER_REQUEST])
                       for i in range(0, len(warm_asked), SYMBOLS_PER_REQUEST)]
            sent = empty = 0
            by_class = {"priority": {"asked": 0, "answered": 0, "batches": 0, "empty": 0},
                        "rest": {"asked": 0, "answered": 0, "batches": 0, "empty": 0}}
            for batch in batches:
                got = sum(1 for sym in batch if sym in warm_answers)
                sent += 1
                empty += 0 if got else 1
                for name in ("priority", "rest"):
                    mine = [sym for sym in batch if (sym in prio_syms) == (name == "priority")]
                    if not mine:
                        continue
                    row = by_class[name]
                    row["asked"] += len(mine)
                    row["answered"] += sum(1 for sym in mine if sym in warm_answers)
                    row["batches"] += 1
                    row["empty"] += 0 if got else 1
            prio, rest = by_class["priority"], by_class["rest"]
            held_prio = sum(1 for sym in warm_only if sym in prio_syms)
            stats["warm_batches_sent"] = sent
            stats["warm_batches_answered"] = sent - empty
            stats["warm_batches_no_row"] = empty
            stats["prio_batches_sent"], stats["prio_batches_no_row"] = prio["batches"], prio["empty"]
            stats["rest_asked"], stats["rest_answered"] = rest["asked"], rest["answered"]
            stats["rest_batches_sent"], stats["rest_batches_no_row"] = rest["batches"], rest["empty"]
            stats["rest_rows"] = len(warm_only) - held_prio
            log.info(
                "webull_chain: warm batches: sent %d, answered %d, no row returned %d; priority: "
                "asked %d, answered %d, batches %d, no row returned %d; rest: asked %d, answered %d, "
                "batches %d, no row returned %d; rows held: priority %d, rest %d",
                sent, sent - empty, empty, prio["asked"], prio["answered"], prio["batches"],
                prio["empty"], rest["asked"], rest["answered"], rest["batches"], rest["empty"],
                held_prio, len(warm_only) - held_prio)
        except Exception:
            log.warning("webull_chain: could not write the warm batches line")

    def _stalest_first(self, symbols: list[str], now: dt.datetime) -> list[str]:
        """Warm symbols ordered stalest-asked first; never-asked sorts as the
        stalest of all, so a fresh sweep starts with contracts the builder has
        never once answered."""
        _NEVER = dt.datetime.min.replace(tzinfo=dt.UTC)

        def last_asked(sym: str) -> dt.datetime:
            return self._warm_last_asked.get(sym, _NEVER)

        return sorted(symbols, key=lambda s: (last_asked(s), s))

    def _prune_warm_cache(self, current_targets: frozenset[str],
                           now: dt.datetime) -> None:
        """Drop a warm row once WE have held it longer than
        :data:`WARM_MAX_AGE_S` -- retention by arrival, not by the vendor's
        own ``quote_time`` (F2.1, architect decision 2026-09-24, WB-2
        verifier P1/P2). A stamped row is aged the same way an unstamped one
        already was: on a delayed feed every answer arrives 901-915s old at
        the vendor, so pruning by that stamp threw the whole warm cache away
        on the very cycle it was fetched, and the assembled book fell back
        to hot rows only (GEX 43% off, the flip $7.38 off). The vendor's
        stamp is not discarded -- :func:`_stamped` still serves every row
        with its true, older vendor age -- this only decides how long the
        cache keeps trying.

        Aged by when the answer ARRIVED, never by when the symbol was last
        ASKED: the sweep re-asks a symbol whether or not the venue answers,
        so ageing by the ask would reset a row's clock every cycle and it
        would never be pruned. A cached answer with no recorded arrival has
        an unknown age, and unknown is not young.
        """
        for sym in list(self._warm_cache):
            if sym not in current_targets:
                del self._warm_cache[sym]
                continue
            received_at = self._warm_received_at.get(sym)
            age = ((now - received_at).total_seconds()
                   if received_at is not None else float("inf"))
            if age > self._warm_max_age_s:
                del self._warm_cache[sym]

    def _prune_memory(self, listing: Sequence[ListingRow],
                      now: dt.datetime) -> None:
        """Drop per-contract memory nothing can use any more.

        A delta older than :data:`DELTA_CACHE_MAX_AGE_S` is never read again
        (:func:`_estimate_delta` ignores it), an expired expiry is never
        selected again, and a symbol that has left the listing is never
        asked again. Without this the maps grow by every contract ever
        listed for as long as the process lives.
        """
        today = market_date(now)
        listed = frozenset(r.occ_symbol for r in listing)
        for sym, (_value, observed_at) in list(self._last_delta.items()):
            if (now - observed_at).total_seconds() > DELTA_CACHE_MAX_AGE_S:
                del self._last_delta[sym]
        for expiry in [e for e in self._atm_iv_by_expiry if e < today]:
            del self._atm_iv_by_expiry[expiry]
        for clock in (self._warm_last_asked, self._warm_received_at):
            for sym in [s for s in clock if s not in listed]:
                del clock[sym]

    def _learn_deltas(self, answers: Mapping[str, VendorQuote], *,
                      received_at: Mapping[str, dt.datetime] | None,
                      now: dt.datetime) -> None:
        """Cache each answer's vendor delta with the instant WE fetched it --
        ``now`` when ``received_at`` is ``None`` (answers that arrived this
        cycle, i.e. ``hot_answers``), otherwise its entry in
        ``received_at`` (the warm cache's own recorded arrival). An answer
        with no arrival time is not cached: its age is unknown. Never
        re-dated by a later cycle that did not observe it.

        **Retention is by arrival, never by the vendor's own ``quote_time``**
        (F2.1, architect decision 2026-09-24, following WB-2 verifier P1/P2).
        A delayed feed stamps every row 901-915s old on arrival; keying
        retention to that stamp instead of the fetch instant meant
        ``DELTA_CACHE_MAX_AGE_S`` (600s) was already exceeded the moment an
        answer was cached, so selection on the very next cycle fell back to
        the flat-volatility :data:`COLD_IV` estimate instead of the vendor's
        own delta -- and for contracts where that estimate lands outside the
        hot band, they are never asked about again (CLAUDE.md, "rank only
        what you can buy"). The vendor's stamp remains what a SERVED row
        carries (see :func:`_stamped`); it is simply never what decides
        whether this internal cache still trusts the value."""
        for sym, ans in answers.items():
            q = ans.quote
            observed_at = now if received_at is None else received_at.get(sym)
            if observed_at is None:
                continue
            # `q.delta == q.delta` excludes NaN. `q.delta != 0.0` excludes
            # the reader's own "field omitted" sentinel (CLAUDE.md, "unknown
            # is not zero"): G1's reader builds `delta=_f(row, "delta") or
            # 0.0`, so an omitted vendor delta and a genuinely-zero delta
            # are the same FLOAT at this boundary. (Since DATA-8, 21 Nov
            # 2026, the quote also carries `delta_known`, and says which it
            # was; this cache rule reads the float, as it always did, and
            # is unchanged.) A real option's delta is never exactly 0.0 while it has
            # any time value. Caching the sentinel would let ONE cycle's
            # missing field silently demote a still-near-the-money contract
            # out of the hot band on the NEXT cycle (`_estimate_delta` prefers
            # a fresh cache entry over its own Black-Scholes estimate). Not
            # caching it at all -- rather than caching it as "unknown" some
            # other way -- is enough: `_estimate_delta` already falls back to
            # Black-Scholes cleanly when nothing is cached.
            if q.delta == q.delta and q.delta != 0.0:
                self._last_delta[sym] = (q.delta, observed_at)

    def _learn_atm_iv(self, answers: Mapping[str, VendorQuote],
                      ref_spot: float) -> None:
        """At-the-money implied volatility per expiry, from the answers held
        *near the reference spot* -- used only to estimate a delta for a
        contract nobody has quoted yet (select_universe's cold path).
        Restricted to strikes within 10% of spot deliberately: this
        underlying's volatility skews with moneyness, so a median across the
        whole answered set (wings included) is not an at-the-money figure
        and estimates a wing's own delta worse than the fixed COLD_IV does.
        The caller passes every row it holds for the expiries it wants
        re-derived; an expiry with no near-the-money row keeps its previous
        figure."""
        by_expiry: dict[dt.date, list[float]] = {}
        for ans in answers.values():
            q = ans.quote
            if not q.iv_known or q.iv <= 0:
                continue
            if ref_spot <= 0 or abs(q.strike - ref_spot) / ref_spot > 0.10:
                continue
            by_expiry.setdefault(q.expiry, []).append(q.iv)
        for expiry, ivs in by_expiry.items():
            median = statistics.median(ivs)
            if median > 0:
                self._atm_iv_by_expiry[expiry] = median

    def _tradeable_band(
        self, listing: Sequence[ListingRow], ref_spot: float, now: dt.datetime,
    ) -> frozenset[str]:
        """Every listed contract, within the hot DTE bound, whose BEST
        currently-known delta -- a cached vendor value regardless of its age,
        else the Black-Scholes estimate -- falls inside the hot delta band.

        Ground truth for the ``tradeable``/``tradeable_answered`` coverage
        figures in :attr:`last_cycle_stats` (F2.1): unlike
        :func:`select_universe`'s own hot pass, this is never gated by
        :data:`DELTA_CACHE_MAX_AGE_S` (``max_age_s=None`` below) -- it
        measures whether a contract IS tradeable on everything ever
        observed about it, not whether THIS cycle's selection pass trusted a
        fresh enough delta to have found it. A contract can be genuinely
        tradeable and still be missing from ``hot_symbols`` -- exactly the
        WB-2 verifier's P2 finding -- and a coverage figure computed only
        against the selected band (``hot_answered / hot_asked``) cannot see
        that gap at all, because a never-selected contract never entered
        either side of that fraction. Held positions are deliberately NOT
        added here the way :func:`select_universe` adds them to ``hot`` --
        this measures the delta-banded book, not the union `select_universe`
        actually asks about.
        """
        asof = market_date(now)
        out: set[str] = set()
        for row in listing:
            dte = (row.expiry - asof).days
            if not (0 <= dte <= self._band.hot_max_dte):
                continue
            delta = _estimate_delta(row, ref_spot, now, self._last_delta,
                                    self._atm_iv_by_expiry, max_age_s=None)
            if delta is None:
                continue
            if self._band.hot_delta_min <= delta <= self._band.hot_delta_max:
                out.add(row.occ_symbol)
        return frozenset(out)

    def _worse_of_measured_and_declared(
        self, quotable_hot: list[VendorQuote], snapshot_ts: dt.datetime,
        ingest_ts: dt.datetime,
    ) -> tuple[bool, float, str]:
        """``(publisher_stamped, assumed_delay_s, age_basis)`` for a hot book
        that DOES carry a measured stamp.

        N1, decided at WB-2 round 3 (design section 10): the book's age is
        the WORSE of the measured median hot-row age and any declared delay
        -- conservative by design, because a vendor's declared entitlement
        tier is evidence about staleness too, not merely "metadata about a
        tier" to be overruled by a fresher-looking stamp. With no declared
        delay present, the measured age stands alone. This function COMPUTES
        that worse-of value; design section 1's prose, which describes it as
        ``snapshot_ts = min(median quote_time, ingest_ts - declared_delay_s)``,
        is the same conservative choice expressed a different way, and section
        10 -- more specific to this build group and marked "binding on G1/G2"
        -- is what this function follows literally: it never rewrites
        ``snapshot_ts`` itself, keeping the true measured stamp intact for
        every other reader of it (R9's per-row scoring, the spot-parity
        instant, this book's own log line) and expressing the worse-of
        entirely through the two fields below, which the caller's existing
        ``data_age_s`` formula already knows how to read.

        Returned as ``(publisher_stamped, assumed_delay_s, age_basis)``
        rather than a bare age so the caller's existing ``data_age_s``
        formula -- ``measured if publisher_stamped else measured +
        assumed_delay_s``, the same one every other source in ``chain.py``
        uses -- reproduces the worse-of value without a second, divergent age
        formula living here. When the declared reading is the worse one,
        ``assumed_delay_s`` is set to exactly the amount BY WHICH it exceeds
        the measured age, so ``measured + assumed_delay_s ==
        declared_delay_s`` -- the worse figure. ``age_basis`` is the third,
        purely informational field this returns: it says in words which of
        the two actually decided the final age (N2), because
        ``publisher_stamped=False`` with a SMALL ``assumed_delay_s`` (just
        the excess, on a feed sitting right at its own declared delay) looks,
        from that boolean alone, exactly like a book that was never stamped
        at all and fell back to the full declared delay -- a reader would
        otherwise have to infer which case it was from the SIZE of a number
        never meant to answer that question.
        """
        delays = [a.delay_minutes for a in quotable_hot
                  if a.delay_minutes is not None]
        if not delays:
            return True, 0.0, "measured_stamps"
        declared_delay_s = statistics.median(delays) * 60.0
        measured_age_s = max(0.0, (ingest_ts - snapshot_ts).total_seconds())
        declared_wins = declared_delay_s > measured_age_s
        if abs(declared_delay_s - measured_age_s) > _AGE_CONTRADICTION_S:
            # Logged whichever side wins (design section 1, "a contradiction
            # > 60 s is logged"): a feed declaring real time while its stamps
            # are minutes old is as much a contradiction as the reverse, and
            # only the reverse used to be said out loud.
            log.warning(
                "webull_chain: measured stamp age (%.0fs) and declared delay "
                "(%.0fs) disagree by %.0fs; the book carries the worse, the "
                "%s reading (N1, worse-of)", measured_age_s, declared_delay_s,
                abs(declared_delay_s - measured_age_s),
                "declared" if declared_wins else "measured")
        if not declared_wins:
            return True, 0.0, "measured_stamps"
        return False, declared_delay_s - measured_age_s, "declared_delay"

    # -------------------------------------------------------- reference spot
    def _reference_spot(
        self, now: dt.datetime, budget_left: Callable[[], float],
    ) -> tuple[float | None, StockPrint | None]:
        """``(reference spot for selection, THIS cycle's stock print)``.

        The print is this cycle's or ``None`` -- never a previous cycle's.
        When this cycle's stock snapshot fails, design section 1 allows "the
        previous Webull book's spot for selection only, provided it is under
        5 min old": that is the first element alone, and nothing about it
        reaches the book. The round-4 builder kept the previous stock PRINT
        instead and shipped it as the book's ``underlying_last`` and, when
        parity refused, as its ``spot`` -- a print up to five minutes old
        presented as this cycle's underlying."""
        if budget_left() > 0:
            self._cycle_requests += 1
            try:
                snap = self._reader.stock_snapshot(self._underlying)
            except Exception:
                log.exception("webull_chain: stock_snapshot raised; treating "
                              "as unavailable")
                snap = None
            if snap is not None and snap.price == snap.price and snap.price > 0:
                return snap.price, snap
        # R1 step 1, fix round 1 (N9): this cycle's stock print did not come back (a failed request of the same host, or no budget
        # left to ask): the read may go on with the previous book's spot, but it is not a read with no failed request.
        self._cycle_other_failed += 1
        if self._last_book_spot is not None:
            prior_spot, shipped_at = self._last_book_spot
            if (now - shipped_at).total_seconds() <= _PRIOR_SPOT_MAX_AGE_S:
                return prior_spot, None
        return None, None

    # ------------------------------------------------------------- listing
    def _listing_path(self) -> Path:
        return self._data_dir / "webull_listing.json"

    def _load_persisted_listing(
        self,
    ) -> tuple[list[ListingRow], dt.date, dt.datetime] | None:
        try:
            raw = json.loads(self._listing_path().read_text())
        except (OSError, ValueError):
            return None
        try:
            market = dt.date.fromisoformat(raw["market_date"])
            fetched_at = dt.datetime.fromisoformat(raw["fetched_at"])
        except (KeyError, TypeError, ValueError):
            return None
        if fetched_at.tzinfo is None:
            return None
        rows: list[ListingRow] = []
        for r in raw.get("rows", []):
            if not isinstance(r, dict):
                continue
            row = _listing_row(r)
            if row is not None and _listing_kept(r, row, market,
                                                 self._underlying):
                rows.append(row)
        return rows, market, fetched_at

    def _persist_listing(self, raws: list[dict[str, Any]], market: dt.date,
                          fetched_at: dt.datetime) -> None:
        path = self._listing_path()
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"market_date": market.isoformat(),
                      "fetched_at": fetched_at.isoformat(), "rows": raws}
            fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                                       prefix=".webull_listing_",
                                       suffix=".tmp")
            try:
                with os.fdopen(fd, "w") as f:
                    json.dump(payload, f)
                os.replace(tmp, path)
            except Exception:
                with contextlib.suppress(OSError):
                    os.remove(tmp)
                raise
        except OSError:
            # Local disk is the primary store elsewhere in this system, but a
            # listing that fails to persist is not a reason to fail the
            # cycle: the in-memory copy this process just built still serves
            # requests, and the next restart pays for one cold page-through.
            log.exception("webull_chain: could not persist the listing")

    def _ensure_listing(
        self, now: dt.datetime, budget_left: Callable[[], float],
    ) -> list[ListingRow] | None:
        today = market_date(now)

        if (self._listing_rows is not None
                and self._listing_market_date == today
                and self._listing_fetched_at is not None
                and (now - self._listing_fetched_at).total_seconds()
                    < self._listing_max_age_s):
            return self._listing_rows

        if self._listing_rows is None:
            loaded = self._load_persisted_listing()
            if loaded is not None:
                rows, market, fetched_at = loaded
                self._listing_rows = rows
                self._listing_market_date = market
                self._listing_fetched_at = fetched_at
                if (market == today
                        and (now - fetched_at).total_seconds()
                            < self._listing_max_age_s):
                    return rows

        if self._listing_rows is None:
            return self._cold_fetch_listing(today, now, budget_left)

        self._warm_refresh_listing(today, now, budget_left)
        return self._listing_rows

    def _cold_fetch_listing(
        self, today: dt.date, now: dt.datetime,
        budget_left: Callable[[], float],
    ) -> list[ListingRow] | None:
        cursor = self._cold_cursor
        pages_raw = self._cold_partial_raw
        page_n = self._cold_page_n
        while True:
            if budget_left() <= 0:
                self._cold_cursor = cursor
                self._cold_partial_raw = pages_raw
                self._cold_page_n = page_n
                raise SourceNotDue(f"webull listing loading: page {page_n}")
            at = self._dispatch_instant(now)
            if self._listing_limiter.remaining(at) <= 0:
                # The option-contract-LIST endpoint has its own rolling
                # 60s cap, tracked independently of the option-SNAPSHOT
                # endpoint's (design section 10, "per endpoint"). Nothing is
                # wrong with the source -- the attempt resumes on a later
                # cycle, recorded as not asked, exactly like the budget
                # exhaustion case just above.
                self._cold_cursor = cursor
                self._cold_partial_raw = pages_raw
                self._cold_page_n = page_n
                raise SourceNotDue(
                    f"webull listing loading: page {page_n} rate-limited")
            result = self._reader.list_contracts(self._underlying, cursor)
            self._listing_limiter.record(at)
            self._cycle_requests += 1
            if result is None:
                self._cold_cursor = cursor
                self._cold_partial_raw = pages_raw
                self._cold_page_n = page_n
                # An unreadable page is "nothing was asked" (SourceNotDue)
                # ONLY when the breaker just opened because of it -- raising
                # SourceNotDue unconditionally hides a listing endpoint that
                # fails every cycle while staying under the breaker's own
                # threshold: it would never earn a recorded failure, and the
                # router (and health) would never see it as degraded. A
                # closed breaker with an unreadable page is a genuine,
                # recorded failure instead: return `None`, exactly like any
                # other read the reader could not make sense of.
                reason = self._reader.breaker_reason()
                if reason is not None:
                    raise SourceNotDue(reason)
                log.warning(
                    "webull_chain: listing page %d could not be read and "
                    "the breaker is not open; recording a failure rather "
                    "than a not-due skip", page_n)
                return None
            rows_raw, cursor = result
            pages_raw = [*pages_raw, *rows_raw]
            page_n += 1
            if cursor is None:
                break

        kept_raw: list[dict[str, Any]] = []
        kept_rows: list[ListingRow] = []
        for raw in pages_raw:
            row = _listing_row(raw)
            if row is not None and _listing_kept(raw, row, today,
                                                 self._underlying):
                kept_raw.append(raw)
                kept_rows.append(row)

        self._persist_listing(kept_raw, today, now)
        self._listing_rows = kept_rows
        self._listing_market_date = today
        self._listing_fetched_at = now
        self._cold_cursor = None
        self._cold_partial_raw = []
        self._cold_page_n = 0
        return kept_rows

    def _warm_refresh_listing(
        self, today: dt.date, now: dt.datetime,
        budget_left: Callable[[], float],
    ) -> None:
        # No "already today's listing; nothing to refresh" guard here on
        # purpose: `_ensure_listing` only reaches this method once its own
        # fast freshness check has already failed, which is EXACTLY the
        # LISTING_MAX_AGE_S-exceeded-intraday case as well as the
        # new-market-date case -- both need this method to actually page.
        # A same-day-market-date guard here would fire on every intraday
        # staleness refresh (the active listing's market_date is always
        # "today" in that case) and silently no-op it for the rest of the
        # session, which is precisely what LISTING_MAX_AGE_S's own docstring
        # promises never happens.
        if self._warm_refresh_market_date != today:
            self._warm_refresh_market_date = today
            self._warm_refresh_cursor = None
            self._warm_refresh_raw = []
            self._warm_refresh_started = False

        cursor = self._warm_refresh_cursor
        for _ in range(_WARM_LISTING_PAGES_PER_CYCLE):
            if budget_left() <= 0:
                break
            if self._warm_refresh_started and cursor is None:
                break
            at = self._dispatch_instant(now)
            if self._listing_limiter.remaining(at) <= 0:
                # Same per-endpoint rolling window as the cold path; a warm
                # refresh simply waits for a later cycle rather than
                # competing with a cold load (or another restart) for the
                # same 60-second budget.
                break
            result = self._reader.list_contracts(self._underlying, cursor)
            self._listing_limiter.record(at)
            self._cycle_requests += 1
            if result is None:
                self._cycle_other_failed += 1       # R1 step 1, fix round 1 (N9): a failed request of the same host, for the guard
                # An unreadable page must never latch this refresh shut for
                # the rest of the market date. Setting `_warm_refresh_started`
                # BEFORE this check (the B1 defect) meant a page that failed
                # as the very FIRST page of a refresh left the cursor at
                # `None` with the flag already `True` -- and every later
                # call's own guard just above (`started and cursor is None`)
                # then read that combination as "already finished, nothing
                # left to page", asking nothing for the rest of the day even
                # once the venue answered normally again. Leaving the flag
                # unset here means a failed first page is retried exactly
                # like one that was never attempted; a failed LATER page
                # (cursor already non-None) is unaffected, because the
                # break's own guard never fires on a non-None cursor anyway.
                break
            self._warm_refresh_started = True
            rows_raw, cursor = result
            self._warm_refresh_raw = [*self._warm_refresh_raw, *rows_raw]
            if cursor is None:
                kept_raw: list[dict[str, Any]] = []
                kept_rows: list[ListingRow] = []
                for raw in self._warm_refresh_raw:
                    row = _listing_row(raw)
                    if row is not None and _listing_kept(
                            raw, row, today, self._underlying):
                        kept_raw.append(raw)
                        kept_rows.append(row)
                self._persist_listing(kept_raw, today, now)
                self._listing_rows = kept_rows
                self._listing_market_date = today
                self._listing_fetched_at = now
                self._warm_refresh_cursor = None
                self._warm_refresh_raw = []
                self._warm_refresh_started = False
                return
        self._warm_refresh_cursor = cursor
