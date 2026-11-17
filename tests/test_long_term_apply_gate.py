"""LEARNING-LOOP T3.6, the Apply gate (CONTRACT-wave3 section 2; plan section 4 T3.6; review
register R3a-F6).

Before 17 Nov 2026 a human click on Apply was the only check between a ``long_term`` parameter
proposal and a live settings row. P5 (accepted as recommended, 17 Nov 2026 about 00:24 ET) puts
one more in the way: Apply refuses unless the nightly loop's database holds an APPROVED,
complete-run promotion row whose setting is exactly the proposal's key and value. Each test is
named after the mistake it prevents. Dismiss is never gated.

The loop database here is built to the contract by ``tests/rule_loop_fixture.py``; the real
writer is the nightly runner (``tbot.shadow_learning.rules.research.loop_db``), whose own tests
hold its tables and columns (``tests/test_rule_loop_db.py``).
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import pathlib
import sqlite3

import pytest

from tbot.learning import long_term_proposal_resolution as ltpr
from tbot.learning import parameter_tuner as pt
from tbot.learning import tier_promotion
from tbot.market_calendar import ET
from tbot.storage.config_sync import AppliedRow
from tbot.storage.db import connect, migrate
from tests.rule_loop_fixture import DB_NAME, make_loop_db

BASE = dt.datetime(2026, 11, 2, 16, 10, tzinfo=ET)
KEY = "long_term_stop_fraction"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


@pytest.fixture()
def ledger(tmp_path):
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture()
def loop_dir(tmp_path):
    """A directory that holds the loop database (or does not, per test)."""
    path = tmp_path / "data"
    path.mkdir()
    return path


def _propose(conn, key=KEY, *, current=0.20, proposed=0.25):
    pt.record_proposal(conn, pt.Proposal(strategy="long_term", key=key, current_value=current,
                                         proposed_value=proposed, measured_target=0.35,
                                         independent_n=24), now=BASE)


def _config(loop_dir, **extra):
    return {KEY: 0.20, "data_dir": str(loop_dir), **extra}


class _Recorder:
    """An ``apply_row`` that records whether it was called."""

    def __init__(self, written=True):
        self.calls = []
        self.written = written

    def __call__(self, key, value, note):
        self.calls.append((key, value))
        return AppliedRow(self.written, ())


def _apply(ledger, config, apply_row):
    return ltpr.resolve_proposal(ledger, KEY, "apply", config=config, apply_row=apply_row,
                                 now=BASE)


def _assert_refused_and_untouched(ledger, out, apply_row, *needles):
    assert isinstance(out, ltpr.Refused), out
    for needle in needles:
        assert needle in out.reason, (needle, out.reason)
    assert apply_row.calls == [], "a refused Apply must never reach the settings write"
    assert ltpr.resolution_for(ledger, "long_term", KEY, 0.25) is None
    assert tier_promotion.current_parameter_version(ledger, "long_term")[0] == 1, (
        "a refused Apply must never bump the parameter version (a fresh ledger starts at 1)")


# ----------------------------------------------------------------------- the gate lets it through
def test_an_approved_matching_complete_row_lets_apply_through(ledger, loop_dir):
    make_loop_db(loop_dir)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    assert isinstance(out, ltpr.Resolved) and out.outcome == "applied"
    assert rec.calls == [(KEY, 0.25)]


def test_the_gate_took_an_integer_value_for_an_equal_float(ledger, loop_dir):
    """JSON `5` and a proposal `5.0` are the same number; the gate compares numbers, not text."""
    make_loop_db(loop_dir, key="long_term_target_dte", value=5)
    _propose(ledger, "long_term_target_dte", current=28.0, proposed=5.0)
    rec = _Recorder()
    out = ltpr.resolve_proposal(
        ledger, "long_term_target_dte", "apply",
        config={"long_term_target_dte": 28.0, "data_dir": str(loop_dir)}, apply_row=rec, now=BASE)
    assert isinstance(out, ltpr.Resolved), out


# ------------------------------------------------------------------- each way Apply must refuse
def test_apply_worked_with_no_loop_database(ledger, loop_dir):
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "rule loop", "does not exist")
    assert not (loop_dir / DB_NAME).exists(), "the gate must never create the loop database"


def test_apply_worked_with_no_data_dir_in_the_configuration(ledger):
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, {KEY: 0.20}, rec)
    _assert_refused_and_untouched(ledger, out, rec, "data_dir")


def test_apply_worked_with_an_unapproved_row(ledger, loop_dir):
    make_loop_db(loop_dir, approved=0)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "approved")


def test_apply_worked_with_a_matching_key_but_another_value(ledger, loop_dir):
    make_loop_db(loop_dir, value=0.30)
    _propose(ledger, proposed=0.25)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "another value", "0.3")


def test_apply_worked_with_an_approved_row_for_another_key(ledger, loop_dir):
    make_loop_db(loop_dir, key="long_term_take_profit_fraction", value=0.25)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "approved", KEY)


def test_apply_worked_with_no_promotion_row_at_all(ledger, loop_dir):
    make_loop_db(loop_dir, key=None)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "approved")


@pytest.mark.parametrize("status", ["running", "failed", None])
def test_apply_worked_with_an_incomplete_run(ledger, loop_dir, status):
    """The run that produced the pass is `running`, `failed`, or missing: its rows cannot be
    trusted (the contract's `run.status = 'complete'` condition)."""
    make_loop_db(loop_dir, run_status=status)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "run")


