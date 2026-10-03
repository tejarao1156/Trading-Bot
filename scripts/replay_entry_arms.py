#!/usr/bin/env python
"""The entry-arms replay: would waiting after the drive fires, and then buying, have paid?

An **analysis tool, off the trading path**. It reads the bot's own recorded Webull
option book (``parquet_dir``), the Webull one-minute bars book (for the official
open) and, read-only, the account's real drive entries in the ledger
(``sqlite_path``, opened ``mode=ro``, for calibration only). It builds no broker
client, reaches no network, places, cancels, amends and previews nothing, and
imports nothing from the trading adapters. Run it after the close:

    python scripts/replay_entry_arms.py
    python scripts/replay_entry_arms.py --parquet DIR --sqlite FILE --out FILE --start 2026-10-05

``docs/audit/research/next-paper-strategies.md`` sections 4.3, 5.2 and 5.3 are the
design (DRIVE-WAIT, as a read-only shadow); ``tbot.research.entry_arms`` holds the
logic and this file does the reading and writing. **Below 30 independent windows over
15 sessions this is a description, not a finding, and no result here is a
recommendation.** It writes ``~/.trading-bot/entry_arms.json`` and promotes nothing.

**Who runs it.** A person, by hand, once after the 16:05 ET close. It **refuses to
run in session** (09:30 to 16:05 ET on a trading day) and on a day that is not a
trading day: CLAUDE.md keeps market hours for research and the live bot's CPU, and
a weekend run could only repeat Friday's. ``--allow-non-trading-day`` lifts the second
refusal only (never the first). **Nothing schedules it**; the nightly runner's row for
it is a later group's, so until that lands there is no caller but a person.

**The four things.** Writer: this script, once after the close (its inputs are written
by the two recorders once per 60-second cycle). Reader: the file and the printed report;
the dashboard panel is a later group's. Across a restart: stateless, the JSON is a cache
rebuilt from the recorded book, and a date's rows are replaced by key, never duplicated.
Venue: Webull only; every row carries ``venue='webull'`` and ``source='webull_chain'``
and a snapshot of any other source is counted and ignored, never merged.

**The official open** is the open of the first ``09:30`` Webull bar in the recorded bars
book. Nothing else. The drive's own logged open exists only on the days it bought, which
would select the sample; a session with no such bar is excluded and counted, never given
an estimated open. ``--opens`` (a JSON map ``{"2026-10-05": 361.2}``) is the one escape: an
open from it is named as such and a verdict on a sample that leans on one is withheld.

**Exit codes.** 0 ran, at or above the floor, with a verdict given. 3 refused (in session
or not a trading day). 4 INSUFFICIENT: below the floor, or nothing recorded to replay. 5
verdict withheld: the replayed control does not reproduce the real orders, or the numbers
pass on a sample that uses an open that is not the bars book's. 6 the arm set or trigger
changed since the file was written, so output is not pooled: move the file aside, which is
a new trial.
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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.compute.opening_drive import drive_budget
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.research import cost_alternatives as ca
from tbot.research import entry_arms as ea
from tbot.research.option_book_replay import (
    book_dates_on_disk,
    iter_book_snapshots,
    load_ledger_round_trips,
)
from tbot.storage.bar_book import BarBook
from tbot.storage.option_book import load_option_book
from tbot.storage.roundtrips import RECORDED, order_details, tier_of

DEFAULT_OUT = Path.home() / ".trading-bot" / "entry_arms.json"

REFUSED_EXIT = 3
INSUFFICIENT_EXIT = 4
WITHHELD_EXIT = 5
REGISTRY_CHANGED_EXIT = 6

SESSION_GUARD_MIN = 5
"""The replay waits this long after the close: 16:05 ET."""

ACCOUNT_MAX_AGE_S = 900.0
"""How stale the buying-power reading may be at a real entry before calibration skips it.
The budget is 25% of a number; an old number is a different budget."""

DRIVE_STRATEGY = "opening_drive"

EXTRA_COLUMNS = ["source", "root", "open_interest", "iv", "gamma", "vega", "underlying_last",
                 "ingest_ts", "expiry", "strike"]
"""The selection and Greek fields ``BookQuote`` does not carry, and the snapshot clock."""

NEAR_THE_MONEY = 0.05
"""Rows within this fraction of the spot are all the mechanism's at-the-money volatility reads."""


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


