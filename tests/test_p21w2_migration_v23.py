"""Schema v23: the one migration of the 20-21 Nov wave 2 (S-0).

``_migrate_v23`` carries every DDL of the wave in one version, so the two groups that write the
new columns and tables (W2-SCHEMA for the option book and the chain summary, W2-RECORDS for the
shadow records) cannot each bump the version and collide at the join. What is pinned here:

* a ledger at v22 gains every new column and table, and no row is lost or changed;
* a fresh ledger builds at v23 with the same columns, in the same types, as a migrated one;
* migrating twice changes nothing;
* no new column carries a default (an old row does not know its own session phase or scope:
  it reads NULL, never ``full`` -- CLAUDE.md section 2, "unknown is not zero");
* the mirror's DDL declares every new column (``declared_columns``), so the first boot after the wave-2 restart
  adds all nine to the tables that already exist in the SHARED Postgres and creates the four new tables there
  (their ROWS are not copied: the four tables are off the mirror list). The operator said yes on 21 Nov 2026
  at 19:00:26 ET, so ``postgres.HELD_BACK_FROM_SHARED_DATABASE`` is empty; what is sent, held (with a hold built
  inside the test) and released is pinned in ``test_p21w2_mirror_v23_first_boot.py``.

Tests are named after the mistake they catch. The columns below are the contract of the wave-2
map (``~/tbot-wt/p21-w2-map.md``, section (e)); once this has merged, a change to one is a new
version, not an edit of this one.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from tbot.storage import db as db_module
from tbot.storage.db import SCHEMA_VERSION, connect, migrate

# (table, column, declared type) of every column the wave adds to a table that already exists.
NEW_COLUMNS: tuple[tuple[str, str, str], ...] = (
    ("chain_summary", "session_phase", "TEXT"),
    ("chain_summary", "book_scope", "TEXT"),
    ("gex_levels", "session_phase", "TEXT"),
    ("gex_levels", "book_scope", "TEXT"),
    ("news_item", "first_title", "TEXT"),
    ("news_item", "first_published_ts", "TEXT"),
    ("news_item", "title_changed_at", "TEXT"),
    ("macd_rsi_bar", "best_outcome", "TEXT"),
    ("macd_rsi_bar", "best_outcome_at", "TEXT"),
)

NEW_TABLES: dict[str, tuple[tuple[str, str], ...]] = {
    "shadow_prediction_also": (
        ("cycle_at", "TEXT"), ("occ_symbol", "TEXT"), ("signal", "TEXT"),
        ("market_date", "TEXT"), ("confidence", "REAL"), ("held_by_signal", "TEXT"),
        ("recorded_at", "TEXT"),
    ),
    "signal_desk_silence": (
        ("day", "TEXT"), ("signal", "TEXT"), ("code", "TEXT"), ("n", "INTEGER"),
        ("last_detail", "TEXT"), ("first_at", "TEXT"), ("last_at", "TEXT"),
    ),
    "big_move_record": (
        ("day", "TEXT"), ("trigger", "TEXT"), ("started_at", "TEXT"), ("triggered_at", "TEXT"),
        ("direction", "TEXT"), ("move_pct", "REAL"), ("sigma_mult", "REAL"),
        ("spot_at_trigger", "REAL"), ("spot_plus_30m", "REAL"), ("spot_plus_30m_at", "TEXT"),
        ("quality", "TEXT"), ("tape_source", "TEXT"), ("long_term_action", "TEXT"),
        ("recorded_at", "TEXT"),
    ),
    # R2 of W2-RECORDS' review: a day with no big move and a day the pass never ran must not read the
    # same. One row per Eastern session date, written by the once-a-day PD-2 pass.
    "big_move_coverage": (
        ("session_date", "TEXT"), ("ran_at", "TEXT"), ("status", "TEXT"), ("moves", "INTEGER"),
        ("tape_rows", "INTEGER"), ("detail", "TEXT"),
    ),
}

NEW_TABLE_KEYS: dict[str, tuple[str, ...]] = {
    "shadow_prediction_also": ("cycle_at", "occ_symbol", "signal"),
    "signal_desk_silence": ("day", "signal", "code"),
    "big_move_record": ("day", "trigger", "started_at"),
    "big_move_coverage": ("session_date",),
}

TABLES_WITH_NEW_COLUMNS = ("chain_summary", "gex_levels", "news_item", "macd_rsi_bar")


def _columns(conn: sqlite3.Connection, table: str) -> list[tuple[str, str, int, object]]:
    """(name, declared type, pk position, default) of each column, in declaration order."""
    return [(r[1], r[2], r[5], r[4])
            for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]


def _names(conn: sqlite3.Connection, table: str) -> list[str]:
    return [c[0] for c in _columns(conn, table)]


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
                        (table,)).fetchone() is not None


def _make_v22(conn: sqlite3.Connection) -> None:
    """Turn a freshly migrated (and so empty) ledger into the shape a v22 ledger had: no
    wave-two column, no wave-two table, no version-23 row.

    ``ALTER TABLE DROP COLUMN`` is not used: SQLite edits the stored CREATE text and the
    comments between columns make it write invalid SQL. Each table is rebuilt from its own
    ``PRAGMA table_info`` without the new columns (same names, types, NOT NULL and key as v22;
    the indexes come back when ``migrate`` runs ``schema.sql`` again)."""
    assert all(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] == 0
               for t in TABLES_WITH_NEW_COLUMNS), "rebuild a v22 shape from an empty ledger"
    added = {(t, c) for t, c, _ in NEW_COLUMNS}
    for table in ("gex_levels", "chain_summary", "news_item", "macd_rsi_bar"):
        info = conn.execute(f"PRAGMA table_info({table})").fetchall()
        keep = [r for r in info if (table, r[1]) not in added]
        defs = [f"{r[1]} {r[2]}" + (" NOT NULL" if r[3] else "")
                + (f" DEFAULT {r[4]}" if r[4] is not None else "") for r in keep]
        keys = [r[1] for r in sorted(keep, key=lambda r: r[5]) if r[5] > 0]
        if keys:
            defs.append(f"PRIMARY KEY ({', '.join(keys)})")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"CREATE TABLE {table} ({', '.join(defs)})")
    for table in NEW_TABLES:
        conn.execute(f"DROP TABLE {table}")
    conn.execute("DELETE FROM schema_version WHERE version >= 23")
    conn.commit()


def _seed_v22_rows(conn: sqlite3.Connection) -> dict[str, list[tuple]]:
    """Rows written the way v22 code wrote them: naming only the v22 columns."""
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
        "contracts_usable, atm_iv, put_call_oi_ratio, data_age_s, age_is_measured, "
        "assumed_delay_s, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("webull~2026-11-20T14:31", "2026-11-20T14:31:02+00:00", "webull", 391.5, 4854, 4516,
         0.52, 0.48, 3, 1, None, "2026-11-20T14:31:05+00:00"))
    conn.execute(
        "INSERT INTO gex_levels (snapshot_key, snapshot_ts, total_gex, call_gex, put_gex, "
        "zero_gamma_level, call_wall, put_wall, source, oi_asof, recorded_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        ("webull~2026-11-20T14:31", "2026-11-20T14:31:02+00:00", 1.5e9, 2.0e9, -0.5e9, 390.0,
         400.0, 380.0, "webull", "2026-11-19", "2026-11-20T14:31:05+00:00"))
    conn.execute(
        "INSERT INTO news_item (news_id, source, origin_domain, url, title, published_ts, "
        "ts_kind, ts_precision, title_hash, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
        ("cnbc:1", "cnbc", "cnbc.com", "https://example.test/1", "Tesla headline",
         "2026-11-20T14:00:00+00:00", "published", "second", "h1",
         "2026-11-20T14:01:00+00:00"))
    conn.execute(
        "INSERT INTO macd_rsi_bar (day, bar_ts, closes_at, status, reason, outcome, "
        "recorded_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        ("2026-11-20", "2026-11-20T14:30:00+00:00", "2026-11-20T14:35:00+00:00", "signal",
         "rsi low", "blocked:r6", "2026-11-20T14:35:01+00:00", "2026-11-20T14:36:00+00:00"))
    conn.commit()
    snapshot: dict[str, list[tuple]] = {}
    for table in TABLES_WITH_NEW_COLUMNS:
        snapshot[table] = conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
    return snapshot


def _fresh(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    migrate(conn)
    return conn


def test_schema_version_moved_to_23():
    assert SCHEMA_VERSION >= 23


def test_a_fresh_ledger_builds_at_v23(tmp_path):
    conn = _fresh(tmp_path / "t.sqlite3")
    for table, column, kind in NEW_COLUMNS:
        found = {c[0]: c[1] for c in _columns(conn, table)}
        assert column in found, f"{table}.{column} missing from a fresh ledger"
        assert found[column] == kind
    for table, cols in NEW_TABLES.items():
        assert _table_exists(conn, table), f"{table} missing from a fresh ledger"
        assert tuple((c[0], c[1]) for c in _columns(conn, table)) == cols
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = ?",
                        (SCHEMA_VERSION,)).fetchone() is not None
    conn.close()


def test_a_ledger_from_v22_did_not_gain_the_wave_two_columns(tmp_path):
    """The mistake: ``CREATE TABLE IF NOT EXISTS`` is a no-op on a table that exists, so a
    column added only in schema.sql never reaches a ledger that already has the table."""
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)
    _make_v22(conn)
    for table, column, _ in NEW_COLUMNS:
        assert column not in _names(conn, table), "the fixture did not make a v22 ledger"
    before = _seed_v22_rows(conn)
    conn.close()

    conn = connect(path)
    assert migrate(conn) == SCHEMA_VERSION
    for table, column, kind in NEW_COLUMNS:
        found = {c[0]: c[1] for c in _columns(conn, table)}
        assert column in found, f"{table}.{column} not added to an existing table"
        assert found[column] == kind
    for table in NEW_TABLES:
        assert _table_exists(conn, table)
    # `migrate` records the version it brought the store to (SCHEMA_VERSION), not every version on the way: since
    # wave 3 (v24) that is 24, so this reads the current version and not a literal 23.
    assert conn.execute("SELECT 1 FROM schema_version WHERE version = ?", (SCHEMA_VERSION,)).fetchone()
    # No row lost, none changed: the old columns read back exactly, the new ones read NULL.
    for table in TABLES_WITH_NEW_COLUMNS:
        old_width = len(before[table][0])
        after = conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2").fetchall()
        assert len(after) == len(before[table]), f"{table} lost a row"
        for old, new in zip(before[table], after, strict=True):
            assert tuple(new[:old_width]) == tuple(old), f"{table} changed an old value"
            assert all(v is None for v in new[old_width:]), (
                f"{table}: an old row was handed a value for a new column")
    conn.close()


def test_a_new_column_was_not_added_to_an_existing_table(tmp_path):
    """``_migrate_v23`` alone, with schema.sql not re-run, must add the columns itself: the
    ALTER is the migration, ``schema.sql`` only serves a ledger built from nothing."""
    conn = _fresh(tmp_path / "t.sqlite3")
    _make_v22(conn)
    db_module._migrate_v23(conn)
    for table, column, _ in NEW_COLUMNS:
        assert column in _names(conn, table), f"_migrate_v23 did not add {table}.{column}"
    conn.close()


def test_the_v23_migration_ran_twice_changed_the_ledger(tmp_path):
    path = tmp_path / "t.sqlite3"
    conn = _fresh(path)
    _make_v22(conn)
    _seed_v22_rows(conn)
    assert migrate(conn) == SCHEMA_VERSION
    first = (
        conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
        {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES_WITH_NEW_COLUMNS},
    )
    assert migrate(conn) == SCHEMA_VERSION
    db_module._migrate_v23(conn)
    second = (
        conn.execute("SELECT name, sql FROM sqlite_master ORDER BY name").fetchall(),
        {t: conn.execute(f"SELECT * FROM {t}").fetchall() for t in TABLES_WITH_NEW_COLUMNS},
    )
    assert first == second
    for table, column, _ in NEW_COLUMNS:
        assert _names(conn, table).count(column) == 1
    conn.close()


def test_a_fresh_and_a_migrated_ledger_end_with_the_same_columns(tmp_path):
    """The two roads to v23 must converge: the ledger built from nothing and the ledger altered
    from v22 hold the same set of (column, type) per table."""
    fresh = _fresh(tmp_path / "fresh.sqlite3")
    old = _fresh(tmp_path / "old.sqlite3")
    _make_v22(old)
    migrate(old)
    for table in (*TABLES_WITH_NEW_COLUMNS, *NEW_TABLES):
        a = {(c[0], c[1]) for c in _columns(fresh, table)}
        b = {(c[0], c[1]) for c in _columns(old, table)}
        assert a == b, f"{table}: a fresh ledger and a migrated one differ: {a ^ b}"
    fresh.close()
    old.close()


def test_a_new_column_carried_a_default_for_rows_that_do_not_know_their_value(tmp_path):
    """Unknown is not 'full' (CLAUDE.md section 2): no new column has a default, on either
    road."""
    fresh = _fresh(tmp_path / "fresh.sqlite3")
    old = _fresh(tmp_path / "old.sqlite3")
    _make_v22(old)
    migrate(old)
    for conn in (fresh, old):
        for table, column, _ in NEW_COLUMNS:
            by_name = {c[0]: c for c in _columns(conn, table)}
            assert by_name[column][3] is None, f"{table}.{column} has a default"
    fresh.close()
    old.close()


def test_a_writer_that_names_only_the_old_columns_stopped_working(tmp_path):
    """The old writers (the history recorder before S-1) name the v22 columns only: they must
    still write, and the new columns read NULL."""
    conn = _fresh(tmp_path / "t.sqlite3")
    conn.execute(
        "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen, "
        "contracts_usable, atm_iv, put_call_oi_ratio, data_age_s, age_is_measured, "
        "assumed_delay_s, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        ("k", "2026-11-20T14:31:02+00:00", "webull", 391.5, 10, 9, 0.5, 0.5, 3, 1, None,
         "2026-11-20T14:31:05+00:00"))
    row = conn.execute("SELECT session_phase, book_scope FROM chain_summary").fetchone()
    assert tuple(row) == (None, None)
    conn.close()


def test_the_new_tables_are_keyed_on_their_natural_key(tmp_path):
    """Every write is idempotent on a natural key (CLAUDE.md section 6): the same row twice is
    one row, not two."""
    conn = _fresh(tmp_path / "t.sqlite3")
    for table, key in NEW_TABLE_KEYS.items():
        pk = [c[0] for c in sorted(_columns(conn, table), key=lambda c: c[2]) if c[2] > 0]
        assert tuple(pk) == key, f"{table}: primary key is {pk}, expected {key}"
    conn.close()


def test_a_coverage_row_with_an_unknown_status_was_stored(tmp_path):
    """``big_move_coverage.status`` is one of ran, no_tape, write_failed. A word the writer made up is
    refused by the table, not stored: a coverage record that can say anything says nothing."""
    conn = _fresh(tmp_path / "t.sqlite3")
    for i, status in enumerate(("ran", "no_tape", "write_failed")):
        conn.execute("INSERT INTO big_move_coverage (session_date, ran_at, status) VALUES (?, ?, ?)",
                     (f"2026-11-{10 + i}", "2026-11-20T21:30:00+00:00", status))
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO big_move_coverage (session_date, ran_at, status) VALUES (?, ?, ?)",
                     ("2026-11-20", "2026-11-20T21:30:00+00:00", "done"))
    with pytest.raises(sqlite3.IntegrityError):               # a pass that ran at no time is not a pass
        conn.execute("INSERT INTO big_move_coverage (session_date, ran_at, status) VALUES (?, ?, ?)",
                     ("2026-11-23", None, "ran"))
    # the counts are unknown (NULL) until the pass says them: unknown is not zero
    conn.execute("INSERT INTO big_move_coverage (session_date, ran_at, status) VALUES (?, ?, ?)",
                 ("2026-11-24", "2026-11-24T21:30:00+00:00", "no_tape"))
    row = conn.execute("SELECT moves, tape_rows, detail FROM big_move_coverage "
                       "WHERE session_date = '2026-11-24'").fetchone()
    assert tuple(row) == (None, None, None)
    conn.close()


def test_the_desk_attribution_table_has_its_day_index(tmp_path):
    """The review reads ``shadow_prediction_also`` by Eastern date, once a day."""
    conn = _fresh(tmp_path / "t.sqlite3")
    names = {r[1] for r in conn.execute("PRAGMA index_list(shadow_prediction_also)")}
    assert "ix_shadow_prediction_also_day" in names
    conn.close()


def test_the_wave_two_tables_stay_local_only():
    """Decided in S-0: none of the four new tables is row-mirrored (a review line reads them
    from this disk). The schema still reaches Postgres, like every table, and that is the only
    way they get there."""
    from tbot.storage.postgres import LEDGER_TABLES
    mirrored = {m.table for m in LEDGER_TABLES}
    for table in NEW_TABLES:
        assert table not in mirrored


def test_the_mirror_will_add_the_new_columns_to_an_existing_postgres_table():
    """``_add_missing_columns`` adds what ``declared_columns`` reads out of the translated
    schema. A column the translation does not declare never reaches the shared Postgres, and
    the mirror's INSERT that names it then fails for ever."""
    from tbot.storage.postgres import declared_columns, to_postgres_schema
    sql = to_postgres_schema(
        (Path(db_module.__file__).with_name("schema.sql")).read_text())
    declared = {t: {c for c, _ in cols} for t, cols in declared_columns(sql).items()}
    for table, column, _ in NEW_COLUMNS:
        assert column in declared[table], f"{table}.{column} is not in the mirror's DDL"
    for table, cols in NEW_TABLES.items():
        assert {c for c, _ in cols} <= declared[table]


