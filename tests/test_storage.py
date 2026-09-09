"""Schema migrates clean, and the invariants that keep the ledger honest hold."""
import datetime as dt
import logging
import sqlite3

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.db import (
    SCHEMA_VERSION,
    connect,
    journal_mode,
    migrate,
    utcnow_iso,
)
from tbot.storage.history import record_snapshot
from tbot.storage.trades import record_account_snapshot, record_rejection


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


# --------------------------------------------------------------------------
# Regression tests, each named after the mistake it guards.
# --------------------------------------------------------------------------
_AS_OF = dt.datetime(2026, 9, 8, 14, 41, 1, 792388, tzinfo=dt.UTC)


def _rejections(db) -> list[sqlite3.Row]:
    return db.execute("SELECT * FROM rejection ORDER BY rejection_id").fetchall()


def test_the_same_rejection_written_twice_is_counted_once(db):
    """`record_rejection` was the one durable writer with no natural key.

    Measured on the live ledger 2026-09-09: rule R15 held 102 rows against 14
    distinct facts, and the cycle at 14:41:01.792388 carried the identical row
    "3 positions already open, limit 3" fifteen times. A plain INSERT into an
    autoincrement table cannot tell a retried cycle, or a second process on the
    same ledger, from a new refusal — and nothing downstream would ever say so.
    """
    for _ in range(15):
        # A repeat is a no-op, not a failure: the caller is told the refusal is
        # on record, because it is.
        assert record_rejection(db, as_of=_AS_OF, rule_code="R15",
                                detail="3 positions already open, limit 3")
    assert len(_rejections(db)) == 1


def test_two_contracts_refused_by_one_rule_stay_two_rejections(db):
    """Deduplication must collapse repeats, never distinct facts."""
    for occ in ("TSLA260918C00385000", "TSLA260918C00390000"):
        record_rejection(db, as_of=_AS_OF, rule_code="R4",
                         detail="friction 12% of target", occ_symbol=occ)
    assert len(_rejections(db)) == 2


def test_a_crash_and_a_considered_refusal_are_not_the_same_row(db):
    """Both landed as NO_CANDIDATE in the only durable record of why it did not
    trade.

    Measured on the live ledger 2026-09-09: of 308 NO_CANDIDATE rows, 128 were
    "propose: AttributeError: 'DashboardState' object has no attribute
    'intraday'" — a bug that ran for a whole session — and 162 were a considered
    refusal. Counted together, a broken stage is indistinguishable from a
    decision not to trade, which is the one question this table exists to answer.
    """
    record_rejection(db, as_of=_AS_OF, rule_code="NO_CANDIDATE",
                     detail="propose: AttributeError: 'DashboardState' object "
                            "has no attribute 'intraday'")
    record_rejection(db, as_of=_AS_OF, rule_code="NO_CANDIDATE",
                     detail="no news cluster above the 40% floor, no structural "
                            "thesis, and no chart direction")
    by_code = {r["rule_code"]: r["detail"] for r in _rejections(db)}
    assert set(by_code) == {"STAGE_ERROR", "NO_CANDIDATE"}
    assert "AttributeError" in by_code["STAGE_ERROR"]
    assert "40% floor" in by_code["NO_CANDIDATE"]


def test_a_flatten_window_refusal_is_still_a_refusal(db):
    """The considered refusals the live ledger actually holds must stay
    refusals: the classifier reads an exception type, not any punctuation."""
    for detail in ("inside the session-end flatten window; no new positions",
                   "no news cluster above the 40% floor, no structural thesis, "
                   "and no chart direction"):
        record_rejection(db, as_of=_AS_OF, rule_code="NO_CANDIDATE",
                         detail=detail)
    assert {r["rule_code"] for r in _rejections(db)} == {"NO_CANDIDATE"}


def test_the_ledger_already_written_is_repaired_in_place(db):
    """The 513 rejections on disk were written without a key or the split.

    A migration that only guards new rows leaves the old ones wrong for the life
    of the ledger. Measured 2026-09-09 on a copy of the live store: 99 duplicate
    rows and 128 crashes filed as considered refusals.
    """
    # The store as it was before this migration: no natural key, plain INSERTs.
    db.execute("DROP INDEX ux_rejection_natural")
    for _ in range(15):
        db.execute("INSERT INTO rejection (as_of, rule_code, detail, recorded_at)"
                   " VALUES (?,?,?,?)",
                   (_AS_OF.isoformat(), "R15",
                    "3 positions already open, limit 3", utcnow_iso()))
    db.execute("INSERT INTO rejection (as_of, rule_code, detail, recorded_at)"
               " VALUES (?,?,?,?)",
               (_AS_OF.isoformat(), "NO_CANDIDATE",
                "propose: AttributeError: 'DashboardState' object has no "
                "attribute 'intraday'", utcnow_iso()))

    migrate(db)

    rows = {(r["rule_code"], r["detail"]) for r in _rejections(db)}
    assert len(rows) == 2, "the duplicates were not collapsed"
    assert any(code == "STAGE_ERROR" for code, _ in rows), \
        "the crash is still filed as a considered refusal"


# ------------------------------------------------------------------ history
def _quote(strike: float, right: str, expiry: dt.date) -> OptionQuote:
    tag = f"TSLA{expiry:%y%m%d}{right}{int(strike * 1000):08d}"
    return OptionQuote(
        occ_symbol=tag, root="TSLA", expiry=expiry, right=right, strike=strike,
        bid=1.00, ask=1.10, bid_size=10, ask_size=10, last=1.05, volume=100,
        open_interest=1000, iv=0.45, delta=0.4 if right == "C" else -0.4,
        gamma=0.01, theta=-0.5, vega=0.2,
    )


