#!/usr/bin/env python
"""The cost-alternatives shadow ledger: what the drive's entries would have cost otherwise.

An **analysis tool, off the trading path**. For every real opening-drive entry in
the ledger it prices, from the bot's own recorded Webull book alone, the $191
single (the control), a half-delta debit spread on the same pick and a
budget-matched spread, and writes one record per entry and structure to
``~/.trading-bot/cost_alternatives.json``. It builds no broker client, reaches no
network, places, cancels, amends and previews nothing, and imports nothing from
the trading adapters. The ledger is opened ``mode=ro``.

    python scripts/cost_alternatives_report.py
    python scripts/cost_alternatives_report.py --parquet DIR --sqlite FILE --out FILE --start 2026-09-28

``docs/audit/research/cost-side-alternatives.md`` sections 5.1 to 5.4 are the
design. Its verdict is *do not build spreads, keep the $191 single as the control*,
so this records paired observations and nothing else.

**Who runs it.** A person, by hand, once after the 16:05 ET close (the nightly
run). It **refuses to run in session** (a trading day from 09:30 to 16:05 ET):
CLAUDE.md keeps that time for research and the live bot's CPU. **Nothing
schedules it.** There is no durable scheduler on this machine (the only launchd
jobs are the bot and its morning restart) and none is invented here; wiring one
is an open item for the operator.

**The four things.** Writer: this script, once after the close. Reader: the
dashboard panel and the post-mortem section, **a later group**; until that
lands this file has a writer and no reader. Across a restart: nothing is held in
memory, the JSON is a cache recomputable from the ledger and the parquet, and a
rerun replaces records by their key and never duplicates one. Venue: Webull
only; every record carries ``venue='webull'`` and ``source='webull_chain'`` and
a snapshot of any other source is counted and ignored, never merged.

**What the report refuses.** It prints ``independent_n``, per-session signs and
the carry decomposition, never a bare total, and refuses to conclude below 30
independent windows over 10 sessions. The gates of section 5.5 are printed and
none is applied. The implied-volatility ratio says ``insufficient`` until five
immediately preceding Webull sessions exist (Mon 5 Oct 2026 at the earliest).

**Exit codes.** 0 the report was written; 3 refused, in session; 4 nothing to
record (no ledger, no real drive entry, or no recorded book).

**Not replayed.** The volatility surface's RICH-expiry skip (it needs the live
surface); every record says so. An entry still open in the ledger has no round
trip yet and is recorded on the first run after it closes.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import sqlite3
import sys
import tempfile
import urllib.parse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import parse_occ_symbol
from tbot.market_calendar import ET, session_for
from tbot.research import cost_alternatives as ca
from tbot.research.option_book_replay import (
    BookSnapshot,
    book_dates_on_disk,
    iter_book_snapshots,
    load_ledger_round_trips,
)
from tbot.storage.option_book import DIR_NAME, load_option_book
from tbot.storage.roundtrips import RECORDED, tier_of

DEFAULT_OUT = Path.home() / ".trading-bot" / "cost_alternatives.json"

IN_SESSION_EXIT = 3
NOTHING_TO_RECORD_EXIT = 4

SESSION_GUARD_MIN = 5
"""The report waits this long after the close: 16:05 ET."""

DRIVE_STRATEGY = "opening_drive"

EXTRA_COLUMNS = ["source", "root", "open_interest", "iv", "gamma", "vega", "underlying_last"]
"""The selection and Greek fields ``BookQuote`` does not carry."""


# ------------------------------------------------------------------ guards
def in_session(now: dt.datetime) -> bool:
    """Is ``now`` inside a trading day's 09:30 to 16:05 ET? A naive ``now`` is an error."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    session = session_for(market_date(now))
    if session is None:
        return False
    return session.open <= now < session.close + dt.timedelta(minutes=SESSION_GUARD_MIN)


def rule_config() -> dict[str, Any]:
    """The drive's configuration as shipped, with no environment overlaid.

    ``load_config({})`` is the defaults and nothing else, so the same rule runs on
    every machine and every night. The parameters in force are printed.
    """
    return dict(load_config({}))


