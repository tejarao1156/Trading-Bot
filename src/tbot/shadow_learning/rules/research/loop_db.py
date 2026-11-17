"""The rule loop's own database (LEARNING-LOOP T3.2, CONTRACT-wave3 section 2).

``<out_dir>/rule_loop.sqlite3`` is written by the nightly runner and by nothing else (and by the
operator's ``approve`` command). The live ledger is never written: the loop's tables live here,
in a file of their own (plan section 7, rule 7).

**Readers.** G10's Apply gate opens this file read only (``mode=ro``, ``query_only``) with plain
``sqlite3`` and reads ``meta``, ``promotion`` and ``run``; the later failure check (T5.6) reads
``session_result``. They do not import this module, so the tables, the columns and the primary
keys below are a contract (``tests/test_rule_loop_db.py`` pins them). A reader must treat a
missing, locked, unreadable or other-version file as "no data", never as zero and never as a
pass. The journal mode is the default (delete), not a write-ahead log: a read-only connection
cannot always open a log it did not create.

**Instants** are stored as UTC ISO text, so text order is time order across the November clock
change. A session date is the Eastern market date.

**One run, one transaction.** The nightly writes everything of one session replay (the run row,
the results, the lots, the stage and judgement rows) in :func:`transaction`, and sets the run's
``completed_at`` and ``status = 'complete'`` in the same transaction as its last rows.
A run that dies leaves nothing.

**The tables beyond the contract** (``session``, ``slot``, ``exit_value``, ``exit_watch``,
``daily_close``)
are the loop's own. The contract tables carry extra columns after the contract's own; a reader
that names its columns is not affected.

Nothing here opens a socket or reads the clock: ``now`` is always passed in.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import sqlite3
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

__all__ = [
    "DB_NAME", "SCHEMA_VERSION", "ApprovalRefused", "Approved", "LoopDbError",
    "approve_promotion", "db_path", "insert_rows", "open_db", "transaction", "utc_iso",
]

DB_NAME = "rule_loop.sqlite3"
SCHEMA_VERSION = "1"

_DDL = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS run (
    run_id            TEXT PRIMARY KEY,
    session_date      TEXT,
    started_at        TEXT,
    completed_at      TEXT,
    frozen_input_hash TEXT,
    status            TEXT
);

CREATE TABLE IF NOT EXISTS lot (
    rule_id        TEXT NOT NULL,
    version        INTEGER NOT NULL,
    tier           TEXT NOT NULL,
    session_date   TEXT NOT NULL,
    lot_no         INTEGER NOT NULL,
    rule_hash      TEXT,
    kind           TEXT,
    occ            TEXT,
    opt_right      TEXT,
    strike         REAL,
    expiry         TEXT,
    opened_at      TEXT,
    opened_session TEXT,
    entry_ask      REAL,
    buy_fees       REAL,
    status         TEXT,
    counted        INTEGER,
    contribution   REAL,
    net_so_far     REAL,
    closed_at      TEXT,
    exit_bid       REAL,
    exit_reason    TEXT,
    exit_detail    TEXT,
    sell_fees      REAL,
    price_basis    TEXT,
    pnl            REAL,
    PRIMARY KEY (rule_id, version, tier, session_date, lot_no)
);

CREATE TABLE IF NOT EXISTS session_result (
    rule_id       TEXT NOT NULL,
    version       INTEGER NOT NULL,
    tier          TEXT NOT NULL,
    session_date  TEXT NOT NULL,
    judged        INTEGER NOT NULL,
    exposure      INTEGER NOT NULL,
    lots          INTEGER NOT NULL,
    net           REAL,
    closed_net    REAL,
    carried_net   REAL,
    reason_none   TEXT,
    rule_hash     TEXT,
    kind          TEXT,
    raw_net       REAL,
    modelled_net  REAL,
    stale_marks   INTEGER,
    paired_json   TEXT,
    controls_json TEXT,
    labels_json   TEXT,
    PRIMARY KEY (rule_id, version, tier, session_date)
);

CREATE TABLE IF NOT EXISTS session (
    session_date      TEXT PRIMARY KEY,
    tier              TEXT NOT NULL,
    recorded          INTEGER NOT NULL,
    judged            INTEGER NOT NULL,
    coverage          REAL,
    reason            TEXT,
    frozen_input_hash TEXT,
    not_point_in_time INTEGER,
    realised_vol      REAL,
    close_price       REAL,
    notes_json        TEXT
);

CREATE TABLE IF NOT EXISTS stage (
    rule_id    TEXT NOT NULL,
    version    INTEGER NOT NULL,
    rule_hash  TEXT,
    stage      TEXT NOT NULL,
    entered_at TEXT NOT NULL,
    reason     TEXT,
    PRIMARY KEY (rule_id, version, entered_at)
);

CREATE TABLE IF NOT EXISTS judgement (
    rule_id      TEXT NOT NULL,
    version      INTEGER NOT NULL,
    rule_hash    TEXT,
    look         INTEGER NOT NULL,
    session_date TEXT,
    result       TEXT,
    p_value      REAL,
    detail_json  TEXT,
    PRIMARY KEY (rule_id, version, look)
);

CREATE TABLE IF NOT EXISTS promotion (
    rule_id                  TEXT NOT NULL,
    version                  INTEGER NOT NULL,
    rule_hash                TEXT,
    paper_setting_key        TEXT,
    paper_setting_value_json TEXT,
    s6_passed_at             TEXT,
    run_id                   TEXT,
    approved                 INTEGER NOT NULL DEFAULT 0,
    approved_words           TEXT,
    approved_at              TEXT,
    PRIMARY KEY (rule_id, version)
);

CREATE TABLE IF NOT EXISTS slot (
    slot_no    INTEGER NOT NULL,
    rule_id    TEXT NOT NULL,
    version    INTEGER NOT NULL,
    entered_at TEXT NOT NULL,
    left_at    TEXT,
    PRIMARY KEY (slot_no, entered_at)
);

CREATE TABLE IF NOT EXISTS exit_value (
    rule_id      TEXT NOT NULL,
    version      INTEGER NOT NULL,
    tier         TEXT NOT NULL,
    lot_no       INTEGER NOT NULL,
    session_date TEXT NOT NULL,
    phase        TEXT NOT NULL,
    n_points     INTEGER NOT NULL,
    n_seen       INTEGER NOT NULL,
    truncated    INTEGER NOT NULL,
    best_json    TEXT,
    worst_json   TEXT,
    points_json  TEXT NOT NULL,
    PRIMARY KEY (rule_id, version, tier, lot_no, session_date, phase)
);

CREATE TABLE IF NOT EXISTS exit_watch (
    rule_id    TEXT NOT NULL,
    version    INTEGER NOT NULL,
    tier       TEXT NOT NULL,
    lot_no     INTEGER NOT NULL,
    occ        TEXT NOT NULL,
    expiry     TEXT NOT NULL,
    sold_at    TEXT NOT NULL,
    sold_bid   REAL NOT NULL,
    entry_ask  REAL NOT NULL,
    until_at   TEXT NOT NULL,
    active     INTEGER NOT NULL,
    ended_on   TEXT,
    PRIMARY KEY (rule_id, version, tier, lot_no)
);

CREATE TABLE IF NOT EXISTS daily_close (
    session_date TEXT PRIMARY KEY,
    close_price  REAL NOT NULL,
    source       TEXT
);
"""


