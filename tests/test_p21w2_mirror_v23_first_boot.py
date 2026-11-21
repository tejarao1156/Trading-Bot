"""The shared Postgres gets NOTHING of schema v23 until the operator says yes (RULES-10; review S1 option (b)).

THE MISTAKE (review S1, first round). The hand-off said "two new columns reach the shared Postgres by
themselves". The DDL of EVERY table in ``schema.sql`` is applied to Postgres on every boot
(``apply_schema``), and ``_add_missing_columns`` adds every declared column that a table already there lacks.
So the first boot after the restart would create the four new tables and the one index in the shared
database and send nine ALTERs (``chain_summary`` 2, ``gex_levels`` 2, ``news_item`` 3, ``macd_rsi_bar`` 2).
The shared database is the operator's decision, and he has not said yes.

THE HOLD. ``postgres.HELD_BACK_FROM_SHARED_DATABASE`` names those nine ``(table, column)`` pairs and four
tables (from ``db.V23_NEW_COLUMNS`` and ``db.V23_NEW_TABLES``, defined once there). ``_apply_schema`` skips the
CREATE TABLE and the CREATE INDEX of the held tables and ``_add_missing_columns`` skips the held pairs. Nothing
else changes: ``chain_summary`` rows still land (``_copy_table`` drops a column Postgres lacks and marks the
row partial, and ``dropped_columns`` says so), and the sweep re-sends a partial row once its column exists.
**His yes is one edit:** empty the constant (``HeldBack(frozenset(), frozenset())``) and restart; the first
boot after that sends the nine ALTERs and the creates and re-sends the chain rows with their values. Both
halves are pinned here against the repo's fake Postgres in the position of today's shared database (a
v22-shaped remote).

What does NOT depend on the hold, and is pinned too: a refused ALTER does not stall the mirror (the row lands
without the column, ``dropped_columns`` names it, the sweep re-sends it later), and ``gex_levels`` ROWS are not
copied at all where the shared database has no unique index on it.
"""
from __future__ import annotations

import dataclasses
import re
from collections import Counter

import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import (
    _ALTER,
    SqlitePg,
    _dial,
    _full_schema,
    _mirror,
)

from tbot.storage import postgres as pgmod
from tbot.storage.db import V23_NEW_COLUMNS, V23_NEW_TABLES, connect, migrate
from tbot.storage.history import record_snapshot
from tbot.storage.postgres import NO_UNIQUE_INDEX
from tests.test_option_book import _quote, _snap
from tests.test_p21w2_migration_v23 import _make_v22

HELD_COLUMNS = {(t, c) for t, c, _ in V23_NEW_COLUMNS}
HELD_TABLES = set(V23_NEW_TABLES)


def _released_constant():
    return pgmod.HeldBack(frozenset(), frozenset())


def _v22_remote(path) -> SqlitePg:
    """The shared database as it is today: every table there, none of the v23 columns or tables."""
    pg = SqlitePg(path)
    _make_v22(pg.db)
    return pg


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture()
def released(monkeypatch):
    """The operator said yes: the one edit, made for this test."""
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())


def _statements(pg, kind):
    return [s for s in pg.statements if s.strip().upper().startswith(kind)]


def _alters(pg):
    return [_ALTER.search(s).groups()[:2] for s in _statements(pg, "ALTER TABLE")]


def _created_tables(pg):
    return [m.group(1) for s in _statements(pg, "CREATE TABLE")
            if (m := re.match(r"\s*CREATE TABLE(?: IF NOT EXISTS)? (\w+)", s, re.I))]


def _index_targets(pg):
    return [m.group(1) for s in _statements(pg, "CREATE INDEX")
            if (m := re.search(r"CREATE (?:UNIQUE )?INDEX .*?\bON\s+(\w+)", s, re.I | re.S))]


def _boot(pg, tmp_path, monkeypatch, queue="q.db"):
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path, queue)
    assert mirror.apply_schema(_full_schema()) is True
    return mirror


def _norm(statements):
    return Counter(re.sub(r"\s+", " ", s).strip() for s in statements)


# ============================================================ the hold: nothing of v23 reaches the shared database
def test_the_hold_names_exactly_what_v23_added():
    """Nine pairs on the four altered tables and four tables: the constant is built from the migration's own
    lists, never typed twice."""
    held = pgmod.HELD_BACK_FROM_SHARED_DATABASE
    assert held.columns == HELD_COLUMNS and len(held.columns) == 9
    assert held.tables == HELD_TABLES and len(held.tables) == 4
    assert Counter(t for t, _ in held.columns) == {"chain_summary": 2, "gex_levels": 2, "news_item": 3,
                                                   "macd_rsi_bar": 2}


