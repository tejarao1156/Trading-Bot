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
the tick) can never be in the rank. **One read an Eastern date and source** (about 37 ms of CPU for 8,000 rows,
measured 24 Nov 2026), cached in memory and read lazily at the first pick, never at import, and limited by the SQL to the
book's own source and to the last :data:`LOOKBACK_DAYS` days (it used to fetch every source back to September).

**It never makes a buy wait.** The read is the one thing in the record that touches the ledger, and it runs on the loop thread
before the order is built. It takes the shared write lock (handed in by ``app.build``: this module imports no ledger module, so a
record of a buy cannot pull the whole storage layer, and with it the shadow code, into its import closure) with a wait of at
most :data:`LOCK_WAIT_S` (the repo's bounded pattern, ``app._bounded_write_lock``): a page panel that holds the lock for seconds
costs the buy 0.2 s at the most. A lock that stays busy is an unknown rank (``None``, no count, a reason) and the next try is
:data:`BUSY_RETRY_AFTER_S` seconds later on the cycle's clock; an unreadable table is the same, tried again after
:data:`RETRY_AFTER_S`. The ledger is in WAL mode, so the SELECT itself does not wait for a writer in another connection. It
**never raises**.

Writes nothing. ``chain_summary`` is read by name here only for ``atm_iv`` and the stamp. The book's phase column
(DATA-2, schema v23) is not read: a decision is in session, and so is the row of an earlier session at the same
clock (a row from before v23 carries none). It is listed in the reader inventory of
``tests/test_data2_partial_books_were_stored_as_full.py`` for that reason.
"""

from __future__ import annotations

import bisect
import datetime as dt
import logging
import math
import sqlite3
from typing import Any

from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = ["BUSY_RETRY_AFTER_S", "LOCK_WAIT_S", "LOOKBACK_DAYS", "RANK_FLOOR_SESSIONS", "RANK_WINDOW_MIN",
           "RETRY_AFTER_S", "EntryIvHistory"]

RANK_FLOOR_SESSIONS = 30
"""Under this many earlier sessions the rank is a description, not a finding (CLAUDE.md section 5). The review
types its own copy; ``tests/test_the_review_printed_a_rank_of_26_sessions_as_a_finding.py`` compares the two."""

RANK_WINDOW_MIN = 5
"""How far from the decision's clock an earlier session's row may be, in minutes, to count for that session."""

RETRY_AFTER_S = 300.0
"""After a failed read (a table that cannot be read), the next try is no sooner than this many seconds later."""

LOCK_WAIT_S = 0.2
"""The most the read waits for the shared write lock (the bound the Sell lane uses for the same lock)."""

BUSY_RETRY_AFTER_S = 30.0
"""After a miss on the lock, the next try is no sooner than this many seconds later (nothing is broken: a page was reading)."""

LOOKBACK_DAYS = 400
"""How many calendar days back the read reaches (about 275 sessions: far more than the 30 the rank needs)."""


def _seconds_of_day(local: dt.datetime) -> float:
    return local.hour * 3600.0 + local.minute * 60.0 + local.second + local.microsecond / 1e6


class EntryIvHistory:
    """The recorder's ATM IV of earlier sessions, loaded once per Eastern date and source. ``conn`` is the bot's shared
    SQLite connection (``None`` reads nothing and says so); ``lock`` is the process-wide write lock the history
    writers hold (``tbot.storage.db.write_lock()``, an ``RLock``), taken for the one read with a wait of at most
    :data:`LOCK_WAIT_S`, or ``None`` for no lock (a test)."""

    def __init__(self, conn: sqlite3.Connection | None, lock: Any = None) -> None:
        self._conn = conn
        self._lock = lock
        self._key: tuple[dt.date, str] | None = None
        self._days: dict[dt.date, tuple[list[float], list[float]]] | None = None
        self._failed_key: tuple[dt.date, str] | None = None
        self._failed_at: dt.datetime | None = None
        self._failure: str | None = None
        self._retry_s: float = RETRY_AFTER_S
        self._logged: set[str] = set()

    # ------------------------------------------------------------------ the one read an Eastern date and source

    def _fail(self, key: tuple[dt.date, str], now: dt.datetime, cause: str, retry_s: float) -> None:
        self._key, self._days = None, None
        self._failed_key, self._failed_at, self._failure, self._retry_s = key, now, cause, retry_s

    def _load(self, today: dt.date, source: str, now: dt.datetime) -> None:
        """Read ``source``'s earlier sessions' ``atm_iv`` rows. Sets ``_days`` or a failure; never raises."""
        key = (today, source)
        if self._conn is None:
            self._fail(key, now, "no ledger connection was given", RETRY_AFTER_S)
            return
        midnight = dt.datetime.combine(today, dt.time(0, 0), tzinfo=ET)
        cutoff = midnight.astimezone(dt.UTC).isoformat()
        floor = (midnight - dt.timedelta(days=LOOKBACK_DAYS)).astimezone(dt.UTC).isoformat()
        got = True if self._lock is None else self._lock.acquire(timeout=LOCK_WAIT_S)
        if not got:
            self._fail(key, now, f"the write lock was busy for more than {LOCK_WAIT_S:g} s", BUSY_RETRY_AFTER_S)
            if "busy" not in self._logged:
                self._logged.add("busy")
                log.warning("long_term entry record: the write lock was busy for more than %g s, so the IV rank of this "
                            "buy is unknown; the read is tried again in %d s", LOCK_WAIT_S, int(BUSY_RETRY_AFTER_S))
            return
        try:
            rows = self._conn.execute(
                "SELECT snapshot_ts, source, atm_iv FROM chain_summary "
                "WHERE atm_iv IS NOT NULL AND source = ? AND snapshot_ts >= ? AND snapshot_ts < ?",
                (source, floor, cutoff)).fetchall()
        except Exception as exc:       # sqlite3.Error, a closed connection, a missing table: all the same here
            cause = f"{type(exc).__name__}: {exc}"
            self._fail(key, now, cause, RETRY_AFTER_S)
            if cause not in self._logged:
                self._logged.add(cause)
                log.warning("long_term entry record: the earlier sessions' ATM IV could not be read (%s); the "
                            "IV rank is unknown and the read is tried again in %d s", cause, int(RETRY_AFTER_S))
            return
        finally:
            if self._lock is not None and got:
                self._lock.release()
        raw: dict[dt.date, list[tuple[float, float]]] = {}
        for row in rows:
            try:
                value = float(row[2])
                moment = dt.datetime.fromisoformat(str(row[0]))
                if moment.tzinfo is None or not math.isfinite(value) or value <= 0.0:
                    continue                      # a naive stamp is not placed (section 1); a non-number is no IV
                local = moment.astimezone(ET)
                if local.date() >= today:
                    continue
                raw.setdefault(local.date(), []).append((_seconds_of_day(local), value))
            except (TypeError, ValueError):
                continue
        days: dict[dt.date, tuple[list[float], list[float]]] = {}
        for day, pairs in raw.items():
            pairs.sort()
            days[day] = ([p[0] for p in pairs], [p[1] for p in pairs])
        self._key, self._days = key, days
        self._failed_key = self._failed_at = self._failure = None

    # ------------------------------------------------------------------ the rank

    def rank(self, source: str | None, at: dt.datetime, atm_iv: float | None) -> dict[str, Any]:
        """Where ``atm_iv`` stands among the earlier sessions' values at the clock of ``at``.

        Keys: ``atm_iv_rank`` (share of the earlier sessions with a LOWER value, ties counting half; ``None``
        when there is no earlier session or no value), ``atm_iv_prior_n`` (how many sessions had a row within
        :data:`RANK_WINDOW_MIN` minutes of that clock; ``None`` until the history has been read and the count is
        known, never 0 for an unread history), ``atm_iv_prior_min``, ``atm_iv_prior_max``,
        ``atm_iv_rank_window_min``, and ``why`` when the rank is unknown. Never raises."""
        out: dict[str, Any] = {"atm_iv_rank": None, "atm_iv_prior_n": None, "atm_iv_prior_min": None,
                               "atm_iv_prior_max": None, "atm_iv_rank_window_min": RANK_WINDOW_MIN}
        try:
            if at.tzinfo is None:
                raise ValueError("timestamp must be timezone-aware")
            value = None if atm_iv is None or isinstance(atm_iv, bool) else float(atm_iv)
            if value is None or not math.isfinite(value):
                out["why"] = "the book has no ATM IV"
                return out
            if not source:
                out["why"] = "the book names no source"
                return out
            local = at.astimezone(ET)
            today = local.date()
            key = (today, source)
            if self._key != key:
                if (self._failed_key == key and self._failed_at is not None
                        and (at - self._failed_at).total_seconds() < self._retry_s):
                    out["why"] = f"the earlier sessions could not be read ({self._failure})"
                    return out
                self._load(today, source, at)
            if self._days is None:
                out["why"] = f"the earlier sessions could not be read ({self._failure})"
                return out
            clock = _seconds_of_day(local)
            window = RANK_WINDOW_MIN * 60.0
            prior: list[float] = []
            for day, (seconds, values) in self._days.items():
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
