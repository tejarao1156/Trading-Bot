"""Schema migrates clean, and the invariants that keep the ledger honest hold."""
import datetime as dt
import logging
import sqlite3

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.db import (
    DEFAULT_CYCLE_S,
    SCHEMA_VERSION,
    chain_snapshot_key,
    connect,
    cycle_seconds,
    declare_cycle_seconds,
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
                "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, "
                "spot, contracts_seen, contracts_usable, data_age_s, "
                "recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                ("cboe_delayed@2026-09-04T15:00:00+00:00",
                 "2026-09-04T15:00:00+00:00", "cboe_delayed", 353.0, 10, 9, 0,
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

    Since the snapshot key carries the source, the two feeds no longer land on
    one row at all -- which is the stronger form of the same rule, and closes
    the other half of the same bug: the surviving row was never a blend, but
    the feed it displaced left no trace whatever. Each row is still asserted to
    be wholly one feed's, because that is what this test was written for.
    """
    ts = dt.datetime(2026, 9, 8, 15, 0, tzinfo=dt.UTC)
    record_snapshot(db, _snapshot(source="cboe_delayed", stamped=False,
                                  delay=900.0, ts=ts), dt.date(2026, 9, 8))
    record_snapshot(db, _snapshot(source="nasdaq_chain", stamped=True,
                                  delay=1800.0, ts=ts), dt.date(2026, 9, 8))
    rows = {r["source"]: r for r in db.execute("SELECT * FROM chain_summary")}
    assert set(rows) == {"cboe_delayed", "nasdaq_chain"}, "one feed was erased"
    assert rows["nasdaq_chain"]["age_is_measured"] == 1
    assert rows["nasdaq_chain"]["assumed_delay_s"] is None
    assert rows["cboe_delayed"]["age_is_measured"] == 0
    assert rows["cboe_delayed"]["assumed_delay_s"] == 900.0
    gex = {r["source"]: r["snapshot_key"]
           for r in db.execute("SELECT * FROM gex_levels")}
    assert set(gex) == {"cboe_delayed", "nasdaq_chain"}
    # The gamma reading belongs to the summary row of its own feed, never the
    # other's: a modelled Nasdaq gamma under a Cboe label is the same mistake.
    for source, key in gex.items():
        assert rows[source]["snapshot_key"] == key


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


# ------------------------------------------------- the chain snapshot's key
# Every write is idempotent on a deterministic natural key. These guard the
# moment that stopped being true.
_CY = dt.datetime(2026, 9, 10, 5, 7, 7, 498937, tzinfo=dt.UTC)


def _unstamped(source: str, ingest: dt.datetime, *, spot: float = 353.0
               ) -> ChainSnapshot:
    """A snapshot from a source that dates nothing: ``snapshot_ts is ingest_ts``."""
    expiry = dt.date(2026, 9, 18)
    quotes = [_quote(s, r, expiry) for s in (350.0, 355.0) for r in ("C", "P")]
    return ChainSnapshot(source=source, snapshot_ts=ingest, ingest_ts=ingest,
                         spot=spot, quotes=quotes, publisher_stamped=False,
                         assumed_delay_s=900.0)


def _stamped(source: str, stamp: dt.datetime, ingest: dt.datetime) -> ChainSnapshot:
    """A snapshot the *source* dated: ``snapshot_ts`` is the publisher's own."""
    expiry = dt.date(2026, 9, 18)
    quotes = [_quote(s, r, expiry) for s in (350.0, 355.0) for r in ("C", "P")]
    return ChainSnapshot(source=source, snapshot_ts=stamp, ingest_ts=ingest,
                         spot=353.0, quotes=quotes, publisher_stamped=False,
                         assumed_delay_s=900.0)


def _rows(db, sql="SELECT * FROM chain_summary ORDER BY snapshot_key"):
    return db.execute(sql).fetchall()


def test_replaying_one_snapshot_twice_writes_one_row(db):
    """Replay is pure: recording the identical object twice is one fact.

    Kept, but *not* the acceptance for this fix, and the first version of this
    file billed it as such. The adversarial review mutated the key to remove
    the bucket entirely and this test still passed, then ran it against the
    pre-fix code and it passed there too: replaying the same snapshot object
    yields the same `snapshot_ts`, which the old `snapshot_ts` PRIMARY KEY
    already deduplicated. It asserts a property that was never broken.
    `test_an_ingest_microsecond_was_not_a_deterministic_key` is the acceptance.
    """
    snap = _unstamped("nasdaq_chain", _CY)
    assert record_snapshot(db, snap, dt.date(2026, 9, 10))
    assert record_snapshot(db, snap, dt.date(2026, 9, 10))
    assert len(_rows(db)) == 1
    assert len(_rows(db, "SELECT * FROM gex_levels")) == 1


def test_an_ingest_microsecond_was_not_a_deterministic_key(db):
    """``snapshot_ts`` became ``now()`` at microsecond precision, and was the KEY.

    ``nasdaq_chain.parse_nasdaq`` stopped reading the underlying's clock as the
    option book's -- correctly -- and set ``snapshot_ts = ingest_ts``. That made
    the primary key a value no retry can ever reproduce, so the idempotency the
    schema comment promises was gone rather than merely unexercised.

    Measured on the live ledger 2026-09-10: 22 minute-buckets held two
    ``nasdaq_chain`` rows each, separated by 0, 0, 1, 2, 10, 11, 11, 11, 11, 12,
    12, 16, 17, 19, 20, 20, 20, 29, 34, 38, 46 and 53 seconds -- every one of
    them inside the 60-second cycle, so every one a second look at the same
    cycle rather than a new one.
    """
    first = _unstamped("nasdaq_chain", _CY)
    # The live pair: a restart 16.4 seconds later re-fetched the same 15-minute
    # delayed book, and the parity-implied spot moved in the seventh decimal.
    again = _unstamped("nasdaq_chain",
                       dt.datetime(2026, 9, 10, 5, 7, 23, 931469, tzinfo=dt.UTC),
                       spot=353.0000072)
    assert record_snapshot(db, first, dt.date(2026, 9, 10))
    assert record_snapshot(db, again, dt.date(2026, 9, 10))
    assert len(_rows(db)) == 1, "a restart inside one cycle duplicated the row"
    assert len(_rows(db, "SELECT * FROM gex_levels")) == 1


def test_two_different_cycles_are_still_two_snapshots(db):
    """The other half: collapsing a retry must not collapse the history.

    The loop's period is 60 seconds -- measured on the live ledger, 1,165 of
    1,500 consecutive gaps were exactly 60s and 183 were 59s -- so consecutive
    cycles land in different buckets and stay two rows.
    """
    record_snapshot(db, _unstamped("nasdaq_chain", _CY), dt.date(2026, 9, 10))
    record_snapshot(db, _unstamped("nasdaq_chain", _CY + dt.timedelta(seconds=60)),
                    dt.date(2026, 9, 10))
    assert len(_rows(db)) == 2
    assert len(_rows(db, "SELECT * FROM gex_levels")) == 2


def test_a_publishers_own_stamp_is_never_quantised_away(db):
    """Cboe dates its file, and that stamp is the key -- unrounded.

    Measured on the live ledger 2026-09-10: consecutive ``cboe_delayed`` header
    stamps come as little as **44 seconds** apart -- 2026-09-04 21:30:52 then
    21:31:36 -- which is closer together than the 60-second bucket. None of the
    280 stored rows would in fact have collided under flooring, because those
    stamps sit at a stable offset near :3x and 94 of the 96 sub-60s gaps are
    59s straddling a minute boundary; the two files below are that measured
    44-second gap placed inside one minute, which is all it would take.
    """
    a = _stamped("cboe_delayed", dt.datetime(2026, 9, 4, 21, 31, 5, tzinfo=dt.UTC),
                 dt.datetime(2026, 9, 4, 21, 31, 16, tzinfo=dt.UTC))
    b = _stamped("cboe_delayed", dt.datetime(2026, 9, 4, 21, 31, 49, tzinfo=dt.UTC),
                 dt.datetime(2026, 9, 4, 21, 32, 16, tzinfo=dt.UTC))
    record_snapshot(db, a, dt.date(2026, 9, 4))
    record_snapshot(db, b, dt.date(2026, 9, 4))
    assert len(_rows(db)) == 2, "one minute swallowed two different Cboe files"


def test_a_stamped_source_refetched_in_one_cycle_writes_one_row(db):
    """Cboe re-serves the same file until it publishes a new one.

    Two cycles that fetch the identical file are one observation, and the
    file's own stamp says so.
    """
    stamp = dt.datetime(2026, 9, 10, 3, 44, 52, tzinfo=dt.UTC)
    record_snapshot(db, _stamped("cboe_delayed", stamp,
                                 dt.datetime(2026, 9, 10, 3, 45, 10, tzinfo=dt.UTC)),
                    dt.date(2026, 9, 10))
    record_snapshot(db, _stamped("cboe_delayed", stamp,
                                 dt.datetime(2026, 9, 10, 3, 46, 10, tzinfo=dt.UTC)),
                    dt.date(2026, 9, 10))
    assert len(_rows(db)) == 1


def test_two_feeds_at_one_instant_are_two_snapshots_not_one(db):
    """``snapshot_ts`` alone was the key, so the source was not in it.

    Never mix sources inside one snapshot. With a source-blind key the second
    feed to arrive at the same timestamp overwrote the first, and one of the
    two observations left no trace at all -- the row that survived was not a
    blend, but the other reading was simply gone.
    """
    ts = dt.datetime(2026, 9, 10, 5, 7, 0, tzinfo=dt.UTC)
    ingest = dt.datetime(2026, 9, 10, 5, 7, 30, tzinfo=dt.UTC)
    record_snapshot(db, _stamped("cboe_delayed", ts, ingest), dt.date(2026, 9, 10))
    record_snapshot(db, _unstamped("nasdaq_chain", ts), dt.date(2026, 9, 10))
    got = {r["source"] for r in _rows(db)}
    assert got == {"cboe_delayed", "nasdaq_chain"}
    assert {r["source"] for r in _rows(db, "SELECT * FROM gex_levels")} == got


def test_the_true_snapshot_ts_survives_the_key(db):
    """The key is deterministic; the timestamp stays honest.

    Quantising ``snapshot_ts`` itself would have made ``data_age_s`` a rounded
    number and claimed the book was as of a moment nobody observed. The bucket
    lives in the key; the column keeps the microsecond that was really seen.
    """
    record_snapshot(db, _unstamped("nasdaq_chain", _CY), dt.date(2026, 9, 10))
    row = _rows(db)[0]
    assert row["snapshot_ts"] == _CY.isoformat()
    assert row["snapshot_key"] == "nasdaq_chain~2026-09-10T05:07:00+00:00"


def test_the_parsers_agree_on_which_clock_dated_the_book():
    """The discriminator the key rests on, asserted against every parser.

    ``snapshot_ts == ingest_ts`` is not a heuristic: it is the definition of a
    source that gave us no time of its own, and each of the three chain parsers
    is built that way on purpose. Asserted here because the key would silently
    change branch if one of them ever stopped being.
    """
    import gzip
    import json
    from pathlib import Path

    from tbot.data.chain import parse_cboe
    from tbot.data.nasdaq_chain import parse_nasdaq

    ingest = dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC)
    gz = Path(__file__).parent / "fixtures" / "tsla_chain_20260903.json.gz"
    cboe = parse_cboe(json.loads(gzip.decompress(gz.read_bytes())), ingest_ts=ingest)
    assert cboe.snapshot_ts != cboe.ingest_ts, "Cboe dates its own file"

    nas = parse_nasdaq({"data": {"lastTrade": "LAST TRADE: $370.13 (AS OF SEP 9, "
                                              "2026 10:03 AM ET)",
                                 "table": {"rows": []}}},
                       symbol="TSLA", ingest_ts=ingest, spot=353.0,
                       asof=dt.date(2026, 9, 3))
    assert nas.snapshot_ts == nas.ingest_ts, (
        "the underlying's clock must never date the option book again")

    # Yahoo was named in this docstring and asserted nowhere -- the review
    # caught it. It is the source the discriminator most depends on, because it
    # publishes no timestamp at all, and if it ever stopped passing one object
    # to both fields the key would silently revert to microsecond precision.
    from tbot.data.yahoo_chain import YahooChainClient
    client = YahooChainClient()
    client._get = lambda symbol, epoch: {          # type: ignore[method-assign]
        "optionChain": {"result": [{"quote": {"regularMarketPrice": 353.0},
                                    "expirationDates": [], "options": []}]}}
    yah = client.fetch("TSLA", asof=dt.date(2026, 9, 3), now=ingest)
    assert yah is not None
    assert yah.snapshot_ts == yah.ingest_ts, "Yahoo publishes no stamp of its own"