def test_apply_worked_on_a_wrong_schema_loop_database(ledger, loop_dir):
    make_loop_db(loop_dir, schema_version="2")
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "schema")


def test_apply_worked_on_a_loop_database_with_no_schema_version(ledger, loop_dir):
    make_loop_db(loop_dir, schema_version=None)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "schema")


def test_apply_worked_on_an_unreadable_loop_file(ledger, loop_dir):
    (loop_dir / DB_NAME).write_bytes(b"this is not a sqlite database at all" * 100)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "rule loop", "could not be read")


def test_apply_worked_on_a_sqlite_file_that_is_not_a_loop_database(ledger, loop_dir):
    other = sqlite3.connect(loop_dir / DB_NAME)
    other.execute("CREATE TABLE something_else (a INTEGER)")
    other.commit()
    other.close()
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "rule loop")


def test_apply_worked_with_a_locked_loop_database(ledger, loop_dir):
    """The nightly run holds the file open for writing. The gate waits half a second, then
    refuses and says why; it never waits it out and never reads around the lock."""
    path = make_loop_db(loop_dir)
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        _propose(ledger)
        rec = _Recorder()
        out = _apply(ledger, _config(loop_dir), rec)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    _assert_refused_and_untouched(ledger, out, rec, "rule loop", "locked")


def test_a_boolean_true_in_the_loop_row_was_read_as_the_number_one(ledger, loop_dir):
    """Python says `True == 1.0`. A rule that named `true` for a number-valued key must not
    pass for the proposal `1.0`."""
    make_loop_db(loop_dir, key="long_term_target_dte", value_json="true")
    _propose(ledger, "long_term_target_dte", current=28.0, proposed=1.0)
    rec = _Recorder()
    out = ltpr.resolve_proposal(
        ledger, "long_term_target_dte", "apply",
        config={"long_term_target_dte": 28.0, "data_dir": str(loop_dir)}, apply_row=rec, now=BASE)
    assert isinstance(out, ltpr.Refused), out
    assert rec.calls == []


def test_an_unparseable_value_in_the_loop_row_was_read_as_a_match(ledger, loop_dir):
    make_loop_db(loop_dir, value_json="not json {")
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "approved")


def test_one_good_row_among_bad_ones_is_enough_and_a_bad_one_never_lets_a_match_through(
        ledger, loop_dir):
    """Two promotion rows for the key: an approved one with another value, and an unapproved
    one with the right value. Neither passes. (An approved right-value row would.)"""
    path = make_loop_db(loop_dir, value=0.30)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
        "paper_setting_value_json, s6_passed_at, run_id, approved) "
        "VALUES ('other', 1, 'rh', ?, '0.25', 'x', 'run-1', 0)", (KEY,))
    conn.commit()
    conn.close()
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    assert isinstance(out, ltpr.Refused), out
    assert rec.calls == []


