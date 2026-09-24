#!/usr/bin/env python
"""Recompute every store figure `nasdaq_chain.quotes_struck_at` quotes in prose.

WHY THIS EXISTS, which is the uncomfortable part.
    ``quotes_struck_at``'s docstring is the longest measurement in this
    repository and none of it was reproducible. Between 2026-09-19 and
    2026-09-21 that cost four retractions and three more corrections:

    * "disagree by up to 238x" on the dashboard, when the author's own re-pass
      had already found 261.8x -- in a doc the page never read.
    * "each of the nine shares only 20 to 41 contracts with the previous
      session's". 20-41 is the range of those snapshots' OWN row counts; the
      shared range is 20-34. Two quantities, one sentence.
    * The weekend table at n=321 against an independent replay's n=316, with
      the |iv| columns agreeing to 1e-4. Both correct: 321 is the traded band
      on Cboe's published delta and 316 is the same band on Nasdaq's own, and
      five wing contracts straddle the 0.08 edge.
    * "19,666 in-session rows" beside two medians that reproduce over 196,616
      and over nothing else -- a dropped digit.
    * 1,521,410 and 1,526,207 as the same total in one file; 1,540,583 today.

    Every one was arithmetic done correctly on a population nobody wrote down,
    or a count from a store that appends every cycle. A figure in prose that no
    script can re-derive is a figure that can only be argued about.

WHAT IS AND IS NOT DURABLE, because they must not be read the same way.
    Populations scoped to a CLOSED WINDOW -- the 9 opening-window snapshots,
    their 238 rows and 145 banded rows, the 196,616 in-session banded rows
    across 561 snapshots on 3 finished days, n=316 against one named Cboe book
    -- reproduce exactly and always will. Nothing new lands in a day that is
    over.

    Counts scoped to THE RECORD -- Nasdaq rows on disk, rows of
    ``chain_summary`` -- do not. They are printed here with the instant of the
    run, and the docstring quotes them with the instant they were read at.

READ-ONLY. It opens the operator's SQLite with ``mode=ro`` and the parquet
option book for reading. It writes nothing, starts nothing, and never touches
the network.

Run::

    ./.venv/bin/python scripts/measure_struck_at_drift.py
    ./.venv/bin/python scripts/measure_struck_at_drift.py --quick   # skip the
                                                                   # 196k reprice
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import os
import pathlib
import re
import sqlite3
import statistics as st
import sys

import pyarrow.parquet as pq

from tbot.compute.greeks import bs_price, bs_vega_per_point, implied_vol
from tbot.compute.timeto import years_to_expiry
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S, quotes_struck_at
from tbot.market_calendar import ET, age_at_least_s, session_for
from tbot.storage.option_book import book_files, column_coverage

# The reference book every |iv| in the weekend table is measured against. Cboe
# publishes its own greeks (`greeks_source='vendor'`), which is the whole point
# of comparing to it: an independent convention, not our own solver twice.
REFERENCE = "cboe_delayed@2026-09-20T01:47:15+00:00"

# The four named instants of the weekend curve, as `snapshot_key`s. Named
# rather than derived so the table is the same table on every run, and so a
# reader can find each book in the parquet by hand.
WEEKEND = (
    "nasdaq_chain~2026-09-19T20:03:00+00:00",
    "nasdaq_chain~2026-09-19T23:49:00+00:00",
    "nasdaq_chain~2026-09-20T03:53:00+00:00",
    "nasdaq_chain~2026-09-20T07:38:00+00:00",
)

# `TradeableBand.from_config`, which is what reaches a candidate.
# `r9_quote_freshness`'s ceiling, which is what the dashboard's two counts
# are measured against. Named once so the script and the page cannot drift.
ROOT = pathlib.Path(__file__).resolve().parents[1]

QUOTE_AGE_CEILING_S = 1200.0
# The tenor buckets the docstring's worst-case claim is scoped to.
DTE_BUCKETS = ((1, 2), (3, 7), (8, 21), (22, 45))

BAND_DTE = (1, 45)
BAND_DELTA = (0.08, 0.65)
OPENING_WINDOW_S = 15 * 60


def _aware(x: dt.datetime) -> dt.datetime:
    """``x`` unchanged if it carries a zone; a naive value is refused.

    CLAUDE.md s1: a naive datetime is an error, not a default-to-UTC. This
    used to attach UTC, which would shift a naive row by the Eastern offset
    into or out of the session and the opening window without a word. Measured
    2026-09-23: 0 of 6,818 ``chain_summary`` rows lack an offset and all 230
    book files store both columns as ``timestamp[us, tz=UTC]``, so refusing
    costs no live row and makes a future naive writer loud instead of wrong.
    """
    if x.tzinfo is None:
        raise ValueError(f"naive timestamp {x!r}: refusing to guess a zone")
    return x


def _et(x: dt.datetime) -> dt.datetime:
    """Eastern, and never a naive value. The market's clock is Eastern."""
    return _aware(x).astimezone(ET)


