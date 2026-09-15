"""The mirror holds the trade record, not one table of twenty-five.

Measured on the operator's live ledger 2026-09-15, before this change:

    option_contract     4      order_events     10
    chain_summary    1548      fill              3
    gex_levels       1548      decision          9
    rejection         711      account_snapshot  0

Exactly two ``mirror.write`` call sites existed in the whole repository --
``app._mirror_snapshot`` for ``chain_summary`` and ``config_table`` for
``bot_config``. Every fill, order, decision and refusal lived on one Mac's disk
and nowhere else, under a stated recovery position of "local disk is the primary
store, Postgres is a mirror". The second sentence was true. The first was not.

The row that *was* mirrored was a degraded copy: ``atm_iv`` and
``put_call_oi_ratio`` were sent as ``None`` while the local row for the same
snapshot carried measured values, so a Postgres reader could not tell a number
that was never taken from one dropped in transit -- "unknown is not zero"
inverted, a measurement reported as unknown.

And ``mirror.status()`` had no reader anywhere in ``src``: a Supabase that went
away at 09:35 would have produced no panel and no line the operator would see.
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
import threading
import types

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import LEDGER_TABLES, REFRESH_OVERLAP, PostgresMirror
from tbot.storage.trades import (
    record_account_snapshot,
    record_decision,
    record_rejection,
)

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"

_INSERT = re.compile(r'INSERT INTO "(?P<table>[^"]+)" \((?P<cols>.*?)\) VALUES ',
                     re.S)


# --------------------------------------------------------------- a fake venue
class _Cursor:
    def __init__(self, pg):
        self._pg = pg
        self._rows: list[tuple] = []

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, sql, params=None):
        self._rows = self._pg.execute(sql, params)

    def fetchall(self):
        return list(self._rows)


class FakePg:
    """A Postgres that answers the two probes and records what was inserted.

    Deliberately strict about columns and unique keys: the live Supabase was
    created before three SQLite migrations and is not assumed to have caught up,
    which is the whole reason the mirror asks rather than assumes.
    """

    closed = False

    def __init__(self, tables: dict[str, tuple[set[str], set[str]]]):
        # {table: (columns, single-column unique keys)}
        self.tables = tables
        self.inserted: dict[str, list[dict]] = {}
        self.statements: list[str] = []
        self.refuse: set[tuple[str, str]] = set()   # (table, key value)
        self.ddl: list[str] = []
        self.explode_on: list[str] = []    # substrings that make a statement fail

    def cursor(self):
        return _Cursor(self)

    def close(self):
        self.closed = True

    # -- the server -------------------------------------------------------
    def execute(self, sql, params=None):
        self.statements.append(sql)
        for fragment in self.explode_on:
            if fragment in sql:
                raise RuntimeError(f"cannot run: {fragment}")
        if "information_schema.columns" in sql:
            return [(t, c) for t, (cols, _u) in self.tables.items() for c in cols]
        if "pg_index" in sql:
            return [(t, c) for t, (_c, uniq) in self.tables.items() for c in uniq]
        if sql.strip().upper().startswith("ALTER TABLE"):
            self.ddl.append(sql)
            m = re.search(r'ALTER TABLE "([^"]+)" ADD COLUMN IF NOT EXISTS "([^"]+)"',
                          sql)
            if m and m.group(1) in self.tables:
                self.tables[m.group(1)][0].add(m.group(2))
            return []
        m = _INSERT.search(sql)
        if m is None:
            return []
        table = m.group("table")
        cols = [c.strip().strip('"') for c in m.group("cols").split(",")]
        if table not in self.tables:
            raise RuntimeError(f'relation "{table}" does not exist')
        unknown = set(cols) - self.tables[table][0]
        if unknown:
            raise RuntimeError(f'column "{sorted(unknown)[0]}" does not exist')
        key = re.search(r'ON CONFLICT \("([^"]+)"\)', sql)
        if key and key.group(1) not in self.tables[table][1]:
            raise RuntimeError("there is no unique or exclusion constraint "
                               "matching the ON CONFLICT specification")
        params = list(params or [])
        rows = [dict(zip(cols, params[i:i + len(cols)], strict=True))
                for i in range(0, len(params), len(cols))]
        for row in rows:
            if key and (table, row.get(key.group(1))) in self.refuse:
                raise RuntimeError("value too long for type character varying")
        self.inserted.setdefault(table, []).extend(rows)
        return []


def _everything() -> dict[str, tuple[set[str], set[str]]]:
    """A Supabase whose schema matches the local one, column for column."""
    import pathlib

    sql = pathlib.Path("src/tbot/storage/schema.sql").read_text()
    out: dict[str, tuple[set[str], set[str]]] = {}
    for block in re.finditer(
            r"CREATE TABLE IF NOT EXISTS (\w+) \((.*?)\n\);", sql, re.S):
        name, body = block.group(1), block.group(2)
        cols, uniq = set(), set()
        for line in body.splitlines():
            line = line.split("--")[0].strip().rstrip(",")
            if not line or line.upper().startswith(
                    ("PRIMARY KEY", "FOREIGN KEY", "UNIQUE", "CHECK", "CONSTRAINT")):
                continue
            col = line.split()[0]
            cols.add(col)
            if "PRIMARY KEY" in line.upper() or " UNIQUE" in line.upper():
                uniq.add(col)
        out[name] = (cols, uniq)
    return out


def _loop(**attrs):
    """A real `Application` with only the attributes `_record_history` reads.

    Constructed rather than faked with a namespace so the method under test is
    the bound one the loop actually calls -- a namespace would pass while
    `_record_history` called a helper that does not exist.
    """
    from tbot.app import Application

    loop = Application.__new__(Application)
    loop.engine = types.SimpleNamespace(last_snapshot=None)
    loop.dashboard = None
    for name, value in attrs.items():
        setattr(loop, name, value)
    return loop


def _connected(tmp_path, pg) -> PostgresMirror:
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    m._conn = pg
    return m


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _a_days_trading(conn) -> None:
    """One fill, one order event, one decision, one refusal, one snapshot."""
    now = dt.datetime(2026, 9, 15, 13, 45, tzinfo=dt.UTC)
    occ = "TSLA260918C00400000"
    from tbot.broker.base import Fill, PlacedOrder
    from tbot.storage.trades import record_order

    intent = types.SimpleNamespace(quantity=1, limit_price=1.24, meta={})
    order = PlacedOrder(
        order_id="ord-1", intent=intent, status="filled", submitted_at=now,
        idempotency_key="entry|2026-09-15|TSLA|1|1.24",
        fills=[Fill(occ_symbol=occ, quantity=1, price=1.24, fees=0.65,
                    filled_at=now, spread_at_fill=0.04, venue="simulator")])
    record_order(conn, order)
    record_decision(conn, decision_id=order.idempotency_key, as_of=now,
                    action="buy", capability_level="L3", occ_symbol=occ,
                    qty=1, limit_price=1.24, confidence=0.8,
                    rationale="a headline")
    record_rejection(conn, as_of=now, rule_code="R15",
                     detail="would deploy $2,288 today, over the $1,600 budget")
    record_account_snapshot(conn, as_of=now, cash=500.0, equity=500.0,
                            buying_power=500.0, realized_pnl=0.0,
                            unrealized_pnl=0.0)


# ----------------------------------------------------- the finding itself
def test_every_trade_reaches_the_mirror_not_only_the_chain_summaries(
        ledger, tmp_path, snapshot):
    """The trade record was on one disk and nowhere else.

    `fill`, `order_events`, `decision`, `rejection` and `account_snapshot` all
    existed in Supabase, empty, which reads to a human as "nothing has happened"
    rather than "nothing is being written". Restoring from the mirror after a
    disk failure would have produced chain snapshots and a settings table.
    """
    from tbot.storage.history import record_snapshot

    _a_days_trading(ledger)
    record_snapshot(ledger, snapshot, dt.date(2026, 9, 15))
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)

    copied = m.mirror_local(ledger)

    assert copied > 0
    for table in ("option_contract", "decision", "rejection", "order_events",
                  "fill", "account_snapshot", "chain_summary", "gex_levels"):
        assert pg.inserted.get(table), (
            f"{table} reached the local ledger and not the mirror")


def test_the_mirrored_chain_summary_is_not_a_degraded_copy_of_the_local_row(
        ledger, tmp_path, snapshot):
    """`atm_iv` and `put_call_oi_ratio` were sent as None against real values.

    A measurement reported as unknown is the "unknown is not zero" rule
    inverted, and it is worse than the original: a reader cannot tell it from a
    value that was genuinely never taken.
    """
    from tbot.storage.history import record_snapshot

    record_snapshot(ledger, snapshot, dt.date(2026, 9, 15))
    local = dict(ledger.execute("SELECT * FROM chain_summary").fetchone())
    assert local["atm_iv"] is not None, "the fixture must carry a measured IV"

    pg = FakePg(_everything())
    _connected(tmp_path, pg).mirror_local(ledger)

    mirrored = pg.inserted["chain_summary"][0]
    for column, value in local.items():
        assert mirrored[column] == value, f"{column} differs from the local row"


def test_the_mirror_reports_its_own_health_to_a_panel(ledger, tmp_path):
    """`mirror.status()` had no reader anywhere in `src`.

    Supabase could have gone unreachable at 09:35 on a live session and no
    panel and no log line would have said so, while rows queued behind a
    connect breaker that backs off to 900 seconds.
    """
    from tbot.web.api import DashboardState, create_app

    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)

    loop = _loop(conn=ledger, mirror=m, dashboard=DashboardState())
    loop._record_history()
    assert loop.dashboard.mirror_status is not None, (
        "the loop takes the reading; a request must never open the queue file")

    from fastapi.testclient import TestClient
    client = TestClient(create_app(loop.dashboard))
    body = client.get("/api/resilience").json()
    assert "mirror" in body, "the mirror's health is on no panel"
    assert body["mirror"]["connected"] is True
    assert set(body["mirror"]) >= {
        "enabled", "connected", "pending", "dropped", "behind",
        "last_write_at", "last_error"}


# ------------------------------------------------------------- idempotency
def _overlap_ceiling() -> int:
    return REFRESH_OVERLAP * sum(1 for s in LEDGER_TABLES if s.refresh)


def test_an_append_only_row_is_never_sent_to_the_mirror_twice(ledger, tmp_path):
    """Every write idempotent on a deterministic natural key.

    `fill`, `order_events`, `decision` and `rejection` can never change once
    written, so a row past the cursor is a row that is already there.
    """
    _a_days_trading(ledger)
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    assert m.mirror_local(ledger) > 0
    before = {t: len(rows) for t, rows in pg.inserted.items()}

    m.mirror_local(ledger)

    for spec in LEDGER_TABLES:
        if spec.refresh:
            continue
        assert len(pg.inserted.get(spec.table, [])) == before.get(spec.table, 0), (
            f"{spec.table} was sent twice")


def test_a_refreshable_table_resends_no_more_than_its_overlap(ledger, tmp_path):
    """`chain_summary` is upserted, so the tail re-reads a bounded window.

    Bounded is the point: a table re-read without a bound is the whole ledger
    on every cycle, and 3,833 rows a minute over a network hop to us-west-2 is
    not a mirror, it is the reason the cycle is late.
    """
    _a_days_trading(ledger)
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)
    assert m.mirror_local(ledger) <= _overlap_ceiling()


def test_the_cursor_survives_a_restart(ledger, tmp_path):
    """A restart that re-sent the whole ledger would spend a session catching
    up with itself, and restarts are the event most likely to coincide with an
    outage."""
    _a_days_trading(ledger)
    pg = FakePg(_everything())
    _connected(tmp_path, pg).mirror_local(ledger)

    again = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    again._conn = pg
    assert again.mirror_local(ledger) <= _overlap_ceiling()


def test_a_row_rewritten_in_place_reaches_the_mirror(ledger, tmp_path, snapshot):
    """Why the overlap exists at all.

    `chain_summary` and `gex_levels` are upserted on `snapshot_key`, so a row
    can change after its rowid was copied. Measured by `storage/history.py` on
    the live ledger 2026-09-10: 22 of 3,979 rows were rewritten, every one
    inside a cycle of its twin. A strict `rowid >` tail would leave the mirror
    holding the superseded reading, for ever.
    """
    from tbot.storage.history import record_snapshot

    record_snapshot(ledger, snapshot, dt.date(2026, 9, 15))
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)
    ledger.execute("UPDATE chain_summary SET spot = 999.0")

    m.mirror_local(ledger)
    assert pg.inserted["chain_summary"][-1]["spot"] == 999.0


def test_a_row_the_local_store_adds_later_is_picked_up_next_cycle(
        ledger, tmp_path):
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)
    record_rejection(ledger, as_of=dt.datetime(2026, 9, 15, 14, tzinfo=dt.UTC),
                     rule_code="R3", detail="spread 42% of mid")
    assert m.mirror_local(ledger) == 1
    assert pg.inserted["rejection"][-1]["rule_code"] == "R3"


# --------------------------------------------------------- never blocking
def test_a_postgres_outage_never_fails_a_cycle_and_never_queues_unboundedly(
        ledger, tmp_path):
    """The mirror must stay best-effort, and the local store is its buffer.

    Queueing the tail would have put the trade record behind the 50,000-row cap
    the queue drops the oldest rows past. The local ledger is already durable
    and already holds every row, so an outage simply leaves the cursor where it
    is and the mirror catches up when Supabase comes back.
    """
    _a_days_trading(ledger)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: 0.0)
    assert m.mirror_local(ledger) == 0
    assert m.pending() == 0, "an outage must not push the ledger into the queue"

    pg = FakePg(_everything())
    m._conn = pg
    m._retry_at = 0.0
    assert m.mirror_local(ledger) > 0, "the backlog is sent when Postgres returns"


def test_a_mirror_that_raises_never_reaches_the_cycle(ledger):
    """A cycle never raises, and a bookkeeping store least of all."""
    class Exploding:
        enabled = True

        def mirror_local(self, *_a, **_k):
            raise RuntimeError("supabase said no")

        def status(self):
            raise RuntimeError("and again")

    _loop(conn=ledger, mirror=Exploding(),
          dashboard=None)._record_history()          # must not raise


def test_the_mirror_spends_a_bounded_number_of_rows_on_any_one_cycle(
        ledger, tmp_path):
    """Each row is a statement over a network hop to us-west-2.

    An unbounded catch-up would put a backlog of 3,833 rows -- the live ledger
    on 2026-09-15 -- inside one 60-second cycle.
    """
    for i in range(40):
        record_rejection(ledger,
                         as_of=dt.datetime(2026, 9, 15, 14, i, tzinfo=dt.UTC),
                         rule_code="R3", detail=f"spread {i}% of mid")
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    assert m.mirror_local(ledger, budget=10) == 10
    assert sum(len(v) for v in pg.inserted.values()) == 10


# ------------------------------------------------------------ schema drift
def _drifted() -> dict[str, tuple[set[str], set[str]]]:
    """Supabase as `CREATE TABLE IF NOT EXISTS` leaves it: pre-migration.

    ``apply_schema`` has only ever issued `CREATE TABLE IF NOT EXISTS`, so the
    columns SQLite migrations v2-v5 added -- `chain_summary.snapshot_key`,
    `order_events.venue`, `fill.venue`, `fill.spread_estimated` -- do not exist
    in a Supabase created before them, and the mirror cannot assume they do.
    """
    tables = _everything()
    cols, uniq = tables["chain_summary"]
    tables["chain_summary"] = (cols - {"snapshot_key", "age_is_measured",
                                       "assumed_delay_s"},
                               (uniq - {"snapshot_key"}) | {"snapshot_ts"})
    fill_cols, fill_uniq = tables["fill"]
    tables["fill"] = (fill_cols - {"venue", "spread_estimated"}, fill_uniq)
    return tables


def test_the_mirror_asks_postgres_what_columns_it_has_rather_than_assuming(
        ledger, tmp_path, snapshot):
    """A column the mirror invents fails every insert, for ever, in silence."""
    from tbot.storage.history import record_snapshot

    _a_days_trading(ledger)
    record_snapshot(ledger, snapshot, dt.date(2026, 9, 15))
    pg = FakePg(_drifted())
    m = _connected(tmp_path, pg)
    assert m.mirror_local(ledger) > 0
    assert pg.inserted.get("fill"), "the drifted fill table got nothing"
    assert "venue" not in pg.inserted["fill"][0]
    assert m.status()["dropped_columns"], "a partial copy must say it is partial"


def test_a_table_with_no_unique_key_in_postgres_is_refused_not_duplicated(
        ledger, tmp_path):
    """`ON CONFLICT (col)` needs a unique index or Postgres raises 42P10.

    Without one there is no idempotency at all, and a mirror that duplicates the
    trade record on every replay is worse than one that says it cannot copy the
    table.
    """
    _a_days_trading(ledger)
    tables = _everything()
    cols, _uniq = tables["fill"]
    tables["fill"] = (cols, set())
    pg = FakePg(tables)
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)
    assert "fill" not in pg.inserted, "a table with no unique key was copied anyway"
    assert "fill" in m.status()["unkeyed"]


def test_one_row_postgres_refuses_does_not_stop_the_whole_table(
        ledger, tmp_path):
    """A poison row used to block every row behind it, silently and for ever."""
    for i in range(4):
        record_rejection(ledger,
                         as_of=dt.datetime(2026, 9, 15, 14, i, tzinfo=dt.UTC),
                         rule_code="R3", detail=f"spread {i}% of mid")
    pg = FakePg(_everything())
    bad = ledger.execute(
        "SELECT rejection_id FROM rejection ORDER BY rejection_id LIMIT 1"
    ).fetchone()[0]
    pg.refuse.add(("rejection", bad))
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)
    assert len(pg.inserted["rejection"]) == 3, "the rows behind it were lost"
    assert m.status()["rejected"] == 1
    assert m.status()["last_error"], "a refused row must be named, not absorbed"


# ------------------------------------------------- the tables it must cover
def test_the_trade_record_tables_are_all_declared_mirrored():
    """A mirror that copies one table of twenty-five is not a mirror.

    Named here so a new durable table cannot quietly stay local: the list is the
    contract, and this fails the build rather than asking anyone to remember.
    """
    declared = {spec.table for spec in LEDGER_TABLES}
    assert declared >= {
        "option_contract", "chain_summary", "gex_levels", "decision",
        "rejection", "order_events", "fill", "account_snapshot"}


def test_the_mirror_copies_a_parent_before_the_row_that_points_at_it():
    """`fill.contract_id` is a foreign key to `option_contract`."""
    order = [spec.table for spec in LEDGER_TABLES]
    assert order.index("option_contract") < order.index("fill")
    assert order.index("option_contract") < order.index("decision")
    assert order.index("strategy_version") < order.index("decision")
    assert order.index("chain_summary") < order.index("gex_levels")


def test_the_trade_record_is_copied_before_the_chain_summaries():
    """Which arrives first is not cosmetic on a first backfill.

    Measured on the live ledger 2026-09-15: 3,128 chain and gamma rows against
    737 rows of trade record. At 500 rows a cycle, putting the chain first makes
    the fills -- the one part that can be reconstructed from nowhere -- the last
    thing to arrive, six cycles in.
    """
    order = [spec.table for spec in LEDGER_TABLES]
    for table in ("fill", "order_events", "decision", "rejection"):
        assert order.index(table) < order.index("chain_summary"), (
            f"{table} queues behind 3,128 chain rows on a first backfill")


def test_a_table_the_mirror_cannot_copy_does_not_stop_the_tables_after_it(
        ledger, tmp_path):
    """One stuck table used to stop the tail, and everything behind it with it.

    `chain_summary` is the table most likely to be stuck -- its Postgres shape
    predates two migrations -- and the trade record is not worth losing to it.
    """
    _a_days_trading(ledger)
    tables = _everything()
    cols, _uniq = tables["chain_summary"]
    tables["chain_summary"] = (cols, set())          # no key: refused outright
    fill_cols, fill_uniq = tables["order_events"]
    tables["order_events"] = (fill_cols, fill_uniq)
    pg = FakePg(tables)
    pg.explode_on = ['INSERT INTO "rejection"']      # and one that simply fails
    m = _connected(tmp_path, pg)
    m.mirror_local(ledger)

    assert pg.inserted.get("fill"), "a table after the failing one was skipped"
    assert pg.inserted.get("account_snapshot")
    assert "rejection" in m.status()["stalled"]
    assert "chain_summary" in m.status()["unkeyed"]


def test_every_mirrored_table_keys_on_a_column_the_local_schema_declares(ledger):
    """The mirror inherits SQLite's own natural key rather than inventing one."""
    for spec in LEDGER_TABLES:
        cols = {r[1] for r in ledger.execute(f"PRAGMA table_info({spec.table})")}
        assert spec.key in cols, f"{spec.table} has no column {spec.key}"
        assert not isinstance(
            ledger.execute(
                f"SELECT {spec.key} FROM {spec.table} LIMIT 0").fetchall(),
            type(None))


