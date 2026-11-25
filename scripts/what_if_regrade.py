#!/usr/bin/env python
"""The what-if re-grade: each graded what-if row replayed through its own strategy's exit on the recorded book (``wl1``).

    ./.venv/bin/python scripts/what_if_regrade.py                                  # print the report; write nothing
    ./.venv/bin/python scripts/what_if_regrade.py --data-dir DIR --from 2026-11-19 --to 2026-11-24
    ./.venv/bin/python scripts/what_if_regrade.py --out /some/scratch/grades.sqlite3   # also write the second grade there
    ./.venv/bin/python scripts/what_if_regrade.py --apply                          # ... or to <data dir>/what_if_grades.sqlite3

**Read only on the ledger and on the recorded option book.** The ledger is opened ``mode=ro`` (``query_only``) through the
end-of-day review's own door; the book is read by the same loader the bot uses. The one-hour grade of ``resolve_due``
(``wl0``) is never touched: this writes a SECOND grade to a side file (``what_if_grades.sqlite3``, a file this script
creates, keyed ``(source_table, prediction_id, grader_version)``) and only when asked. A path that is not a grade file
(the ledger, a typo) is refused. Nothing reads the side file yet and the bot does not load this script or its modules.

It is an after-close tool: from 09:20 ET to five minutes after the close of a trading day it refuses (market hours belong
to the live bot and its CPU), as the end-of-day review does. The data folder is ``--data-dir`` or the configured one
(``load_config()["data_dir"]``, never a fallback to the home folder).

**Exit codes.** 0 the report was printed (and the file written when asked); 2 a usage or data error (no ledger, a book root
with no ``option_book`` folder, a refused ``--out``); 3 refused: market hours.

The logic and the tests live in ``tbot.research.what_if_ladder`` and ``tbot.research.what_if_grade_store``; this file is the
command. Brief: ``docs/audit/research/what-if-grading-real-exit-2026-11-24.md`` (local only), step 1.
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import os
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.config import load_config
from tbot.market_calendar import ET
from tbot.research import eod_review as er
from tbot.research import what_if_grade_store as store
from tbot.research import what_if_ladder as wl
from tbot.storage import shadow as shadow_db

EXIT_OK = 0
EXIT_ERROR = 2
EXIT_REFUSED = 3
NICE = 19


def _load_rows(conn: sqlite3.Connection, start: dt.date, end: dt.date, *, include_refused_long_term: bool
               ) -> tuple[list[shadow_db.PredictionRow], list[str]]:
    """The rows to grade: every ``shadow_prediction`` row, and the ``long_term_prediction`` rows the risk rules allowed
    (a refused candidate is not a trade; ``--include-refused-long-term`` grades them too). A table the ledger lacks is said."""
    rows: list[shadow_db.PredictionRow] = []
    notes: list[str] = []
    for table in shadow_db.PREDICTION_TABLES:
        try:
            found = shadow_db.load_shadow_predictions(conn, start=start, end=end, table=table)
        except sqlite3.Error as exc:
            notes.append(f"{table} could not be read ({type(exc).__name__}): none of its rows is graded")
            continue
        if table == shadow_db.LONG_TERM_PREDICTION_TABLE and not include_refused_long_term:
            found = [r for r in found if r.risk_allowed]
        rows += found
    return rows, notes


def _drift_lines(settings: dict, clock: dt.datetime) -> list[str]:
    lines = []
    for ladder in (wl.LONG_TERM_LADDER, wl.SHARED_LADDER):
        drift = wl.dials_drift(ladder, settings, clock)
        lines += ([f"Dials table ({ladder}): in step with the settings the data folder's cache lays over the defaults."]
                  if not drift else [f"Dials table ({ladder}) is STALE against the live settings: " + "; ".join(drift),
                                     "  Grades of rows from today on use the table, not the live setting: edit the table "
                                     "(its last row) and its test before trusting them."])
    return lines


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", default=None, metavar="DIR",
                        help="the data folder (ledger tbot.sqlite3 and the parquet book), read only; default: the configured one")
    parser.add_argument("--from", dest="start", default=None, metavar="DATE",
                        help=f"first Eastern session date (default {wl.SAME_DAY_REGIME_START:%Y-%m-%d}, the same-day regime)")
    parser.add_argument("--to", dest="end", default=None, metavar="DATE",
                        help="last Eastern session date (default: the last closed session)")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--out", default=None, metavar="FILE", help="write the second grade to this file (created; refused "
                       "if it exists and is not a what-if grade file)")
    where.add_argument("--apply", action="store_true",
                       help=f"write the second grade to <data dir>/{store.FILE_NAME}")
    parser.add_argument("--include-refused-long-term", action="store_true",
                        help="also grade the long_term rows the risk rules refused (about 1,000 a week of what-ifs)")
    parser.add_argument("--report", default=None, metavar="FILE", help="also write the report text to this file")
    args = parser.parse_args(argv)

    clock = now or dt.datetime.now(ET)
    why = er.refusal(clock)
    if why is not None:
        print(f"REFUSED: {why}. Nothing was read or written. Run it after the close.")
        return EXIT_REFUSED
    try:
        start = dt.date.fromisoformat(args.start) if args.start else wl.SAME_DAY_REGIME_START.astimezone(ET).date()
        end = dt.date.fromisoformat(args.end) if args.end else er.last_closed_session(clock)
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    if start > end:
        print(f"ERROR: --from {start} is after --to {end}")
        return EXIT_ERROR

    data_dir = Path(args.data_dir).expanduser() if args.data_dir else Path(load_config()["data_dir"])
    ledger = data_dir / "tbot.sqlite3"
    if not ledger.is_file():
        print(f"ERROR: no ledger at {ledger}")
        return EXIT_ERROR
    target = None
    if args.out or args.apply:
        target = Path(args.out).expanduser() if args.out else data_dir / store.FILE_NAME
        if target.resolve() == ledger.resolve():
            print(f"ERROR: {target} is the ledger: not a what-if grade file; nothing was written")
            return EXIT_ERROR

    conn = er.open_readonly(ledger)
    try:
        rows, notes = _load_rows(conn, start, end, include_refused_long_term=args.include_refused_long_term)
        try:
            observations = wl.load_observations(data_dir / "parquet", rows)
        except ValueError as exc:
            print(f"ERROR: {exc}")
            return EXIT_ERROR
        graded = [(r, wl.grade_row(r, observations.get((r.occ_symbol, r.market_date), ()))) for r in rows]
        by_id = {(r.table, r.id): g for r, g in graded}
        try:
            lots = wl.real_lots(conn, since=start)
        except sqlite3.Error as exc:
            lots = []
            notes.append(f"the real lots could not be read ({type(exc).__name__}): no fidelity figure")
        long_term_rows = [r for r in rows if r.table == shadow_db.LONG_TERM_PREDICTION_TABLE]
        triples = [(lot, row, by_id[(row.table, row.id)]) for lot, row in wl.match_lots(lots, long_term_rows)]
    finally:
        conn.close()
    settings, settings_note = er.load_effective_settings(data_dir)

    report = [
        f"What-if re-grade ({wl.GRADER_VERSION}): {len(rows)} row(s), Eastern session dates {start} to {end}",
        f"data folder {data_dir}; run {clock:%a %d %b %Y %H:%M} ET; the ledger and the book were opened read only",
        settings_note, *_drift_lines(settings, clock), *notes, "",
        *wl.stream_lines(wl.summarise_streams(graded)), "",
        *wl.fidelity_lines(wl.fidelity(triples)), "",
        f"Not claimed: any edge. {wl.GRADER_VERSION} is a model on recorded rows (hindsight, in sample), not the venue's "
        f"own fill; the shared-ladder streams are PARTIAL and unchecked against any real shadow lot; the one-hour grade "
        f"({wl.CONTROL_VERSION}) is unchanged and stays the control; nothing reads this grade yet and no decision "
        "changes.",
    ]
    if target is None:
        report.append(f"dry run: nothing was written (give --out FILE, or --apply for {data_dir / store.FILE_NAME})")
    else:
        try:
            out = store.open_store(target)
            try:
                written = store.write_grades(out, [g for _r, g in graded], graded_at=clock)
            finally:
                out.close()
        except ValueError as exc:
            print("\n".join(report))
            print(f"ERROR: {exc}")
            return EXIT_ERROR
        held = {(r["source_table"], r["prediction_id"]) for r in store.read_grades(target, grader_version=wl.GRADER_VERSION)}
        missing = {(g.source_table, g.prediction_id) for _r, g in graded} - held
        if missing:                                             # the file is read back, as a settings write is
            print("\n".join(report))
            print(f"ERROR: {len(missing)} row(s) written to {target} were not read back; treat the file as unwritten")
            return EXIT_ERROR
        report.append(f"wrote {written} row(s) of grader version {wl.GRADER_VERSION} to {target} (read back: all present)")
    text = "\n".join(report)
    print(text)
    if args.report:
        Path(args.report).expanduser().write_text(text + "\n", encoding="utf-8")
    return EXIT_OK


if __name__ == "__main__":
    with contextlib.suppress(OSError, AttributeError):
        os.setpriority(os.PRIO_PROCESS, 0, NICE)
    raise SystemExit(main())
