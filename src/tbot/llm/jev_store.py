"""The Jev view's own table, in the sidecar's own file, behind its own lock.

``llm.sqlite3`` already holds the gate's spend ledger. The view's rows live in the
same file and nowhere near the trading ledger: a view is an observation about a
model, not a fact about the book, and the file is opened with the same WAL,
200 ms busy timeout and 0600 mode as the spend ledger (``open_llm_db``). This
module opens ITS OWN connection and serialises it with ITS OWN lock, so a slow
write here can never hold the spend ledger's reservation lock, and a reader (the
dashboard, the status script) opens the file ``mode=ro``.

Rules, each from a mistake paid for elsewhere in this repository:

* **Idempotent on the natural key.** ``(subject, phase)`` is the primary key and a
  begin is ``INSERT OR IGNORE``: a restart, a retry or a second pass cannot make a
  second row for the same subject and phase.
* **A view is finalised once.** ``UPDATE ... WHERE status='PENDING'`` and the row
  count is checked, so a late reply can never overwrite the first outcome.
* **A grade is written once.** ``WHERE graded=0``; grading is a pure function of
  the answer and the recorded prices, so a regrade would only ever disagree with a
  price that was edited.
* **A restart never re-asks.** On boot every row still PENDING is finalised
  MISSED / ``LOST_RESTART``. The reply (if any) is gone with the process, and the
  deterministic call key makes the spend ledger refuse a second send anyway.
* **A background thread cannot use another thread's connection.** The connection
  is opened ``check_same_thread=False`` and every statement runs under the lock.
* **Every instant is timezone-aware Eastern text.** A naive datetime is refused.

WRITER / CYCLE: :mod:`tbot.llm.shadow`, in the sidecar, on every pass.
READER / VISIBLE: :mod:`tbot.llm.jev_board` (the board file, written from these
rows), :mod:`tbot.llm.jev_grade` callers, and ``scripts/llm_shadow.py --report``.
RESTART: rows are on disk; PENDING ones become LOST_RESTART; graded rows stay.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import sqlite3
import threading
import time
from collections.abc import Iterable
from pathlib import Path

from tbot.llm.shadow_views import JevAnswer
from tbot.llm.spend import LlmDbError, open_llm_db, open_llm_db_readonly
from tbot.market_calendar import ET

__all__ = [
    "BUSY_RETRIES",
    "FLOOR_N",
    "SCHEMA",
    "JevStore",
    "StoreBusy",
    "iso_et",
    "parse_et",
    "read_report",
]

FLOOR_N = 30
"""Observations before a hit rate is a finding (CLAUDE.md section 5)."""

BUSY_RETRIES = 3

SCHEMA = """
CREATE TABLE IF NOT EXISTS jev_view (
    subject TEXT NOT NULL,
    phase TEXT NOT NULL CHECK (phase IN ('preopen','session')),
    kind TEXT NOT NULL CHECK (kind IN ('news','drive')),
    market_date TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('PENDING','ANSWERED','MISSED')),
    reason TEXT NOT NULL DEFAULT '',
    word TEXT CHECK (word IS NULL OR word IN ('yes','no','unclear')),
    confidence INTEGER CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 100)),
    asked_at TEXT NOT NULL,
    answered_at TEXT,
    latency_ms INTEGER,
    served_model TEXT,
    prompt_version TEXT NOT NULL,
    state_text TEXT NOT NULL,
    state_sha256 TEXT NOT NULL,
    call_key TEXT NOT NULL,
    graded INTEGER NOT NULL DEFAULT 0,
    entry_at TEXT,
    entry_spot REAL,
    exit_at TEXT,
    exit_spot REAL,
    ret_bp REAL,
    outcome TEXT,
    unresolved_reason TEXT,
    scored INTEGER,
    graded_at TEXT,
    PRIMARY KEY (subject, phase)
);
CREATE INDEX IF NOT EXISTS jev_view_day ON jev_view (market_date, status);
CREATE TABLE IF NOT EXISTS jev_story_member (
    story_key TEXT NOT NULL,
    title_hash TEXT NOT NULL,
    market_date TEXT NOT NULL,
    PRIMARY KEY (story_key, title_hash)
);
CREATE INDEX IF NOT EXISTS jev_story_member_hash ON jev_story_member (market_date, title_hash);
"""

_REQUIRED = {
    "jev_view": {
        "subject", "phase", "kind", "market_date", "status", "reason", "word", "confidence",
        "asked_at", "answered_at", "latency_ms", "served_model", "prompt_version",
        "state_text", "state_sha256", "call_key", "graded", "entry_at", "entry_spot",
        "exit_at", "exit_spot", "ret_bp", "outcome", "unresolved_reason", "scored",
        "graded_at"},
    "jev_story_member": {"story_key", "title_hash", "market_date"},
}


class StoreBusy(RuntimeError):
    """The file stayed locked through every retry. The caller's pass records it and
    the next pass tries again; the loop never raises."""


def iso_et(ts: dt.datetime) -> str:
    """Eastern ISO text with its offset. A naive datetime is an error, not a guess."""
    if not isinstance(ts, dt.datetime) or ts.tzinfo is None:
        raise ValueError("timestamp must be timezone-aware")
    return ts.astimezone(ET).isoformat(timespec="seconds")


def parse_et(text: str | None) -> dt.datetime | None:
    """The aware instant in ``text``, or ``None``. A naive stamp is not accepted."""
    if not text:
        return None
    try:
        parsed = dt.datetime.fromisoformat(text)
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo is not None else None


class JevStore:
    """The view table. One connection per process, serialised by one lock."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self._lock = threading.Lock()
        self._conn: sqlite3.Connection | None = None
        self._open()

    def _open(self) -> None:
        conn = open_llm_db(self.path)
        try:
            conn.executescript(SCHEMA)
            for table, wanted in _REQUIRED.items():
                have = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                missing = sorted(wanted - have)
                if missing:
                    raise LlmDbError(f"{table} is missing columns {missing}")
        except Exception:
            conn.close()
            raise
        self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    # -------------------------------------------------------------- plumbing
    def _exec(self, sql: str, params: Iterable = (), *, fetch: bool = False
              ) -> tuple[int, list[dict]]:
        """One statement, and its rows when asked, under ONE acquisition of the lock;
        retried briefly while the file is busy. ``(rowcount, rows)``."""
        last: Exception | None = None
        for attempt in range(BUSY_RETRIES):
            with self._lock:
                if self._conn is None:
                    raise StoreBusy("the view store is closed")
                try:
                    cur = self._conn.execute(sql, tuple(params))
                    if fetch:
                        names = [d[0] for d in cur.description or ()]
                        return -1, [dict(zip(names, row, strict=True))
                                    for row in cur.fetchall()]
                    return max(cur.rowcount, 0), []
                except sqlite3.OperationalError as exc:
                    last = exc
                    if "locked" not in str(exc) and "busy" not in str(exc):
                        raise
            time.sleep(0.05 * (attempt + 1))
        raise StoreBusy(f"the llm file stayed busy: {last}")

    def _run(self, sql: str, params: Iterable = ()) -> int:
        return self._exec(sql, params)[0]

    def _rows(self, sql: str, params: Iterable = ()) -> list[dict]:
        return self._exec(sql, params, fetch=True)[1]

    # ----------------------------------------------------------------- writes
    def begin(self, *, subject: str, phase: str, kind: str, market_date: dt.date,
              asked_at: dt.datetime, prompt_version: str, state_text: str,
              call_key: str) -> bool:
        """Write the PENDING row before anything is sent. ``False`` when the natural
        key already has a row: the subject is not asked twice."""
        changed = self._run(
            "INSERT OR IGNORE INTO jev_view (subject, phase, kind, market_date, status,"
            " asked_at, prompt_version, state_text, state_sha256, call_key)"
            " VALUES (?,?,?,?,'PENDING',?,?,?,?,?)",
            (subject, phase, kind, market_date.isoformat(), iso_et(asked_at),
             prompt_version, state_text,
             hashlib.sha256(state_text.encode()).hexdigest(), call_key))
        return changed == 1

    def answered(self, subject: str, phase: str, *, answer: JevAnswer,
                 answered_at: dt.datetime, latency_ms: int | None,
                 served_model: str | None) -> bool:
        changed = self._run(
            "UPDATE jev_view SET status='ANSWERED', word=?, confidence=?, answered_at=?,"
            " latency_ms=?, served_model=? WHERE subject=? AND phase=? AND status='PENDING'",
            (answer.word.value, answer.confidence, iso_et(answered_at), latency_ms,
             served_model, subject, phase))
        return changed == 1

    def missed(self, subject: str, phase: str, *, reason: str,
               answered_at: dt.datetime | None = None, latency_ms: int | None = None,
               served_model: str | None = None) -> bool:
        changed = self._run(
            "UPDATE jev_view SET status='MISSED', reason=?, answered_at=?, latency_ms=?,"
            " served_model=? WHERE subject=? AND phase=? AND status='PENDING'",
            (reason[:120], iso_et(answered_at) if answered_at else None, latency_ms,
             served_model, subject, phase))
        return changed == 1

    def withdraw(self, subject: str, phase: str) -> bool:
        """Remove a PENDING row that never left the machine (a transient refusal), so
        the next pass may ask. Never touches a finalised row."""
        changed = self._run("DELETE FROM jev_view WHERE subject=? AND phase=? AND status='PENDING'",
                        (subject, phase))
        return changed == 1

    def sweep_lost_restart(self) -> int:
        """Finalise every PENDING row MISSED / LOST_RESTART. Run once, at boot: no
        process is mid-send then, and none is ever re-sent."""
        changed = self._run(
            "UPDATE jev_view SET status='MISSED', reason='LOST_RESTART' WHERE status='PENDING'")
        return changed

    def write_grade(self, subject: str, phase: str, *, outcome: str,
                    unresolved_reason: str | None, entry_at: dt.datetime | None,
                    entry_spot: float | None, exit_at: dt.datetime | None,
                    exit_spot: float | None, ret_bp: float | None, scored: int | None,
                    graded_at: dt.datetime) -> bool:
        changed = self._run(
            "UPDATE jev_view SET graded=1, outcome=?, unresolved_reason=?, entry_at=?,"
            " entry_spot=?, exit_at=?, exit_spot=?, ret_bp=?, scored=?, graded_at=?"
            " WHERE subject=? AND phase=? AND graded=0 AND status='ANSWERED'",
            (outcome, unresolved_reason, iso_et(entry_at) if entry_at else None,
             entry_spot, iso_et(exit_at) if exit_at else None, exit_spot, ret_bp, scored,
             iso_et(graded_at), subject, phase))
        return changed == 1

    def record_unasked(self, *, subject: str, kind: str, phase: str, market_date: dt.date,
                       at: dt.datetime, reason: str) -> bool:
        """A subject that exists but was never asked, recorded MISSED with the reason
        (a drive fire that happened with no view asked before it). Idempotent."""
        changed = self._run(
            "INSERT OR IGNORE INTO jev_view (subject, phase, kind, market_date, status, reason,"
            " asked_at, prompt_version, state_text, state_sha256, call_key)"
            " VALUES (?,?,?,?,'MISSED',?,?,'','',?,'')",
            (subject, phase, kind, market_date.isoformat(), reason[:120], iso_et(at),
             hashlib.sha256(b"").hexdigest()))
        return changed == 1

    # ------------------------------------------------------------------ reads
    def calls_in_last_hour(self, use: str, model_id: str, now: dt.datetime) -> int:
        """Calls the GATE counts toward its rolling hourly cap: its own ``llm_call``
        rows, its own states, its own window. Read, never written."""
        since = (now.astimezone(dt.UTC) - dt.timedelta(minutes=60)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ")
        rows = self._rows(
            "SELECT COUNT(*) AS n FROM llm_call WHERE use=? AND model_id=?"
            " AND state IN ('RESERVED','SETTLED','UNKNOWN') AND requested_at_utc > ?",
            (use, model_id, since))
        return int(rows[0]["n"])

    def count_views(self, market_date: dt.date, kind: str, phase: str) -> int:
        rows = self._rows("SELECT COUNT(*) AS n FROM jev_view WHERE market_date=? AND kind=?"
                          " AND phase=? AND call_key != ''",
                          (market_date.isoformat(), kind, phase))
        return int(rows[0]["n"])

    def view(self, subject: str, phase: str) -> dict | None:
        rows = self._rows("SELECT * FROM jev_view WHERE subject=? AND phase=?",
                          (subject, phase))
        return rows[0] if rows else None

    def asked_on(self, subject: str, market_date: dt.date) -> bool:
        """Whether this subject has a row in any phase that market date. One story is
        asked once a day, whichever phase reached it first."""
        rows = self._rows("SELECT 1 AS n FROM jev_view WHERE subject=? AND market_date=?"
                          " LIMIT 1", (subject, market_date.isoformat()))
        return bool(rows)

    def answered_rows(self, market_date: dt.date | None = None, *, limit: int = 200) -> list[dict]:
        if market_date is None:
            return self._rows("SELECT * FROM jev_view WHERE status='ANSWERED'"
                              " ORDER BY asked_at DESC LIMIT ?", (limit,))
        return self._rows("SELECT * FROM jev_view WHERE status='ANSWERED' AND market_date=?"
                          " ORDER BY asked_at DESC LIMIT ?", (market_date.isoformat(), limit))

    def ungraded(self, limit: int = 100) -> list[dict]:
        return self._rows("SELECT * FROM jev_view WHERE status='ANSWERED' AND graded=0"
                          " ORDER BY asked_at LIMIT ?", (limit,))

    def counts(self, market_date: dt.date | None = None) -> dict[str, int]:
        where, params = ("", ())
        if market_date is not None:
            where, params = (" WHERE market_date=?", (market_date.isoformat(),))
        out = {"ANSWERED": 0, "MISSED": 0, "PENDING": 0}
        for row in self._rows(f"SELECT status, COUNT(*) AS n FROM jev_view{where}"
                              " GROUP BY status", params):
            out[row["status"]] = row["n"]
        return out

    def record(self) -> dict:
        """The graded record, never a finding below :data:`FLOOR_N` scored views."""
        rows = self._rows(
            "SELECT scored, COUNT(*) AS n FROM jev_view WHERE graded=1 AND scored IS NOT NULL"
            " GROUP BY scored")
        by = {r["scored"]: r["n"] for r in rows}
        right, wrong = by.get(1, 0), by.get(0, 0)
        n = right + wrong
        unresolved = self._rows(
            "SELECT COUNT(*) AS n FROM jev_view WHERE graded=1 AND outcome='UNRESOLVED'")[0]["n"]
        return {"scored": n, "right": right, "wrong": wrong, "unresolved": unresolved,
                "sufficient": n >= FLOOR_N,
                "text": (f"{right} of {n} right" if n >= FLOOR_N
                         else f"insufficient (n={n} of {FLOOR_N})")}

    # ---------------------------------------------------------- story identity
    def story_key_for(self, title_hashes: Iterable[str], market_date: dt.date) -> str:
        """A story key that survives a cluster growing and a cluster id changing.

        A candidate that shares at least one headline hash with a story already held
        for the same market date IS that story. A new story's key is the hash of its
        earliest six sorted hashes, and every one of its hashes is remembered.
        """
        hashes = sorted({h for h in title_hashes if h})
        if not hashes:
            raise ValueError("a story needs at least one headline hash")
        day = market_date.isoformat()
        marks = ",".join("?" for _ in hashes)
        rows = self._rows(
            f"SELECT story_key FROM jev_story_member WHERE market_date=? AND title_hash IN ({marks})"
            " ORDER BY story_key LIMIT 1", (day, *hashes))
        if rows:
            key = rows[0]["story_key"]
        else:
            key = hashlib.sha256("|".join(hashes[:6]).encode()).hexdigest()[:20]
        for h in hashes:
            self._run("INSERT OR IGNORE INTO jev_story_member (story_key, title_hash,"
                      " market_date) VALUES (?,?,?)", (key, h, day))
        return key


def read_report(path: str | Path, *, limit: int = 20) -> dict:
    """The record, read from disk ``mode=ro``: nothing is created, nothing is written.

    ``{"available": False, "note": ...}`` when the file is absent or has no view
    table yet. The hit rate is a finding only past :data:`FLOOR_N` scored views;
    below it the text says ``insufficient (n=k of 30)``.
    """
    target = Path(path)
    if not target.exists():
        return {"available": False, "note": f"{target.name} does not exist yet"}
    try:
        conn = open_llm_db_readonly(target)
    except sqlite3.Error as exc:
        return {"available": False, "note": f"not readable ({type(exc).__name__})"}
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "jev_view" not in names:
            return {"available": False, "note": "no Jev view has been recorded yet"}
        counts = {"ANSWERED": 0, "MISSED": 0, "PENDING": 0}
        for status, n in conn.execute("SELECT status, COUNT(*) FROM jev_view GROUP BY status"):
            counts[status] = n
        by = dict(conn.execute(
            "SELECT scored, COUNT(*) FROM jev_view WHERE graded=1 AND scored IS NOT NULL"
            " GROUP BY scored").fetchall())
        right, wrong = by.get(1, 0), by.get(0, 0)
        n = right + wrong
        unresolved = conn.execute(
            "SELECT COUNT(*) FROM jev_view WHERE graded=1 AND outcome='UNRESOLVED'"
        ).fetchone()[0]
        recent = [dict(zip(("subject", "phase", "status", "word", "confidence", "outcome",
                            "reason", "asked_at"), row, strict=True))
                  for row in conn.execute(
                      "SELECT subject, phase, status, word, confidence, outcome, reason,"
                      " asked_at FROM jev_view ORDER BY asked_at DESC LIMIT ?", (limit,))]
        return {
            "available": True, "counts": counts, "scored": n, "right": right, "wrong": wrong,
            "unresolved": unresolved, "sufficient": n >= FLOOR_N,
            "record": (f"{right} of {n} right" if n >= FLOOR_N
                       else f"insufficient (n={n} of {FLOOR_N})"),
            "recent": recent}
    except sqlite3.Error as exc:
        return {"available": False, "note": f"not readable ({type(exc).__name__})"}
    finally:
        conn.close()