# --------------------------------------------------------------- dismiss is never gated
@pytest.mark.parametrize("state", ["no file", "unapproved", "locked", "garbage"])
def test_dismiss_was_refused_by_the_gate(ledger, loop_dir, state):
    """Dismiss writes nothing to the settings table, so the gate has nothing to guard. A
    broken or absent loop database must not stop the operator from rejecting a proposal."""
    holder = None
    if state == "unapproved":
        make_loop_db(loop_dir, approved=0)
    elif state == "locked":
        holder = sqlite3.connect(make_loop_db(loop_dir), isolation_level=None)
        holder.execute("BEGIN EXCLUSIVE")
    elif state == "garbage":
        (loop_dir / DB_NAME).write_bytes(b"garbage" * 200)
    _propose(ledger)
    try:
        out = ltpr.resolve_proposal(ledger, KEY, "dismiss", config=_config(loop_dir),
                                    apply_row=_Recorder(), now=BASE)
    finally:
        if holder is not None:
            holder.execute("ROLLBACK")
            holder.close()
    assert isinstance(out, ltpr.Resolved) and out.outcome == "dismissed", out


# ------------------------------------------------------------- the switch
def test_the_gate_applied_when_its_switch_was_off(ledger, loop_dir):
    """`rule_promotion_gate_enabled` False: the gate does not apply (the restriction is
    lifted). Apply then behaves exactly as it did before 17 Nov 2026."""
    _propose(ledger)                                       # no loop database at all
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir, rule_promotion_gate_enabled=False), rec)
    assert isinstance(out, ltpr.Resolved) and out.outcome == "applied"
    assert rec.calls == [(KEY, 0.25)]


@pytest.mark.parametrize("odd", [True, None, 0, "false", "False", 1])
def test_only_a_literal_false_lifts_the_gate(ledger, loop_dir, odd):
    """A `0`, a string or a missing value is not the operator turning the gate off: it stays
    on. Fail closed."""
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir, rule_promotion_gate_enabled=odd), rec)
    assert isinstance(out, ltpr.Refused), (odd, out)


def test_the_gate_was_off_when_the_switch_was_missing_from_the_configuration(ledger, loop_dir):
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)       # no switch key at all
    assert isinstance(out, ltpr.Refused)


def test_a_lifted_gate_says_so_in_the_log(ledger, loop_dir, caplog):
    _propose(ledger)
    with caplog.at_level("WARNING"):
        _apply(ledger, _config(loop_dir, rule_promotion_gate_enabled=False), _Recorder())
    assert any("rule_promotion_gate_enabled" in r.getMessage() for r in caplog.records)


# ------------------------------------------------------- how the file is opened
def test_the_gate_opened_the_loop_database_for_writing_or_made_it(ledger, loop_dir):
    """The gate reads the file and nothing else: the bytes are the same afterwards and no
    journal or other file appears beside it."""
    path = make_loop_db(loop_dir)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    names_before = sorted(p.name for p in loop_dir.iterdir())
    _propose(ledger)
    _apply(ledger, _config(loop_dir), _Recorder())
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in loop_dir.iterdir()) == names_before


def test_the_gate_opens_the_file_read_only_with_the_short_wait(ledger, loop_dir, monkeypatch):
    make_loop_db(loop_dir)
    _propose(ledger)
    seen = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        seen.append((database, kwargs))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    _apply(ledger, _config(loop_dir), _Recorder())
    loop_calls = [(d, k) for d, k in seen if DB_NAME in str(d)]
    assert len(loop_calls) == 1, seen
    uri, kwargs = loop_calls[0]
    assert uri.startswith("file:") and uri.endswith("?mode=ro"), uri
    assert kwargs.get("uri") is True
    assert kwargs.get("timeout") == 0.5


def test_the_loop_database_was_opened_inside_the_write_lock(ledger, loop_dir, monkeypatch):
    """Before and outside any write lock: a slow or locked loop file must never hold the
    ledger's own writer lock (the dashboard shares it)."""
    make_loop_db(loop_dir)
    _propose(ledger)
    state = {"held": False, "opened_while_held": []}

    class _Lock:
        def __enter__(self):
            state["held"] = True

        def __exit__(self, *exc):
            state["held"] = False
            return False

    monkeypatch.setattr(ltpr, "write_lock", lambda: _Lock())
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        if DB_NAME in str(database):
            state["opened_while_held"].append(state["held"])
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    out = _apply(ledger, _config(loop_dir), _Recorder())
    assert isinstance(out, ltpr.Resolved), out
    assert state["opened_while_held"] == [False]


