"""The mirror said it was a copy of the ledger, and in nine ways it was not.

Found by the blind audit of 2026-09-22 (``docs/audit/BLIND-RUN-REST.json``,
survivors 92-97, 99, 100 and 146), each reproduced by a probe and most confirmed
against the live ledger and ``/api/resilience`` read-only:

* fills 45-49 had ``touch_*`` written five minutes after the tail had copied
  them with ``DO NOTHING``, and contracts 59/61/70 had a ``last_seen`` newer
  than the mirror would ever receive -- a row rewritten in place was never
  re-read (92);
* ``gex_levels`` held 6,811 local rows, none mirrored, while ``behind_rows``
  read 0 (93);
* the settings DDL overwrote the remembered ledger schema, and a boot-time
  outage left nothing remembered at all (94);
* one queued row Postgres refused blocked every row behind it and tore the
  connection down every cycle, with ``last_error`` None (95);
* one refused fill stalled the whole ``fill`` table until two more queued behind
  it (96);
* a fresh ledger restarts its ids at 1 and would have overwritten the mirror's
  contract 1 and silently dropped its own fill 1 (97);
* rows copied while Postgres lacked a column kept NULL for ever (99);
* the queue's drop count reset to zero on restart (100);
* the post-tick mirror stage held the loop 111-332 s three times in 20 minutes
  under a bound that was per statement, not per stage (146).

The fake Postgres here is a second SQLite ledger built by ``migrate``: the
mirror's real statements run against it, ``ON CONFLICT ... DO UPDATE`` /
``DO NOTHING`` and ``EXCLUDED`` included, so what is asserted is what the SQL
does rather than what a regex thinks it would do. SQLite and Postgres share that
upsert syntax and its semantics; where they differ (SQLSTATEs), the fake raises
the psycopg error class Postgres would.
"""
from __future__ import annotations

import datetime as dt
import re
import sqlite3
import types

import psycopg
import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.postgres import PostgresMirror, to_postgres_schema

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"
_INSERT = re.compile(r'INSERT INTO "(?P<table>[^"]+)" \((?P<cols>.*?)\) VALUES ',
                     re.S)
_ALTER = re.compile(r'ALTER TABLE "([^"]+)" ADD COLUMN IF NOT EXISTS "([^"]+)" (\w+)')


# ------------------------------------------------------ a Postgres that runs SQL
class _Cursor:
    def __init__(self, pg: SqlitePg):
        self._pg = pg
        self._cur: sqlite3.Cursor | None = None
        self.description = None

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def execute(self, sql, params=None):
        rows = self._pg.run(sql, params)
        if isinstance(rows, sqlite3.Cursor):
            self._cur = rows
            self.description = rows.description
            self._rows = rows.fetchall() if rows.description else []
        else:
            self.description = None if rows is None else (("x",),)
            self._rows = rows or []

    def fetchall(self):
        return [tuple(r) for r in self._rows]


