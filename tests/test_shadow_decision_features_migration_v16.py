"""Schema v16: ``shadow_decision_features.od_why``/``od_bar_age_s``/``od_in_window``/
``od_quote_age_s``/``od_underlying_age_s`` (OD-MAXIMAL-CAPTURE, 13 Nov 2026,
``docs/STRATEGY-DATA-MAXIMAL-CAPTURE-PLAN-2026-11-13.md`` Tier 1 item 4).

``opening_drive``'s own ``DriveReading`` already computes ``why``/``bar_age_s``/``in_window``
every cycle, and the real ``OrderIntent`` this strategy builds already carries
``quote_age_s``/``underlying_age_s`` -- none of the five reached this table before this
migration. Named and shaped exactly like ``test_shadow_decision_features_migration_v13.py``,
the regression test for the last time a column this table's own writer used was declared in
``schema.sql`` but never migrated onto an already-existing database.
"""
from __future__ import annotations

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate

OD_NEW_COLUMNS = ("od_why", "od_bar_age_s", "od_in_window", "od_quote_age_s",
                  "od_underlying_age_s")


def test_schema_version_moved_to_16():
    """Pinned to >= 16, not == 16, the same convention every prior migration test here uses:
    only these five columns' existence is this test's own concern."""
    assert SCHEMA_VERSION >= 16


def test_a_fresh_store_has_all_five_columns(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for column in OD_NEW_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    conn.close()


def test_an_old_store_without_the_table_at_all_still_migrates_cleanly(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION      # idempotent, run twice
    conn.close()


def test_an_old_store_that_already_has_the_table_gains_the_five_columns(tmp_path):
    """The real shape this migration must handle: a store whose ``shadow_decision_features``
    predates these five columns must gain them as NULL on its next migration -- never recreate
    the table, never lose a pre-existing ``od_move``-only row."""
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "od_move, recorded_at) VALUES ('2026-11-13T14:00:00+00:00', 'OCC', 'opening_drive', "
        "'2026-11-13', 0.02, '2026-11-13T14:00:00+00:00')")
    for column in OD_NEW_COLUMNS:
        conn.execute(f"ALTER TABLE shadow_decision_features DROP COLUMN {column}")
    conn.commit()
    for column in OD_NEW_COLUMNS:
        assert not has_column(conn, "shadow_decision_features", column), column
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    for column in OD_NEW_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    row = conn.execute(
        "SELECT od_move, od_why, od_bar_age_s, od_in_window, od_quote_age_s, "
        "od_underlying_age_s FROM shadow_decision_features WHERE occ_symbol = 'OCC'").fetchone()
    assert row[0] == 0.02                        # the pre-existing row survived untouched
    assert tuple(row[1:]) == (None, None, None, None, None)   # additive: NULL, not a fabricated value
    conn.close()


def test_a_row_with_all_five_new_columns_actually_inserts_now(tmp_path):
    """The real failure mode a missed migration causes: before this migration landed, this
    exact INSERT (the shape the generic recorder actually builds once the writer uses these
    columns) would raise ``sqlite3.OperationalError: table shadow_decision_features has no
    column named od_why``. Must succeed cleanly."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "od_why, od_bar_age_s, od_in_window, od_quote_age_s, od_underlying_age_s, "
        "recorded_at) VALUES ('2026-11-13T14:00:00+00:00', 'OCC2', 'opening_drive', "
        "'2026-11-13', 'opening drive +0.40% from the open', 12.5, 1, 3.2, 1.1, "
        "'2026-11-13T14:00:00+00:00')")
    conn.commit()
    row = conn.execute(
        "SELECT od_why, od_bar_age_s, od_in_window, od_quote_age_s, od_underlying_age_s "
        "FROM shadow_decision_features WHERE occ_symbol = 'OCC2'").fetchone()
    assert row[0] == "opening drive +0.40% from the open"
    assert row[1] == 12.5
    assert row[2] == 1
    assert row[3] == 3.2
    assert row[4] == 1.1
    conn.close()