# ----------------------------------------------------- the v2 -> v3 rebuild
# SQLite cannot change a primary key in place, so the re-key rebuilds both
# rollup tables. The operator's two-week run lives in them.
_V2_SCHEMA = """
CREATE TABLE chain_summary (
    snapshot_ts       TEXT PRIMARY KEY,
    source            TEXT NOT NULL,
    spot              REAL,
    contracts_seen    INTEGER NOT NULL,
    contracts_usable  INTEGER NOT NULL,
    atm_iv            REAL,
    put_call_oi_ratio REAL,
    data_age_s        INTEGER NOT NULL,
    recorded_at       TEXT NOT NULL
);
CREATE TABLE gex_levels (
    snapshot_ts       TEXT PRIMARY KEY,
    total_gex         REAL,
    call_gex          REAL,
    put_gex           REAL,
    zero_gamma_level  REAL,
    call_wall         REAL,
    put_wall          REAL,
    recorded_at       TEXT NOT NULL,
    FOREIGN KEY (snapshot_ts) REFERENCES chain_summary(snapshot_ts)
);
"""

# Real rows, copied out of the live ledger on 2026-09-10. The first two are the
# duplicate pair the fix exists for: one cycle at 05:07, fetched again 16.4
# seconds later by a restart. The third is the next genuine cycle. The last two
# are the closest pair of real Cboe header stamps in the whole store, 44
# seconds apart -- a gap the cycle bucket is wider than.
_LIVE_ROWS = [
    ("2026-09-10T05:07:07.498937+00:00", "nasdaq_chain", 367.969404225145,
     1989, 1989, 0.425258617650717, 0.892345050995619, 900,
     "2026-09-10T05:07:15.172348+00:00"),
    ("2026-09-10T05:07:23.931469+00:00", "nasdaq_chain", 367.969411455677,
     1989, 1989, 0.42526234286651, 0.892345050995619, 900,
     "2026-09-10T05:07:33.031026+00:00"),
    ("2026-09-10T05:08:24.124001+00:00", "nasdaq_chain", 367.9694, 1989, 1989,
     0.425276014408469, 0.892345050995619, 900,
     "2026-09-10T05:08:33.388312+00:00"),
    ("2026-09-04T21:30:52+00:00", "cboe_delayed", 367.9, 2100, 2000, 0.42,
     0.89, 900, "2026-09-04T21:31:03+00:00"),
    ("2026-09-04T21:31:36+00:00", "cboe_delayed", 367.91, 2100, 2000, 0.42,
     0.89, 900, "2026-09-04T21:31:47+00:00"),
]


