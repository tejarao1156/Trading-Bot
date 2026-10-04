"""Writing ``source_health``, which nothing was writing.

Measured on the operator's live ledger on 2026-09-19: **0 rows**. The
capability ladder computes a status for all 24 registered sources on every
cycle, the dashboard renders the current one, and the moment the process
restarts every observation it ever made is gone. No outage is reviewable after
the fact — not how long Cboe was down, not what it said while it was, not
whether the feed that answered on the cycle a trade was refused had been dead
for the previous hour.

**How often to write, decided from the numbers rather than by taste.**

Writing every source on every cycle was measured at ~1,300 chain-bearing cycles
a day on this ledger against 24 registered sources: ~31,200 writes a day to
record the same 24 facts, every one of them taking ``write_lock()`` — the same
lock the trading loop's own ledger writes take — and producing, because
``source_health`` is keyed on the source, exactly 24 rows at the end of it. All
of the cost, none of the history.

So the write happens on a **change of status**, and nowhere else:

* ``source_health`` is upserted with the state as it stood at the change, so
  ``updated_at`` means *when this state began*. A row reading ``dead`` at 14:03
  is a source that has been dead since 14:03, which is the question an operator
  actually asks.
* ``source_health_event`` gets the transition appended, so a **recovered**
  outage still has a record. Without it the current-state table overwrites the
  evidence at the exact moment the incident becomes reviewable.

``unknown`` is never written. A source nothing has asked is not a source that
failed — five feeds are disabled for robots.txt reasons and will never be
polled, and ``_register_sources`` already states the principle: "a source we
chose not to use is not evidence that the system is degraded." Recording the
absence of evidence as a health state would also turn every restart into a
burst of ``dead -> unknown -> healthy`` and fill the table with this process's
history instead of the sources'.

**Two honesty notes, stated rather than smoothed over.**

*Staleness is ``NULL`` when no content has ever been seen*, never 0. An absent
measurement read as a fresh one is the bid-size mistake.

*The error count does not measure an hour.* ``SourceHealth.errors_1h`` is
incremented on every failure and reset by nothing, so it is a count since the
process started asking. The declared column is named ``error_count_1h``, and
renaming a column in a shipped schema is not a display-only change, so the
count goes in under the schema's name and the event table records the same
number under the honest one, ``error_count``. A lifetime total read as an
hourly rate is a modelled number quoted as a measured one.

This writer is display-only. Nothing it writes is read by the engine, the risk
rules or the proposer, and ``test_nothing_in_the_trading_path_reads_the_
observability_tables`` fails the build if that changes.

**The capability ladder's level (IS-2).** ``capability_event`` is the third
table in this file's family: in the schema since the first commit, 0 rows, no
writer. ``record_capability_event`` appends one row each time the ladder's
held level, its target or its live reason changes; ``capability_events`` reads
them back. Measured on the four Webull sessions of 28 Sep - 1 Oct 2026, the
ladder sat at L3 for 73.5% of in-session cycles and the reason was thrown away
unless the held level moved. Same rules as above: display-only, idempotent on
a natural key, aware timestamps only, and it never raises.
"""

from __future__ import annotations

import datetime as dt
import logging
import sqlite3

from tbot.ops.health import SourceRegistry, Status
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = ["RECORDED_STATUSES", "capability_events", "outages",
           "record_capability_event", "record_source_health"]

RECORDED_STATUSES = (Status.HEALTHY, Status.DEGRADED, Status.DEAD)
"""The statuses that are evidence about a source.

``Status.UNKNOWN`` is deliberately absent: it says this process has not asked
yet, which is a fact about the process. See the module docstring.
"""

_CURRENT_SQL = """INSERT INTO source_health
     (source, last_success, last_failure, error_count_1h, staleness_s,
      status, detail, updated_at)
   VALUES (?,?,?,?,?,?,?,?)
   ON CONFLICT(source) DO UPDATE SET
     last_success=excluded.last_success, last_failure=excluded.last_failure,
     error_count_1h=excluded.error_count_1h,
     staleness_s=excluded.staleness_s, status=excluded.status,
     detail=excluded.detail, updated_at=excluded.updated_at"""

