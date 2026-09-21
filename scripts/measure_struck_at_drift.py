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
import sqlite3
import statistics as st
import sys

import pyarrow.dataset as ds

from tbot.compute.greeks import bs_price, bs_vega_per_point, implied_vol
from tbot.compute.timeto import years_to_expiry
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S, quotes_struck_at
from tbot.market_calendar import ET, session_for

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
BAND_DTE = (1, 45)
BAND_DELTA = (0.08, 0.65)
OPENING_WINDOW_S = 15 * 60


def _et(x: dt.datetime) -> dt.datetime:
    """Eastern, and never a naive value. The market's clock is Eastern."""
    if x.tzinfo is None:
        x = x.replace(tzinfo=dt.UTC)
    return x.astimezone(ET)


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
          f"   ({100.0 * unmeasured / total:.1f}%)")
    print(f"    nasdaq_chain                          {nas:>10,}"
          f"   ({100.0 * nas / total:.1f}%)")
    print(f"      ... claiming exactly 900 s          {nas900:>10,}"
          f"   ({100.0 * nas900 / max(1, nas):.1f}%)")
    print("  The SHARES are the durable half. The counts grow every cycle.")


# --------------------------------------------------------------------------- #
# 2. The opening window: nine snapshots, and the two counts that were conflated
# --------------------------------------------------------------------------- #

def opening_window(snaps: dict, order: list, last_of_day: dict,
                   total_rows: int) -> None:
    print(f"  {'nasdaq book (Eastern)':<24} {'rows':>5} {'shared':>7} {'band':>5}"
          f" {'identical mid':>14}  previous session")
    own, shared_n, band_n = [], [], []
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
    print("  THE TWO RANGES ARE DIFFERENT QUANTITIES. A docstring said each")
    print("  book 'shares only 20 to 41 contracts'; 20-41 is the OWN-ROW range")
    print("  and the shared range is 20-34. They coincide on six of nine rows,")
    print("  which is how one was read as the other.")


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
            ing = ing.replace(tzinfo=dt.UTC) if ing.tzinfo is None else ing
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


# --------------------------------------------------------------------------- #
# 4. What the clamp costs the trading path, by population
# --------------------------------------------------------------------------- #

def repricing_cost(rows: list[dict]) -> None:
    struck_cache: dict[str, tuple[dt.datetime, dt.datetime]] = {}

    def instants(r: dict) -> tuple[dt.datetime, dt.datetime]:
        k = r["snapshot_key"]
        if k not in struck_cache:
            ing = r["ingest_ts"]
            ing = ing.replace(tzinfo=dt.UTC) if ing.tzinfo is None else ing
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


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--quick", action="store_true",
                    help="skip the 196k-row repricing pass")
    args = ap.parse_args()

    print(f"AS OF {dt.datetime.now(dt.UTC).isoformat(timespec='seconds')}")
    print()
    print("== 1. the live store, whose counts move ==")
    store_counts()

    root = os.path.expanduser("~/.trading-bot/parquet/option_book")
    if not os.path.isdir(root):
        print(f"\nno recorded option book at {root} -- nothing further to do")
        return 0
    data = ds.dataset(root, format="parquet", partitioning="hive")
    cols = ["snapshot_key", "occ_symbol", "snapshot_ts", "ingest_ts", "expiry",
            "strike", "right", "mid", "spot", "iv", "delta", "dte", "vega",
            "solved_rate", "source"]
    rows = data.to_table(columns=cols).to_pylist()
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

    if args.quick:
        print("\n== 5. skipped (--quick) ==")
        return 0
    print()
    print("== 5. what the clamp costs the trading path ==")
    repricing_cost(nasdaq)
    return 0


if __name__ == "__main__":
    sys.exit(main())