class SqlitePg:
    """Postgres, as far as the mirror can tell: a migrated SQLite database.

    The catalogue probes are answered from SQLite's own catalogue, DDL from the
    translated schema is ignored (the tables already exist, which is the
    live Supabase's position), ``ADD COLUMN`` is honoured, and every INSERT
    runs for real.
    """

    closed = False

    def __init__(self, path, clock: dict | None = None, per_statement_s=0.0):
        self.db = connect(path)
        migrate(self.db)
        self.db.row_factory = None
        self.statements: list[str] = []
        self.refuse: dict[tuple[str, object], Exception] = {}
        self.refuse_alter = False
        self.cut_on_insert = False
        self.clock = clock
        self.per_statement_s = per_statement_s

    def cursor(self):
        return _Cursor(self)

    def close(self):
        self.closed = True

    def columns(self) -> dict[str, set[str]]:
        out = {}
        for (t,) in self.db.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"):
            out[t] = {r[1] for r in self.db.execute(f"PRAGMA table_info({t})")}
        return out

    def unique(self) -> dict[str, set[str]]:
        out: dict[str, set[str]] = {}
        for t in self.columns():
            pk = [r[1] for r in self.db.execute(f"PRAGMA table_info({t})")
                  if r[5]]
            if len(pk) == 1:
                out.setdefault(t, set()).add(pk[0])
            for idx in self.db.execute(f"PRAGMA index_list({t})").fetchall():
                if not idx[2]:
                    continue
                cols = [r[2] for r in self.db.execute(
                    f"PRAGMA index_info({idx[1]})")]
                if len(cols) == 1:
                    out.setdefault(t, set()).add(cols[0])
        return out

    def run(self, sql, params):
        if self.closed:
            raise psycopg.OperationalError("the connection is closed")
        self.statements.append(sql)
        if self.clock is not None:
            self.clock["t"] += self.per_statement_s
        if "information_schema.columns" in sql:
            return [(t, c) for t, cols in self.columns().items() for c in cols]
        if "pg_index" in sql:
            return [(t, c) for t, cols in self.unique().items() for c in cols]
        head = sql.strip().upper()
        if self.cut_on_insert and head.startswith("INSERT"):
            self.closed = True
            raise psycopg.OperationalError(
                "server closed the connection unexpectedly")
        if head.startswith("ALTER TABLE"):
            if self.refuse_alter:
                raise psycopg.errors.InsufficientPrivilege(
                    "must be owner of table")
            m = _ALTER.search(sql)
            if m and m.group(2) not in self.columns().get(m.group(1), set()):
                self.db.execute(f'ALTER TABLE "{m.group(1)}" ADD COLUMN '
                                f'"{m.group(2)}" {m.group(3)}')
            return None
        if head.startswith("CREATE"):
            return None
        m = _INSERT.search(sql)
        if m is not None:
            table = m.group("table")
            cols = [c.strip().strip('"') for c in m.group("cols").split(",")]
            values = list(params or [])
            for i in range(0, len(values), len(cols)):
                row = dict(zip(cols, values[i:i + len(cols)], strict=True))
                for (t, k), exc in self.refuse.items():
                    if t == table and k in row.values():
                        raise exc
        try:
            return self.db.execute(sql.replace("%s", "?"), params or [])
        except sqlite3.Error as exc:
            raise psycopg.errors.UndefinedColumn(str(exc)) from exc

    # -- what the mirror holds -------------------------------------------
    def one(self, sql, *args):
        return self.db.execute(sql, args).fetchone()


def _dial(monkeypatch, *pgs):
    """Make `psycopg.connect` hand out these fakes in turn (None = refused)."""
    queue = list(pgs)
    dials = {"n": 0}

    def fake(*_a, **_k):
        dials["n"] += 1
        pg = queue.pop(0) if len(queue) > 1 else queue[0]
        if pg is None:
            raise psycopg.OperationalError("connection refused")
        pg.closed = False               # a new session on the same database
        return pg

    monkeypatch.setattr(psycopg, "connect", fake)
    return dials


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _trade(conn, occ: str, n: int, *, venue="simulator") -> None:
    from tbot.broker.base import Fill, PlacedOrder
    from tbot.storage.trades import record_order

    now = dt.datetime(2026, 9, 22, 14, n % 60, tzinfo=dt.UTC)
    intent = types.SimpleNamespace(quantity=1, limit_price=1.00, meta={})
    record_order(conn, PlacedOrder(
        order_id=f"ord-{occ}-{n}", intent=intent, status="filled",
        submitted_at=now, idempotency_key=f"entry|{occ}|{n}",
        fills=[Fill(occ_symbol=occ, quantity=1, price=1.00, fees=0.65,
                    filled_at=now, spread_at_fill=0.04, venue=venue)]))


