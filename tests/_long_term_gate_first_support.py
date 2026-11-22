"""The ``long_term_gate_first`` table's DDL, for the tests of the gate-first record, until schema v24
(W3-SCHEMA, ``storage/schema.sql``) carries it.

This is the exact text the wave-3 contract hands W3-SCHEMA (``HANDOFF.md`` of W3-MONEY-A). Local to the
data folder and held from the shared Postgres. When v24 merges, ``schema.sql`` creates the table and this
fixture's ``CREATE TABLE IF NOT EXISTS`` becomes a no-op: the DDL must then stay equal to the schema's
(``test_the_gate_first_fixture_ddl_drifted_from_the_schema`` fails the build if it does not).
"""
from __future__ import annotations

import sqlite3

DDL = """\
CREATE TABLE IF NOT EXISTS long_term_gate_first (
    cycle_at                  TEXT NOT NULL,   -- UTC ISO of the engine's aware clock, the text long_term_prediction.cycle_at uses
    market_date               TEXT NOT NULL,   -- Eastern trading date
    direction                 TEXT,            -- 'up' | 'down'
    live_occ                  TEXT NOT NULL,   -- the live picker's contract
    live_allowed              INTEGER NOT NULL,
    live_refusing             TEXT,            -- ';'-joined reason codes of the live decision, when refused
    n_ranked                  INTEGER,         -- contracts ranked, live pick included; a lower bound when walk_end = 'cap'
    n_examined                INTEGER,         -- alternatives evaluated (the live pick is not counted)
    first_allowed_occ         TEXT,            -- NULL = none of the examined passed every rule (read with walk_end)
    first_allowed_rank        INTEGER,         -- 1 = the live pick
    first_allowed_ask         REAL,
    first_allowed_quote_age_s REAL,            -- NULL when not measured, never 0
    walk_end                  TEXT NOT NULL,   -- skipped | found | exhausted | cap | deadline
    first_allowed_book_tier   TEXT,            -- hot | warm | NULL (not the Webull chain)
    first_allowed_carried     INTEGER,         -- 1 | 0 | NULL (the source never says: not "not carried")
    examined_blockers         TEXT,            -- JSON {rule code: count} over the examined alternatives
    recorded_at               TEXT NOT NULL,
    PRIMARY KEY (cycle_at, live_occ)
);
"""


def make_table(conn: sqlite3.Connection) -> None:
    conn.execute(DDL)
    conn.commit()
