"""The pre-market call never trades, sizes or blocks -- and is stored like a ledger.

Build group PM-A, DESIGN-premarket-predictor-2026-09-28 sections 6 and 8. These
tests are structural: they fail the build rather than asking anyone to remember.
Every test is named after the mistake it guards and was mutation-proven.
"""
from __future__ import annotations

import ast
import dataclasses
import pathlib
import subprocess
import sys
import threading

from _premarket_support import (
    MON,
    SESSION,
    SOURCE,
    SYMBOL,
    BarsRead,
    Providers,
    cluster,
    et,
    gap_quote,
    make_db,
    minute_series,
    put_row,
    recorder,
)

from tbot.compute import premarket as pm
from tbot.learning import premarket as lp
from tbot.storage import db as dbmod
from tbot.storage import premarket_call as store
from tbot.storage.db import write_lock
from tbot.storage.postgres import _IDENTITY, LEDGER_TABLES, PostgresMirror

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "tbot"
MINE = {"tbot.compute.premarket": SRC / "compute" / "premarket.py",
        "tbot.storage.premarket_call": SRC / "storage" / "premarket_call.py",
        "tbot.learning.premarket": SRC / "learning" / "premarket.py"}

FORBIDDEN_IMPORTS = (
    "tbot.broker", "tbot.risk", "tbot.paper_trading.risk", "tbot.engine", "tbot.money",
    "tbot.compute.decision", "tbot.compute.money_gate", "tbot.shadow_learning.compute.signal_desk",
    "tbot.learning.loop", "tbot.learning.calibration", "tbot.learning.promotion",
    "tbot.learning.earned", "tbot.learning.reading_prior",
    "tbot.learning.learned_rate", "tbot.learning.shadow", "tbot.llm", "tbot.agents",
)
ALLOWED_IMPORTERS = {"tbot.app", "tbot.web.api", "scripts/premarket_report.py",
                     *MINE}

# Vendored third-party code kept byte-identical to its upstream source
# (src/tbot/research/kronos_vendor/NOTICE.md: github.com/shiyu-coder/Kronos,
# commit 67b630e67f6a18c9e9be918d9b4337c960db1e9a, MIT, sha256-checked). Its
# own internal relative import (``model/__init__.py``'s ``from .kronos import
# ...``) is the correct, unmodified upstream style, not a boundary violation
# this scanner exists to catch -- the file is not edited to satisfy this
# scanner, which would break the byte-identical-to-upstream guarantee the
# vendoring depends on.
VENDORED_DIR = SRC / "research" / "kronos_vendor"


def _imports(path: pathlib.Path) -> set[str]:
    """Every module a file imports, including each name of a ``from`` import."""
    vendored = VENDORED_DIR in path.parents
    found: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level != 0:
                assert vendored, f"{path}: relative import"
                continue
            if node.module:
                found.add(node.module)
                found.update(f"{node.module}.{alias.name}" for alias in node.names)
    return found