OCC = [f"TSLA2610{16 + i:02d}C00400000" for i in range(6)]
# `record_order` keys each fill "{order key}:{leg}:{quantity:g}" (REST2-1,
# survivor 101: qualified by the fill's own quantity, matching
# `Portfolio.apply_order`). `_trade` below always fills quantity=1.
_FILL_KEY = f"entry|{OCC[0]}|1:0:1"


def _mirror(tmp_path, name="q.db", **kw) -> PostgresMirror:
    return PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / name,
                          clock=lambda: 0.0, **kw)


# ============================================================ 92: rewritten rows
def test_a_fill_rewritten_after_the_tail_copied_it_never_reached_the_mirror(
        ledger, tmp_path, monkeypatch):
    """Live: fills 45-49 got `touch_*` five minutes after the tail sent them
    with DO NOTHING, so the mirror holds them with NULL touch for ever."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(5):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path)
    m.mirror_local(ledger)
    assert pg.one("SELECT count(*) FROM fill")[0] == 5

    # trades.settle_touch's statement, verbatim in shape.
    ledger.execute("UPDATE fill SET touch_price = 0.91, touch_lookup_at = "
                   "'2026-09-22T18:49:46+00:00' WHERE fill_id = 1")
    ledger.commit()
    m.mirror_local(ledger)

    assert pg.one("SELECT touch_price FROM fill WHERE fill_id = 1")[0] == 0.91, (
        "a fill rewritten after it was copied kept the stale copy")


def test_a_contract_retraded_after_it_was_copied_kept_a_stale_last_seen(
        ledger, tmp_path, monkeypatch):
    """Contract 1, more than `REFRESH_OVERLAP` rows behind the cursor, is
    upserted on re-trade; the overlap never re-reads it."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(6):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path)
    m.mirror_local(ledger)

    _trade(ledger, OCC[0], 30)                     # re-trade: last_seen moves
    local = ledger.execute(
        "SELECT last_seen FROM option_contract WHERE contract_id = 1").fetchone()[0]
    m.mirror_local(ledger)

    assert pg.one("SELECT last_seen FROM option_contract WHERE contract_id = 1"
                  )[0] == local


