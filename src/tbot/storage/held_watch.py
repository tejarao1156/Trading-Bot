"""The held-position watch's own record: one row per tick, on local disk.

HELD-WATCH-A (``docs/held-watch.md``). While a lot is held, the idle gap between cycles is spent
reading the held contracts and TSLA's print every few seconds. Until this file there was no record
of any of it, and the dataset it produces is the one nothing else has: ``option_book`` stores one
row per cycle, so the bid, the ask, the sizes and the venue's stamp of a held contract at five
seconds, from fill to exit, existed nowhere. The later group that lets the engine act on a tick has
to be replayed at THIS cadence before it may sell anything, and the 30-window floor of CLAUDE.md
section 5 is about four weeks of sessions away at the rate this accrues; every session this is not
written is a session the evidence cannot use.

**One JSONL file per Eastern market date**, ``data_dir/held_watch/<YYYY-MM-DD>.jsonl``. The date
is the Eastern one: at 21:34 Eastern the UTC date is already tomorrow. One line per tick, because a
tick is one request and its rows are one observation of one instant:

* ``ts`` / ``ts_ms`` -- when the option request was dispatched (the wall clock, aware), the
  natural key;
* ``contracts`` -- every symbol that was asked, in the order asked: ``bid``, ``ask``, ``bid_size``,
  ``ask_size``, the venue's own ``quote_time``, ``stamp`` (``stamped``, ``unstamped`` or
  ``future``), ``quote_age_s`` (received minus the venue's stamp; ``null`` unless stamped),
  ``mark`` (the mid, ``null`` for a gap) and ``mark_gap`` (why there is no mark). A symbol the
  venue did not answer is present with every field ``null``: "asked and nothing came back" is a
  fact and must not read as "not asked";
* ``spot`` -- TSLA's print and its venue stamp, ``null`` when none was read;
* ``requests`` / ``window`` -- the option and stock requests sent, the shared option window's count
  after the tick, its cap, the scan's own request count the reservation used, the watch's share and
  its own count: the cadence and the budget can be audited from the file alone;
* ``skipped`` -- the reason an option request was not sent, or ``null``; ``stock_skipped`` the
  same for TSLA's print.

**Unknown stays unknown.** A field the venue did not publish is ``null`` and a non-finite number is
written as ``null``, never as zero: a size of zero is a statement about a book, and an absent one is
not.

**Idempotent** on the natural key ``(kind, ts_ms)``, remembered across restarts by reading the
file back on first touch of a day: nothing held in memory is relied on, and a restart that re-asks
or a retry that re-records writes nothing twice. **Append-only and torn-line tolerant** (a killed
process leaves at most one torn last line, which is isolated by a newline and counted, never a
reason to stop). **Never raises**: every write is caught, logged and counted in ``write_failures``;
this runs inside a loop that must not stop for a full disk.

Local disk is primary and nothing is mirrored to Postgres. Nothing the engine, the risk rules or
the proposer reads comes from this file: it is a record, and ``test_nothing_in_the_trading_path_
reads_the_held_watch_record`` fails the build if that changes.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import threading
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = ["HeldWatchRecorder", "tick_row"]

_VERSION = 1


def _require_aware(ts: dt.datetime, what: str) -> dt.datetime:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts


def _iso(ts: dt.datetime | None, what: str = "timestamp") -> str | None:
    if ts is None:
        return None
    return _require_aware(ts, what).astimezone(ET).isoformat()


def _num(x: Any) -> float | None:
    """A number for the file: ``None`` for anything that is not a finite number."""
    if x is None or isinstance(x, bool):
        return None
    try:
        f = float(x)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _int(x: Any) -> int | None:
    n = _num(x)
    return None if n is None else int(n)


def _ts_ms(ts: dt.datetime) -> int:
    return round(_require_aware(ts, "ts").timestamp() * 1000.0)


def tick_row(*, ts: dt.datetime, mode: str, symbols: Sequence[str],
             contracts: Mapping[str, Mapping[str, Any]],
             spot: Mapping[str, Any] | None, option_requests: int, stock_requests: int,
             window_used: int | None, window_cap: int | None, k_last: int | None,
             share: int | None, watch_in_window: int | None, skipped: str | None,
             latency_ms: float | None, interval_s: float | None = None,
             stock_skipped: str | None = None) -> dict[str, Any]:
    """One tick as a row. Pure: no clock, no file. Raises ``ValueError`` for a naive ``ts``.

    ``contracts`` maps an OCC symbol to whatever of ``bid``, ``ask``, ``bid_size``,
    ``ask_size``, ``quote_time`` (aware) and ``mark`` the venue answered with; a symbol in
    ``symbols`` with no entry is written with every field ``null``.
    """
    _require_aware(ts, "ts")
    rows = []
    for occ in symbols:
        c = contracts.get(occ) or {}
        rows.append({
            "occ": occ,
            "bid": _num(c.get("bid")), "ask": _num(c.get("ask")),
            "bid_size": _num(c.get("bid_size")), "ask_size": _num(c.get("ask_size")),
            "quote_time": _iso(c.get("quote_time"), "quote_time"),
            "stamp": None if c.get("stamp") is None else str(c.get("stamp")),
            "quote_age_s": _num(c.get("quote_age_s")),
            "mark": _num(c.get("mark")),
            "mark_gap": None if c.get("mark_gap") is None else str(c.get("mark_gap"))[:200],
        })
    spot_row = None
    if spot:
        spot_row = {"price": _num(spot.get("price")), "bid": _num(spot.get("bid")),
                    "ask": _num(spot.get("ask")),
                    "quote_time": _iso(spot.get("quote_time"), "spot quote_time")}
    return {
        "kind": "tick", "v": _VERSION,
        "ts": _iso(ts), "ts_ms": _ts_ms(ts),
        "mode": str(mode),
        "interval_s": _num(interval_s),
        "symbols": [str(s) for s in symbols],
        "contracts": rows,
        "spot": spot_row,
        "requests": {"option": int(option_requests), "stock": int(stock_requests)},
        "window": {"used": _int(window_used), "cap": _int(window_cap),
                   "k_last": _int(k_last), "share": _int(share),
                   "watch_in_window": _int(watch_in_window)},
        "skipped": None if skipped is None else str(skipped)[:300],
        "stock_skipped": None if stock_skipped is None else str(stock_skipped)[:300],
        "latency_ms": _num(latency_ms),
    }


class HeldWatchRecorder:
    """The recorder. One instance per process; the loop thread writes."""

    def __init__(self, data_dir: str | os.PathLike[str]) -> None:
        self.root = Path(data_dir) / "held_watch"
        self._lock = threading.Lock()
        self._keys: dict[Path, set[int]] = {}
        self._torn: dict[Path, int] = {}
        self.write_failures = 0
        self.last_error: str | None = None

    @property
    def torn_lines(self) -> int:
        """Unparseable lines seen in the files read so far (latest read of each)."""
        return sum(self._torn.values())

    def path_for(self, day: dt.date) -> Path:
        return self.root / f"{day.isoformat()}.jsonl"

    def _fail(self, message: str) -> None:
        self.write_failures += 1
        self.last_error = message
        log.warning("held watch record: %s", message)

    def _read(self, path: Path) -> list[dict[str, Any]] | None:
        """Every parseable tick row in a file; a torn or foreign line is counted. ``None`` when
        the file exists and cannot be read: idempotency cannot be verified, which is not the
        same as "no rows" and must not be treated as it."""
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return []
        except OSError as exc:
            self._fail(f"cannot read {path.name}: {exc}")
            return None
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
            if isinstance(rec, dict) and rec.get("kind") == "tick" and "ts_ms" in rec:
                out.append(rec)
            else:
                torn += 1
        self._torn[path] = torn
        return out

    def record_tick(self, **kwargs: Any) -> bool:
        """Write one tick row (see :func:`tick_row` for the arguments) unless its natural key is
        already on disk. ``True`` when a line was written. Never raises."""
        try:
            row = tick_row(**kwargs)
            day = dt.datetime.fromtimestamp(row["ts_ms"] / 1000.0, dt.UTC).astimezone(ET).date()
            path = self.path_for(day)
            key = int(row["ts_ms"])
            with self._lock:
                known = self._keys.get(path)
                if known is None:
                    existing = self._read(path)
                    if existing is None:
                        return False          # cannot verify idempotency: write nothing
                    known = {int(r["ts_ms"]) for r in existing
                             if isinstance(r.get("ts_ms"), int | float)}
                    self._keys[path] = known
                if key in known:
                    return False
                line = json.dumps(row, separators=(",", ":"), allow_nan=False) + "\n"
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
        except Exception as exc:                      # a cycle never raises
            self._fail(f"tick not recorded: {type(exc).__name__}: {exc}")
            return False

    def ticks(self, day: dt.date) -> list[dict[str, Any]]:
        """Every tick recorded for an Eastern market date, oldest first (a research read)."""
        with self._lock:
            rows = self._read(self.path_for(day)) or []
            return sorted(rows, key=lambda r: r["ts_ms"])
