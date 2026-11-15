"""The writer and the reader of ``trade_postmortem``.

**Built and not yet called (pending PM-2).** Nothing in ``Application`` calls
:func:`settle_postmortems` and no endpoint serves :func:`read_postmortems` yet;
until PM-2 wires the stage and the page, this is a component with tests and no
caller, which CLAUDE.md says is not a feature.

**What it does.** For each closed round trip that has no row, it asks the
recorded option book what the market looked like at each fill and writes ONE row
with a definitive answer: ``complete``, ``partial`` or ``unavailable`` with the
reason. A trip it cannot answer *yet* (the book has not caught up) writes
nothing and is retried; a trip it can never answer is written ``unavailable``
with the reason, so nobody asks again.

**Never rewritten.** ``INSERT ... ON CONFLICT(trip_key, method_version) DO
NOTHING``: a rerun inserts nothing, and a complete row is never replaced by a
later, degraded one (a restart on a day whose book file went missing).

**Display only.** The row is read by the dashboard and by nothing that trades.
It reads the ledger and a Parquet book, writes one display table, and touches no
order path.

**Who is asked, and from which book.** Only a ``recorded`` trip (both halves at
one real venue) is explained, and only from that venue's own recorded book
(``webull`` -> ``webull_chain``). A delayed Cboe/Nasdaq book is not the state of
the market at a fill and sources are never blended; those trips are written
``unavailable`` with the sources that day named.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import sqlite3
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.chain import parse_occ_symbol
from tbot.learning.money_confidence import UNATTRIBUTED, strategy_of
from tbot.learning.postmortem import (
    BOOK_SOURCE_FOR_VENUE,
    METHOD_VERSION,
    PARTIAL,
    UNAVAILABLE,
    BookRow,
    Fill,
    PostMortem,
    entry_conditions,
    explain,
    pick_snapshot,
    trip_keys,
)
from tbot.market_calendar import session_for
from tbot.storage.db import cycle_seconds, utcnow_iso, write_lock
from tbot.storage.option_book import DIR_NAME, load_option_book
from tbot.storage.roundtrips import (
    RECORDED,
    RoundTrip,
    _meta_by_order,
    read_round_trips,
    tier_of,
)
from tbot.storage.trades import TOUCH_GAP_CYCLES

log = logging.getLogger(__name__)

__all__ = ["RETRY_AFTER_S", "PostmortemSettlement", "read_postmortems", "settle_postmortems"]

RETRY_AFTER_S = 300.0
"""When a trip the book had not caught up with is asked again."""

BOOK_COLUMNS = ["occ_symbol", "snapshot_ts", "quoted_at", "ingest_ts", "bid", "ask", "mid",
                "iv", "delta", "gamma", "theta", "vega", "underlying_last", "source",
                "iv_known", "vega_known"]
"""The 16 columns the post-mortem reads; ``snapshot_key`` and ``recorded_at`` are
added by the loader for its de-duplication. ``gamma`` (RAW-GREEKS-DAILY-REVIEW,
9 Nov 2026) was already recorded on every row by ``tbot.storage.option_book`` --
nothing wrote it here until now, because nothing read it."""

MAX_EXAMINED_FACTOR = 3
"""A run looks at no more than ``max_trips`` x this many trips. A trip waiting on
the book or on an unreadable file is looked at and left, and without a bound two
of them at the head of the list would starve every trip behind them."""

SESSION_OVER_MARGIN_CYCLES = TOUCH_GAP_CYCLES
"""After the close the recorder may still be finishing its last cycle. The session
counts as over this many cycles after the exchange's close."""


