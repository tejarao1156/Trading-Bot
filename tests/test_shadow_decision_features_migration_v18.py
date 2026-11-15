"""Schema v18: ``shadow_decision_features.mr_reason``/``mr_bar_ts``/``mr_closes_at``/
``mr_age_s``/``mr_holes``/``mr_in_window``/``mr_slot_ts`` (MR-MAXIMAL-CAPTURE, 13 Nov 2026,
``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 5).

``macd_rsi``'s own ``BarReading``/``Decision`` already compute ``bar_ts``/``closes_at``/
``age_s``/``holes`` and ``in_window``/``slot_ts`` every cycle a signal fires; the real
``OrderIntent`` this strategy builds already carries ``reason`` (``Decision.reason``) inside
its own ``meta["macd_rsi"]`` dict. None of the seven reached this table before this migration.
Named and shaped exactly like ``test_shadow_decision_features_migration_v16.py``, the regression
test for the last time a column this table's own writer used was declared in ``schema.sql`` but
never migrated onto an already-existing database.
"""
from __future__ import annotations

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate

MR_NEW_COLUMNS = ("mr_reason", "mr_bar_ts", "mr_closes_at", "mr_age_s", "mr_holes",
                  "mr_in_window", "mr_slot_ts")


def test_schema_version_moved_to_18():
    """Pinned to >= 18, not == 18, the same convention every prior migration test here uses:
    only these seven columns' existence is this test's own concern."""
    assert SCHEMA_VERSION >= 18


def test_a_fresh_store_has_all_seven_columns(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for column in MR_NEW_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    conn.close()


def test_an_old_store_without_the_table_at_all_still_migrates_cleanly(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION      # idempotent, run twice
    conn.close()


def test_an_old_store_that_already_has_the_table_gains_the_seven_columns(tmp_path):
    """The real shape this migration must handle: a store whose ``shadow_decision_features``
    predates these seven columns must gain them as NULL on its next migration -- never recreate
    the table, never lose a pre-existing ``mr_rsi``-only row."""
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "mr_rsi, recorded_at) VALUES ('2026-11-13T14:00:00+00:00', 'OCC', 'macd_rsi', "
        "'2026-11-13', 55.0, '2026-11-13T14:00:00+00:00')")
    for column in MR_NEW_COLUMNS:
        conn.execute(f"ALTER TABLE shadow_decision_features DROP COLUMN {column}")
    conn.commit()
    for column in MR_NEW_COLUMNS:
        assert not has_column(conn, "shadow_decision_features", column), column
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    for column in MR_NEW_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    row = conn.execute(
        "SELECT mr_rsi, mr_reason, mr_bar_ts, mr_closes_at, mr_age_s, mr_holes, "
        "mr_in_window, mr_slot_ts FROM shadow_decision_features "
        "WHERE occ_symbol = 'OCC'").fetchone()
    assert row[0] == 55.0                         # the pre-existing row survived untouched
    assert tuple(row[1:]) == (None, None, None, None, None, None, None)   # additive: NULL
    conn.close()


def test_a_row_with_all_seven_new_columns_actually_inserts_now(tmp_path):
    """The real failure mode a missed migration causes: before this migration landed, this
    exact INSERT (the shape the generic recorder actually builds once the writer uses these
    columns) would raise ``sqlite3.OperationalError: table shadow_decision_features has no
    column named mr_reason``. Must succeed cleanly."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "mr_reason, mr_bar_ts, mr_closes_at, mr_age_s, mr_holes, mr_in_window, mr_slot_ts, "
        "recorded_at) VALUES ('2026-11-13T14:00:00+00:00', 'OCC2', 'macd_rsi', "
        "'2026-11-13', 'RSI 28.3 <= 30 and the MACD histogram ...', "
        "'2026-11-13T10:35:00-05:00', '2026-11-13T10:40:00-05:00', 42.5, 0, 1, "
        "'2026-11-13T10:35:00-05:00', '2026-11-13T14:00:00+00:00')")
    conn.commit()
    row = conn.execute(
        "SELECT mr_reason, mr_bar_ts, mr_closes_at, mr_age_s, mr_holes, mr_in_window, "
        "mr_slot_ts FROM shadow_decision_features WHERE occ_symbol = 'OCC2'").fetchone()
    assert row[0] == "RSI 28.3 <= 30 and the MACD histogram ..."
    assert row[1] == "2026-11-13T10:35:00-05:00"
    assert row[2] == "2026-11-13T10:40:00-05:00"
    assert row[3] == 42.5
    assert row[4] == 0
    assert row[5] == 1
    assert row[6] == "2026-11-13T10:35:00-05:00"
    conn.close()