def test_a_row_nobody_rewrote_is_not_sent_again_every_cycle(
        ledger, tmp_path, monkeypatch):
    """Requirement zero for the sweep: each cycle is a hop to us-west-2."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(6):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path)
    m.mirror_local(ledger)
    before = len(pg.statements)
    m.mirror_local(ledger)
    again = [s for s in pg.statements[before:]
             if 'INSERT INTO "fill"' in s or 'INSERT INTO "rejection"' in s]
    assert again == [], "unchanged fills went up again"

    restarted = _mirror(tmp_path)                  # same queue file
    before = len(pg.statements)
    restarted.mirror_local(ledger)
    assert not [s for s in pg.statements[before:] if 'INSERT INTO "fill"' in s], (
        "a restart re-sent every fill: what was sent must survive a restart")


# ========================================================= 93: backlog honesty
def test_a_table_the_mirror_cannot_key_was_reported_as_zero_rows_behind(
        ledger, tmp_path, monkeypatch):
    """Live: `gex_levels` 6,811 local rows, none mirrored, `behind_rows` 0."""
    from tbot.storage.trades import record_rejection

    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(5):
        record_rejection(ledger, as_of=dt.datetime(2026, 9, 22, 14, i,
                                                   tzinfo=dt.UTC),
                         rule_code="R3", detail=f"spread {i}")
    _trade(ledger, OCC[0], 1)
    m = _mirror(tmp_path)
    real = pg.unique

    def without(*tables):
        u = real()
        for t in tables:
            u.pop(t, None)
        return u

    pg.unique = lambda: without("rejection")
    m.mirror_local(ledger)

    s = m.status()
    assert "rejection" in s["unkeyed"]
    assert s["behind"].get("rejection") == 5, s["behind"]
    # OPS-1 / RULES-10 (20 Nov 2026): the table is still reported behind, by
    # name and by count, so it cannot read as caught up (the defect of audit 93).
    # Its rows are no longer summed into `behind_rows`, the number that must
    # fall to 0 when the mirror has caught up: a table that can never be copied
    # held it at 15,076 for ever and hid a four-hour stall behind the floor.
    assert s["behind_unkeyed"] == {"rejection": 5}, s["behind_unkeyed"]
    assert s["behind_unkeyed_rows"] == 5, "an unkeyed table's rows are named"
    assert s["behind_rows"] == 0, "unkeyed rows are not rows waiting to be copied"

    # A parent that cannot be keyed holds its children, and they are behind.
    other = _mirror(tmp_path, "q2.db")
    pg.unique = lambda: without("option_contract")
    other.mirror_local(ledger)
    s = other.status()
    assert s["behind"].get("option_contract") == 1, s["behind"]
    assert s["behind"].get("fill") == 1, "a child waiting on its parent is behind"
    assert s["behind"].get("rejection") == 5
    # option_contract is the unkeyed one (named, not summed); fill waits on it.
    assert s["behind_unkeyed"].get("option_contract") == 1, s["behind_unkeyed"]
    assert s["behind_rows"] >= 6, s["behind"]


# =========================================================== 94: schema memory
def _full_schema() -> str:
    import pathlib
    return to_postgres_schema(
        pathlib.Path("src/tbot/storage/schema.sql").read_text())


def _drifted_pg(path) -> SqlitePg:
    pg = SqlitePg(path)
    pg.db.execute("ALTER TABLE order_events DROP COLUMN venue")
    return pg


def test_the_settings_ddl_overwrote_the_remembered_ledger_schema(
        ledger, tmp_path, monkeypatch):
    """Boot: apply_schema(full), then ConfigTable.ensure -> apply_schema(DDL).
    One slot, so a reconnect re-applied only the settings table."""
    from tbot.storage.config_table import ConfigTable

    first = SqlitePg(tmp_path / "pg1.sqlite3")
    second = _drifted_pg(tmp_path / "pg2.sqlite3")
    _dial(monkeypatch, first, second)
    m = _mirror(tmp_path)
    m.apply_schema(_full_schema())
    m.apply_schema(ConfigTable.DDL)

    m.close()                                      # the link drops; redial
    _trade(ledger, OCC[0], 1)
    m.mirror_local(ledger)

    assert "venue" in second.columns()["order_events"], (
        "after a reconnect the ledger schema was never re-applied")
    assert any("CREATE TABLE IF NOT EXISTS bot_config" in s
               for s in second.statements), (
        "after a reconnect the settings table was never re-created: one slot "
        "still holds one script")


def test_a_boot_time_outage_left_the_mirror_with_no_ledger_schema(
        ledger, tmp_path, monkeypatch):
    """app.build calls apply_schema only inside `if mirror.connect()`. Down at
    boot, nothing is remembered, and no column is ever added for the life of
    the process."""
    pg = _drifted_pg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, None, pg)
    m = _mirror(tmp_path)
    assert m.connect() is False                    # what build() sees at boot
    m._retry_at = 0.0                              # the breaker's hold passes

    _trade(ledger, OCC[0], 1)
    m.mirror_local(ledger)

    assert "venue" in pg.columns()["order_events"]
    assert pg.one("SELECT venue FROM order_events")[0] == "simulator"


# ============================================================ 95: queue poison
def test_one_queued_row_postgres_refuses_blocked_the_queue_and_redialled(
        tmp_path, monkeypatch):
    """Five cycles: 5 dials, 0 good rows written, failed_connects 0,
    last_error None."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    dials = _dial(monkeypatch, None, pg)
    m = _mirror(tmp_path)
    good = {"as_of": "2026-09-22T14:00:00+00:00", "rule_code": "R3",
            "detail": "ok", "recorded_at": "2026-09-22T14:00:00+00:00"}
    assert m.write("rejection", {**good, "no_such_column": 1}) is True
    assert m.write("rejection", good) is True
    assert m.pending() == 2
    m._retry_at = 0.0                              # the breaker's hold passes

    for _ in range(5):
        m.drain()

    assert pg.one("SELECT count(*) FROM rejection")[0] == 1, (
        "the row behind the refused one never reached Postgres")
    assert m.pending() == 0
    assert dials["n"] == 2, f"{dials['n']} dials: the link was torn down per cycle"
    s = m.status()
    assert s["dead_letter"] == 1, "the refused row must be kept and counted"
    assert s["last_error"] and "no_such_column" in s["last_error"]


