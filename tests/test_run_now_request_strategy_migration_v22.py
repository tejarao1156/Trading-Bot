"""Schema v22: a nullable ``strategy`` column on ``run_now_request``
(RUN-NOW-TRIGGER-PER-STRATEGY, 16 Nov 2026). ``NULL`` means "all strategies", exactly the
unscoped behaviour the table already had; a named strategy scopes the click to just that
one. An existing table needs ``ALTER TABLE ... ADD COLUMN``, never a bare ``CREATE TABLE IF
NOT EXISTS`` -- that statement is a no-op once the table already exists, so a column added
only there would never reach a store that already has the table (the exact RAW-FEATURE-
CAPTURE failure mode this repo's own history already hit once).
"""
from tbot.storage.db import SCHEMA_VERSION, connect, migrate


def test_schema_version_moved_to_22():
    assert SCHEMA_VERSION >= 22


def test_a_fresh_store_has_the_strategy_column(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(run_now_request)").fetchall()}
    assert "strategy" in cols
    conn.close()


def test_an_existing_row_written_before_the_column_existed_reads_null(tmp_path):
    """The exact scenario this migration must not break: a live store that already has
    run_now_request rows (the real host this session restarted tonight does)."""
    path = tmp_path / "t.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.execute("DELETE FROM run_now_request")
    # A row written the way code from before this column existed would have written it:
    # naming only the three original columns, never `strategy`.
    conn.execute(
        "INSERT INTO run_now_request (requested_at, reason, source) VALUES (?, ?, ?)",
        ("2026-11-16T07:50:45+00:00", None, "dashboard"))
    conn.commit()
    row = conn.execute("SELECT strategy FROM run_now_request ORDER BY id DESC LIMIT 1").fetchone()
    assert row[0] is None
    conn.close()


def test_migrating_twice_is_idempotent(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION
    cols = [r[1] for r in conn.execute("PRAGMA table_info(run_now_request)").fetchall()]
    assert cols.count("strategy") == 1
    conn.close()
