#!/usr/bin/env python
"""The historical event study: reads the cached TSLA tape and the dated event calendar,
writes ``~/.trading-bot/event_study.json`` and, on request, a Markdown rendering.

An **analysis tool, off the trading path.** It reads one-minute TSLA bars from the
disk cache (:mod:`tbot.research.opra_cache`) and the tracked calendar
(:mod:`tbot.research.event_calendar`). It opens no socket, reads no credential,
opens no ledger, calls no model, and places, previews and cancels nothing. It
writes exactly the files it is told to (``--out`` and ``--markdown``), each
atomically.

    python scripts/historical_event_study.py
    python scripts/historical_event_study.py --out FILE --markdown docs/EVENT-STUDY.md
    nice -n 15 python scripts/historical_event_study.py

``docs/audit/research/event-study-build.md`` is the design. **No result is a
recommendation**, and a cell below the sample floor is ``INSUFFICIENT`` with its n
and no number.

**Idempotent.** The inputs are fingerprinted: the cached slices' names, sizes and
bounds, the calendar's digest, this study's code, the no-new-position windows the bot
has today (``tbot.data.events``), the sample floor, and the source of the modules and
the versions of the libraries the study leans on (``es.dependency_digest``). If the
file already holds the same fingerprint the script prints ``UP TO DATE``, exits 0,
recomputes nothing and writes nothing. The inputs change only when the calendar or a
bot window is edited or a new tape slice is bought, so on most nights it does nothing,
by design.

**Who runs it.** A person, or the nightly runner after the close (a later group,
NIGHT-2, adds this tool's row there; nothing here names the runner). It **refuses to
recompute in session** (a trading day from 09:30 to 16:05 ET): loading 1.7 million
bars is CPU the live bot must not share. An up-to-date file is reported in session
too, because that reads only file sizes.

**The four things.** Writer: this script. Reader: group EV-2 (``/api/event_study``
and the Learning-tab panel); until it lands this file has a writer and no reader.
Across a restart: nothing is held in memory, the JSON is recomputable from the
tape and the calendar. Venue: none; no venue is touched.

**Exit codes.** 0 the study ran, or the file was UP TO DATE; 3 refused, in session;
4 INSUFFICIENT (it ran and wrote the file, but no pre-registered test reached the
sample floor); 5 inputs missing (no cached tape). ``UP TO DATE`` and
``INSUFFICIENT`` are results, not failures.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, session_for
from tbot.research import event_calendar as cal
from tbot.research import event_study as es
from tbot.research.opra_cache import underlying_slices

DEFAULT_OUT = Path.home() / ".trading-bot" / "event_study.json"

OK_EXIT = 0
IN_SESSION_EXIT = 3
INSUFFICIENT_EXIT = 4
INPUTS_MISSING_EXIT = 5

SESSION_GUARD_MIN = 5
"""A recompute waits this long after the close: 16:05 ET."""


def in_session(now: dt.datetime) -> bool:
    """Is ``now`` inside a trading day's 09:30 to 16:05 ET? A naive ``now`` is an error."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    session = session_for(market_date(now))
    if session is None:
        return False
    return session.open <= now < session.close + dt.timedelta(minutes=SESSION_GUARD_MIN)


