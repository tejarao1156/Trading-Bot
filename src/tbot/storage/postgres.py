"""Postgres mirror, with a local queue so it can never stop the bot trading.

The operator asked for the data to live in Postgres tables rather than in Python
code. It does, and the important word in this module is *mirror*.

**Local disk stays the system of record.** SQLite is written first and
synchronously; Postgres receives a copy afterwards, from a queue. That ordering
is the standing rule -- "local disk is the primary store, Postgres is a mirror,
the bot runs indefinitely without it" -- and it is not a preference. Supabase is
a network hop across the public internet to us-west-2; a trading loop with a
60-second budget cannot have a remote database on its critical path. Measured
from this machine, the connection is quick (0.59s to a live session) and that is
exactly the number that makes the mistake tempting.

So a write that cannot reach Postgres is queued on disk and replayed later, and
the loop never learns it failed. The queue is bounded: past the cap the oldest
rows are dropped and the drop is counted and logged, because an unbounded queue
during a long outage becomes a disk-space failure -- a second outage caused by
the handling of the first.

**Three properties of the endpoint, each of which fails at runtime if missed.**
Port 6543 is PgBouncer in *transaction* mode, so server-side prepared statements
do not survive between statements and ``prepare_threshold=None`` is mandatory;
LISTEN/NOTIFY, advisory locks and session-scoped temp tables are unavailable, and
nothing here uses them. The TLS certificate does not verify against public roots
because Supabase uses its own CA, so the DSN carries ``sslmode=require`` --
encrypted, unverified, and stated rather than silently defaulted. And the
password contains ``@``, which must be percent-encoded as ``%40`` in a URI or
authentication fails in a way that looks like a wrong password.

**Every write is idempotent** on the same natural keys SQLite uses, so a replay
after a restart cannot duplicate a row. That is what makes the queue safe to
drain more than once, which it will be.

**A dead endpoint is dialled on a breaker, not on every call.** ``connect``
returned False without remembering, so one cycle that wrote a row and then
drained the queue dialled twice, each attempt bounded only by
``connect_timeout``. Measured with the driver stubbed: 20 dials across 10
cycles, at 10 seconds apiece, which is 10-20 seconds of a 60-second budget spent
on the one store this module's first paragraph says the bot runs indefinitely
without. The standing rule asks for a timeout *and* a breaker; there was only a
timeout.
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import sqlite3
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

__all__ = ["PostgresMirror", "load_dotenv", "to_postgres_schema"]

MAX_QUEUE_ROWS = 50_000
"""Bounded on purpose.