_EVENT_SQL = """INSERT OR IGNORE INTO source_health_event
     (source, at, status, previous, last_success, last_failure,
      error_count, staleness_s, detail)
   VALUES (?,?,?,?,?,?,?,?,?)"""


def _iso(ts: dt.datetime | None) -> str | None:
    """A timestamp as stored, or ``None``. Aware in, aware out.

    A naive datetime is an error rather than a default-to-UTC: a health record
    an hour wrong is an outage that reads as having ended before it began.
    """
    if ts is None:
        return None
    if ts.tzinfo is None:
        raise ValueError(f"health timestamp must be timezone-aware: {ts!r}")
    return ts.astimezone(dt.UTC).isoformat()


def _why(health, now: dt.datetime) -> str | None:
    """``detail`` as stored: the failure text, then what decided the status.

    The status is not decided by the wall-clock age this module stores in
    ``staleness_s``. It is decided by ``effective_staleness_s`` -- the age with
    the shut-market hours removed -- and, for a non-sparse source, by the count
    of 200s that parsed into nothing. Neither was persisted, and
    ``record_success`` clears ``detail``, so a weekend ``cboe_delayed`` row
    read ``healthy`` beside a stored age 133x its cadence, and an empty-body
    degradation read ``degraded`` with no cause. The rows contradicted
    themselves and ``tbot --status`` could not say why the ladder moved.

    Written into ``detail`` because that is the column ``tbot --status``
    already prints; ``staleness_s`` keeps its meaning, the wall clock.

    Never raises. The explanation is display-only: if it cannot be composed
    the row keeps the detail it had before, and the transition is not lost.
    """
    failure = health.detail or None
    try:
        parts = [failure] if failure else []
        wall = health.staleness_s(now)
        judged = health.effective_staleness_s(now)
        basis = health.staleness_basis(now)
        if health.sparse:
            # `staleness_basis` answers "no content yet" before "sparse" for
            # a feed that has never carried a timestamp -- `nasdaq_halts` on
            # a day with no halts -- and for a sparse feed that is not what
            # decided its status. Say what did.
            parts.append("sparse: judged on request success, not content age")
        elif wall is not None and judged is not None:
            parts.append(f"judged age {judged:.0f}s of {wall:.0f}s wall clock "
                         f"against a {health.expected_gap_s:.0f}s cadence: "
                         f"{basis}")
        else:
            parts.append(basis)
        n = int(health.consecutive_unusable)
        if n:
            parts.append(
                f"{n} consecutive empty bodies (counted; does not decide a "
                f"sparse source)" if health.sparse else
                f"{n} consecutive empty bodies (degrades at "
                f"{health.unusable_limit})")
        return "; ".join(parts) or None
    except Exception as exc:                          # display only
        log.debug("source health reason not derivable: %s: %s",
                  type(exc).__name__, exc)
        return failure


def _stored_statuses(conn: sqlite3.Connection) -> dict[str, str]:
    """What the store currently believes, in one query.

    Read from the table rather than remembered in a module global, so a
    restarted process does not re-announce every transition it has forgotten,
    and so two processes sharing a ledger cannot disagree about what has
    already been recorded.
    """
    rows = conn.execute("SELECT source, status FROM source_health").fetchall()
    # Indexed by position: this is also reachable on a connection `connect` did
    # not open, where a row is a plain tuple and `r["source"]` raises TypeError
    # rather than sqlite3.Error, which the caller's guard would not catch.
    return {str(r[0]): str(r[1]) for r in rows if len(r) > 1}


