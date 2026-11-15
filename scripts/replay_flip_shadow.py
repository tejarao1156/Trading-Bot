#!/usr/bin/env python
"""The FLIP-A replay: after a 1% move from the open, does following it, or buying the other side at
the half give-back, pay in option premium after the real spread and fees? (watch-only)

An **analysis tool, off the trading path**. It reads the bot's own recorded Webull option book
(``parquet_dir``) and the Webull one-minute bars book (``data_dir``), read-only, and writes one file,
``~/.trading-bot/flip_shadow.json``. It opens no ledger, builds no broker client, reaches no network,
calls no model, and places, cancels, amends and previews nothing. Run it after the close:

    python scripts/replay_flip_shadow.py
    python scripts/replay_flip_shadow.py --parquet DIR --data-dir DIR --out FILE --start 2026-10-05

``docs/audit/DESIGN-flip-a-protocol.md`` is the frozen protocol and ``tbot.shadow_learning.research.flip_shadow`` holds
the logic; this file does the reading and writing. **Below 30 observations an arm shows its count and
nothing else, and no result here is a recommendation.** The pass condition is printed and never applied.

**Who runs it.** A person, by hand, once after the 16:05 ET close on each trading day (Monday 5 October is
the first registered session), until the nightly runner has a row for it (a later group's). It **refuses
to run in session** (09:30 to 16:05 ET on a trading day) and on a day that is not a trading day:
CLAUDE.md keeps market hours for research and for the live bot's CPU, and a weekend run could only repeat
Friday's. ``--allow-non-trading-day`` lifts the second refusal only (never the first). The date is the
Eastern one: at 21:34 ET the UTC date is already tomorrow.

**What it processes.** With no ``--start`` or ``--end``: every trading day on the recorded book from the
first registered session that is not in the file yet (so a night lost to a crash is filled in later and
marked ``late_write``), plus today's. With either flag: every trading day in the range, recomputed and
compared. A day before the first registered session is stored as ``pre_registration`` and never pooled.
A session that is not complete (a run before 16:05 ET on its own date, which the in-session refusal
allows before 09:30) is skipped and named in ``notes``: the book already holds pre-market snapshots
then, and storing the day would write a permanent ``not_recorded`` record for a day not yet played.

**The file is immutable where it counts.** A session's ``decision`` and ``grades`` blocks are never
rewritten. A rerun recomputes and compares; a difference leaves the stored record exactly as it was,
appends what differed to that session's ``audit``, and exits 7. A session whose recomputation *raised* is
not written at all (a transient failure must not become a permanent record) and is named in ``notes``.

**The four things.** Writer: this script, once after the close (its inputs are written by the two
recorders once per 60-second cycle). Reader: the file's ``view`` block and the printed report; the
dashboard panel is a later group's. Across a restart: stateless, keyed by session date, idempotent.
Venue: Webull only; a snapshot of any other source is counted and never merged.

**Exit codes.** 0 ran, at or above the floor, with a verdict given. 3 refused (in session, or not a
trading day). 4 INSUFFICIENT: below the floor, or nothing recorded to replay. 5 verdict withheld. 6 the
file was written under another protocol hash, another schema, or cannot be read: it is not appended to
(move it aside; a changed protocol is a new trial). 7 a stored record disagrees with its recomputation.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.research import cost_alternatives as ca
from tbot.research.option_book_replay import book_dates_on_disk, iter_book_snapshots
from tbot.shadow_learning.research import entry_arms as ea
from tbot.shadow_learning.research import flip_shadow as fs
from tbot.storage.bar_book import BarBook
from tbot.storage.option_book import load_option_book

DEFAULT_OUT = Path.home() / ".trading-bot" / "flip_shadow.json"

REFUSED_EXIT = 3
INSUFFICIENT_EXIT = fs.EXIT_INSUFFICIENT
WITHHELD_EXIT = fs.EXIT_WITHHELD
PROTOCOL_CHANGED_EXIT = 6
MISMATCH_EXIT = 7

SESSION_GUARD_MIN = 5
"""The replay waits this long after the close: 16:05 ET."""

EXTRA_COLUMNS = ["source", "root", "open_interest", "iv", "gamma", "vega", "underlying_last",
                 "ingest_ts", "expiry", "strike"]
"""The selection and Greek fields ``BookQuote`` does not carry, and the snapshot clock."""


# ------------------------------------------------------------------ guards
def refusal(now: dt.datetime, *, allow_non_trading_day: bool = False) -> str | None:
    """Why the replay must not run at ``now``, or ``None``. A naive ``now`` is an error."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    day = market_date(now)
    session = session_for(day)
    if session is None:
        if allow_non_trading_day:
            return None
        return (f"{now.astimezone(ET):%a %d %b %H:%M} ET is not a trading day, so nothing new "
                "can have been recorded since the last run")
    if session.open <= now < session.close + dt.timedelta(minutes=SESSION_GUARD_MIN):
        return (f"{now.astimezone(ET):%a %d %b %H:%M} ET is inside the trading day (09:30 to "
                "16:05)")
    return None


