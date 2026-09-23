"""Option chain from Nasdaq. No API key, and a third independent source.

This exists because the bot was down to **one** chain provider. Yahoo began
returning 429 on every request on 2026-09-04 — chain, quote and search alike —
so the router had Cboe and nothing else. A system whose standing rule is "no
single point of failure" cannot depend on one vendor for the data every trade is
priced from.

Nasdaq gives bid, ask, last, volume and open interest, and **no greeks and no
implied volatility at all**. Those are solved here: implied volatility from the
quoted mid, then delta, gamma and theta from that. This is the same choice the
Yahoo client makes and for the same reason — a vendor's greeks carry whatever
rate, dividend and day-count conventions it happened to use, and computing them
keeps one convention across every source, so two sources can actually be
compared.

**DISABLED BY DEFAULT under the terms-of-service rule.** Re-fetched and
re-read 2026-09-21T02:4xZ. ``api.nasdaq.com/robots.txt`` -- the host this
module calls -- answers HTTP/2 200, ``last-modified: Wed, 25 Feb 2026
15:13:26 GMT``, in full::

    # This robots.txt file disallows all web crawlers from indexing any pages
    # in this API application to prevent search engine indexing of API endpoints

    User-agent: *
    Disallow: /

That is the same blanket prohibition that disables every Yahoo source here, and
this source was added on the strength of a 200 response without the check.

**The two mitigating arguments, and why neither settles it.**

* *"The comment says the intent is to stop search-engine indexing, not API
  use."* An intent stated in a comment is not the directive. The directive is
  ``User-agent: * / Disallow: /``, and reading a comment as a carve-out is
  reading the half that suits us.
* *"``www.nasdaq.com/robots.txt`` disallows only ``/api/v1/*`` and permits the
  rest of the site."* True -- line 77 is ``Disallow: /api/v1/*`` -- and it was
  quoted here without the rest of that file, which also sets ``User-agent: *``
  / ``Crawl-delay: 30``. A mitigating citation that quotes the permissive half
  and drops the rate limit is not a complete reading. And it governs
  ``www.nasdaq.com``, a **different host** from the one this module calls, so
  it does not bind ``api.nasdaq.com`` either way -- which cuts against using it
  as a defence at all.

**And robots.txt turns out to be the weaker of the two prohibitions.**
``https://www.nasdaq.com/legal`` -- fetched 2026-09-21T03:13Z, HTTP/2 200, the
site's own Terms of Service -- says, verbatim, that you agree to::

    Not access or use the Service, or any process, whether automated or
    manual, to capture data or content from the Service [...]

and, separately::

    You agree not to use, copy, or extract any part of the Content, including
    but not limited to text, images, data, code, databases, [...] for the
    purpose of training, coding or development of artificial intelligence
    systems, machine learning models, or any other form of data analysis
    software without Nasdaq's express written permission, including, but not
    limited to, scraping, data mining, and the use of any automated or manual
    process to capture or compile content for the purposes mentioned above.

That is not an arguable position. It names automated capture, it names data
analysis software, and this module is a program that captures the option chain
every sixty seconds to feed a trading model. The robots.txt debate above is
moot beside it, and is kept only because the debate itself is the lesson: a
source that answers is not a source you are permitted to use, and the check
costs one request.

So this source is off unless the operator turns it on, which is what the
standing rule requires of a source that is not clearly permitted. It is a real
cost and it is stated rather than hidden: the chain drops to Cboe alone, and
"no single point of failure" is not satisfied for the data every trade is
priced from. Recording an unresolved question in a docstring while continuing
to call the host is not a neutral position -- it is the call, made silently.

Set ``TBOT_ALLOW_NASDAQ=true`` to override, as was done for Cboe. The parser,
the clamp and the recorded book are unaffected: this gate is on the network
call and on the source list, never on reading what is already on disk.

Three things this source demands care about:

* **Browser headers are required.** Without a real User-Agent, an Accept header
  and a Referer, the endpoint times out rather than refusing, which reads as a
  network fault instead of a rejection.
* **`--` means unknown, not zero.** Nasdaq writes `--` for the volume and open
  interest of strikes it has no figure for -- 36.8% of quoted rows for volume
  and 28.9% for open interest, measured 2026-09-09. It parses to ``None`` here
  and reaches the quote as a conservative zero *carrying
  ``volume_known=False``*, because the docstring used to stop at "it becomes
  ``None``" while `_build` quietly substituted a zero that nothing marked as
  ours.
* **The whole chain arrives in one call.** Measured 2026-09-04: 1,288 rows in
  514 KB with `limit=1500`. Paging at the default 20 would be 65 requests for
  one snapshot, which is neither polite nor fast enough for a cycle.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
import os
import re

import httpx

from tbot.compute.greeks import (
    bs_delta,
    bs_gamma,
    bs_price,
    bs_vega_per_point,
    implied_vol,
)
from tbot.compute.parity import implied_spot
from tbot.compute.timeto import years_to_expiry
from tbot.data.chain import ChainSnapshot, OptionQuote, occ_symbol
from tbot.data.rates import merge_source, rate_basis
from tbot.market_calendar import ET, session_for

log = logging.getLogger(__name__)

__all__ = ["ASSUMED_DELAY_S", "NasdaqChainClient", "nasdaq_allowed",
           "parse_nasdaq", "quotes_struck_at"]

_URL = "https://api.nasdaq.com/api/quote/{symbol}/option-chain"

# The option book carries no timestamp of its own, so its age is always assumed.
#
# This constant used to be a fallback for when Nasdaq's stamp failed to parse,
# on the belief that a parsed stamp measured the book. It does not, and the
# payload says so if you read every field: `data.table.asOf` is **null**, not
# one of the 1,214 contract rows carries a timestamp, and the only clock in the
# file is `data.lastTrade` -- which is the UNDERLYING STOCK's last trade, not an
# option's. Measured against Nasdaq's own real-time stock feed over 7 paired
# polls, `lastTrade` tracks it minute by minute: mean absolute difference
# $0.272.
#
# So the code stamped a delayed option book with a real-time equity clock,
# `publisher_stamped` came back True on every fetch during RTH, and this
# constant became dead code exactly when it was needed. The live service
# reported its chain as 25.6s old while the book was 947s old: a **37x**
# understatement.
#
# Two independent measurements fix the number at 15 minutes rather than
# guessing it. Put-call parity on 109 near-the-money pairs implied a spot with
# sigma $0.14 -- an internally coherent book, cleanly dated to an earlier
# moment -- and a lag fit against the tape found a sharp minimum at 15 minutes
# (MAE $0.37 against $1.42 at zero lag). And Cboe, which declares its delay
# honestly, is the same book: median mid difference **$0.000000** across 67
# cycles and ~1,879 common contracts, 76.8% of rows byte-identical.
#
# This repository already learned this once, for Cboe, at `chain.py:284`: "The
# header stamp is honest about when the *file* was written. It says nothing
# about when the *prices* were true." Nasdaq's case is worse -- its stamp
# describes a different instrument.
ASSUMED_DELAY_S = 900.0

_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nasdaq.com/market-activity/stocks/tsla/option-chain",
}

_AS_OF = re.compile(r"AS OF\s+([A-Z][a-z]{2}\s+\d{1,2},\s+\d{4}\s+\d{1,2}:\d{2}\s*[AP]M)",
                    re.I)

_LAST_PRICE = re.compile(r"\$\s*([0-9][0-9,]*\.?[0-9]*)")
"""The underlying's price out of the same `lastTrade` line the stamp came from.