def _v2_ledger(path):
    """A store shaped exactly as the live one was before this migration."""
    conn = connect(path)
    conn.executescript(_V2_SCHEMA)
    conn.executemany("INSERT INTO chain_summary (snapshot_ts, source, spot, "
                     "contracts_seen, contracts_usable, atm_iv, "
                     "put_call_oi_ratio, data_age_s, recorded_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", _LIVE_ROWS)
    conn.executemany("INSERT INTO gex_levels (snapshot_ts, total_gex, "
                     "call_gex, put_gex, zero_gamma_level, call_wall, "
                     "put_wall, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                     [(r[0], 2.6e8, 1.4e8, -1.2e8, 365.0, 370.0, 350.0, r[8])
                      for r in _LIVE_ROWS])
    return conn


def test_the_rekey_does_not_lose_the_ledgers_history(tmp_path):
    """A two-week run is the only evidence this bot has. It survives, entire.

    Everything except a row that collapses under the new key is carried across
    with every column intact, and every gamma reading keeps a summary row to
    join back to.
    """
    conn = _v2_ledger(tmp_path / "live.sqlite3")
    assert migrate(conn) == SCHEMA_VERSION

    rows = {r["snapshot_key"]: r for r in conn.execute("SELECT * FROM chain_summary")}
    # Five rows in, four out: the 05:07 pair was one cycle looked at twice.
    assert len(rows) == 4
    assert set(rows) == {
        "nasdaq_chain~2026-09-10T05:07:00+00:00",
        "nasdaq_chain~2026-09-10T05:08:00+00:00",
        "cboe_delayed@2026-09-04T21:30:52+00:00",
        "cboe_delayed@2026-09-04T21:31:36+00:00",
    }
    # Both genuinely distinct Cboe files kept, unrounded.
    assert rows["cboe_delayed@2026-09-04T21:31:36+00:00"]["spot"] == 367.91
    # Every gamma reading still joins.
    assert conn.execute(
        "SELECT COUNT(*) FROM gex_levels g LEFT JOIN chain_summary c "
        "USING (snapshot_key) WHERE c.snapshot_key IS NULL").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM gex_levels").fetchone()[0] == 4
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    # Foreign keys are on again: the rebuild turns them off and must put them
    # back, or every later constraint in the process is silently unenforced.
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    conn.close()