def session_complete(day: dt.date, now: dt.datetime) -> bool:
    """Whether ``day`` has been played out and its guard has passed: ``now`` is at or after 16:05 ET
    (13:05 on an early close) of that day. A session that is not complete is not judged: the book
    for today already holds pre-market snapshots at 08:00, and judging it then would store a
    permanent ``not_recorded`` record for a day nobody has played yet."""
    session = session_for(day)
    return session is not None and now >= session.close + dt.timedelta(minutes=SESSION_GUARD_MIN)


# ------------------------------------------------------------------ the book
def build_timeline(frame: Any) -> tuple[ea.Timeline, dict[str, int]]:
    """One :class:`~tbot.shadow_learning.research.entry_arms.SnapMeta` per webull snapshot, and what was left out.

    A snapshot of any other source is counted and ignored; a snapshot whose rows carry more than one
    source is refused whole (two providers disagreed about one day's volume by a factor of three); a
    snapshot with no ingest stamp cannot be placed on the clock and is counted, never given a guess.
    """
    counts = {"foreign_snapshots": 0, "mixed_snapshots": 0, "undated_snapshots": 0}
    if frame is None or len(frame) == 0:
        return ea.Timeline(()), counts
    sources = frame.groupby("snapshot_key")["source"].nunique()
    mixed = set(sources[sources > 1].index)
    counts["mixed_snapshots"] = len(mixed)
    web = frame[(frame["source"] == fs.SOURCE) & ~frame["snapshot_key"].isin(mixed)]
    others = frame[(frame["source"] != fs.SOURCE) & ~frame["snapshot_key"].isin(mixed)]
    counts["foreign_snapshots"] = int(others["snapshot_key"].nunique())
    if len(web) == 0:
        return ea.Timeline(()), counts
    agg = web.groupby("snapshot_key", sort=False).agg(
        taken=("snapshot_ts", "min"), ingest=("ingest_ts", "max"))
    metas = []
    for key, row in agg.iterrows():
        if row["ingest"] is None or row["ingest"] != row["ingest"] or row["taken"] != row["taken"]:
            counts["undated_snapshots"] += 1
            continue
        taken, ingest = row["taken"].to_pydatetime(), row["ingest"].to_pydatetime()
        if taken.tzinfo is None or ingest.tzinfo is None:
            counts["undated_snapshots"] += 1
            continue
        metas.append(ea.SnapMeta(key=str(key), taken_at=taken, ingest_ts=ingest,
                                 underlying_last=None))
    return ea.Timeline(metas), counts


def build_chains(parquet: Path, frame: Any, day: dt.date, keys: set[str]
                 ) -> tuple[dict[str, ca.ChainView], list[str]]:
    """The chain of each wanted snapshot, rebuilt from the recorded rows.

    Parity is checked on the real rows every run against the RAW recorded row: the quote the bot's
    picker reads must be the quote that was recorded.
    """
    notes: list[str] = []
    out: dict[str, ca.ChainView] = {}
    if not keys:
        return out, notes
    web = frame[frame["snapshot_key"].isin(keys)]
    by_key = web.groupby("snapshot_key").indices
    skipped: list[tuple[dt.date, Path]] = []
    for snap in iter_book_snapshots(parquet, start=day, end=day, skipped=skipped):
        if snap.snapshot_key not in keys or snap.source != fs.SOURCE:
            continue
        idx = by_key.get(snap.snapshot_key)
        extras: dict[str, Mapping[str, object]] = {}
        if idx is not None:
            extras = {r["occ_symbol"]: r for r in web.iloc[idx].to_dict("records")}
        legs = []
        for occ, q in snap.quotes.items():
            extra = extras.get(occ)
            bad = ca.adapter_mismatches(q, extra)
            if bad:
                raise RuntimeError(f"adapter parity broken on {occ}: {'; '.join(bad)}")
            legs.append(ca.leg_from_book(q, extra))
        if legs:
            out[snap.snapshot_key] = ca.chain_view(legs)
    if skipped:
        notes.append(f"{day}: {len(skipped)} unreadable book file(s) skipped")
    return out, notes