def test_a_queued_row_is_never_dead_lettered_because_the_link_dropped(
        tmp_path, monkeypatch):
    """The other direction: a lost connection is not a refused row."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, None, pg)
    m = _mirror(tmp_path)
    m.write("rejection", {"as_of": "a", "rule_code": "R3", "recorded_at": "b"})
    m._retry_at = 0.0
    assert m.connect() is True
    pg.cut_on_insert = True
    m.drain()
    assert m.pending() == 1 and m.status()["dead_letter"] == 0


# ============================================================ 96: lone refusal
def test_one_refused_fill_stalled_the_whole_fill_table(
        ledger, tmp_path, monkeypatch):
    """`refused * 2 >= len(batch)` is always true for a batch of one, which is
    the steady state of the fill table."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    _trade(ledger, OCC[0], 1)
    pg.refuse[("fill", _FILL_KEY)] = (
        psycopg.errors.StringDataRightTruncation(
            "value too long for type character varying(32)"))
    m = _mirror(tmp_path)
    m.mirror_local(ledger)

    s = m.status()
    assert "fill" not in s["stalled"], s["stalled"]
    assert s["rejected"] == 1, "a stepped-over row must be counted"
    before = len(pg.statements)
    m.mirror_local(ledger)
    assert not [x for x in pg.statements[before:] if 'INSERT INTO "fill"' in x], (
        "the refused fill is retried every cycle")


def test_a_lone_row_refused_because_the_table_is_wrong_still_stalls(
        ledger, tmp_path, monkeypatch):
    """Requirement zero, the other way: a table-level error (a column Postgres
    does not have) is not a poison row, and stepping over it would shred the
    table one row a cycle."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    _trade(ledger, OCC[0], 1)
    pg.refuse[("fill", _FILL_KEY)] = (
        psycopg.errors.UndefinedColumn('column "venue" does not exist'))
    m = _mirror(tmp_path)
    m.mirror_local(ledger)
    assert "fill" in m.status()["stalled"]
    assert m.status()["rejected"] == 0


# ======================================================= 97: a different ledger
def test_a_fresh_ledger_overwrote_the_mirror_under_recycled_ids(
        tmp_path, monkeypatch):
    """Lose ~/.trading-bot and the new ledger's contract 1 is a different
    contract. DO UPDATE on contract_id rewrote the mirror's contract 1 -- so
    every old fill pointed at the wrong contract -- and the new fill 1 was
    dropped by DO NOTHING while `copied` counted it."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    old = connect(tmp_path / "old.sqlite3")
    migrate(old)
    _trade(old, OCC[0], 1)
    _mirror(tmp_path, "q-old.db").mirror_local(old)
    old.close()

    fresh = connect(tmp_path / "fresh.sqlite3")
    migrate(fresh)
    _trade(fresh, OCC[3], 2)
    m = _mirror(tmp_path, "q-fresh.db")            # the cursor file went too
    m.mirror_local(fresh)
    fresh.close()

    assert pg.one("SELECT occ_symbol FROM option_contract WHERE contract_id = 1"
                  )[0] == OCC[0], "the surviving copy was overwritten"
    assert "option_contract" in m.status()["stalled"], (
        "a mirror holding another ledger must say so, not copy over it")
    assert pg.one("SELECT count(*) FROM fill")[0] == 1