# ------------------------------------------------------------------ the ledger
def _ro_connect(path: str | Path) -> sqlite3.Connection:
    """The ledger, read-only. A study must not be able to write what it measures."""
    uri = "file:" + urllib.parse.quote(str(Path(path).resolve())) + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def read_drive_entries(sqlite_path: str | Path, *, start: dt.date | None = None,
                       end: dt.date | None = None
                       ) -> tuple[list[ca.DriveEntry], list[str]]:
    """The real opening-drive entries of the ledger, and what was left out.

    A round trip is a drive entry when its entry decision named the strategy
    ``opening_drive``; and it is real only when both halves were executed at a real
    venue (the ``recorded`` tier). A simulated or mixed trip is counted in the notes
    and left out, never blended in.
    """
    trips, orphans = load_ledger_round_trips(sqlite_path)
    entries: list[ca.DriveEntry] = []
    notes: list[str] = []
    skipped_tier = skipped_other = 0
    for trip in trips:
        if (trip.why_bought or {}).get("strategy") != DRIVE_STRATEGY:
            skipped_other += 1
            continue
        if tier_of(trip) != RECORDED or (trip.entry_venue or "").lower() != ca.VENUE:
            skipped_tier += 1
            continue
        day = market_date(trip.opened_at)
        if (start and day < start) or (end and day > end):
            continue
        try:
            _root, _expiry, right, _strike = parse_occ_symbol(trip.occ_symbol)
        except ValueError:
            notes.append(f"{trip.occ_symbol}: not an OCC symbol; left out")
            continue
        entries.append(ca.DriveEntry(
            market_date=day, fill_at=trip.opened_at, exit_at=trip.closed_at,
            exit_reason=(trip.why_sold or {}).get("reason"), occ_symbol=trip.occ_symbol,
            right=right, quantity=int(trip.quantity)))
    if skipped_tier:
        notes.append(f"{skipped_tier} drive round trip(s) were not real {ca.VENUE} trips "
                     "(simulated, mixed or unknown tier) and are left out, not blended")
    if skipped_other:
        notes.append(f"{skipped_other} round trip(s) were not opening-drive entries")
    if orphans:
        notes.append(f"{len(orphans)} ledger sell(s) had no recorded buy; not recorded here")
    entries.sort(key=lambda e: e.fill_at)
    return entries, notes


def read_atm_iv_points(sqlite_path: str | Path
                       ) -> list[tuple[dt.datetime, str, float | None]]:
    """The bot's own recorded ATM implied volatility per cycle, with its source, read-only."""
    try:
        con = _ro_connect(sqlite_path)
    except sqlite3.Error:
        return []
    points: list[tuple[dt.datetime, str, float | None]] = []
    try:
        for stamp, source, value in con.execute(
                "select snapshot_ts, source, atm_iv from chain_summary "
                "where atm_iv is not null"):
            try:
                ts = dt.datetime.fromisoformat(stamp)
            except (TypeError, ValueError):
                continue
            if ts.tzinfo is None:
                continue          # a naive stamp is an error, not a guess
            points.append((ts.astimezone(dt.UTC), str(source), value))
    except sqlite3.Error:
        return []
    finally:
        con.close()
    return points


# ------------------------------------------------------------------ the book
class DayData:
    """What one Eastern session of the recorded book gave the entries."""

    def __init__(self) -> None:
        self.chains: dict[dt.datetime, ca.ChainView | None] = {}
        self.series: dict[str, ca.LegSeries] = {}
        self.foreign_snapshots = 0
        self.unreadable_files = 0
        self.notes: list[str] = []


def _extras_by_key(frame: Any, keys: set[str]) -> dict[tuple[str, str], Mapping[str, object]]:
    sub = frame[frame["snapshot_key"].isin(keys)]
    return {(r["snapshot_key"], r["occ_symbol"]): r for r in sub.to_dict("records")}


def _snapshot_ingest(snap: BookSnapshot) -> dt.datetime | None:
    stamps = [q.ingest_ts for q in snap.quotes.values() if q.ingest_ts is not None]
    return max(stamps) if stamps else None


