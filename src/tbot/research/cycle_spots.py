"""The TSLA price each cycle wrote, read from ``chain_summary`` for the evening arms (W3, 27 Nov 2026).

The stock-confirmed stop (P4) asks how far TSLA moved between a lot's entry and a later reading. A held reading's cycle clock is not the vendor's snapshot
stamp: the chain row THE CYCLE wrote is the one recorded within a cycle after the cycle clock, and only a row whose own data age is measured and fresh is that
cycle's price (:func:`tbot.research.evening_arms.cycle_spots_from_rows` holds the rule). This module only READS the rows, in-session rows only (``session_phase``
'session': a pre-market or after-close book is not a regular-session price), by one SELECT on a connection the review opened read-only. It is the one reader of
``chain_summary`` in the evening arms; it takes no first-or-last row of a date, and it writes nothing.

Offline research code, not loaded by the bot. Not locked to paper in code: it reads and returns rows; it places no order and writes no setting.
"""
from __future__ import annotations

import datetime as dt
from typing import Any

from tbot.market_calendar import ET
from tbot.research.evening_arms import ChainRow

__all__ = ["load_chain_rows"]


def _aware(raw: object) -> dt.datetime | None:
    try:
        stamp = dt.datetime.fromisoformat(str(raw))
    except (TypeError, ValueError):
        return None
    return stamp if stamp.tzinfo is not None else None


def load_chain_rows(conn: Any, day: dt.date) -> list[ChainRow]:
    """The in-session ``chain_summary`` rows of the Eastern ``day`` that the bot WROTE on that day, oldest write first. A row with no readable stamp is
    left out (unknown, not zero). ``conn`` is a read-only ``sqlite3`` connection with row access by name (the review opens it); this module imports no database library. Raises
    the connection's own error when the table cannot be read; the caller says so."""
    lo = dt.datetime.combine(day, dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC).isoformat()
    hi = dt.datetime.combine(day + dt.timedelta(days=1), dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC).isoformat()
    out: list[ChainRow] = []
    for row in conn.execute(
            "SELECT snapshot_ts, recorded_at, spot, data_age_s, age_is_measured FROM chain_summary "
            "WHERE session_phase = 'session' AND recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at", (lo, hi)):
        snapshot, recorded = _aware(row["snapshot_ts"]), _aware(row["recorded_at"])
        if snapshot is None or recorded is None:
            continue
        age = row["data_age_s"]
        out.append(ChainRow(snapshot, recorded, float(row["spot"]) if isinstance(row["spot"], int | float) else None,
                            float(age) if isinstance(age, int | float) else None, bool(row["age_is_measured"])))
    return out