def test_a_mirror_whose_cursor_file_was_lost_is_not_refused_on_its_own_ledger(
        ledger, tmp_path, monkeypatch):
    """The other direction: re-sending the same ledger is idempotent, not a
    conflict."""
    pg = SqlitePg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    _mirror(tmp_path, "q1.db").mirror_local(ledger)
    again = _mirror(tmp_path, "q2.db")
    again.mirror_local(ledger)
    assert again.status()["stalled"] == {}
    assert pg.one("SELECT count(*) FROM fill")[0] == 3


# ================================================ 99: a column added too late
def test_rows_copied_while_postgres_lacked_a_column_kept_null_after_it_was_added(
        ledger, tmp_path, monkeypatch):
    """`order_events` is DO NOTHING: rows sent without `venue` are never
    rewritten once the column exists."""
    pg = _drifted_pg(tmp_path / "pg.sqlite3")
    pg.refuse_alter = True                         # the ALTER cannot run yet
    _dial(monkeypatch, pg)
    _trade(ledger, OCC[0], 1)
    m = _mirror(tmp_path)
    m.mirror_local(ledger)
    assert m.status()["dropped_columns"].get("order_events") == ["venue"]
    assert pg.one("SELECT count(*) FROM order_events")[0] == 1

    pg.refuse_alter = False
    m.close()                                      # next connection adds it
    m.mirror_local(ledger)

    assert pg.one("SELECT venue FROM order_events")[0] == "simulator", (
        "a row copied without the column kept NULL after it was added")
    assert not m.status()["dropped_columns"]


# ============================================================ 100: drop count
def test_the_queue_drop_count_reset_to_zero_on_restart(tmp_path, monkeypatch):
    monkeypatch.setattr("tbot.storage.postgres.MAX_QUEUE_ROWS", 10)
    m = _mirror(tmp_path)
    for i in range(25):
        m.write("rejection", {"as_of": f"{i}", "rule_code": "R3",
                              "recorded_at": "x"})
    lost = m.status()["dropped"]
    assert lost == 15

    assert _mirror(tmp_path).status()["dropped"] == lost, (
        "the loss the docstring says is never absorbed was absorbed by a restart")


# ======================================================= 146: a stage, bounded
def test_a_slow_postgres_held_the_mirror_stage_for_minutes_per_statement_bound(
        ledger, tmp_path, monkeypatch):
    """Live 08:12-08:17: 332 s in the post-tick mirror stage with every
    statement inside its own 10 s bound. The schema statement count moves as
    tables are added (50 today, up from 42 when this test was written -- see
    `signal_reading_hold`/`reading_prior_verdict`,
    DESIGN-learning-speedup-2026-09-27.md); at 3 s each that is 150 s, none of
    them cut, and it takes more 12 s-budgeted stages to drain."""
    clock = {"t": 0.0}
    pg = SqlitePg(tmp_path / "pg.sqlite3", clock=clock, per_statement_s=3.0)
    _dial(monkeypatch, pg)
    _trade(ledger, OCC[0], 1)
    m = _mirror(tmp_path)
    m.stage_clock = lambda: clock["t"]            # the stage is timed on it
    m.apply_schema(_full_schema())                 # remembered, as at boot
    m.close()                                      # and the link drops

    start = clock["t"]
    m.mirror_local(ledger)
    spent = clock["t"] - start
    bound = getattr(m, "stage_budget_s", 0.0) + m.statement_timeout_s
    assert spent <= bound, (
        f"one mirror stage held the loop {spent:.0f}s")

    # And it makes progress rather than restarting the same work every cycle.
    # 50 statements at 4 per 12s-budgeted stage need 13 stages to drain the
    # schema alone before any row can mirror; 30 is a margin over that, not a
    # tuned exact count, so the next added table does not retune this by hand.
    for _ in range(30):
        m.mirror_local(ledger)
    assert pg.one("SELECT count(*) FROM fill")[0] == 1, (
        "a bounded stage must still get the trade record across")


