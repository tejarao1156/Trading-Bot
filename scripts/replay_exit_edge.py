#!/usr/bin/env python
"""Is the exit edge real? Replay the live exit ladder on recorded OPRA quotes.

Read-only, offline, and **free**. It reads the Databento downloads already in
``~/.trading-bot/databento_cache`` and constructs no vendor client: nothing in
:mod:`tbot.research.opra_cache` or :mod:`tbot.research.intraday_exit_replay`
can reach a billable endpoint, and ``TBOT_ALLOW_DATABENTO`` is never consulted
because there is nothing here to arm.

    python scripts/replay_exit_edge.py                 # full report
    python scripts/replay_exit_edge.py --floor-only    # the identity-free part
    python scripts/replay_exit_edge.py --cache DIR

**Two halves, because only one of them can be answered today.**

*The break-even floor* needs prices and nothing else, so it runs now. It says
what win rate the exit ladder's own geometry requires against the friction these
sessions actually printed -- ``0.5 + c/P`` -- and any exit edge has to beat it.

*The replay itself* needs to know which contract each ``instrument_id`` is, and
that is not on this disk. It refuses, and prints the exact request the operator
would have to make. It does not guess a strike from a price, infer an expiry, or
run on unidentified contracts.

**The exit code is the verdict.** ``0`` only for a published margin (or for
``--floor-only`` and ``--build-map``, which conclude nothing about an edge);
``1`` no cached slices; ``2`` refused for want of identity; ``3`` the fixture
harness; ``4`` a real-identity run whose report published nothing, which is
the normal case below the sample floor of thirty.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.research.intraday_exit_replay import (
    RULES_APPLIED,
    RULES_NOT_APPLIED,
    RULES_PARTIALLY_APPLIED,
    ReplayConfig,
    measure_break_even_floor,
    measure_session_calm,
    replay_cached_sessions,
)
from tbot.research.opra_cache import (
    cache_dir,
    discover,
    iter_minutes,
    opra_sessions,
)
from tbot.research.opra_symbols import (
    SYMBOL_MAP_FILENAME,
    FixtureResolver,
    SymbolMapMissing,
    build_symbol_map,
    load_resolver,
)

INSUFFICIENT_EXIT = 4
"""A real-identity replay whose report published nothing. Deliberately not 0.

