"""Test-only DDL for `signal_reading_hold` and `reading_prior_verdict`.

**This is not `storage/schema.sql`.** That file, and the two tables' real
DDL, belong to the L1 build group (`docs/audit/DESIGN-learning-speedup-
2026-09-27.md` section 4.1) and this L2 group does not own it or edit it.
The DDL below is copied from that section VERBATIM in shape -- same table
names, same column names, same types -- so that `learning/reading_prior.py`
can be built and tested against exactly the schema L1 will merge, without
this file waiting on that merge or touching a file two build groups would
otherwise share.

If L1's actual DDL ever drifts from this copy, a test built on this fixture
could pass here and still fail once both groups are merged together. That
is a known, accepted seam of building two groups from one design in
parallel worktrees -- not a substitute for re-reading section 4.1 at merge
time.
"""

from __future__ import annotations

import datetime as dt
import sqlite3

from tbot.storage.db import connect, migrate

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS signal_reading_hold (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  cycle_at TEXT NOT NULL,
  market_date TEXT NOT NULL,
  tag TEXT NOT NULL,
  direction TEXT NOT NULL,
  horizon_min REAL NOT NULL,
  capability_level TEXT,
  worst_level TEXT,
  level_seen_at TEXT,
  spot_source TEXT,
  underlying_realtime INTEGER,
  spot_age_s REAL,
  session_close TEXT,
  flatten_at TEXT,
  entry_at TEXT,
  entry_spot REAL,
  entry_source TEXT,
  resolve_after TEXT,
  resolved INTEGER NOT NULL DEFAULT 0,
  resolved_at TEXT,
  exit_spot REAL,
  realised_move REAL,
  correct INTEGER,
  resolve_source TEXT,
  excluded_reason TEXT,
  recorded_at TEXT NOT NULL,
  UNIQUE (cycle_at, tag, horizon_min)
);

CREATE TABLE IF NOT EXISTS reading_prior_verdict (
  look_date TEXT NOT NULL,
  tag TEXT NOT NULL,
  horizon_min REAL NOT NULL,
  study_start TEXT NOT NULL,
  look_no INTEGER NOT NULL,
  max_looks INTEGER NOT NULL,
  k_claims INTEGER NOT NULL,
  k_total INTEGER NOT NULL,
  z REAL NOT NULL,
  n INTEGER NOT NULL,
  sessions INTEGER NOT NULL,
  wins INTEGER NOT NULL,
  lower REAL,
  upper REAL,
  base REAL,
  verdict TEXT NOT NULL,
  loso_holds INTEGER NOT NULL,
  status TEXT NOT NULL,
  armed INTEGER NOT NULL,
  as_of TEXT NOT NULL,
  recorded_at TEXT NOT NULL,
  UNIQUE (look_date, tag, horizon_min)
);
"""


def connect_with_hold_tables(path) -> sqlite3.Connection:
    """A migrated connection with the two L1 tables also present."""
    conn = connect(path)
    migrate(conn)
    conn.executescript(SCHEMA_SQL)
    return conn


def insert_hold_row(conn: sqlite3.Connection, *, tag: str, market_date: dt.date,
                    entry_at: dt.datetime, resolve_after: dt.datetime,
                    direction: str, correct: bool | None,
                    horizon_min: float = 120.0,
                    resolved: bool = True,
                    resolved_at: dt.datetime | None = None,
                    excluded_reason: str | None = None,
                    cycle_at: dt.datetime | None = None,
                    spot_source: str | None = None) -> None:
    """One `signal_reading_hold` row, shaped like L1's writer would leave it.

    Defaults are the COUNTABLE shape: resolved, a verdict, no exclusion.
    Pass `excluded_reason` to build a held-out row instead, and
    `resolved=False`/`correct=None` for a still-pending one.

    `spot_source` defaults to `None`, matching every fixture written before
    multi-source sessions existed -- so a caller that does not pass it keeps
    building rows that pool together exactly as they did before, and only a
    test that explicitly wants two disagreeing sources in one session needs
    to say so.
    """
    if resolved_at is None and resolved:
        resolved_at = resolve_after
    if cycle_at is None:
        cycle_at = entry_at - dt.timedelta(minutes=1)
    conn.execute(
        "INSERT INTO signal_reading_hold (cycle_at, market_date, tag,"
        " direction, horizon_min, entry_at, resolve_after, resolved,"
        " resolved_at, correct, excluded_reason, spot_source, recorded_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (cycle_at.astimezone(dt.UTC).isoformat(), market_date.isoformat(),
         tag, direction, float(horizon_min),
         entry_at.astimezone(dt.UTC).isoformat(),
         resolve_after.astimezone(dt.UTC).isoformat(),
         1 if resolved else 0,
         None if resolved_at is None else resolved_at.astimezone(dt.UTC).isoformat(),
         None if correct is None else (1 if correct else 0),
         excluded_reason, spot_source, dt.datetime.now(dt.UTC).isoformat()))
