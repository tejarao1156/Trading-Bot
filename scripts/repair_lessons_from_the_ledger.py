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

THE HAZARD, NOW ENFORCED. The running bot holds these lessons in memory and
rewrites the whole file on its next ``save()``. Applying this while the loop is
live is a race with two losers: the bot's next save silently reverts the
repair, or this save -- built from a snapshot loaded moments earlier --
reverts a lesson the bot resolved in between. Either way this script used to
print ``APPLIED``. The hazard was stated here in prose and not enforced: the
script never looked at ``tbot.lock``, which the live service holds.

``--apply`` now takes the bot's own single-instance lock
(``tbot.ops.instance_lock``) on the directory holding the lessons -- and on the
configured data directory, when the lessons are the configured ones -- BEFORE
it loads, and holds it through the save. A bot that holds either directory
refuses the write, loudly and with a non-zero exit. A bot that starts while
the repair runs is kept out until the repair lets go (the service waits, then
retries on its own) and then loads the repaired file. A dry run takes
no lock and is never refused: it writes nothing, and it is the operator's only
way to look at a live bot's lessons. Taking the lock writes the holder record
into ``tbot.lock``; that and ``lessons.json`` (with its ``.bak``) are the only
files ``--apply`` can write.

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
from tbot.ops.instance_lock import (
    AlreadyRunning,
    InstanceLock,
    LockUnavailable,
    LockUnsupported,
)


def _lock_dirs(lessons: Path, cfg: dict) -> list[Path]:
    """Every data directory a bot writing ``lessons`` would have locked.

    The bot locks ``cfg["data_dir"]`` and keeps its lessons beside its ledger
    (``sqlite_path.with_name("lessons.json")``). In the default layout those
    are one directory; a configured ``sqlite_path`` elsewhere splits them, and
    then only the data directory's lock names the running bot. So: the lessons'
    own directory always, and the configured data directory as well when these
    are the configured lessons. A directory that does not exist has no bot.
    """
    dirs = [lessons.resolve().parent]
    configured = Path(cfg["sqlite_path"]).with_name("lessons.json")
    data_dir = Path(cfg["data_dir"])
    if lessons.resolve() == configured.resolve() and data_dir.is_dir():
        dirs.append(data_dir.resolve())
    return list(dict.fromkeys(dirs))


def _take_locks(dirs: list[Path]) -> list[InstanceLock] | None:
    """Every lock, or none of them and the reason printed. Never raises."""
    held: list[InstanceLock] = []
    for d in dirs:
        try:
            held.append(InstanceLock(d).acquire())
        except (AlreadyRunning, LockUnavailable, LockUnsupported) as exc:
            for lock in held:
                lock.release()
            print("REFUSED: --apply needs the bot stopped, and it could not be "
                  "shown to be.\n"
                  "    A running bot rewrites lessons.json from memory on its "
                  "next save, so the repair would be reverted -- or would "
                  "revert a lesson the bot just resolved.\n"
                  f"    {exc}\n"
                  "    Stop the bot first (a dry run is always allowed). "
                  "Nothing was written.")
            return None
    return held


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

    # Taken BEFORE load and held through save, so the snapshot this writes
    # back is the file as it stood with no bot able to change it in between.
    locks: list[InstanceLock] = []
    if args.apply:
        taken = _take_locks(_lock_dirs(lessons, cfg))
        if taken is None:
            return 1
        locks = taken
    try:
        return _repair(args, lessons)
    finally:
        for lock in locks:
            lock.release()


def _repair(args: argparse.Namespace, lessons: Path) -> int:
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
    # The ledger joined these perfectly well: one half was filled at one venue
    # and the other at another (six live lots, bought at Webull and "sold" by
    # an in-process simulator on 2026-09-22), so the ledger's price is not a
    # price anyone paid and the repair refuses it. They used to be counted in
    # "lessons read" and then never mentioned again.
    if report["cross_venue"]:
        print(f"{len(report['cross_venue'])} lesson(s) opened and closed at "
              f"different venues and were LEFT ALONE -- the ledger's price for "
              f"them is not one a venue paid:")
        for row in report["cross_venue"]:
            print(f"  {row['decision_id']}  {row['venue']}  {row['why']}")

    if not args.apply:
        print(f"\nDRY RUN: {len(report['changed'])} lesson(s) would change. "
              f"Re-run with --apply to write, with the bot stopped -- a "
              f"running loop rewrites this file from memory on its next save, "
              f"so --apply refuses while one holds the directory.")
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
