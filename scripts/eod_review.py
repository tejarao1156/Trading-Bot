#!/usr/bin/env python
"""Operator entry for the end-of-day review (plan item 18): ONE command, after the close.

    ./.venv/bin/python scripts/eod_review.py                     # the last closed session
    ./.venv/bin/python scripts/eod_review.py --date 2026-11-18   # a named session

It reads the ledger ``mode=ro`` (``query_only``), the day's recorded bars and the option book, the bot's own
log (``--log``, once, only the day's lines) and writes ONE report file: ``docs/research/eod/<date>.md`` (or ``<out-dir>/<date>.md``), by a temporary file and
a rename. It prints one summary line of the daily invariants (``invariants: INV-01 held, INV-03 held, INV-04 held``) and, LAST, the path
of the report. It sets no value, writes no row and never touches the data directory. For a session from 19 Nov 2026 on it also writes the take-profit
shadow's side file ``<out-dir>/take-profit-shadow/<date>.json`` (option A, 26 Nov 2026: ``tbot.research.take_profit_shadow``; one file per session, read
again on later evenings for the running decision table); a session before the same-day regime writes the report only.
The logic and the tests live in ``tbot.research.eod_review``; this file is the command.

**Exit codes.** 0 the report was written; 2 a usage or data error (the report was not written);
3 refused. It refuses 09:20 ET to five minutes after that day's own close (16:05 on a normal day, 13:05 on a
13:00 close, from the exchange calendar) on a trading day: market hours belong to the live bot, and there is no flag that lifts it. Rows from 15:00 to 16:00 resolve after 16:30, so the report says how
many rows were still open when it ran.

It is NOT installed, scheduled or called by the bot. It runs at ``nice 19``.
"""

from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.research import daily_invariants, desk_fates, host_clock_lines
from tbot.research import eod_review as er

NICE = 19
EXIT_OK = 0
EXIT_ERROR = 2
EXIT_REFUSED = 3
REPO = Path(__file__).resolve().parents[1]


def _trades_by_kind(conn: object, day: dt.date, now: dt.datetime, settings: dict) -> list[str]:
    """The dashboard's Trades view for ``day``, from the one builder the page also calls. If the view is
    not in this build, or cannot be built, the section says so; it never invents a count."""
    try:
        from tbot.web.trades_view import build_day
    except ImportError:
        return er.render_trades_by_kind(None)
    try:
        from tbot.storage.roundtrips import read_round_trips

        read = read_round_trips(conn)                       # None when the ledger could not be read
        trips = read[0] if read is not None else None
        return er.render_trades_by_kind(build_day(conn, trips, day, now=now, config=settings))
    except Exception as exc:                                # one section must not take the report down
        return er.render_trades_by_kind(None, f"trades by kind: the view failed ({type(exc).__name__})")


def _round_trips(conn: object) -> list | None:
    """The ledger's round trips (the lot's price paid and its exit), read once for the excursion table. ``None``
    when the ledger could not be read or the reader is not in this build: the section then says "not read"."""
    try:
        from tbot.storage.roundtrips import read_round_trips

        read = read_round_trips(conn)
    except Exception:                                       # one section must not take the report down
        return None
    return read[0] if read is not None else None