`LAST TRADE: $370.13 (AS OF SEP 9, 2026 10:03 AM ET)`. This is the stock, not an
option, which is the whole reason the stamp was wrong -- and it is also why the
price is useful: it is real-time, it costs no extra request, and it comes from
the vendor already supplying the book, so using it to corroborate a spot does
not mix a second source into the snapshot.
"""


def _last_price(last_trade: str | None) -> float | None:
    """The underlying's last trade, or ``None``. Never a zero standing in."""
    if not last_trade:
        return None
    m = _LAST_PRICE.search(last_trade)
    if not m:
        return None
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None


def _num(value) -> float | None:
    """Nasdaq's numbers, with its own placeholders treated as unknown.

    ``--`` marks a strike that has not traded. Reading it as zero would report a
    liquid contract as having no open interest and fail it at the liquidity gate.

    ``NaN`` and infinity are unknown too. ``float("NaN")`` and
    ``float("Infinity")`` both parse, and so does a bare ``NaN`` token through
    ``json.loads``; returned as they were, they reached ``volume`` and
    ``open_interest`` with ``volume_known=True`` beside them, and an infinite
    open interest passed ``usable_for_gex`` (``inf > 0``) into every GEX sum.
    ``chain._f`` and ``chain._known`` already refuse exactly this for Cboe.
    """
    if value in (None, "", "--", "N/A"):
        return None
    try:
        f = float(str(value).replace(",", "").replace("$", ""))
    except ValueError:
        return None
    return f if math.isfinite(f) else None


def _as_of(last_trade: str | None, fallback: dt.datetime) -> tuple[dt.datetime, bool]:
    """The publisher's own timestamp, and whether it was actually found."""
    if not last_trade:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    m = _AS_OF.search(last_trade)
    if not m:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    try:
        naive = dt.datetime.strptime(m.group(1).replace("  ", " "), "%b %d, %Y %I:%M %p")
    except ValueError:
        return fallback - dt.timedelta(seconds=ASSUMED_DELAY_S), False
    return naive.replace(tzinfo=ET).astimezone(dt.UTC), True


_CLAMP_LOOKBACK_DAYS = 12
"""How far back to walk for the last session close. Never a hard-coded list.

An earlier draft said "four calendar days is the longest closure the NYSE
schedule produces". That was recalled, and it is wrong. From primary sources:
after the September 11 2001 attacks the equities and options markets did not
reopen until **Monday September 17** (SEC testimony, 2001-09-26,
``sec.gov/news/testimony/092601tshlp.htm``: "equities and options markets on
Monday, September 17 ... all U.S. securities markets resumed trading without
incident"), and the last session before was Monday September 10. A probe
walking back a day at a time from the Sunday needs **six** steps to reach it.
Hurricane Sandy closed the exchange on Monday 2012-10-29 and Tuesday
2012-10-30, reopening Wednesday the 31st, which is four calendar days without
a session and four probes back from the Tuesday.

Twelve is therefore double the longest closure in the modern record rather
than triple the longest one anybody remembered, and it still cannot become an
unbounded loop inside a cycle. The constant did not change; only the reason
written beside it, which was a recalled figure in a repository whose standing
rule is to check primary sources.
"""