def test_the_survivor_of_a_collapsed_cycle_is_the_one_recorded_last(tmp_path):
    """Last write wins, which is what the upsert would have done all along.

    Not an arbitrary choice: had the key been right when those rows were
    written, the second observation would have updated the first in place.
    """
    conn = _v2_ledger(tmp_path / "live.sqlite3")
    migrate(conn)
    row = conn.execute("SELECT * FROM chain_summary WHERE snapshot_key = ?",
                       ("nasdaq_chain~2026-09-10T05:07:00+00:00",)).fetchone()
    assert row["snapshot_ts"] == "2026-09-10T05:07:23.931469+00:00"
    assert row["spot"] == 367.969411455677
    conn.close()


def test_the_rekey_runs_once_and_is_safe_to_start_again(tmp_path):
    """Migrations run on every start. A second one must be a no-op.

    A rebuild that ran twice would re-collapse nothing and rewrite everything,
    and a half-applied second pass is how a ledger is lost.
    """
    conn = _v2_ledger(tmp_path / "live.sqlite3")
    migrate(conn)
    before = conn.execute("SELECT * FROM chain_summary ORDER BY snapshot_key").fetchall()
    assert migrate(conn) == SCHEMA_VERSION
    after = conn.execute("SELECT * FROM chain_summary ORDER BY snapshot_key").fetchall()
    assert [tuple(r) for r in after] == [tuple(r) for r in before]
    conn.close()


