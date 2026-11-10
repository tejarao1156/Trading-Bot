"""Schema v13: ``shadow_decision_features.ss_strength``/``ss_bound``/``ss_mean``/``ss_sd``/
``ss_n``/``ss_score`` (STRATEGY-SPACE-FEATURES-MIGRATION, 9 Nov 2026).

``schema.sql`` declared these six columns since 8 Nov, but no migration ever added them to an
already-existing database -- confirmed live: every single INSERT into this table, for every
strategy, has been failing with ``no column named ss_strength`` since then (caught by a broad
``except sqlite3.Error`` and only ever logged as a warning). This is the regression test named
after that real, live, silently-failing bug.
"""
from __future__ import annotations

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate

SS_COLUMNS = ("ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_n", "ss_score")


def test_schema_version_moved_to_13():
    """Pinned to >= 13, not == 13: a later migration (v14, MODEL-SOURCED-NUDGE, 9 Nov 2026 --
    `strategy_parameter_proposal.source`) legitimately moved SCHEMA_VERSION further the same
    night; this test only needs v13's own six columns to exist, which they still do regardless
    of the current version -- the same convention `test_entry_greek_columns_migration_v12.py`
    already uses for v12."""
    assert SCHEMA_VERSION >= 13


def test_a_fresh_store_has_all_six_columns(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for column in SS_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    conn.close()


def test_an_old_store_without_the_table_at_all_still_migrates_cleanly(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION      # idempotent, run twice
    conn.close()


def test_an_old_store_that_already_has_the_table_gains_the_six_columns(tmp_path):
    """The real bug this fixes, reproduced directly: a store whose
    ``shadow_decision_features`` predates the ss_* columns must gain them as NULL on its
    next migration -- never recreate the table, never lose a row that DID write
    successfully (an od_*-only or mr_*-only row, from before strategy_space ever fired)."""
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "od_move, recorded_at) VALUES ('2026-11-09T14:00:00+00:00', 'OCC', 'opening_drive', "
        "'2026-11-09', 0.02, '2026-11-09T14:00:00+00:00')")
    for column in SS_COLUMNS:
        conn.execute(f"ALTER TABLE shadow_decision_features DROP COLUMN {column}")
    conn.commit()
    for column in SS_COLUMNS:
        assert not has_column(conn, "shadow_decision_features", column), column
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    for column in SS_COLUMNS:
        assert has_column(conn, "shadow_decision_features", column), column
    row = conn.execute(
        "SELECT od_move, ss_strength, ss_bound, ss_mean, ss_sd, ss_n, ss_score "
        "FROM shadow_decision_features WHERE occ_symbol = 'OCC'").fetchone()
    assert row[0] == 0.02                       # the pre-existing row survived untouched
    assert tuple(row[1:]) == (None, None, None, None, None, None)   # additive: NULL, not 0
    conn.close()


def test_a_strategy_space_row_actually_inserts_now(tmp_path):
    """The real failure mode this bug caused: before this migration, this exact INSERT
    (the shape the generic recorder actually builds) raised
    ``sqlite3.OperationalError: table shadow_decision_features has no column named
    ss_strength``. Must succeed cleanly now."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    conn.execute(
        "INSERT INTO shadow_decision_features (cycle_at, occ_symbol, signal, market_date, "
        "ss_strength, ss_bound, ss_mean, ss_sd, ss_n, ss_score, recorded_at) VALUES "
        "('2026-11-09T14:00:00+00:00', 'OCC2', 'strategy_space', '2026-11-09', "
        "1.5, 0.3, 0.4, 0.1, 42, 1.0, '2026-11-09T14:00:00+00:00')")
    conn.commit()
    row = conn.execute(
        "SELECT ss_strength, ss_n FROM shadow_decision_features WHERE occ_symbol = 'OCC2'"
    ).fetchone()
    assert tuple(row) == (1.5, 42)
    conn.close()