def quotes_struck_at(ingest_ts: dt.datetime,
                     delay_s: float = ASSUMED_DELAY_S) -> dt.datetime:
    """The instant this book's quotes were true, not the instant they arrived.

    **The single highest-value correction in this module.** Every implied
    volatility and every greek on a Nasdaq row is solved from the quoted mid,
    and a solve needs a tenor; the tenor was measured from ``ingest_ts``. The
    module declares in the same breath that the book is 900 seconds old
    (:data:`ASSUMED_DELAY_S`, ``publisher_stamped=False``) and then prices it as
    though it had been struck the moment it arrived.

    Outside the session the gap is not 900 seconds. It is a whole evening, or a
    whole weekend: **78.9% of the 1,542,182 Nasdaq rows** in the bot's own
    recorded option book were solved outside 09:30-16:00 Eastern, measured at
    2026-09-21T01:14Z. (That share is stable; the total is not -- it read
    1,521,410 on 2026-09-19 and grows with every cycle. See the note on
    open-ended counts at the end of this docstring.)

    MEASURED against Cboe's published greeks (``greeks_source='vendor'``), on
    the contracts the two sources shared in the tradeable band -- 1-45 DTE,
    ``|delta|`` 0.08-0.65 -- replayed from the recorded option book against
    ``cboe_delayed@2026-09-20T01:47:15``. Reproducible with
    ``scripts/measure_struck_at_drift.py``.

    **The instant is part of the measurement and an earlier draft omitted it**,
    which is why this docstring once said "14x" while the report of the same
    work said "13.6x". Both were real; neither said when. The shipped instant
    drifts away from a book that is frozen at Friday's close, so the ratio
    grows all weekend.

    **And so is the population, which the same draft also omitted.** "The 321
    contracts the two sources shared in the tradeable band" does not say
    *whose* delta puts a contract in the band, and the two sources disagree
    about five of them. Judged on the Nasdaq row's own delta the shared band is
    **316** contracts; judged on Cboe's published delta it is **321**. The five
    in dispute are wing contracts sitting on the 0.08 edge -- Nasdaq solves
    them at 0.0778-0.0798 and Cboe publishes 0.0802-0.0823 -- so each source
    has them on its own side of the same boundary.

    The band that reaches a candidate is the one the engine applies to the
    snapshot it is pricing, which is the Nasdaq row's own delta. That is the
    table:

    ======================  =====  ============  ============  ==========
    nasdaq book ingested    n      ``|iv|`` as   ``|iv|``      ratio
    (Eastern)                      shipped       clamped
    ======================  =====  ============  ============  ==========
    2026-09-19 16:03:49     316    0.0154        0.0016        9.8x
    2026-09-19 19:49:31     316    0.0183        0.0016        11.2x
    2026-09-19 23:53:11     316    0.0212        0.0017        12.5x
    2026-09-20 03:38:34     316    0.0240        0.0017        13.8x
    ======================  =====  ============  ============  ==========

    On the Cboe-delta band the same four books read 9.8x / 11.5x / 13.1x /
    14.1x on n=321, and **that is the table this docstring used to carry**. It
    is not withdrawn -- it reproduces exactly, to every published decimal --
    it is relabelled. The ``|iv|`` columns of the two agree to 1e-4 at every
    instant; five wing contracts out of 321 move only the denominator, and the
    denominator is 0.0016. That is the whole disagreement: **a ratio whose
    divisor is a sixteen-thousandth is a lever, and five rows are enough to
    swing it by 2%.** Neither number was wrong; one of them was unlabelled,
    and a number without its population is not a measurement.

    Selection was checked rather than assumed: all 316 stay inside the band
    when repriced at the clamped instant, and so do the same 316 of the 321, so
    the defect under test is not choosing its own sample.

    The clamped column barely moves because the clamp resolves all four of
    those books to the same instant, Friday 2026-09-18 16:00 Eastern. Quote one
    ratio from this and you are quoting a clock, so: **9.8x to 13.8x across one
    weekend**, and the honest summary is that the error IS the distance between
    ingest and the close, which the clamp removes.

    At the last of those instants, the three candidate pricings side by side,
    on the n=316 band:

    ===========================  ===============  ============  ==============
    priced at                    ``|iv|`` median  ``|iv|`` p90  vega / vendor
    ===========================  ===============  ============  ==============
    ``ingest_ts`` (as shipped)   0.0240           0.0644        0.9394
    ``ingest_ts`` - 900s         0.0238           0.0638        0.9399
    the clamp below              **0.0017**       **0.0054**    **0.9934**
    ===========================  ===============  ============  ==============

    **The vega column is recomputed at each pricing instant and never read off
    the recorded book, and that is not a stylistic choice.** ``option_book``'s
    ``vega`` is exactly 0.0 on all 1,488,364 Nasdaq rows recorded before
    2026-09-19 -- 96.5% of the book at 2026-09-21T02:26Z -- because this module wrote a flat
    ``0.0, vega_known=False`` until the solve was added. Read the column
    instead and the first two rows of the weekend table above come back as
    0.0000, which reads as "vega collapsed" rather than "nobody had computed
    one yet". Unknown is not zero, and the flag is the only thing that says so.

    The middle row is why the clamp exists rather than a bare subtraction: over
    a weekend 900 seconds buys nothing. By tenor bucket the worst of it is at
    the front, where this bot trades: at 1-2 DTE (n=14) ``|iv|`` runs 0.0633 to
    0.1133 as shipped across that weekend against 0.0058-0.0062 clamped, and
    vega is **19.2% to 29.6% low** against 1.0% low. The single "27.5% low"
    this docstring used to carry, and the report's "28.7%", are two points on
    that one drift and neither was labelled with its instant.

    The clamp: take ``ingest_ts - delay_s``, and if that instant is not inside a
    trading session, move it back to the **last session close at or before it**,
    from the exchange calendar. Never a hard-coded list -- July 3 2026 is a full
    closure, not the half day a casual reading assumes, and 2026 has two 13:00
    closes, so the close this returns is that session's own.

    **The pre-open window is a STATED CONSERVATIVE ASSUMPTION, not a
    finding**, and an earlier draft of this docstring got that backwards. At
    09:35 Eastern ``ingest_ts - 900s`` is 09:20, before the bell, and the clamp
    sends it back to the previous close.

    What the draft claimed, in bold, as the measured justification: "on
    2026-09-17 and 2026-09-18 **every** Nasdaq book taken between the open and
    open+15 minutes was 100.0% identical, mid for mid, to the last book of the
    previous session, and the first book after open+15 minutes was 0.0%
    identical."

    What the recorded book actually contains, recounted: that window holds
    **238 rows across 9 snapshots on 2 days** -- 145 of them in the traded band
    -- out of the 1,542,182 Nasdaq rows in the book at 2026-09-21T02:26Z.
    **0.0154% of the record.** "Every Nasdaq book" is nine books, because the
    feed publishes a stub during the opening and a full book afterwards.

    **Two different counts, and an earlier draft quoted one as the other.** It
    said each of the nine "shares only 20 to 41 contracts with the previous
    session's". 20-41 is not the shared range; it is the range of the
    snapshots' OWN row counts. Re-measured over the recorded book, per
    snapshot, in time order:

    ==========================  =====  ======  ====================
    nasdaq book (Eastern)       rows   shared  identical, mid for mid
    ==========================  =====  ======  ====================
    2026-09-17 09:37:35            41      33  100.0%
    2026-09-17 09:43:36            37      34  100.0%
    2026-09-17 09:44:36            37      34  100.0%
    2026-09-18 09:30:55            21      21  100.0%
    2026-09-18 09:33:56            20      20  100.0%
    2026-09-18 09:41:58            20      20  100.0%
    2026-09-18 09:42:58            20      20  100.0%
    2026-09-18 09:43:58            21      20  100.0%
    2026-09-18 09:44:58            21      20  100.0%
    ==========================  =====  ======  ====================

    So: **20 to 34 shared** contracts, out of books of **20 to 41 rows**
    totalling 238. The two quantities coincide on six of the nine rows, which
    is why conflating them survived a reading. On 2026-09-17 they differ by up
    to 8 -- those books carry rows the previous session's last book did not,
    and a "shared" count can never include one. The "0.0% identical" contrast
    is the comparison of two books.

    Nine snapshots is below this repository's sample floor of thirty, so it is
    reported as insufficient and **not** as a finding. The direction is
    striking and is recorded as such -- 100.0% identical on **20-34 shared**
    contracts in all nine, then 0.0% on 538-558 shared contracts in the very
    next book, with the spot having moved $9.61 meanwhile -- but nine is nine.
    (That $9.61 is 2026-09-17's first post-window book against the previous
    session's last, $367.89 against $358.28; the 2026-09-18 pair moved $3.42.
    Both re-measured.)

    The clamp applies in that window anyway, and this is why: if the window is
    unresolved, the two available readings are "the book may be last session's"
    and "the book is live". Pricing it as live is the optimistic reading and it
    is silent; pricing it at the last close is the conservative one and it is
    stated here. **Unknown is not zero.** What the nine snapshots buy is not
    the decision -- they are evidence that the conservative reading is the
    likely one, not the reason the conservative reading was chosen.

    **The clamp is discontinuous at open+15m, and that was not stated either.**
    At 09:44 Eastern the pricing instant is the previous close; at 09:46 it is
    09:31 today. For a 1-DTE contract that is a multiple-fold change in ``T``
    between two cycles a minute apart, and every greek steps with it. That is
    honest -- the feed's own content steps at the same place, from 100.0%
    identical to 0.0% -- but a reader must not be surprised by it, and a
    smoother rule would be inventing a transition nothing has measured.

    **What it costs the trading path.** Two populations, and they must not be
    quoted as one:

    * Outside the opening window, on **196,616 in-session traded-band rows**
      across 561 snapshots on 3 days: the correction can only ever move a
      repriced value *down* -- the struck instant is never after the ingest
      instant, so the solved volatility is never higher -- and it did, on
      **100.0%** of them, by a median of **-0.057% of mid** (-$0.0031 against a
      $15-46 round trip) and a worst case of -2.1%. Immaterial, and that one IS
      a population statistic. (The report of this work said "196,761 in-session
      traded-band rows" for this figure. 196,761 is the in-session band; the
      -0.057% is over the 196,616 of them outside the opening window, and the
      other 145 are the bullet below. The two were quoted as one.)
    * Inside open+0-15m: a median **-5.18% of mid** (-$0.2577) and as much as
      -18.2%.
      **This is NOT a population statistic and must not be read as one.** It is
      145 banded rows from the same 9 snapshots on 2 days described above. The
      arithmetic on those 145 rows is right; the sample is far below the floor,
      and the least-evidenced number in this module is the only one that moves
      P&L. It withdraws trades there; it cannot add one anywhere.

    Since 2026-09-20 the same 9 snapshots also drive a refusal rather than only
    a lower theo: :attr:`tbot.data.chain.ChainSnapshot.priced_age_s` reports
    that window as 17.5-17.7 hours old (63,056 s to 63,899 s, re-measured over
    all nine) and ``r9_quote_freshness`` refuses it
    against a 1,200-second ceiling. That is a consequence of the clamp rather
    than a second judgement -- a book cannot be priced at Thursday's close and
    gated as 900 seconds old -- but it rests on the same nine snapshots and is
    named here so nobody has to find that out from the diff.

    **The honest limit.** Intraday this changes almost nothing, and the reason
    to do it is the record rather than the cycle: over the **196,616**
    in-session rows of the first bullet above the solved volatility moves by a
    median of **0.000153** and vega by **0.04%**. (This paragraph said "19,666
    in-session rows" and the medians beside it are the 196,616 population's,
    reproduced to the last digit. A dropped digit, not a second measurement --
    but a reader had no way to tell those apart, and 19,666 is not a population
    this module ever computed anything over; re-measured 2026-09-21T01:14Z.)
    The cost was confined to
    out-of-session solves and the shortest tenors, and that is where the whole
    of the 9.8x-13.8x lives.

    **On the counts in this docstring, because they are not all the same kind
    of number.** The populations scoped to a closed window -- 238 rows, 9
    snapshots, 145 banded rows, 196,616, 196,761, 561 snapshots, n=316, the
    medians and worst cases over each -- all reproduce exactly, because those
    days are over and nothing new lands in them. The counts scoped to "the
    record" do not: this file has carried 1,521,410 and 1,526,207 as the Nasdaq
    row total in two paragraphs written days apart, and at 2026-09-21T01:14Z it
    is 1,542,182 (2026-09-21T02:26Z). A count from an open-ended store is a measurement only with
    the instant attached, and the share it supports is usually the durable
    thing. ``scripts/measure_struck_at_drift.py`` recomputes the figures in
    this docstring -- the store counts, the nine opening-window snapshots and
    their ``priced_age`` range, the first book after the window with its
    shared-contract count and spot move, the weekend curve on both bands, the
    three-way pricing table INCLUDING the ``ingest_ts - 900s`` row, the
    selection-stability check, the per-tenor buckets, and the repricing cost
    over both populations -- and ``--check`` compares each quoted literal
    against its own recomputation and exits non-zero on a mismatch.

    **That sentence used to read "recomputes every figure here", and it was
    false.** The script printed four store counts and nothing else: not the
    ``priced_age`` range, not the spot moves, not the 538-558 shared
    contracts, not the 1-2 DTE bucket, not the middle row of the table above,
    not the stability check, and none of the dashboard's four figures. Every
    one of those numbers is correct -- they were re-derived by hand -- but a
    pointer to a re-derivation that does not exist is worse than no pointer,
    because it reads as though someone had checked.
    ``test_a_figure_from_the_live_store_carries_the_instant_it_was_measured``
    fails the build if a new figure arrives without its instant, and
    ``test_the_re_derivation_recomputes_what_the_prose_sends_a_reader_to_it_for``
    fails it if the claim above is widened past what the script does.

    A calendar that cannot answer returns the unclamped instant rather than
    raising: a cycle never raises, and ``ingest_ts - delay_s`` is still strictly
    better than ``ingest_ts``.
    """
    if ingest_ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    priced = ingest_ts - dt.timedelta(seconds=delay_s)
    local = priced.astimezone(ET)
    try:
        session = session_for(local.date())
        if session is not None:
            if session.open <= local < session.close:
                return priced
            if local >= session.close:
                return session.close
        probe = local.date()
        for _ in range(_CLAMP_LOOKBACK_DAYS):
            probe -= dt.timedelta(days=1)
            previous = session_for(probe)
            if previous is not None:
                return previous.close
    except Exception:            # a calendar failure is not a pricing instant
        log.warning("exchange calendar unavailable; pricing the Nasdaq book at "
                    "%.0fs before ingest rather than at the last session close",
                    delay_s, exc_info=True)
    return priced


