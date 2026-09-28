"""Schema v8 runs against a live store holding 32 real fills.

Every write here is idempotent on a deterministic natural key -- that is the
standing rule, and this migration is the one that arrives after the money. The
ledger it upgrades is not empty: it holds 32 executed fills, three open
positions and the 13 closed round trips the readiness verdict is computed from.
A migration that re-ran differently on the second start would rewrite the record
of trades that have already happened.

Two halves, and they are idempotent for different reasons.

**The limit backfill is a pure function of ``order_events``.** It reads the
limit the submit path already wrote and joins it on ``fill.order_id``, the same
string ``record_order`` put on both tables in one transaction. Run it a hundred
times and the hundredth writes what the first did. It also only ever fills a
NULL, so a value ``record_order`` stamped at fill time is never overwritten by
a later re-derivation -- which matters because the two paths disagree on
purpose about one case, the venue-discovered order.

**The touch settlement is not pure, and that is why it is stamped.** The
recorded option book *grows*: a fill asked about at 14:00 and again at 20:00
can get a different nearest snapshot. ``touch_lookup_at`` records that the book
was asked, so the first answer is the answer, and a re-run is a no-op rather
than a slow drift of a recorded measurement.

Every test here is named after the way one of those goes wrong.
"""
import datetime as dt
import pathlib
import sqlite3

import pytest

from tbot.storage.db import (
    _SCHEMA_PATH,
    SCHEMA_VERSION,
    _migrate_v2,
    _migrate_v3,
    _migrate_v4,
    _migrate_v5,
    _migrate_v6,
    _migrate_v7,
    connect,
    has_column,
    migrate,
)
from tbot.storage.trades import (
    RESIDUAL_COLUMNS,
    backfill_fill_limits,
    fill_residuals,
    record_order,
    settle_fill_touch,
)
from tests.test_a_venue_discovered_fill_has_no_limit_so_its_residual_is_not_zero import (
    OCC,
    order,
)
from tests.test_the_limit_is_placed_away_from_the_touch_so_they_are_two_measurements import (
    snapshot,
    write_book,
)

FILLED_AT = dt.datetime(2026, 9, 18, 14, 16, 11, tzinfo=dt.UTC)
NEXT_DAY = dt.datetime(2026, 9, 19, 20, 0, tzinfo=dt.UTC)


def v7_ledger(path):
    """A store exactly as it stood before v8: rows, and no residual columns.

    The v2-v7 migrations are run for real, and then the eight columns v8 adds
    are dropped again. Dropping rather than freezing a copy of the old
    ``CREATE TABLE`` here on purpose: a frozen DDL is a second definition of
    ``fill`` that drifts the moment anything else changes the table, and this
    repository has already paid for one of those. What matters is that the
    ``ALTER TABLE ... ADD COLUMN`` path v8 takes on the operator's live store
    is the path exercised below, and it is -- the columns are genuinely absent
    when ``migrate`` runs.
    """
    conn = connect(path)
    conn.executescript(pathlib.Path(_SCHEMA_PATH).read_text())
    for step in (_migrate_v2, _migrate_v3, _migrate_v4, _migrate_v5,
                 _migrate_v6, _migrate_v7):
        step(conn)
    for column in RESIDUAL_COLUMNS:
        conn.execute(f"ALTER TABLE fill DROP COLUMN {column}")
    assert not any(has_column(conn, "fill", c) for c in RESIDUAL_COLUMNS)
    return conn


def old_fill(conn, key, *, qty, price, limit, reconciled=False,
             at=FILLED_AT, occ=OCC):
    """One order and one fill written the way a pre-v8 process wrote them."""
    now = "2026-09-18T14:16:11+00:00"
    conn.execute(
        "INSERT INTO option_contract (occ_symbol, underlying, expiry, strike, "
        "right, multiplier, root_symbol, first_seen, last_seen) "
        "VALUES (?,?,?,?,?,?,?,?,?) ON CONFLICT(occ_symbol) DO NOTHING",
        (occ, "TSLA", "2026-09-21", 355.0, "P", 100, "TSLA", now, now))
    cid = conn.execute("SELECT contract_id FROM option_contract WHERE "
                       "occ_symbol = ?", (occ,)).fetchone()[0]
    meta = '{"reconciled": true}' if reconciled else "{}"
    conn.execute(
        "INSERT INTO order_events (order_id, seq, event_type, payload_json, "
        "occurred_at, recorded_at, idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (f"webull-{key}", 0, "filled",
         f'{{"quantity": 1, "limit_price": {limit}, "meta": {meta}}}',
         now, now, key, "webull"))
    conn.execute(
        "INSERT INTO fill (order_id, contract_id, qty, price, fees, filled_at, "
        "idempotency_key, venue) VALUES (?,?,?,?,?,?,?,?)",
        (f"webull-{key}", cid, qty, price, 0.05, at.isoformat(), f"{key}:0",
         "webull"))