def day_has_source(parquet: str | Path, day: dt.date) -> bool:
    """Does the partition for ``day`` hold a row of :data:`ca.SOURCE`? Reads one column.

    A session recorded wholly from another source (Cboe and Nasdaq before 28 Sep)
    has nothing to replay, and streaming its half a million rows to learn that
    cost over a gigabyte of memory.
    """
    import pyarrow.parquet as pq
    directory = Path(parquet) / DIR_NAME / f"date={day.isoformat()}"
    for path in sorted(directory.glob("*.parquet")):
        try:
            if ca.SOURCE in pq.read_table(path, columns=["source"]).column(0).unique().to_pylist():
                return True
        except Exception:  # an unreadable file is not evidence of a source
            continue
    return False


def load_day(parquet: str | Path, day: dt.date, entries: Sequence[ca.DriveEntry],
             config: Mapping[str, Any]) -> DayData:
    """The entry snapshots and the later rows of every contract the alternatives use.

    Pass one streams the day once and keeps, for each entry, the latest webull
    snapshot received at or before its fill (point in time). Pass two reads only the
    rows of the contracts those entries' structures use, pushed down into parquet.
    """
    out = DayData()
    if not day_has_source(parquet, day):
        out.notes.append(f"{day}: no {ca.SOURCE} rows recorded on this date")
        out.chains = dict.fromkeys(e.fill_at for e in entries)
        return out
    skipped: list[tuple[dt.date, Path]] = []
    best: dict[dt.datetime, tuple[dt.datetime, BookSnapshot]] = {}
    for snap in iter_book_snapshots(parquet, start=day, end=day, skipped=skipped):
        if snap.source != ca.SOURCE:
            out.foreign_snapshots += 1
            continue
        ingest = _snapshot_ingest(snap)
        if ingest is None:
            continue
        for e in entries:
            if ingest <= e.fill_at and (e.fill_at not in best or ingest >= best[e.fill_at][0]):
                best[e.fill_at] = (ingest, snap)
    out.unreadable_files = len(skipped)
    if not best:
        out.chains = dict.fromkeys(e.fill_at for e in entries)
        return out

    frame = load_option_book(parquet, day, day, columns=EXTRA_COLUMNS)
    frame = frame[frame["source"] == ca.SOURCE]
    extras = _extras_by_key(frame, {s.snapshot_key for _, s in best.values()})
    del frame
    symbols: set[str] = set()
    for e in entries:
        pair = best.get(e.fill_at)
        if pair is None:
            out.chains[e.fill_at] = None
            continue
        snap = pair[1]
        legs = []
        for occ, q in snap.quotes.items():
            extra = extras.get((snap.snapshot_key, occ))
            leg = ca.leg_from_book(q, extra)
            # parity, checked on the real rows every run against the RAW recorded row:
            # the quote the pick reads must be the quote that was recorded
            bad = ca.adapter_mismatches(q, extra)
            if bad:
                raise RuntimeError(f"adapter parity broken on {occ}: {'; '.join(bad)}")
            legs.append(leg)
        chain = ca.chain_view(legs)
        out.chains[e.fill_at] = chain
        built = ca.build_structures(chain, right=e.right, asof=market_date(e.fill_at),
                                    config=config)
        for legs in built.values():
            if legs:
                symbols.update(leg.occ_symbol for leg, _ in legs)
    if symbols:
        wanted = sorted(symbols)
        rows: dict[str, list[ca.Leg]] = {}
        sub = load_option_book(parquet, day, day, columns=EXTRA_COLUMNS, occ_symbols=wanted)
        sub = sub[sub["source"] == ca.SOURCE]
        by_key = {(r["snapshot_key"], r["occ_symbol"]): r for r in sub.to_dict("records")}
        for snap in iter_book_snapshots(parquet, symbols=wanted, start=day, end=day):
            if snap.source != ca.SOURCE:
                continue
            for occ, q in snap.quotes.items():
                rows.setdefault(occ, []).append(
                    ca.leg_from_book(q, by_key.get((snap.snapshot_key, occ))))
        out.series = {occ: ca.LegSeries(v) for occ, v in rows.items()}
    return out


