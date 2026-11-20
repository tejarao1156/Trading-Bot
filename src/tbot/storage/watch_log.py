"""The MACD/RSI watcher's own record: one JSON-lines file per symbol per Eastern market date.

**Writer / cycle.** ``tbot.shadow_learning.research.macd_rsi_watcher.MacdRsiWatcher`` appends here once per cycle
after the tick (the cycle record, the per-slot decision, the shadow signal / open / exit / grade
rows, the day's pre-market analysis) and replaces ``<SYMBOL>-latest.json`` with the newest reading.
**Reader / visible.** ``tbot.web.macd_rsi_watch_view`` reads the same files for
``GET /api/watch_macd_rsi`` and the dashboard's MACD/RSI tab. **Restart.** The files ARE the state:
the watcher rebuilds its pending signals, open shadow trades and counters from today's file, and a
row's natural key (``kind`` + ``key``) is remembered by reading the file back, so a restart or a
retried cycle writes nothing twice. **Degraded periods.** A cycle that did not ask the venue is a
``cycle`` row saying why (``skipped``); it is never an empty gap.

``<data_dir>/macd_rsi_watch/<SYMBOL>-<YYYY-MM-DD>.jsonl``: the date is the EASTERN market date
(at 21:34 Eastern the UTC date is already tomorrow). Each symbol is its own file, so one symbol's
rows can never be read as another's, and none of it is ever written into the bar files
(``<data_dir>/bars/``), which belong to the bar book. TSLA is the only symbol written since
20 Nov 2026 (N13); the SPY and QQQ files of earlier days stay on disk as history.

Append-only and torn-line tolerant: a line is written whole, after the previous one ended in a
newline; a torn last line (a killed process) is skipped on read and counted, never a reason to stop.
Every write is caught and counted in ``write_failures``: it runs inside a cycle that must not stop
for a full disk. A ``nan`` or an infinity is written as ``null``: unknown stays unknown, never zero.
Local disk is primary and nothing is mirrored to Postgres.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

__all__ = [
    "KINDS",
    "WatchLog",
    "clean_symbol",
    "json_safe",
]

KINDS = ("cycle", "bar", "shadow_signal", "shadow_open", "shadow_exit", "shadow_grade",
         "premarket")
"""Every kind of row a day file holds. Anything else is refused by :meth:`WatchLog.append`."""

_DIR = "macd_rsi_watch"


def clean_symbol(symbol: object) -> str | None:
    """The symbol as a file-name-safe upper-case token, or ``None``. Never builds a path from
    anything but letters, digits and ``.`` / ``-``: a symbol is attacker-shaped input on a GET."""
    if not isinstance(symbol, str):
        return None
    s = symbol.strip().upper()
    if not s or len(s) > 8 or not all(ch.isalnum() or ch in ".-" for ch in s):
        return None
    return s


def json_safe(value: Any) -> Any:
    """``value`` with every NaN and infinity replaced by ``None``, at any depth; tuples become
    lists, datetimes become Eastern ISO strings. Unknown stays unknown."""
    from tbot.market_calendar import ET

    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dt.datetime):
        return value.astimezone(ET).isoformat() if value.tzinfo else None
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, Mapping):
        return {str(k): json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(v) for v in value]
    return value


class WatchLog:
    """The recorder and its reader. One instance per process; the loop thread writes."""

    def __init__(self, data_dir: str | os.PathLike[str]) -> None:
        self.root = Path(data_dir) / _DIR
        self._lock = threading.Lock()
        self._keys: dict[Path, set[tuple[str, str]]] = {}
        self.torn_lines = 0
        self.write_failures = 0
        self.last_error: str | None = None

    # ----------------------------------------------------------- plumbing
    def path_for(self, symbol: str, day: dt.date) -> Path:
        sym = clean_symbol(symbol) or "UNKNOWN"
        return self.root / f"{sym}-{day.isoformat()}.jsonl"

    def latest_path(self, symbol: str) -> Path:
        return self.root / f"{clean_symbol(symbol) or 'UNKNOWN'}-latest.json"

    def _fail(self, message: str) -> None:
        self.write_failures += 1
        self.last_error = message
        log.warning("macd_rsi watch log: %s", message)

    def _read(self, path: Path) -> list[dict[str, Any]]:
        """Every parseable record in a file; a torn or foreign line is counted, not fatal."""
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
            if isinstance(rec, dict) and rec.get("kind") in KINDS and "key" in rec:
                out.append(rec)
            else:
                torn += 1
        self.torn_lines = torn
        return out

    # ------------------------------------------------------------- writers
    def append(self, symbol: str, day: dt.date, kind: str, key: str,
               payload: Mapping[str, Any]) -> bool:
        """Write one row unless ``(kind, key)`` is already on disk. ``True`` when written.

        ``payload`` may not use the names ``kind``, ``key``, ``symbol`` or ``day``: they are the
        row's identity. Never raises.
        """
        try:
            if kind not in KINDS or not isinstance(key, str) or not key:
                self._fail(f"refused a row of kind {kind!r}")
                return False
            sym = clean_symbol(symbol)
            if sym is None:
                self._fail(f"refused a row for symbol {symbol!r}")
                return False
            path = self.path_for(sym, day)
            rec = {**json_safe(dict(payload)), "kind": kind, "key": key, "symbol": sym,
                   "day": day.isoformat()}
            line = json.dumps(rec, separators=(",", ":"), allow_nan=False) + "\n"
            with self._lock:
                known = self._keys.get(path)
                if known is None:
                    known = {(r["kind"], str(r["key"])) for r in self._read(path)}
                    self._keys[path] = known
                if (kind, key) in known:
                    return False
                path.parent.mkdir(parents=True, exist_ok=True)
                with open(path, "ab") as fh:
                    if fh.tell() > 0:
                        with open(path, "rb") as probe:
                            probe.seek(-1, os.SEEK_END)
                            if probe.read(1) != b"\n":
                                fh.write(b"\n")          # isolate a torn last line
                    fh.write(line.encode("utf-8"))
                known.add((kind, key))
            return True
        except Exception as exc:                          # a cycle never raises
            self._fail(f"row not written: {type(exc).__name__}: {exc}")
            return False

    def write_latest(self, symbol: str, payload: Mapping[str, Any]) -> bool:
        """Replace ``<SYMBOL>-latest.json`` atomically (temp file, then rename). Never raises."""
        try:
            sym = clean_symbol(symbol)
            if sym is None:
                return False
            path = self.latest_path(sym)
            body = json.dumps(json_safe(dict(payload)), separators=(",", ":"), allow_nan=False)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(f".tmp{os.getpid()}")
            tmp.write_text(body, encoding="utf-8")
            os.replace(tmp, path)
            return True
        except Exception as exc:
            self._fail(f"latest not written: {type(exc).__name__}: {exc}")
            return False

    # ------------------------------------------------------------- readers
    def read_day(self, symbol: str, day: dt.date) -> list[dict[str, Any]]:
        """Every row of one symbol's Eastern date, in file order. Never raises."""
        try:
            sym = clean_symbol(symbol)
            if sym is None:
                return []
            with self._lock:
                return self._read(self.path_for(sym, day))
        except Exception as exc:
            self._fail(f"day not read: {type(exc).__name__}: {exc}")
            return []

    def read_latest(self, symbol: str) -> dict[str, Any] | None:
        """The newest reading, or ``None`` (missing, torn or not a JSON object). Never raises."""
        try:
            sym = clean_symbol(symbol)
            if sym is None:
                return None
            data = json.loads(self.latest_path(sym).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except (OSError, ValueError):
            return None
        except Exception as exc:
            self._fail(f"latest not read: {type(exc).__name__}: {exc}")
            return None
