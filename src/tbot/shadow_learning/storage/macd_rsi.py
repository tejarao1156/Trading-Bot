"""The MACD/RSI strategy's per-bar record: writer, grader and reader (``macd_rsi_bar``).

**Writer / cycle.** ``Application._record_macd_rsi`` calls :func:`record_bar` and
:func:`set_outcome` once a cycle after the tick, from the proposer's cycle record and the engine's
``priced_candidates``, and the two ``set_*_grade`` writers when a horizon has passed.
**Reader / visible.** :func:`read_day` feeds ``GET /api/macd_rsi`` and the dashboard block.
**Restart.** The table is on disk; its key is ``(day, bar_ts)`` so a replayed cycle writes nothing
twice. **Degraded periods.** A bar the feed did not serve is recorded as ``stale``/``no-bars`` and is
never graded (grading needs a signal side), and a horizon whose bars are missing is ``UNKNOWN``, not
zero and not dropped.

Every stamp is stored in UTC and a naive one is refused; every write and read of the shared
connection holds ``write_lock()`` (``storage.db``). Unknown is NULL, never 0.0.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import logging
import sqlite3
from typing import Any

from tbot.market_calendar import ET
from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "GRADE_HORIZONS_MIN",
    "OUTCOME_LADDER",
    "best_of",
    "outcome_rank",
    "read_day",
    "record_bar",
    "set_contract_grade",
    "set_outcome",
    "set_underlying_grade",
    "ungraded_signals",
]

GRADE_HORIZONS_MIN = (30, 60)
"""The two horizons every signal is graded at, in minutes after the signal bar's close."""

_WEAK = {"no-bars": 0, "stale": 0, "warming": 1, "gap": 1}
"""Statuses that say the bar could not be read. A real evaluation (anything else) replaces them; they
never replace a real evaluation."""

_TERMINAL_OUTCOMES = ("filled",)
"""An outcome that later cycles (which block a second entry on purpose) must not overwrite."""

OUTCOME_LADDER: tuple[tuple[str, ...], ...] = (
    ("none",),
    ("ignored:*", "dropped:*"),
    ("blocked:*",),
    ("no-contract",),
    ("refused-by-*",),
    ("proposed",),
    ("filled",),
)
"""How far a signal got, lowest first, written down ONCE (S-C8, 21 Nov 2026). Each rung is a tuple of words; a word
ending in ``*`` is a prefix (the writers add the cause after the colon or the rule codes after ``refused-by-``).

* ``none``: nothing was settled yet.
* ``ignored:*`` / ``dropped:*``: the bar was not a signal in time (a flat market; older than one bar).
* ``blocked:*``: the strategy's own gate stopped it before any contract was looked for.
* ``no-contract``: it reached contract selection and nothing passed.
* ``refused-by-*``: a contract was priced and a risk rule struck it.
* ``proposed``: a contract was priced and the rules allowed it (or the engine did not price it this cycle).
* ``filled``: an order had fills.

An allowed proposal is further than a refusal (a flicker from refused to allowed is a signal that reached the
order), so ``proposed`` ranks above ``refused-by-*``. ``macd_rsi_bar.best_outcome`` is the highest rung the bar ever
reached; ``outcome`` stays the latest word."""


def outcome_rank(outcome: str | None) -> int | None:
    """The rung of :data:`OUTCOME_LADDER` a word sits on, or ``None`` for a word nobody ranked (unknown is not
    zero: it is never treated as the lowest rung)."""
    if not isinstance(outcome, str):
        return None
    for rank, words in enumerate(OUTCOME_LADDER):
        for word in words:
            if outcome == word or (word.endswith("*") and outcome.startswith(word[:-1])):
                return rank
    return None


def best_of(best: str | None, outcome: str | None) -> str | None:
    """The furthest of two words. The higher rung wins; an equal rung keeps the earlier word; a word with no rung never
    lowers a ranked best, and a ranked word replaces an unranked one. With no best yet the word itself is the best."""
    if outcome is None:
        return best
    if best is None:
        return outcome
    new_rank, old_rank = outcome_rank(outcome), outcome_rank(best)
    if new_rank is None:
        return best
    if old_rank is None or new_rank > old_rank:
        return outcome
    return best


def _utc(ts: dt.datetime | None, what: str) -> str | None:
    if ts is None:
        return None
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError(f"{what} must be a timezone-aware datetime")
    return ts.astimezone(dt.UTC).isoformat()