def rule_config() -> dict[str, Any]:
    """The drive's configuration as shipped, with no environment overlaid.

    ``load_config({})`` is the defaults and nothing else, so the same trigger runs on
    every machine and every night, and a changed default changes the registry hash.
    """
    return dict(load_config({}))


# ------------------------------------------------------------------ the ledger
def _ro_connect(path: str | Path) -> sqlite3.Connection:
    """The ledger, read-only. A study must not be able to write what it measures."""
    uri = "file:" + urllib.parse.quote(str(Path(path).resolve())) + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


@dataclass(frozen=True, slots=True)
class RealEntry:
    """One real Webull opening-drive entry, for calibration only."""

    market_date: dt.date
    fill_at: dt.datetime
    symbol: str
    right: str
    limit: float | None


def read_real_entries(sqlite_path: str | Path) -> tuple[list[RealEntry], list[str]]:
    """The drive's real Webull entries and the limit each order was sent with, read-only.

    A round trip is a calibration entry only when its entry decision named the strategy
    ``opening_drive`` **and** both halves were executed at a real venue (the ``recorded``
    tier) and the entry at Webull. A simulated or mixed trip is counted in the notes and
    left out: the simulator fills at its own prices, so comparing a replayed ask with one
    would calibrate nothing.
    """
    notes: list[str] = []
    try:
        trips, _orphans = load_ledger_round_trips(sqlite_path)
    except (OSError, sqlite3.Error) as exc:
        return [], [f"the ledger {sqlite_path} could not be read read-only "
                    f"({type(exc).__name__}: {exc}); calibration is unverified"]
    limits: dict[str, dict] = {}
    try:
        con = _ro_connect(sqlite_path)
        try:
            limits = order_details(con)
        finally:
            con.close()
    except (OSError, sqlite3.Error) as exc:
        notes.append(f"order limits could not be read ({type(exc).__name__}); calibration "
                     "has no limit to compare with")
    out: list[RealEntry] = []
    skipped = 0
    for trip in trips:
        if (trip.why_bought or {}).get("strategy") != DRIVE_STRATEGY:
            continue
        if tier_of(trip) != RECORDED or (trip.entry_venue or "").lower() != ea.VENUE:
            skipped += 1
            continue
        try:
            root_len = len(trip.occ_symbol) - 15
            right = trip.occ_symbol[root_len + 6]
        except IndexError:
            continue
        raw = (limits.get(trip.entry_order_id or "") or {}).get("limit_price")
        try:
            limit = float(raw) if raw is not None else None
        except (TypeError, ValueError):
            limit = None
        out.append(RealEntry(market_date=market_date(trip.opened_at), fill_at=trip.opened_at,
                             symbol=trip.occ_symbol, right=right, limit=limit))
    if skipped:
        notes.append(f"{skipped} drive round trip(s) were not real {ea.VENUE} trips "
                     "(simulated, mixed or unknown tier) and are left out of calibration")
    out.sort(key=lambda e: e.fill_at)
    return out, notes


@dataclass(frozen=True, slots=True)
class AccountPoint:
    as_of: dt.datetime
    equity: float
    buying_power: float


def read_accounts(sqlite_path: str | Path) -> tuple[list[AccountPoint], list[str]]:
    """The account history, read-only, for the budget each real order really had.

    Calibration compares the replayed control with the order the drive placed, and the
    drive's per-contract budget was 25% of **buying power** at that moment (it falls while
    a position is open), not the fixed control budget the arms are paired at. An unreadable
    ledger gives ``[]`` and a note, never a guessed budget.
    """
    try:
        con = _ro_connect(sqlite_path)
    except (OSError, sqlite3.Error) as exc:
        return [], [f"account history could not be read ({type(exc).__name__}); calibration "
                    "has no budget to replay at"]
    out: list[AccountPoint] = []
    try:
        for as_of, equity, bp in con.execute(
                "select as_of, equity, buying_power from account_snapshot order by as_of"):
            try:
                stamp = dt.datetime.fromisoformat(as_of)
            except (TypeError, ValueError):
                continue
            if stamp.tzinfo is None or equity is None or bp is None:
                continue                       # a naive stamp is an error, not a guess
            out.append(AccountPoint(stamp.astimezone(dt.UTC), float(equity), float(bp)))
    except sqlite3.Error as exc:
        return [], [f"account history could not be read ({type(exc).__name__}); calibration "
                    "has no budget to replay at"]
    finally:
        con.close()
    return out, []


