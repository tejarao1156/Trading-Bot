"""Earlier sessions' ATM implied volatility at the same clock, for the entry record of a ``long_term`` buy
(LONG-TERM-ENTRY-RECORD, 24 Nov 2026). Read only; record only.

**What it ranks, said plainly.** A contract has no IV history at its own maturity: a 25-day contract of
today was a 40-day one a fortnight ago. So the only honest percentile is of an INDEX series, and the one the
bot already keeps is ``chain_summary.atm_iv`` (the recorder's median IV of standard quotable contracts within
2% of spot, all expiries: ``tbot.storage.history.atm_iv``). :meth:`EntryIvHistory.rank` says where today's value
sits among the SAME source's values of earlier sessions at the SAME Eastern clock (the nearest row within
:data:`RANK_WINDOW_MIN` minutes, one value a session, ties counting half). It is a description of an index,
never a percentile of the contract, and under :data:`RANK_FLOOR_SESSIONS` (30) sessions it is not a finding:
the count of sessions is always written beside it so the reader can say "insufficient (26 of 30)".

**Point in time.** Only rows whose Eastern date is BEFORE today are read, so today's own rows (written after
the tick) can never be in the rank. **One read a day** (about 3 ms for 8,000 rows, measured 24 Nov 2026), cached
in memory per Eastern date and read lazily at the first pick, never at import. It uses the shared connection
under the write lock the history writers use (handed in by ``app.build``: this module imports no ledger module, so a
record of a buy cannot pull the whole storage layer, and with it the shadow code, into its import closure), and **never raises**: an unreadable table is a ``None`` rank with
a reason, and the read is tried again after :data:`RETRY_AFTER_S` seconds, not every cycle.

Writes nothing. ``chain_summary`` is read by name here only for ``atm_iv`` and the stamp. The book's phase column
(DATA-2, schema v23) is not read: a decision is in session, and so is the row of an earlier session at the same
clock (a row from before v23 carries none). It is listed in the reader inventory of
``tests/test_data2_partial_books_were_stored_as_full.py`` for that reason.
"""

from __future__ import annotations

import bisect
import contextlib
import datetime as dt
import logging
import math
import sqlite3
from typing import Any

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = ["RANK_FLOOR_SESSIONS", "RANK_WINDOW_MIN", "RETRY_AFTER_S", "EntryIvHistory"]

RANK_FLOOR_SESSIONS = 30
"""Under this many earlier sessions the rank is a description, not a finding (CLAUDE.md section 5). The review
types its own copy; ``tests/test_the_review_printed_a_rank_of_26_sessions_as_a_finding.py`` compares the two."""

RANK_WINDOW_MIN = 5
"""How far from the decision's clock an earlier session's row may be, in minutes, to count for that session."""

RETRY_AFTER_S = 300.0
"""After a failed read, the next try is no sooner than this many seconds later."""


def _seconds_of_day(local: dt.datetime) -> float:
    return local.hour * 3600.0 + local.minute * 60.0 + local.second + local.microsecond / 1e6