@dataclass(frozen=True)
class PostmortemSettlement:
    """What one run did. Returned, never raised."""

    examined: int = 0
    inserted: int = 0
    complete: int = 0
    partial: int = 0
    unavailable: int = 0
    waiting: int = 0
    """Trips left unwritten because the book has not caught up with the exit."""
    deferred: int = 0
    """Trips left unwritten because the book could not be read (a file was
    skipped, or the read failed): not definitive, asked again."""
    errors: int = 0
    reasons: dict[str, int] = field(default_factory=dict)
    reason: str | None = None
    """Why the run did nothing at all, when it did nothing."""
    retry_at: dt.datetime | None = None
    """When to ask again, set when anything is waiting or deferred."""

    def describe(self) -> str:
        if self.reason:
            return f"post-mortem: nothing done ({self.reason})"
        return (f"post-mortem: {self.inserted} written ({self.complete} complete, "
                f"{self.partial} partial, {self.unavailable} unavailable), "
                f"{self.waiting} waiting for the book, {self.deferred} deferred, "
                f"{self.errors} errors")


# ------------------------------------------------------------------ helpers
def _flag(value: Any) -> bool | None:
    """A nullable boolean as it was recorded; NULL stays unknown, never False."""
    if value is None:
        return None
    try:
        if math.isnan(value):
            return None
    except TypeError:
        pass
    return bool(value)


def _clean(value: Any) -> float | None:
    if value is None:
        return None
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _aware_stamp(value: Any) -> dt.datetime | None:
    """A pandas timestamp as an aware datetime, or None (NaT, naive)."""
    if value is None:
        return None
    try:
        if value != value:                      # NaT
            return None
        stamp = value.to_pydatetime() if hasattr(value, "to_pydatetime") else value
    except (AttributeError, ValueError):
        return None
    if not isinstance(stamp, dt.datetime) or stamp.tzinfo is None:
        return None
    return stamp


def _rows_of(frame: Any, source: str) -> list[BookRow]:
    """The book rows of one source as :class:`BookRow`. A row that cannot say when
    its quote was true is left out: its age is unknown, and unknown is not usable."""
    if frame is None or not len(frame):
        return []
    out: list[BookRow] = []
    for r in frame[frame["source"] == source].itertuples(index=False):
        quoted = _aware_stamp(r.quoted_at)
        snap = _aware_stamp(r.snapshot_ts)
        if quoted is None or snap is None:
            continue
        out.append(BookRow(
            occ_symbol=r.occ_symbol, snapshot_ts=snap, quoted_at=quoted,
            ingest_ts=_aware_stamp(r.ingest_ts),
            bid=_clean(r.bid), ask=_clean(r.ask), mid=_clean(r.mid), iv=_clean(r.iv),
            delta=_clean(r.delta), gamma=_clean(r.gamma), theta=_clean(r.theta),
            vega=_clean(r.vega),
            underlying_last=_clean(r.underlying_last), source=str(r.source),
            iv_known=_flag(r.iv_known), vega_known=_flag(r.vega_known)))
    return out


def _sources(*frames: Any) -> list[str]:
    seen: set[str] = set()
    for frame in frames:
        if frame is not None and len(frame):
            seen.update(str(s) for s in frame["source"].dropna().unique())
    return sorted(seen)


def _load_day(root: Path, day: dt.date, occ: str) -> tuple[Any, list[str]]:
    """``(frame, skipped_files)`` for one contract on one Eastern day.

    ``frame`` is None when the recorder wrote nothing that day (no directory),
    which is a different fact from a day with no row for the contract.
    """
    if not (root / DIR_NAME / f"date={day.isoformat()}").is_dir():
        return None, []
    frame = load_option_book(root, start=day, end=day, columns=BOOK_COLUMNS,
                             occ_symbols=[occ])
    return frame, list(frame.attrs.get("skipped_files") or [])


def _session_over(day: dt.date, now: dt.datetime) -> bool:
    """Has the recorder finished writing ``day``? From the exchange calendar."""
    if market_date(now) != day:
        return market_date(now) > day
    session = session_for(day)
    if session is None:
        return True
    margin = dt.timedelta(seconds=SESSION_OVER_MARGIN_CYCLES * cycle_seconds())
    return now >= session.close + margin