def test_a_mirror_row_is_byte_for_byte_the_local_row(ledger, tmp_path):
    """A mirror that recomputes is a second opinion, not a copy.

    `_mirror_snapshot` recomputed `contracts_seen` and `contracts_usable` from
    the snapshot instead of reading the row SQLite had just written, and stamped
    its own `recorded_at`. Two stores that disagree about one fact cannot be
    reconciled after a restore.
    """
    _a_days_trading(ledger)
    pg = FakePg(_everything())
    _connected(tmp_path, pg).mirror_local(ledger)
    for row in pg.inserted["fill"]:
        local = dict(ledger.execute(
            "SELECT * FROM fill WHERE fill_id = ?", (row["fill_id"],)).fetchone())
        assert row == local


def test_the_local_store_is_read_and_never_written(ledger, tmp_path):
    """The mirror is downstream of the ledger and must never touch it."""
    _a_days_trading(ledger)
    ledger.execute("PRAGMA query_only = ON")
    try:
        pg = FakePg(_everything())
        assert _connected(tmp_path, pg).mirror_local(ledger) > 0
    finally:
        ledger.execute("PRAGMA query_only = OFF")


def test_the_ledger_read_holds_the_lock_that_serialises_the_shared_connection(
        ledger, tmp_path):
    """One `sqlite3.Connection`, two threads: the loop and the web server.

    `db.connect` opens with `check_same_thread=False` so both can share it, and
    the price of that relaxation is that every reader takes `write_lock()` --
    two threads driving one cursor interleave. The last time this repository
    guessed at SQLite threading, every history write from the trading loop
    failed silently for 44 cycles, because a failing stage is recorded rather
    than raised.

    Probed from another thread, because the lock is reentrant and asking on the
    holding thread would always say yes.
    """
    from tbot.storage.db import write_lock

    _a_days_trading(ledger)
    held: list[bool] = []

    class Watching:
        def execute(self, sql, params=()):
            free: list[bool] = []

            def probe():
                lock = write_lock()
                got = lock.acquire(blocking=False)
                free.append(got)
                if got:
                    lock.release()

            thread = threading.Thread(target=probe)
            thread.start()
            thread.join()
            held.append(not free[0])
            return ledger.execute(sql, params)

    m = _connected(tmp_path, FakePg(_everything()))
    assert m.mirror_local(Watching()) > 0
    assert held and all(held), (
        "the shared ledger connection was read without the write lock")