def load_series(parquet: Path, day: dt.date, symbols: set[str]) -> dict[str, ca.LegSeries]:
    """The rows of the chosen contracts through the day, the filter pushed down to parquet."""
    if not symbols:
        return {}
    wanted = sorted(symbols)
    sub = load_option_book(parquet, day, day, columns=EXTRA_COLUMNS, occ_symbols=wanted)
    sub = sub[sub["source"] == fs.SOURCE]
    by_key = {(r["snapshot_key"], r["occ_symbol"]): r for r in sub.to_dict("records")}
    rows: dict[str, list[ca.Leg]] = {}
    for snap in iter_book_snapshots(parquet, symbols=wanted, start=day, end=day):
        if snap.source != fs.SOURCE:
            continue
        for occ, q in snap.quotes.items():
            rows.setdefault(occ, []).append(
                ca.leg_from_book(q, by_key.get((snap.snapshot_key, occ))))
    return {occ: ca.LegSeries(v) for occ, v in rows.items()}


def process_session(parquet: Path, day: dt.date, *, bars_records: Sequence[Mapping[str, Any]],
                    now: dt.datetime) -> tuple[dict[str, Any], list[str]]:
    """Everything one session gives the shadow: its record, and notes for the report."""
    frame = load_option_book(parquet, day, day, columns=EXTRA_COLUMNS)
    timeline, counts = build_timeline(frame)
    notes: list[str] = []
    for what, n in counts.items():
        if n:
            notes.append(f"{day}: {n} {what.replace('_', ' ')} counted and not used")
    keys = fs.decision_snapshot_keys(day, bars_records=bars_records, timeline=timeline)
    chains, chain_notes = build_chains(parquet, frame, day, keys)
    notes.extend(chain_notes)
    del frame
    record = fs.evaluate_session(
        day, bars_records=bars_records, timeline=timeline,
        chain_at=lambda snap: chains.get(snap.key),
        load_series=lambda symbols: load_series(parquet, day, symbols),
        now=now, diagnostics=counts)
    return record, notes