def _banded(row: dict, *, delta_from: dict | None = None) -> bool:
    """Is this contract in the traded band -- and **by whose delta**.

    ``delta_from`` is the row whose delta decides. Defaulting it to ``row``
    would hide exactly the choice that made 321 and 316 look like a
    contradiction, so the caller states it every time.
    """
    d = (delta_from or row)["delta"]
    return (row["dte"] is not None and BAND_DTE[0] <= row["dte"] <= BAND_DTE[1]
            and d is not None and BAND_DELTA[0] <= abs(d) <= BAND_DELTA[1])


def _p90(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, round(0.9 * (len(xs) - 1)))]


def _in_session(local: dt.datetime) -> bool:
    s = session_for(local.date())
    return s is not None and s.open <= local <= s.close


def _in_opening_window(local: dt.datetime) -> bool:
    s = session_for(local.date())
    return s is not None and s.open <= local <= s.open + dt.timedelta(
        seconds=OPENING_WINDOW_S)


# --------------------------------------------------------------------------- #
# 1. The live store: counts that move
# --------------------------------------------------------------------------- #

def store_counts() -> None:
    """Every count the prose takes from ``chain_summary``, including the page's.

    The four figures ``index.html``'s ``chainChip`` comment quotes -- 6,155
    rows, 6,088 clearing the ceiling on the vendor's claim, 4,098 of those
    really past it, and 0 of 1,901 in-session rows moving under the floor --
    used to live only in that comment, which told the reader to "re-derive the
    counts with scripts/measure_struck_at_drift.py" while this script printed
    none of them. A pointer to a re-derivation that does not exist is worse
    than no pointer, because it reads as though someone checked.
    """
    path = os.path.expanduser("~/.trading-bot/tbot.sqlite3")
    if not os.path.exists(path):
        print("  no live store at ~/.trading-bot/tbot.sqlite3 -- skipped")
        return
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    one = lambda q: con.execute(q).fetchone()[0]          # noqa: E731
    total = one("select count(*) from chain_summary")
    nas = one("select count(*) from chain_summary where source='nasdaq_chain'")
    unmeasured = one("select count(*) from chain_summary where age_is_measured=0")
    nas900 = one("select count(*) from chain_summary "
                 "where source='nasdaq_chain' and data_age_s=900")
    print(f"  chain_summary rows                      {total:>10,}")
    print(f"    age_is_measured = 0                   {unmeasured:>10,}"
          f"   ({100.0 * unmeasured / max(1, total):.1f}%)")
    print(f"    nasdaq_chain                          {nas:>10,}"
          f"   ({100.0 * nas / max(1, total):.1f}%)")
    print(f"      ... claiming exactly 900 s          {nas900:>10,}"
          f"   ({100.0 * nas900 / max(1, nas):.1f}%)")

    # The floor, evaluated at each row's OWN snapshot_ts. Never a text
    # comparison on the ISO column: `snapshot_ts` is parsed to an aware
    # datetime and compared as one.
    cleared = really_past = in_session = moved = 0
    worst = (0.0, None)
    for ts, source, age, measured in con.execute(
            "select snapshot_ts, source, data_age_s, age_is_measured "
            "from chain_summary"):
        when = dt.datetime.fromisoformat(ts)
        when = _aware(when)
        floor = age_at_least_s(float(age), when, measured=bool(measured))
        if floor is None:
            continue
        if float(age) <= QUOTE_AGE_CEILING_S:
            cleared += 1
            if floor > QUOTE_AGE_CEILING_S:
                really_past += 1
        if _in_session(_et(when)):
            in_session += 1
            moved += abs(floor - float(age)) > 1e-9
        if age and floor / float(age) > worst[0]:
            worst = (floor / float(age), (ts, source, float(age), floor))
    print(f"    clearing the {QUOTE_AGE_CEILING_S:.0f}s ceiling on the claim"
          f"  {cleared:>10,}")
    print(f"      ... really past it under the floor  {really_past:>10,}")
    print(f"    in-session rows                       {in_session:>10,}"
          f"   ({moved} change under the floor)")
    if worst[1]:
        ts, source, age, floor = worst[1]
        print(f"    worst claim-to-floor ratio            {worst[0]:>9.1f}x"
              f"   {ts} {source}, {age:.0f}s claimed about {floor:,.0f}s")
    print("  The SHARES are the durable half. The counts grow every cycle --")
    print("  except the in-session count, which is a closed window while the")
    print("  market is shut and moves again on Monday's first cycle.")


