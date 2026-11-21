"""P-13 (W2-PAGE, D5, 21 Nov 2026): the "Postgres storage" features row printed `behind_rows` only.

G5's mirror now keeps `behind_rows` for the rows that CAN be copied and names the rest in `behind_unkeyed` /
`behind_unkeyed_rows` (a table with no unique index, `gex_levels`: 15,076 rows that are never copied). So the row said
"LIVE ... 0 rows behind" while a table was never copied. It now says "(plus N rows of tables with no unique index that
are never copied: names)", in the LIVE text and in the NOT CONNECTED text.

The status is produced by the real `PostgresMirror.status()` (G5's own fixtures), never typed here (docs/LESSONS.md).
"""
from __future__ import annotations

import datetime as dt

import pytest
from fastapi.testclient import TestClient

from tbot.storage.db import connect, migrate
from tbot.storage.trades import record_rejection
from tbot.web.api import DashboardState, create_app
from tests.test_the_mirror_disagreed_with_the_ledger_it_copies import SqlitePg, _dial, _mirror


@pytest.fixture()
def real_status(tmp_path, monkeypatch):
    """The status of a real mirror whose `rejection` table has no unique index in Postgres: 5 rows never copied."""
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    for i in range(5):
        record_rejection(conn, as_of=dt.datetime(2026, 9, 22, 14, i, tzinfo=dt.UTC), rule_code="R3",
                         detail=f"spread {i}")
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    real = pg.unique
    pg.unique = lambda: {t: c for t, c in real().items() if t != "rejection"}
    _dial(monkeypatch, pg)
    m = _mirror(tmp_path)
    m.mirror_local(conn)
    status = m.status()
    conn.close()
    assert status["behind_unkeyed"] == {"rejection": 5} and status["behind_unkeyed_rows"] == 5, status
    return status


def _row(status) -> dict:
    st = DashboardState(config={})
    st.mirror_status = status
    rows = {f["name"]: f for f in TestClient(create_app(st)).get("/api/features").json()["features"]}
    return rows["Postgres storage"]


def test_the_postgres_row_said_zero_behind_beside_a_table_never_copied(real_status):
    row = _row({**real_status, "enabled": True, "connected": True})
    assert row["state"] == "LIVE"
    assert "5 rows of tables with no unique index that are never copied: rejection" in row["evidence"], row["evidence"]
    assert f"{real_status['behind_rows']} rows behind" in row["evidence"]


def test_the_not_connected_row_hid_a_table_never_copied(real_status):
    row = _row({**real_status, "enabled": True, "connected": False, "last_error": "timeout"})
    assert "NOT CONNECTED" in row["evidence"] and "timeout" in row["evidence"]
    assert "5 rows of tables with no unique index that are never copied: rejection" in row["evidence"], row["evidence"]


def test_a_mirror_with_every_table_keyed_said_a_table_was_never_copied(real_status):
    clean = {**real_status, "enabled": True, "connected": True, "behind_unkeyed": {}, "behind_unkeyed_rows": 0}
    assert "never copied" not in _row(clean)["evidence"], "no unkeyed table: nothing is claimed"


def test_an_older_mirror_status_without_the_keys_said_a_table_was_never_copied(real_status):
    old = {k: v for k, v in real_status.items() if k not in ("behind_unkeyed", "behind_unkeyed_rows")}
    row = _row({**old, "enabled": True, "connected": True})
    assert "never copied" not in row["evidence"], row["evidence"]


def test_the_unkeyed_names_were_drawn_unsorted(real_status):
    status = {**real_status, "enabled": True, "connected": True,
              "behind_unkeyed": {"zeta": 1, "alpha": 2}, "behind_unkeyed_rows": 3}
    assert "3 rows of tables with no unique index that are never copied: alpha, zeta" in _row(status)["evidence"]
