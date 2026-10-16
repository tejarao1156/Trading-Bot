#!/usr/bin/env python
"""Read-side report for the forward shadow loop (Part 1).

What the bot has predicted every cycle since the loop was wired in, and how
those predictions have scored once their hold elapsed. Read-only: opens the
live database read-only and writes nothing.

    python scripts/shadow_report.py
    python scripts/shadow_report.py --db ~/.trading-bot/tbot.sqlite3 --signal opening_drive
"""

from __future__ import annotations

import argparse
import datetime as dt
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.shadow import stats_for
from tbot.storage.shadow import (
    ARM_SIGNALS,
    DETECTS,
    HOST_GAP_DETECTS,
    RICH_LIFTED_SIGNAL,
    all_degraded_windows,
    load_arm_sessions,
    load_context,
    load_shadow_predictions,
)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=os.path.join(
        os.path.expanduser("~"), ".trading-bot", "tbot.sqlite3"))
    ap.add_argument("--signal", default=None,
                    help="Only this proposing signal, e.g. opening_drive")
    ap.add_argument("--allowed-only", action="store_true",
                    help="Only candidates the risk rules allowed")
    args = ap.parse_args(argv)

    if not os.path.exists(args.db):
        print(f"no database at {args.db}; nothing to report", file=sys.stderr)
        return 1

    import sqlite3
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        rows = load_shadow_predictions(conn)
        # An outage is not a market condition (CLAUDE.md section 5). Found
        # from this same connection, before it closes, so the one shipped
        # reader of shadow_prediction applies the same exclusion
        # ``graded_by_signal`` already computes and tests -- it was built,
        # tested and never called from here, which let a resolved-during-
        # outage row count as evidence about a strategy.
        windows = all_degraded_windows(conn)
        # What the counterfactual rows were measured on (the sibling table; empty on a ledger
        # no build with it has written to, which is not an error).
        context = load_context(conn, RICH_LIFTED_SIGNAL)
        arm_context = load_arm_sessions(conn)
    except sqlite3.OperationalError as exc:
        if "no such table" in str(exc):
            print("no shadow_prediction table yet -- the running process has "
                 "not been restarted onto a build with the forward shadow "
                 "loop (tbot.storage.db.migrate creates it on the next "
                 "start)", file=sys.stderr)
            return 1
        raise
    finally:
        conn.close()

    if args.signal:
        rows = [r for r in rows if r.signal == args.signal]
    if args.allowed_only:
        rows = [r for r in rows if r.risk_allowed]

    def _degraded(r) -> bool:
        when = r.outcome_at
        # A naive stamp cannot be tested against a window built from
        # tz-aware bounds (comparing naive to aware raises); such a row is
        # left in rather than guessed about, same as `graded_by_signal`.
        if when is None or when.tzinfo is None:
            return False
        return any(w.covers(when) for w in windows)

    print("=" * 78)
    print("FORWARD SHADOW LOOP -- read-side report  (provenance: recorded, "
         "out-of-sample by construction)")
    print("=" * 78)
    if not rows:
        print("no predictions recorded yet")
        return 0

    print(f"degraded window(s) found: {len(windows)} "
         f"(searched for: {DETECTS}; and {HOST_GAP_DETECTS})")
    for w in windows:
        print(f"  {w.describe()}")

    signals = sorted({r.signal or "" for r in rows})
    for sig in signals:
        subset_all = [r for r in rows if (r.signal or "") == sig]
        excluded = [r for r in subset_all if _degraded(r)]
        subset = [r for r in subset_all if not _degraded(r)]
        allowed = [r for r in subset if r.risk_allowed]
        refused = [r for r in subset if not r.risk_allowed]
        stats = stats_for(subset)
        print()
        print(f"signal: {sig or '(unlabelled)'}")
        if sig == RICH_LIFTED_SIGNAL:
            # A counterfactual: never proposed, never ordered, and refused by the opening
            # drive's rich-expiry skip -- not by a risk rule (LEARN-RICH-SHADOW). Read apart
            # from `opening_drive` above, which this block is never summed into.
            print("  COUNTERFACTUAL -- contracts the opening drive would have proposed with its "
                 "rich-expiry skip lifted; modelled from the recorded chain, before fees, not "
                 "fills. Refused by the skip (RICH_SKIP), not by a risk rule. Not part of the "
                 "opening_drive record above or below.")
            pts = sorted(
                100.0 * c["rich_premium"] for r in subset
                if (c := context.get((r.cycle_at.astimezone(dt.UTC).isoformat(),
                                      r.occ_symbol))) is not None
                and c["rich_premium"] is not None)
            if pts:
                print(f"  premium over realised of the expiries skipped, in vol points: "
                     f"min {pts[0]:+.1f}, median {pts[len(pts) // 2]:+.1f}, "
                     f"max {pts[-1]:+.1f} over {len(pts)} of {len(subset)} rows "
                     f"(the rest carry no reading)")
        if sig in ARM_SIGNALS:
            # An ARM (LEARN-RICH-SHADOW 2): the contract the drive would have taken on the
            # first cycle it fired in a session, with the cost gate, the spread rule and the
            # rich skip lifted. One row per session per direction, so the independent unit is
            # the SESSION; never part of the opening_drive record.
            print("  ARM / COUNTERFACTUAL -- the contract the opening drive would have taken on "
                 "the first cycle it fired in a session, with the cost gate, the spread rule "
                 "and the rich-expiry skip lifted; modelled from the recorded chain, before "
                 "fees, not fills. One row per session per direction. Not part of the "
                 "opening_drive record, and no finding about which contract type is better.")
            for r in subset:
                c = arm_context.get((r.cycle_at.astimezone(dt.UTC).isoformat(), r.occ_symbol))
                if c is None:
                    continue
                print(f"    {c['market_date']} {c['right']} {r.occ_symbol} dte={c['dte']} "
                     f"|delta|={c['abs_delta']:.3f} cost=${c['cost']:.2f} "
                     f"spread=${c['spread_dollars']:.2f} ({c['spread_fraction']:.1%}) "
                     f"friction=${c['friction']:.2f} failed={c['stages_failed']}"
                     + (f" same_as={c['same_as']}" if c["same_as"] else "")
                     if None not in (c["abs_delta"], c["cost"], c["spread_dollars"],
                                     c["spread_fraction"], c["friction"]) else
                     f"    {c['market_date']} {c['right']} {r.occ_symbol} dte={c['dte']} "
                     f"failed={c['stages_failed']} (some measurements unreadable)")
        per_date: dict[str, int] = {}
        for r in subset:
            per_date[r.market_date.isoformat()] = per_date.get(
                r.market_date.isoformat(), 0) + 1
        print(f"  rows per market date: {dict(sorted(per_date.items()))}")
        print(f"  candidates recorded: {len(subset)} "
             f"(risk allowed {len(allowed)}, refused {len(refused)}); "
             f"excluded as degraded: {len(excluded)}")
        by_rule: dict[str, int] = {}
        for r in refused:
            for code in (r.refusing_rule or "").split(";"):
                if code:
                    by_rule[code] = by_rule.get(code, 0) + 1
        if by_rule:
            print(f"  refused by: {dict(sorted(by_rule.items()))}")
        print(f"  n={stats.n}  independent_n={stats.independent_n}  "
             f"unknown={stats.unknown}")
        if stats.win_rate is None:
            print("  win rate: n/a -- nothing resolved WIN/LOSS yet")
        else:
            print(f"  win rate: {stats.wins}/{stats.wins + stats.losses} = "
                 f"{stats.win_rate:.1%}")
            lo, hi = stats.ci95
            print(f"  95% CI (Wilson, uncorrected -- a descriptive interval, "
                 f"not the evidence gate): [{lo:.1%}, {hi:.1%}] over "
                 f"{stats.wins + stats.losses} CORRELATED rows")
            # `None` when NO graded row could be placed on the timeline --
            # every one carrying an unreadable or naive `cycle_at` /
            # `resolve_after`. Unpacking it raised `TypeError: cannot unpack
            # non-sequence NoneType` and took the whole report down, at the
            # exact moment the report's job is to say the evidence is
            # unusable. Unknown is not zero and it is not a crash either.
            if stats.ci95_independent is None:
                print("  95% CI over INDEPENDENT hold windows: UNKNOWN -- no "
                     "graded row carries a readable, timezone-aware "
                     "cycle_at/resolve_after pair, so no window could be "
                     "placed on the timeline. The interval above is computed "
                     "over correlated rows and says less than it looks.")
            else:
                ilo, ihi = stats.ci95_independent
                print(f"  95% CI over the {stats.independent_n} INDEPENDENT "
                     f"hold window(s) ({stats.independent_wins} won): "
                     f"[{ilo:.1%}, {ihi:.1%}] -- this is the one that says "
                     f"how much is known. The line above is computed over "
                     f"rows whose holds overlap and is narrower than the "
                     f"evidence supports.")
            print(f"  mean P&L: {stats.mean_pnl_pct:+.1%}  "
                 f"median P&L: {stats.median_pnl_pct:+.1%}")
        print("  base rate: not computed -- no unconditioned control stream "
             "is shadow-recorded yet, so a base rate would be fabricated. "
             "See tbot/learning/shadow.py.")
        if stats.independent_n < MIN_INDEPENDENT:
            print(f"  evidence gate: INSUFFICIENT -- {stats.independent_n} "
                 f"independent observation(s) against a floor of "
                 f"{MIN_INDEPENDENT}, and no base rate to compare against "
                 f"even once that floor is cleared. Refusing to conclude is "
                 f"the correct reading at this sample size.")
        else:
            print(f"  evidence gate: NOT RUN -- {stats.independent_n} clears "
                 f"the sample floor, but no base rate exists for this "
                 f"heterogeneous candidate stream, so tbot.learning.evidence.admits "
                 f"cannot be called honestly. A base-rate control stream is "
                 f"needed before this signal can be gated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