# ------------------------------------------------------------------ the file
def read_document(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """``(document, None)``, ``(None, None)`` when there is no file, ``(None, problem)`` when the file
    exists but cannot be appended to. An unreadable immutable store is never replaced silently."""
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return None, f"{path} is unreadable ({type(exc).__name__}: {exc})"
    if not isinstance(data, dict) or not isinstance(data.get("sessions"), dict):
        return None, f"{path} is not a FLIP-A document"
    if data.get("schema_version") != fs.SCHEMA_VERSION:
        return None, (f"{path} has schema {data.get('schema_version')!r}, this run writes "
                      f"{fs.SCHEMA_VERSION}")
    if data.get("protocol_hash") != fs.PROTOCOL_HASH:
        return None, (f"{path} was written under protocol {data.get('protocol_hash')} and this run "
                      f"is protocol {fs.PROTOCOL_HASH}")
    return data, None


def write_atomically(path: Path, payload: Mapping[str, Any]) -> None:
    """Temp file in the same directory, flushed, then renamed over the target.

    A reader sees the old file or the new one, never half of either; a failure leaves the old file
    untouched and no temp file behind.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(payload, fh, indent=1, sort_keys=False, allow_nan=False)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise


# ------------------------------------------------------------------ the report
def _money(v: float | None) -> str:
    return "n/a" if v is None else f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def _pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.2%}"


def _arm_cell(g: Mapping[str, Any] | None) -> str:
    if not g:
        return "-"
    if g.get("outcome") == fs.SCORED:
        return f"{_money(g.get('net_s1_usd'))} ({g.get('exit_kind')}, {g.get('bars_provenance')})"
    return f"{g.get('outcome')}: {g.get('reason')}"


def render_report(doc: Mapping[str, Any], mismatches: Sequence[str]) -> str:
    summary = doc["summary"]
    lines = [
        "FLIP-A (reversal shadow). WATCH-ONLY: it places, cancels, amends and previews no order "
        "and nothing here trades, sizes or blocks a trade.",
        f"provenance: recorded {fs.SOURCE} rows only (venue {fs.VENUE}) and the Webull one-minute "
        "bars book; other sources are counted and never merged. Prices are quoted prices: buy the "
        "ask, sell the bid, net of the bot's fee model (never less than $0.12); the judged figure "
        "S1 is min(S0, the same trade one snapshot later on each leg).",
        f"protocol {fs.PROTOCOL_HASH} (frozen; a changed value is a new trial); first registered "
        f"session {fs.FIRST_REGISTERED_SESSION}. This is a replay run after the close: every "
        "decision is point in time, none was written before its outcome existed.",
        f"BELOW {fs.FLOOR_OBSERVATIONS} OBSERVATIONS AN ARM SHOWS ITS COUNT AND NOTHING ELSE; "
        "REFUSING TO CONCLUDE IS THE CORRECT OUTCOME AT THIS SAMPLE SIZE.",
        "", "SESSIONS (newest last)"]
    for day, rec in sorted(doc["sessions"].items())[-30:]:
        if rec.get("excluded_reason"):
            lines.append(f"  {day}  {rec['tier']:<16} EXCLUDED {rec['excluded_reason']}: "
                         f"{rec.get('excluded_detail')}")
            continue
        leg = (rec.get("decision") or {}).get("first_leg")
        head = (f"first leg {leg.get('direction')} {_pct(leg.get('move'))} at {leg.get('signal_at')}"
                if leg else "no first leg")
        lines.append(f"  {day}  {rec['tier']:<16} {head}")
        for arm in fs.ARMS:
            lines.append(f"      {arm:<9} {_arm_cell((rec.get('grades') or {}).get(arm))}")
    lines += ["", f"registered sessions {summary['sessions_registered']} (pre-registration, described "
              f"only: {summary['sessions_pre_registration']}); excluded: "
              f"{summary['sessions_excluded'] or 'none'}; by stratum: {summary['sessions_by_stratum']}",
              ""]
    for arm in fs.ARMS:
        a = summary["arms"][arm]
        p = a["primary"]
        lines.append(f"{arm}: triggered {a['triggered']}, no signal {a['no_signal']}, none "
                     f"{a['none'] or '-'}, excluded {a['excluded'] or '-'}, scored {a['scored']}; "
                     f"PRIMARY stratum {p['n']} of {p['floor_observations']} (sessions {p['sessions']}"
                     f", bars served after the fact {p['as_served_after']})")
        for lk in p["looks"]:
            lo, hi = lk["interval_s1_usd"]
            lines.append(
                f"    look {lk['look']}: mean {_money(lk['mean_s1_usd'])} (S0 {_money(lk['mean_s0_usd'])})"
                f", t {'n/a' if lk['t'] is None else format(lk['t'], '+.2f')}, Holm p "
                f"{lk['holm_p']:.4f}, 95% session-bootstrap [{_money(lo)}, {_money(hi)}], halves "
                f"{_money(lk['halves_s1_usd'][0])} / {_money(lk['halves_s1_usd'][1])}; failed: "
                f"{lk['gate']['failed'] or 'none'}")
        v = a["verdict"]
        lines.append(f"    VERDICT: {v['status']} -- {v['reason']}")
    lines += ["", "Pass condition (printed, never applied): " + summary["pass_condition"], ""]
    v = summary["verdict"]
    lines.append(f"VERDICT: {v['status']} -- {v['reason']}")
    if mismatches:
        lines += ["", "STORED RECORDS DISAGREE WITH THEIR RECOMPUTATION (nothing was overwritten; "
                  "see each session's audit):"] + ["  - " + m for m in mismatches]
    if doc.get("notes"):
        lines += ["", "Notes:"] + ["  - " + n for n in doc["notes"]]
    return "\n".join(lines)


# --------------------------------------------------------------------- main
def _date_arg(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", default=None, help="parquet_dir holding option_book/ (default: config)")
    ap.add_argument("--data-dir", default=None, help="data_dir holding bars/ (default: config)")
    ap.add_argument("--out", default=None, help=f"the JSON to write (default: {DEFAULT_OUT})")
    ap.add_argument("--start", type=_date_arg, default=None, help="first Eastern date")
    ap.add_argument("--end", type=_date_arg, default=None, help="last Eastern date")
    ap.add_argument("--allow-non-trading-day", action="store_true",
                    help="lift the non-trading-day refusal (never the in-session one)")
    args = ap.parse_args(argv)

    clock = now or dt.datetime.now(dt.UTC)
    why = refusal(clock, allow_non_trading_day=args.allow_non_trading_day)
    if why:
        print(f"REFUSED: {why}. This replay runs after the close on a trading day; nothing was "
              "read or written.")
        return REFUSED_EXIT

    if args.parquet is None or args.data_dir is None:
        from tbot.config import load_config
        cfg = load_config()
        parquet = Path(args.parquet or cfg["parquet_dir"])
        data_dir = Path(args.data_dir or cfg["data_dir"])
    else:
        parquet, data_dir = Path(args.parquet), Path(args.data_dir)
    out_path = Path(args.out) if args.out else DEFAULT_OUT
    explicit = args.start is not None or args.end is not None
    start = args.start or fs.FIRST_REGISTERED_SESSION

    doc, problem = read_document(out_path)
    if problem:
        print(f"REFUSED: {problem}. A registered store is never appended to under another protocol "
              "or replaced when it cannot be read: move it aside to start a new trial. Nothing was "
              "written.")
        return PROTOCOL_CHANGED_EXIT

    today = market_date(clock)
    candidates = [d for d in book_dates_on_disk(parquet)
                  if d >= start and (not args.end or d <= args.end) and is_trading_day(d)]
    if not candidates:
        print(f"NO FINDING: {parquet}/option_book holds no trading-day partition in range, so "
              "nothing can be replayed. Nothing is inferred from an absent book.")
        return INSUFFICIENT_EXIT
    stored = set((doc or {}).get("sessions", {}))
    todo = candidates if explicit else [d for d in candidates
                                        if d.isoformat() not in stored or d == today]

    doc = doc or fs.new_document(clock)
    notes: list[str] = []
    mismatches: list[str] = []
    unplayed = [d for d in todo if not session_complete(d, clock)]
    todo = [d for d in todo if d not in unplayed]
    notes += [f"{d}: session not complete at {clock.astimezone(ET):%H:%M} ET (judged from 16:05); "
              "not read and not written, it will be recorded by the first run after its close"
              for d in unplayed]
    book = BarBook(data_dir)
    for day in todo:
        try:
            record, session_notes = process_session(
                parquet, day, bars_records=book.records(fs.BARS_SOURCE, [day]), now=clock)
        except Exception as exc:  # one bad session must not erase the others; say so, write nothing
            notes.append(f"{day}: FAILED ({type(exc).__name__}: {exc}); not written, it will be "
                         "retried on the next run")
            continue
        notes.extend(session_notes)
        if fs.merge_record(doc, day, record, now=clock) == "mismatch":
            mismatches.append(f"{day}: " + ", ".join(doc["sessions"][day.isoformat()]["audit"][-1]
                                                    ["differs"][:6]))
    doc["sessions"] = dict(sorted(doc["sessions"].items()))
    doc["summary"] = fs.build_summary(doc)
    doc["view"] = fs.build_view(doc["summary"], doc, now=clock)
    doc["generated_at"] = clock.astimezone(dt.UTC).isoformat()
    doc["notes"] = notes
    write_atomically(out_path, doc)
    print(render_report(doc, mismatches))
    print(f"\nwrote {len(doc['sessions'])} session(s) to {out_path}")
    if mismatches:
        return MISMATCH_EXIT
    code = fs.exit_code_for(doc["summary"])
    if code == INSUFFICIENT_EXIT:
        print(f"\nVERDICT: INSUFFICIENT against a floor of {fs.FLOOR_OBSERVATIONS} observations per "
              "arm. Refusing to conclude is the correct outcome at this sample size; this run "
              "measured the pipeline, not an edge.")
        return INSUFFICIENT_EXIT
    if code == WITHHELD_EXIT:
        print("\nVERDICT: WITHHELD. The numbers are printed above and no verdict is given on them.")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