def record_source_health(conn: sqlite3.Connection, registry: SourceRegistry,
                         now: dt.datetime) -> list[str]:
    """Record every source whose status has changed. Returns their names.

    Nothing is written for a source whose status is what the store already
    holds, so a quiet session costs one ``SELECT`` of 24 rows a cycle and no
    writes at all.

    ``now`` is the cycle's own timestamp and must be timezone-aware. It is also
    the event's natural key alongside the source, so a retried cycle rewrites
    the same key rather than a second row.

    Never raises. A failure to record health must not stop a cycle trading.
    """
    try:
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        observed: list[tuple] = []
        with write_lock():
            stored = _stored_statuses(conn)
        for name, health in sorted(registry.sources.items()):
            status = health.status(now)
            if status not in RECORDED_STATUSES:
                continue
            previous = stored.get(name)
            if previous == str(status):
                continue
            stale = health.staleness_s(now)
            observed.append((
                name,
                _iso(now),
                str(status),
                previous,
                _iso(health.last_success),
                _iso(health.last_failure),
                # Not an hourly figure. See the module docstring.
                int(health.errors_1h),
                # None, never 0: a source that has never carried content has an
                # unknown age, and an unknown age read as zero is a dead feed
                # that looks fresh.
                None if stale is None else int(stale),
                # The failure text and what decided the status. See `_why`.
                _why(health, now),
            ))
    except Exception as exc:                          # never reaches the cycle
        log.warning("source health not derivable: %s: %s",
                    type(exc).__name__, exc)
        return []

    if not observed:
        return []

    try:
        with write_lock():
            conn.execute("BEGIN IMMEDIATE")
            try:
                for (name, at, status, previous, last_success, last_failure,
                     errors, stale, detail) in observed:
                    conn.execute(_CURRENT_SQL, (name, last_success,
                                                last_failure, errors, stale,
                                                status, detail, at))
                    conn.execute(_EVENT_SQL, (name, at, status, previous,
                                              last_success, last_failure,
                                              errors, stale, detail))
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise
    except Exception as exc:
        log.warning("source health write failed, nothing committed: %s: %s",
                    type(exc).__name__, exc)
        return []

    for row in observed:
        log.info("source health: %s %s -> %s%s", row[0],
                 row[3] or "first observation", row[2],
                 f" ({row[8]})" if row[8] else "")
    return [row[0] for row in observed]


def outages(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict]:
    """The most recent health transitions, newest first.

    The reader half of this module, so the rows are visible without opening a
    Python session: ``tbot --status`` prints them. A writer whose output only a
    developer can see is most of the way to a writer nobody reads, which is the
    defect this file exists to fix.

    Ordered by ``rowid`` rather than by ``at``, because ``at`` is TEXT and this
    repository has been bitten three times by ordering ISO timestamps as
    strings. Rows are appended in observation order, so the rowid *is* the
    order they were seen in, and no string comparison is involved.

    Never raises: an unmigrated or unreadable store answers ``[]``.
    """
    sql = ("SELECT source, at, status, previous, last_success, last_failure, "
           "error_count, staleness_s, detail FROM source_health_event "
           "ORDER BY rowid DESC LIMIT ?")
    try:
        with write_lock():
            rows = conn.execute(sql, (int(limit),)).fetchall()
    except Exception as exc:
        log.debug("source health events unreadable: %s: %s",
                  type(exc).__name__, exc)
        return []
    out = []
    for r in rows:
        out.append({
            "source": str(r[0]),
            # Parsed, not handed on as text. A caller that gets a datetime
            # cannot accidentally compare two of them as strings.
            "at": dt.datetime.fromisoformat(str(r[1])),
            "status": str(r[2]),
            "previous": None if r[3] is None else str(r[3]),
            "last_success": (None if r[4] is None
                             else dt.datetime.fromisoformat(str(r[4]))),
            "last_failure": (None if r[5] is None
                             else dt.datetime.fromisoformat(str(r[5]))),
            "error_count": int(r[6]),
            "staleness_s": None if r[7] is None else int(r[7]),
            "detail": None if r[8] is None else str(r[8]),
        })
    return out


_CAPABILITY_SQL = """INSERT INTO capability_event (at, level, reason)
   SELECT ?, ?, ?
   WHERE NOT EXISTS (SELECT 1 FROM capability_event WHERE at = ? AND level = ?)"""

CAPABILITY_REASON_LIMIT = 400
"""A reason can carry a broker's own exception text; bounded so a row cannot
grow without limit. The text is already in the log; it holds no credential."""

CAPABILITY_BUSY_TIMEOUT_MS = 100
"""How long the level write may wait for a ledger another connection holds
locked: 0.10 s, the exit-arm writes' budget (``engine.EXIT_ARMS_FLUSH_BUDGET_S``)."""

