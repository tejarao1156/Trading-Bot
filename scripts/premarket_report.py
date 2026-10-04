#!/usr/bin/env python
"""The watch-only pre-market call: what the recorder has written and what it can say.

READ-ONLY. It opens the ledger ``mode=ro`` (SQLite refuses a write on the connection),
makes no network request, calls no model, reads no environment variable and places,
cancels, amends and previews nothing. It imports no broker, risk, engine or trading-adapter
module. It needs no session guard: it is a handful of indexed reads.

What "writes no file" means exactly: it creates, changes and deletes nothing beside the
ledger. A ledger whose bot has stopped has no ``-wal`` or ``-shm`` file, and an ordinary
read-only open would make SQLite create both; the script opens such a ledger
``immutable=1`` instead (see :func:`open_ledger_readonly`). When either sidecar exists the
bot may be running, and the ordinary read-only connection is used so its WAL is read.

    python scripts/premarket_report.py
    python scripts/premarket_report.py --sqlite FILE --rows 20
    python scripts/premarket_report.py --json

This is the script the recorder's own WARNING line names ("premarket: look N reached
(n=...), status ...; run scripts/premarket_report.py"). Until the panel (PM-B) exists it
is, with the boot line and the per-cycle ``premarket:`` log line, the only reader the
recorder's rows have.

**What it refuses to do.**

* Below 30 graded calls (``MIN_INDEPENDENT``) it prints COUNTS and no performance rate.
  A rate on fewer is not a finding.
* The process figures (how often the rule calls, why it declines, how much lead the
  calls had, the outage streak) describe the RECORDER, not the market. They are always
  shown, each with its denominator and the label "process measurement, not a finding".
* It never prints a bare projected date. A date comes from the measured call rate, and a
  rate from fewer than 10 sessions is not a basis for one: the caution sits beside it.
* An unreadable ledger (no file, an empty file, a database without the table) is exit 3
  and the words "could not be read", never "0 mornings".
* The right calls needed at the next look are COMPUTED here with the repository's own
  Wilson bound and multiple-comparison correction, never typed.

**Exit codes.** 0 the report was printed; 2 usage; 3 the ledger could not be read.

**The four things.** Writer: ``Application._record_premarket`` (the cycle), not this
script. Reader: this script, by hand. Across a restart: nothing is held in memory; every
figure is recomputed from the rows. Venue: none; the study reads market data only.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute import premarket as pm
from tbot.compute.timeto import market_date
from tbot.learning.evidence import _wilson_lower, _z_for
from tbot.learning.premarket import (
    HYPOTHESES_TESTED,
    PROCESS_LABEL,
    SYMBOL,
    WATCH_ONLY_SENTENCE,
    PremarketReport,
    build_report,
)
from tbot.market_calendar import ET
from tbot.storage import premarket_call as store

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_UNREADABLE = 3

DEFAULT_ROWS = 10
ILLUSTRATIVE_BASES = (0.40, 0.50)
"""The bases the 'right calls needed' table is shown against before a look exists. The
real bar is the larger of the sample's own base rate and break-even, which cannot be
known until the sample does."""

MIN_SESSIONS_FOR_A_DATE = 10
CAUTION = ("a rate from fewer than 10 sessions is not a basis for a date")


def default_sqlite() -> Path:
    """The live ledger's default home. Only a default: ``--sqlite`` overrides it."""
    return Path.home() / ".trading-bot" / "tbot.sqlite3"


def open_ledger_readonly(path: Path) -> sqlite3.Connection:
    """A connection SQLite itself refuses to write on, that creates no file.

    The ledger is in WAL mode. A bot that is running keeps ``<ledger>-wal`` and
    ``<ledger>-shm`` beside it, and a plain ``mode=ro`` connection reads through them, so
    the rows it has not yet checkpointed are seen. A bot that stopped cleanly removes both,
    and asked to read such a ledger ``mode=ro`` makes SQLite CREATE both. So:

    * neither sidecar exists: ``mode=ro&immutable=1``. No sidecar is created and no lock is
      taken. It is correct because nothing is running that could have rows in a WAL; the
      main file is the whole ledger. (A bot that starts in the instant between this check and
      the open can be read as it was before it began: an earlier view, never a write.)
    * either exists: ``mode=ro``, as before, so a running bot's WAL is read correctly.

    ``mode=ro`` is in both, so a missing ledger is an error and not a new empty database.
    """
    resolved = path.resolve()
    has_sidecar = any(Path(f"{resolved}{suffix}").exists() for suffix in ("-wal", "-shm"))
    flags = "mode=ro" if has_sidecar else "mode=ro&immutable=1"
    uri = f"file:{resolved.as_posix()}?{flags}"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def needed_right_calls(n: int, base: float) -> int | None:
    """The fewest right calls out of ``n`` whose Wilson lower bound clears ``base``, at
    this study's multiple-comparison count. ``None`` when none does."""
    z = _z_for(HYPOTHESES_TESTED)
    return next((w for w in range(n + 1) if _wilson_lower(w, n, z) > base), None)


