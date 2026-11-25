"""The side file of the second grade: ``what_if_grades.sqlite3`` (A2 of the brief). Research only; the bot loads none of it.

One table, ``what_if_grade``, keyed ``(source_table, prediction_id, grader_version)``: a second run replaces the row, a
second grader version is a second row, and ``prediction_id`` numbers each prediction table on its own so the table is in
the key. The file is created by the re-grade script and by nothing else, it is never the ledger and never in Postgres, and
losing it loses nothing that the ledger and the recorded book cannot rebuild. A reader must NAME the version of the grade
it reads (:func:`read_grades` takes ``grader_version`` and has no default): the one-hour grade (``wl0``) and the ladder
grade (``wl2``) are two definitions of one row and are never added. **The key has no CODE version**: a grader that changes
what a grade says must take a new label (``tbot.research.what_if_ladder.GRADER_VERSION``), or its rows would sit under the old
one beside rows the old code wrote.

:func:`open_store` refuses a file that is not one of these (the ledger, a typo, a file that is not a database): a path given
to ``--out`` can never make the script write into another database. Every stamp is stored as timezone-aware UTC text; an
unknown value is NULL, never zero.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
import urllib.parse
from collections.abc import Iterable, Mapping
from pathlib import Path

from tbot.research.what_if_ladder import LadderGrade

__all__ = ["FILE_NAME", "KIND", "SCHEMA_VERSION", "TABLE", "open_store", "read_grades", "write_grades"]

FILE_NAME = "what_if_grades.sqlite3"
KIND = "what_if_grades"
SCHEMA_VERSION = "2"
"""``2``: ``entry_quote_age_s`` (``wl2``). A file of another version is refused by :func:`open_store`, untouched."""
TABLE = "what_if_grade"
_META = "what_if_grade_meta"

_DDL = (
    f"CREATE TABLE IF NOT EXISTS {_META} (key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    f"""CREATE TABLE IF NOT EXISTS {TABLE} (
        source_table TEXT NOT NULL,
        prediction_id INTEGER NOT NULL,
        grader_version TEXT NOT NULL,
        signal TEXT NOT NULL,
        occ_symbol TEXT NOT NULL,
        market_date TEXT NOT NULL,
        cycle_at TEXT NOT NULL,
        ladder TEXT NOT NULL,
        complete_ladder INTEGER NOT NULL,
        risk_allowed INTEGER NOT NULL,
        refusing_rule TEXT,
        quantity INTEGER NOT NULL,
        entry_price REAL,
        basis TEXT NOT NULL,
        unknown_why TEXT,
        note TEXT,
        decided_at TEXT,
        exit_at TEXT,
        exit_reason TEXT,
        exit_price REAL,
        gross REAL,
        fees REAL,
        net REAL,
        hold_min REAL,
        max_gap_s REAL,
        fill_lag_s REAL,
        fill_quote_age_s REAL,
        entry_quote_age_s REAL,
        observations_read INTEGER NOT NULL,
        dials_hash TEXT,
        graded_at TEXT NOT NULL,
        PRIMARY KEY (source_table, prediction_id, grader_version)
    )""",
)

_COLUMNS = ("source_table", "prediction_id", "grader_version", "signal", "occ_symbol", "market_date", "cycle_at", "ladder",
            "complete_ladder", "risk_allowed", "refusing_rule", "quantity", "entry_price", "basis", "unknown_why", "note",
            "decided_at", "exit_at", "exit_reason", "exit_price", "gross", "fees", "net", "hold_min", "max_gap_s",
            "fill_lag_s", "fill_quote_age_s", "entry_quote_age_s", "observations_read", "dials_hash", "graded_at")


def _readonly(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect("file:" + urllib.parse.quote(str(path.resolve())) + "?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only=1")
    return conn


def _meta(path: Path, key: str) -> str | None:
    """One value of the file's meta table, read only; ``None`` when the file is not a database, has no meta table or no key."""
    try:
        conn = _readonly(path)
    except sqlite3.Error:
        return None
    try:
        found = conn.execute(f"SELECT value FROM {_META} WHERE key = ?", (key,)).fetchone()
        return None if found is None else found["value"]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _is_a_store(path: Path) -> bool:
    return _meta(path, "kind") == KIND


