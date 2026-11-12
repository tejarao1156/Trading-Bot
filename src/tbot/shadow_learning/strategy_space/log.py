"""The strategy space's durable fire log: which signals were bought, and how many today.

One small JSON file (``<data_dir>/strategy_space/fires.json``), written atomically (a temporary file and
a rename, as ``tbot.shadow_learning.storage.macd_rsi_log.MacdRsiLog`` is), because this state gates an order and an
in-memory counter is reset by exactly the event it exists to survive.

**Writer / cycle.** ``tbot.app._note_strategy_space`` (group G3b), called from the ledger hook
``_on_order`` whenever an entry order carrying ``meta.strategy_space`` fills, calls :meth:`note_fill`.
**Reader / visible.** ``live.py``'s intents stage reads :meth:`fires_on` (the day's cap, passed to
``selector.pick``) and :meth:`has_taken` (a signal bought once is never bought again), and the page's
selector block shows the count. **Restart.** Everything is on disk. An unreadable file counts as spent:
:meth:`fires_on` returns ``selector.UNCOUNTABLE``, a number no cap reaches, and :meth:`has_taken`
answers yes, with the reason in :attr:`unreadable_reason`. Reading damage as "nothing bought yet" costs
a duplicate order; reading it as "already bought" costs one observation (the opening drive's rule, and
the MACD/RSI log's).

A fire is one SIGNAL taken, keyed by :func:`signal_key`, so an order filled in two pieces is one fire and
the same fill noted twice (a restart replaying the ledger) is one fire. The day it counts on is the
market's (Eastern) date of the fill, never the UTC date: at 21:34 Eastern the UTC date is tomorrow.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date as _market_date
from tbot.market_calendar import ET
from tbot.shadow_learning.strategy_space.selector import UNCOUNTABLE
from tbot.shadow_learning.strategy_space.types import Fire, Side

log = logging.getLogger(__name__)

__all__ = ["StrategySpaceLog", "signal_key"]

SCHEMA = 1


def signal_key(fire: Fire) -> str:
    """``"<strategy_id>|<side>|<bar_end isoformat>"`` (docs/strategy-space.md section 13).

    The identity of a signal: the same bar of the same strategy and side is the same signal, whatever
    its strength or note. A naive ``bar_end`` is an error, not a guess at a zone.

    The bar end is spelled in the market's zone (Eastern), whatever zone it arrives in: one instant has
    many spellings, a key is a string, and ``has_taken`` must not miss a signal that was bought because a
    caller handed it the same bar in UTC. The signal library stamps every bar in Eastern, so for it this
    is exactly ``bar_end.isoformat()``, the contract's own text; the shadow book spells its key in UTC for
    the same reason (``shadow._key``).
    """
    if fire.bar_end.tzinfo is None or fire.bar_end.utcoffset() is None:
        raise ValueError("a signal's bar end must be timezone-aware")
    return f"{fire.strategy_id}|{fire.side}|{fire.bar_end.astimezone(ET).isoformat()}"


def _utc_text(ts: dt.datetime) -> str:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None or ts.utcoffset() is None:
        raise ValueError("a fill time must be timezone-aware")
    return ts.astimezone(dt.UTC).isoformat()


class StrategySpaceLog:
    """Fires taken per Eastern day and the signals already bought. See the module docstring."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = None if path is None else Path(path)
        self._fills: dict[str, dict[str, Any]] = {}
        self._lock = threading.Lock()
        self.readable = True
        self.unreadable_reason: str | None = None
        """Why the file could not be read, or ``None`` while it can. Shown, never cleared by a write."""
        self.write_failed = False
        """The last attempt to persist failed: a restart before the next success could re-take a signal."""
        if self.path is not None:
            self._load()

    # ------------------------------------------------------------------ durability
    def _unreadable(self, why: str) -> None:
        log.error("strategy-space fire log unreadable; no strategy-space order is allowed "
                  "rather than risking a duplicate: %s", why)
        self._fills, self.readable, self.unreadable_reason = {}, False, why

    def _load(self) -> None:
        assert self.path is not None
        try:
            if not self.path.exists():
                return
            text = self.path.read_bytes().decode("utf-8")
            doc = json.loads(text)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            self._unreadable(f"{self.path} could not be read: {type(exc).__name__}: {exc}")
            return
        if not isinstance(doc, dict) or doc.get("schema") != SCHEMA \
                or not isinstance(doc.get("fills"), dict):
            self._unreadable(f"{self.path} is not a schema-{SCHEMA} fire log")
            return
        fills: dict[str, dict[str, Any]] = {}
        for k, row in doc["fills"].items():
            try:
                if not isinstance(row, dict):
                    raise ValueError("a fill row is not an object")
                dt.date.fromisoformat(str(row["market_date"]))
                filled = dt.datetime.fromisoformat(str(row["filled_at"]))
                if filled.tzinfo is None:
                    raise ValueError("a fill time has no timezone")
            except (KeyError, ValueError, TypeError) as exc:
                self._unreadable(f"{self.path} holds a bad fill row {k!r}: {exc}")
                return
            fills[k] = row
        self._fills = fills

    def _save(self) -> None:
        if self.path is None:
            return
        tmp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump({"schema": SCHEMA, "fills": self._fills}, fh, indent=1, sort_keys=True)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            self.write_failed = False
        except OSError as exc:
            self.write_failed = True
            log.error("could not persist the strategy-space fire log; a restart before the next write "
                      "could re-take a signal: %s", exc)
            if tmp is not None:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)

    # ---------------------------------------------------------------- readers
    def fires_on(self, market_date: dt.date) -> int:
        """Signals taken (entry fills) on the Eastern date ``market_date``; the cap's input.

        An unreadable log counts as spent: ``selector.UNCOUNTABLE``, a number no cap reaches, which
        ``selector.pick`` reports as an unreadable log and not as a reached cap.
        """
        if not self.readable:
            return UNCOUNTABLE
        if isinstance(market_date, dt.datetime):
            # An instant is not a day: "2026-11-03T21:34..." would match no stored day and read as no
            # fires at all, reopening the cap. It is its Eastern date, and a naive one is an error.
            market_date = _market_date(market_date)
        day = market_date.isoformat()
        with self._lock:
            return sum(1 for row in self._fills.values() if row.get("market_date") == day)

    def has_taken(self, signal_key: str) -> bool:
        """Whether this exact signal (strategy, side and bar) already produced an entry fill.

        An unreadable log answers yes: a duplicate order costs more than a missed one.
        """
        if not self.readable:
            return True
        with self._lock:
            return signal_key in self._fills

    # ---------------------------------------------------------------- writer
    def note_fill(self, *, signal_key: str, occ: str, filled_at: dt.datetime, strategy_id: str,
                  side: Side) -> None:
        """Record the entry fill of a signal. Idempotent on ``signal_key``: a signal counts once.

        A naive ``filled_at`` or an empty key is an error (ValueError); nothing is written. A damaged
        file is never overwritten: the cap stays shut and the evidence stays on disk. A disk that
        refuses the write leaves the fill counted in this process (``write_failed`` says so).
        """
        stamp = _utc_text(filled_at)
        if not isinstance(signal_key, str) or not signal_key:
            raise ValueError("a signal key is required")
        with self._lock:
            if not self.readable or signal_key in self._fills:
                return
            self._fills[signal_key] = {
                "occ": occ, "filled_at": stamp, "market_date": _market_date(filled_at).isoformat(),
                "strategy_id": strategy_id, "side": side,
            }
            self._save()
