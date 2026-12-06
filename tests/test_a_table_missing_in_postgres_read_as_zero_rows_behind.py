"""`behind_rows` hid a table that is MISSING in Postgres (review D4, 20 Nov 2026, OPS-1).

OPS-1 left every `unkeyed` table out of `behind_rows` so that `gex_levels` (no unique index in
Postgres, 15,076 rows that can never be copied, RULES-10) stopped holding the number above zero for
ever. But `unkeyed` also holds "no such table in Postgres": a schema apply that failed, a privilege.
That is a lag that ends when someone fixes it, and it read 0 behind (review: base 5, branch 0, with
`stalled` empty, so nothing was red). Only a table with NO UNIQUE INDEX leaves `behind_rows`.
"""
from __future__ import annotations

import datetime as dt

import pytest
from test_the_mirror_disagreed_with_the_ledger_it_copies import SqlitePg, _dial, _mirror

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import NO_UNIQUE_INDEX
from tbot.storage.trades import record_rejection


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for i in range(5):
        record_rejection(conn, as_of=dt.datetime(2026, 9, 22, 14, i, tzinfo=dt.UTC),
                         rule_code="R3", detail=f"spread {i}")
    yield conn
    conn.close()


def test_a_table_missing_in_postgres_read_as_zero_rows_behind(ledger, tmp_path, monkeypatch):
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    pg.db.execute("DROP TABLE rejection")
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    s = m.status()
    assert s["unkeyed"]["rejection"] == "no such table in Postgres"
    assert s["behind"]["rejection"] == 5
    assert s["behind_rows"] == 5, "a table that is missing was left out of the lag"
    assert "rejection" not in s["behind_unkeyed"]
    assert s["behind_unkeyed_rows"] == 0


def test_a_table_with_no_unique_index_still_leaves_behind_rows(ledger, tmp_path, monkeypatch):
    """The other side, so OPS-1's point stands: a table that can never be copied by design is named
    and counted apart, and does not hold `behind_rows` above zero."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    real = pg.unique
    pg.unique = lambda: {t: c for t, c in real().items() if t != "rejection"}
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)

    m.mirror_local(ledger)

    s = m.status()
    assert s["unkeyed"]["rejection"].startswith(NO_UNIQUE_INDEX)
    assert s["behind_unkeyed"] == {"rejection": 5} and s["behind_unkeyed_rows"] == 5
    assert s["behind_rows"] == 0


def test_the_reason_text_and_the_status_test_read_one_constant():
    """The status decides by the reason's first words; the reason is written in `_key_for`. They
    must be one string, or a reworded reason silently moves a table in or out of `behind_rows`."""
    import inspect

    from tbot.storage import postgres

    assert "NO_UNIQUE_INDEX" in inspect.getsource(postgres.PostgresMirror._key_for)
    assert "NO_UNIQUE_INDEX" in inspect.getsource(postgres.PostgresMirror.status)
    assert "no unique index on" not in inspect.getsource(postgres.PostgresMirror._key_for), (
        "the reason is spelt twice: reword one and the status test moves a table")