class LoopDbError(RuntimeError):
    """The loop's database cannot be used (another schema version, or damaged)."""


def db_path(out_dir: str | Path) -> Path:
    return Path(out_dir) / DB_NAME


def utc_iso(when: dt.datetime) -> str:
    """An aware instant as UTC ISO text. A naive one is an error, not a guess."""
    if when.tzinfo is None:
        raise ValueError("an instant must be timezone-aware")
    return when.astimezone(dt.UTC).isoformat()


def open_db(out_dir: str | Path) -> sqlite3.Connection:
    """Open (and make, if new) ``<out_dir>/rule_loop.sqlite3``.

    The connection is in autocommit mode: a write goes through :func:`transaction`, so a half
    run is never left behind. Raises :class:`LoopDbError` for a file of another schema version.
    """
    folder = Path(out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path(folder)), timeout=30.0, isolation_level=None)
    try:
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.executescript(_DDL)
        have = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if have is None:
            conn.execute("INSERT INTO meta(key, value) VALUES ('schema_version', ?)",
                         (SCHEMA_VERSION,))
        elif have[0] != SCHEMA_VERSION:
            raise LoopDbError(
                f"{db_path(folder)} is schema version {have[0]!r}; this code writes version "
                f"{SCHEMA_VERSION!r}. Nothing was changed")
    except BaseException:
        conn.close()
        raise
    return conn


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """One transaction: everything inside is written together or not at all."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    else:
        conn.execute("COMMIT")


def insert_rows(conn: sqlite3.Connection, table: str, rows: Sequence[Mapping[str, Any]], *,
                replace: bool = True) -> int:
    """Write ``rows`` (dicts of column to value) into ``table``. The columns are checked against
    the table, so a misspelt one is an error and not a silent loss. Returns the count written."""
    if not rows:
        return 0
    known = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    if not known:
        raise LoopDbError(f"no table {table!r}")
    for row in rows:
        unknown = set(row) - known
        if unknown:
            raise LoopDbError(f"{table} has no column(s) {sorted(unknown)}")
    verb = "INSERT OR REPLACE" if replace else "INSERT"
    for row in rows:
        names = sorted(row)
        marks = ", ".join("?" for _ in names)
        conn.execute(f"{verb} INTO {table} ({', '.join(names)}) VALUES ({marks})",
                     [row[n] for n in names])
    return len(rows)


# ------------------------------------------------------------------------------- approval
class ApprovalRefused(RuntimeError):
    """``approve`` was refused; the message is the reason."""


@dataclass(frozen=True)
class Approved:
    """What an approval set."""

    rule_id: str
    version: int
    paper_setting_key: str
    paper_setting_value: Any
    s6_passed_at: str
    run_id: str


def approve_promotion(conn: sqlite3.Connection, rule_id: str, words: str, *, now: dt.datetime,
                      version: int | None = None,
                      confirm: Callable[[Approved], bool] | None = None) -> Approved:
    """Set ``approved = 1`` on an existing S6 promotion row, storing ``words`` verbatim.

    Refuses, with the reason, when: there is no promotion row (the rule never passed S6 with a
    paper setting); the words are empty; the rule has several versions with an unapproved row and
    none was named; the row is already approved (the first words are never overwritten); or the run
    that produced the pass did not complete. The operator runs this; no agent does.

    ``confirm`` is called with what would be approved, after every refusal above has been checked
    and before anything is written; the command line uses it to make the operator type the rule id
    at his terminal. A ``False`` answer refuses ("not confirmed") and writes nothing.
    """
    stamp = utc_iso(now)
    if not words.strip():
        raise ApprovalRefused("the operator's words are empty: an approval stores what he said, "
                              "and there is nothing to store")
    rows = conn.execute(
        "SELECT version, rule_hash, paper_setting_key, paper_setting_value_json, s6_passed_at, "
        "run_id, approved FROM promotion WHERE rule_id = ? ORDER BY version", (rule_id,)
    ).fetchall()
    if not rows:
        raise ApprovalRefused(
            f"no S6 promotion row exists for {rule_id}: a rule is approved only after it passed "
            "S6 and has a paper_setting. Nothing was changed")
    if version is not None:
        rows = [r for r in rows if r[0] == version]
        if not rows:
            raise ApprovalRefused(f"{rule_id} has no promotion row for version {version}")
    pending = [r for r in rows if r[6] == 0]
    if not pending:
        done = rows[-1]
        raise ApprovalRefused(f"{rule_id} version {done[0]} is already approved; the words "
                              "stored with the first approval are not overwritten")
    if len(pending) > 1:
        raise ApprovalRefused(
            f"{rule_id} has promotion rows for versions {[r[0] for r in pending]}: name one "
            "with --version")
    ver, _hash, key, value_json, passed_at, run_id, _approved = pending[0]
    run = conn.execute("SELECT status FROM run WHERE run_id = ?", (run_id,)).fetchone()
    if run is None or run[0] != "complete":
        raise ApprovalRefused(
            f"the run that produced the pass ({run_id}) is "
            f"{'missing' if run is None else repr(run[0])}, not complete: its rows cannot be "
            "trusted. Nothing was changed")
    result = Approved(rule_id=rule_id, version=ver, paper_setting_key=key,
                      paper_setting_value=json.loads(value_json), s6_passed_at=passed_at,
                      run_id=run_id)
    if confirm is not None and not confirm(result):
        raise ApprovalRefused(f"not confirmed: {rule_id} version {ver} was not approved and "
                              "nothing was changed")
    with transaction(conn):
        conn.execute("UPDATE promotion SET approved = 1, approved_words = ?, approved_at = ? "
                     "WHERE rule_id = ? AND version = ? AND approved = 0",
                     (words, stamp, rule_id, ver))
    return result