def _previous_changes(out_dir: Path, day: dt.date) -> list[er.Change]:
    """The ``changes`` block of the newest earlier report in ``out_dir`` and of the report of ``day`` itself when
    it is already there (a second run the same evening overwrites it, and must keep what it recorded)."""
    earlier = sorted(p for p in out_dir.glob("????-??-??.md") if p.stem < day.isoformat())
    paths = ([earlier[-1]] if earlier else []) + [out_dir / f"{day.isoformat()}.md"]
    changes: list[er.Change] = []
    for path in paths:
        try:
            changes.extend(er.parse_changes(path.read_text(encoding="utf-8")))
        except OSError:
            continue
    return changes


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def _unbuilt_invariants(exc: BaseException) -> tuple[tuple[str, ...], str]:
    """The lines and the summary of section 1b when it could not be built: three "not checked" lines, never a missing section, and a fault
    in the code that words them is caught too (the report is written and the command exits 0 either way)."""
    try:
        results = daily_invariants.unbuilt_results(exc)
        return tuple(daily_invariants.render_lines(results)), daily_invariants.summary_line(results)
    except Exception:
        why = f"the section could not be built ({type(exc).__name__})"
        return (tuple(f"{code} not checked: {why}." for code in ("INV-01", "INV-03", "INV-04")),
                "invariants: INV-01 not checked, INV-03 not checked, INV-04 not checked")


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="End-of-day review: read-only, one file written.")
    parser.add_argument("--date", help="Eastern session date, YYYY-MM-DD (default: the last closed session)")
    parser.add_argument("--data-dir", default=str(Path.home() / ".trading-bot"),
                        help="the bot's data directory; opened read-only")
    parser.add_argument("--out-dir", default=str(REPO / "docs" / "research" / "eod"),
                        help="where the one report file is written")
    parser.add_argument("--log", default=str(REPO / "logs" / "tbot.err.log"),
                        help="the bot's own log, read once and only for the day's lines (the what-if "
                             "recorder's reasons, the mirror's failure windows); a missing file is said in the report")
    parser.add_argument("--record-change", nargs=4, action="append", default=[],
                        metavar=("STRATEGY", "KEY", "WHEN_ISO", "RETIRE_RULE"),
                        help="record a shadow setting the operator changed, so the next review judges it")
    parser.add_argument("--retire", nargs=2, action="append", default=[], metavar=("STRATEGY", "KEY"),
                        help="stop carrying a recorded change forward")
    args = parser.parse_args(argv)

    clock = now or dt.datetime.now(ET)
    why = er.refusal(clock)
    if why is not None:
        print(f"REFUSED: {why}. Nothing was read or written. Run it after the close (five minutes after that day's own close, from the exchange calendar).")
        return EXIT_REFUSED
    try:
        day = dt.date.fromisoformat(args.date) if args.date else er.last_closed_session(clock)
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    session = session_for(day)
    if session is None or not is_trading_day(day):
        print(f"ERROR: {day} is not a trading day in the exchange calendar")
        return EXIT_ERROR
    if clock < session.close:
        print(f"ERROR: the {day} session has not closed yet")
        return EXIT_ERROR

    with contextlib.suppress(OSError, AttributeError):
        os.setpriority(os.PRIO_PROCESS, 0, NICE)

    data_dir = Path(args.data_dir).expanduser()
    out_dir = Path(args.out_dir).expanduser()
    ledger = data_dir / "tbot.sqlite3"
    if not ledger.is_file():
        print(f"ERROR: no ledger at {ledger}")
        return EXIT_ERROR

    changes = _previous_changes(out_dir, day)
    try:
        for strategy, key, when, rule in args.record_change:
            moment = dt.datetime.fromisoformat(when)
            changes.append(er.Change(strategy, key, moment, rule))
    except ValueError as exc:
        print(f"ERROR: --record-change refused: {exc}")
        return EXIT_ERROR
    retired = {(s, k) for s, k in args.retire}
    seen: set[tuple[str, str, dt.datetime]] = set()
    kept: list[er.Change] = []
    for change in changes:
        ident = (change.strategy, change.key, change.changed_at)
        if ident in seen or (change.strategy, change.key) in retired:
            continue
        seen.add(ident)
        kept.append(change)

    notes: list[str] = []
    settings, settings_note = er.load_effective_settings(data_dir)
    book_root = data_dir / "parquet"
    index = er.book_snapshot_index(book_root, day)
    if not index:
        notes.append(f"no option-book snapshot was found for {day} under {book_root}")
    bar_set = None
    try:
        bar_set = er.load_final_bars(data_dir / "bars" / f"webull-{day.isoformat()}.jsonl", session=session)
        if not bar_set.bars:
            notes.append("no final 1-minute bar was read for the session, so there are no triggers or legs")
    except er.MixedBarSources as exc:
        notes.append(f"bars refused: {exc}")

    log_path = Path(args.log).expanduser()
    log_facts = er.scan_log(log_path if log_path.is_file() else None, day)
    if not log_facts.read:
        notes.append(f"the bot's log was not read ({log_facts.note if log_path.is_file() else f'no file at {log_path}'})")
    conn = er.open_readonly(ledger)
    try:
        review = er.build_review(
            conn, day, now=clock, snapshot_times=[t for t, _ in index], bar_set=bar_set,
            resolver=lambda legs: er.opportunity_results(
                legs, index, lambda keys: er.load_snapshots(book_root, day, keys)),
            settings=settings, settings_note=settings_note, previous_changes=kept,
            trades_by_kind=_trades_by_kind(conn, day, clock, settings), notes=notes, log_facts=log_facts,
            round_trips=_round_trips(conn))
        # F10: what became of each desk reading, after the silence section. A module of its own, so `eod_review.py` is not edited
        # (DR-LEARN's stated rollback order must still restore that file exactly); it reads this connection and never raises.
        try:
            fate_lines = desk_fates.day_lines(conn, day)
        except Exception as exc:                            # one section must not take the report down
            fate_lines = desk_fates.unbuilt_line(exc)
        review = dataclasses.replace(review, desk_silence=(*review.desk_silence, "", *fate_lines))
        # B (26 Nov 2026): the reachable range of each long_term buy, after the entry context. A module of its own (as the fates are), so
        # `src/tbot/research/eod_review.py` is not edited; it reads this connection and never raises into the report.
        try:
            from tbot.research import reach_lines
            reach = reach_lines.day_lines(conn, day)
        except Exception as exc:                            # one section must not take the report down
            reach = [f"Reachable range of the day's long_term buys: not built ({type(exc).__name__})."]
        review = dataclasses.replace(review, entry_context=(*review.entry_context, *reach))
        # INV-01, INV-03 and INV-04 (25 Nov 2026, plan row 41): the daily checks of three invariants, section 1b of the report. A module
        # of its own; it reads this connection, judges each invariant alone and never raises. A broken invariant is a finding: the exit
        # code stays 0.
        try:
            invariant_results = daily_invariants.day_results(conn, day, settings)
            invariant_lines = tuple(daily_invariants.render_lines(invariant_results))
            invariant_summary = daily_invariants.summary_line(invariant_results)
        except Exception as exc:                            # one section must not take the report down
            invariant_lines, invariant_summary = _unbuilt_invariants(exc)
        review = dataclasses.replace(review, invariants=invariant_lines)
        # HOST-CLOCK-ALARM: the host clock's offset from the venue's stamps, from the day's fills, in the data-quality part. A module of its
        # own (as the fates are), so `eod_review.py` is not edited; it reads this connection, says "NOT MEASURED" on a day with no usable
        # fill (never ok), and never raises into the report.
        try:
            clock_lines = host_clock_lines.day_lines(conn, day)
        except Exception as exc:                            # one section must not take the report down
            clock_lines = host_clock_lines.unbuilt_line(exc)
        review = dataclasses.replace(review, mirror=(*review.mirror, *clock_lines))
        # TAKE-PROFIT SHADOW (option A, 26 Nov 2026): the offline shadow of seven take-profit rules, ONE block, the last of the `try:`. The import is LOCAL (the shared
        # import line is not edited, so another block that adds its own import never touches this line). The block reads this connection, the day's bars and the option
        # book, returns the report lines and the side file's record, writes the side file (`<out-dir>/take-profit-shadow/<date>.json`, for a session from 19 Nov 2026 on)
        # BEFORE the report, and never raises into the report: a fault is one line and no side file. The lines ride on the Kill-3 carrier (only the renderer reads it, last in
        # section 2). Said plainly: if the report write below then fails (exit 2), the side file stays; the next run of the same date overwrites both.
        try:
            from tbot.research import take_profit_shadow

            tp_lines, tp_side = take_profit_shadow.day_section(
                conn, day, round_trips=_round_trips(conn), bar_set=bar_set, bars_path=data_dir / "bars" / f"webull-{day.isoformat()}.jsonl",
                quality=review.quality, settings=settings, book_root=book_root, out_dir=out_dir, now=clock)
        except Exception as exc:                            # one section must not take the report down
            tp_lines, tp_side = (f"the take-profit shadow could not be built ({type(exc).__name__}).",), None
        if tp_side is not None:
            try:
                _write_atomic(out_dir / "take-profit-shadow" / f"{day.isoformat()}.json", json.dumps(tp_side, indent=1, sort_keys=True, allow_nan=False) + "\n")
            except (OSError, ValueError) as exc:
                tp_lines = (*tp_lines, f"  - The take-profit shadow's side file could not be written ({type(exc).__name__}): later evenings will not count this session.")
        review = dataclasses.replace(review, kill3=(*review.kill3, *tp_lines))
    finally:
        conn.close()

    target = out_dir / f"{day.isoformat()}.md"
    try:
        _write_atomic(target, er.render_markdown(review))
    except OSError as exc:
        print(f"ERROR: the report could not be written: {exc}")
        return EXIT_ERROR
    print(invariant_summary)
    print(target)
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