class EntryIvHistory:
    """The recorder's ATM IV of earlier sessions, loaded once per Eastern date. ``conn`` is the bot's shared
    SQLite connection (``None`` reads nothing and says so); ``lock`` is the process-wide write lock the history
    writers hold (``tbot.storage.db.write_lock()``), taken for the one read, or ``None`` for no lock (a test)."""

    def __init__(self, conn: sqlite3.Connection | None, lock: Any = None) -> None:
        self._conn = conn
        self._lock = lock if lock is not None else contextlib.nullcontext()
        self._day: dt.date | None = None
        self._table: dict[str, dict[dt.date, tuple[list[float], list[float]]]] | None = None
        self._failed_at: dt.datetime | None = None
        self._failure: str | None = None
        self._logged: set[str] = set()

    # ------------------------------------------------------------------ the one read a day

    def _load(self, today: dt.date, now: dt.datetime) -> None:
        """Read every earlier session's ``atm_iv`` rows. Sets ``_table`` or ``_failure``; never raises."""
        if self._conn is None:
            self._table, self._failure, self._day = None, "no ledger connection was given", today
            return
        cutoff = dt.datetime.combine(today, dt.time(0, 0), tzinfo=ET).astimezone(dt.UTC).isoformat()
        try:
            with self._lock:
                rows = self._conn.execute(
                    "SELECT snapshot_ts, source, atm_iv FROM chain_summary "
                    "WHERE atm_iv IS NOT NULL AND snapshot_ts < ?", (cutoff,)).fetchall()
        except Exception as exc:       # sqlite3.Error, a closed connection, a missing table: all the same here
            cause = f"{type(exc).__name__}: {exc}"
            self._table, self._failure, self._failed_at, self._day = None, cause, now, None
            if cause not in self._logged:
                self._logged.add(cause)
                log.warning("long_term entry record: the earlier sessions' ATM IV could not be read (%s); the "
                            "IV rank is unknown and the read is tried again in %d s", cause, int(RETRY_AFTER_S))
            return
        raw: dict[str, dict[dt.date, list[tuple[float, float]]]] = {}
        for row in rows:
            try:
                stamp, source, iv = row[0], row[1], row[2]
                value = float(iv)
                moment = dt.datetime.fromisoformat(str(stamp))
                if moment.tzinfo is None or not math.isfinite(value) or value <= 0.0 or not source:
                    continue                      # a naive stamp is not placed (section 1); a non-number is no IV
                local = moment.astimezone(ET)
                if local.date() >= today:
                    continue
                raw.setdefault(str(source), {}).setdefault(local.date(), []).append(
                    (_seconds_of_day(local), value))
            except (TypeError, ValueError):
                continue
        table: dict[str, dict[dt.date, tuple[list[float], list[float]]]] = {}
        for source, by_day in raw.items():
            for day, pairs in by_day.items():
                pairs.sort()
                table.setdefault(source, {})[day] = ([p[0] for p in pairs], [p[1] for p in pairs])
        self._table, self._failure, self._failed_at, self._day = table, None, None, today

    # ------------------------------------------------------------------ the rank

    def rank(self, source: str | None, at: dt.datetime, atm_iv: float | None) -> dict[str, Any]:
        """Where ``atm_iv`` stands among the earlier sessions' values at the clock of ``at``.

        Keys: ``atm_iv_rank`` (share of the earlier sessions with a LOWER value, ties counting half; ``None``
        when there is no earlier session or no value), ``atm_iv_prior_n`` (how many sessions had a row within
        :data:`RANK_WINDOW_MIN` minutes of that clock; always written), ``atm_iv_prior_min``,
        ``atm_iv_prior_max``, ``atm_iv_rank_window_min``, and ``why`` when the rank is unknown. Never raises."""
        out: dict[str, Any] = {"atm_iv_rank": None, "atm_iv_prior_n": 0, "atm_iv_prior_min": None,
                               "atm_iv_prior_max": None, "atm_iv_rank_window_min": RANK_WINDOW_MIN}
        try:
            if at.tzinfo is None:
                raise ValueError("timestamp must be timezone-aware")
            local = at.astimezone(ET)
            today = local.date()
            if self._day != today:
                if (self._failed_at is not None and self._table is None
                        and (at - self._failed_at).total_seconds() < RETRY_AFTER_S):
                    out["why"] = f"the earlier sessions could not be read ({self._failure})"
                    return out
                self._load(today, at)
            if self._table is None:
                out["why"] = f"the earlier sessions could not be read ({self._failure})"
                return out
            value = None if atm_iv is None or isinstance(atm_iv, bool) else float(atm_iv)
            if value is None or not math.isfinite(value):
                out["why"] = "the book has no ATM IV"
                return out
            if not source or source not in self._table:
                out["why"] = f"no earlier session of source {source!r} has an ATM IV"
                return out
            clock = _seconds_of_day(local)
            window = RANK_WINDOW_MIN * 60.0
            prior: list[float] = []
            for day, (seconds, values) in self._table[source].items():
                if day >= today or not seconds:
                    continue
                i = bisect.bisect_left(seconds, clock)
                best = min((j for j in (i - 1, i) if 0 <= j < len(seconds)), key=lambda j: abs(seconds[j] - clock))
                if abs(seconds[best] - clock) <= window:
                    prior.append(values[best])
            out["atm_iv_prior_n"] = len(prior)
            if not prior:
                out["why"] = "no earlier session had a row at this clock"
                return out
            below = sum(1 for p in prior if p < value) + 0.5 * sum(1 for p in prior if p == value)
            out.update(atm_iv_rank=round(below / len(prior), 4), atm_iv_prior_min=round(min(prior), 5),
                       atm_iv_prior_max=round(max(prior), 5))
            return out
        except Exception as exc:
            out["why"] = f"the rank could not be made ({type(exc).__name__}: {exc})"
            return out
