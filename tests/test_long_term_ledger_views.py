"""Read-only views of `long_term`'s own rows in the real-order ledger (SEGREGATION Group E
step 7, 11 Nov 2026, `docs/SEGREGATION-PLAN-2026-11-11.md`).

`fill`, `order_events`, `trade_postmortem`, `position` and `account_snapshot` stay ONE table each:
the shared risk engine (R2/R14/R15/R16, buying power, the daily budget) must see every real fill
of every strategy that can place one. `long_term_fills` and `long_term_trades` are VIEWS over
them -- `long_term`'s own window onto its own rows, with nothing copied and nothing split.

How a fill is attributed, read from the live ledger on 11 Nov 2026, not assumed: an ENTRY
order's `order_events.payload_json` carries `meta.strategy = "long_term"`; an EXIT order's
carries no strategy at all, only `meta.exit` and `meta.reason`, and `long_term`'s own exit
function (`tbot.paper_trading.risk.long_term_exits`) names every reason it sells for `long_term_*`. An exit
the post-mortem has already paired with a `long_term` entry is attributed through
`trade_postmortem.exit_order_id` as well, so an exit sold for any other reason (a manual
close) is still found once the post-mortem has run.
"""
from __future__ import annotations

import json
import re

import pytest

from tbot.paper_trading.risk.long_term_exits import LongTermExitReason
from tbot.storage.db import connect, migrate

LEDGER_TABLES = ("fill", "order_events", "trade_postmortem", "position", "account_snapshot")


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _contract(conn, occ: str) -> int:
    conn.execute(
        "INSERT OR IGNORE INTO option_contract (occ_symbol, underlying, expiry, strike, right, "
        "root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)",
        (occ, "TSLA", "2026-12-04", 420.0, "C", "TSLA", "2026-11-04", "2026-11-04"))
    return conn.execute("SELECT contract_id FROM option_contract WHERE occ_symbol = ?",
                        (occ,)).fetchone()[0]


def _order(conn, order_id: str, meta: dict, *, occ: str, qty: int, price: float) -> None:
    """One filled order exactly as the ledger keeps it: an `accepted` event with no meta, then
    a `filled` event carrying the intent's meta, then the fill row."""
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
        "recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (order_id, 0, "accepted", json.dumps({"quantity": abs(qty)}), "2026-11-04T15:00:00+00:00",
         "2026-11-04T15:00:00+00:00", f"{order_id}:0", "webull"))
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, occurred_at, "
        "recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (order_id, 1, "filled", json.dumps({"quantity": abs(qty), "meta": meta}),
         "2026-11-04T15:00:05+00:00", "2026-11-04T15:00:05+00:00", f"{order_id}:1", "webull"))
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, idempotency_key, "
        "venue) VALUES (?,?,?,?,?,?,?,?)",
        (order_id, _contract(conn, occ), qty, price, 0.65, "2026-11-04T15:00:05+00:00",
         f"fill:{order_id}", "webull"))


def _postmortem(conn, *, entry: str, exit_: str, strategy: str | None, occ: str) -> None:
    conn.execute(
        "INSERT INTO trade_postmortem (trip_key, method_version, entry_order_id, exit_order_id, "
        "occ_symbol, quantity, strategy, market_date, opened_at, closed_at, status, net, "
        "computed_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (f"{entry}>{exit_}#1", "pm1", entry, exit_, occ, 1, strategy, "2026-11-05",
         "2026-11-04T15:00:05+00:00", "2026-11-05T15:00:05+00:00", "complete", 199.86,
         "2026-11-05T21:00:00+00:00"))


def _seed(conn) -> None:
    lt = "TSLA261204C00420000"
    od = "TSLA261106C00435000"
    _order(conn, "lt-buy", {"strategy": "long_term", "carried_by": "long_term"},
           occ=lt, qty=1, price=9.05)
    _order(conn, "lt-sell", {"exit": True, "reason": LongTermExitReason.TARGET.value}, occ=lt,
           qty=-1, price=11.05)
    _order(conn, "lt-buy-2", {"strategy": "long_term"}, occ="TSLA261211P00350000", qty=1,
           price=7.0)
    _order(conn, "lt-sell-manual", {"exit": True, "reason": "manual_close"},
           occ="TSLA261211P00350000", qty=-1, price=7.5)
    _postmortem(conn, entry="lt-buy-2", exit_="lt-sell-manual", strategy="long_term",
                occ="TSLA261211P00350000")
    _order(conn, "od-buy", {"strategy": "opening_drive"}, occ=od, qty=1, price=1.20)
    _order(conn, "od-sell", {"exit": True, "reason": "target"}, occ=od, qty=-1, price=1.35)
    _postmortem(conn, entry="lt-buy", exit_="lt-sell", strategy="long_term", occ=lt)
    _postmortem(conn, entry="od-buy", exit_="od-sell", strategy="opening_drive", occ=od)