def test_the_lock_is_released_before_anything_is_sent_to_postgres(
        ledger, tmp_path):
    """Holding it across the network hop would put every ledger write behind
    Supabase -- the exact inversion the mirror exists to prevent."""
    from tbot.storage.db import write_lock

    _a_days_trading(ledger)
    free: list[bool] = []
    pg = FakePg(_everything())
    inner = pg.execute

    def watched(sql, params=None):
        if sql.strip().upper().startswith("INSERT"):
            def probe():
                lock = write_lock()
                got = lock.acquire(blocking=False)
                free.append(got)
                if got:
                    lock.release()
            thread = threading.Thread(target=probe)
            thread.start()
            thread.join()
        return inner(sql, params)

    pg.execute = watched
    _connected(tmp_path, pg).mirror_local(ledger)
    assert free and all(free), "the ledger was locked while Postgres was written"


def test_a_local_read_failure_is_recorded_and_never_raised(tmp_path):
    """A cycle never raises, including on a ledger that has gone away."""
    broken = sqlite3.connect(":memory:")
    m = _connected(tmp_path, FakePg(_everything()))
    assert m.mirror_local(broken) == 0
    broken.close()


# ------------------------------------------------- catching Supabase up
def _schema_sql() -> str:
    import pathlib

    from tbot.storage.postgres import to_postgres_schema
    return to_postgres_schema(
        pathlib.Path("src/tbot/storage/schema.sql").read_text())


