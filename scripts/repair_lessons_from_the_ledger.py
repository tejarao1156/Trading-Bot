#!/usr/bin/env python
"""Re-price already-resolved lessons against the fill ledger. Dry run by default.

Offline maintenance, never part of the trading loop. It places no order,
changes no risk limit, and opens the ledger **read-only**. The only file it can
ever write is ``lessons.json``, and only when ``--apply`` is given.

WHY IT EXISTS. ``Outcome.realised_pnl`` is read off ``Position.realised``,
which is one pool for the whole *contract*. `_pool_shares` divides that pool by
the number of lots sharing it, but the denominator is fixed when the lot is
RECORDED and every entry record already on disk predates the field
(**MEASURED** on the live file: ``Counter({'None': 16})``), so the share is 1.0
and three lots of ``TSLA260928C00390000`` each carry the position's whole
$240.75. Resolved reflections are terminal and are never re-graded.

WHY IT JOINS THE LEDGER RATHER THAN DIVIDING BY A LOT COUNT. See
``LearningLoop.repair_from_ledger``: grouping the persisted entries by
``(occ, realised_at_entry)`` cannot tell three simultaneous lots from two
sequential re-entries that happen to share a baseline, and the live file
contains both. FIFO pairing has no such ambiguity and is exact per lot.

THE HAZARD, STATED. The running bot holds these lessons in memory and rewrites
the whole file on its next ``save()``. Applying this while the loop is live
will be silently clobbered. Stop the bot first, or accept that the repair lasts
until the next resolved lesson.

A SECOND HAZARD, NOW CLOSED. This pass used to stamp ``pool_lots = 1`` on every
decision it could join, including lots whose lesson was still inside its
sixty-minute horizon -- a position routinely closes minutes after it opens, so
a round trip can be closed in the ledger while its reflection is still pending.
Each such lot would then have taken the contract's WHOLE realised pool at
settle: MEASURED on the live 2026-09-18 three-lot shape, $759.00 against a
$253.00 pool, with the pass reporting ``changed: 0`` and looking like a no-op.
"Stop the bot first" was no help, because ``save`` persists the pending
reflections and ``load`` restores them, so the clobbered denominator survived
the restart. Pending lots are now left exactly as they are and COUNTED; the
count is printed below.

Usage::

    python scripts/repair_lessons_from_the_ledger.py            # dry run
    python scripts/repair_lessons_from_the_ledger.py --apply
    python scripts/repair_lessons_from_the_ledger.py --lessons /tmp/lessons.json
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.learning.backfill import read_only_connect
from tbot.learning.loop import LearningLoop


def main() -> int:
    cfg = load_config()
    db = Path(cfg["sqlite_path"])
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", default=str(db), help="the fill ledger, read-only")
    ap.add_argument("--lessons", default=str(db.with_name("lessons.json")))
    ap.add_argument("--apply", action="store_true",
                    help="write the repair; without it nothing is written")
    args = ap.parse_args()

    lessons = Path(args.lessons)
    if not lessons.exists():
        print(f"no lessons at {lessons}")
        return 1

    loop = LearningLoop(path=lessons)
    restored = loop.load()
    print(f"{restored} resolved lesson(s) read from {lessons}")

    conn = read_only_connect(args.db)
    report = loop.repair_from_ledger(conn, apply=args.apply)
    if not report["available"]:
        print("the ledger could not be read; nothing was changed")
        return 1

    print(f"{report['already_correct']} lesson(s) already agree with the ledger")
    if report["pending_untouched"]:
        print(f"{len(report['pending_untouched'])} lot(s) are closed in the "
              f"ledger but their lesson has NOT settled yet; their pool count "
              f"is left alone so they cannot book the contract's whole pool:")
        for did in report["pending_untouched"]:
            print(f"  {did}")
    for row in report["changed"]:
        print(f"  {row['occ_symbol']}  {row['was']:>10.2f} -> {row['now']:>10.2f}"
              f"  ({row['delta']:+.2f})  {row['decision_id']}")
    if report["unjoinable"]:
        print(f"{len(report['unjoinable'])} lesson(s) have no round trip in this "
              f"ledger and were LEFT ALONE:")
        for did in report["unjoinable"]:
            print(f"  {did}")

    if not args.apply:
        print(f"\nDRY RUN: {len(report['changed'])} lesson(s) would change. "
              f"Re-run with --apply to write, and stop the bot first -- a "
              f"running loop rewrites this file from memory on its next save.")
        return 0

    # `save` keeps the previous good file beside it as `.bak`, which is the
    # rotation convention this directory already uses.
    if not loop.save():
        print("the repair could not be written; the file is unchanged")
        return 1
    print(f"\nAPPLIED: {len(report['changed'])} lesson(s) rewritten; the "
          f"previous file is at {lessons.name}.bak")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
