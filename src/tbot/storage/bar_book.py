"""The intraday price bars, written to disk instead of thrown away.

The Opening Drive and the chart regime decide on intraday bars, and until this
file existed no bar they ever read was recorded: a replay could not say what the
bot had seen, and a restart lost the session's tape, so the chart went silent
for the hour it took to rebuild it. This is that record. It also takes over the
five-minute half of G-S5 item 5 (design section 6); the daily half stays with
G-S5.

**One JSONL file per Eastern market date per source**, under
``data_dir/bars/<source>-<YYYY-MM-DD>.jsonl``. The date is the *Eastern* one:
at 21:34 Eastern the UTC date is already tomorrow. A source is a file, so tiers
are never blended: Webull's rows and a vendor's rows for the same minute live
in different files and can only be compared, never merged.

What is written (every line carries ``kind``):

* ``version`` -- a 1-minute bar as fetched, when its content differs from every
  version already held. ``first_seen`` is the ``requested_at`` of the fetch.
* ``final`` -- written once, at the first cycle at which that version was served
  as final: ``final_at`` is that cycle's clock, ``confirmed_by`` the request
  that confirmed it. Version identity is content-hashed, so a re-confirmation
  writes no version line, and without this line the moment of finality would
  never reach the disk. **``first_seen`` is not an availability time.**
* ``aggregate`` -- a served 3-, 5- or 10-minute bar, ``derived_from`` ``1m``,
  with ``served_at`` the first cycle that served it.
* ``bar`` -- a vendor's own closed bar (the shadow comparison rows). Never
  merged with Webull's.
* ``serve`` -- one line per cycle: which bars each interval held, what was
  withheld, and whether a request was made. The measurements are computed from
  these lines, not guessed.

**Closed bars only.** A bar whose minute has not ended at the clock it is
recorded at is not written: a forming bar recorded as closed is the same-bar
fill in another costume.

**Idempotent** on a deterministic natural key, remembered across restarts by
reading the file back. A retried cycle, or a restart that re-serves the same
content, writes nothing; a revised bar writes a new version, which gets its own
``final`` line when it is served. The endpoint and declared delay are part of
the key, so identical prices from two endpoints are two rows rather than one row
with the wrong provenance.

**Append-only, torn-line tolerant.** A line is written whole, and only after the
previous one ended in a newline; a torn last line (a killed process) is skipped
on load and counted, never a reason to stop loading.

**Never raises.** Every write is caught, logged and counted in
``write_failures``. It runs inside a cycle that must not stop for a full disk.

**Point-in-time reads.** ``load_bars(..., as_of=)`` returns for each ``bar_ts``
the newest version whose ``final_at`` is at or before ``as_of`` (an aggregate:
``served_at``). A version that was only ever held is never returned to a
trading consumer. ``load_versions`` returns every version, held ones included,
for the measurement script; it is never wired to a trading consumer.

Local disk is primary and nothing is mirrored to Postgres. Unknown stays
unknown: a ``nan`` field is written as ``null`` and read back as ``nan``, never
as zero.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import math
import os
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for

log = logging.getLogger(__name__)

__all__ = [
    "BarBook",
    "RecordedVersion",
    "content_hash",
    "session_dates",
]

_NAN = math.nan
_MAX_LOOKBACK_DAYS = 60


# --------------------------------------------------------------- primitives
def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts


def _iso(ts: dt.datetime, what: str = "timestamp") -> str:
    return _require_aware(ts, what).astimezone(ET).isoformat()


def _from_iso(text: str) -> dt.datetime:
    ts = dt.datetime.fromisoformat(text)
    if ts.tzinfo is None:
        raise ValueError("stored timestamp has no zone")
    return ts.astimezone(ET)


def _num(x: Any) -> float | None:
    """A number for the file: ``None`` for anything that is not finite."""
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _unnum(x: Any) -> float:
    return _NAN if x is None else float(x)


def _minutes_of(interval: str) -> int:
    label = (interval or "").strip().lower()
    if len(label) < 2 or label[-1] != "m" or not label[:-1].isdigit():
        raise ValueError(f"not a minute interval: {interval!r}")
    return int(label[:-1])


def content_hash(bar: Bar) -> str:
    """A short digest of a bar's OHLCV, ``nan`` spelt out.

    Volume and every price are part of it: a bar revised after it was first seen
    hashes differently, which is how a revision is told from a re-confirmation.
    """
    parts = ["nan" if _num(v) is None else repr(float(v))
             for v in (bar.open, bar.high, bar.low, bar.close, bar.volume)]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:16]


def session_dates(as_of: dt.datetime, sessions: int, *,
                  lookup=session_for) -> list[dt.date]:
    """The Eastern dates of the last ``sessions`` sessions visible at ``as_of``.

    A session is visible from its open, so a clock before today's bell counts
    yesterday's session and not today's. Oldest first. Calendar-driven, never a
    weekday guess.
    """
    _require_aware(as_of, "as_of")
    local = as_of.astimezone(ET)
    out: list[dt.date] = []
    day = local.date()
    for _ in range(_MAX_LOOKBACK_DAYS):
        if len(out) >= sessions:
            break
        session = lookup(day)
        if session is not None and (day < local.date() or local >= session.open):
            out.append(day)
        day -= dt.timedelta(days=1)
    return sorted(out)


@dataclass(frozen=True, slots=True)
class RecordedVersion:
    """One recorded version of a 1-minute bar, with what the file says of it."""

    symbol: str
    source: str
    endpoint: str | None
    delay_minutes: float | None
    bar: Bar
    content_hash: str
    first_seen: dt.datetime
    final_at: dt.datetime | None = None
    confirmed_by: dt.datetime | None = None


def _bar_fields(bar: Bar) -> dict[str, Any]:
    return {"o": _num(bar.open), "h": _num(bar.high), "l": _num(bar.low),
            "c": _num(bar.close), "v": _num(bar.volume)}


def _bar_from(rec: Mapping[str, Any]) -> Bar:
    return Bar(ts=_from_iso(rec["bar_ts"]), open=_unnum(rec.get("o")),
               high=_unnum(rec.get("h")), low=_unnum(rec.get("l")),
               close=_unnum(rec.get("c")), volume=_unnum(rec.get("v")))


class BarBook:
    """The recorder. One instance per process; the loop thread writes."""

    def __init__(self, data_dir: str | os.PathLike[str]) -> None:
        self.root = Path(data_dir) / "bars"
        self._lock = threading.Lock()
        self._keys: dict[Path, set[tuple]] = {}
        self._torn: dict[Path, int] = {}
        self._bad_rows = 0
        self.write_failures = 0
        self.last_error: str | None = None

    @property
    def torn_lines(self) -> int:
        """Unparseable lines seen in the files read so far (latest read of each)."""
        return sum(self._torn.values()) + self._bad_rows

    # ------------------------------------------------------------- plumbing
    def path_for(self, source: str, day: dt.date) -> Path:
        safe = "".join(ch for ch in source if ch.isalnum() or ch in "-_") or "unknown"
        return self.root / f"{safe}-{day.isoformat()}.jsonl"

    def _read(self, path: Path) -> list[dict[str, Any]]:
        """Every parseable record in a file; a torn or foreign line is counted."""
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            self._fail(f"cannot read {path.name}: {exc}")
            return []
        out: list[dict[str, Any]] = []
        torn = 0
        for line in raw.decode("utf-8", errors="replace").split("\n"):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                torn += 1
                continue
            if isinstance(rec, dict) and "kind" in rec:
                out.append(rec)
            else:
                torn += 1
        self._torn[path] = torn
        return out

    @staticmethod
    def _key(rec: Mapping[str, Any]) -> tuple | None:
        kind = rec.get("kind")
        if kind == "serve":
            return ("serve", rec.get("source"), rec.get("cycle_at"))
        if kind in ("version", "final", "aggregate", "bar"):
            return (kind, rec.get("symbol"), rec.get("interval"), rec.get("source"),
                    rec.get("endpoint"), rec.get("delay_minutes"),
                    rec.get("bar_ts"), rec.get("content_hash"))
        return None

    def _fail(self, message: str) -> None:
        self.write_failures += 1
        self.last_error = message
        log.warning("bar book: %s", message)

    def _append(self, source: str, day: dt.date, rec: dict[str, Any]) -> bool:
        """Write one record unless its natural key is already on disk."""
        path = self.path_for(source, day)
        key = self._key(rec)
        with self._lock:
            known = self._keys.get(path)
            if known is None:
                known = set()
                for old in self._read(path):
                    k = self._key(old)
                    if k is not None:
                        known.add(k)
                self._keys[path] = known
            if key in known:
                return False
            line = json.dumps(rec, separators=(",", ":"), allow_nan=False) + "\n"
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "ab") as fh:
                if fh.tell() > 0:
                    with open(path, "rb") as probe:
                        probe.seek(-1, os.SEEK_END)
                        if probe.read(1) != b"\n":
                            fh.write(b"\n")     # isolate a torn last line
                fh.write(line.encode("utf-8"))
            known.add(key)
            return True

    # -------------------------------------------------------------- writers
    def record_versions(self, *, symbol: str, source: str, endpoint: str | None,
                        delay_minutes: float | None, bars: Iterable[Bar],
                        first_seen: dt.datetime, at: dt.datetime) -> int:
        """Record the 1-minute versions a fetch returned. Returns lines written.

        A bar whose minute had not ended at ``at`` is skipped: closed bars only.
        """
        n = 0
        try:
            _require_aware(first_seen, "first_seen")
            _require_aware(at, "at")
            step = dt.timedelta(minutes=1)
            for b in bars:
                try:
                    if b.ts + step > at or not math.isfinite(b.close):
                        continue
                    rec = {"kind": "version", "symbol": symbol, "interval": "1m",
                           "source": source, "endpoint": endpoint,
                           "delay_minutes": _num(delay_minutes),
                           "bar_ts": _iso(b.ts, "bar_ts"), **_bar_fields(b),
                           "content_hash": content_hash(b),
                           "first_seen": _iso(first_seen)}
                    if self._append(source, b.ts.astimezone(ET).date(), rec):
                        n += 1
                except Exception as exc:                  # one bad row, not the batch
                    self._fail(f"version not recorded: {exc}")
        except Exception as exc:
            self._fail(f"versions not recorded: {exc}")
        return n

    def record_final(self, *, symbol: str, source: str, endpoint: str | None,
                     delay_minutes: float | None, bar: Bar,
                     final_at: dt.datetime, confirmed_by: dt.datetime) -> bool:
        """Record the first cycle at which this version was served as final."""
        try:
            rec = {"kind": "final", "symbol": symbol, "interval": "1m",
                   "source": source, "endpoint": endpoint,
                   "delay_minutes": _num(delay_minutes),
                   "bar_ts": _iso(bar.ts, "bar_ts"),
                   "content_hash": content_hash(bar),
                   "final_at": _iso(final_at, "final_at"),
                   "confirmed_by": _iso(confirmed_by, "confirmed_by")}
            return self._append(source, bar.ts.astimezone(ET).date(), rec)
        except Exception as exc:
            self._fail(f"final not recorded: {exc}")
            return False

    def record_aggregates(self, *, symbol: str, interval: str, source: str,
                          endpoint: str | None, delay_minutes: float | None,
                          bars: Iterable[Bar], served_at: dt.datetime) -> int:
        """Record served 3-, 5- or 10-minute bars. Returns lines written."""
        n = 0
        try:
            m = _minutes_of(interval)
            _require_aware(served_at, "served_at")
            span = dt.timedelta(minutes=m)
            for b in bars:
                try:
                    if b.ts + span > served_at:
                        continue                      # still forming: not a bar yet
                    rec = {"kind": "aggregate", "symbol": symbol,
                           "interval": interval, "source": source,
                           "endpoint": endpoint, "derived_from": "1m", "n": m,
                           "delay_minutes": _num(delay_minutes),
                           "bar_ts": _iso(b.ts, "bar_ts"), **_bar_fields(b),
                           "content_hash": content_hash(b),
                           "served_at": _iso(served_at)}
                    if self._append(source, b.ts.astimezone(ET).date(), rec):
                        n += 1
                except Exception as exc:
                    self._fail(f"aggregate not recorded: {exc}")
        except Exception as exc:
            self._fail(f"aggregates not recorded: {exc}")
        return n

    def record_closed_bars(self, *, symbol: str, interval: str, source: str,
                           bars: Iterable[Bar], at: dt.datetime,
                           endpoint: str | None = None,
                           delay_minutes: float | None = None) -> int:
        """Record a vendor's own bars, closed by the clock ``at`` and no others.

        For the shadow comparison (stockanalysis 5-minute bars against Webull's
        built ones). Its own source, its own file: never merged with Webull's.
        """
        n = 0
        try:
            m = _minutes_of(interval)
            _require_aware(at, "at")
            span = dt.timedelta(minutes=m)
            for b in bars:
                try:
                    if b.ts + span > at or not math.isfinite(b.close):
                        continue
                    rec = {"kind": "bar", "symbol": symbol, "interval": interval,
                           "source": source, "endpoint": endpoint,
                           "delay_minutes": _num(delay_minutes),
                           "bar_ts": _iso(b.ts, "bar_ts"), **_bar_fields(b),
                           "content_hash": content_hash(b),
                           "served_at": _iso(at)}
                    if self._append(source, b.ts.astimezone(ET).date(), rec):
                        n += 1
                except Exception as exc:
                    self._fail(f"bar not recorded: {exc}")
        except Exception as exc:
            self._fail(f"bars not recorded: {exc}")
        return n

    def record_serve(self, *, source: str, cycle_at: dt.datetime,
                     intervals: Mapping[str, Mapping[str, Any]],
                     request: Mapping[str, Any] | None = None) -> bool:
        """One line per cycle: what each interval held, and what was asked."""
        try:
            per: dict[str, Any] = {}
            for name, info in intervals.items():
                newest = info.get("newest_final_ts")
                per[name] = {
                    "newest_final_ts": None if newest is None else _iso(newest),
                    "count": int(info.get("count", 0)),
                    "withheld": int(info.get("withheld", 0)),
                }
            req: dict[str, Any] = {}
            for k, v in (request or {}).items():
                req[k] = _iso(v) if isinstance(v, dt.datetime) else v
            rec = {"kind": "serve", "source": source,
                   "cycle_at": _iso(cycle_at, "cycle_at"),
                   "intervals": per, "request": req}
            return self._append(source, cycle_at.astimezone(ET).date(), rec)
        except Exception as exc:
            self._fail(f"serve line not recorded: {exc}")
            return False

    # -------------------------------------------------------------- readers
    def records(self, source: str, days: Iterable[dt.date]) -> list[dict[str, Any]]:
        """Every parseable record for ``source`` on ``days``, in file order."""
        out: list[dict[str, Any]] = []
        for day in days:
            out.extend(self._read(self.path_for(source, day)))
        return out

    def _versions(self, symbol: str, source: str,
                  days: Iterable[dt.date]) -> list[RecordedVersion]:
        recs = self.records(source, days)
        finals: dict[tuple, dict[str, Any]] = {}
        for r in recs:
            if r.get("kind") == "final" and r.get("symbol") == symbol:
                k = (r.get("endpoint"), r.get("delay_minutes"),
                     r.get("bar_ts"), r.get("content_hash"))
                prior = finals.get(k)
                if prior is None or r.get("final_at", "") < prior.get("final_at", ""):
                    finals[k] = r          # the first cycle it was served
        out: list[RecordedVersion] = []
        for r in recs:
            if r.get("kind") != "version" or r.get("symbol") != symbol:
                continue
            try:
                fin = finals.get((r.get("endpoint"), r.get("delay_minutes"),
                                  r.get("bar_ts"), r.get("content_hash")))
                delay = r.get("delay_minutes")
                out.append(RecordedVersion(
                    symbol=symbol, source=source, endpoint=r.get("endpoint"),
                    delay_minutes=None if delay is None else float(delay),
                    bar=_bar_from(r), content_hash=r["content_hash"],
                    first_seen=_from_iso(r["first_seen"]),
                    final_at=_from_iso(fin["final_at"]) if fin else None,
                    confirmed_by=_from_iso(fin["confirmed_by"]) if fin else None))
            except (KeyError, ValueError, TypeError):
                self._bad_rows += 1
        return out

    def load_versions(self, symbol: str, source: str, *, as_of: dt.datetime,
                      sessions: int) -> list[RecordedVersion]:
        """Every version seen by ``as_of``, held ones included. Measurement only.

        Never wire this to a trading consumer: a held version was not available
        to anyone, and this returns it anyway. ``final_at`` is the file's own
        value, unfiltered, because the measurement asks whether a version was
        ever served.
        """
        days = session_dates(as_of, sessions)
        return sorted((v for v in self._versions(symbol, source, days)
                       if v.first_seen <= as_of),
                      key=lambda v: (v.bar.ts, v.first_seen))

    def load_seed(self, symbol: str, source: str, *, as_of: dt.datetime,
                  sessions: int) -> list[RecordedVersion]:
        """What a restarting book reloads: finalised versions as final, the rest held.

        A ``final_at`` after ``as_of`` is masked to ``None`` -- that version was
        not yet final at the clock the book restarts at. For the book's boot
        seed only.
        """
        out = []
        for v in self.load_versions(symbol, source, as_of=as_of, sessions=sessions):
            if v.final_at is not None and v.final_at > as_of:
                v = RecordedVersion(v.symbol, v.source, v.endpoint, v.delay_minutes,
                                    v.bar, v.content_hash, v.first_seen, None, None)
            out.append(v)
        return out

    def load_bars(self, symbol: str, interval: str, source: str, *,
                  as_of: dt.datetime, sessions: int) -> list[Bar]:
        """The bars a consumer could have had at ``as_of``, oldest first.

        For ``1m``: per ``bar_ts`` the newest version whose ``final_at <=
        as_of``. A version only ever held is never returned. For an aggregate
        (or a vendor's closed bar): the newest line whose ``served_at <=
        as_of``.

        A revision is the one place this is optimistic: if a served minute was
        later replaced by content still being confirmed, live withheld it while
        this still returns the copy that had been served. Never earlier than
        live, but not identical to it either.
        """
        _require_aware(as_of, "as_of")
        days = session_dates(as_of, sessions)
        if interval == "1m":
            best: dict[dt.datetime, RecordedVersion] = {}
            for v in self._versions(symbol, source, days):
                if v.final_at is None or v.final_at > as_of:
                    continue
                cur = best.get(v.bar.ts)
                if cur is None or v.first_seen > cur.first_seen:
                    best[v.bar.ts] = v
            return [best[k].bar for k in sorted(best)]
        newest: dict[dt.datetime, tuple[dt.datetime, Bar]] = {}
        for r in self.records(source, days):
            if r.get("kind") not in ("aggregate", "bar"):
                continue
            if r.get("symbol") != symbol or r.get("interval") != interval:
                continue
            try:
                served = _from_iso(r["served_at"])
                if served > as_of:
                    continue
                bar = _bar_from(r)
            except (KeyError, ValueError, TypeError):
                continue
            cur = newest.get(bar.ts)
            if cur is None or served >= cur[0]:
                newest[bar.ts] = (served, bar)
        return [newest[k][1] for k in sorted(newest)]