def _num(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if out == out and abs(out) != float("inf") else None


def record_bar(conn: sqlite3.Connection, *, day: dt.date, bar_ts: dt.datetime,
               closes_at: dt.datetime, status: str, side: str | None, reason: str,
               cycle_at: dt.datetime, rsi: float | None = None, macd: float | None = None,
               signal: float | None = None, hist: float | None = None,
               hist_prev: float | None = None, adx: float | None = None,
               close: float | None = None, n_bars: int | None = None,
               holes: int | None = None, move_pct: float | None = None,
               move_mult: float | None = None) -> bool:
    """Write the rule's reading of one closed bar. Idempotent on ``(day, bar_ts)``.

    A row whose status is a real evaluation (``signal``, ``flat-ignored``, ``no-signal``) is never
    overwritten by a weaker one (``stale``, ``warming``...): the later cycle that found the feed
    behind did not un-read what an earlier cycle read. A weak row is replaced by a real one. Returns
    ``False`` (and logs) on a database error or a naive stamp; never raises.
    """
    try:
        bar_utc, close_utc, cycle_utc = (_utc(bar_ts, "bar_ts"), _utc(closes_at, "closes_at"),
                                         _utc(cycle_at, "cycle_at"))
    except ValueError as exc:
        log.warning("macd_rsi_bar: %s", exc)
        return False
    now = utcnow_iso()
    try:
        with write_lock():
            row = conn.execute("SELECT status FROM macd_rsi_bar WHERE day=? AND bar_ts=?",
                               (day.isoformat(), bar_utc)).fetchone()
            if row is None:
                conn.execute(
                    "INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, side, reason, rsi,"
                    " macd, signal, hist, hist_prev, adx, close, n_bars, holes, move_pct, move_mult,"
                    " outcome, cycle_at, recorded_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'none',?,?,?)",
                    (day.isoformat(), bar_utc, close_utc, status, side, reason, _num(rsi),
                     _num(macd), _num(signal), _num(hist), _num(hist_prev), _num(adx),
                     _num(close), n_bars, holes, _num(move_pct), _num(move_mult), cycle_utc,
                     now, now))
                return True
            old = row[0]
            if old not in _WEAK and status in _WEAK:
                return True                      # an earlier real reading stands
            conn.execute(
                "UPDATE macd_rsi_bar SET closes_at=?, status=?, side=?, reason=?, rsi=?, macd=?,"
                " signal=?, hist=?, hist_prev=?, adx=?, close=?, n_bars=?, holes=?, move_pct=?,"
                " move_mult=?, cycle_at=?, updated_at=? WHERE day=? AND bar_ts=?",
                (close_utc, status, side, reason, _num(rsi), _num(macd), _num(signal), _num(hist),
                 _num(hist_prev), _num(adx), _num(close), n_bars, holes, _num(move_pct),
                 _num(move_mult), cycle_utc, now, day.isoformat(), bar_utc))
        return True
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the bar row was not written: %s", exc)
        return False


def set_outcome(conn: sqlite3.Connection, *, day: dt.date, bar_ts: dt.datetime, outcome: str,
                detail: str | None = None, occ_symbol: str | None = None,
                limit_price: float | None = None, quantity: int | None = None,
                entry_ask: float | None = None, at: dt.datetime | None = None) -> bool:
    """How far this bar's signal got (``blocked:cap``, ``no-contract``, ``proposed``,
    ``refused-by-R17``, ``filled``...). A ``filled`` row is terminal; any other outcome is replaced
    by the latest cycle's. The contract fields are kept when the new call has none (a later
    ``blocked`` cycle must not erase the contract an earlier cycle picked).

    ``outcome`` is the LATEST word. ``best_outcome`` is the furthest word the bar ever had
    (:data:`OUTCOME_LADDER`) and is never lowered, so a signal that was proposed and then read
    ``no-contract`` is one signal that reached the order and not a blocked one (S-C8). A row written
    before the column existed (NULL) takes its latest ``outcome`` as its floor. ``at`` is the cycle
    clock the best outcome is stamped with when it rises (the wall clock when none is given)."""
    try:
        bar_utc = _utc(bar_ts, "bar_ts")
        stamp = _utc(at, "at") or utcnow_iso()
    except ValueError as exc:
        log.warning("macd_rsi_bar: %s", exc)
        return False
    try:
        with write_lock():
            row = conn.execute("SELECT outcome, best_outcome, best_outcome_at FROM macd_rsi_bar "
                               "WHERE day=? AND bar_ts=?", (day.isoformat(), bar_utc)).fetchone()
            if row is None or row[0] in _TERMINAL_OUTCOMES:
                return False
            floor = row[1] if row[1] is not None else row[0]
            best = best_of(floor if floor != "none" else None, outcome)
            best_at = row[2] if (best == row[1] and row[2] is not None) else stamp
            conn.execute(
                "UPDATE macd_rsi_bar SET outcome=?, outcome_detail=?,"
                " occ_symbol=COALESCE(?, occ_symbol), limit_price=COALESCE(?, limit_price),"
                " quantity=COALESCE(?, quantity), entry_ask=COALESCE(?, entry_ask), updated_at=?,"
                " best_outcome=?, best_outcome_at=?"
                " WHERE day=? AND bar_ts=?",
                (outcome, detail, occ_symbol, _num(limit_price), quantity, _num(entry_ask),
                 utcnow_iso(), best, best_at, day.isoformat(), bar_utc))
        return True
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the outcome was not written: %s", exc)
        return False


def ungraded_signals(conn: sqlite3.Connection, since: dt.datetime | None = None
                     ) -> list[dict[str, Any]]:
    """Signal rows (``side`` set) with a horizon still to grade, oldest first. Never raises.

    ``since`` bounds the look-back (rows whose bar is at or after it). The contract's bid is graded
    only within minutes of each horizon, so a row whose bid was never caught stays "ungraded" for
    ever; without a bound those rows would fill the 200-row page and starve the new signals.
    """
    cutoff = "" if since is None else _utc(since, "since")
    try:
        with write_lock():
            rows = conn.execute(
                "SELECT day, bar_ts, closes_at, side, occ_symbol, entry_ask, fill_px, grade_30m,"
                " grade_60m, bid_30m, bid_60m FROM macd_rsi_bar WHERE side IS NOT NULL AND"
                " bar_ts >= ? AND"
                " (grade_30m IS NULL OR grade_60m IS NULL OR"
                " (occ_symbol IS NOT NULL AND (bid_30m IS NULL OR bid_60m IS NULL)))"
                " ORDER BY bar_ts LIMIT 200", (cutoff,)).fetchall()
        return [dict(r) for r in rows]
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the ungraded rows could not be read: %s", exc)
        return []


def set_underlying_grade(conn: sqlite3.Connection, *, day: str, bar_ts: str, horizon_min: int,
                         grade: str, fill_px: float | None = None, exit_px: float | None = None,
                         ret_bp: float | None = None) -> bool:
    """Grade one horizon on the UNDERLYING. ``day`` and ``bar_ts`` are the row's own stored keys.

    ``grade`` is ``done`` (``exit_px`` and ``ret_bp`` given), ``NA`` (the horizon is past the
    session's close) or ``UNKNOWN`` (the bars needed are not there). A horizon already graded is
    left alone: grading is written once.
    """
    if horizon_min not in GRADE_HORIZONS_MIN or grade not in ("done", "NA", "UNKNOWN"):
        return False
    col = f"{horizon_min}m"
    try:
        with write_lock():
            cur = conn.execute(
                f"UPDATE macd_rsi_bar SET fill_px=COALESCE(fill_px, ?), und_{col}=?,"
                f" ret_{col}_bp=?, grade_{col}=?, updated_at=?"
                f" WHERE day=? AND bar_ts=? AND grade_{col} IS NULL",
                (_num(fill_px), _num(exit_px), _num(ret_bp), grade, utcnow_iso(), day, bar_ts))
        return cur.rowcount > 0
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the underlying grade was not written: %s", exc)
        return False


def set_contract_grade(conn: sqlite3.Connection, *, day: str, bar_ts: str, horizon_min: int,
                       bid: float, at: dt.datetime) -> bool:
    """Record the picked contract's recorded bid at a horizon (from the live book, never modelled)."""
    if horizon_min not in GRADE_HORIZONS_MIN or _num(bid) is None:
        return False
    try:
        stamp = _utc(at, "at")
    except ValueError as exc:
        log.warning("macd_rsi_bar: %s", exc)
        return False
    col = f"{horizon_min}m"
    try:
        with write_lock():
            cur = conn.execute(
                f"UPDATE macd_rsi_bar SET bid_{col}=?, bid_{col}_at=?, updated_at=?"
                f" WHERE day=? AND bar_ts=? AND bid_{col} IS NULL",
                (float(bid), stamp, utcnow_iso(), day, bar_ts))
        return cur.rowcount > 0
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the contract grade was not written: %s", exc)
        return False


_STAMPS = ("bar_ts", "closes_at", "cycle_at", "bid_30m_at", "bid_60m_at", "recorded_at",
           "updated_at", "best_outcome_at")


def read_day(conn: sqlite3.Connection, day: dt.date) -> list[dict[str, Any]]:
    """Every bar row of one Eastern market date, oldest first, stamps shown in Eastern.

    Never raises: a missing table or a locked database is an empty list (the page says so).
    """
    try:
        with write_lock():
            rows = conn.execute("SELECT * FROM macd_rsi_bar WHERE day=? ORDER BY bar_ts",
                                (day.isoformat(),)).fetchall()
    except sqlite3.Error as exc:
        log.warning("macd_rsi_bar: the day could not be read: %s", exc)
        return []
    out = []
    for r in rows:
        d = dict(r)
        for key in _STAMPS:
            if d.get(key):
                with contextlib.suppress(ValueError):
                    d[key] = dt.datetime.fromisoformat(d[key]).astimezone(ET).isoformat()
        out.append(d)
    return out