def test_the_shared_postgres_got_v23_without_the_operators_yes(tmp_path, monkeypatch):
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    _boot(pg, tmp_path, monkeypatch)

    assert _alters(pg) == [], "an ALTER was sent to the shared database with the hold in force"
    assert not HELD_TABLES & set(_created_tables(pg)), "a held table was created in the shared database"
    assert not HELD_TABLES & set(_index_targets(pg)), "an index on a held table was created there"
    # the hold skips v23 and nothing else: every OTHER statement of the schema is still applied
    declared = pgmod._statements(_full_schema())
    declared_tables = [s for s in declared if s.lstrip().upper().startswith("CREATE TABLE")]
    declared_indexes = [s for s in declared if s.lstrip().upper().startswith("CREATE INDEX")]
    assert len(_created_tables(pg)) == len(declared_tables) - 4
    assert len(_index_targets(pg)) == len(declared_indexes) - 1


def test_the_hold_left_the_reconnect_alone(tmp_path, monkeypatch):
    """A dropped link re-applies the remembered schema (``_ensure_schema``); that path is held back too."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch)
    mirror.close()
    pg.statements.clear()
    mirror.apply_schema(_full_schema())
    assert pg.statements, "the reconnect applied nothing: the test cannot show the hold"
    assert _alters(pg) == []
    assert not HELD_TABLES & set(_created_tables(pg))
    assert not HELD_TABLES & set(_index_targets(pg))


def test_a_chain_row_stalled_while_v23_was_held(ledger, tmp_path, monkeypatch):
    """The chain row still lands, without the two columns (``_copy_table`` drops a column Postgres lacks and
    says so in ``dropped_columns``), and nothing is stalled."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch)
    snap = dataclasses.replace(_snap([_quote()]), book_scope="partial")
    assert record_snapshot(ledger, snap, snap.ingest_ts.date())
    mirror.mirror_local(ledger)

    assert pg.one("SELECT count(*) FROM chain_summary")[0] == 1, "the hold stopped the chain row"
    assert mirror.status()["dropped_columns"].get("chain_summary") == ["book_scope", "session_phase"]
    assert mirror.status()["stalled"] == {}
    assert not {"session_phase", "book_scope"} & pg.columns()["chain_summary"]
    assert _alters(pg) == []


def _inserts_after_sweeps(tmp_path, monkeypatch, tag):
    """The INSERTs one boot and four mirror passes send for one chain row, on a fresh v22-shaped remote."""
    conn = connect(tmp_path / f"{tag}.sqlite3")
    migrate(conn)
    pg = _v22_remote(tmp_path / f"{tag}-pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch, f"{tag}.db")
    snap = _snap([_quote()])
    assert record_snapshot(conn, snap, snap.ingest_ts.date())
    for _ in range(4):
        mirror.mirror_local(conn)
    conn.close()
    return len(_statements(pg, "INSERT"))


def test_the_hold_added_repeat_traffic_to_the_mirror(tmp_path, monkeypatch):
    """``chain_summary`` is a refresh table: its last rows are re-sent on every pass by design, held or not.
    The hold must add nothing to that: the same boot and four passes send exactly as many INSERTs with the
    columns held back as with them released."""
    held = _inserts_after_sweeps(tmp_path, monkeypatch, "held")
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())
    released = _inserts_after_sweeps(tmp_path, monkeypatch, "released")
    assert held >= 1
    assert held == released, f"the hold changed the mirror's traffic: {held} INSERTs held, {released} released"