def test_the_gate_read_the_loop_database_without_query_only(ledger, loop_dir, monkeypatch):
    """Finding F5: the old source-text test found `query_only` in the door's docstring, so
    removing `PRAGMA query_only=ON` survived it. This one asks the connection itself: the pragma
    is read back on the very connection the gate answers from."""
    from tbot.learning import rule_loop_door

    make_loop_db(loop_dir)
    _propose(ledger)
    seen = []
    real = rule_loop_door._answer

    def spy(conn, key, value):
        seen.append(conn.execute("PRAGMA query_only").fetchone()[0])
        return real(conn, key, value)

    monkeypatch.setattr(rule_loop_door, "_answer", spy)
    out = _apply(ledger, _config(loop_dir), _Recorder())
    assert isinstance(out, ltpr.Resolved), out
    assert seen == [1], seen


def test_the_door_source_sets_query_only_in_code_and_not_only_in_its_docstring():
    tree = ast.parse((SRC / "learning" / "rule_loop_door.py").read_text())
    constants = {n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert "PRAGMA query_only=ON" in constants


# ------------------------------------------------ what the door does with a hostile value
def test_a_deeply_nested_value_in_the_loop_row_raised_out_of_the_gate(ledger, loop_dir):
    """Finding F7: `json.loads` raises `RecursionError` on a deeply nested array, and the door
    caught only `TypeError` and `ValueError`, so the error left the gate and the route."""
    make_loop_db(loop_dir, value_json="[" * 200_000 + "]" * 200_000)
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "approved")


class _MetaFails:
    """A connection that answers the pragma and fails the first read, as a file with a hot
    journal does (SQLite cannot open the journal read-only and says so on the first query)."""

    def __init__(self, real, message):
        self._real, self._message = real, message

    def execute(self, sql, *args):
        if "FROM meta" in sql:
            raise sqlite3.OperationalError(self._message)
        return self._real.execute(sql, *args)

    def close(self):
        self._real.close()


@pytest.mark.parametrize("message", ["unable to open database file", "disk I/O error",
                                     "attempt to write a readonly database"])
def test_a_hot_journal_read_as_not_a_loop_database(ledger, loop_dir, monkeypatch, message):
    """Finding F8: only `no such table: meta` means "not a loop database". Any other
    OperationalError means the file could not be read, and says so."""
    from tbot.learning import rule_loop_door

    make_loop_db(loop_dir)
    _propose(ledger)
    real = sqlite3.connect
    monkeypatch.setattr(
        rule_loop_door.sqlite3, "connect",
        lambda database, *a, **k: _MetaFails(real(database, *a, **k), message)
        if DB_NAME in str(database) else real(database, *a, **k))
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "could not be read", message)
    assert "not a rule loop database" not in out.reason


def test_a_missing_meta_table_is_still_said_to_be_no_loop_database(ledger, loop_dir):
    other = sqlite3.connect(loop_dir / DB_NAME)
    other.execute("CREATE TABLE something_else (a INTEGER)")
    other.commit()
    other.close()
    _propose(ledger)
    rec = _Recorder()
    out = _apply(ledger, _config(loop_dir), rec)
    _assert_refused_and_untouched(ledger, out, rec, "not a rule loop database", "no meta table")


def test_the_door_docstring_said_it_never_creates_a_file_that_a_wal_file_may_get():
    """Finding F9: `mode=ro` never creates the database file itself. On a write-ahead-log file
    SQLite may create the -shm and -wal files beside it. The docstring says both."""
    from tbot.learning import rule_loop_door

    flat = " ".join(rule_loop_door.__doc__.split())
    assert "never creates the database file" in flat
    assert "-shm" in flat and "-wal" in flat


# ----------------------------------------------------- where the gate sits in the order
def test_the_gate_hid_the_staleness_refusal_behind_its_own(ledger, loop_dir):
    """A moved value still says `has moved`, with no loop database at all: the gate sits
    after the older checks, between the dismiss branch and `apply_row`, so it never masks the
    reason the operator needs first."""
    _propose(ledger)
    out = ltpr.resolve_proposal(ledger, KEY, "apply", config={KEY: 0.30, "data_dir": str(loop_dir)},
                                apply_row=_Recorder(), now=BASE)
    assert isinstance(out, ltpr.Refused) and "has moved" in out.reason, out