def entry_budget(accounts: Sequence[AccountPoint], when: dt.datetime,
                 cfg: Mapping[str, Any]) -> float | None:
    """What the drive could spend on one contract at ``when``: its share of R2's cap.

    The drive's own :func:`~tbot.compute.opening_drive.drive_budget` on the latest
    buying-power reading at or before ``when``, if that reading is recent. ``None`` when
    there is none: unknown is not the control budget.
    """
    best = None
    for point in accounts:
        if point.as_of <= when:
            best = point
        else:
            break
    if best is None or (when - best.as_of).total_seconds() > ACCOUNT_MAX_AGE_S:
        return None
    return drive_budget(dict(cfg), live_cap=float(cfg["max_position_fraction"]) * best.buying_power)


# ------------------------------------------------------------------ the opens
def load_opens_file(path: str | Path | None) -> tuple[dict[dt.date, float], list[str]]:
    """``{date: open}`` from a JSON map, and what was ignored and why."""
    if path is None:
        return {}, []
    problems: list[str] = []
    out: dict[dt.date, float] = {}
    try:
        raw = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        return {}, [f"opens file {path} unreadable ({type(exc).__name__}); ignored"]
    if not isinstance(raw, dict):
        return {}, [f"opens file {path} is not a JSON object; ignored"]
    for key, value in raw.items():
        try:
            day = dt.date.fromisoformat(str(key))
        except ValueError:
            problems.append(f"opens file: {key!r} is not an ISO date; ignored")
            continue
        try:
            px = float(value)
        except (TypeError, ValueError):
            px = float("nan")
        if not (px > 0 and px < float("inf")):
            problems.append(f"opens file: {key} has no usable open ({value!r}); ignored")
            continue
        out[day] = px
    return out, problems


# ------------------------------------------------------------------ one session
@dataclass(slots=True)
class SessionResult:
    day: dt.date
    status: str
    info: dict[str, Any] = field(default_factory=dict)
    fires: list[dict[str, Any]] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)
    table: dict[str, Any] = field(default_factory=dict)
    calibration: list[ea.CalibrationPair] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _session_frame(parquet: Path, day: dt.date):
    """The day's rows, only the columns the clock and the selection need."""
    return load_option_book(parquet, day, day, columns=EXTRA_COLUMNS)


def build_timeline(frame: Any, day: dt.date) -> tuple[ea.Timeline, dict[str, int]]:
    """One :class:`~tbot.research.entry_arms.SnapMeta` per webull snapshot, and what was left out.

    A snapshot of any other source is counted and ignored; a snapshot whose rows carry
    more than one source is refused whole (two providers disagreed about one day's volume
    by a factor of three); a snapshot with no ingest stamp cannot be placed on the clock
    and is counted, never given a guessed one.
    """
    counts = {"foreign": 0, "mixed": 0, "undated": 0}
    if frame is None or len(frame) == 0:
        return ea.Timeline(()), counts
    sources = frame.groupby("snapshot_key")["source"].nunique()
    mixed = set(sources[sources > 1].index)
    counts["mixed"] = len(mixed)
    web = frame[(frame["source"] == ea.SOURCE) & ~frame["snapshot_key"].isin(mixed)]
    others = frame[(frame["source"] != ea.SOURCE) & ~frame["snapshot_key"].isin(mixed)]
    counts["foreign"] = int(others["snapshot_key"].nunique())
    if len(web) == 0:
        return ea.Timeline(()), counts
    agg = web.groupby("snapshot_key", sort=False).agg(
        taken=("snapshot_ts", "min"), ingest=("ingest_ts", "max"),
        last=("underlying_last", "first"))
    ivs = _atm_ivs(web, day)
    metas = []
    for key, row in agg.iterrows():
        if row["ingest"] is None or row["ingest"] != row["ingest"] or row["taken"] != row["taken"]:
            counts["undated"] += 1
            continue
        taken = row["taken"].to_pydatetime()
        ingest = row["ingest"].to_pydatetime()
        if taken.tzinfo is None or ingest.tzinfo is None:
            counts["undated"] += 1
            continue
        metas.append(ea.SnapMeta(key=str(key), taken_at=taken, ingest_ts=ingest,
                                 underlying_last=row["last"], atm_iv=ivs.get(str(key))))
    return ea.Timeline(metas), counts