# ------------------------------------------------------------------ the writer
def settle_postmortems(conn: sqlite3.Connection, *, parquet_dir: str | Path | None,
                       now: dt.datetime, max_trips: int = 2,
                       enabled: bool = True) -> PostmortemSettlement:
    """Explain the closed round trips that have no row yet, oldest first.

    At most ``max_trips`` rows are written per call (the trading loop must not
    wait on this), and the run is bounded in what it looks at. ``now`` must be
    aware. ``enabled`` is the switch PM-2 passes from config: off, nothing is
    read and nothing is written. Never raises; returns what it did.
    """
    if not enabled:
        return PostmortemSettlement(reason="trade_postmortem_enabled is off")
    try:
        return _settle(conn, parquet_dir=parquet_dir, now=now, max_trips=max_trips)
    except Exception:
        log.exception("post-mortem settlement failed")
        return PostmortemSettlement(errors=1, reason="the settlement raised; see the log")


def _settle(conn: sqlite3.Connection, *, parquet_dir: str | Path | None,
            now: dt.datetime, max_trips: int) -> PostmortemSettlement:
    if now.tzinfo is None:
        raise ValueError("now is a naive datetime: a timestamp is timezone-aware or it is an error")
    if not parquet_dir or not Path(parquet_dir).is_dir():
        return PostmortemSettlement(reason="no recorded option book belongs to this ledger")
    root = Path(parquet_dir)
    read = read_round_trips(conn)
    if read is None:
        return PostmortemSettlement(reason="the trade ledger could not be read")
    trips = read[0]
    keys = trip_keys(trips)
    with write_lock():
        have = {r[0] for r in conn.execute(
            "SELECT trip_key FROM trade_postmortem WHERE method_version = ?",
            (METHOD_VERSION,))}
    todo = [(t, k) for t, k in zip(trips, keys, strict=True) if k not in have]
    if not todo:
        return PostmortemSettlement(reason="every closed trip already has a post-mortem")
    metas = _meta_by_order(conn)
    ceiling = TOUCH_GAP_CYCLES * cycle_seconds()

    examined = inserted = waiting = deferred = errors = 0
    counts: Counter[str] = Counter()
    reasons: Counter[str] = Counter()
    for trip, key in todo:
        if inserted >= max_trips or examined >= max_trips * MAX_EXAMINED_FACTOR:
            break
        examined += 1
        try:
            verdict = _answer(trip, root=root, now=now, ceiling=ceiling,
                              entry_meta=metas.get(trip.entry_order_id or "", {}))
        except Exception:
            log.exception("post-mortem of %s failed; left for the next run", key)
            errors += 1
            continue
        if verdict == "waiting":
            waiting += 1
            continue
        if verdict == "deferred":
            deferred += 1
            continue
        pm, why, source, conditions = verdict
        row = _row(trip, key, pm=pm, why=why, source=source, conditions=conditions)
        written = _insert_row(conn, row)
        inserted += written
        status = row["status"]
        counts[status] += written
        reasons[status + (": " + why[0].split(" (")[0] if why else "")] += 1
    retry = now + dt.timedelta(seconds=RETRY_AFTER_S) if (waiting or deferred) else None
    return PostmortemSettlement(
        examined=examined, inserted=inserted, complete=counts["complete"],
        partial=counts[PARTIAL], unavailable=counts[UNAVAILABLE], waiting=waiting,
        deferred=deferred, errors=errors, reasons=dict(reasons), retry_at=retry)