def _occ(root: str, expiry: dt.date, right: str, strike: float) -> str:
    """The canonical builder, never a second copy of the format string.

    This function *was* the second copy: it wrote the unpadded form while
    ``broker/webull.py`` wrote the space-padded one, and nothing compared the
    two until ``reconcile`` began booking fills. Both now go through
    :func:`tbot.data.chain.occ_symbol`, and ``tests/test_venue_discovery`` fails
    if they ever disagree again.
    """
    return occ_symbol(root, expiry, right, strike)


# The tail of `drillDownURL`: the OCC contract with the root padded to six
# characters with hyphens -- ".../call-put-options/tsla--260918c00370000".
_DRILL = re.compile(r"/([A-Za-z0-9]{1,6})-*(\d{2})(\d{2})(\d{2})[cp]\d{8}$", re.I)


def _root_from_url(url: str | None) -> str | None:
    """The root the vendor names, rather than the symbol we asked it about.

    EC-20 in a place it could never fire. The root was synthesised from the
    request symbol, so `OptionQuote.is_standard` -- which is `root.isalpha()` --
    was structurally incapable of returning False on this path. An adjusted
    series, whose deliverable is not 100 shares, would have arrived named
    ``TSLA`` instead of ``TSLA1`` and passed every caller that refuses one: the
    repricer, the opening drive and the volatility surface all gate on it.

    Nasdaq does publish the root and we were discarding it. Measured on the
    2026-09-09 capture: all 1,201 strike rows carry a parseable
    ``drillDownURL`` and all of them name ``tsla``.
    """
    m = _DRILL.search(url) if url else None
    return m.group(1).upper() if m else None