def open_store(path: str | Path) -> sqlite3.Connection:
    """The store at ``path``, created if the file does not exist. Raises ``ValueError`` for a file that exists, is not empty
    and is not a what-if grade file (it is left untouched), for a grade file of another schema version (also untouched: a
    new file takes the new schema), and for a path whose folder does not exist."""
    target = Path(path)
    if not target.parent.is_dir():
        raise ValueError(f"the folder of {target} does not exist; it is not created for you")
    if target.exists() and target.stat().st_size > 0:
        if not _is_a_store(target):
            raise ValueError(f"{target} is not a what-if grade file (no {_META} table of kind {KIND!r}); "
                             "refusing to write into it")
        found = _meta(target, "schema_version")
        if found != SCHEMA_VERSION:
            raise ValueError(f"{target} is a what-if grade file of schema version {found!r}; this code writes schema version "
                             f"{SCHEMA_VERSION}: write a new file, this one is left as it is")
    conn = sqlite3.connect(target, timeout=10.0)
    conn.row_factory = sqlite3.Row
    for statement in _DDL:
        conn.execute(statement)
    conn.execute(f"INSERT OR IGNORE INTO {_META} (key, value) VALUES ('kind', ?)", (KIND,))
    conn.execute(f"INSERT OR IGNORE INTO {_META} (key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
    conn.commit()
    return conn


def _stamp(value: dt.datetime | None, name: str) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(dt.UTC).isoformat()


def write_grades(conn: sqlite3.Connection, grades: Iterable[LadderGrade], *, graded_at: dt.datetime) -> int:
    """Upsert the grades (the key replaces its row). Returns how many rows were written. One transaction: a failure writes
    none of them."""
    stamp = _stamp(graded_at, "graded_at")
    rows = []
    for g in grades:
        rows.append((
            g.source_table, g.prediction_id, g.grader_version, g.signal, g.occ_symbol, g.market_date.isoformat(),
            _stamp(g.cycle_at, "cycle_at"), g.ladder, int(g.complete_ladder), int(g.risk_allowed), g.refusing_rule,
            g.quantity, g.entry_price, g.basis, g.unknown_why, g.note, _stamp(g.decided_at, "decided_at"),
            _stamp(g.exit_at, "exit_at"), g.exit_reason, g.exit_price, g.gross, g.fees, g.net, g.hold_min, g.max_gap_s,
            g.fill_lag_s, g.fill_quote_age_s, g.entry_quote_age_s, g.observations_read, g.dials_hash, stamp))
    assignments = ", ".join(f"{c} = excluded.{c}" for c in _COLUMNS[3:])
    sql = (f"INSERT INTO {TABLE} ({', '.join(_COLUMNS)}) VALUES ({', '.join('?' for _ in _COLUMNS)}) "
           f"ON CONFLICT (source_table, prediction_id, grader_version) DO UPDATE SET {assignments}")
    with conn:
        conn.executemany(sql, rows)
    return len(rows)


def read_grades(path: str | Path, *, grader_version: str) -> list[Mapping[str, object]]:
    """Every row of one grader version, oldest entry first, from the file opened ``mode=ro``. ``grader_version`` has no
    default and an empty one is refused: a reader that does not say which grade it wants would pool two definitions."""
    if not grader_version:
        raise ValueError("a reader of the grades must name the grader version it reads (wl0 or wl2)")
    if not _is_a_store(Path(path)):
        raise ValueError(f"{path} is not a what-if grade file (no {_META} table of kind {KIND!r}); refusing to read it as one")
    conn = _readonly(Path(path))
    try:
        found = conn.execute(f"SELECT * FROM {TABLE} WHERE grader_version = ? ORDER BY cycle_at, source_table, prediction_id",
                             (grader_version,)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in found]
