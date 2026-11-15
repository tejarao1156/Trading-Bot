"""The MACD/RSI strategy's durable state: fires taken today, the lots it opened, its last sale.

One small JSON file in the data directory, written atomically (a temporary file and a rename, as
``OpeningDriveLog`` is), because this state gates a position and an in-memory flag is reset by exactly
the event it exists to survive.

**Writer / cycle.** ``tbot.app._note_macd_rsi`` (called from the ledger hook ``_on_order`` on every
order, submitted or discovered) calls :meth:`MacdRsiLog.note_entry` and :meth:`MacdRsiLog.note_sale`;
``build`` seeds the log from the ledger once (:meth:`MacdRsiLog.seed_from_ledger`), so a fill the file
missed (a crash between the fill and the write) is still known. **Reader / visible.**
``_macd_rsi_intents`` (the fires cap, the one-open-position rule, the cool-off, the signal it has
already taken), the exit producer (:meth:`MacdRsiLog.lot_side`: only a lot THIS strategy opened is
read for the indicator exit) and the dashboard block. **Restart.** Everything is on disk and re-
derivable from the ledger; an unreadable file counts as "already fired" (the drive's rule: reading
damage as "no" costs a duplicate entry, reading it as "yes" costs one observation).

A lot is identified the way the book identifies it: by the contract and the instant it was FILLED
(``Lot.filled_at``), which is also what the ledger stores. The key is
``"<occ>|<filled_at in UTC>"``, so timezone spellings cannot make one lot two.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = ["MacdRsiLog"]

_UNCOUNTABLE = 1 << 30
"""A fire count that will not be trusted. Larger than any cap."""


def _utc_text(ts: dt.datetime) -> str:
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError("a lot's fill time must be timezone-aware")
    return ts.astimezone(dt.UTC).isoformat()


def _lot_key(occ: str, filled_at: dt.datetime) -> str:
    return f"{occ}|{_utc_text(filled_at)}"


class MacdRsiLog:
    """Fires taken per Eastern day, lots opened, the last sale. See the module docstring."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = None if path is None else Path(path)
        self.days: dict[str, dict[str, Any]] = {}
        self.lots: dict[str, dict[str, Any]] = {}
        self.readable = True
        if self.path is not None:
            self._load()

    # ------------------------------------------------------------- durability
    def _load(self) -> None:
        assert self.path is not None
        if not self.path.exists():
            return
        try:
            loaded = json.loads(self.path.read_text())
            if (not isinstance(loaded, dict) or not isinstance(loaded.get("days", {}), dict)
                    or not isinstance(loaded.get("lots", {}), dict)):
                raise ValueError("the MACD/RSI log is not the expected object")
            self.days = loaded.get("days", {})
            self.lots = loaded.get("lots", {})
        except (OSError, ValueError) as exc:
            log.error("MACD/RSI log unreadable; the strategy is held off for the day rather than "
                      "risking a duplicate: %s", exc)
            self.days, self.lots, self.readable = {}, {}, False

    def _save(self) -> bool:
        if self.path is None:
            return False
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=str(self.path.parent), suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump({"days": self.days, "lots": self.lots}, fh, indent=1, sort_keys=True,
                          default=str)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            return True
        except OSError as exc:
            log.error("could not persist the MACD/RSI log; a restart before the next write could "
                      "re-take a signal: %s", exc)
            return False

    # ------------------------------------------------------------------ fires
    def _day(self, day: dt.date) -> dict[str, Any] | None:
        row = self.days.get(day.isoformat())
        return row if isinstance(row, dict) else None

    def fires_on(self, day: dt.date) -> int:
        """Signals taken (entry fills) on the Eastern date ``day``; the cap's input.

        An unreadable log, or a row that is not a record, counts as spent.
        """
        if not self.readable:
            return _UNCOUNTABLE
        if day.isoformat() not in self.days:
            return 0
        row = self._day(day)
        if row is None or not isinstance(row.get("taken", {}), dict):
            log.error("MACD/RSI log row for %s is not a record; counted as spent", day)
            return _UNCOUNTABLE
        return len(row.get("taken", {}))

    def has_taken(self, day: dt.date, signal_key: str) -> bool:
        """Whether this exact signal (bar and side) already produced an entry fill."""
        row = self._day(day)
        return bool(row) and signal_key in (row.get("taken") or {})

    def last_sale_at(self) -> dt.datetime | None:
        """The most recent sale of a lot this strategy opened, across days, or ``None``."""
        best: dt.datetime | None = None
        for row in self.days.values():
            if not isinstance(row, dict) or not row.get("last_sale_at"):
                continue
            try:
                at = dt.datetime.fromisoformat(row["last_sale_at"])
            except (TypeError, ValueError):
                continue
            if at.tzinfo is not None and (best is None or at > best):
                best = at
        return best

    # ------------------------------------------------------------------ writers
    def note_entry(self, day: dt.date, *, signal_key: str, occ: str, filled_at: dt.datetime,
                   side: str, qty: int, venue: str | None = None) -> bool:
        """Record an entry fill. Idempotent on ``(occ, filled_at)``. ``True`` if it was new."""
        key = _lot_key(occ, filled_at)
        if key in self.lots:
            return False
        row = self.days.setdefault(day.isoformat(), {"taken": {}})
        row.setdefault("taken", {})[signal_key] = _utc_text(filled_at)
        self.lots[key] = {"side": side, "qty": int(qty), "signal_key": signal_key, "venue": venue,
                          "closed_at": None}
        self._save()
        return True

    def note_sale(self, day: dt.date, occ: str, sold_at: dt.datetime) -> bool:
        """Record that the open MACD/RSI lots of ``occ`` were sold at ``sold_at``.

        ``False`` (and nothing written) when this strategy holds no open lot of that contract: a
        sale of another strategy's lot is not this strategy's sale and does not start its cool-off.
        """
        stamp = _utc_text(sold_at)
        opened = [k for k, v in self.lots.items()
                  if k.startswith(f"{occ}|") and isinstance(v, dict) and not v.get("closed_at")]
        if not opened:
            return False
        for k in opened:
            self.lots[k]["closed_at"] = stamp
        row = self.days.setdefault(day.isoformat(), {"taken": {}})
        prior = row.get("last_sale_at")
        if not prior or stamp > prior:
            row["last_sale_at"] = stamp
        self._save()
        return True

    # ------------------------------------------------------------------ readers
    def lot_side(self, position: Any) -> str | None:
        """``"call"``/``"put"`` when EVERY lot of ``position`` was opened by this strategy, else None.

        A position with a lot some other strategy opened is not read: the indicator exit applies only
        to lots this strategy opened. The lots are matched by contract and fill instant
        (``Lot.filled_at``); a position with no recorded lots falls back to its ``opened_at``.
        """
        occ = getattr(position, "occ_symbol", None)
        if not occ or getattr(position, "quantity", 0) <= 0:
            return None
        lots = [lot for lot in (getattr(position, "lots", None) or ()) if lot.quantity > 0]
        stamps = [lot.filled_at for lot in lots]
        if not lots:
            stamps = [getattr(position, "opened_at", None)]
        sides = set()
        for filled_at in stamps:
            if not isinstance(filled_at, dt.datetime) or filled_at.tzinfo is None:
                return None
            rec = self.lots.get(_lot_key(occ, filled_at))
            if not isinstance(rec, dict) or rec.get("closed_at"):
                return None
            sides.add(rec.get("side"))
        if len(sides) != 1:
            return None
        side = sides.pop()
        return side if side in ("call", "put") else None

    def open_position(self, portfolio: Any) -> str | None:
        """The contract of an open position this strategy opened, or ``None``. Never raises."""
        try:
            for pos in portfolio.open_positions:
                if self.lot_side(pos) is not None:
                    return str(pos.occ_symbol)
        except Exception:
            log.exception("could not read the book for an open MACD/RSI position")
        return None

    # ------------------------------------------------------------------- ledger
    def seed_from_ledger(self, conn: Any, *, strategy: str) -> int:
        """Fold the ledger's MACD/RSI fills and their sales into the log. Never raises.

        The log file is the fast path and the ledger is the record: an entry fill whose
        ``order_events`` meta says ``carried_by == strategy`` is a lot, and a later sell of that
        contract closes it. Idempotent (``note_entry`` is keyed on the fill). Returns the lots added.
        """
        added = 0
        try:
            rows = conn.execute(
                """SELECT e.payload_json, f.qty, f.filled_at, c.occ_symbol
                     FROM fill f
                     JOIN order_events e ON e.order_id = f.order_id
                     JOIN option_contract c ON c.contract_id = f.contract_id
                    """).fetchall()
        except Exception:
            log.exception("could not read the ledger for MACD/RSI lots; the log starts from its file")
            return 0

        def instant(row: Any) -> dt.datetime:
            # By the INSTANT, never by the stored text: a sale spelled in Eastern ("11:30-04:00")
            # sorts before its own buy spelled in UTC ("15:00+00:00"), would be replayed first, find
            # no open lot and be dropped (tests/test_the_ledger_was_ordered_by_spelling_not_by_instant).
            try:
                return dt.datetime.fromisoformat(row[2]).astimezone(dt.UTC)
            except (TypeError, ValueError):
                return dt.datetime.max.replace(tzinfo=dt.UTC)

        rows = sorted(rows, key=instant)
        for payload, qty, filled_at, occ in rows:
            try:
                at = dt.datetime.fromisoformat(filled_at)
                if at.tzinfo is None or not occ:
                    continue
                meta = (json.loads(payload or "{}").get("meta") or {})
                if qty is not None and qty > 0 and meta.get("carried_by") == strategy:
                    if self.note_entry(_et_day(at), signal_key=str(meta.get("signal_key") or ""),
                                       occ=occ, filled_at=at,
                                       side="call" if occ[-9:-8].upper() == "C" else "put",
                                       qty=int(qty)):
                        added += 1
                elif qty is not None and qty < 0:
                    self.note_sale(_et_day(at), occ, at)
            except (TypeError, ValueError, AttributeError):
                continue
        return added


def _et_day(at: dt.datetime) -> dt.date:
    return at.astimezone(ET).date()
