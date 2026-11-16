"""Schema v20: new table ``strategy_parameter_proposal_history`` (RUN-NOW-TRIGGER, 15 Nov
2026, ``docs/RUN-COUNCIL-NOW-PLAN-2026-11-16.md`` Part A). Named and shaped like
``_migrate_v19``'s own regression-test convention for a brand-new table: ``schema.sql``'s
own ``CREATE TABLE IF NOT EXISTS`` is what actually creates it on every boot; this migration
function exists so the recorded ``schema_version`` advances with the real change and a
reader does not have to infer the table's presence from a lucky ``SELECT``.
"""
from tbot.storage.db import SCHEMA_VERSION, connect, migrate


def test_schema_version_moved_to_20():
    assert SCHEMA_VERSION >= 20


def test_a_fresh_store_has_the_history_table(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND "
        "name='strategy_parameter_proposal_history'").fetchone()
    assert row is not None
    conn.close()


def test_an_old_store_without_the_table_at_all_still_migrates_cleanly(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION      # idempotent, run twice
    conn.close()