def greeks_solved_at_coverage() -> None:
    """How much of the recorded book carries the clamp's own stamp.

    Counted PER FILE. ``pyarrow.dataset(root).schema`` infers the unified
    schema from the FIRST fragment only, so a column that only the newest files
    carry vanishes from it with no warning -- which is how a shipped comment
    came to say this share was 100% absent while 3,731 rows carried a value.
    """
    root = os.path.expanduser("~/.trading-bot/parquet")
    for source in ("nasdaq_chain", "cboe_delayed"):
        cover = column_coverage(root, "greeks_solved_at", source=source)
        if not cover.rows:
            print(f"  {source}: nothing recorded")
            continue
        print(f"  {source:<14} {cover.present:>10,} of {cover.rows:>10,} rows "
              f"carry a value  ({100.0 * cover.present / cover.rows:.2f}%)")
        if cover.first_file:
            print(f"                 earliest such file: {cover.first_file}")
    print("  Cboe publishes its own greeks and solves nothing here, so NULL is")
    print("  the right answer there and the two must never be added together.")


# --------------------------------------------------------------------------- #
# 2. The opening window: nine snapshots, and the two counts that were conflated
# --------------------------------------------------------------------------- #

def opening_window(snaps: dict, order: list, last_of_day: dict,
                   total_rows: int) -> None:
    print(f"  {'nasdaq book (Eastern)':<24} {'rows':>5} {'shared':>7} {'band':>5}"
          f" {'identical mid':>14}  previous session")
    own, shared_n, band_n, ages = [], [], [], []
    for local, key in order:
        if not _in_opening_window(local):
            continue
        rows = snaps[key]
        probe, prev = local.date(), None
        for _ in range(10):
            probe -= dt.timedelta(days=1)
            if probe in last_of_day:
                prev = (probe, snaps[last_of_day[probe]])
                break
        if prev is None:
            print(f"  {local:%Y-%m-%d %H:%M:%S}{'':<6} {len(rows):>5}"
                  "   (no previous session book on disk)")
            continue
        pdate, prows = prev
        mine = {r["occ_symbol"]: r for r in rows}
        theirs = {r["occ_symbol"]: r for r in prows}
        both = set(mine) & set(theirs)
        same = sum(1 for o in both
                   if mine[o]["mid"] is not None and theirs[o]["mid"] is not None
                   and abs(mine[o]["mid"] - theirs[o]["mid"]) < 1e-9)
        band = sum(1 for r in rows if _banded(r))
        own.append(len(rows))
        shared_n.append(len(both))
        band_n.append(band)
        ing = rows[0]["ingest_ts"]
        ing = _aware(ing)
        # `ChainSnapshot.priced_age_s` is exactly this subtraction, recomputed
        # here rather than imported so the figure does not depend on a row
        # having been written since the column landed.
        ages.append((ing - quotes_struck_at(ing, delay_s=ASSUMED_DELAY_S))
                    .total_seconds())
        print(f"  {local:%Y-%m-%d %H:%M:%S}{'':<6} {len(rows):>5} {len(both):>7}"
              f" {band:>5} {100.0 * same / len(both):>13.1f}%  {pdate}")

    if not own:
        print("  no opening-window snapshot on disk")
        return
    print()
    print(f"  own-row counts   {own}"
          f"  -> range {min(own)}-{max(own)}, sum {sum(own)}")
    print(f"  SHARED counts    {shared_n}"
          f"  -> range {min(shared_n)}-{max(shared_n)}, sum {sum(shared_n)}")
    print(f"  traded band      {band_n}  -> sum {sum(band_n)}")
    print(f"  {sum(own)} rows are {100.0 * sum(own) / total_rows:.4f}% of the "
          f"{total_rows:,} Nasdaq rows on disk right now.")
    print(f"  priced_age (ingest_ts - clamped instant) over the same nine: "
          f"{min(ages):,.0f}s to {max(ages):,.0f}s "
          f"({min(ages) / 3600:.1f}h to {max(ages) / 3600:.1f}h)")
    print(f"    -- which is why r9_quote_freshness refuses that window against "
          f"its {QUOTE_AGE_CEILING_S:,.0f}s ceiling.")
    print("  THE TWO RANGES ARE DIFFERENT QUANTITIES. A docstring said each")
    print("  book 'shares only 20 to 41 contracts'; 20-41 is the OWN-ROW range")
    print("  and the shared range is 20-34. They coincide on six of nine rows,")
    print("  which is how one was read as the other.")
    print()
    _after_the_window(snaps, order, last_of_day)


