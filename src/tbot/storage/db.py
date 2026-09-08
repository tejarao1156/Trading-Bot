"""Local SQLite store — the primary system of record.

Postgres is a mirror. If it is unreachable the bot keeps running on this
(PRD 4.3). Every write here is idempotent through a deterministic natural key,
so a restart or a retry cannot duplicate a fact.
"""

from __future__ import annotations

import datetime as dt
import sqlite3
import threading
from pathlib import Path

__all__ = [
    "SCHEMA_VERSION",
    "connect",
    "migrate",
    "utcnow_iso",
    "write_lock",
]

SCHEMA_VERSION = 1
_SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def utcnow_iso() -> str:
    """Ingest timestamps are always UTC and always explicit."""
    return dt.datetime.now(dt.UTC).isoformat(timespec="microseconds")


# One lock for the shared connection. sqlite3 refuses cross-thread use by
# default, and turning that check off without serialising would trade a loud
# failure for a silent corruption.
_WRITE_LOCK = threading.Lock()


def write_lock() -> threading.Lock:
    """The lock every writer must hold. Exported so callers cannot invent one."""
    return _WRITE_LOCK


def connect(path: str | Path) -> sqlite3.Connection:
    """Open (creating parent directories) with sane pragmas and row access.

    ``check_same_thread=False`` because the connection is opened during startup
    on the main thread and then used by the trading loop, which runs on a worker
    thread beside the web server. Without it every write from the loop raised
    "SQLite objects created in a thread can only be used in that same thread",
    and because a failing stage is recorded rather than raised, the whole
    market-structure history silently stopped being written — 44 dropped writes
    before the log was read.

    The relaxation is only safe with serialisation, so every writer takes
    ``write_lock()``. WAL mode then lets readers proceed without blocking.
    """
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def migrate(conn: sqlite3.Connection) -> int:
    """Apply the schema. Idempotent: safe to call on every start.

    Returns the schema version now in force.
    """
    conn.executescript(_SCHEMA_PATH.read_text())
    row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
    if row is None or row["v"] is None:
        conn.execute(
            "INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
            (SCHEMA_VERSION, utcnow_iso()),
        )
    return SCHEMA_VERSION