# ----------------------------------------------------------------- formatting
def _pct(value: float | None, digits: int = 2) -> str:
    return "unknown" if value is None else f"{value * 100:+.{digits}f}%"


def _num(value: float | None, spec: str = ".1f") -> str:
    return "unknown" if value is None else format(float(value), spec)


def projection_line(report: PremarketReport) -> str:
    """``projected next look: <date> (from <k> calls in <n> sessions; ...)``: never a bare
    date (B12)."""
    process = report.process
    n = process.sessions_observed
    k = process.calls
    date = process.projected_next_look_date
    if date is None:
        return (f"projected next look: not computable (from {k} calls in {n} sessions; "
                f"{CAUTION})" if n < MIN_SESSIONS_FOR_A_DATE else
                f"projected next look: not computable (from {k} calls in {n} sessions)")
    if n < MIN_SESSIONS_FOR_A_DATE:
        return f"projected next look: {date} (from {k} calls in {n} sessions; {CAUTION})"
    return f"projected next look: {date} (from {k} calls in {n} sessions)"


def render(report: PremarketReport, rows: list[dict], *, ledger: str, now: dt.datetime,
           last_n: int) -> str:
    out: list[str] = []
    add = out.append
    p = report.process
    add(f"PRE-MARKET CALL REPORT -- watch-only. {WATCH_ONLY_SENTENCE}")
    add(f"rule {report.rule_version}, symbol {report.symbol}, ledger {ledger}")
    add(f"read {now.astimezone(ET):%Y-%m-%d %H:%M:%S %Z}")
    add("")
    add("ASSUMPTIONS (the pre-registered rule, as stored)")
    add(f"  gap source {pm.GAP_SOURCE}; a call is written in the {pm.CALL_WINDOW_MIN} minutes "
        f"before the open and only from a gap of at least {pm.GAP_MIN * 100:.2f}% "
        f"from a print no older than {pm.GAP_MAX_AGE_S:.0f} s")
    add(f"  graded on the first {pm.OUTCOME_WINDOW_MIN} minutes after the official open; "
        f"round-trip toll assumed ${pm.COST_ROUND_TRIP_USD:.2f}")
    add(f"  looks at {', '.join(str(x) for x in pm.LOOKS)} graded calls, "
        f"k = {HYPOTHESES_TESTED} hypotheses (the rule and its mirror, per look); "
        f"floor {report.floor} graded calls")
    add("")
    add(f"PROCESS FIGURES ({PROCESS_LABEL}; each with its denominator)")
    sessions = p.sessions_observed
    if sessions == 0:
        add("  no finalised mornings recorded yet")
    else:
        rate = "unknown" if p.call_rate is None else f"{p.call_rate * 100:.1f}%"
        add(f"  mornings with a final row: {sessions}")
        add(f"  calls made (UP or DOWN): {p.calls} of {sessions} mornings ({rate})")
        if p.no_call_reasons:
            reasons = ", ".join(f"{k}={v}" for k, v in sorted(p.no_call_reasons.items()))
            add(f"  NO CALL by reason: {reasons} (of {sessions - p.calls - p.missed} "
                f"evaluated mornings)")
        add(f"  news vetoes: {p.news_veto_count} of {sessions} mornings")
        add(f"  calls made on the first attempt: {p.calls_first_attempt} of {p.calls}; "
            f"retried: {p.calls_retried} of {p.calls}")
        if p.calls:
            add(f"  lead before the open (s): min {_num(p.lead_s_min, '.0f')}, "
                f"median {_num(p.lead_s_median, '.0f')}, max {_num(p.lead_s_max, '.0f')}")
        add(f"  mornings missed (no cycle in the window): {p.missed} of {sessions}")
    if p.excluded:
        add("  excluded from grading: "
            + ", ".join(f"{k}={v}" for k, v in sorted(p.excluded.items())))
    if p.outage is not None:
        o = p.outage
        add(f"  OUTAGE STREAK: {o.alarm} x{o.length} since {o.first_date} "
            f"(last reason: {o.last_why or 'unknown'})")
    if p.other_version_rows:
        add("  rows of another rule version (never pooled): "
            + ", ".join(f"{k}={v}" for k, v in sorted(p.other_version_rows.items())))
    add(f"  {projection_line(report)}")
    add("")
    add("PERFORMANCE")
    add(f"  graded calls: {report.graded_calls} (right {report.right}, wrong {report.wrong}, "
        f"flat {report.flat}); status {report.status}")
    if report.graded_calls < report.floor:
        add(f"  below the floor of {report.floor} graded calls: counts only, no rate and "
            f"no verdict")
    for look in report.looks:
        add(f"  LOOK {look.look} at n={look.n}, reached "
            f"{look.reached_on or 'unknown'}: {look.status}")
        for claim in look.claims:
            add(f"    claim {claim.name}: {claim.wins}/{claim.n} right; base rate "
                f"{claim.base_rate * 100:.1f}%, break-even {claim.break_even * 100:.1f}%, "
                f"lower bound {claim.lower_bound * 100:.1f}%; "
                f"{'ADMITTED' if claim.admitted else 'not admitted'} ({claim.reason})")
            if claim.right_calls_needed_next_look is not None:
                add(f"      right calls needed at the next look: "
                    f"{claim.right_calls_needed_next_look}")
    add("")
    add("RIGHT CALLS NEEDED (computed with the repository's own Wilson bound, "
        f"k = {HYPOTHESES_TESTED}; illustrative thresholds only -- the sample's own "
        "baseline and cost hurdle set the real bar and may be higher)")
    for n in pm.LOOKS:
        cells = []
        for base in ILLUSTRATIVE_BASES:
            needed = needed_right_calls(n, base)
            cells.append(f"{needed if needed is not None else 'none'} to clear "
                         f"{base * 100:.0f}%")
        add(f"  look at n={n}: " + "; ".join(cells))
    if report.descriptives is not None:
        d = report.descriptives
        add("")
        add(f"DESCRIPTIVES ({d.label})")
        add(f"  mean |move| on called mornings {_pct(d.mean_abs_move_called)}, "
            f"uncalled {_pct(d.mean_abs_move_uncalled)}; mean tradeable move on calls "
            f"{_pct(d.mean_move_tradeable_called)}")
        for s in d.strata:
            tail = "insufficient" if s.verdict == "insufficient" else \
                f"descriptive, right {s.right} of {s.n}"
            add(f"  stratum {s.name}={s.bucket}: n={s.n} ({tail})")
    add("")
    shown = rows[-last_n:] if last_n > 0 else []
    add(f"LAST {len(shown)} MORNINGS (of {len(rows)} recorded)")
    if not shown:
        add("  none")
    for r in reversed(shown):
        graded = ("excluded: " + r["excluded_reason"] if r["excluded_reason"]
                  else (f"{r['result']} (move {_pct(r['move'])})" if r["graded"]
                        and r["move"] is not None else
                        ("pending" if r["final"] else "not final")))
        add(f"  {r['market_date']}  {r['call']:<7} {r['reason']:<20} "
            f"gap {_pct(r['gap'])}  attempts {r['attempts']}  {graded}")
        if r["gap_why"]:
            add(f"      gap refused: {r['gap_why']}")
        if r["last_error"]:
            add(f"      last error: {r['last_error']}")
    return "\n".join(out)