# ------------------------------------------------------------------ the file
def merge_records(old: Sequence[Mapping[str, Any]], new: Sequence[Mapping[str, Any]]
                  ) -> list[dict[str, Any]]:
    """Old records with the new ones replacing any of the same key. Idempotent."""
    merged = {r["key"]: dict(r) for r in old if isinstance(r, Mapping) and "key" in r}
    for r in new:
        merged[r["key"]] = dict(r)
    return [merged[k] for k in sorted(merged)]


def read_existing(path: Path) -> tuple[list[dict[str, Any]], str | None]:
    """The records already on disk, or ``[]`` and a note if the file cannot be used."""
    if not path.exists():
        return [], None
    try:
        data = json.loads(path.read_text())
        if data.get("schema") != ca.SCHEMA_VERSION:
            return [], f"{path}: schema {data.get('schema')!r} is not {ca.SCHEMA_VERSION}; rebuilt"
        return list(data.get("records") or []), None
    except (OSError, ValueError, AttributeError) as exc:
        return [], f"{path}: unreadable ({type(exc).__name__}); rebuilt from the ledger"


def write_atomically(path: Path, payload: Mapping[str, Any]) -> None:
    """Temp file in the same directory, flushed, then renamed over the target.

    A reader sees the old file or the new one, never half of either; a failure
    leaves the old file untouched and no temp file behind.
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
    return "n/a" if v is None else f"${v:+,.2f}"


def render_report(summary: Mapping[str, Any], notes: Sequence[str], rule: Mapping[str, Any]) -> str:
    lines = [
        "COST ALTERNATIVES: a read-only shadow ledger (no order, no venue call)",
        f"  venue {summary['venue']}, source {summary['source']}, prices {summary['price_basis']} "
        "(buy ask / sell bid); spreads: natural, not measured",
        f"  rule in force: delta {rule['single_leg_delta_min']}-{rule['single_leg_delta_max']}, "
        f"spread <= {rule['max_spread_fraction']:.0%} of mid, open interest >= "
        f"{rule['min_open_interest']}, min premium ${rule['min_premium']}, control budget "
        f"${ca.CONTROL_BUDGET_USD:.0f}; RICH-expiry skip NOT replicated",
        "",
    ]
    for name, block in summary["structures"].items():
        real = block["real_exit"]
        lines.append(f"{name}: {block['entries']} entries, {block['built']} built, "
                     f"{real['n']} priced+fresh at the real exit, independent_n {real['independent_n']}")
        lines.append("  excluded: " + ", ".join(f"{k} {v}" for k, v in block["excluded"].items()))
        signs = " ".join(f"{s['market_date'][5:]}:{s['sign']}({s['n']})" for s in real["per_session"])
        lines.append(f"  real exit  total {_money(real['total_usd'])} on independent_n "
                     f"{real['independent_n']}; per-session signs {signs or 'none'}")
        for h, hb in block["holds"].items():
            carry = hb["carry"]
            lines.append(
                f"  hold {h:>3} min  n {hb['n_full_hold']} (cut by flatten, excluded: "
                f"{hb['excluded_cut_by_flatten']})  independent_n {hb['independent_n']}  "
                f"mean {_money(hb['mean_pnl_usd'])}")
            if carry:
                m = carry["mean"]
                lines.append(
                    f"      carry {_money(m['carry'])} = bid-ask {_money(m['bid_ask'])} + fees "
                    f"{_money(m['fees'])} + time-and-volatility {_money(m['time_and_vol'])}; "
                    f"direction term {_money(m['direction'])} removed; move to pay "
                    f"{_money(carry['move_to_pay_usd'])} (derived, not recorded)")
        lines.append("")
    lines.append("ATM IV ratio statuses: " + (", ".join(
        f"{k} {v}" for k, v in summary["iv_ratio_statuses"].items()) or "none"))
    lines.append("")
    lines.append("VERDICT: " + summary["verdict"])
    lines.append("Gates for moving on (section 5.5) -- printed, none applied:")
    lines.extend("  " + g for g in summary["gates"])
    if notes:
        lines.append("")
        lines.append("Notes:")
        lines.extend("  - " + n for n in notes)
    return "\n".join(lines)


# --------------------------------------------------------------------- main
def _date_arg(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", default=None, help="parquet_dir holding option_book/ (default: config)")
    ap.add_argument("--sqlite", default=None, help="the ledger, opened read-only (default: config)")
    ap.add_argument("--out", default=None, help=f"the JSON to write (default: {DEFAULT_OUT})")
    ap.add_argument("--start", type=_date_arg, default=None, help="first Eastern date to (re)compute")
    ap.add_argument("--end", type=_date_arg, default=None, help="last Eastern date to (re)compute")
    args = ap.parse_args(argv)

    clock = now or dt.datetime.now(dt.UTC)
    if in_session(clock):
        print(f"REFUSED: {clock.astimezone(ET):%a %d %b %H:%M} ET is inside the trading day "
              f"(09:30 to 16:05). This report runs after the close, never in session; "
              "nothing was read or written.")
        return IN_SESSION_EXIT

    cfg = load_config()
    parquet = Path(args.parquet or cfg["parquet_dir"])
    sqlite_path = Path(args.sqlite or cfg["sqlite_path"])
    out_path = Path(args.out) if args.out else DEFAULT_OUT
    rule = rule_config()

    notes: list[str] = []
    try:
        entries, ledger_notes = read_drive_entries(sqlite_path, start=args.start, end=args.end)
    except (OSError, sqlite3.Error) as exc:
        print(f"NOTHING RECORDED: the ledger {sqlite_path} could not be read read-only "
              f"({type(exc).__name__}: {exc}).")
        return NOTHING_TO_RECORD_EXIT
    notes.extend(ledger_notes)
    if not entries:
        print("NOTHING RECORDED: the ledger holds no real opening-drive entry in range.\n"
              + "\n".join("  - " + n for n in notes))
        return NOTHING_TO_RECORD_EXIT
    if not book_dates_on_disk(parquet):
        print(f"NOTHING RECORDED: {parquet}/option_book has no date partitions; nothing is "
              "inferred from an absent book.")
        return NOTHING_TO_RECORD_EXIT

    iv_points = read_atm_iv_points(sqlite_path)
    daily = ca.daily_atm_iv(iv_points)

    new: list[dict[str, Any]] = []
    for day in sorted({e.market_date for e in entries}):
        todays = [e for e in entries if e.market_date == day]
        try:
            data = load_day(parquet, day, todays, rule)
            notes.extend(data.notes)
            if data.foreign_snapshots:
                notes.append(f"{day}: {data.foreign_snapshots} snapshot(s) of another source "
                             "were ignored, not merged")
            if data.unreadable_files:
                notes.append(f"{day}: {data.unreadable_files} unreadable book file(s) skipped")
            for e in todays:
                entry_iv = ca.entry_atm_iv(iv_points, e.fill_at)
                iv = ca.iv_ratio(entry_iv, day, daily)
                new.extend(ca.entry_records(e, data.chains.get(e.fill_at), data.series,
                                            config=rule, iv=iv))
        except Exception as exc:  # one bad session must not erase the others; say so
            notes.append(f"{day}: FAILED, no record written for this session "
                         f"({type(exc).__name__}: {exc})")
    existing, note = read_existing(out_path)
    if note:
        notes.append(note)
    records = merge_records(existing, new)
    if not records:
        print("NOTHING RECORDED: no session produced a record.\n"
              + "\n".join("  - " + n for n in notes))
        return NOTHING_TO_RECORD_EXIT
    summary = ca.summarise(records)
    payload = {
        "schema": ca.SCHEMA_VERSION, "generated_at": clock.astimezone(dt.UTC).isoformat(),
        "as_of_market_date": max(r["market_date"] for r in records),
        "venue": ca.VENUE, "source": ca.SOURCE, "price_basis": ca.PRICE_BASIS,
        "combo_execution": ca.COMBO_EXECUTION,
        "rule": {k: rule.get(k) for k in (
            "single_leg_delta_min", "single_leg_delta_max", "max_dte", "min_premium",
            "max_spread_fraction", "min_open_interest")},
        "control_budget_usd": ca.CONTROL_BUDGET_USD,
        "notes": notes, "summary": summary, "records": records,
    }
    write_atomically(out_path, payload)
    print(render_report(summary, notes, rule))
    print(f"\nwrote {len(records)} record(s) to {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
