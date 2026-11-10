"""Schema v12: ``trade_postmortem.delta_in``/``gamma_in``/``theta_in``/``vega_in``
(RAW-GREEKS-DAILY-REVIEW, 9 Nov 2026) -- additive, defaultless, and the store that
already shipped ``trade_postmortem`` without them must still pick them up.
"""
from __future__ import annotations

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate


def test_schema_version_moved_to_12():
    """Pinned to >= 12, not == 12: two later migrations (v13, STRATEGY-SPACE-FEATURES-MIGRATION;
    v14, MODEL-SOURCED-NUDGE, 9 Nov 2026 -- `strategy_parameter_proposal.source`) legitimately
    moved SCHEMA_VERSION further the same night; this test only needs v12's own four columns to
    exist, which they still do regardless of the current version."""
    assert SCHEMA_VERSION >= 12


def test_a_fresh_store_has_all_four_columns(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for column in ("delta_in", "gamma_in", "theta_in", "vega_in"):
        assert has_column(conn, "trade_postmortem", column), column
    conn.close()


def test_an_old_store_without_the_table_at_all_still_migrates_cleanly(tmp_path):
    """``CREATE TABLE IF NOT EXISTS`` from ``schema.sql`` already creates the table
    with all four columns on a store that never had it -- the common real case,
    since ``trade_postmortem`` was never shipped without them in production."""
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION      # idempotent, run twice
    conn.close()


def test_an_old_store_that_already_has_the_table_gains_the_four_columns(tmp_path):
    """The real upgrade case: a store that already created ``trade_postmortem``
    under the OLD schema (no Greek columns at all) must gain them, as NULL, the
    next time it migrates -- never recreate the table, never lose a row.

    Built by migrating a fresh store (so every OTHER column, index and
    constraint is exactly today's real schema) and then dropping just the four
    new columns -- a faithful "one version behind" snapshot, not a hand-typed
    simplification that could mask a real migration failure.
    """
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, "
        "exit_order_id, occ_symbol, quantity, market_date, opened_at, closed_at, status, "
        "net, delta_in, gamma_in, theta_in, vega_in, computed_at) VALUES ('k','pm1','e','x',"
        "'OCC',1,'2026-11-09','2026-11-09T00:00:00+00:00','2026-11-09T00:00:00+00:00',"
        "'complete',1.0,0.1,0.2,0.3,0.4,'2026-11-09T00:00:00+00:00')")
    for column in ("delta_in", "gamma_in", "theta_in", "vega_in"):
        conn.execute(f"ALTER TABLE trade_postmortem DROP COLUMN {column}")
    conn.commit()
    for column in ("delta_in", "gamma_in", "theta_in", "vega_in"):
        assert not has_column(conn, "trade_postmortem", column), column
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    for column in ("delta_in", "gamma_in", "theta_in", "vega_in"):
        assert has_column(conn, "trade_postmortem", column), column
    row = conn.execute(
        "SELECT delta_in, gamma_in, theta_in, vega_in, net FROM trade_postmortem "
        "WHERE trip_key = 'k'").fetchone()
    assert tuple(row) == (None, None, None, None, 1.0)   # additive, defaultless: NULL, not 0.0
    conn.close()