def test_a_refused_gate_leaves_the_proposal_live_for_a_later_apply(ledger, loop_dir):
    """Refused is not resolved: once the loop approves the setting, the same proposal applies."""
    _propose(ledger)
    first = _apply(ledger, _config(loop_dir), _Recorder())
    assert isinstance(first, ltpr.Refused)
    make_loop_db(loop_dir)                                  # the operator approved it since
    rec = _Recorder()
    second = _apply(ledger, _config(loop_dir), rec)
    assert isinstance(second, ltpr.Resolved) and rec.calls == [(KEY, 0.25)]


# ------------------------------------------------------- the module boundary
def _imports(path):
    out = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(node.module)
    return out


@pytest.mark.parametrize("module", ["long_term_proposal_resolution", "rule_loop_door"])
def test_the_gate_imported_the_rules_package_config_sync_or_the_order_path(module):
    forbidden = ("tbot.shadow_learning.rules", "tbot.storage.config_sync", "tbot.engine",
                 "tbot.risk", "tbot.broker", "tbot.paper_trading", "tbot.app")
    path = SRC / "learning" / f"{module}.py"
    offenders = [m for m in _imports(path)
                 if any(m == f or m.startswith(f + ".") for f in forbidden)]
    assert not offenders, offenders


def test_the_boundary_text_matched_what_the_module_loads():
    """Finding N1: CLAUDE.md and the module docstring say the gate imports none of the rules
    package, `config_sync` or the order path directly, but that through `tier_promotion` and
    `parameter_tuner` it LOADS the risk layer, `tbot.broker.base`, `tbot.engine` and
    `tbot.paper_trading.risk` for shared types. A fresh interpreter says whether that is so."""
    import json
    import os
    import subprocess
    import sys

    # The path is put on `sys.path` by the child itself, not through PYTHONPATH: this repository's
    # main checkout has "https:" in its path and PYTHONPATH splits at the colon.
    code = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(SRC.parent)!r})\n"
        "import tbot.learning.long_term_proposal_resolution\n"
        "names = ['tbot.risk', 'tbot.broker.base', 'tbot.engine', 'tbot.paper_trading.risk',\n"
        "         'tbot.storage.config_sync', 'tbot.shadow_learning.rules', 'tbot.app']\n"
        "print(json.dumps({n: n in sys.modules for n in names}))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env=dict(os.environ), check=True).stdout
    loaded = json.loads(out.strip().splitlines()[-1])
    for name in ("tbot.risk", "tbot.broker.base", "tbot.engine", "tbot.paper_trading.risk"):
        assert loaded[name] is True, (name, loaded)
    for name in ("tbot.storage.config_sync", "tbot.shadow_learning.rules", "tbot.app"):
        assert loaded[name] is False, (name, loaded)


def test_a_line_ran_past_100_characters_in_the_new_modules_and_the_switch_block():
    """Finding N7: two earlier edits lost a line break and left a 178-character line in the door
    and a 125-character comment line in `config.py`."""
    for name in ("rule_loop_door.py", "rule_loop_boot.py"):
        for number, line in enumerate((SRC / "learning" / name).read_text().splitlines(), 1):
            assert len(line) <= 100, (name, number, len(line))
    config = (SRC / "config.py").read_text()
    blocks = [
        config[config.index("# --- the nightly learning loop and the Apply gate"):
               config.index('"rule_promotion_gate_enabled": True,')],
        config[config.index("RULE_LOOP_PINNED: dict"):
               config.index("SHADOW_AUTO_PROMOTION_ROLLBACK: dict")],
    ]
    for block in blocks:
        for line in block.splitlines():
            assert len(line) <= 100, (len(line), line[:60])


def test_the_door_uses_plain_sqlite_and_the_standard_library_only():
    allowed_roots = {"__future__", "dataclasses", "json", "math", "pathlib", "sqlite3", "typing",
                     "collections", "logging"}
    path = SRC / "learning" / "rule_loop_door.py"
    roots = {m.split(".")[0] for m in _imports(path)}
    assert roots <= allowed_roots, roots - allowed_roots