# ============================================================ his yes is one edit
def test_emptying_the_constant_released_the_nine_alters_and_the_creates(tmp_path, monkeypatch, released):
    """The first-boot truth the operator would be agreeing to, exactly: the nine ALTERs and nothing else,
    the four tables and the one index, nothing dropped."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    _boot(pg, tmp_path, monkeypatch)

    alters = _alters(pg)
    assert sorted(alters) == sorted(HELD_COLUMNS), "the ALTERs are not exactly the nine v23 columns"
    assert len(alters) == 9
    assert Counter(t for t, _ in alters) == {"chain_summary": 2, "gex_levels": 2, "news_item": 3,
                                             "macd_rsi_bar": 2}
    assert set(_created_tables(pg)) >= HELD_TABLES, "the four new tables are not created once released"
    held_indexes = [s for s in _statements(pg, "CREATE INDEX") if "ix_shadow_prediction_also_day" in s]
    assert len(held_indexes) == 1
    assert not [s for s in _statements(pg, "ALTER TABLE") if "DROP" in s.upper()], "the mirror only adds"


def test_the_release_added_exactly_the_held_statements(tmp_path, monkeypatch):
    """Held and released boots differ by 9 ALTERs, 4 CREATE TABLEs and 1 CREATE INDEX, and by nothing else."""
    held_pg = _v22_remote(tmp_path / "held.sqlite3")
    _boot(held_pg, tmp_path, monkeypatch, "q1.db")
    free_pg = _v22_remote(tmp_path / "free.sqlite3")
    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())
    _boot(free_pg, tmp_path, monkeypatch, "q2.db")

    held, free = _norm(held_pg.statements), _norm(free_pg.statements)
    extra = free - held
    kinds = Counter(" ".join(s.split()[:2]).upper() for s in extra.elements())
    assert kinds == {"ALTER TABLE": 9, "CREATE TABLE": 4, "CREATE INDEX": 1}
    assert not held - free, "the hold sent something the released boot does not"


def test_a_chain_row_copied_under_the_hold_was_never_sent_again_after_the_yes(ledger, tmp_path, monkeypatch):
    """End to end. Boot under the hold: the row lands without the two columns. Then the one edit and a
    restart (a new mirror on the same queue file, the same remote): the columns are added and the sweep
    re-sends the row WITH its values."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    mirror = _boot(pg, tmp_path, monkeypatch)
    snap = dataclasses.replace(_snap([_quote()]), book_scope="partial")
    assert record_snapshot(ledger, snap, snap.ingest_ts.date())
    mirror.mirror_local(ledger)
    assert "session_phase" not in pg.columns()["chain_summary"]
    mirror.close()

    monkeypatch.setattr(pgmod, "HELD_BACK_FROM_SHARED_DATABASE", _released_constant())     # his yes
    restarted = _mirror(tmp_path)                                                          # the restart
    assert restarted.apply_schema(_full_schema())
    assert sorted(_alters(pg)) == sorted(HELD_COLUMNS)
    restarted.mirror_local(ledger)
    assert pg.one("SELECT session_phase, book_scope FROM chain_summary") == ("session", "partial"), \
        "the row copied under the hold kept NULL after the yes"
    assert not restarted.status()["dropped_columns"]


# ============================================================ independent of the hold
def test_a_refused_alter_stalled_the_mirror(ledger, tmp_path, monkeypatch, released):
    """Released, and the ALTER is refused (the mirror's role cannot alter the table): the chain row still
    lands, without the two columns, ``dropped_columns`` names them, and once the column exists the next
    pass re-sends the row WITH its values."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    pg.refuse_alter = True
    _dial(monkeypatch, pg)
    snap = dataclasses.replace(_snap([_quote()]), book_scope="partial")
    assert record_snapshot(ledger, snap, snap.ingest_ts.date())
    mirror = _mirror(tmp_path)
    mirror.mirror_local(ledger)

    assert pg.one("SELECT count(*) FROM chain_summary")[0] == 1, "a refused ALTER stalled the copy"
    assert mirror.status()["dropped_columns"].get("chain_summary") == ["book_scope", "session_phase"]
    assert "session_phase" not in pg.columns()["chain_summary"]

    pg.refuse_alter = False
    mirror.close()                                   # the next connection adds the columns
    mirror.mirror_local(ledger)
    assert pg.one("SELECT session_phase, book_scope FROM chain_summary") == ("session", "partial"), \
        "the row copied without the columns kept NULL after they were added"
    assert not mirror.status()["dropped_columns"]


def test_gex_levels_rows_were_called_mirrored(ledger, tmp_path, monkeypatch):
    """``gex_levels`` ROWS are not copied where Postgres has no unique index on ``snapshot_key`` (the live
    position, RULES-10; the fake is given the same position: its ``unique`` answer drops the table)."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    original = pg.unique
    pg.unique = lambda: {t: k for t, k in original().items() if t != "gex_levels"}
    _dial(monkeypatch, pg)
    snap = _snap([_quote()])
    assert record_snapshot(ledger, snap, snap.ingest_ts.date())
    assert ledger.execute("SELECT count(*) FROM gex_levels").fetchone()[0] == 1
    mirror = _mirror(tmp_path)
    mirror.mirror_local(ledger)

    assert pg.one("SELECT count(*) FROM chain_summary")[0] == 1
    assert pg.one("SELECT count(*) FROM gex_levels")[0] == 0, "gex_levels rows were copied"
    assert str(mirror.status()["unkeyed"].get("gex_levels", "")).startswith(NO_UNIQUE_INDEX)
