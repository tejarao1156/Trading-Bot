"""EX-D N2: `exit_shadow` existed on local disk and nowhere else.

CLAUDE.md §6: "Local disk is the primary store. Postgres is a mirror." --
which promises a restore can rebuild the record, not that any one table
happens to. `LEDGER_TABLES` (`storage/postgres.py`) is the list that promise
actually runs on, and until this fix `exit_shadow` was not on it: every
would-fire trend verdict, and the 30-row sample the `act` switch's own sample
floor depends on, lived on one Mac's disk and would not have survived losing
it.

These tests check the structural fact (the table is in the list, keyed and
flagged the way a written-once/resolved-later table needs to be) and the
behavioural one (a real row put through `mirror_local` actually reaches a
fake Postgres), the same two-level proof
`test_postgres_mirror_covers_the_trade_record.py` uses for the rest of the
ledger.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re

import pytest

from tbot.storage.db import connect, migrate
from tbot.storage.exit_shadow import record_exit_shadow_verdict
from tbot.storage.postgres import LEDGER_TABLES, PostgresMirror

VENUE = "webull"
OCC = "TSLA260918C00390000"
OPENED_AT = dt.datetime(2026, 9, 24, 14, 30, tzinfo=dt.UTC)
BAR_TS = dt.datetime(2026, 9, 24, 15, 31, tzinfo=dt.UTC)
SIGNAL_AT = dt.datetime(2026, 9, 24, 15, 31, 5, tzinfo=dt.UTC)

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"

_INSERT = re.compile(r'INSERT INTO "(?P<table>[^"]+)" \((?P<cols>.*?)\) VALUES ',
                     re.S)


# ------------------------------------------------------------------ fixtures
@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "t.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _spec(table: str):
    for spec in LEDGER_TABLES:
        if spec.table == table:
            return spec
    return None


# --------------------------------------------------------------- structural
def test_exit_shadow_is_on_the_mirror_list(ledger):
    spec = _spec("exit_shadow")
    assert spec is not None, (
        "exit_shadow is not in LEDGER_TABLES -- it lives on local disk only "
        "and a lost ~/.trading-bot loses every shadow verdict and the act "
        "gate's own sample count")
    assert spec.key == "id"
    assert spec.refresh, (
        "resolve_exit_shadow_verdict updates a row in place long after it "
        "was first written; without refresh=True the mirror's DO NOTHING "
        "insert would never carry the resolution over")
    assert spec.rewritten, (
        "a resolution lands well after the tail's cursor has passed the "
        "row's rowid; without rewritten=True _sweep never looks at it again "
        "and the mirror keeps the row unresolved forever")


# --------------------------------------------------------- a fake Postgres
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
    """The two probes and an INSERT sink, strict about columns and keys --
    the same shape `test_postgres_mirror_covers_the_trade_record.py` uses,
    trimmed to what exercising one table needs."""

    closed = False

    def __init__(self, tables: dict[str, tuple[set[str], set[str]]]):
        self.tables = tables
        self.inserted: dict[str, list[dict]] = {}

    def cursor(self):
        return _Cursor(self)

    def close(self):
        self.closed = True

    def execute(self, sql, params=None):
        if "information_schema.columns" in sql:
            return [(t, c) for t, (cols, _u) in self.tables.items() for c in cols]
        if "pg_index" in sql:
            return [(t, c) for t, (_c, uniq) in self.tables.items() for c in uniq]
        if sql.strip().upper().startswith("ALTER TABLE"):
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
        params = list(params or [])
        rows = [dict(zip(cols, params[i:i + len(cols)], strict=True))
                for i in range(0, len(params), len(cols))]
        self.inserted.setdefault(table, []).extend(rows)
        return []


def _columns_and_keys() -> dict[str, tuple[set[str], set[str]]]:
    """Every table's columns and single-column unique keys, read from the
    real schema.sql -- so this fake tracks the schema exactly, `exit_shadow`
    included, without hand-maintaining a second copy of its column list."""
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


def _connected(tmp_path, pg) -> PostgresMirror:
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    m._conn = pg
    return m


# -------------------------------------------------------------- behavioural
def test_a_shadow_verdict_actually_reaches_the_mirror(ledger, tmp_path):
    record_exit_shadow_verdict(
        ledger, venue=VENUE, occ_symbol=OCC, opened_at=OPENED_AT,
        rule="TR-DON(10)", bar_ts=BAR_TS, signal_at=SIGNAL_AT, avg_cost=1.5,
        qty=1)

    pg = FakePg(_columns_and_keys())
    m = _connected(tmp_path, pg)
    copied = m.mirror_local(ledger)

    assert copied > 0
    rows = pg.inserted.get("exit_shadow")
    assert rows, "exit_shadow reached the local ledger and not the mirror"
    assert rows[0]["occ_symbol"] == OCC
    assert rows[0]["rule"] == "TR-DON(10)"
    assert rows[0]["resolved"] == 0