def residual_state(conn):
    """Every residual column of every fill, as stored."""
    return [tuple(r) for r in conn.execute(
        "SELECT fill_id, " + ", ".join(RESIDUAL_COLUMNS) +
        " FROM fill ORDER BY fill_id")]


def test_a_live_ledger_keeps_its_rows_and_gains_the_columns(tmp_path):
    """The upgrade is additive. Nothing that already executed is touched."""
    conn = v7_ledger(tmp_path / "tbot.sqlite3")
    for c in RESIDUAL_COLUMNS:
        assert not has_column(conn, "fill", c), f"{c} was there before v8"
    old_fill(conn, "a", qty=1, price=0.87, limit=1.81)
    old_fill(conn, "b", qty=-1, price=1.91, limit=0.99)

    # This pins `migrate()`'s actual return to `SCHEMA_VERSION`, which is the
    # live invariant. The version bumped from 8 to 9 with the `signal_reading_
    # hold`/`reading_prior_verdict` migration (J5.4 design, build group L1),
    # additive and unrelated to this file's v8 residual-column migration.
    assert migrate(conn) == SCHEMA_VERSION
    for c in RESIDUAL_COLUMNS:
        assert has_column(conn, "fill", c), f"v8 did not add {c}"
    assert conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0] == 2
    rows = fill_residuals(conn)
    assert [r["limit"] for r in rows] == [1.81, 0.99]
    assert [round(r["limit_residual"], 4) for r in rows] == [0.94, 0.92]


def test_running_the_migration_three_times_writes_the_same_ledger(tmp_path):
    """Idempotent on the natural key, proven by re-running rather than asserted.

    Restarts and retries cannot duplicate. The service restarts on every
    deploy, and ``migrate`` runs on every start.
    """
    conn = v7_ledger(tmp_path / "tbot.sqlite3")
    old_fill(conn, "a", qty=1, price=0.87, limit=1.81)
    old_fill(conn, "b", qty=-1, price=1.91, limit=0.99)
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=0.98, ask=1.00, at=FILLED_AT),
                       snapshot("s2", bid=0.97, ask=0.99,
                                at=FILLED_AT + dt.timedelta(seconds=45))])

    migrate(conn, parquet_dir=book)
    first = residual_state(conn)
    fills = conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0]
    for _ in range(2):
        migrate(conn, parquet_dir=book)
    assert residual_state(conn) == first, "a re-run moved a recorded number"
    assert conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0] == fills
    assert conn.execute("SELECT COUNT(*) FROM order_events").fetchone()[0] == 2


def test_a_recorded_touch_does_not_drift_when_the_book_grows(tmp_path):
    """The one number here that a re-run could genuinely change.

    The book is appended to all session. Without ``touch_lookup_at`` the second
    start would find a nearer snapshot, overwrite a measurement already
    published, and nothing would say a figure had moved -- the silent
    restatement this repository has already shipped once, when the startup
    recalculation rewrote a strategy's net from $710.17 to $228.67 with its
    return value discarded.
    """
    conn = v7_ledger(tmp_path / "tbot.sqlite3")
    old_fill(conn, "a", qty=1, price=0.87, limit=1.81)
    book = write_book(tmp_path / "parquet",
                      [snapshot("s1", bid=1.18, ask=1.20,
                                at=FILLED_AT - dt.timedelta(seconds=30)),
                       snapshot("s2", bid=1.18, ask=1.20,
                                at=FILLED_AT + dt.timedelta(seconds=30))])
    migrate(conn, parquet_dir=book)
    settled = fill_residuals(conn)[0]
    assert settled["touch"] == pytest.approx(1.20)

    # The session goes on and the recorder writes a snapshot nearer the fill
    # than the one already chosen.
    write_book(book, [snapshot("s3", bid=2.00, ask=2.02,
                               at=FILLED_AT + dt.timedelta(seconds=1))])
    out = settle_fill_touch(conn, parquet_dir=book, now=NEXT_DAY)
    assert out.looked_up == 0, "an already-settled fill was asked again"
    assert fill_residuals(conn)[0]["touch"] == pytest.approx(1.20)