def test_a_naive_snapshot_ts_is_refused_rather_than_bucketed(tmp_path):
    """A naive datetime is an error, not a default-to-UTC.

    Bucketing one would key the cycle to whatever zone this host happens to be
    in, so the same cycle would key differently on another machine and the
    idempotency would hold only by accident of deployment.
    """
    with pytest.raises(ValueError):
        chain_snapshot_key("nasdaq_chain", dt.datetime(2026, 9, 10, 5, 7, 7),
                           source_stamped=False)


def test_a_bucket_is_the_same_key_from_any_wall_clock_zone():
    """The key is a moment, not a rendering of one.

    The same instant expressed in Eastern and in UTC is one cycle. Reading the
    wall clock instead of the instant would have split it in two, which is the
    "market's date is Eastern, never UTC" mistake wearing a different hat.
    """
    from tbot.market_calendar import ET
    utc = dt.datetime(2026, 9, 10, 5, 7, 23, 931469, tzinfo=dt.UTC)
    assert (chain_snapshot_key("nasdaq_chain", utc, source_stamped=False)
            == chain_snapshot_key("nasdaq_chain", utc.astimezone(ET),
                                  source_stamped=False))


def test_a_source_name_was_not_evidence_that_the_source_stamped_the_row(tmp_path):
    """The migration first trusted the source name, and the ledger disagreed.

    Running the rebuild against a copy of the live store found 3 of 280
    `cboe_delayed` rows carrying a *sub-second* timestamp -- 08:41:15.733397,
    08:41:39.617696 and 08:42:55.235477 on 2026-09-08, `data_age_s` 40 rather
    than 900. Cboe's header stamp is whole seconds, so those came from this
    machine's clock under an older Cboe path, and the first two are one cycle
    fetched 23.9 seconds apart with byte-identical content: 4,704 contracts,
    identical `atm_iv`, `put_call_oi_ratio` identical to fifteen digits.

    Keyed on the source name they would have survived as two snapshots of one
    cycle -- the exact duplication being fixed, preserved by the fix. The
    precision of the stored value is the evidence, and it is the only evidence
    a row still carries.
    """
    conn = connect(tmp_path / "live.sqlite3")
    conn.executescript(_V2_SCHEMA)
    rows = [
        ("2026-09-08T08:41:15.733397+00:00", "cboe_delayed", 352.89, 4704, 4426,
         0.3957, 0.752730722206583, 40, "2026-09-08T08:41:58.330746+00:00"),
        ("2026-09-08T08:41:39.617696+00:00", "cboe_delayed", 352.89, 4704, 4426,
         0.3957, 0.752730722206583, 40, "2026-09-08T08:42:22.550401+00:00"),
        # A real header stamp from the same feed, whole seconds, kept as itself.
        ("2026-09-08T08:45:11+00:00", "cboe_delayed", 353.0, 4704, 4426,
         0.3957, 0.7527, 900, "2026-09-08T08:45:30+00:00"),
    ]
    conn.executemany("INSERT INTO chain_summary (snapshot_ts, source, spot, "
                     "contracts_seen, contracts_usable, atm_iv, "
                     "put_call_oi_ratio, data_age_s, recorded_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", rows)
    migrate(conn)
    keys = {r["snapshot_key"] for r in conn.execute("SELECT * FROM chain_summary")}
    assert keys == {"cboe_delayed~2026-09-08T08:41:00+00:00",
                    "cboe_delayed@2026-09-08T08:45:11+00:00"}
    conn.close()


# ------------------------------------- the cadence the bucket is measured in
@pytest.fixture(autouse=True)
def _restore_declared_cadence():
    """The declared cadence is process-wide state; no test may leak it."""
    before = cycle_seconds()
    yield
    declare_cycle_seconds(before)