def _atm_ivs(web: Any, day: dt.date) -> dict[str, float | None]:
    """Each snapshot's at-the-money implied volatility, from the rows near the money."""
    sub = web[web["iv"].notna() & (web["iv"] > 0) & web["underlying_last"].notna()]
    sub = sub[(sub["strike"] - sub["underlying_last"]).abs() <= NEAR_THE_MONEY * sub["underlying_last"]]
    out: dict[str, float | None] = {}
    for key, g in sub.groupby("snapshot_key", sort=False):
        spot = g["underlying_last"].iloc[0]
        out[str(key)] = ea.atm_iv(zip(g["expiry"], g["strike"], g["iv"], strict=True), spot, day)
    return out


def _chains(parquet: Path, frame: Any, day: dt.date, keys: set[str]
            ) -> tuple[dict[str, ca.ChainView], list[str]]:
    """The chain of each wanted snapshot, rebuilt from the recorded rows.

    Parity is checked on the real rows every run against the RAW recorded row: the quote
    the drive's rule reads must be the quote that was recorded.
    """
    notes: list[str] = []
    out: dict[str, ca.ChainView] = {}
    if not keys:
        return out, notes
    web = frame[frame["snapshot_key"].isin(keys)]
    by_key = web.groupby("snapshot_key").indices
    skipped: list[tuple[dt.date, Path]] = []
    for snap in iter_book_snapshots(parquet, start=day, end=day, skipped=skipped):
        if snap.snapshot_key not in keys or snap.source != ea.SOURCE:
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


def _series(parquet: Path, day: dt.date, symbols: set[str]) -> dict[str, ca.LegSeries]:
    """The rows of the chosen contracts through the day, the volume pushed down to parquet."""
    if not symbols:
        return {}
    wanted = sorted(symbols)
    sub = load_option_book(parquet, day, day, columns=EXTRA_COLUMNS, occ_symbols=wanted)
    sub = sub[sub["source"] == ea.SOURCE]
    by_key = {(r["snapshot_key"], r["occ_symbol"]): r for r in sub.to_dict("records")}
    rows: dict[str, list[ca.Leg]] = {}
    for snap in iter_book_snapshots(parquet, symbols=wanted, start=day, end=day):
        if snap.source != ea.SOURCE:
            continue
        for occ, q in snap.quotes.items():
            rows.setdefault(occ, []).append(
                ca.leg_from_book(q, by_key.get((snap.snapshot_key, occ))))
    return {occ: ca.LegSeries(v) for occ, v in rows.items()}