def _expiry_from_url(url: str | None) -> dt.date | None:
    """The expiry the vendor publishes, rather than the year we guess.

    ``expiryDate`` is ``"Sep 25"`` -- a month and a day, no year -- and the
    parser supplied the year by assuming any date more than 180 days behind the
    as-of date belonged to the next one. That heuristic has two failure modes,
    and neither is loud: a contract more than 180 days *ahead* is kept dated a
    year early, and one that lands a day behind the as-of date is dropped as
    expired.

    It never had to guess. The same ``drillDownURL`` this module already reads
    the root out of carries the full OCC contract -- ``tsla--260925c00370000``
    -- whose first six digits are ``YYMMDD``. All 1,201 strike rows of the
    2026-09-09 capture carry one. The vendor states the year; this reads it.

    ``None`` when the URL is missing or unparseable, which is a real degraded
    mode rather than an impossibility: the caller falls back to the heuristic
    and counts it, exactly as it already falls back for the root.

    NOT MEASURED to have mis-dated a live row. The client requests a 90-day
    window (``fetch(max_dte=90)``), and inside a window that narrow the
    heuristic happens to be right -- so this is a guess replaced by a published
    fact, not a bug caught in the wild, and saying otherwise would overstate
    it. The two failure modes are real for any caller that widens the window,
    and ``parse_nasdaq`` is public.
    """
    m = _DRILL.search(url) if url else None
    if m is None:
        return None
    try:
        return dt.date(2000 + int(m.group(2)), int(m.group(3)), int(m.group(4)))
    except ValueError:            # a URL naming month 13 is not a date
        return None


def _build(root: str, expiry: dt.date, right: str, strike: float, bid: float | None,
           ask: float | None, last: float | None, volume: float | None,
           oi: float | None, spot: float, priced_at: dt.datetime,
           r: float) -> OptionQuote | None:
    """One contract, with greeks solved locally from the quoted mid.

    ``priced_at`` is the instant the *quotes* were struck -- see
    :func:`quotes_struck_at` -- not the instant they arrived. It used to be the
    ingest instant, which priced a book the module itself declares 900 seconds
    old as though it were live, and over a weekend as though a whole weekend
    had not happened.

    **A side the vendor did not publish drops the contract; a side it published
    as zero, or a crossed pair, does not.** Those are two different facts.
    ``--`` is the absence of a quote, and writing a 0.0 bid for it would invent
    one. ``0.00`` is a quote -- nobody is bidding -- and so is a crossed pair;
    both used to be dropped here too, which made ``quotable()`` equal
    ``quotes`` by construction. Read-only at 2026-09-23T11:08Z, **0 of the
    1,544,847** Nasdaq rows in the recorded book carry a zero bid or a crossed
    quote, while ``parse_cboe`` keeps both and is measured on them: the router's
    ``quotable_share`` and ``assess_data``'s two-sided term read 100% for this
    source with the usability metric defined away. It also hid a held contract
    whose bid went to zero, so ``get_marks`` -- which tells "not carried" from
    "carried and nobody bids" by whether the occ is in ``quotes`` -- resurrected
    a stale mid from an older snapshot. Such a row is now kept as published,
    ``OptionQuote.mid`` is ``None`` for it, and nothing is solved from a mid
    that does not exist.

    ``0.00`` on BOTH sides is still dropped: nobody is quoting the contract at
    all, and ``test_an_unknown_greek_is_not_a_confident_zero`` pins that. The
    row kept is the one with a live price on at least one side.
    """
    if bid is None or ask is None or (bid <= 0 and ask <= 0):
        return None
    two_sided = bid > 0 and ask > 0 and ask >= bid
    mid = (bid + ask) / 2.0 if two_sided else None
    t = years_to_expiry(priced_at, expiry)
    # `or 0.0` used to stand here, which turned the solver's refusal into a
    # confident zero and then wrote `vega_known=True` beside it, because a zero
    # is not falsy enough to notice. Unknown is not zero: the None is kept, the
    # conservative 0.0 substitution stays because every arithmetic consumer of
    # `iv` expects a float, and `iv_known` is what says the number is ours.
    solved = (implied_vol(mid, spot, strike, t, right, r)
              if mid is not None else None)
    iv = solved if solved is not None else 0.0
    if iv > 0:
        delta = bs_delta(spot, strike, t, iv, right, r)
        gamma = bs_gamma(spot, strike, t, iv, r)
        # Theta by a one-day finite difference on the same model, which keeps it
        # consistent with the delta and gamma above rather than mixing sources.
        t2 = max(t - 1.0 / 365.0, 1e-6)
        theta = bs_price(spot, strike, t2, iv, right, r) - bs_price(
            spot, strike, t, iv, right, r)
        # Per volatility POINT, not per 1.00 of volatility: that is the
        # convention `OptionQuote.vega` carries, measured against the vendor
        # (`compute.greeks.bs_vega`), and the one
        # `learning.attribution.attribute` consumes. The same solve, the same
        # rate and the same tenor as the three above, so the five greeks on a
        # row are one model's answer rather than four of one and one of
        # another.
        vega = bs_vega_per_point(spot, strike, t, iv, r)
        iv_known = vega_known = True
    else:
        delta = gamma = theta = vega = 0.0
        # The IV solve refused, so nobody computed a volatility and nobody
        # computed a vega. Unknown is not zero: the flags are what stop the
        # placeholders reading, on disk a year later, as a contract the market
        # priced at no volatility and no volatility exposure.
        iv_known = vega_known = False
    try:
        occ = _occ(root, expiry, right, strike)
    except ValueError as exc:
        # A contract this code cannot name is a contract it cannot trade, and a
        # row that would raise here used to take the whole chain parse with it.
        # Dropped and counted rather than guessed at.
        log.warning("nasdaq row dropped: %s", exc)
        return None
    return OptionQuote(
        occ_symbol=occ, root=root, expiry=expiry,
        right=right, strike=strike, bid=bid, ask=ask,
        # Nasdaq publishes no sizes at all. Unknown is not zero: reading it as
        # zero once made every order look unfillable.
        bid_size=None, ask_size=None,
        # `--` for last means the contract has not traded. This used to write
        # the quoted mid, with no flag, into a field `option_book` records as
        # the traded price -- up to 122,840 of 1,544,847 recorded Nasdaq rows
        # (7.95%, read-only 2026-09-23T11:08Z) carry a `last` exactly equal to
        # their mid, an upper bound since a real print can land on the mid. A
        # modelled price must never be quoted as a recorded one. 0.0 is the
        # convention `parse_cboe` and `yahoo_chain` already use for the same
        # absence, so the recorded column now means one thing across sources;
        # every reader that prices (`flow._price_for_premium`,
        # `contracts._row`) prefers `mid` and `flow.is_unusual` refuses
        # `last <= 0.10`, so the zero is read conservatively everywhere.
        last=last if last is not None else 0.0,
        # `--` marks a strike Nasdaq published no figure for, on 36.8% of quoted
        # rows for volume and 28.9% for open interest (measured 2026-09-09). The
        # zero is the conservative substitute and stays; the flag is what says
        # it is ours rather than the vendor's, so a consumer cannot mistake an
        # unpublished figure for a measured one.
        volume=volume if volume is not None else 0.0,
        volume_known=volume is not None,
        open_interest=oi if oi is not None else 0.0,
        open_interest_known=oi is not None,
        iv=iv, iv_known=iv_known, delta=delta, gamma=gamma, theta=theta,
        # Vega IS computed here now, on every row whose implied volatility
        # solved, and the flag says which rows those are. It used to be a flat
        # `0.0, vega_known=False`, which was harmless while nothing read the
        # field and stopped being harmless twice over: the per-contract record
        # stores the column, and `app.py` hands it to the learning loop, where
        # a float zero is attributed as a confident $0.00 volatility leg on
        # every trade this feed ever carried. Nasdaq supplies 5,417 of the
        # 6,159 chain snapshots in the live store -- 88.0%, read-only at
        # 2026-09-21T02:32Z; it read 5,344 of 6,085 two days earlier, and the
        # share is the part that does not move.
        vega=vega, vega_known=vega_known,
    )