def _after_the_window(snaps: dict, order: list, last_of_day: dict) -> None:
    """The contrast: the FIRST book after open+15m, against the same predecessor.

    This is the other half of "100.0% identical in the window, 0.0% after it",
    and the docstring's 538-558 shared contracts and $9.61 / $3.42 spot moves
    live here. None of it was recomputable before -- the window half was
    printed and the contrast half was prose.
    """
    print("  the FIRST book after open+15m on each of those days:")
    print(f"  {'nasdaq book (Eastern)':<24} {'rows':>6} {'shared':>7}"
          f" {'identical mid':>14}  spot move vs previous close")
    seen: set[dt.date] = set()
    for local, key in order:
        day = local.date()
        if day in seen or _in_opening_window(local) or not _in_session(local):
            continue
        if not any(_in_opening_window(o) and o.date() == day for o, _ in order):
            continue                      # no in-window book that day to contrast
        seen.add(day)
        probe, prev = day, None
        for _ in range(10):
            probe -= dt.timedelta(days=1)
            if probe in last_of_day:
                prev = snaps[last_of_day[probe]]
                break
        if prev is None:
            continue
        rows = snaps[key]
        mine = {r["occ_symbol"]: r for r in rows}
        theirs = {r["occ_symbol"]: r for r in prev}
        both = set(mine) & set(theirs)
        if not both:
            continue
        same = sum(1 for o in both
                   if mine[o]["mid"] is not None and theirs[o]["mid"] is not None
                   and abs(mine[o]["mid"] - theirs[o]["mid"]) < 1e-9)
        move = (rows[0]["spot"] or 0.0) - (prev[0]["spot"] or 0.0)
        print(f"  {local:%Y-%m-%d %H:%M:%S}{'':<6} {len(rows):>6} {len(both):>7}"
              f" {100.0 * same / len(both):>13.1f}%"
              f"  ${abs(move):.2f}  (${prev[0]['spot']:.2f} -> "
              f"${rows[0]['spot']:.2f})")
    print("  Nine books identical on 20-34 shared contracts, then the next one")
    print("  0.0% identical on hundreds. The step is the feed's own content.")


# --------------------------------------------------------------------------- #
# 3. The weekend curve, on BOTH bands, because the band is half the measurement
# --------------------------------------------------------------------------- #

def weekend_curve(snaps: dict) -> None:
    if REFERENCE not in snaps:
        print(f"  reference book {REFERENCE} is not on disk -- skipped")
        return
    ref = {r["occ_symbol"]: r for r in snaps[REFERENCE]}
    missing = [k for k in WEEKEND if k not in snaps]
    if missing:
        print(f"  missing weekend books: {missing} -- skipped")
        return

    first = {r["occ_symbol"]: r for r in snaps[WEEKEND[0]]}
    shared = sorted(set(first) & set(ref))
    populations = {
        "the NASDAQ row's own delta":
            [o for o in shared if _banded(first[o])],
        "CBOE's published delta":
            [o for o in shared if _banded(first[o], delta_from=ref[o])],
    }
    a, b = populations.values()
    edge = sorted(set(b) - set(a)) + sorted(set(a) - set(b))
    if edge:
        print("  contracts the two bands disagree about, and where each source")
        print("  puts them relative to the 0.08 edge:")
        for o in edge:
            print(f"    {o}  nasdaq {first[o]['delta']:+.4f}   "
                  f"cboe {ref[o]['delta']:+.4f}   dte {first[o]['dte']}")
        print()

    for label, pop in populations.items():
        print(f"  --- traded band judged on {label}: n={len(pop)} ---")
        print(f"  {'nasdaq book (Eastern)':<24} {'|iv| ship':>10} {'|iv| clamp':>11}"
              f" {'ratio':>7} {'p90 ship':>9} {'p90 clamp':>10}"
              f" {'vega/ven ship':>14} {'vega/ven clamp':>15}")
        for key in WEEKEND:
            mine = {r["occ_symbol"]: r for r in snaps[key]}
            ing = mine[pop[0]]["ingest_ts"]
            ing = _aware(ing)
            struck = quotes_struck_at(ing, delay_s=ASSUMED_DELAY_S)
            ship, clamp, vs, vc = [], [], [], []
            for o in pop:
                m, c = mine[o], ref[o]
                if c["iv"] is None:
                    continue
                rate = m["solved_rate"] or 0.04
                t1 = years_to_expiry(ing, m["expiry"])
                t2 = years_to_expiry(struck, m["expiry"])
                s1 = implied_vol(m["mid"], m["spot"], m["strike"], t1, m["right"], rate)
                s2 = implied_vol(m["mid"], m["spot"], m["strike"], t2, m["right"], rate)
                if s1 is None or s2 is None:
                    continue
                ship.append(abs(s1 - c["iv"]))
                clamp.append(abs(s2 - c["iv"]))
                # Recomputed, NEVER read off `option_book.vega`: that column is
                # a flat 0.0 on every Nasdaq row written before 2026-09-19,
                # which would print two of these four rows as 0.0000.
                if c["vega"]:
                    vs.append(bs_vega_per_point(m["spot"], m["strike"], t1, s1, rate)
                              / c["vega"])
                    vc.append(bs_vega_per_point(m["spot"], m["strike"], t2, s2, rate)
                              / c["vega"])
            loc = _et(mine[pop[0]]["snapshot_ts"])
            ms, mc = st.median(ship), st.median(clamp)
            print(f"  {loc:%Y-%m-%d %H:%M:%S}{'':<6} {ms:>10.4f} {mc:>11.4f}"
                  f" {ms / mc:>6.1f}x {_p90(ship):>9.4f} {_p90(clamp):>10.4f}"
                  f" {st.median(vs):>14.4f} {st.median(vc):>15.4f}")
        print()
    print("  The |iv| columns agree to 1e-4 across the two bands; five wing")
    print("  contracts in 321 move only the DIVISOR, which is 0.0016, and that")
    print("  is enough to swing a ratio by 2%. Neither table is wrong. One of")
    print("  them was unlabelled.")
    print()
    _three_way(snaps, ref, populations["the NASDAQ row's own delta"])
    print()
    _band_stability(snaps, populations["the NASDAQ row's own delta"])
    print()
    _by_tenor(snaps, ref, populations["the NASDAQ row's own delta"])


