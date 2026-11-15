"""Schema v14: ``strategy_parameter_proposal.source`` (MODEL-SOURCED-NUDGE, 9 Nov 2026).

A row written before this column existed must still read it as NULL, and every reader
treats NULL as ``'measured'`` -- the only writer of this table before this column existed
was ``parameter_tuner.propose_nudge``'s own statistical method. This is the regression
test named after that convention, mirroring ``test_entry_greek_columns_migration_v12.py``
and ``test_shadow_decision_features_migration_v13.py`` exactly.
"""
from __future__ import annotations

from tbot.storage.db import SCHEMA_VERSION, connect, has_column, migrate


def test_schema_version_moved_to_14():
    assert SCHEMA_VERSION >= 14


def test_a_fresh_store_has_the_source_column(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    assert has_column(conn, "strategy_parameter_proposal", "source")
    conn.close()


def test_an_old_store_that_already_has_the_table_gains_the_source_column(tmp_path):
    """The real upgrade case: a store that already created ``strategy_parameter_proposal``
    under the OLD schema (no ``source`` column) must gain it, as NULL, the next time it
    migrates -- never recreate the table, never lose a row.

    Built by migrating a fresh store (so every OTHER column, index and constraint is
    exactly today's real schema) and then dropping just the new column -- a faithful
    "one version behind" snapshot, not a hand-typed simplification.
    """
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, proposed_at, "
        "recorded_at) VALUES ('opening_drive', 'opening_drive_move_threshold', 0.01, "
        "0.015, 0.015, 20, 'proposed', '2026-11-09T00:00:00+00:00', "
        "'2026-11-09T00:00:00+00:00')")
    conn.execute("ALTER TABLE strategy_parameter_proposal DROP COLUMN source")
    conn.commit()
    assert not has_column(conn, "strategy_parameter_proposal", "source")
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    assert has_column(conn, "strategy_parameter_proposal", "source")
    row = conn.execute(
        "SELECT current_value, source FROM strategy_parameter_proposal "
        "WHERE strategy = 'opening_drive'").fetchone()
    assert row[0] == 0.01          # the pre-existing row survived untouched
    assert row[1] is None          # additive: NULL, not 'measured' -- readers treat it as that
    conn.close()


def test_a_model_sourced_row_actually_inserts_now(tmp_path):
    """The real shape `model_proposed_nudges.record_model_nudge` writes: ``source='model'``
    on a row that otherwise looks identical to a measured one."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    conn.execute(
        "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
        "proposed_value, measured_target, independent_n, status, proposed_at, "
        "recorded_at, source) VALUES ('macd_rsi', 'macd_rsi_rsi_low', 30.0, 28.0, 28.0, "
        "25, 'proposed', '2026-11-09T00:00:00+00:00', '2026-11-09T00:00:00+00:00', "
        "'model')")
    conn.commit()
    row = conn.execute(
        "SELECT source FROM strategy_parameter_proposal WHERE strategy = 'macd_rsi'"
    ).fetchone()
    assert row[0] == "model"
    conn.close()
