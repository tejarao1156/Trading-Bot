"""The Kronos shadow watcher's own record: one JSON-lines file per Eastern market date.

Modeled 1:1 on ``tbot.storage.watch_log`` (the MACD/RSI shadow's own record), with its
own directory and its own, smaller set of row kinds, so a Kronos row and a MACD/RSI
row can never be confused and neither file is ever read as the other's.

**Writer / cycle.** ``tbot.research.kronos_watcher.KronosWatcher`` appends here once
per cycle it actually runs (``forecast`` and ``cycle`` rows), and later
(``grade`` rows) once a forecast's full horizon has actually closed and is on disk.
**Reader / visible.** Nothing in the live application reads this file today -- the
watcher is record-only and not yet wired into ``tbot.app`` (see
``src/tbot/research/kronos_watcher.py``'s own docstring for why). A future reader may
read it the same way ``tbot.web.macd_rsi_watch_view`` reads ``watch_log``'s files, but
that is a separate, later step. **Restart.** The day's file IS the state: a natural
key (``kind`` + ``key``) is remembered by reading the file back, so a restart or a
retried cycle writes nothing twice (``test_kronos_log_append_only_idempotent``).

``<data_dir>/kronos_watch/<SYMBOL>-<YYYY-MM-DD>.jsonl``: the date is the EASTERN
market date (CLAUDE.md section 1: "at 21:34 Eastern the UTC date is already
tomorrow"). It is never written into ``<data_dir>/bars/``, which belongs to the bar
book, and never into ``<data_dir>/macd_rsi_watch/``, which belongs to that watcher.

Append-only and torn-line tolerant: a line is written whole, after the previous one
ended in a newline; a torn last line (a killed process) is skipped on read and
counted, never a reason to stop. Every write is caught and counted in
``write_failures``: a full disk must not stop a cycle (CLAUDE.md section 6). A
``nan`` or an infinity is written as ``null``: unknown stays unknown, never zero
(CLAUDE.md section 2). Local disk is primary; nothing here is mirrored to Postgres.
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
    "KronosLog",
    "clean_symbol",
    "json_safe",
]

KINDS = ("cycle", "forecast", "grade")
"""Every kind of row a day file holds. Anything else is refused by
:meth:`KronosLog.append`. ``forecast``: one row per Kronos call (the input window's
bounds, the model/device/sampling parameters, the forecast's direction and percent
move). ``grade``: written only once every bar in the forecast's horizon has actually
closed and is on disk -- CLAUDE.md section 5: "reflections resolve only after the full
outcome window." ``cycle``: one row per watcher cycle that actually ran, recording
whether it was skipped and why; a cycle that did nothing is a row saying why, never a
silent gap."""

_DIR = "kronos_watch"


def clean_symbol(symbol: object) -> str | None:
    """The symbol as a file-name-safe upper-case token, or ``None``. Copied from
    ``watch_log.clean_symbol``: never build a path from anything but letters, digits
    and ``.`` / ``-``."""
    if not isinstance(symbol, str):
        return None
    s = symbol.strip().upper()
    if not s or len(s) > 8 or not all(ch.isalnum() or ch in ".-" for ch in s):
        return None
    return s


def json_safe(value: Any) -> Any:
    """``value`` with every NaN and infinity replaced by ``None``, at any depth; tuples
    become lists, datetimes become Eastern ISO strings. Unknown stays unknown."""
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


class KronosLog:
    """The recorder and its reader. One instance per process."""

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

    def _fail(self, message: str) -> None:
        self.write_failures += 1
        self.last_error = message
        log.warning("kronos watch log: %s", message)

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
            if isinstance(rec, dict) and rec.get("kind") in KINDS and "key" in rec:
                out.append(rec)
            else:
                torn += 1
        self.torn_lines = torn
        return out

    # ------------------------------------------------------------- writers
    def append(self, symbol: str, day: dt.date, kind: str, key: str,
              payload: Mapping[str, Any]) -> bool:
        """Write one row unless ``(kind, key)`` is already on disk. ``True`` when
        written, ``False`` on a refusal or a duplicate. Never raises.

        ``payload`` may not use the names ``kind``, ``key``, ``symbol`` or ``day``:
        they are the row's identity and are set here, after the payload.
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