def as_json(report: PremarketReport, rows: list[dict], *, ledger: str, last_n: int) -> str:
    body = report.as_dict()
    process = body["process"]
    process["projection_caveat"] = (CAUTION if process["sessions_observed"]
                                    < MIN_SESSIONS_FOR_A_DATE else None)
    process["projection_basis"] = {"calls": process["calls"],
                                   "sessions": process["sessions_observed"]}
    body["ledger"] = ledger
    body["watch_only"] = WATCH_ONLY_SENTENCE
    body["rows"] = rows[-last_n:] if last_n > 0 else []
    return json.dumps(body, indent=2, sort_keys=True, default=str)


def unreadable(path: Path, why: str) -> int:
    print(f"premarket report: the ledger at {path} could not be read ({why}); "
          f"this is NOT the same as zero mornings", file=sys.stderr)
    return EXIT_UNREADABLE


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="premarket_report",
        description="Read-only report on the watch-only pre-market call.")
    parser.add_argument("--sqlite", type=Path, default=None,
                        help="the ledger file (default: ~/.trading-bot/tbot.sqlite3)")
    parser.add_argument("--json", action="store_true", help="print JSON instead of text")
    parser.add_argument("--rows", type=int, default=DEFAULT_ROWS,
                        help=f"how many of the latest mornings to list (default {DEFAULT_ROWS})")
    args = parser.parse_args(argv)
    if args.rows < 0:
        parser.error("--rows must be zero or more")
    path = args.sqlite if args.sqlite is not None else default_sqlite()
    now = dt.datetime.now(dt.UTC)
    try:
        conn = open_ledger_readonly(path)
    except (sqlite3.Error, OSError) as exc:
        return unreadable(path, type(exc).__name__)
    try:
        report = build_report(conn, symbol=SYMBOL, today=market_date(now))
        if report is None:
            return unreadable(path, "the premarket_call table could not be read")
        try:
            rows = [r for r in store.rows_for(conn, report.symbol,
                                              rule_version=pm.RULE_VERSION)]
        except sqlite3.Error as exc:
            return unreadable(path, type(exc).__name__)
    finally:
        conn.close()
    if args.json:
        print(as_json(report, rows, ledger=str(path), last_n=args.rows))
    else:
        print(render(report, rows, ledger=str(path), now=now, last_n=args.rows))
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