def _read_existing(path: Path) -> dict[str, Any] | None:
    """The file on disk, or ``None`` if it is absent, unreadable or another schema."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("schema") != es.SCHEMA:
        return None
    return data


def _inputs(slice_info: list[dict[str, Any]], fp: str, calendar_hash: str,
            rows: tuple[cal.CalendarEvent, ...]) -> dict[str, Any]:
    hosts = sorted({h for e in rows for h in cal.source_hosts(e)})
    return {
        "fingerprint": fp,
        "tape_slices": slice_info,
        "calendar": {"module": "tbot.research.event_calendar",
                     "digest": calendar_hash, "rows": len(rows),
                     "source_hosts_and_robots_verdicts": {
                         h: cal.ROBOTS.get(h, "NO VERDICT RECORDED") for h in hosts},
                     "source_csv_sha256": dict(cal.SOURCE_FILES),
                     "q3_2026_earnings_date_verified_at_source": False},
        "study_code_sha256": es.study_code_digest(),
        "dependencies_sha256": es.dependency_digest(),
        "bot_windows_in_the_fingerprint": es.existing_windows(),
        "sample_floor_in_the_fingerprint": es.MIN_SAMPLE,
    }


def _summary(result: dict[str, Any]) -> str:
    lines = []
    for kind, b in result["kinds"].items():
        m, d = b["counts"]["minute_level"], b["counts"]["day_level"]
        lines.append(f"  {kind:<10} rows {m['calendar_rows']:>3}  minute-level {m['eligible']:>3}"
                     f"  day-level {d['eligible']:>3}")
    fam = result["preregistered"]["tests"]
    labels = {lbl: sum(1 for t in fam if t["label"] == lbl)
              for lbl in (es.FINDING, es.DESCRIPTION, es.INSUFFICIENT)}
    lines.append("  pre-registered family of " + str(len(fam)) + ": "
                 + ", ".join(f"{v} {k}" for k, v in labels.items())
                 + f". Holm at {es.ALPHA}; {es.NOT_A_RECOMMENDATION}.")
    return "\n".join(lines)


def _write_markdown(path: Path | None, result: dict[str, Any]) -> bool:
    """Write the rendering if it differs from the file. Returns whether it wrote."""
    if path is None:
        return False
    text = es.render_markdown(result)
    with contextlib.suppress(OSError):
        if path.read_text() == text:
            return False
    es.write_text_atomically(path, text)
    return True


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None,
         events: tuple[cal.CalendarEvent, ...] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=None, help=f"the JSON to write (default: {DEFAULT_OUT})")
    ap.add_argument("--markdown", default=None, help="also write a Markdown rendering here")
    ap.add_argument("--cache-dir", default=None,
                    help="the directory holding the ohlcv-1m slices (default: the bot's cache)")
    args = ap.parse_args(argv)

    clock = now or dt.datetime.now(dt.UTC)
    out_path = Path(args.out) if args.out else DEFAULT_OUT
    md_path = Path(args.markdown) if args.markdown else None

    try:
        slices = underlying_slices(args.cache_dir)
    except OSError as exc:
        print(f"INPUTS MISSING: the tape cache could not be read ({type(exc).__name__}: {exc}).")
        return INPUTS_MISSING_EXIT
    if not slices:
        print("INPUTS MISSING: no ohlcv-1m slice in the cache; nothing is inferred from an "
              "absent tape.")
        return INPUTS_MISSING_EXIT

    slice_info = es.describe_slices(slices)
    calendar_hash = cal.calendar_digest() if events is None else _digest_of(events)
    fp = es.fingerprint(slice_info, calendar_hash)
    existing = _read_existing(out_path)
    if existing is not None and existing.get("inputs", {}).get("fingerprint") == fp:
        wrote = _write_markdown(md_path, existing)
        print(f"UP TO DATE: {out_path} already holds fingerprint {fp[:16]}; nothing recomputed"
              + ("; the Markdown was re-rendered from it" if wrote else "") + ".")
        return OK_EXIT

    if in_session(clock):
        print(f"REFUSED: {clock.astimezone(ET):%a %d %b %H:%M} ET is inside the trading day "
              "(09:30 to 16:05). The study runs after the close, never in session; nothing "
              "was read or written.")
        return IN_SESSION_EXIT

    try:
        loaded = es.load_tape(args.cache_dir)
    except (es.InputsMissing, OSError) as exc:
        print(f"INPUTS MISSING: {exc}")
        return INPUTS_MISSING_EXIT
    rows = cal.EVENTS if events is None else events
    result = es.run_study(loaded.tape, rows, cal.ABSENT_EXPECTED, cal.OTHER_ANNOUNCEMENTS,
                          as_of=clock, inputs=_inputs(slice_info, fp, calendar_hash, rows))
    result["inputs"]["tape_rows"] = {
        "rows_read": loaded.rows_read, "undecodable_skipped": loaded.undecodable,
        "duplicate_minutes_dropped": loaded.duplicate_minutes,
        "conflicting_duplicates": loaded.conflicting_duplicates}
    es.write_text_atomically(out_path, json.dumps(result, indent=1, allow_nan=False) + "\n")
    _write_markdown(md_path, result)
    print(f"wrote {out_path} (fingerprint {fp[:16]})")
    print(_summary(result))
    reached = any(t["label"] != es.INSUFFICIENT for t in result["preregistered"]["tests"])
    if not reached:
        print("INSUFFICIENT: no pre-registered test reached the sample floor of "
              f"{es.MIN_SAMPLE}; the file records the counts and no result.")
        return INSUFFICIENT_EXIT
    return OK_EXIT


def _digest_of(events: tuple[cal.CalendarEvent, ...]) -> str:
    """The digest of an injected calendar (tests): the rows, in the shape the module hashes."""
    return hashlib.sha256(json.dumps(
        [[e.kind, e.label, e.when.isoformat(), e.time_known] for e in events]).encode()
    ).hexdigest()


if __name__ == "__main__":
    with contextlib.suppress(OSError, AttributeError):
        os.nice(10)             # the study is never urgent; the bot's cycles are
    raise SystemExit(main())