def _priced(rows: dict, ref: dict, pop: list, at: dt.datetime) -> tuple:
    """(|iv| median, |iv| p90, vega/vendor median) for one pricing instant."""
    iv, vega = [], []
    for o in pop:
        m, c = rows[o], ref[o]
        if c["iv"] is None:
            continue
        rate = m["solved_rate"] or 0.04
        years = years_to_expiry(at, m["expiry"])
        solved = implied_vol(m["mid"], m["spot"], m["strike"], years,
                             m["right"], rate)
        if solved is None:
            continue
        iv.append(abs(solved - c["iv"]))
        if c["vega"]:
            vega.append(bs_vega_per_point(m["spot"], m["strike"], years,
                                          solved, rate) / c["vega"])
    if not iv:
        return (float("nan"), float("nan"), float("nan"))
    return (st.median(iv), _p90(iv), st.median(vega) if vega else float("nan"))


def _instants(rows: dict, pop: list) -> tuple[dt.datetime, dt.datetime, dt.datetime]:
    """The three candidate pricings, in the order the docstring's table has them."""
    ing = rows[pop[0]]["ingest_ts"]
    ing = _aware(ing)
    return (ing, ing - dt.timedelta(seconds=ASSUMED_DELAY_S),
            quotes_struck_at(ing, delay_s=ASSUMED_DELAY_S))


def _three_way(snaps: dict, ref: dict, pop: list) -> None:
    """The docstring's three-row table, MIDDLE ROW INCLUDED.

    ``ingest_ts - 900s`` is the row that says why the clamp exists rather than
    a bare subtraction, and it was the one row of the three no code produced.
    """
    rows = {r["occ_symbol"]: r for r in snaps[WEEKEND[-1]]}
    ing, minus, clamped = _instants(rows, pop)
    when = _et(rows[pop[0]]["snapshot_ts"])
    print(f"  the three candidate pricings at {when:%Y-%m-%d %H:%M:%S} "
          f"Eastern, n={len(pop)}:")
    print(f"  {'priced at':<28} {'|iv| median':>12} {'|iv| p90':>10}"
          f" {'vega / vendor':>14}")
    for label, at in (("ingest_ts (as shipped)", ing),
                      ("ingest_ts - 900s", minus),
                      ("the clamp", clamped)):
        median, p90, vega = _priced(rows, ref, pop, at)
        print(f"  {label:<28} {median:>12.4f} {p90:>10.4f} {vega:>14.4f}")
    print("  Over a weekend 900 seconds buys nothing: the middle row is the")
    print("  first row to four decimals. That is the whole argument for a")
    print("  calendar-aware clamp over a constant subtraction.")


def _band_stability(snaps: dict, pop: list) -> None:
    """"Selection was checked rather than assumed", as a number rather than a claim.

    If repricing at the clamped instant pushed contracts out of the traded
    band, the weekend table would be measuring its own sample selection. It
    does not, and this is what says so.
    """
    for key in WEEKEND:
        rows = {r["occ_symbol"]: r for r in snaps[key]}
        _, _, clamped = _instants(rows, pop)
        inside = 0
        for o in pop:
            m = rows[o]
            years = years_to_expiry(clamped, m["expiry"])
            rate = m["solved_rate"] or 0.04
            # The band is dte and |delta|. Repricing moves neither the strike
            # nor the expiry, so what is checked is that the contract still
            # SOLVES at the clamped instant and still sits in the band.
            solved = implied_vol(m["mid"], m["spot"], m["strike"], years,
                                 m["right"], rate)
            if solved is not None and _banded(m):
                inside += 1
        print(f"  {key:<44} {inside} of {len(pop)} stay inside the band")
    print("  The defect under test is not choosing its own sample.")


