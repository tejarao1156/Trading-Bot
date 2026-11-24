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

**Fates (F10, 24 Nov 2026), in the same table.** S-C7 says why a SIGNAL read nothing; it does not say what became of a signal
that DID read. Each directional reading of a cycle gets exactly one FATE, one code of the closed set :data:`FATE_CODES`
(the desk's own decisions, and the recorder's: a row written, displaced, over the ceiling ...), counted per ``(day, tag)``
under ``code = "fate:" + fate``. The tag is the reading's own (a mirror is ``<name>_inverted``), not the signal's. No new
table and no schema change. **The seam:** :func:`load_day` leaves every ``fate:`` row out, so the two readers of S-C7
(``eod_review.desk_silence_lines``, ``rule_review.desk_conditions``) print what they printed before; the fates are read only
by :func:`load_fate_day`. Without the seam each fate would print as an unknown silent signal and count as a
``desk.silent_constant`` condition. A fate row is never a measurement of a rule: it counts what happened to a reading.
**A tag's fate counts once a cycle, whatever its code** (:func:`record_fates`): a replayed flush that read the row as
already on file must not count the cycle a second time under another code.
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

__all__ = ["FATE_CODES", "FATE_PREFIX", "NO_CONTRACT_STAGES", "FateRow", "SilenceRow", "load_day", "load_fate_day",
           "record_cycle", "record_fates"]

DETAIL_CHARS = 200
"""The longest detail sentence stored. It carries one figure (an RSI, a histogram, a regime); a longer text is a defect
in the producer and is cut, never allowed to grow a row."""


FATE_PREFIX = "fate:"
"""The prefix that marks a fate in the ``code`` column. ``load_day`` leaves every row that starts with it out."""

NO_CONTRACT_STAGES: tuple[str, ...] = (
    "no_side_rows", "no_actionable_score", "over_cap", "unpriced", "limit_refused", "friction_unknown",
    "cost_gate_refused", "qty_zero")
"""How far a candidate contract got in the desk's own walk (``signal_desk._best_intent``), nearest first. The furthest one any
candidate reached is the nearest miss: ``no_side_rows`` (no contract of the side after the cost gate and the cap),
``no_actionable_score`` (ranked, none actionable at the bar), ``over_cap`` (the ask over the cap), ``unpriced`` (no quote or
no repricer answer), ``limit_refused`` (the market asks above fair value), ``friction_unknown``, ``cost_gate_refused`` (on the
real limit) and ``qty_zero``. The order is the order of the checks; the desk keeps its own copy and a test pins the two."""

FATE_CODES: tuple[str, ...] = (
    # decided by the desk (``propose_signal_desk``)
    "cleared_intent", "cleared_held", "cleared_no_contract", "cleared_pricing_error",
    "under_shadow_bar",
    *(f"no_contract:{stage}" for stage in NO_CONTRACT_STAGES),
    "stage_fault",
    # decided by the recorder (``stage_desk_shadow`` and ``record_desk_shadow``)
    "duplicate_contract_in_cycle", "view_unreadable",
    "row_written", "row_updated", "over_ceiling", "displaced", "write_failed",
)
"""The closed set of fates. A code outside it is never written (:func:`record_fates` logs and drops it), so a reader that
sums the codes never meets one it does not know. ``tests/test_a_desk_reading_left_no_row_and_no_reason.py`` pins every code
any producer can emit to this tuple."""

_FATE_SET = frozenset(FATE_CODES)


@dataclass(frozen=True, slots=True)
class FateRow:
    """One ``(day, tag, fate)`` count."""

    day: dt.date
    tag: str
    fate: str
    n: int
    last_detail: str | None
    first_at: dt.datetime
    last_at: dt.datetime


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