The same code, for the same reason, as ``INSUFFICIENT_EXIT`` in
``scripts/replay_recorded_book_exits.py``: a cron job, a CI step and a shell
``&&`` read an exit code, and none of them reads a ``NO FINDING`` banner.
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", default=None,
                    help="cache directory (default: ~/.trading-bot/databento_cache)")
    ap.add_argument("--floor-only", action="store_true",
                    help="only the identity-free break-even measurement")
    ap.add_argument("--prove-pipeline-with-fixture-identity", action="store_true",
                    dest="prove",
                    help=("run the whole replay over the real recorded sessions "
                          "with MADE-UP contract identity, to exercise the code "
                          "path end to end. Produces NO finding and always exits "
                          "non-zero"))
    ap.add_argument("--build-map", metavar="DEFINITIONS_CSV", default=None,
                    help=("build symbol_map.json from a Databento `definition` "
                          "CSV and exit; this is step 3 of the operator request "
                          "printed when no map exists, and it spends nothing"))
    args = ap.parse_args(argv)
    cache = args.cache

    if args.build_map:
        out = (Path(cache) if cache else cache_dir()) / SYMBOL_MAP_FILENAME
        mapping = build_symbol_map(args.build_map, out=out)
        print(f"wrote {len(mapping):,} instrument ids to {out}")
        return 0

    slices = discover(cache)
    if not slices:
        print("no cached Databento slices found; nothing to replay",
              file=sys.stderr)
        return 1

    print("=" * 78)
    print("CACHED SLICES  (already paid for; this script spends nothing)")
    print("=" * 78)
    for sl in slices:
        print(f"  {sl.describe()}")

    sessions = opra_sessions(cache)
    print(f"\n{len(sessions)} OPRA session(s) will be used, one slice each: "
          f"{', '.join(str(d) for d in sessions)}")
    dropped = [s for s in slices
               if s.schema == "cbbo-1m" and s not in sessions.values()]
    for sl in dropped:
        print(f"  NOT used (a subset of a wider slice for the same session, "
              f"counting it twice would double-weight those minutes): {sl.path.name}")

    cfg = ReplayConfig.from_live_config()
    print(f"\nhard constraints, read from the live config (profile "
          f"'{cfg.profile}'): {cfg.as_dict()}")

    # What kind of days these were, before any number measured on them. A
    # result from three sessions means nothing until a reader knows where
    # those three sat, and "quiet" is a measurement, not an impression.
    print("\n" + "=" * 78)
    print("WHAT KIND OF DAYS THESE WERE  (the sample, before any result)")
    print("=" * 78)
    for _day, calm in measure_session_calm(sessions.keys(), cache).items():
        print(f"  {calm.describe()}")

    print("\n" + "=" * 78)
    print("BREAK-EVEN FLOOR  (needs prices only -- no contract identity)")
    print("=" * 78)
    print("A win pays 0.5P - c and a loss costs 0.5P + c, so the exit ladder's")
    print("own geometry needs a win rate of 0.5 + c/P. Measured over every")
    print("contract-minute that clears the hard constraints -- two-sided, sized")
    print("on both sides, affordable, and inside the premium and spread limits,")
    print("which is the same predicate the replay below ranks on. The universe is")
    print("UNFILTERED on open interest: cbbo-1m publishes none, so R3's floor of")
    print(f"{cfg.min_open_interest} did not run and nothing was substituted for it.")
    for _day, sl in sessions.items():
        print(f"  {measure_break_even_floor(sl, config=cfg).describe()}")

    if args.floor_only:
        return 0

    print("\n" + "=" * 78)
    print("INTRADAY EXIT REPLAY")
    print("=" * 78)
    fixture = False
    try:
        resolver = load_resolver(cache)
    except SymbolMapMissing as exc:
        if not args.prove:
            print("REFUSED -- no contract identity, and this replay will not "
                  "invent one.\n")
            print(exc)
            return 2
        # The harness path. It exists because "run the code against live data
        # before believing it works" is this repository's own practice and five
        # real bugs here were invisible to review, and because the only live
        # data available is quotes with no identity attached. What comes out is
        # a proof that the pipeline runs, and nothing else: every row carries
        # provenance="fixture" and `summarise` publishes no statistic off it.
        fixture = True
        expiry = max(sessions) + dt.timedelta(days=7)
        ids: set[int] = set()
        for sl in sessions.values():
            for _minute, quotes in iter_minutes(sl.path):
                ids.update(q.instrument_id for q in quotes)
                break                      # the first minute names the whole book
        resolver = FixtureResolver.arbitrary(ids, expiry)
        print("!" * 78)
        print("PIPELINE PROOF ONLY -- CONTRACT IDENTITY IS MADE UP.")
        print("The quotes below are real and recorded; which contract each one")
        print("is, is not. Nothing here is a measurement of anything, and the")
        print("report at the end refuses to publish a margin for that reason.")
        print("!" * 78)

    summary = replay_cached_sessions(resolver, directory=cache, config=cfg)
    total_unfilled = total_anomalies = 0
    for session in summary.sessions:
        print(f"  {session.describe()}")
        print(f"    {session.refusals_line()}")
        total_unfilled += session.unfilled_exit_minutes
        total_anomalies += len(session.anomalies)
        for anomaly in session.anomalies:
            print(f"    anomaly: {anomaly}")
    # Printed, not left to be discovered by instrumenting the code. An exit that
    # could not fill and a minute the recording contradicted itself on are both
    # things a reader has to be able to see the count of; "zero" is a result and
    # an absent line is not.
    print(f"\nacross all sessions: {total_unfilled} exit minute(s) with no bid "
          f"to sell into, {total_anomalies} anomal{'y' if total_anomalies == 1 else 'ies'}")
    print("\nwhere this replay knowingly differs from the live path "
          f"({len(summary.sessions[0].divergences) if summary.sessions else 0} "
          f"places; {len(RULES_APPLIED)} live rules ARE applied in full, "
          f"{len(RULES_PARTIALLY_APPLIED)} in part, "
          f"{len(RULES_NOT_APPLIED)} not at all):")
    for line in summary.sessions[0].divergences if summary.sessions else ():
        print(f"  - {line}")
    print()
    if summary.report is not None:
        print(summary.report.summary())
        print(f"exit reasons: {summary.report.exit_reasons}")
    # A real-identity run that published nothing -- below the sample floor, on a
    # price tier nobody ranked, or with no report at all -- is not a successful
    # measurement either. It used to fall through to 0, the same code as a
    # published margin, while the sister script returns 4 for exactly this.
    # The gate is `published`, the report's own verdict, not a count re-derived
    # here: summarise() already refuses on every ground there is. The fixture
    # harness is excluded: its report never publishes, by design, and it keeps
    # its own code 3 so the two kinds of non-finding stay distinguishable.
    if not fixture and (summary.report is None or not summary.report.published):
        print("\nVERDICT: INSUFFICIENT. The report published no statistic; "
              "this run measured the pipeline, not an edge.")
        return INSUFFICIENT_EXIT
    # Non-zero on the harness path so a fixture run can never be mistaken for a
    # successful measurement by anything that reads an exit code.
    return 3 if fixture else 0


if __name__ == "__main__":
    raise SystemExit(main())