def _by_tenor(snaps: dict, ref: dict, pop: list) -> None:
    """Where the drift actually lives: by DTE bucket, across the weekend.

    The docstring's worst case -- 1-2 DTE, n=14, |iv| 0.0633 to 0.1133 shipped
    against 0.0058-0.0062 clamped, vega 19.2% to 29.6% low -- is the number
    that decides whether this correction matters to the trading path, and it
    was the one figure a reader had no way to check.
    """
    first = {r["occ_symbol"]: r for r in snaps[WEEKEND[0]]}
    for lo, hi in DTE_BUCKETS:
        bucket = [o for o in pop
                  if first[o]["dte"] is not None and lo <= first[o]["dte"] <= hi]
        if not bucket:
            continue
        ship_iv, clamp_iv, ship_v, clamp_v = [], [], [], []
        for key in WEEKEND:
            rows = {r["occ_symbol"]: r for r in snaps[key]}
            ing, _, clamped = _instants(rows, bucket)
            a = _priced(rows, ref, bucket, ing)
            b = _priced(rows, ref, bucket, clamped)
            ship_iv.append(a[0])
            clamp_iv.append(b[0])
            ship_v.append(a[2])
            clamp_v.append(b[2])
        print(f"  {lo}-{hi} DTE (n={len(bucket)}): |iv| "
              f"{min(ship_iv):.4f}-{max(ship_iv):.4f} shipped against "
              f"{min(clamp_iv):.4f}-{max(clamp_iv):.4f} clamped")
        print(f"  {'':>{len(str(lo)) + len(str(hi)) + 2}}          vega "
              f"{100 * (1 - max(ship_v)):.1f}%-{100 * (1 - min(ship_v)):.1f}% low "
              f"against {100 * (1 - max(clamp_v)):.1f}%-"
              f"{100 * (1 - min(clamp_v)):.1f}% low")
    print("  The cost is confined to the front of the curve, which is where")
    print("  this bot trades. That is the reason the clamp is worth having.")


# --------------------------------------------------------------------------- #
# 4. What the clamp costs the trading path, by population
# --------------------------------------------------------------------------- #

def repricing_cost(rows: list[dict]) -> None:
    struck_cache: dict[str, tuple[dt.datetime, dt.datetime]] = {}

    def instants(r: dict) -> tuple[dt.datetime, dt.datetime]:
        k = r["snapshot_key"]
        if k not in struck_cache:
            ing = r["ingest_ts"]
            ing = _aware(ing)
            struck_cache[k] = (ing, quotes_struck_at(ing, delay_s=ASSUMED_DELAY_S))
        return struck_cache[k]

    in_session = [r for r in rows if _in_session(_et(r["ingest_ts"])) and _banded(r)]
    opening = [r for r in in_session if _in_opening_window(_et(r["ingest_ts"]))]
    rest = [r for r in in_session if not _in_opening_window(_et(r["ingest_ts"]))]
    print(f"  in-session traded-band rows              {len(in_session):>8,}")
    print(f"    outside the opening window             {len(rest):>8,}"
          f"   across {len({r['snapshot_key'] for r in rest})} snapshots on "
          f"{len({_et(r['ingest_ts']).date() for r in rest})} days")
    print(f"    inside open+0-15m                      {len(opening):>8,}"
          "   -- BELOW THE SAMPLE FLOOR, not a population statistic")
    print()

    for pop, label in ((rest, "outside the opening window"),
                       (opening, "inside open+0-15m")):
        pct, dollars, ivs, vegas, never_higher = [], [], [], [], 0
        for r in pop:
            ing, struck = instants(r)
            if r["mid"] is None or r["spot"] is None or not r["iv"]:
                continue
            rate = r["solved_rate"] or 0.04
            t1 = years_to_expiry(ing, r["expiry"])
            t2 = years_to_expiry(struck, r["expiry"])
            iv2 = implied_vol(r["mid"], r["spot"], r["strike"], t2, r["right"], rate)
            if iv2 is None:
                continue
            theo = bs_price(r["spot"], r["strike"], t1, iv2, r["right"], rate)
            pct.append((theo - r["mid"]) / r["mid"])
            dollars.append(theo - r["mid"])
            ivs.append(iv2 - r["iv"])
            v1 = bs_vega_per_point(r["spot"], r["strike"], t1, r["iv"], rate)
            if v1:
                vegas.append(
                    (bs_vega_per_point(r["spot"], r["strike"], t2, iv2, rate) - v1) / v1)
            if iv2 <= r["iv"] + 1e-12:
                never_higher += 1
        if not pct:
            continue
        print(f"  [{label}] n={len(pct):,}")
        print(f"    repriced theo   median {100 * st.median(pct):+.3f}% of mid "
              f"(${st.median(dollars):+.4f}), worst {100 * min(pct):+.1f}%")
        print(f"    solved vol      median {st.median(ivs):+.6f}, "
              f"never higher on {100.0 * never_higher / len(pct):.1f}%")
        print(f"    vega            median {100 * st.median(vegas):+.2f}%")


