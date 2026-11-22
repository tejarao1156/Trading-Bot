"""Why a signal-desk signal was silent, counted per day (S-C7, 21 Nov 2026). Record only.

**The defect this exists for.** Three of the desk's five signals wrote no reading for days (``conviction`` and
``momentum`` since 12 Nov, ``negative_gamma`` never): they need the five-minute RSI at 70 and the day's maximum was 56.6.
That is the rule working on a market that fell or ranged, not a bug (``docs/audit/research/F-R1-...``), and nothing said
so: an operator could not tell "the rule says no" from "the feed broke" without redoing the study. The desk's what-if
recorder now carries one reason code per signal per cycle; this module keeps the count.

**Writer / cycle.** :func:`record_cycle`, called from ``tbot.learning.shadow.record_desk_shadow`` (itself called from
``Application._record_shadow_loop`` after the tick) with the entries ``propose_signal_desk`` staged this cycle. One
upsert per ``(Eastern date, signal, code)`` per cycle, inside the recorder's own guard.
**Reader / visible.** :func:`load_day`, read by the end-of-day review (``research.eod_review.desk_silence_lines``), one
line per signal. Nothing on the trading path reads it.
**Restart.** The table is on disk. The count is idempotent on a cycle: the same ``(day, signal, code)`` written again
with a ``last_at`` that is not later than the stored one changes nothing, so a replayed or retried flush of one cycle
cannot count it twice.
**Degraded periods.** A cycle the desk did not run writes nothing (no row is a cycle that did not happen, not a cycle
that was silent). The review says how many cycles the table counts.

Unknown is not silent: a reason that is not "the rule said no" (an unreadable chart, untradeable data, a signal that
raised) has a code of its own and is never counted as the rule saying no. The codes live beside the signals
(``tbot.shadow_learning.research.lab_signals``), so the reason and the rule cannot drift apart.

Never raises: a failed write is logged and costs this cycle's silence count and nothing else.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from tbot.compute.timeto import market_date
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = ["SilenceRow", "load_day", "record_cycle"]

DETAIL_CHARS = 200
"""The longest detail sentence stored. It carries one figure (an RSI, a histogram, a regime); a longer text is a defect
in the producer and is cut, never allowed to grow a row."""


@dataclass(frozen=True, slots=True)
class SilenceRow:
    """One ``(day, signal, code)`` count."""

    day: dt.date
    signal: str
    code: str
    n: int
    last_detail: str | None
    first_at: dt.datetime
    last_at: dt.datetime


def _utc(at: dt.datetime) -> str:
    if not isinstance(at, dt.datetime) or at.tzinfo is None:
        raise ValueError("the cycle clock must be a timezone-aware datetime")
    return at.astimezone(dt.UTC).isoformat()


def record_cycle(conn: sqlite3.Connection, entries: Iterable[tuple[str, str, str | None]], *,
                 cycle_at: dt.datetime) -> int:
    """Count one cycle's silence entries, ``(signal, code, detail)`` each. Returns the upserts that counted a cycle.

    The Eastern date of ``cycle_at`` is the day (the market's date is Eastern, never UTC). Two entries for the same
    ``(signal, code)`` in one cycle count once (the second is the same cycle's second look). A naive clock or a
    database error writes nothing and returns 0; it is logged, never raised."""
    try:
        stamp = _utc(cycle_at)
    except ValueError as exc:
        log.warning("signal desk silence: %s", exc)
        return 0
    day = market_date(cycle_at).isoformat()
    seen: set[tuple[str, str]] = set()
    counted = 0
    try:
        with write_lock():
            for signal, code, detail in entries:
                key = (str(signal), str(code))
                if key in seen or not key[0] or not key[1]:
                    continue
                seen.add(key)
                cur = conn.execute(
                    """INSERT INTO signal_desk_silence (day, signal, code, n, last_detail, first_at, last_at)
                       VALUES (?,?,?,1,?,?,?)
                       ON CONFLICT(day, signal, code) DO UPDATE SET
                         n = signal_desk_silence.n + 1,
                         last_detail = excluded.last_detail,
                         last_at = excluded.last_at
                       WHERE excluded.last_at > signal_desk_silence.last_at""",
                    (day, key[0], key[1], None if detail is None else str(detail)[:DETAIL_CHARS], stamp, stamp))
                counted += max(cur.rowcount, 0)
    except sqlite3.Error as exc:
        log.warning("signal desk silence: the cycle's reasons were not written: %s", exc)
        return 0
    return counted


def load_day(conn: sqlite3.Connection, day: dt.date) -> list[SilenceRow]:
    """Every ``(signal, code)`` count of the Eastern ``day``, signal then code. Raises ``sqlite3.Error`` when the table
    cannot be read (the caller says "could not be read", never an empty day). A row whose stamps cannot be placed (naive
    or unparsed) is left out rather than guessed into UTC."""
    rows = conn.execute(
        "SELECT signal, code, n, last_detail, first_at, last_at FROM signal_desk_silence WHERE day = ? "
        "ORDER BY signal, code", (day.isoformat(),)).fetchall()
    out: list[SilenceRow] = []
    for signal, code, n, detail, first_raw, last_raw in rows:
        try:
            first, last = dt.datetime.fromisoformat(first_raw), dt.datetime.fromisoformat(last_raw)
        except (TypeError, ValueError):
            continue
        if first.tzinfo is None or last.tzinfo is None:
            continue
        out.append(SilenceRow(day=day, signal=str(signal), code=str(code), n=int(n), last_detail=detail,
                              first_at=first, last_at=last))
    return out