def process_session(parquet: Path, day: dt.date, *, bars_records: Sequence[Mapping[str, Any]],
                    opens_file: Mapping[dt.date, float], real: Sequence[RealEntry],
                    cfg: Mapping[str, Any],
                    accounts: Sequence[AccountPoint] = ()) -> SessionResult:
    """Everything one session gives the entry arms. Never raises on a bad session's data."""
    result = SessionResult(day=day, status=ea.STATUS_NO_SNAPSHOTS)
    frame = _session_frame(parquet, day)
    timeline, counts = build_timeline(frame, day)
    result.info.update({"snapshots": len(timeline), "foreign_snapshots": counts["foreign"],
                        "mixed_snapshots": counts["mixed"], "undated_snapshots": counts["undated"]})
    if len(timeline) == 0:
        result.notes.append(f"{day}: no {ea.SOURCE} snapshot to replay")
        return result
    cont = ea.session_continuity(timeline, day)
    if cont is None:
        result.notes.append(f"{day}: not a trading session")
        return result
    result.info["continuity"] = {"recorded_minutes": cont.recorded_minutes,
                                 "expected_minutes": cont.expected_minutes,
                                 "fraction": cont.fraction}
    if not cont.ok:
        result.status = ea.STATUS_NOT_RECORDED
        result.notes.append(
            f"{day}: NOT RECORDED -- {cont.recorded_minutes} of {cont.expected_minutes} "
            f"minutes ({cont.fraction:.0%}) have a snapshot, under the {ea.CONTINUITY_FLOOR:.0%} "
            "floor; out of the session count and every denominator, never a day with no signal")
        return result
    reading = ea.official_open_from_bars(bars_records, day)
    open_px, open_source, open_note = reading.price, reading.source, reading.note
    if open_px is None and day in opens_file:
        open_px, open_source, open_note = opens_file[day], ea.OPEN_FROM_FILE, "--opens"
    result.info.update({"official_open": open_px, "open_source": open_source,
                        "open_note": open_note})
    if open_px is None:
        result.status = ea.STATUS_NO_OPEN
        result.notes.append(f"{day}: no official open ({open_note}); excluded, never estimated")
        return result

    fires = ea.detect_fires(timeline, open_px, cfg, day=day)
    todays = [e for e in real if e.market_date == day]

    wanted: set[str] = set()
    for f in fires:
        for arm in ea.ARMS:
            snap, _why = timeline.held(f.at + dt.timedelta(minutes=arm.delay_min))
            if snap is not None:
                wanted.add(snap.key)
    held_at_fill: dict[dt.datetime, ea.SnapMeta] = {}
    for e in todays:
        snap, _why = timeline.held(e.fill_at)
        if snap is not None:
            held_at_fill[e.fill_at] = snap
            wanted.add(snap.key)
    chains, chain_notes = _chains(parquet, frame, day, wanted)
    result.notes.extend(chain_notes)
    del frame

    def chain_at(snap: ea.SnapMeta) -> ca.ChainView | None:
        return chains.get(snap.key)

    decisions: dict[str, dict[str, ea.ArmDecision]] = {}
    symbols: set[str] = set()
    for f in fires:
        per: dict[str, ea.ArmDecision] = {}
        for arm in ea.ARMS:
            per[arm.name] = ea.decide_arm(f, arm, timeline, chain_at, cfg,
                                          control=per.get(ea.CONTROL_ARM))
            if per[arm.name].traded and per[arm.name].symbol:
                symbols.add(str(per[arm.name].symbol))
        decisions[f.key] = per
    series = _series(parquet, day, symbols)

    result.status = ea.STATUS_COMPUTED
    for f in fires:
        pricing = {name: ea.price_arm(d, series, timeline) for name, d in decisions[f.key].items()}
        result.records.extend(ea.arm_records(f, pricing, open_source=open_source or ""))
        snap = next((s for s in timeline.snaps if s.key == f.snapshot_key), None)
        path = ea.path_after(timeline, snap, f.direction) if snap is not None else {}
        result.fires.append(ea.fire_record(f, open_source=open_source or "", path=path))
    result.info["fires"] = len(fires)
    result.table = ea.control_table(timeline, cfg, day=day)

    for e in todays:
        snap = held_at_fill.get(e.fill_at)
        chain = chains.get(snap.key) if snap is not None else None
        budget = entry_budget(accounts, e.fill_at, cfg)
        if budget is None:
            result.notes.append(f"{day}: the real entry at {e.fill_at:%H:%M:%S} UTC has no recent "
                                "buying-power reading, so it is not used for calibration")
            continue
        real_leg = None if chain is None else chain.get(e.symbol)
        leg = None if chain is None else ca.pick_at_budget(
            chain, right=e.right, asof=day, budget=budget, config=cfg)
        result.calibration.append(ea.CalibrationPair(
            market_date=day, real_symbol=e.symbol, real_limit=e.limit,
            real_contract_ask=None if real_leg is None else real_leg.ask,
            pick_symbol=None if leg is None else leg.occ_symbol,
            pick_ask=None if leg is None else leg.ask))
    return result