def parse_nasdaq(payload: dict, *, symbol: str, ingest_ts: dt.datetime,
                 spot: float, asof: dt.date,
                 r: float | None = None) -> ChainSnapshot:
    """Turn one Nasdaq response into a snapshot.

    ``spot`` is supplied by the caller rather than taken from the payload, so a
    live underlying price can be used with a delayed chain — the same separation
    the repricer depends on.

    ``r`` of ``None`` -- the default, and what the client uses -- solves every
    implied volatility and greek at the measured Treasury curve for that
    expiry's own tenor, falling back to the documented 4.00% default when no
    curve is loaded. It was a hard-coded ``0.04``.

    The rate is resolved **once per expiry** and recorded on the snapshot, and
    both of those matter. Nasdaq publishes no implied volatility, so this is
    where the book's volatility surface is created; if the repricer then reads
    the live curve again instead of this number, the two disagree whenever the
    curve has moved in between -- which it does, on a background thread, at
    least twice a day. Measured on the 2026-09-03 book rebuilt this way, a
    solve at 4.00% priced back at 3.81% moves the theoretical value a median of
    $1.50 per contract and stops it reproducing the market's own mid, against
    $0.0001 when the two agree. Never mix sources inside one snapshot: the rate
    is one of the sources.
    """
    # A 200 whose JSON is `null`, a list or a string, or whose `data`, `table`
    # or `rows` is the wrong shape, is no data rather than a traceback. The
    # bare `.get` chain raised AttributeError out of `NasdaqChainClient.fetch`,
    # which is documented "never raises"; the router caught it, but only as
    # "AttributeError", and a script calling `fetch` directly did not.
    data = payload.get("data") if isinstance(payload, dict) else None
    data = data if isinstance(data, dict) else {}
    table = data.get("table")
    table = table if isinstance(table, dict) else {}
    rows = table.get("rows")
    rows = [row for row in rows if isinstance(row, dict)] \
        if isinstance(rows, list) else []
    # `totalRecord` counts every row the vendor holds for the request, the
    # expiry-group headers included: "totalRecord 2352 rows = 2331 strike rows
    # + 21 expiry-group header rows" (docs/research/free-us-option-chain-data-
    # sources-for-tsla-quotes-oi-volume-.md, item 14). So it compares directly
    # with `len(rows)`, and fewer rows than it names means the request's
    # `limit` cut the book -- far strikes or far expiries missing, and GEX,
    # flow and the tradeable count computed on part of it. It was never read.
    #
    # Said, not refused. What arrived is real, two-sided and correctly priced;
    # a partial book still marks the positions it carries, and refusing it
    # would hand the cycle to another source for a reason no gate has measured
    # as disqualifying. NOT OBSERVED LIVE: the recorded maximum is 2,373
    # contracts seen, at least 1,187 strike rows against the 1,500 `limit`.
    total = _num(data.get("totalRecord"))
    if total is not None and total > len(rows):
        log.warning("nasdaq returned %d of the %d rows it holds for this "
                    "request; the book is truncated at the request limit and "
                    "GEX, flow and the tradeable count cover only part of it",
                    len(rows), int(total))
    # `lastTrade` is read for the underlying's own freshness, never for the
    # book's. `publisher_stamped` stays False because no field in this payload
    # dates the option quotes -- see ASSUMED_DELAY_S above. Reading the equity
    # clock as the option clock is the whole defect.
    underlying_ts, underlying_stamped = _as_of(data.get("lastTrade"), ingest_ts)
    underlying_last = _last_price(data.get("lastTrade"))
    snapshot_ts, stamped = ingest_ts, False
    # The instant every implied volatility, greek and rate below is solved at.
    # DELIBERATELY NOT `snapshot_ts`, and the two must not be merged: this is
    # when the quotes were *true*, while `snapshot_ts` is what `data_age_s`
    # measures the book's age from and already has `assumed_delay_s` added to
    # it. Setting `snapshot_ts` to this instant would subtract the delay in one
    # place and add it again in the other, reporting a 900-second-old book as
    # 1,800 seconds old.
    priced_at = quotes_struck_at(ingest_ts)

    quotes: list[OptionQuote] = []
    # The rate every implied volatility and greek below is solved at, resolved
    # once per expiry -- the tenor, and so the rate, depends on the expiry
    # alone -- and carried out on the snapshot so the repricer prices back at
    # the same number rather than at whatever the curve has moved to since.
    solved: dict[dt.date, float] = {}
    solved_source: str | None = "caller" if r is not None else None

    def rate_at(expiry: dt.date) -> float:
        nonlocal solved_source
        if expiry not in solved:
            if r is not None:
                solved[expiry] = r
            else:
                # At `priced_at`, the same instant the volatilities are solved
                # at. The tenor a rate is read at and the tenor it is used at
                # have to be one number or the curve is being read for a
                # contract that is not the one being priced.
                basis = rate_basis(years_to_expiry(priced_at, expiry),
                                   now=priced_at)
                solved[expiry] = basis.rate
                solved_source = merge_source(solved_source, basis.source)
        return solved[expiry]

    year = asof.year
    unnamed = 0
    guessed_year = 0
    disagreed = 0
    for row in rows:
        strike = _num(row.get("strike"))
        raw_expiry = row.get("expiryDate")
        if strike is None or not raw_expiry:
            continue
        url = row.get("drillDownURL")
        # The year the VENDOR publishes, out of the OCC contract at the tail of
        # the same URL the root comes from. `expiryDate` is "Sep 25" and
        # carries no year; the heuristic below supplied one by assuming any
        # date more than 180 days behind `asof` belonged to the next year,
        # which keeps a contract more than 180 days AHEAD dated a year early
        # and drops one a day behind as expired.
        published = _expiry_from_url(url)
        try:
            # "Sep 4" carries no year; roll forward when the month is behind us.
            parsed = dt.datetime.strptime(f"{raw_expiry} {year}", "%b %d %Y").date()
            if (parsed - asof).days < -180:
                parsed = parsed.replace(year=year + 1)
        except ValueError:
            # A month and day this parser cannot read is still a contract the
            # vendor named in full, so the published date is not thrown away
            # with it.
            if published is None:
                continue
            parsed = published
        if published is not None:
            if (published.month, published.day) != (parsed.month, parsed.day):
                # The two halves of one row disagree about which contract this
                # is. Counted and said out loud rather than settled silently:
                # the URL is the identifier the OCC symbol is built from, so it
                # wins, but a vendor contradicting itself is worth recording.
                disagreed += 1
            parsed = published
        else:
            guessed_year += 1
        if parsed < asof:
            continue
        # The vendor's own root where it gives one. Falling back to the
        # requested symbol keeps a renamed field from emptying the chain in
        # silence -- the lesson the space-padded OCC symbol taught -- but it is
        # a degraded mode and it is counted rather than assumed away.
        root = _root_from_url(url)
        if root is None:
            unnamed += 1
            root = symbol
        for right, prefix in (("C", "c_"), ("P", "p_")):
            q = _build(
                root, parsed, right, strike,
                _num(row.get(f"{prefix}Bid")), _num(row.get(f"{prefix}Ask")),
                _num(row.get(f"{prefix}Last")), _num(row.get(f"{prefix}Volume")),
                _num(row.get(f"{prefix}Openinterest")), spot, priced_at,
                rate_at(parsed),
            )
            if q is not None:
                quotes.append(q)

    if unnamed:
        log.warning("%d of %d Nasdaq rows carried no parseable drillDownURL; "
                    "their root is the requested %s and an adjusted series "
                    "among them would read as standard", unnamed, len(rows),
                    symbol)
    if guessed_year:
        log.warning("%d of %d Nasdaq rows published no expiry year, so it was "
                    "inferred from the as-of date; a contract more than 180 "
                    "days out would be dated a year early", guessed_year,
                    len(rows))
    if disagreed:
        log.warning("%d of %d Nasdaq rows disagree with their own "
                    "drillDownURL about the expiry month or day; the URL is "
                    "what the OCC symbol is built from and is what was used",
                    disagreed, len(rows))

    if underlying_stamped:
        # Recorded rather than acted on: the gap between the equity clock and
        # our ingest is a live check that the vendor is still publishing, and
        # it is what made the delay measurable in the first place. It is not
        # the book's age and must never be used as one.
        log.debug("nasdaq underlying stamped %s; option book dated by "
                  "assumption at %.0fs", underlying_ts, ASSUMED_DELAY_S)

    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=snapshot_ts, ingest_ts=ingest_ts,
        spot=spot, quotes=quotes, publisher_stamped=stamped,
        assumed_delay_s=ASSUMED_DELAY_S,
        underlying_last=underlying_last,
        underlying_last_ts=underlying_ts if underlying_stamped else None,
        solved_rates=solved,
        solved_rate_source=solved_source,
        # Nasdaq publishes neither implied volatility nor greeks: every one of
        # those five numbers is solved here, from the quoted mid, at the rate in
        # `solved_rates`. Labelled so a recorded row can never be mistaken for
        # a vendor measurement.
        greeks_source="solved",
        # And WHEN they were solved, which `greeks_source` cannot say. A row
        # written before this column existed reads back NULL, so a study can
        # tell the corrected rows from the ones that need re-deriving instead
        # of averaging the two.
        #
        # THE SHARE, AND HOW IT MUST BE COUNTED. An earlier draft of this
        # comment said "EVERY Nasdaq row already on disk ... reads back absent
        # here. The share is 100% and stays 100% until this code next writes a
        # row, which it has not yet done -- verified 2026-09-21T01:14Z, the
        # column is absent from all five date partitions of the recorded
        # book". Every clause of that was false, and the verification behind it
        # is the reason:
        #
        #   `pyarrow.dataset(root).schema` is a UNIFIED schema inferred from
        #   the FIRST fragment only. The book is partitioned by date, so the
        #   first fragment is the oldest file, written before this column
        #   existed -- and a column only the newest files carry therefore never
        #   appears in `d.schema.names`. No warning, no error. A silent false
        #   negative, and a claim of 100% resting on it.
        #
        # Counted per file with `tbot.storage.option_book.column_coverage`,
        # which reads every file's own schema: 4,264 of 1,542,182 Nasdaq rows
        # on disk carry a non-null value -- 0.28% present, 99.72% absent,
        # read-only at 2026-09-21T02:20Z. Both counts are a running total of a
        # store the bot appends to and are stamped for that reason; the durable
        # statement is that a NULL means "solved at ingest_ts, before the clamp"
        # and a value means "solved at the instant recorded".
        #
        # The earliest file carrying one is
        # part-nasdaq_chain-2026-09-20T13-15-...parquet, written twelve hours
        # BEFORE that draft's stated verification instant, and its rows read
        # greeks_solved_at 2026-09-18T20:00Z (Friday 16:00 ET) against an
        # ingest_ts of 2026-09-20T13:15Z -- the clamp working exactly as
        # designed, in the rows the draft said did not exist.
        greeks_solved_at=priced_at,
    )