At roughly one chain summary a minute plus decisions and rejections, this is
several weeks of outage. Past it the oldest rows go and the loss is counted:
an unbounded queue turns a Supabase outage into a disk-space failure on this
machine, which is a second outage caused by handling the first.
"""


def load_dotenv(path: str | Path = ".env") -> int:
    """Read ``.env`` into the environment without overwriting what is set.

    Existing environment variables win, so a value exported for one run is not
    silently replaced by a stale file.
    """
    p = Path(path)
    if not p.exists():
        return 0
    loaded = 0
    for line in p.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded += 1
    return loaded


# Column names that are reserved words in Postgres but not in SQLite. The
# schema uses `right` for the option right, which Postgres parses as the RIGHT
# join keyword unless quoted -- so it is quoted, everywhere, rather than renamed.
_RESERVED = ("right", "end", "order", "user", "check", "window")


def to_postgres_schema(sqlite_sql: str) -> str:
    """Translate the SQLite schema into Postgres DDL.

    A function with a test rather than an inline chain of replacements, because
    the two dialects diverge in ways that fail loudly in some places and quietly
    in others. Quietly is the dangerous half:

    * ``PRAGMA`` is not SQL at all to Postgres and stops the whole script.
    * ``INTEGER PRIMARY KEY AUTOINCREMENT`` is a rowid alias in SQLite and a
      syntax error in Postgres; ``BIGSERIAL`` is the equivalent.
    * ``REAL`` exists in both and means different things -- 4 bytes in Postgres
      against 8 in SQLite. Left alone it silently halves the precision of every
      price, greek and gamma level in the mirror, which is the kind of defect
      that shows up months later as a reconciliation that nearly matches.
    * ``TEXT`` timestamps stay ``TEXT``. They hold ISO-8601 strings written by
      the local store, and converting them to ``TIMESTAMPTZ`` here would make
      the mirror disagree with its source about what was recorded.
    * ``right`` is a reserved word in Postgres and an ordinary identifier in
      SQLite.
    """
    out = []
    for line in sqlite_sql.splitlines():
        if line.strip().upper().startswith("PRAGMA"):
            continue
        line = line.replace("INTEGER PRIMARY KEY AUTOINCREMENT",
                            "BIGSERIAL PRIMARY KEY")
        # Word-boundary so `spread_fraction REAL` is caught and a column named
        # `realised_pnl` is not.
        line = re.sub(r"\bREAL\b", "DOUBLE PRECISION", line)
        for word in _RESERVED:
            line = re.sub(rf"(?<![\"\w])({word})(?=\s+(TEXT|INTEGER|DOUBLE|"
                          rf"BIGSERIAL|BOOLEAN|IN\b))", r'"\1"', line,
                          flags=re.IGNORECASE)
        out.append(line)
    return "\n".join(out)


@dataclass
class PostgresMirror:
    """A best-effort copy of the local store, queued when unreachable.

    Never raises to the caller. A mirror that can take down the loop it mirrors
    is worse than no mirror, and every method here returns a bool rather than
    signalling by exception.
    """

    dsn: str | None = None
    queue_path: Path | None = None
    enabled: bool = True
    _conn: Any = None
    _lock: threading.Lock = field(default_factory=threading.Lock)
    dropped: int = 0
    """Rows lost to the queue cap. Reported, never silently absorbed."""

    clock: Callable[[], float] = time.monotonic
    connect_timeout_s: float = 5.0
    """Bounded well under the cycle. Measured from this machine, a live Supabase
    session opens in 0.59s; the previous 10 was sixteen times that and a sixth of
    the whole 60-second budget."""
    retry_base_s: float = 60.0
    """One cycle. Dialling a dead endpoint more often than the loop runs cannot
    make the mirror catch up any sooner, and each attempt is paid for out of the
    cycle that made it."""
    retry_cap_s: float = 900.0
    """Fifteen minutes. The queue holds weeks, so a long outage can be checked
    rarely; the cap exists so recovery is still noticed without an operator."""
    failed_connects: int = 0
    _retry_at: float = 0.0

    def __post_init__(self) -> None:
        if self.dsn is None:
            self.dsn = os.environ.get("SUPABASE_DB_URL") or None
        if not self.dsn:
            self.enabled = False
            log.info("no SUPABASE_DB_URL; running on local storage only")
        if self.queue_path is not None:
            self._ensure_queue()

    # ------------------------------------------------------------- connection
    def connect(self) -> bool:
        """Open a connection, or report that it could not be opened.

        ``prepare_threshold=None`` is not optional on port 6543: the transaction
        pooler hands each transaction a different backend, so a prepared
        statement from an earlier one does not exist and every statement after
        the first fails.
        """
        if not self.enabled or not self.dsn:
            return False
        if self._conn is not None and not getattr(self._conn, "closed", True):
            return True
        if self.clock() < self._retry_at:
            # Held off, not down: the last dial failed and the next is not due.
            # Without this a cycle that wrote a row and then drained the queue
            # dialled a dead host twice, and paid the connect timeout each time.
            return False
        try:
            import psycopg
        except ImportError:
            log.warning("psycopg is not installed; the mirror is off")
            self.enabled = False
            return False
        try:
            self._conn = psycopg.connect(
                self.dsn, prepare_threshold=None,
                connect_timeout=self.connect_timeout_s, autocommit=True)
            self.failed_connects = 0
            self._retry_at = 0.0
            return True
        except Exception as exc:
            self.failed_connects += 1
            wait = min(self.retry_base_s * (2 ** (self.failed_connects - 1)),
                       self.retry_cap_s)
            self._retry_at = self.clock() + wait
            log.info("Postgres unreachable, queueing locally and holding off "
                     "%.0fs: %s", wait, type(exc).__name__)
            self._conn = None
            return False

    def close(self) -> None:
        if self._conn is not None:
            with contextlib.suppress(Exception):
                # A close that fails has already lost the connection, which is
                # the state we are moving to anyway.
                self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------ schema
    def apply_schema(self, sql: str) -> bool:
        """Create the tables. Idempotent -- the schema is all IF NOT EXISTS."""
        if not self.connect():
            return False
        try:
            with self._lock, self._conn.cursor() as cur:
                cur.execute(sql)
            return True
        except Exception as exc:
            log.error("could not apply the schema: %s", exc)
            return False

    # ------------------------------------------------------------------ writes
    def write(self, table: str, row: dict, *, conflict_key: str | None = None) -> bool:
        """Mirror one row. Queues locally when Postgres cannot be reached.

        Returns True when the row is safe *somewhere* -- written or queued --
        because from the caller's point of view those are the same outcome and
        the difference is this module's problem, not the trading loop's.
        """
        if not self.enabled:
            return False
        if not self.connect():
            return self._enqueue(table, row, conflict_key)
        try:
            self._insert(table, row, conflict_key)
            return True
        except Exception as exc:
            log.info("mirror write deferred (%s): %s", table, type(exc).__name__)
            self.close()
            return self._enqueue(table, row, conflict_key)

    def _insert(self, table: str, row: dict, conflict_key: str | None) -> None:
        cols = list(row)
        # Identifiers are never interpolated from caller data; only the values
        # are parameterised, and the column list comes from our own callers.
        placeholders = ", ".join(["%s"] * len(cols))
        collist = ", ".join(f'"{c}"' for c in cols)
        sql = f'INSERT INTO "{table}" ({collist}) VALUES ({placeholders})'
        if conflict_key:
            sql += f' ON CONFLICT ("{conflict_key}") DO NOTHING'
        values = [json.dumps(v) if isinstance(v, (dict, list)) else v
                  for v in row.values()]
        with self._lock, self._conn.cursor() as cur:
            cur.execute(sql, values)

    # ------------------------------------------------------------------- queue
    def _ensure_queue(self) -> None:
        if self.queue_path is None:
            return
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.queue_path) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS pending (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                table_name TEXT NOT NULL,
                row_json TEXT NOT NULL,
                conflict_key TEXT)""")

    def _enqueue(self, table: str, row: dict, conflict_key: str | None) -> bool:
        if self.queue_path is None:
            return False
        try:
            with sqlite3.connect(self.queue_path) as db:
                db.execute(
                    "INSERT INTO pending (table_name, row_json, conflict_key)"
                    " VALUES (?,?,?)",
                    (table, json.dumps(row, default=str), conflict_key))
                (n,) = db.execute("SELECT count(*) FROM pending").fetchone()
                if n > MAX_QUEUE_ROWS:
                    excess = n - MAX_QUEUE_ROWS
                    db.execute(
                        "DELETE FROM pending WHERE id IN "
                        "(SELECT id FROM pending ORDER BY id LIMIT ?)", (excess,))
                    self.dropped += excess
                    log.warning("mirror queue full; dropped %d oldest rows "
                                "(%d total)", excess, self.dropped)
            return True
        except sqlite3.Error as exc:
            log.error("could not queue a mirror row: %s", exc)
            return False

    def pending(self) -> int:
        if self.queue_path is None or not self.queue_path.exists():
            return 0
        try:
            with sqlite3.connect(self.queue_path) as db:
                (n,) = db.execute("SELECT count(*) FROM pending").fetchone()
            return int(n)
        except sqlite3.Error:
            return 0

    def drain(self, limit: int = 500) -> int:
        """Replay queued rows. Safe to call repeatedly.

        A row is deleted from the queue only after Postgres has accepted it, so
        a failure mid-drain replays rather than loses. Every write is idempotent
        on its natural key, so replaying one already applied is a no-op.
        """
        if not self.enabled or self.queue_path is None or not self.connect():
            return 0
        sent = 0
        try:
            with sqlite3.connect(self.queue_path) as db:
                rows = db.execute(
                    "SELECT id, table_name, row_json, conflict_key FROM pending"
                    " ORDER BY id LIMIT ?", (limit,)).fetchall()
                for rid, table, row_json, key in rows:
                    try:
                        self._insert(table, json.loads(row_json), key)
                    except Exception as exc:
                        log.info("drain stopped at row %d: %s", rid,
                                 type(exc).__name__)
                        self.close()
                        break
                    db.execute("DELETE FROM pending WHERE id = ?", (rid,))
                    sent += 1
        except sqlite3.Error as exc:
            log.error("could not drain the mirror queue: %s", exc)
        if sent:
            log.info("mirrored %d queued rows to Postgres", sent)
        return sent

    def status(self) -> dict:
        return {
            "enabled": self.enabled,
            "connected": self._conn is not None
                         and not getattr(self._conn, "closed", True),
            "pending": self.pending(),
            "dropped": self.dropped,
            # A mirror that has stopped dialling is not a mirror that is fine.
            "failed_connects": self.failed_connects,
            "retry_in_s": max(0.0, self._retry_at - self.clock()),
        }