def test_a_supabase_created_before_a_migration_is_caught_up_not_written_around(
        ledger, tmp_path):
    """`CREATE TABLE IF NOT EXISTS` is a no-op on a table that exists.

    So `chain_summary.snapshot_key` (v3), `order_events.venue` and `fill.venue`
    (v4) and `fill.spread_estimated` (v5) never reached Supabase, and an INSERT
    naming one of them fails that statement for ever. Additive, nullable and
    unconstrained: nothing here drops a column or changes a type, because a
    mirror must never be able to destroy the copy it exists to protect.
    """
    _a_days_trading(ledger)
    pg = FakePg(_drifted())
    m = _connected(tmp_path, pg)
    m.apply_schema(_schema_sql())

    added = {re.search(r'"(\w+)" ADD COLUMN IF NOT EXISTS "(\w+)"', d).groups()
             for d in pg.ddl}
    assert ("chain_summary", "snapshot_key") in added
    assert ("fill", "venue") in added
    assert ("fill", "spread_estimated") in added
    assert not any("DROP" in d.upper() or "ALTER COLUMN" in d.upper()
                   for d in pg.ddl), "a mirror must never destroy what it holds"

    m.mirror_local(ledger)
    assert pg.inserted["fill"][0]["venue"] == "simulator"
    assert not m.status()["dropped_columns"]