def test_a_bucket_frozen_at_sixty_discarded_eleven_cycles_in_twelve(db):
    """`CYCLE_BUCKET_S = 60` was a literal, and `cycle_seconds` is a config row.

    `tbot.config.DEFAULTS` sets `cycle_seconds` to 60 and
    `tbot.storage.config_table.BOUNDS` declares it operator-tunable over
    (5, 3_600). Nothing tied the two together. Measured by the adversarial
    review against the real writer: at `cycle_seconds=5`, twelve genuine cycles
    stored one row; at 30, four cycles stored two. No exception, no log line,
    `record_snapshot` returning True -- eleven of every twelve chain snapshots
    and gamma readings gone, which is not a degraded mode.
    """
    declare_cycle_seconds(5)
    for i in range(12):
        assert record_snapshot(
            db, _unstamped("nasdaq_chain", _CY + dt.timedelta(seconds=5 * i)),
            dt.date(2026, 9, 10))
    assert len(_rows(db)) == 12, "a 60s bucket swallowed eleven 5s cycles"
    assert len(_rows(db, "SELECT * FROM gex_levels")) == 12


def test_a_slower_cycle_still_folds_a_retry_of_the_same_cycle(db):
    """The other direction: a bucket narrower than the cycle re-opens the bug.

    At `cycle_seconds=300` a restart 90 seconds into the cycle re-fetches the
    same book, and a 60-second bucket called that a new observation -- exactly
    the duplication the whole re-key exists to stop.
    """
    declare_cycle_seconds(300)
    record_snapshot(db, _unstamped("nasdaq_chain", _CY), dt.date(2026, 9, 10))
    record_snapshot(db, _unstamped("nasdaq_chain", _CY + dt.timedelta(seconds=90)),
                    dt.date(2026, 9, 10))
    assert len(_rows(db)) == 1
    record_snapshot(db, _unstamped("nasdaq_chain", _CY + dt.timedelta(seconds=300)),
                    dt.date(2026, 9, 10))
    assert len(_rows(db)) == 2, "the next cycle was folded into the last one"


def test_the_default_cadence_is_read_from_the_config_not_retyped(db):
    """A number measured on one deployment and frozen as a literal is a bug.

    Recalled figures have been wrong in this repository twice, including a
    published reference table. The default bucket is `DEFAULTS["cycle_seconds"]`
    itself, so changing the default in one place cannot leave the store keying
    on the other.
    """
    from tbot.config import DEFAULTS
    assert float(DEFAULTS["cycle_seconds"]) == DEFAULT_CYCLE_S
    assert cycle_seconds() == DEFAULT_CYCLE_S


def test_a_cadence_that_is_not_a_positive_number_is_refused_not_clamped(db):
    """Refused and logged, never clamped -- the rule the config bounds follow."""
    for bad in (0, -60, "sixty"):
        with pytest.raises((ValueError, TypeError)):
            declare_cycle_seconds(bad)
    assert cycle_seconds() == DEFAULT_CYCLE_S


def test_the_settings_table_tells_the_store_the_cadence_it_chose(tmp_path):
    """A component built, tested and never called is not a feature.

    `declare_cycle_seconds` is only worth having if something calls it on the
    live path. `ConfigTable.load` is the single place the effective cadence
    becomes known -- defaults, then environment, then the settings table -- and
    `app.build` calls it unconditionally at start-up, before the loop runs.
    """
    from tbot.config import DEFAULTS
    from tbot.storage.config_table import ConfigTable

    cache = tmp_path / "config_cache.json"
    cache.write_text('{"cycle_seconds": 15}')
    settings = ConfigTable(mirror=None, cache_path=cache)
    accepted = settings.load({**DEFAULTS, "cycle_seconds": 60})
    assert accepted["cycle_seconds"] == 15
    assert cycle_seconds() == 15.0

    # No overlay at all still declares: the built-in default, not whatever the
    # last test or the last run happened to leave behind.
    settings_none = ConfigTable(mirror=None, cache_path=tmp_path / "absent.json")
    settings_none.load({**DEFAULTS, "cycle_seconds": 60})
    assert cycle_seconds() == 60.0


def test_a_refused_cadence_row_never_becomes_the_bucket(tmp_path):
    """An out-of-range row is refused by the overlay and must not reach the key.

    `BOUNDS` puts `cycle_seconds` in (5, 3_600). A row of 1 is rejected there,
    and the store must go on keying on the value that was accepted rather than
    on the one that was refused.
    """
    from tbot.config import DEFAULTS
    from tbot.storage.config_table import ConfigTable

    cache = tmp_path / "config_cache.json"
    cache.write_text('{"cycle_seconds": 1}')
    ConfigTable(mirror=None, cache_path=cache).load(
        {**DEFAULTS, "cycle_seconds": 60})
    assert cycle_seconds() == 60.0