def _truthy(raw: str) -> bool:
    return raw.strip().lower() in ("1", "true", "yes")


#: Was this source armed by the HOST, before anything read a file?
#:
#: Read at import, which is before ``app.build`` calls ``load_dotenv()`` and
#: therefore before ``.env`` has been merged into ``os.environ``. That ordering
#: is the safety property, and it is the same one ``_WEBULL_ARMED_AT_START``
#: exists for: a switch read after the merge would let a ``.env`` file point
#: this bot at a host whose robots.txt forbids it, on the next unattended
#: restart, with nobody having decided anything.
#:
#: It also makes the two gates agree BY CONSTRUCTION. ``CHAIN_SOURCES`` is
#: built at import and freezes its ``enabled`` flag there; if the client read
#: the live environment instead, a ``TBOT_ALLOW_NASDAQ`` in ``.env`` would arm
#: the client while leaving the source list disabled -- the host called while
#: the policy said otherwise, which is the permissive half of a split decision
#: winning. One frozen value, read by both.
_ARMED_AT_IMPORT: bool = _truthy(os.environ.get("TBOT_ALLOW_NASDAQ", ""))


def nasdaq_allowed(env: dict | None = None) -> bool:
    """Whether the operator has accepted the Nasdaq terms risk for the chain.

    ``api.nasdaq.com/robots.txt`` is a blanket ``User-agent: *`` /
    ``Disallow: /`` -- re-fetched 2026-09-21, HTTP/2 200, last modified
    2026-02-25. The standing rule is that such a source is disabled by default
    with the reason stated in code, so this is False unless the operator sets
    ``TBOT_ALLOW_NASDAQ`` **in the process environment**, not only in ``.env``:
    see :data:`_ARMED_AT_IMPORT` for why that distinction is the safety
    property rather than an inconvenience.

    ``env`` is for tests and for callers that hold their own mapping; with it
    the answer is computed fresh from that mapping.

    **What turning it off costs, stated rather than discovered.** This is the
    third chain source, added after Yahoo began returning 429 on every request.
    Without it the chain is Cboe alone, so a Cboe outage is a chain outage and
    the router has nothing to choose between. That is a real regression against
    "no single point of failure" -- and it is the operator's call to make
    knowingly, not one made silently by leaving an unresolved terms question in
    a docstring while the code kept calling the host every cycle.

    Reading the recorded book is NOT gated: the parquet on disk was lawfully
    obtained under the operator's own earlier decision, and refusing to read it
    would destroy a record rather than stop a request.
    """
    if env is not None:
        return _truthy(env.get("TBOT_ALLOW_NASDAQ", ""))
    return _ARMED_AT_IMPORT