def test_the_backfill_never_overwrites_a_limit_the_writer_already_stored(
        tmp_path):
    """The two paths disagree on purpose about the discovered order.

    ``record_order`` stores NULL for it, because ``PlacedOrder.discovered``
    says the intent is a placeholder. The backfill reads
    ``meta.reconciled`` from the payload for the same reason. If the backfill
    were allowed to overwrite, one bad reading of either marker would rewrite
    the writer's correct answer on the next start -- and the value it would
    write is the ``0.01`` fallback, on a ledger that has already traded.
    """
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    record_order(conn, order("discovered", qty=1, price=1.00, limit=0.01,
                             discovered=True, meta={"reconciled": True}))
    record_order(conn, order("placed", qty=1, price=0.87, limit=1.81,
                             at=FILLED_AT + dt.timedelta(seconds=1)))
    before = residual_state(conn)
    assert backfill_fill_limits(conn) == 0, (
        "the backfill claimed to recover a limit that was already decided")
    assert residual_state(conn) == before
    rows = {r["fill_key"]: r for r in fill_residuals(conn)}
    assert rows["discovered:0:1"]["limit"] is None
    assert rows["placed:0:1"]["limit"] == pytest.approx(1.81)


def test_a_reconciled_order_in_the_payload_is_not_backfilled_from_its_placeholder(
        tmp_path):
    """The same refusal on the historical path, where the marker is all there is.

    A pre-v8 row has no ``PlacedOrder`` left to ask -- only what was written
    down. ``meta.reconciled`` is the marker ``WebullBroker._describe`` stamps on
    exactly the orders it marks ``discovered``, and it is what survives into
    ``order_events.payload_json``.
    """
    conn = v7_ledger(tmp_path / "tbot.sqlite3")
    old_fill(conn, "found", qty=1, price=1.00, limit=0.01, reconciled=True)
    old_fill(conn, "placed", qty=1, price=0.87, limit=1.81,
             at=FILLED_AT + dt.timedelta(seconds=1))
    migrate(conn)
    rows = fill_residuals(conn)
    assert [r["limit"] for r in rows] == [None, 1.81]
    assert [r["limit_residual"] for r in rows] == [None, pytest.approx(0.94)]


def test_an_archived_ledger_without_the_columns_is_read_rather_than_raised(
        tmp_path):
    """A script pointed at a pre-v8 store must get an empty answer, not a 500.

    ``fill_residuals`` is reached from ``/api/webull``. Selecting a column that
    is not there raises ``sqlite3.Error``, and this reader asks for the columns
    instead -- the same discipline ``load_fills`` uses for ``fill.venue``.
    """
    conn = v7_ledger(tmp_path / "tbot.sqlite3")
    old_fill(conn, "a", qty=1, price=0.87, limit=1.81)
    assert fill_residuals(conn) == []
    assert backfill_fill_limits(conn) == 0
    assert settle_fill_touch(conn).reason
    # And the row is still there to be migrated later.
    assert conn.execute("SELECT COUNT(*) FROM fill").fetchone()[0] == 1


def test_a_test_database_never_borrows_the_live_stores_option_book(tmp_path):
    """The book has to belong to the ledger, or two sources land in one row.

    ``settle_fill_touch`` resolves the parquet directory from configuration and
    then checks the connection is actually on the ledger that configuration
    names. A temporary database is not, so it settles nothing rather than
    stamping the operator's real book onto invented fills.
    """
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    record_order(conn, order("a", qty=1, price=0.87, limit=1.81))
    out = settle_fill_touch(conn)
    assert out.looked_up == 0
    assert "no recorded option book belongs to this ledger" in out.reason
    assert fill_residuals(conn)[0]["touch_asked"] is False


def test_a_memory_database_does_not_resolve_a_book_at_all():
    """``:memory:`` answers ``PRAGMA database_list`` with an empty file name."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    migrate(conn)
    assert settle_fill_touch(conn).reason