# ------------------------------- the migration must not delete an observation
# Real rows, copied out of the live ledger read-only on 2026-09-10. Every pair
# below shares a 60-second bucket of `snapshot_ts` and is *not* one cycle: on
# 2026-09-08 and -09 two stamping rules coexisted in the store, so for rows
# written before `parse_nasdaq` was fixed `snapshot_ts` is a delayed publisher
# clock and two rows can sit in one minute and be hours apart in reality.
_DISTINCT_PAIRS = [
    # bucket 2026-09-08T19:47 -- 15 minutes apart, $0.40 and 4 contracts apart
    ("2026-09-08T19:47:00+00:00", "nasdaq_chain", 368.131619168854, 2222, 2222,
     0.41, 0.89, 8, "2026-09-08T19:47:07.277290+00:00"),
    ("2026-09-08T19:47:10.744374+00:00", "nasdaq_chain", 367.732030159688,
     2218, 2218, 0.41, 0.89, 1800, "2026-09-08T20:02:19.908442+00:00"),
    # bucket 2026-09-08T14:45 -- 5.9 hours apart, $12.05 and 96 contracts apart
    ("2026-09-08T14:45:20+00:00", "nasdaq_chain", 352.89, 2168, 2168,
     0.39, 0.75, 40, "2026-09-08T08:50:34.220748+00:00"),
    ("2026-09-08T14:45:00+00:00", "nasdaq_chain", 364.94, 2264, 2264,
     0.40, 0.77, 79, "2026-09-08T14:46:26.167936+00:00"),
]


def test_two_observations_fifteen_minutes_apart_were_not_one_cycle(tmp_path):
    """The migration deleted 21 real market observations, and nearly shipped.

    The first version keyed a legacy row exactly as the writer keys a new one
    and folded whatever collided. On the live ledger that folded 23 pairs; the
    adversarial review measured the `recorded_at` of each and found only **2**
    were retries. The other 21 were ingested between 190 seconds and 5.98 hours
    apart and disagree on spot and on contract count -- distinct observations of
    a moving market, on the primary system of record, gone irreversibly on the
    next restart. The evidence offered that they were duplicates was the gap
    between their `snapshot_ts` values, which for those rows is a delayed
    publisher clock and not the moment anything was fetched.

    Two rows are one observation only when they take the same key *and* were
    ingested inside one cycle of each other by `recorded_at` -- our own clock,
    present on every row, and the value the key would have used had the code
    been right at the time.

    Both mechanisms are load-bearing, and measured separately against a copy of
    the live ledger: reading the stamp's precision separates 17 of the 21 pairs
    on its own, and the four that it does not are the 14:45-14:49 rows below,
    where *both* stamps are whole seconds inside one minute. Each mechanism
    alone folds exactly the 2 real retries; together they fold the same 2 and
    the safety no longer rests on either one being right.
    """
    conn = connect(tmp_path / "live.sqlite3")
    conn.executescript(_V2_SCHEMA)
    conn.executemany("INSERT INTO chain_summary (snapshot_ts, source, spot, "
                     "contracts_seen, contracts_usable, atm_iv, "
                     "put_call_oi_ratio, data_age_s, recorded_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", _DISTINCT_PAIRS)
    conn.executemany("INSERT INTO gex_levels (snapshot_ts, total_gex, "
                     "call_gex, put_gex, zero_gamma_level, call_wall, "
                     "put_wall, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                     [(r[0], 2.6e8, 1.4e8, -1.2e8, 365.0, 370.0, 350.0, r[8])
                      for r in _DISTINCT_PAIRS])
    migrate(conn)

    rows = conn.execute("SELECT * FROM chain_summary").fetchall()
    assert len(rows) == 4, "a genuinely distinct observation was deleted"
    # Every spot and every contract count that went in is still there.
    assert {r["spot"] for r in rows} == {368.131619168854, 367.732030159688,
                                         352.89, 364.94}
    assert {r["contracts_seen"] for r in rows} == {2222, 2218, 2168, 2264}
    assert len({r["snapshot_key"] for r in rows}) == 4
    # The gamma reading of each one still joins back to its own summary row.
    assert conn.execute("SELECT COUNT(*) FROM gex_levels").fetchone()[0] == 4
    assert conn.execute(
        "SELECT COUNT(*) FROM gex_levels g LEFT JOIN chain_summary c "
        "USING (snapshot_key) WHERE c.snapshot_key IS NULL").fetchone()[0] == 0
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    conn.close()


