"""Schema migrates clean, and the invariants that keep the ledger honest hold."""
import sqlite3

import pytest

from tbot.storage.db import SCHEMA_VERSION, connect, migrate, utcnow_iso


@pytest.fixture()
def db(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def test_migration_is_idempotent(tmp_path):
    """Phase 0 acceptance: schema migrates clean, twice."""
    conn = connect(tmp_path / "t.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION
    assert migrate(conn) == SCHEMA_VERSION
    n = conn.execute("SELECT COUNT(*) c FROM schema_version").fetchone()["c"]
    assert n == 1


def test_expected_tables_exist(db):
    names = {
        r["name"]
        for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    for expected in (
        "market_session", "option_contract", "chain_summary", "gex_levels",
        "flow_interval", "news_item", "news_cluster", "strategy_version",
        "decision", "rejection", "order_events", "fill", "position",
        "account_snapshot", "reflection", "source_health", "capability_event",
        "model_call", "quota_ledger", "heartbeat",
    ):
        assert expected in names, f"missing table {expected}"


def test_order_events_are_idempotent(db):
    """EC-71: a retry after an unknown submission must not duplicate."""
    args = ("ord-1", 1, "submitted", None, utcnow_iso(), utcnow_iso(), "key-1")
    sql = (
        "INSERT INTO order_events (order_id, seq, event_type, payload_json,"
        " occurred_at, recorded_at, idempotency_key) VALUES (?,?,?,?,?,?,?)"
    )
    db.execute(sql, args)
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, args)


def test_order_event_sequence_is_unique_per_order(db):
    sql = (
        "INSERT INTO order_events (order_id, seq, event_type, occurred_at,"
        " recorded_at, idempotency_key) VALUES (?,?,?,?,?,?)"
    )
    db.execute(sql, ("ord-2", 1, "created", utcnow_iso(), utcnow_iso(), "k1"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, ("ord-2", 1, "submitted", utcnow_iso(), utcnow_iso(), "k2"))


def test_only_one_current_strategy_version(db):
    """EC-87: two concurrent promotions cannot both leave a NULL valid_to."""
    db.execute(
        "INSERT INTO strategy (strategy_id, code, name, created_at) VALUES (1,'s1','S',?)",
        (utcnow_iso(),),
    )
    sql = (
        "INSERT INTO strategy_version (strategy_id, version_no, params_json,"
        " params_hash, valid_from, valid_to) VALUES (?,?,?,?,?,?)"
    )
    db.execute(sql, (1, 1, "{}", "h1", utcnow_iso(), None))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, (1, 2, "{}", "h2", utcnow_iso(), None))


def test_capability_level_is_constrained(db):
    db.execute(
        "INSERT INTO capability_event (at, level, reason) VALUES (?,?,?)",
        (utcnow_iso(), "L3", "one feed down"),
    )
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO capability_event (at, level, reason) VALUES (?,?,?)",
            (utcnow_iso(), "L9", "nonsense"),
        )


def test_option_right_is_constrained(db):
    sql = (
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike,"
        " right, root_symbol, first_seen, last_seen) VALUES (?,?,?,?,?,?,?,?)"
    )
    db.execute(sql, ("TSLA260904C00380000", "TSLA", "2026-09-04", 380.0, "C",
                     "TSLA", utcnow_iso(), utcnow_iso()))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, ("BAD", "TSLA", "2026-09-04", 380.0, "X",
                         "TSLA", utcnow_iso(), utcnow_iso()))


def test_order_event_type_is_constrained(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(
            "INSERT INTO order_events (order_id, seq, event_type, occurred_at,"
            " recorded_at, idempotency_key) VALUES (?,?,?,?,?,?)",
            ("o", 1, "teleported", utcnow_iso(), utcnow_iso(), "k"),
        )


def test_submission_unknown_is_a_valid_state(db):
    """EC-71 needs this state to exist so a crash is recoverable."""
    db.execute(
        "INSERT INTO order_events (order_id, seq, event_type, occurred_at,"
        " recorded_at, idempotency_key) VALUES (?,?,?,?,?,?)",
        ("o", 1, "submission_unknown", utcnow_iso(), utcnow_iso(), "k"),
    )


def test_fills_are_idempotent(db):
    db.execute(
        "INSERT INTO option_contract (contract_id, occ_symbol, underlying, expiry,"
        " strike, right, root_symbol, first_seen, last_seen)"
        " VALUES (1,'X','TSLA','2026-09-04',380.0,'C','TSLA',?,?)",
        (utcnow_iso(), utcnow_iso()),
    )
    sql = (
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at,"
        " idempotency_key) VALUES (?,?,?,?,?,?,?)"
    )
    db.execute(sql, ("o", 1, 1, 5.0, 0.05, utcnow_iso(), "f1"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, ("o", 1, 1, 5.0, 0.05, utcnow_iso(), "f1"))


def test_utcnow_is_timezone_aware_utc(db):
    ts = utcnow_iso()
    assert ts.endswith("+00:00")


def test_history_writes_from_a_worker_thread(tmp_path):
    """The trading loop runs beside the web server, not on the main thread.

    sqlite3 refuses cross-thread use by default, so every history write from the
    loop raised "SQLite objects created in a thread can only be used in that
    same thread". Because a failing stage is recorded rather than raised, the
    whole market-structure history stopped being written silently — 44 dropped
    writes before anybody read the log.
    """
    import datetime as _dt
    import threading

    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "t.db")
    migrate(conn)
    errors: list[str] = []

    def write() -> None:
        try:
            conn.execute(
                "INSERT INTO chain_summary (snapshot_ts, source, spot, "
                "contracts_seen, contracts_usable, data_age_s, recorded_at) "
                "VALUES (?,?,?,?,?,?,?)",
                ("2026-09-04T15:00:00+00:00", "cboe_delayed", 353.0, 10, 9, 0,
                 _dt.datetime.now(_dt.UTC).isoformat()))
        except Exception as exc:
            errors.append(repr(exc))

    t = threading.Thread(target=write)
    t.start()
    t.join()
    assert not errors, errors
    assert conn.execute("SELECT COUNT(*) FROM chain_summary").fetchone()[0] == 1
    conn.close()