def _answer(trip: RoundTrip, *, root: Path, now: dt.datetime, ceiling: float,
            entry_meta: dict) -> Any:
    """``"waiting"``, ``"deferred"`` or ``(pm | None, why, source, conditions)``.

    ``pm`` is None when nothing was computed (the reason is in ``why``).
    """
    if tier_of(trip) != RECORDED:
        return None, ["tier_not_recorded"], None, None
    venue = trip.entry_venue if trip.entry_venue == trip.exit_venue else None
    source = BOOK_SOURCE_FOR_VENUE.get((venue or "").lower())
    if source is None:
        return None, ["no_recorded_book_for_venue"], None, None
    if trip.opened_at.tzinfo is None or trip.closed_at.tzinfo is None:
        return None, ["naive_fill_timestamp_in_the_ledger"], None, None

    open_day, close_day = trip.opened_on, trip.closed_on
    occ = trip.occ_symbol
    try:
        entry_frame, skipped_a = _load_day(root, open_day, occ)
        exit_frame, skipped_b = ((entry_frame, skipped_a) if close_day == open_day
                                 else _load_day(root, close_day, occ))
    except Exception as exc:
        log.warning("the recorded book for %s could not be read (%s: %s); left for later",
                    occ, type(exc).__name__, exc)
        return "deferred"
    if skipped_a or skipped_b:
        # A book with an unreadable file says nothing, which is not the same as a
        # book saying there is nothing: not definitive, so not recorded.
        log.warning("the recorded book for %s has unreadable files; left for later", occ)
        return "deferred"

    rows_e = _rows_of(entry_frame, source)
    rows_x = rows_e if exit_frame is entry_frame else _rows_of(exit_frame, source)
    later = any(r.quoted_at > trip.closed_at for r in rows_x)
    over = _session_over(close_day, now)
    if not later and not over:
        # The cycle's own snapshot is written after the tick returns. Asking now
        # would pick the previous minute's and call it the state at the fill.
        return "waiting"

    srcs = ", ".join(_sources(entry_frame, exit_frame)) or "none"
    if entry_frame is None or exit_frame is None:
        return None, ["no_recorded_book_that_day"], None, None
    if not rows_e or not rows_x:
        return None, [f"no_{source}_row_at_or_before_the_fill (sources that day: {srcs})"], None, None
    if not later:
        ends = max(r.quoted_at for r in rows_x).isoformat()
        return None, [f"the book ends at {ends}, before the exit"], None, None

    e = pick_snapshot(rows_e, occ, trip.opened_at)
    x = pick_snapshot(rows_x, occ, trip.closed_at)
    if e is None or x is None:
        return None, [f"no_{source}_row_at_or_before_the_fill (sources that day: {srcs})"], None, None
    pm = explain(quantity=trip.quantity,
                 entry=Fill(trip.entry_price, trip.entry_fees, trip.opened_at),
                 exit=Fill(trip.exit_price, trip.exit_fees, trip.closed_at),
                 e=e, x=x, max_gap_s=ceiling)
    conditions = None
    if pm.status != UNAVAILABLE:
        try:
            expiry = parse_occ_symbol(occ)[1]
        except ValueError:
            expiry = None
        conditions = entry_conditions(
            meta=entry_meta, e=e,
            spot_path=[(r.snapshot_ts, r.underlying_last) for r in rows_e
                       if r.underlying_last is not None],
            iv_path=[(r.snapshot_ts, r.iv) for r in rows_e if r.iv is not None],
            expiry=expiry)
    return pm, list(pm.why), source, conditions


def _insert_row(conn: sqlite3.Connection, row: dict[str, Any]) -> int:
    """Write one row, once. Returns 1 if it was written and 0 if the trip already had one.

    ``DO NOTHING`` and not ``DO UPDATE``: a row is a definitive answer, and a later
    run (a restart on a day whose book file went missing) must not replace a
    complete one with a degraded one. The natural key is what makes a retry, a
    restart and two racing writers insert exactly once.
    """
    with write_lock():
        cur = conn.execute(
            f"INSERT INTO trade_postmortem ({','.join(row)}) "
            f"VALUES ({','.join('?' * len(row))}) "
            "ON CONFLICT(trip_key, method_version) DO NOTHING", list(row.values()))
    return max(cur.rowcount, 0)


def _iso(value: dt.datetime | None) -> str | None:
    return value.astimezone(dt.UTC).isoformat() if value is not None else None


