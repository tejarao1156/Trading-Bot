#!/usr/bin/env python
"""Would the exit ladder have beaten the bot? Ask the bot's own recorded book.

Read-only, offline and **free**. Every byte it reads was written by this bot:
the parquet option book under ``parquet_dir`` and the fill ledger at
``sqlite_path``, which is opened ``mode=ro``. It constructs no vendor client and
reaches no network, so there is nothing here to arm and
``TBOT_ALLOW_DATABENTO`` is never consulted.

    python scripts/replay_recorded_book_exits.py              # the whole study
    python scripts/replay_recorded_book_exits.py --brief      # the verdict only
    python scripts/replay_recorded_book_exits.py --census     # count the store
    python scripts/replay_recorded_book_exits.py --alignment  # check the clock
    python scripts/replay_recorded_book_exits.py --parquet DIR --sqlite FILE

``--census`` and ``--alignment`` exist because both used to be **prose**: a
frozen file-and-row count in the module docstring that the still-running
recorder made stale within the hour, and an alignment table with no code behind
it. A figure a reader cannot recompute is a figure that rots. Both exit 0 --
they report what is on the disk and conclude nothing.

**What it answers, and what it refuses to.** For every round trip the recorded
book covers it takes the contract the account actually bought, at the instant it
actually bought it, and walks the live exit rules forward over the recording --
selling at the bid, filling on the observation *after* the decision. Then it
sets that beside what the bot actually did, paired trip by trip.

It publishes no win rate. Eleven covered round trips is below the sample floor
of thirty, so the arithmetic is printed under the word INSUFFICIENT with its
Wilson bound and its standard error, and the leave-one-out range says whether
the total survives dropping a single observation.

**The exit code is the verdict.** ``0`` only when the study reaches its sample
floor and can say something; ``4`` when it is below the floor, which is the
normal case today. A cron job, a CI step and a shell ``&&`` all read an exit
code and none of them reads a banner.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.research.option_book_replay import (
    DIVERGENCES,
    alignment_check,
    book_dates_on_disk,
    load_ledger_round_trips,
    replay_recorded_exits,
    store_census,
)

INSUFFICIENT_EXIT = 4
"""Below the sample floor. Deliberately not 0.

An "insufficient" run is not a successful measurement, and the one thing that
stops it being read as one by a script is a non-zero code. This is the same
reasoning that puts ``return 3`` on the fixture path of
``scripts/replay_exit_edge.py``.
"""


def report_only(args: argparse.Namespace, *, parquet: Path, sqlite: Path,
                ) -> int | None:
    """The modes that describe the disk and conclude nothing, or ``None``.

    They live here rather than in :func:`main` for one reason:
    ``test_an_insufficient_run_can_never_exit_zero`` reads ``main``'s AST and
    allows it exactly one ``return 0``, so that an insufficient study can never
    be mistaken for a successful measurement by a cron job or a shell ``&&``.
    Adding early ``return 0`` branches to ``main`` would have blunted that
    guard. Neither mode here calls :func:`replay_recorded_exits`, and the test
    checks that too: a count of the store and a check of the clock are
    successful reports, not findings, and there is no verdict in either to
    mistake.
    """
    if args.census:
        print(store_census(parquet).describe())
        return 0
    if args.alignment:
        trips, _orphans = load_ledger_round_trips(sqlite)
        print(alignment_check(trips, parquet_dir=parquet).describe())
        return 0
    return None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--parquet", default=None,
                    help="parquet_dir holding option_book/ (default: config)")
    ap.add_argument("--sqlite", default=None,
                    help="the fill ledger, opened read-only (default: config)")
    ap.add_argument("--brief", action="store_true",
                    help="the verdict and the money, without the per-trip rows")
    ap.add_argument("--census", action="store_true",
                    help="count the recorded book and stop; reads footers only")
    ap.add_argument("--alignment", action="store_true",
                    help="score candidate clocks against the account's own "
                         "fills and stop")
    args = ap.parse_args(argv)

    cfg = load_config()
    parquet = Path(args.parquet or cfg["parquet_dir"])
    sqlite = Path(args.sqlite or cfg["sqlite_path"])

    reported = report_only(args, parquet=parquet, sqlite=sqlite)
    if reported is not None:
        return reported

    # Say what is on disk before saying what it means. A run that found no book
    # and a run that found one and learned nothing print very different first
    # lines, and both have to be distinguishable at a glance.
    dates = book_dates_on_disk(parquet)
    trips, orphans = load_ledger_round_trips(sqlite)
    print(f"option book: {parquet}/option_book -- "
          f"{len(dates)} date partition(s): "
          f"{', '.join(d.isoformat() for d in dates) or 'none'}")
    print(f"ledger:      {sqlite} (read-only) -- {len(trips)} round trip(s), "
          f"{len(orphans)} unpaired fill(s)")
    if not dates:
        print("\nNO FINDING: the recorded option book is empty, so no round "
              "trip can be replayed. Nothing is inferred from an absent file.")
        return INSUFFICIENT_EXIT
    if not trips:
        print("\nNO FINDING: the ledger holds no closed round trip to replay.")
        return INSUFFICIENT_EXIT

    study = replay_recorded_exits(parquet_dir=parquet, sqlite_path=sqlite)
    print()
    if args.brief:
        print(study.header())
        print()
        print(study.clock_check())
        print()
        print(study.freshness_handicap())
        print()
        print(study.fill_assumption())
        print()
        print(study.money())
        print()
        print(study.verdict())
        print()
        print(f"({len(DIVERGENCES)} stated divergences from the live path; run "
              f"without --brief to read them)")
    else:
        print(study.describe())

    if study.insufficient:
        print(f"\nVERDICT: INSUFFICIENT. {len(study.ladder_closed)} round trip"
              f"(s) the ladder closed against a floor of {study.min_sample}. "
              f"Refusing to conclude is the correct outcome at this sample "
              f"size; this run measured the pipeline, not an edge.")
        return INSUFFICIENT_EXIT
    print(f"\nVERDICT: {len(study.ladder_closed)} round trip(s) at or above "
          f"the sample floor. Read the margin, its Wilson bound and the "
          f"leave-one-out range above before acting on any of it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
