"""Schema v9: the tables and columns build group L1 adds, and nothing else.

``docs/audit/DESIGN-learning-speedup-2026-09-27.md`` section 4.1. L1 is
explicitly "not wired yet (L4)": creating this schema must not change any
existing behaviour. These tests are the requirement-zero guard for that claim,
not a test of the (not yet built) prior itself.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate
from tbot.storage.signal_reading import (
    due_readings,
    record_reading,
    resolve_reading,
)

DAY = dt.date(2026, 9, 18)
T0 = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "t.sqlite3")
    migrate(c)
    yield c
    c.close()


def test_migrating_a_fresh_store_creates_both_new_tables(conn):
    """`signal_reading_hold` and `reading_prior_verdict` both exist after v9.

    L1 owns `schema.sql` and creates both DDLs from section 4.1; L2 is the
    only writer of the second table, but this file names it.
    """
    for table in ("signal_reading_hold", "reading_prior_verdict"):
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name=?",
            (table,)).fetchone()
        assert row is not None, f"{table} was not created"


def test_migrating_twice_does_not_duplicate_or_fail(tmp_path):
    """Idempotent: a restart runs `migrate()` again on the same store."""
    c = connect(tmp_path / "t.sqlite3")
    assert migrate(c) == SCHEMA_VERSION
    assert migrate(c) == SCHEMA_VERSION
    n, = c.execute(
        "SELECT COUNT(*) FROM schema_version WHERE version = ?",
        (SCHEMA_VERSION,)).fetchone()
    assert n == 1
    c.close()


def test_v9_adds_four_nullable_columns_to_signal_reading(conn):
    """The 5-minute table gains provenance columns, all additive and NULL.

    Historical rows read NULL on all four -- a default would assert a
    provenance nobody measured, the same rule `_add_column`'s own docstring
    states for every migration in this file since v4.
    """
    for col in ("underlying_realtime", "spot_age_s", "capability_level",
                "resolved_at"):
        assert has_column(conn, "signal_reading", col), f"v9 did not add {col}"

    assert record_reading(conn, cycle_at=T0, market_date=DAY, tag="momentum",
                          direction="up", confidence=0.2, spot_at=100.0,
                          spot_source="test", horizon_min=5.0) is True
    row = conn.execute(
        "SELECT underlying_realtime, spot_age_s, capability_level, resolved_at"
        " FROM signal_reading WHERE tag = 'momentum'").fetchone()
    assert tuple(row) == (None, None, None, None)


def test_the_v9_migration_left_the_five_minute_grade_working_unchanged(conn):
    """Requirement zero: creating the hold schema changes no existing path.

    The exact round trip `test_signal_grading.py` already exercises --
    record, then resolve against a moved spot -- must behave identically with
    the new tables and columns present.
    """
    assert record_reading(conn, cycle_at=T0, market_date=DAY, tag="momentum",
                          direction="up", confidence=0.2, spot_at=100.0,
                          spot_source="test", horizon_min=5.0) is True
    due = due_readings(conn, T0 + dt.timedelta(minutes=5))
    assert len(due) == 1
    assert resolve_reading(conn, due[0], spot_now=101.0, source="test") is True
    row = conn.execute(
        "SELECT resolved, correct FROM signal_reading WHERE tag = 'momentum'"
    ).fetchone()
    assert (row["resolved"], row["correct"]) == (1, 1)