class NasdaqChainClient:
    """Fetches the whole chain in one request.

    Refuses to make the request at all unless :func:`nasdaq_allowed`. The gate
    is here as well as in ``CHAIN_SOURCES`` because a source list is a policy
    statement and this is the only place the socket is actually opened: a
    caller that constructs this client directly -- ``app.py`` does -- would
    otherwise walk straight past the policy.
    """

    # Logged once per process, not once per cycle: a 60-second loop would
    # otherwise write 1,440 identical lines a day.
    _refusal_logged = False

    def __init__(self, *, timeout_s: float = 40.0,
                 client: httpx.Client | None = None):
        self._client = client or httpx.Client(
            timeout=timeout_s, follow_redirects=True, headers=_HEADERS)

    def close(self) -> None:
        self._client.close()

    def fetch(self, symbol: str = "TSLA", *, spot: float, asof: dt.date,
              ingest_ts: dt.datetime | None = None,
              max_dte: int = 90) -> ChainSnapshot | None:
        """Fetch and parse, or ``None`` on any failure.

        Never raises: a dead alternative source must not take down the cycle
        that was only consulting it for redundancy.
        """
        now = ingest_ts or dt.datetime.now(dt.UTC)
        if not nasdaq_allowed():
            # Not an error and not a health event: a source the operator has
            # not armed simply does not answer, exactly as a disabled
            # `SourceSpec` does. A cycle never raises.
            if not NasdaqChainClient._refusal_logged:
                NasdaqChainClient._refusal_logged = True
                log.info("nasdaq_chain not fetched: api.nasdaq.com/robots.txt "
                         "is User-agent: * / Disallow: / , so this source is "
                         "disabled by default. Set TBOT_ALLOW_NASDAQ=true to "
                         "override.")
            return None
        try:
            resp = self._client.get(
                _URL.format(symbol=symbol),
                params={
                    "assetclass": "stocks", "limit": "1500",
                    "fromdate": asof.isoformat(),
                    "todate": (asof + dt.timedelta(days=max_dte)).isoformat(),
                    "excode": "oprac", "callput": "callput",
                    "money": "all", "type": "all",
                },
            )
        except httpx.HTTPError:
            return None
        if resp.status_code != 200:
            return None
        try:
            payload = resp.json()
        except ValueError:
            return None
        snap = parse_nasdaq(payload, symbol=symbol, ingest_ts=now, spot=spot,
                            asof=asof)
        # Judged on what can be PRICED, not on what arrived. `_build` now keeps
        # a published zero bid and a crossed quote, so a book in which nothing
        # is two-sided would pass `not snap.quotes`; it was refused as "no data"
        # before that change and it still is.
        if not snap.quotable():
            return None

        # Second pass, on the spot the chain itself implies.
        #
        # The `spot` the caller supplied is a bootstrap: this endpoint needs one
        # to be asked for, and the only source available was the close of the
        # last five-minute bar. That price then sets every implied volatility
        # and every greek in the snapshot, so its staleness does not merely
        # skew a comparison -- it corrupts the book. Measured on 297 of one
        # session's five-minute bars, TSLA's median absolute move over five
        # minutes is $0.38, which mis-prices a delta-0.50 contract by $19,
        # against a $15-46 round-trip friction.
        #
        # Put-call parity reads the spot back out of the quotes that just
        # arrived, so it is exactly as fresh as the book it prices and costs no
        # request. The re-parse costs about 0.05s against a 60-second cycle.
        # A refusal keeps the bootstrap: `implied_spot` returns None rather than
        # a guess when too few pairs agree, and a spot invented from thin quotes
        # would mis-solve every greek -- which is the failure this prevents, not
        # one to relocate.
        #
        # At the instant the quotes were struck, like everything else solved
        # from this book. Put-call parity discounts the strike by `exp(-rT)`,
        # so reading T from the arrival instant makes a FROZEN book imply a
        # DRIFTING spot: measured over the weekend of 2026-09-20, the same
        # unchanged Friday-close book implied 364.418094 at 03:38 UTC and
        # 364.420993 at 05:23 UTC. That is $0.0029 over 1.75 hours, and it is
        # exactly `K * r * dT` -- $370 x 4.00% x 1.75/8760 = $0.00296 -- so it
        # is the discount factor moving, not the market, which was shut.
        implied = implied_spot(snap.quotes, quotes_struck_at(now),
                               reference=spot)
        if implied is None:
            log.info("no parity estimate; keeping the supplied spot %.2f", spot)
            return snap
        if abs(implied - spot) / spot > 0.05:
            # Five percent apart is not a stale bar -- TSLA's measured move over
            # thirty minutes is 0.25% at the median and 1.05% at the ninetieth
            # percentile -- it is a mismatch: a wrong symbol, a corrupted
            # payload, a chain from another day.
            #
            # The source is refused rather than resolved. Two independent
            # readings of one underlying that disagree this far mean one of them
            # is broken and nothing here can say which, so the honest answer is
            # that this source is not usable this cycle. The router then scores
            # the alternatives and picks one, which is what it is for. Keeping
            # the supplied spot would have been the worse half of the guess:
            # the seed is an unrelated five-minute bar, while parity is computed
            # from the very quotes it would be pricing.
            log.warning("parity spot %.2f disagrees with the supplied %.2f by "
                        "%.1f%%; refusing this chain rather than choosing one",
                        implied, spot, abs(implied - spot) / spot * 100)
            return None
        log.debug("parity spot %.2f (supplied %.2f)", implied, spot)
        return parse_nasdaq(payload, symbol=symbol, ingest_ts=now,
                            spot=implied, asof=asof)