def _under(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def test_the_premarket_predictor_imported_a_trading_module():
    # Forward: what its modules may import.
    for module, path in MINE.items():
        bad = sorted(name for name in _imports(path)
                     for prefix in FORBIDDEN_IMPORTS if _under(name, prefix))
        assert not bad, f"{module} imports a trading-path module: {bad}"

    # Backward: who may import its modules. Nothing on the trading path can read
    # what the predictor wrote.
    importers = []
    files = [(f"tbot.{p.relative_to(SRC).with_suffix('').as_posix().replace('/', '.')}", p)
             for p in SRC.rglob("*.py")]
    files += [(f"scripts/{p.name}", p) for p in (ROOT / "scripts").glob("*.py")]
    for label, path in files:
        label = label.removesuffix(".__init__")
        imports = _imports(path)
        if any(_under(i, m) for i in imports for m in MINE):
            importers.append(label)
    stray = sorted(set(importers) - ALLOWED_IMPORTERS)
    assert not stray, f"modules outside the allow-list import the predictor: {stray}"


def test_the_premarket_view_carried_a_field_a_trading_path_could_act_on():
    """Section 7.5: no price, size, limit, contract, armed, holds or admitted_for field."""
    from tbot.learning.reading_prior import tradeable_field_names

    classes = [obj for obj in vars(lp).values()
               if dataclasses.is_dataclass(obj) and obj.__module__ == lp.__name__]
    names = {c.__name__ for c in classes}
    assert {"PremarketView", "PremarketReport", "TodayView", "ClaimResult",
            "LookVerdict", "ProcessStats"} <= names
    for cls in classes:
        assert tradeable_field_names(cls) == (), (
            f"{cls.__name__} carries a field a trading path could act on")
        loose = {f.name for f in dataclasses.fields(cls)} & {"armed", "holds",
                                                            "admitted_for"}
        assert not loose, f"{cls.__name__}: {loose}"


def test_the_premarket_tag_joined_the_signal_desk_family():
    """Section 8.3: never on the signal desk, under any name, so `k_claims()` and
    every tag's z are unchanged. A name check alone is defeated by registering the
    rule under another name, so the callables and the desk's own imports are read
    too."""
    import importlib

    from tbot.learning.reading_prior import k_claims
    from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS
    from tbot.shadow_learning.research.lab_signals import SIGNALS

    assert not [n for n in (*SIGNALS, *LIVE_SIGNALS) if "premarket" in n.lower()]
    assert k_claims() == len(LIVE_SIGNALS)
    assert not any("premarket" in str(v).lower() for v in SIGNALS.values())

    # ...by another name: no registered generator IS, or lives in, a predictor module.
    predictor_objects = [
        obj for name in MINE
        for obj in vars(importlib.import_module(name)).values()
        if callable(obj) and getattr(obj, "__module__", None) == name]
    assert predictor_objects, "the predictor modules exposed nothing to compare"
    for name, fn in SIGNALS.items():
        assert getattr(fn, "__module__", None) not in MINE, (
            f"signal {name!r} is defined in a pre-market module")
        assert not any(fn is obj for obj in predictor_objects), (
            f"signal {name!r} is a pre-market function registered under another name")
    assert set(LIVE_SIGNALS) <= set(SIGNALS)

    # ...and the modules that build the desk do not import the predictor at all.
    for rel in ("shadow_learning/compute/signal_desk.py", "shadow_learning/research/lab_signals.py",
                "learning/reading_prior.py"):
        bad = sorted(name for name in _imports(SRC / rel)
                     for m in MINE if _under(name, m))
        assert not bad, f"{rel} imports the pre-market predictor: {bad}"


class _Witness:
    """The shared connection, recording every statement sent without the lock."""

    def __init__(self, conn):
        self._conn = conn
        self.unlocked: list[str] = []
        self.sent = 0

    def _check(self, sql):
        self.sent += 1
        if not write_lock()._is_owned():
            self.unlocked.append(" ".join(str(sql).split())[:70])

    def execute(self, sql, *args):
        self._check(sql)
        return self._conn.execute(sql, *args)

    def __getattr__(self, name):
        return getattr(self._conn, name)


def test_the_premarket_store_read_the_shared_connection_outside_the_write_lock(tmp_path):
    """Every reader and every writer of the table holds `write_lock()` (CC32, store side)."""
    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    w = _Witness(conn)
    store.get_row(w, MON, SYMBOL)
    store.rows_for(w, SYMBOL)
    store.rows_for(w, SYMBOL, rule_version=pm.RULE_VERSION)
    store.open_rows(w, SYMBOL, rule_version=pm.RULE_VERSION)
    store.gex_candidates(w, pm.GEX_SOURCE)
    tue = MON.replace(day=29)
    session = SESSION
    store.write_missed(w, market_date=tue, symbol=SYMBOL, rule_version=pm.RULE_VERSION,
                       params_json="{}", session_open=session.open,
                       session_close=session.close, at=et(9, 31), last_error=None)
    store.finalize_row(w, market_date=MON, symbol=SYMBOL, at=et(9, 31))
    store.note_grade_attempt(w, market_date=tue, symbol=SYMBOL,
                             next_grade_after=et(9, 51), why="x")
    store.write_grade(w, market_date=tue, symbol=SYMBOL, at=et(9, 50),
                      fields={"move": 0.0})
    store.write_exclusion(w, market_date=tue, symbol=SYMBOL, at=et(17, 0), reason="x")
    store.write_call(w, market_date=tue, symbol=SYMBOL, rule_version=pm.RULE_VERSION,
                     params_json="{}", session_open=session.open,
                     session_close=session.close, called_at=et(9, 25), lead_s=300.0,
                     final=True, fields={"call": "up", "reason": "follow_gap"})
    assert w.sent >= 11
    assert not w.unlocked, f"read/wrote the shared connection unlocked: {w.unlocked}"

    # ...and through the report and the view, which the API route will call.
    w2 = _Witness(conn)
    lp.build_report(w2)
    lp.build_view(w2, et(10, 0))
    lp.boot_line(w2, et(10, 0))
    recorder(w2, Providers(quote=gap_quote())).run(et(9, 25))
    assert w2.sent and not w2.unlocked, w2.unlocked


def test_the_premarket_recorder_wrote_outside_its_own_table(tmp_path):
    """Section 8.6: across a full simulated morning, only `premarket_call` changes."""
    import sqlite3

    conn = make_db(tmp_path)
    writes: set[str] = set()

    def authorizer(action, arg1, _arg2, _db, _source):
        if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
            writes.add(arg1)
        return sqlite3.SQLITE_OK

    def before() -> dict[str, int]:
        return {t: conn.execute(f'SELECT COUNT(*) FROM "{t}"').fetchone()[0]
                for (t,) in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%'")}

    other = [cluster("recall", "Tesla recalls 500,000 vehicles over brake defect",
                     "sec_edgar", et(6, 0))]
    counts = before()
    conn.set_authorizer(authorizer)
    p = Providers(quote=gap_quote(gap=0.008), clusters=other,
                  bars=BarsRead(minute_series(SESSION), SOURCE))
    r = recorder(conn, p)
    for hh, mm in ((9, 20), (9, 25), (9, 26), (9, 30), (9, 46), (9, 52), (16, 1)):
        r.run(et(hh, mm))
    lp.build_view(conn, et(17, 0))
    lp.boot_line(conn, et(17, 0))
    conn.set_authorizer(None)

    assert "premarket_call" in writes, "the simulated morning wrote nothing at all"
    assert writes <= {"premarket_call", "sqlite_sequence"}, (
        f"the recorder wrote outside its own table: {sorted(writes)}")
    after = before()
    assert {t: n for t, n in after.items() if t != "premarket_call"} == {
        t: n for t, n in counts.items() if t != "premarket_call"}


def test_the_premarket_record_was_not_mirrored(tmp_path):
    """Section 6: six to nine weeks of mornings cannot be replayed from anywhere
    else, so the table is on the Postgres mirror like `exit_shadow`."""
    from tests.test_exit_shadow_was_not_mirrored import (
        FakePg,
        _columns_and_keys,
        _connected,
    )

    spec = next((s for s in LEDGER_TABLES if s.table == "premarket_call"), None)
    assert spec is not None, "premarket_call is not in LEDGER_TABLES"
    assert spec.key == "id"
    assert spec.refresh and spec.rewritten, (
        "a graded row is updated in place long after it was first written")
    assert _IDENTITY.get("premarket_call") == ("market_date", "symbol"), (
        "a fresh ledger reusing id 1 would overwrite the old mirror's row")

    conn = make_db(tmp_path)
    put_row(conn, MON, call="up", move=0.01)
    pg = FakePg(_columns_and_keys())
    m = _connected(tmp_path, pg)
    assert m.mirror_local(conn) > 0
    (row,) = pg.inserted["premarket_call"]
    assert row["market_date"] == MON.isoformat() and row["call"] == "up"
    assert row["result"] == "right" and row["graded"] == 1
    assert isinstance(m, PostgresMirror)


def test_a_new_table_bumped_the_schema_version(tmp_path):
    """Section 6 and F27: `premarket_call` is a `CREATE TABLE IF NOT EXISTS`, so
    there is no migration and no version to race for. `SCHEMA_VERSION` is unchanged,
    and the table exists after `migrate()` on a fresh store and on a v9 store."""
    # EA-2 later added v10 (`exit_shadow.bid_at_signal`, an added COLUMN, which is
    # a version); what this pins is that the premarket table needed none.
    assert dbmod.SCHEMA_VERSION >= 9
    import inspect
    assert "premarket_call" not in inspect.getsource(dbmod), (
        "a premarket migration was added")

    fresh = make_db(tmp_path / "fresh")
    tables = {r[0] for r in fresh.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "premarket_call" in tables
    assert fresh.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == dbmod.SCHEMA_VERSION

    # A store already at v9 that never had the table (the live ledger today).
    fresh.execute("DROP TABLE premarket_call")
    assert dbmod.migrate(fresh) == dbmod.SCHEMA_VERSION
    tables = {r[0] for r in fresh.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert "premarket_call" in tables
    assert fresh.execute("SELECT MAX(version) FROM schema_version").fetchone()[0] == dbmod.SCHEMA_VERSION
    # migrate() is idempotent on the new table too.
    put_row(fresh, MON, call="up", move=0.01)
    dbmod.migrate(fresh)
    assert store.get_row(fresh, MON, SYMBOL)["result"] == "right"


_SPY = r"""
import importlib, json, os, sys, threading

deps = json.loads(sys.argv[1])
mine = json.loads(sys.argv[2])
for name in deps:                       # everything the predictor depends on, first
    try:
        importlib.import_module(name)
    except ImportError:
        pass                            # `from x import name` spellings are not modules
already = [m for m in mine if m in sys.modules]
assert not already, "a dependency imports the predictor: %s" % already

from tbot.storage import db
from tbot.shadow_learning.research.lab_signals import SIGNALS

events = []
CODE = (".py", ".pyc", ".so", ".pyd")
WATCH = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.fork",
         "os.posix_spawn", "os.putenv", "os.unsetenv", "os.remove", "os.rename",
         "os.mkdir", "os.rmdir", "os.truncate", "shutil.", "sqlite3.connect",
         "ctypes.", "urllib.Request", "http.client.", "ftplib.", "smtplib.")


def hook(event, args):
    if event == "open":
        path = args[0]
        if not (isinstance(path, str) and path.endswith(CODE)):
            events.append(("open", str(path)))
    elif event.startswith(WATCH):
        events.append((event, ""))


class Spy(dict):
    def __getitem__(self, key):
        events.append(("environ", str(key)))
        return super().__getitem__(key)

    def get(self, key, default=None):
        events.append(("environ", str(key)))
        return super().get(key, default)

    def __contains__(self, key):
        events.append(("environ", str(key)))
        return super().__contains__(key)


os.environ = Spy(os.environ)
sys.addaudithook(hook)
before = (threading.active_count(), db.SCHEMA_VERSION, tuple(SIGNALS))
for name in mine:
    importlib.import_module(name)
after = (threading.active_count(), db.SCHEMA_VERSION, tuple(SIGNALS))
print(json.dumps({"same": before == after, "events": events}))
"""


def test_importing_the_premarket_modules_has_no_side_effects():
    """Requirement zero: with nothing calling it the bot behaves exactly as before.
    Importing the modules starts no thread, changes no schema version, adds no
    signal to the desk -- and opens no file, reads no environment variable, makes
    no connection, spawns no process and writes nothing. Every dependency is
    imported first, so what the audit hook sees is the predictor's own import."""
    import json

    deps = sorted({name for path in MINE.values() for name in _imports(path)
                   if not any(_under(name, m) for m in MINE)})
    done = subprocess.run(
        [sys.executable, "-c", _SPY, json.dumps(deps), json.dumps(sorted(MINE))],
        cwd=ROOT, capture_output=True, text=True, timeout=300,
        env={"PYTHONPATH": "src",           # relative: the repo path holds a ':'
             "PATH": "/usr/bin:/bin"})
    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout.strip().splitlines()[-1])
    assert seen["same"], "importing the predictor changed threads, schema or signals"
    assert seen["events"] == [], f"importing the predictor did I/O: {seen['events']}"
    assert threading.active_count() >= 1