def test_one_create_table_that_fails_does_not_take_the_other_twenty_three(
        tmp_path):
    """The whole script used to go up in one `execute`, which Postgres runs as
    one implicit transaction. `gex_levels` carries a foreign key to
    `chain_summary(snapshot_key)`, and on a Supabase created before v3 that
    column does not exist -- so that one statement cannot run, and with it the
    entire schema stopped being applied."""
    pg = FakePg(_everything())
    pg.explode_on = ["CREATE TABLE IF NOT EXISTS gex_levels"]
    m = _connected(tmp_path, pg)
    assert m.apply_schema(_schema_sql()) is False, "a failure must be reported"
    created = [s for s in pg.statements if "CREATE TABLE" in s]
    assert len(created) > 20, f"only {len(created)} statements were attempted"


def test_a_schema_that_could_not_be_applied_at_boot_is_applied_on_recovery(
        ledger, tmp_path):
    """Applied once at boot and never again meant a Supabase that was down at
    start-up never received the schema at all for the life of the process."""
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: 0.0)
    assert m.apply_schema(_schema_sql()) is False

    pg = FakePg(_drifted())
    m._conn = pg
    m.mirror_local(ledger)
    assert any("ADD COLUMN" in d for d in pg.ddl), (
        "the remembered schema was never applied once Postgres came back")


def test_the_schema_is_attempted_once_per_connection_not_once_per_cycle(
        ledger, tmp_path):
    """Twenty-four statements is twenty-four round trips to us-west-2."""
    pg = FakePg(_everything())
    m = _connected(tmp_path, pg)
    m.apply_schema(_schema_sql())
    before = len(pg.statements)
    for _ in range(5):
        m.mirror_local(ledger)
    assert not any("CREATE TABLE" in s for s in pg.statements[before:])
