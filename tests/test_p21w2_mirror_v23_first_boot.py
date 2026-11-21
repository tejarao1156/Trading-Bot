"""What the first boot on schema v23 does to the shared Postgres (review S1 of the W2-SCHEMA branch).

THE MISTAKE. The hand-off and the proposed CLAUDE.md text said "the two new columns of `chain_summary` and
`gex_levels` reach the shared Postgres by themselves; the other tables are local only". That is the row
copy. The DDL of EVERY table in ``schema.sql`` is applied to Postgres on every boot (``apply_schema``), and
``_add_missing_columns`` adds every declared column a table that already exists there lacks. So the first
boot creates the three new tables and the one index in the shared database, and sends nine ALTERs:
``chain_summary`` 2, ``gex_levels`` 2, ``news_item`` 3, ``macd_rsi_bar`` 2. The operator decides on that
sentence, so it is pinned here against the repo's fake Postgres (a v22-shaped remote, this code).

Every earlier schema change (v20 to v22, and the N22 option-book columns that never reached it) reached
Postgres the same way. What does NOT happen, and is pinned too: a refused ALTER does not stall the mirror
(the row lands without the column, ``dropped_columns`` names it, and the sweep re-sends the row once the
column exists), and ``gex_levels`` ROWS are not copied at all where the shared database has no unique index.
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

from tbot.storage.db import V23_NEW_COLUMNS, V23_NEW_TABLES, connect, migrate
from tbot.storage.history import record_snapshot
from tbot.storage.postgres import NO_UNIQUE_INDEX
from tests.test_option_book import _quote, _snap
from tests.test_p21w2_migration_v23 import _make_v22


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


def _statements(pg, kind):
    return [s for s in pg.statements if s.strip().upper().startswith(kind)]


def test_the_mirror_change_was_described_as_two_columns(tmp_path, monkeypatch):
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path)
    assert mirror.apply_schema(_full_schema()) is True

    alters = [_ALTER.search(s).groups()[:2] for s in _statements(pg, "ALTER TABLE")]
    assert sorted(alters) == sorted((t, c) for t, c, _ in V23_NEW_COLUMNS), \
        "the ALTERs of the first boot are not exactly the nine v23 columns"
    assert len(alters) == 9
    assert Counter(t for t, _ in alters) == {"chain_summary": 2, "gex_levels": 2, "news_item": 3,
                                             "macd_rsi_bar": 2}

    created = {m.group(1) for s in _statements(pg, "CREATE TABLE")
               if (m := re.match(r"\s*CREATE TABLE(?: IF NOT EXISTS)? (\w+)", s, re.I))}
    assert set(V23_NEW_TABLES) <= created, "the three new tables are not created in the shared database"
    indexes = [s for s in _statements(pg, "CREATE INDEX") if "ix_shadow_prediction_also_day" in s]
    assert len(indexes) == 1
    assert not [s for s in _statements(pg, "ALTER TABLE") if "DROP" in s.upper()], "the mirror only adds"


def test_a_second_boot_sent_the_alters_again(tmp_path, monkeypatch):
    """Idempotent: once the columns are there the next connect sends no ALTER."""
    pg = _v22_remote(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    mirror = _mirror(tmp_path)
    assert mirror.apply_schema(_full_schema())
    before = len(_statements(pg, "ALTER TABLE"))
    again = _mirror(tmp_path, "q2.db")
    assert again.apply_schema(_full_schema())
    assert len(_statements(pg, "ALTER TABLE")) == before


def test_a_refused_alter_stalled_the_mirror(ledger, tmp_path, monkeypatch):
    """The ALTER is refused (the mirror's role cannot alter the table): the chain row still lands, without
    the two columns, ``dropped_columns`` names them, and once the column exists the next pass re-sends the
    row WITH its values."""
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
    """Only its SCHEMA changes in the shared database. Where Postgres has no unique index on
    ``gex_levels.snapshot_key`` (the live position, RULES-10) the mirror refuses to key it and copies none
    of its rows; the fake is given the same position (its ``unique`` answer drops the table)."""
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