def test_a_healthy_mirror_does_everything_inside_one_stage(
        ledger, tmp_path, monkeypatch):
    """Requirement zero: the measured live statements take 0.05-0.17 s."""
    clock = {"t": 0.0}
    pg = SqlitePg(tmp_path / "pg.sqlite3", clock=clock, per_statement_s=0.17)
    _dial(monkeypatch, pg)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path)
    m.stage_clock = lambda: clock["t"]            # the stage is timed on it
    m.apply_schema(_full_schema())
    m.close()
    m.mirror_local(ledger)
    assert pg.one("SELECT count(*) FROM fill")[0] == 3
    assert m.status()["behind_rows"] == 0
    assert m.status()["stage_overruns"] == 0, "a healthy mirror was deferred"
    assert m.last_error is None, m.last_error


def test_two_new_tables_pushed_a_healthy_reconnect_past_its_stage_budget(
        ledger, tmp_path, monkeypatch):
    """19 Oct 2026: CADENCE-GUARD added `host_gap` and MACD-RSI added `macd_rsi_bar`.
    Each branch alone took 11.73 s of the 12.0 s stage after a reconnect at the slowest
    measured statement (0.17 s); together they took 12.07 s, so a healthy mirror was
    deferred to the next cycle. The schema had grown from the 43 statements the budget
    was sized for to about 100. This test keeps at least 1.0 s of room (about six more
    statements) so the next table is a deliberate decision and not a surprise at merge.

    The budget itself (``STAGE_BUDGET_S``) has moved since: 15 s after 19 Oct's widening,
    17 s after 8 Nov 2026's (two more sibling tables ran the 15 s budget's room down to
    0.72 s), 19 s after 9 Nov 2026's OPERATOR-MANUAL-CLOSE (two more tables ran the 17 s
    budget's room down to 0.68 s -- see its own docstring in ``storage/postgres.py`` for
    the exact numbers). This test reads ``m.stage_budget_s`` live, so it keeps checking
    the 1.0 s floor against whatever the current constant is, not a number frozen at
    19 Oct."""
    clock = {"t": 0.0}
    pg = SqlitePg(tmp_path / "pg.sqlite3", clock=clock, per_statement_s=0.17)
    _dial(monkeypatch, pg)
    for i in range(3):
        _trade(ledger, OCC[i], i)
    m = _mirror(tmp_path)
    m.stage_clock = lambda: clock["t"]
    m.apply_schema(_full_schema())
    m.close()
    started = clock["t"]
    m.mirror_local(ledger)
    spent = clock["t"] - started
    assert m.status()["stage_overruns"] == 0, "a healthy reconnect was deferred"
    assert m.stage_budget_s - spent >= 1.0, (
        f"a healthy reconnect used {spent:.2f} s of the {m.stage_budget_s:.1f} s stage: "
        "less than 1.0 s of room is left for the next table")


# ================================================ the boot path, not a new raise
def test_a_queue_file_that_cannot_take_the_new_tables_does_not_stop_the_boot(
        tmp_path):
    """`PostgresMirror(...)` runs in `app.build`, before the loop, under
    launchd. The fingerprint, dead-letter and drop-count tables are new; on a
    queue file that cannot be written (a full disk; here a read-only file) the
    constructor must still return, or every start is a traceback relaunched
    every 30 s. Queued rows must still read."""
    import os

    q = tmp_path / "q.db"
    first = PostgresMirror(dsn=UNREACHABLE, queue_path=q)
    first.write("rejection", {"as_of": "a", "rule_code": "R3",
                              "recorded_at": "b"})
    with sqlite3.connect(q) as db:                 # an older build's file
        for t in ("mirror_sent", "dead_letter", "mirror_meta"):
            db.execute(f"DROP TABLE {t}")
    os.chmod(q, 0o444)
    try:
        m = PostgresMirror(dsn=UNREACHABLE, queue_path=q)
        assert m.pending() == 1
        s = m.status()
        assert s["dropped"] == 0 and s["dead_letter"] == 0
    finally:
        os.chmod(q, 0o644)
