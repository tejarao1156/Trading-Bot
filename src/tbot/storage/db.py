"""Local SQLite store — the primary system of record.

Postgres is a mirror. If it is unreachable the bot keeps running on this
(PRD 4.3). Every write here is idempotent through a deterministic natural key,
so a restart or a retry cannot duplicate a fact.
"""

from __future__ import annotations

import builtins
import datetime as dt
import logging
import sqlite3
import threading
from pathlib import Path

log = logging.getLogger(__name__)

__all__ = [
    "SCHEMA_VERSION",
    "connect",
    "journal_mode",
    "migrate",
    "utcnow_iso",
    "write_lock",
]

SCHEMA_VERSION = 2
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
    # SQLite answers this PRAGMA with the mode it actually *granted*, and it
    # falls back without raising when the filesystem cannot mmap the `-shm`
    # file — a network mount, some container layers, and any :memory: database.
    # Taking the request for the answer left the whole module claiming a
    # concurrency guarantee it did not have: in `delete` mode a reader blocks
    # the trading loop's writes, which is the failure this connection is
    # `check_same_thread=False` in order to survive.
    granted = str(conn.execute("PRAGMA journal_mode = WAL").fetchone()[0]).lower()
    if granted != "wal":
        log.error("journal_mode is %r, not WAL: %s was opened without "
                  "concurrent-reader isolation, so a reader can block the "
                  "trading loop's writes", granted, p)
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def journal_mode(conn: sqlite3.Connection) -> str:
    """The journalling mode in force, lowercased. Asked, never assumed."""
    return str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()


def _has_column(conn: sqlite3.Connection, table: str, column: str) -> bool:
    return any(r["name"] == column
               for r in conn.execute(f"PRAGMA table_info({table})"))


def _add_column(conn: sqlite3.Connection, table: str, column: str,
                decl: str) -> None:
    """Add a column if it is not there. Additive only, and never with a default.

    A default would answer for every historical row, which is exactly the
    invention this migration exists to stop: rows written before the column
    existed do not know their own provenance and must read NULL.
    """
    if not _has_column(conn, table, column):
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


# The natural key of a refusal. `contract_id` and `detail` are coalesced
# because SQLite treats NULLs in a unique index as distinct, so a key with a
# bare `contract_id` would have deduplicated nothing: every rejection the
# engine writes carries a NULL contract.
REJECTION_KEY = "as_of, rule_code, COALESCE(detail,''), COALESCE(contract_id,-1)"

NO_CANDIDATE = "NO_CANDIDATE"
"""The rule code for a cycle that produced nothing to trade."""

STAGE_ERROR = "STAGE_ERROR"
"""The rule code for a cycle stage that raised, as against one that refused.

Separate codes because these are opposite facts. Both were landing as
``NO_CANDIDATE``: measured on the live ledger 2026-09-09, 128 of 308 rows were
``propose: AttributeError: 'DashboardState' object has no attribute 'intraday'``
— one bug, running for a whole session — beside 162 considered refusals, in the
only durable record of why the bot did not trade.
"""


def looks_like_a_raised_stage(detail: str) -> bool:
    """Whether a refusal detail is really a stage that raised.

    The engine writes every caught exception as ``"{stage}: {ExcType}: {msg}"``,
    so the exception *type* is the evidence — not the punctuation, which a
    considered refusal ("would deploy $2,288 today, over the $1,600 daily
    budget") carries too. A name that resolves to a builtin exception decides
    it; anything else must end in a conventional exception suffix.

    Lives here beside the natural key rather than with the writer because the
    migration relabels the rows already on disk with the same rule the writer
    applies to new ones, and one rule with two implementations would drift.
    """
    parts = detail.split(":", 2)
    if len(parts) < 3:
        return False
    name = parts[1].strip()
    if not name.isidentifier() or not name[:1].isupper():
        return False
    obj = getattr(builtins, name, None)
    if isinstance(obj, type) and issubclass(obj, BaseException):
        return True
    return name.endswith(("Error", "Exception", "Timeout", "Interrupt"))


def _migrate_v2(conn: sqlite3.Connection) -> None:
    """Provenance columns, and the natural key `rejection` never had.

    Kept here rather than in `schema.sql` so an existing ledger is upgraded in
    place: the live store held 3,057 chain snapshots and 513 rejections when
    this was written, and a `CREATE TABLE IF NOT EXISTS` never revisits them.
    """
    # Provenance travels with every result (PRD rule 5). `data_age_s` alone
    # cannot say whether it was measured against a publisher's stamp or assumed
    # from a source's conventional delay, and every chain source here assumes
    # at least sometimes — so all 3,057 live rows read as measured freshness.
    _add_column(conn, "chain_summary", "age_is_measured", "INTEGER")
    _add_column(conn, "chain_summary", "assumed_delay_s", "REAL")
    # Nasdaq publishes no greeks and this repository solves them locally; Cboe
    # publishes the vendor's. Without the source on the gamma row, a modelled
    # number and a recorded one are the same number downstream.
    _add_column(conn, "gex_levels", "source", "TEXT")

    # Relabel the crashes already on disk, before deduplicating, so a row that
    # collides with an existing STAGE_ERROR is collapsed by the pass below
    # rather than raising against the new index. Left alone, 128 live rows
    # would go on being counted as decisions not to trade for the life of the
    # ledger, and the one question this table answers would keep the wrong
    # answer for that session.
    crashes = [r["rejection_id"]
               for r in conn.execute("SELECT rejection_id, detail FROM rejection "
                                     "WHERE rule_code = ?", (NO_CANDIDATE,))
               if looks_like_a_raised_stage(r["detail"] or "")]
    if crashes:
        conn.executemany("UPDATE rejection SET rule_code = ? WHERE rejection_id = ?",
                         [(STAGE_ERROR, i) for i in crashes])
        log.warning("relabelled %d recorded refusals that were really a stage "
                    "raising; they were indistinguishable from a decision not "
                    "to trade", len(crashes))

    # Exact duplicates carry nothing the survivor does not, and a unique index
    # cannot be built over them. Measured on the live ledger 2026-09-09: 102
    # R15 rows for 14 distinct refusals, one cycle holding the identical row 15
    # times. Nothing references `rejection_id`, so collapsing is safe.
    before = conn.execute("SELECT COUNT(*) AS c FROM rejection").fetchone()["c"]
    conn.execute(
        f"""DELETE FROM rejection WHERE rejection_id NOT IN (
              SELECT MIN(rejection_id) FROM rejection GROUP BY {REJECTION_KEY})"""
    )
    after = conn.execute("SELECT COUNT(*) AS c FROM rejection").fetchone()["c"]
    if before != after:
        log.warning("collapsed %d duplicate rejections into %d distinct "
                    "refusals; the table had no natural key until now",
                    before - after, after)
    conn.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS ux_rejection_natural "
                 f"ON rejection({REJECTION_KEY})")


def migrate(conn: sqlite3.Connection) -> int:
    """Apply the schema. Idempotent: safe to call on every start.

    Returns the schema version now in force.
    """
    conn.executescript(_SCHEMA_PATH.read_text())
    _migrate_v2(conn)
    # Every version that has been applied is recorded, not just the first. The
    # previous form only ever inserted into an empty table, so a store carrying
    # version 1 would have gone on reporting 1 after this migration ran.
    conn.execute(
        "INSERT OR IGNORE INTO schema_version (version, applied_at) VALUES (?, ?)",
        (SCHEMA_VERSION, utcnow_iso()),
    )
    return SCHEMA_VERSION