_capability_failure_logged = False
"""Has this run already said the level could not be recorded? Module state, so
once per process; a later success resets it."""


def _capability_failed(what: str, exc: Exception) -> None:
    """Say a level write failed: WARNING the first time in a run, DEBUG after."""
    global _capability_failure_logged
    first = not _capability_failure_logged
    _capability_failure_logged = True
    (log.warning if first else log.debug)("%s: %s: %s", what,
                                          type(exc).__name__, exc)


def _capability_recovered() -> None:
    """A write succeeded, so the next failure is news again."""
    global _capability_failure_logged
    _capability_failure_logged = False


def record_capability_event(conn: sqlite3.Connection, at: dt.datetime,
                            level, reason: str) -> bool:
    """Append one ladder reading, once. True when the row is on file.

    Idempotent on ``(at, level)`` with no unique index (so ``schema.sql`` is
    untouched): one ``INSERT ... WHERE NOT EXISTS`` is atomic under SQLite's
    write lock, and ``ix_capability_at`` serves the existence test. A retried
    cycle and two overlapping processes (a blue-green restart) therefore cannot
    duplicate a row.

    Returns True when the statement ran without error, **whether it inserted or
    found the row already there**, so a retried cycle does not leave the
    caller believing the record is missing. False only on an error: a naive
    ``at`` (a zone is never guessed), a level the table's CHECK refuses, a
    closed or unmigrated store, a ledger another connection holds locked.

    **The wait is bounded (IS-2-FOLLOW).** The connection carries a 5 s busy
    timeout for the trading loop's own writes; while another connection held the
    ledger's write lock this display write waited all of it, about 5.3 s, and
    retried every cycle. Inside the lock the timeout is cut to
    :data:`CAPABILITY_BUSY_TIMEOUT_MS` (0.10 s, the budget the exit-arm writes of
    EA-2-FOLLOW-1 use) and put back in a ``finally``, so a locked ledger costs
    this call at most about a tenth of a second and the connection leaves it
    exactly as it found it. The first failure in a run is a WARNING and the
    same failure again is DEBUG, until a success: about 1,440 identical lines a
    day otherwise.

    Never raises. A failure to record the level must not stop a cycle trading.
    """
    try:
        stamp = _iso(at)
        if stamp is None:
            raise ValueError("at must be a timezone-aware datetime")
        code = str(level)
        text = str(reason)[:CAPABILITY_REASON_LIMIT]
        with write_lock():
            patience = None
            try:
                patience = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
                conn.execute(f"PRAGMA busy_timeout = {CAPABILITY_BUSY_TIMEOUT_MS}")
                conn.execute(_CAPABILITY_SQL, (stamp, code, text, stamp, code))
            finally:
                if patience is not None:
                    try:
                        conn.execute(f"PRAGMA busy_timeout = {patience}")
                    except Exception as exc:
                        _capability_failed("the ledger's busy timeout could "
                                           "not be put back", exc)
        _capability_recovered()
        return True
    except Exception as exc:                          # never reaches the cycle
        _capability_failed("capability level not recorded", exc)
        return False


def capability_events(conn: sqlite3.Connection, *, limit: int = 20) -> list[dict]:
    """The most recent ladder readings, newest first.

    The reader half of ``record_capability_event``: ``tbot --status`` prints
    them. Ordered by ``rowid`` (the order they were seen in), never by the
    ISO text in ``at``. A row whose timestamp is not an aware ISO string is
    left out rather than guessed at.

    Never raises: an unmigrated or unreadable store answers ``[]``.
    """
    sql = ("SELECT at, level, reason FROM capability_event "
           "ORDER BY rowid DESC LIMIT ?")
    try:
        with write_lock():
            rows = conn.execute(sql, (int(limit),)).fetchall()
    except Exception as exc:
        log.debug("capability events unreadable: %s: %s",
                  type(exc).__name__, exc)
        return []
    out = []
    for r in rows:
        try:
            at = dt.datetime.fromisoformat(str(r[0]))
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        out.append({"at": at, "level": str(r[1]), "reason": str(r[2])})
    return out