def test_both_views_exist_after_migrate(conn):
    names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
    assert {"long_term_fills", "long_term_trades"} <= names


def test_long_term_fills_holds_long_term_entries_and_exits_and_nothing_else(conn):
    _seed(conn)
    rows = conn.execute("SELECT order_id, leg, qty, price FROM long_term_fills "
                        "ORDER BY order_id").fetchall()
    assert [tuple(r) for r in rows] == [
        ("lt-buy", "entry", 1, 9.05),
        ("lt-buy-2", "entry", 1, 7.0),
        ("lt-sell", "exit", -1, 11.05),
        ("lt-sell-manual", "exit", -1, 7.5),
    ]


def test_long_term_fills_counts_each_fill_once_however_many_events_its_order_has(conn):
    _seed(conn)
    assert conn.execute("SELECT count(*) FROM long_term_fills").fetchone()[0] == 4
    ids = [r[0] for r in conn.execute("SELECT fill_id FROM long_term_fills")]
    assert len(ids) == len(set(ids))


def test_long_term_fills_carries_every_column_of_fill(conn):
    fill_cols = [r[1] for r in conn.execute("PRAGMA table_info(fill)")]
    view_cols = [r[1] for r in conn.execute("PRAGMA table_info(long_term_fills)")]
    assert view_cols == [*fill_cols, "leg"]


def test_every_long_term_exit_reason_is_one_the_view_attributes():
    """The view finds an exit by the `long_term_` prefix of its reason. A reason added to
    `long_term_exits.LongTermExitReason` without that prefix would be found only once
    its post-mortem pairs it."""
    for reason in LongTermExitReason:
        assert reason.value.startswith("long_term_"), reason


def test_long_term_trades_holds_only_long_term_post_mortems(conn):
    _seed(conn)
    rows = conn.execute("SELECT entry_order_id, strategy FROM long_term_trades "
                        "ORDER BY entry_order_id").fetchall()
    assert [tuple(r) for r in rows] == [("lt-buy", "long_term"), ("lt-buy-2", "long_term")]
    pm_cols = [r[1] for r in conn.execute("PRAGMA table_info(trade_postmortem)")]
    assert [r[1] for r in conn.execute("PRAGMA table_info(long_term_trades)")] == pm_cols


def test_the_views_are_read_only(conn):
    import sqlite3
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM long_term_fills")
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("INSERT INTO long_term_trades (trip_key) VALUES ('x')")


def test_the_real_order_ledger_tables_are_not_altered(conn, tmp_path):
    """Views only: every ledger table's own DDL is byte-for-byte what `schema.sql` declares,
    and neither view is declared in `schema.sql` (that file is also sent to the Postgres
    mirror, which takes no `CREATE VIEW IF NOT EXISTS`)."""
    from tbot.storage import db

    schema = db._SCHEMA_PATH.read_text()
    statements = "\n".join(line.split("--")[0] for line in schema.splitlines())
    assert not re.search(r"CREATE\s+VIEW", statements, re.IGNORECASE)
    fresh = connect(tmp_path / "plain.sqlite3")
    try:
        fresh.executescript(schema)
        for table in LEDGER_TABLES:
            plain = [tuple(r) for r in fresh.execute(f"PRAGMA table_info({table})")]
            migrated = [tuple(r) for r in conn.execute(f"PRAGMA table_info({table})")]
            assert migrated == plain, table
    finally:
        fresh.close()


def test_migrate_keeps_the_views_current_and_is_idempotent(conn):
    conn.execute("DROP VIEW long_term_trades")
    conn.execute("CREATE VIEW long_term_trades AS SELECT * FROM trade_postmortem")
    migrate(conn)
    migrate(conn)
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'long_term_trades'"
                       ).fetchone()[0]
    assert "strategy = 'long_term'" in sql
    assert conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'view' AND name LIKE "
                        "'long_term_%'").fetchone()[0] == 2
