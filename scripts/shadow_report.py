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
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.learning.evidence import MIN_INDEPENDENT
from tbot.learning.shadow import stats_for
from tbot.storage.shadow import load_shadow_predictions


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

    print("=" * 78)
    print("FORWARD SHADOW LOOP -- read-side report  (provenance: recorded, "
         "out-of-sample by construction)")
    print("=" * 78)
    if not rows:
        print("no predictions recorded yet")
        return 0

    signals = sorted({r.signal or "" for r in rows})
    for sig in signals:
        subset = [r for r in rows if (r.signal or "") == sig]
        allowed = [r for r in subset if r.risk_allowed]
        refused = [r for r in subset if not r.risk_allowed]
        stats = stats_for(subset)
        print()
        print(f"signal: {sig or '(unlabelled)'}")
        print(f"  candidates recorded: {len(subset)} "
             f"(risk allowed {len(allowed)}, refused {len(refused)})")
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
            ilo, ihi = stats.ci95_independent
            print(f"  95% CI over the {stats.independent_n} INDEPENDENT hold "
                 f"window(s) ({stats.independent_wins} won): "
                 f"[{ilo:.1%}, {ihi:.1%}] -- this is the one that says how "
                 f"much is known. The line above is computed over rows whose "
                 f"holds overlap and is narrower than the evidence supports.")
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