# ------------------------------------------------------------------ the file
def read_existing(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """The payload already on disk, or ``None`` and a note if the file cannot be used."""
    if not path.exists():
        return None, None
    try:
        data = json.loads(path.read_text())
        if not isinstance(data, dict) or data.get("schema") != ea.SCHEMA_VERSION:
            got = data.get("schema") if isinstance(data, dict) else None
            return None, f"{path}: schema {got!r} is not {ea.SCHEMA_VERSION}; rebuilt"
        return data, None
    except (OSError, ValueError) as exc:
        return None, f"{path}: unreadable ({type(exc).__name__}); rebuilt from the book"


def write_atomically(path: Path, payload: Mapping[str, Any]) -> None:
    """Temp file in the same directory, flushed, then renamed over the target.

    A reader sees the old file or the new one, never half of either; a failure leaves
    the old file untouched and no temp file behind.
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


def merge(old: Mapping[str, Any] | None, results: Sequence[SessionResult]
          ) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]]]:
    """The old file with every recomputed date replaced by key. Idempotent.

    ``(sessions, fires, records)``. A date that was recomputed loses all of its old rows
    first, so a changed fire set cannot leave an orphan record behind.
    """
    sessions: dict[str, Any] = dict((old or {}).get("sessions") or {})
    fires = [f for f in (old or {}).get("fires") or []]
    records = [r for r in (old or {}).get("records") or []]
    redone = {r.day.isoformat() for r in results}
    fires = [f for f in fires if f.get("market_date") not in redone]
    records = [r for r in records if r.get("market_date") not in redone]
    for res in results:
        d = res.day.isoformat()
        sessions[d] = {"status": res.status, **res.info,
                       "control_table": res.table,
                       "calibration_pairs": [
                           {"market_date": p.market_date.isoformat(), "real_symbol": p.real_symbol,
                            "real_limit": p.real_limit, "real_contract_ask": p.real_contract_ask,
                            "pick_symbol": p.pick_symbol, "pick_ask": p.pick_ask}
                           for p in res.calibration],
                       "notes": res.notes}
        fires.extend(res.fires)
        records.extend(res.records)
    by_fire = {f["key"]: f for f in fires}
    by_record = {r["key"]: r for r in records}
    return (dict(sorted(sessions.items())), [by_fire[k] for k in sorted(by_fire)],
            [by_record[k] for k in sorted(by_record)])


def calibration_pairs(sessions: Mapping[str, Mapping[str, Any]]) -> list[ea.CalibrationPair]:
    out = []
    for s in sessions.values():
        for p in s.get("calibration_pairs") or []:
            out.append(ea.CalibrationPair(
                market_date=dt.date.fromisoformat(p["market_date"]), real_symbol=p["real_symbol"],
                real_limit=p.get("real_limit"), real_contract_ask=p.get("real_contract_ask"),
                pick_symbol=p.get("pick_symbol"), pick_ask=p.get("pick_ask")))
    return out


# ------------------------------------------------------------------ the report
def _money(v: float | None) -> str:
    return "n/a" if v is None else f"{'-' if v < 0 else '+'}${abs(v):,.2f}"


def _cell_line(s: Mapping[str, Any]) -> list[str]:
    head = (f"  {s['label']:<22} windows {s['windows']:>3} (floor {s['floor_windows']}) over "
            f"{s['sessions']} session(s) (floor {s['floor_sessions']}); pairs {s['pairs']}; "
            f"better {s['better']} / worse {s['worse']}")
    if s["insufficient"]:
        head += "  INSUFFICIENT: mean and interval withheld"
        lines = [head]
    else:
        lo, hi = s["interval_usd"]
        h1, h2 = s["halves_usd"]
        lines = [head,
                 f"      paired mean {_money(s['mean_usd'])}  95% session-bootstrap interval "
                 f"[{_money(lo)}, {_money(hi)}]  positive on {s['positive_session_share']:.0%} "
                 f"of sessions  halves {_money(h1)} / {_money(h2)}  SHADOW confidence "
                 f"{'n/a' if s['shadow_confidence'] is None else format(s['shadow_confidence'], '.2f')} "
                 "(replayed quotes, not money confidence)"]
    ex = ", ".join(f"{k} {v}" for k, v in s["excluded"].items() if v)
    if ex:
        lines.append(f"      left out (never valued at zero): {ex}")
    return lines


def render_report(payload: Mapping[str, Any]) -> str:
    summary = payload["summary"]
    sessions = payload["sessions"]
    lines = [
        "ENTRY ARMS (DRIVE-WAIT shadow). An analysis tool: it places, cancels, amends and "
        "previews no order and nothing here trades.",
        f"provenance: recorded {ea.SOURCE} rows only (venue {ea.VENUE}); other sources are "
        "counted and never merged. Prices are quoted prices: buy the ask, sell the bid, "
        f"${ca.FEE_BUY_USD:.2f} + ${ca.FEE_SELL_USD:.2f} fees; S1 adds one snapshot of delay "
        "on each leg and is the judge.",
        f"registry {payload['registry_hash']}: arms "
        + ", ".join(f"{a['name']}(+{a['delay_min']}m)" for a in payload["protocol"]["arms"])
        + f"; holds {payload['protocol']['holds_min']} min; control budget "
          f"${ca.CONTROL_BUDGET_USD:.0f}; flatten {payload['protocol']['flatten_before_close_min']:g} "
          "min before the close. A changed arm, hold or trigger is a new trial.",
        "SHADOW: every figure is a replay of recorded quotes, never a real-venue fill, and never "
        "merged into the money-confidence banner.",
        "BELOW THE FLOOR THIS IS A DESCRIPTION, NOT A FINDING, AND NO RESULT HERE IS A "
        "RECOMMENDATION. Replays are quotes, not fills; the live exit ladder is not replayed.",
        "",
        "SESSIONS"]
    for d, s in sessions.items():
        cont = s.get("continuity") or {}
        lines.append(
            f"  {d}  {s['status']:<20} recorded "
            + (f"{cont['recorded_minutes']}/{cont['expected_minutes']} min" if cont else "n/a")
            + f"  open {s.get('official_open')} ({s.get('open_source')})  fires {s.get('fires', 0)}"
            + (f"  foreign {s['foreign_snapshots']}" if s.get("foreign_snapshots") else ""))
    lines += ["", f"PAIRED CELLS (arm less the control, same fire, same hold); trial cells counted: "
                  f"{summary['trial_cells']}"]
    for cell in ea.CELLS:
        for pricing in ea.PRICING:
            lines.extend(_cell_line(summary["cells"][f"{cell.arm}|{cell.hold_min}|{pricing}"]))
    cal = summary["calibration"]
    lines += ["", f"CALIBRATION: {cal['status']} -- {cal['reason']}"]
    lines += ["", *ea.mechanism_lines(summary["mechanism"])]
    lines += ["", ea.PROMOTION_RULE, ""]
    v = summary["verdict"]
    lines.append(f"VERDICT: {v['status']} -- {v['reason']}")
    if payload.get("notes"):
        lines += ["", "Notes:"] + ["  - " + n for n in payload["notes"]]
    return "\n".join(lines)


# --------------------------------------------------------------------- main
def _date_arg(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def main(argv: list[str] | None = None, *, now: dt.datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--parquet", default=None, help="parquet_dir holding option_book/ (default: config)")
    ap.add_argument("--sqlite", default=None, help="the ledger, opened read-only (default: config)")
    ap.add_argument("--data-dir", default=None, help="data_dir holding bars/ (default: config)")
    ap.add_argument("--out", default=None, help=f"the JSON to write (default: {DEFAULT_OUT})")
    ap.add_argument("--opens", default=None,
                    help='JSON map {"YYYY-MM-DD": official open}, used only where the bars book has none')
    ap.add_argument("--start", type=_date_arg, default=None, help="first Eastern date")
    ap.add_argument("--end", type=_date_arg, default=None, help="last Eastern date")
    ap.add_argument("--recompute", action="store_true",
                    help="recompute dates already computed (default: only new or unfinished dates)")
    ap.add_argument("--allow-non-trading-day", action="store_true",
                    help="lift the non-trading-day refusal (never the in-session one)")
    args = ap.parse_args(argv)

    clock = now or dt.datetime.now(dt.UTC)
    why = refusal(clock, allow_non_trading_day=args.allow_non_trading_day)
    if why:
        print(f"REFUSED: {why}. This replay runs after the close on a trading day; nothing was "
              "read or written.")
        return REFUSED_EXIT

    cfg_all = load_config()
    parquet = Path(args.parquet or cfg_all["parquet_dir"])
    sqlite_path = Path(args.sqlite or cfg_all["sqlite_path"])
    data_dir = Path(args.data_dir or cfg_all["data_dir"])
    out_path = Path(args.out) if args.out else DEFAULT_OUT
    rule = rule_config()
    rhash = ea.registry_hash(rule)

    days = [d for d in book_dates_on_disk(parquet)
            if (not args.start or d >= args.start) and (not args.end or d <= args.end)
            and is_trading_day(d)]
    if not days:
        print(f"NO FINDING: {parquet}/option_book holds no trading-day partition in range, so "
              "nothing can be replayed. Nothing is inferred from an absent book.")
        return INSUFFICIENT_EXIT

    notes: list[str] = []
    existing, note = read_existing(out_path)
    if note:
        notes.append(note)
    if existing is not None and existing.get("registry_hash") != rhash:
        print(f"REFUSED: {out_path} was written under registry {existing.get('registry_hash')} "
              f"and this run's arm set and trigger are registry {rhash}. A changed delay, "
              "hold or threshold is a new trial and never pools with earlier output; move the "
              "file aside to start the new one. Nothing was written.")
        return REGISTRY_CHANGED_EXIT

    old_sessions = (existing or {}).get("sessions") or {}
    todo = [d for d in days if args.recompute
            or (old_sessions.get(d.isoformat()) or {}).get("status") != ea.STATUS_COMPUTED]
    opens_file, problems = load_opens_file(args.opens)
    notes.extend(problems)
    real, ledger_notes = read_real_entries(sqlite_path)
    notes.extend(ledger_notes)
    accounts, account_notes = read_accounts(sqlite_path)
    if real:
        notes.extend(account_notes)

    book = BarBook(data_dir)
    results: list[SessionResult] = []
    for day in todo:
        try:
            res = process_session(parquet, day, bars_records=book.records(ea.BARS_SOURCE, [day]),
                                  opens_file=opens_file, real=real, cfg=rule, accounts=accounts)
        except Exception as exc:  # one bad session must not erase the others; say so
            res = SessionResult(day=day, status=ea.STATUS_UNLOADABLE,
                                notes=[f"{day}: FAILED ({type(exc).__name__}: {exc}); excluded"])
        notes.extend(res.notes)
        results.append(res)

    sessions, fires, records = merge(existing, results)
    summary = ea.build_summary(
        records, calibration=ea.calibration_check(calibration_pairs(sessions)),
        sessions=sessions, fires=fires,
        tables=[s.get("control_table") or {} for s in sessions.values()
                if s.get("status") == ea.STATUS_COMPUTED])
    payload = {
        "schema": ea.SCHEMA_VERSION, "generated_at": clock.astimezone(dt.UTC).isoformat(),
        "as_of_market_date": max(sessions) if sessions else None,
        "registry_hash": rhash, "protocol": ea.protocol(rule), "venue": ea.VENUE,
        "source": ea.SOURCE, "price_basis": ea.PRICE_BASIS,
        "sessions": sessions, "fires": fires, "records": records,
        "notes": notes, "summary": summary}
    write_atomically(out_path, payload)
    print(render_report(payload))
    print(f"\nwrote {len(records)} record(s) and {len(fires)} fire(s) to {out_path}")

    status = summary["verdict"]["status"]
    if status == "INSUFFICIENT":
        print(f"\nVERDICT: INSUFFICIENT against a floor of {ea.FLOOR_WINDOWS} independent windows "
              f"over {ea.FLOOR_SESSIONS} sessions. Refusing to conclude is the correct outcome at "
              "this sample size; this run measured the pipeline, not an edge.")
        return INSUFFICIENT_EXIT
    if status == "withheld":
        print("\nVERDICT: WITHHELD. The numbers are printed above and no verdict is given on them.")
        return WITHHELD_EXIT
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