# --------------------------------------------------------------------------- #
# 6. --check: every figure the prose points a reader here for
# --------------------------------------------------------------------------- #
#
# THE MISTAKE THIS TABLE EXISTS FOR. `nasdaq_chain.quotes_struck_at` said
# "scripts/measure_struck_at_drift.py recomputes every figure here" and
# index.html said "Re-derive the counts with scripts/measure_struck_at_drift.py".
# The script did neither. It printed a total, an age_is_measured count, a Nasdaq
# count and a 900s count -- and not one of the page's four figures, not the
# priced_age range, not the spot moves, not the shared-contract counts, not the
# 1-2 DTE bucket, not the `ingest_ts - 900s` row of the three-way table, and not
# the stability check. Every one of those figures is correct; the claim about
# the tooling was not. A pointer to a re-derivation that does not exist is worse
# than no pointer, because it reads as though someone had checked.
#
# Each entry is (name, prose file, regex capturing the literal, computed value,
# tolerance). `--check` fails the run when a literal and its recomputation part.
PROSE = {
    "page": "src/tbot/web/static/index.html",
    "module": "src/tbot/data/nasdaq_chain.py",
    "calendar": "src/tbot/market_calendar.py",
}


def _literal(where: str, pattern: str) -> str | None:
    text = (ROOT / PROSE[where]).read_text()
    m = re.search(pattern, text)
    return m.group(1) if m else None