LIVE_COPY_ENV = "TBOT_V23_SOURCE_LEDGER"


@pytest.mark.skipif(not os.environ.get(LIVE_COPY_ENV),
                    reason=f"set {LIVE_COPY_ENV} to a ledger path to run this on a copy of it")
def test_a_copy_of_the_live_ledger_migrates_to_v23_with_no_row_lost(tmp_path):
    """Opt-in: copy a real ledger (sqlite3 backup API, the source opened ``mode=ro`` with
    ``query_only``) into ``tmp_path`` and migrate the COPY. Every table keeps its row count and
    the new columns read NULL on every old row. The integrator runs this before the go-live
    restart, with ``TBOT_V23_SOURCE_LEDGER=~/.trading-bot/tbot.sqlite3``."""
    source_path = Path(os.environ[LIVE_COPY_ENV]).expanduser()
    source = sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
    source.execute("PRAGMA query_only = ON")
    copy_path = tmp_path / "copy.sqlite3"
    target = sqlite3.connect(copy_path)
    source.backup(target)
    source.close()
    tables = [r[0] for r in target.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    before = {t: target.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0] for t in tables}
    target.close()

    conn = connect(copy_path)
    assert migrate(conn) == SCHEMA_VERSION
    for table in tables:
        now = conn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        if table == "schema_version":
            # The one table that may grow: migrate records the version it brought the store to.
            assert now in (before[table], before[table] + 1)
            assert conn.execute("SELECT 1 FROM schema_version WHERE version = ?",
                                (SCHEMA_VERSION,)).fetchone() is not None
            continue
        assert now == before[table], f"{table}: {before[table]} rows before, {now} after"
    for table, column, _ in NEW_COLUMNS:
        assert column in _names(conn, table)
        used = conn.execute(
            f'SELECT COUNT(*) FROM "{table}" WHERE "{column}" IS NOT NULL').fetchone()[0]
        assert used == 0, f"{table}.{column}: an old row holds a value"
    assert migrate(conn) == SCHEMA_VERSION        # and again
    conn.close()