def _row(trip: RoundTrip, key: str, *, pm: PostMortem | None, why: list[str],
         source: str | None, conditions: dict | None) -> dict[str, Any]:
    venue = trip.entry_venue if trip.entry_venue == trip.exit_venue else None
    strategy = strategy_of(trip)
    status = pm.status if pm is not None else UNAVAILABLE
    row: dict[str, Any] = {
        "trip_key": key, "method_version": METHOD_VERSION,
        "entry_order_id": trip.entry_order_id or "unknown",
        "exit_order_id": trip.exit_order_id or "unknown",
        "occ_symbol": trip.occ_symbol, "quantity": trip.quantity, "venue": venue,
        "strategy": None if strategy == UNATTRIBUTED else strategy,
        "market_date": trip.closed_on.isoformat(),
        "opened_at": _iso(trip.opened_at), "closed_at": _iso(trip.closed_at),
        "status": status, "why": json.dumps(why) if why else None,
        "book_source": (pm.book_source if pm is not None and status != UNAVAILABLE else None),
        "gross": pm.gross if pm is not None else trip.gross,
        "fees": trip.fees, "net": trip.net,
        "computed_at": utcnow_iso(),
    }
    if pm is not None and status != UNAVAILABLE:
        row.update(
            entry_snapshot_ts=_iso(pm.entry_snapshot_ts), entry_quoted_at=_iso(pm.entry_quoted_at),
            entry_gap_s=pm.entry_gap_s, exit_snapshot_ts=_iso(pm.exit_snapshot_ts),
            exit_quoted_at=_iso(pm.exit_quoted_at), exit_gap_s=pm.exit_gap_s,
            move_usd=pm.move_usd, volatility_usd=pm.volatility_usd, decay_usd=pm.decay_usd,
            spread_usd=pm.spread_usd, venue_fill_usd=pm.venue_fill_usd,
            unexplained_usd=pm.unexplained_usd, identity_error=pm.identity_error,
            spot_in=pm.spot_in, spot_out=pm.spot_out, iv_in=pm.iv_in, iv_out=pm.iv_out,
            delta_in=pm.delta_in, gamma_in=pm.gamma_in, theta_in=pm.theta_in,
            vega_in=pm.vega_in,
            mid_in=pm.mid_in, mid_out=pm.mid_out, elapsed_book_s=pm.elapsed_book_s)
    if conditions is not None:
        merged = dict(conditions)
        merged["hold_minutes"] = round(trip.held_minutes, 1)
        merged["exit_reason"] = (trip.why_sold or {}).get("reason")
        merged["exit_detail"] = (trip.why_sold or {}).get("detail")
        row["conditions_json"] = json.dumps(merged, allow_nan=False, default=str)
    return row


# ------------------------------------------------------------------ the reader
def read_postmortems(ro_conn: sqlite3.Connection,
                     keys: Iterable[str] | None = None) -> dict[str, dict] | None:
    """The stored post-mortems of the current method version, by ``trip_key``.

    ``None`` means the table could not be read, which is different from ``{}``
    (read, and nothing computed yet): a caller that collapses the two tells the
    reader "none computed" about a failure. ``keys`` restricts the read.
    """
    wanted = None if keys is None else sorted(set(keys))
    try:
        with write_lock():
            if wanted is None:
                cur = ro_conn.execute(
                    "SELECT * FROM trade_postmortem WHERE method_version = ?",
                    (METHOD_VERSION,))
                names = [d[0] for d in cur.description]
                fetched = [tuple(r) for r in cur.fetchall()]
            else:
                fetched, names = [], []
                for i in range(0, len(wanted), 400):
                    chunk = wanted[i:i + 400]
                    cur = ro_conn.execute(
                        "SELECT * FROM trade_postmortem WHERE method_version = ? "
                        f"AND trip_key IN ({','.join('?' * len(chunk))})",
                        (METHOD_VERSION, *chunk))
                    names = [d[0] for d in cur.description]
                    fetched.extend(tuple(r) for r in cur.fetchall())
    except sqlite3.Error as exc:
        log.warning("could not read the trade post-mortems: %s", exc)
        return None
    out: dict[str, dict] = {}
    for values in fetched:
        row = dict(zip(names, values, strict=True))
        row["why"] = _loads(row.get("why"), [])
        row["conditions"] = _loads(row.pop("conditions_json", None), None)
        out[row["trip_key"]] = row
    return out


def _loads(text: Any, default: Any) -> Any:
    if not text:
        return default
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        return default