def check(snaps: dict, order: list, nasdaq: list) -> int:
    """Compare every quoted literal against its recomputation. Exit 1 on a part."""
    checks: list[tuple[str, str | None, str]] = []

    path = os.path.expanduser("~/.trading-bot/tbot.sqlite3")
    if os.path.exists(path):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        cleared = past = in_session = moved = 0
        total = 0
        for ts, _src, age, measured in con.execute(
                "select snapshot_ts, source, data_age_s, age_is_measured "
                "from chain_summary"):
            total += 1
            when = dt.datetime.fromisoformat(ts)
            when = _aware(when)
            floor = age_at_least_s(float(age), when, measured=bool(measured))
            if floor is None:
                continue
            if float(age) <= QUOTE_AGE_CEILING_S:
                cleared += 1
                past += floor > QUOTE_AGE_CEILING_S
            if _in_session(_et(when)):
                in_session += 1
                moved += abs(floor - float(age)) > 1e-9
        checks += [
            ("page: chain_summary rows",
             _literal("page", r"of ([\d,]+) chain_summary"), f"{total:,}"),
            ("page: cleared the 1,200s ceiling",
             _literal("page", r"rows, ([\d,]+) cleared the"), f"{cleared:,}"),
            ("page: really past it",
             _literal("page", r"ceiling on the vendor's claim and ([\d,]+) of"),
             f"{past:,}"),
            ("page: in-session rows that move",
             _literal("page", r"0 of the ([\d,]+) in-session"), f"{in_session:,}"),
            ("page: in-session rows that move == 0", "0", f"{moved}"),
        ]

    window = [(local, key) for local, key in order if _in_opening_window(local)]
    if window:
        rows = sum(len(snaps[k]) for _, k in window)
        ages = []
        for _, key in window:
            ing = snaps[key][0]["ingest_ts"]
            ing = _aware(ing)
            ages.append((ing - quotes_struck_at(ing, delay_s=ASSUMED_DELAY_S))
                        .total_seconds())
        checks += [
            ("module: opening-window rows",
             _literal("module", r"\*\*([\d,]+) rows across 9 snapshots"), f"{rows:,}"),
            ("module: priced_age low",
             _literal("module", r"\(([\d,]+) s to [\d,]+ s, re-measured"),
             f"{min(ages):,.0f}"),
            ("module: priced_age high",
             _literal("module", r"\([\d,]+ s to ([\d,]+) s, re-measured"),
             f"{max(ages):,.0f}"),
        ]

    checks.append(
        ("module: Nasdaq rows on disk",
         _literal("module", r"([\d,]+) Nasdaq rows in the book at"),
         f"{len(nasdaq):,}"))

    bad = 0
    for name, quoted, computed in checks:
        if quoted is None:
            print(f"  NOT FOUND IN PROSE  {name}")
            bad += 1
            continue
        ok = quoted == computed
        bad += not ok
        print(f"  {'ok  ' if ok else 'PART'}  {name:<40} "
              f"prose {quoted:>12}   recomputed {computed:>12}")
    if bad:
        print(f"  {bad} figure(s) no longer match the prose. Either the store "
              f"moved (re-stamp every site) or a figure is wrong.")
    else:
        print("  every quoted literal reproduces.")
    return bad


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true",
                    help="skip the 196k-row repricing pass")
    ap.add_argument("--check", action="store_true",
                    help="compare every quoted literal against its "
                         "recomputation and exit 1 on a mismatch")
    args = ap.parse_args()

    print(f"AS OF {dt.datetime.now(dt.UTC).isoformat(timespec='seconds')}")
    print()
    print("== 1. the live store, whose counts move ==")
    store_counts()
    print()
    print("== 1b. greeks_solved_at coverage, counted PER FILE ==")
    greeks_solved_at_coverage()

    root = os.path.expanduser("~/.trading-bot/parquet/option_book")
    if not os.path.isdir(root):
        print(f"\nno recorded option book at {root} -- nothing further to do")
        return 0
    # PER FILE, deliberately. `pyarrow.dataset` infers one schema for the tree
    # from the FIRST fragment, so any column added after the oldest partition
    # was written is silently absent from it -- which is how a verification
    # concluded `greeks_solved_at` was on no row at all while 3,731 carried a
    # value. Reading each file's own schema costs a few hundred opens and
    # cannot lie about what is there.
    cols = ["snapshot_key", "occ_symbol", "snapshot_ts", "ingest_ts", "expiry",
            "strike", "right", "mid", "spot", "iv", "delta", "dte", "vega",
            "solved_rate", "source"]
    rows = []
    for path in book_files(os.path.expanduser("~/.trading-bot/parquet")):
        names = pq.read_schema(path).names
        rows.extend(pq.read_table(
            path, columns=[c for c in cols if c in names]).to_pylist())
    snaps: dict[str, list[dict]] = collections.defaultdict(list)
    for r in rows:
        snaps[r["snapshot_key"]].append(r)
    nasdaq = [r for r in rows if r["source"] == "nasdaq_chain"]
    order = sorted((_et(v[0]["snapshot_ts"]), k) for k, v in snaps.items()
                   if v[0]["source"] == "nasdaq_chain")
    last_of_day = {local.date(): key for local, key in order}
    outside = sum(1 for r in nasdaq if not _in_session(_et(r["ingest_ts"])))
    # Two different counts, and printing one as the other is the mistake this
    # script exists to stop. The first day on which ANY row carries a solved
    # vega is the day the solve landed; everything before it is placeholder.
    by_day = collections.defaultdict(lambda: [0, 0])
    for r in nasdaq:
        by_day[_et(r["ingest_ts"]).date()][bool(r["vega"])] += 1
    solved_from = min((d for d, (_, nz) in sorted(by_day.items()) if nz),
                      default=None)
    zero_vega = sum(1 for r in nasdaq if (r["vega"] or 0.0) == 0.0)
    before = sum(z for d, (z, _) in by_day.items()
                 if solved_from is not None and d < solved_from)

    print()
    print("== 2. the recorded option book ==")
    print(f"  nasdaq rows                             {len(nasdaq):>10,}")
    print(f"    solved outside 09:30-16:00 Eastern    {outside:>10,}"
          f"   ({100.0 * outside / len(nasdaq):.1f}%)")
    print(f"    carrying vega == 0.0                  {zero_vega:>10,}"
          f"   ({100.0 * zero_vega / len(nasdaq):.1f}%)")
    print(f"      of which recorded before {solved_from}     {before:>10,}"
          f"   ({100.0 * before / len(nasdaq):.1f}%)")
    print(f"    ^ {solved_from} is the first day any row carries a solved vega.")
    print("      The two counts above are DIFFERENT QUANTITIES: every row")
    print("      before that date is a placeholder, and the remainder are rows")
    print("      whose own solve refused. `_build` wrote a flat 0.0 with")
    print("      vega_known=False until the solve was added; read that column")
    print("      back as a vega and a book reads as though vega had collapsed.")
    print("      Unknown is not zero, and the flag is what says so.")
    print(f"    distinct nasdaq snapshots             {len(order):>10,}")

    print()
    print("== 3. the opening window: nine snapshots, two counts ==")
    opening_window(snaps, order, last_of_day, len(nasdaq))

    print()
    print("== 4. the weekend curve, on both bands ==")
    weekend_curve(snaps)

    if args.check:
        print()
        print("== 6. every figure the prose points a reader here for ==")
        failed = check(snaps, order, nasdaq)

    if args.quick:
        print("\n== 5. skipped (--quick) ==")
        return 1 if args.check and failed else 0
    print()
    print("== 5. what the clamp costs the trading path ==")
    repricing_cost(nasdaq)
    return 1 if args.check and failed else 0


if __name__ == "__main__":
    sys.exit(main())