def _snapshot(*, source: str, stamped: bool, delay: float,
              ts: dt.datetime | None = None) -> ChainSnapshot:
    t = ts or dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    expiry = dt.date(2026, 9, 18)
    quotes = [_quote(s, r, expiry) for s in (350.0, 355.0) for r in ("C", "P")]
    return ChainSnapshot(source=source, snapshot_ts=t, ingest_ts=t, spot=353.0,
                         quotes=quotes, publisher_stamped=stamped,
                         assumed_delay_s=delay)


def test_an_assumed_age_is_not_recorded_as_a_measured_one(db):
    """Provenance travels with every result, and it was dropped here.

    Every chain source in this repository can stamp `publisher_stamped=False`:
    Cboe and Yahoo always, Nasdaq whenever the payload carries no `lastTrade`.
    All 3,057 rows of the live `chain_summary` on 2026-09-09 record a
    `data_age_s` of 900 or 1800 that was *assumed*, with nothing in the row to
    say so, and a later study reads an assumed delay as measured freshness.
    """
    snap = _snapshot(source="cboe_delayed", stamped=False, delay=900.0)
    assert record_snapshot(db, snap, dt.date(2026, 9, 8))
    row = db.execute("SELECT * FROM chain_summary").fetchone()
    assert row["age_is_measured"] == 0
    assert row["assumed_delay_s"] == 900.0


def test_a_measured_age_carries_no_assumed_delay(db):
    """Unknown is not zero, and inapplicable is not zero either."""
    snap = _snapshot(source="nasdaq_chain", stamped=True, delay=1800.0)
    assert record_snapshot(db, snap, dt.date(2026, 9, 8))
    row = db.execute("SELECT * FROM chain_summary").fetchone()
    assert row["age_is_measured"] == 1
    assert row["assumed_delay_s"] is None


def test_a_gamma_reading_carries_the_source_it_was_computed_from(db):
    """`gex_levels` had no source column at all.

    Nasdaq publishes no greeks, so its gamma is solved locally from the quoted
    mid; Cboe publishes the vendor's. On 2026-09-09 the live `gex_levels` held
    3,059 rows of both kinds with no way to tell them apart, which is a modelled
    number quoted as a recorded one.
    """
    snap = _snapshot(source="nasdaq_chain", stamped=True, delay=1800.0)
    record_snapshot(db, snap, dt.date(2026, 9, 8))
    assert db.execute("SELECT source FROM gex_levels").fetchone()[0] == "nasdaq_chain"


def test_an_upsert_never_leaves_half_a_row_from_each_source(db):
    """Never mix sources inside one snapshot.

    The upsert refreshed spot, atm_iv and the age but not `source`, so a second
    feed writing the same snapshot timestamp produced a row whose numbers were
    Nasdaq's under a label saying Cboe.
    """
    ts = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    record_snapshot(db, _snapshot(source="cboe_delayed", stamped=False,
                                  delay=900.0, ts=ts), dt.date(2026, 9, 8))
    record_snapshot(db, _snapshot(source="nasdaq_chain", stamped=True,
                                  delay=1800.0, ts=ts), dt.date(2026, 9, 8))
    row = db.execute("SELECT * FROM chain_summary").fetchone()
    assert row["source"] == "nasdaq_chain"
    assert row["age_is_measured"] == 1
    assert row["assumed_delay_s"] is None
    assert db.execute("SELECT source FROM gex_levels").fetchone()[0] == "nasdaq_chain"


# ------------------------------------------------------------- account state
def test_account_snapshot_had_a_schema_and_no_writer(db):
    """0 rows on the live ledger beside 3,057 chain snapshots, so equity and
    the day's friction existed only inside a process that has already died six
    times."""
    assert record_account_snapshot(
        db, as_of=_AS_OF, cash=4681.25, equity=5012.50, buying_power=4681.25,
        realized_pnl=-18.75, unrealized_pnl=331.25, friction_spent_today=46.0)
    row = db.execute("SELECT * FROM account_snapshot").fetchone()
    assert row["equity"] == 5012.50
    assert row["friction_spent_today"] == 46.0


def test_an_account_snapshot_rewritten_is_not_a_second_row(db):
    """Every write is idempotent on a deterministic natural key."""
    for equity in (5012.50, 5020.00):
        record_account_snapshot(
            db, as_of=_AS_OF, cash=4681.25, equity=equity,
            buying_power=4681.25, realized_pnl=-18.75, unrealized_pnl=331.25)
    rows = db.execute("SELECT * FROM account_snapshot").fetchall()
    assert len(rows) == 1
    assert rows[0]["equity"] == 5020.00


# ---------------------------------------------------------------- pragmas
def test_a_journal_mode_that_is_not_wal_is_not_silent(caplog):
    """SQLite answers the PRAGMA with the mode it actually granted.

    It falls back to `delete` without error on a filesystem that cannot mmap the
    `-shm` file — a network mount, some container layers — and the bot then runs
    with readers blocking writers while every comment in this module says WAL.
    """
    with caplog.at_level(logging.ERROR, logger="tbot.storage.db"):
        conn = connect(":memory:")
    assert journal_mode(conn) != "wal"
    assert any("journal_mode" in r.getMessage() for r in caplog.records), \
        "the granted mode was never checked"
    conn.close()