def test_a_retry_and_a_distinct_observation_in_one_bucket_are_told_apart(tmp_path):
    """The hard case: one bucket holding both a retry and a second observation.

    This is what the `recorded_at` guard alone catches, and nothing else does.
    The third row is real -- `2026-09-08T19:47:10.744374` recorded at
    `20:02:19.908442`, spot 367.73, 2218 contracts -- and it is *fractional*,
    so the precision test reads it as our own clock and buckets it at 19:47.
    It was written by an older path that dated the book fifteen minutes behind
    the wall clock, so it lands in a bucket belonging to a cycle it has nothing
    to do with. The first two rows are constructed: the same bucket holding a
    genuine observation and a genuine retry of it 18 seconds later, which is
    the shape of the 2 real retries on the ledger.

    Two rows out, not one and not three. And the observation that is not the
    survivor keeps a key naming the cycle it was ingested in, rather than being
    deleted or silently overwriting the other.
    """
    conn = connect(tmp_path / "live.sqlite3")
    conn.executescript(_V2_SCHEMA)
    rows = [
        ("2026-09-08T19:47:03.100000+00:00", "nasdaq_chain", 368.13, 2222, 2222,
         0.41, 0.89, 8, "2026-09-08T19:47:07.277290+00:00"),
        ("2026-09-08T19:47:21.400000+00:00", "nasdaq_chain", 368.14, 2222, 2222,
         0.41, 0.89, 8, "2026-09-08T19:47:25.900000+00:00"),
        ("2026-09-08T19:47:10.744374+00:00", "nasdaq_chain", 367.73, 2218, 2218,
         0.41, 0.89, 1800, "2026-09-08T20:02:19.908442+00:00"),
    ]
    conn.executemany("INSERT INTO chain_summary (snapshot_ts, source, spot, "
                     "contracts_seen, contracts_usable, atm_iv, "
                     "put_call_oi_ratio, data_age_s, recorded_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", rows)
    conn.executemany("INSERT INTO gex_levels (snapshot_ts, total_gex, "
                     "call_gex, put_gex, zero_gamma_level, call_wall, "
                     "put_wall, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                     [(r[0], 2.6e8, 1.4e8, -1.2e8, 365.0, 370.0, 350.0, r[8])
                      for r in rows])
    migrate(conn)
    got = {r["snapshot_key"]: r for r in conn.execute("SELECT * FROM chain_summary")}
    assert len(got) == 2
    # The retry folded to its later row; the 20:02 observation kept its own key.
    assert {r["spot"] for r in got.values()} == {368.14, 367.73}
    assert got.keys() == {
        "nasdaq_chain~2026-09-08T19:47:00+00:00",
        "nasdaq_chain~2026-09-08T19:47:00+00:00#2026-09-08T19:47:00+00:00",
    }
    assert conn.execute("SELECT COUNT(*) FROM gex_levels").fetchone()[0] == 2
    assert not conn.execute("PRAGMA foreign_key_check").fetchall()
    conn.close()


def test_a_publisher_stamped_legacy_row_is_never_read_as_our_own_clock(tmp_path):
    """A whole-second `nasdaq_chain` stamp is the underlying's clock, not ours.

    The first migration excluded `nasdaq_chain` from its source list by name,
    so rows stamped 14:45:20 and 19:47:00 -- manifestly a publisher's stamp by
    the very precision test the same module already applied to Cboe -- were
    bucketed as though this machine had written them. The source name is not
    evidence in either direction; the precision of the stored value is.
    """
    conn = connect(tmp_path / "live.sqlite3")
    conn.executescript(_V2_SCHEMA)
    rows = [
        ("2026-09-08T14:45:20+00:00", "nasdaq_chain", 352.89, 2168, 2168,
         0.39, 0.75, 40, "2026-09-08T08:50:34.220748+00:00"),
        ("2026-09-08T14:45:00+00:00", "nasdaq_chain", 364.94, 2264, 2264,
         0.40, 0.77, 79, "2026-09-08T14:46:26.167936+00:00"),
    ]
    conn.executemany("INSERT INTO chain_summary (snapshot_ts, source, spot, "
                     "contracts_seen, contracts_usable, atm_iv, "
                     "put_call_oi_ratio, data_age_s, recorded_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", rows)
    conn.executemany("INSERT INTO gex_levels (snapshot_ts, total_gex, "
                     "call_gex, put_gex, zero_gamma_level, call_wall, "
                     "put_wall, recorded_at) VALUES (?,?,?,?,?,?,?,?)",
                     [(r[0], 2.6e8, 1.4e8, -1.2e8, 365.0, 370.0, 350.0, r[8])
                      for r in rows])
    migrate(conn)
    keys = {r["snapshot_key"] for r in conn.execute("SELECT * FROM chain_summary")}
    assert keys == {"nasdaq_chain@2026-09-08T14:45:20+00:00",
                    "nasdaq_chain@2026-09-08T14:45:00+00:00"}
    conn.close()