def record_fates(conn: sqlite3.Connection, entries: Iterable[tuple[str, str, str | None]], *,
                 cycle_at: dt.datetime) -> int:
    """Count one cycle's fates, ``(tag, fate, detail)`` each, under ``fate:<fate>``. Returns the upserts that counted.

    A fate not in :data:`FATE_CODES`, or with no tag, is logged and left out. **A tag's fate counts once for a cycle,
    whatever its code:** when any fate row of this ``(day, tag)`` already carries a ``last_at`` at or after this cycle's
    clock, the cycle is already counted (the same flush written again, or a retry that read the written row as an update)
    and nothing is added; the second fate of one tag in one batch is therefore dropped, the first stands. The Eastern date
    of ``cycle_at`` is the day. A naive clock or a database error writes nothing and returns 0; it is logged, never
    raised."""
    try:
        stamp = _utc(cycle_at)
    except ValueError as exc:
        log.warning("signal desk fates: %s", exc)
        return 0
    day = market_date(cycle_at).isoformat()
    counted = 0
    refused: list[str] = []
    try:
        with write_lock():
            for tag, fate, detail in entries:
                tag, fate = str(tag), str(fate)
                if not tag or fate not in _FATE_SET:
                    refused.append(f"{tag!r}:{fate!r}")
                    continue
                prior = conn.execute(
                    "SELECT max(last_at) FROM signal_desk_silence WHERE day = ? AND signal = ? AND substr(code, 1, ?) = ?",
                    (day, tag, len(FATE_PREFIX), FATE_PREFIX)).fetchone()[0]
                if prior is not None and prior >= stamp:
                    continue
                cur = conn.execute(
                    """INSERT INTO signal_desk_silence (day, signal, code, n, last_detail, first_at, last_at)
                       VALUES (?,?,?,1,?,?,?)
                       ON CONFLICT(day, signal, code) DO UPDATE SET
                         n = signal_desk_silence.n + 1,
                         last_detail = excluded.last_detail,
                         last_at = excluded.last_at
                       WHERE excluded.last_at > signal_desk_silence.last_at""",
                    (day, tag, FATE_PREFIX + fate, None if detail is None else str(detail)[:DETAIL_CHARS], stamp, stamp))
                counted += max(cur.rowcount, 0)
    except sqlite3.Error as exc:
        log.warning("signal desk fates: the cycle's fates were not written: %s", exc)
        return 0
    if refused:
        log.warning("signal desk fates: %d fate(s) not in the closed set were not written: %s", len(refused),
                    ", ".join(refused[:5]))
    return counted


def load_day(conn: sqlite3.Connection, day: dt.date) -> list[SilenceRow]:
    """Every ``(signal, code)`` count of the Eastern ``day``, signal then code. Raises ``sqlite3.Error`` when the table
    cannot be read (the caller says "could not be read", never an empty day). A row whose stamps cannot be placed (naive
    or unparsed) is left out rather than guessed into UTC. **The rows of the fates (``fate:`` codes) are never returned**
    (F10): they count what became of a reading, not why a signal read nothing, and the readers of this function would print
    each as a silent signal; :func:`load_fate_day` reads them."""
    rows = conn.execute(
        "SELECT signal, code, n, last_detail, first_at, last_at FROM signal_desk_silence "
        "WHERE day = ? AND substr(code, 1, ?) != ? ORDER BY signal, code",
        (day.isoformat(), len(FATE_PREFIX), FATE_PREFIX)).fetchall()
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


def load_fate_day(conn: sqlite3.Connection, day: dt.date) -> list[FateRow]:
    """Every ``(tag, fate)`` count of the Eastern ``day``, tag then fate (the code without its prefix). Raises
    ``sqlite3.Error`` when the table cannot be read (the caller says "could not be read", never an empty day). A row whose
    stamps cannot be placed is left out rather than guessed into UTC."""
    rows = conn.execute(
        "SELECT signal, code, n, last_detail, first_at, last_at FROM signal_desk_silence "
        "WHERE day = ? AND substr(code, 1, ?) = ? ORDER BY signal, code",
        (day.isoformat(), len(FATE_PREFIX), FATE_PREFIX)).fetchall()
    out: list[FateRow] = []
    for tag, code, n, detail, first_raw, last_raw in rows:
        try:
            first, last = dt.datetime.fromisoformat(first_raw), dt.datetime.fromisoformat(last_raw)
        except (TypeError, ValueError):
            continue
        if first.tzinfo is None or last.tzinfo is None:
            continue
        out.append(FateRow(day=day, tag=str(tag), fate=str(code)[len(FATE_PREFIX):], n=int(n), last_detail=detail,
                           first_at=first, last_at=last))
    return out
