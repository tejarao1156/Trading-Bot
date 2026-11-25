"""The read-only door onto the rule loop's database (``tbot.learning.rule_loop_door``), after D12 (fix round, 25 Nov 2026).

LEARNING-LOOP T3.6 (17 Nov 2026) built the door for the dashboard's Apply gate. D12 (25 Nov 2026) removed the model layer and,
with it, the Apply route, its resolver and ``tests/test_long_term_apply_gate.py``. The door STAYS: ``config_sync --set`` still
calls ``check_approved_promotion`` to print its notice for a ``long_term_*`` or ``*_mode`` row. The deleted file held about
thirty cases of the door's own behaviour beside the Apply parts; the review of D12 found that deleting it left the door
untested (a mutant that opens the file for writing, or drops ``PRAGMA query_only``, survived every remaining test). These are
those cases, kept, without the Apply route, the resolver or the dismiss branch, which no longer exist. The names are the old
names, so the CLAUDE.md entries that cite them stay true.

The loop database here is built to the contract by ``tests/rule_loop_fixture.py``.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import pathlib
import sqlite3
import subprocess
import sys

import pytest

from tbot.learning import rule_loop_door
from tbot.learning.rule_loop_door import DB_NAME as DOOR_DB_NAME
from tbot.learning.rule_loop_door import PromotionCheck, check_approved_promotion
from tests.rule_loop_fixture import DB_NAME, make_loop_db

KEY = "long_term_stop_fraction"
SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


@pytest.fixture()
def loop_dir(tmp_path):
    """A directory that holds the loop database (or does not, per test)."""
    path = tmp_path / "data"
    path.mkdir()
    return path


def _refused(out, *needles, unreadable=None):
    assert isinstance(out, PromotionCheck), out
    assert out.ok is False, out
    for needle in needles:
        assert needle in out.reason, (needle, out.reason)
    if unreadable is not None:
        assert out.unreadable is unreadable, out
    return out


def test_the_door_and_the_fixture_name_the_same_file():
    assert DOOR_DB_NAME == DB_NAME == "rule_loop.sqlite3"


# ----------------------------------------------------------------------- the door lets it through
def test_an_approved_matching_complete_row_lets_apply_through(loop_dir):
    make_loop_db(loop_dir)
    out = check_approved_promotion(loop_dir, KEY, 0.25)
    assert out.ok is True and out.unreadable is False, out
    assert "approved promotion" in out.reason and KEY in out.reason and "run-1" in out.reason


def test_the_gate_took_an_integer_value_for_an_equal_float(loop_dir):
    """JSON `5` and a proposal `5.0` are the same number; the door compares numbers, not text."""
    make_loop_db(loop_dir, key="long_term_target_dte", value=5)
    assert check_approved_promotion(loop_dir, "long_term_target_dte", 5.0).ok is True


# ------------------------------------------------------------------- each way the door must refuse
def test_apply_worked_with_no_loop_database(loop_dir):
    out = check_approved_promotion(loop_dir, KEY, 0.25)
    _refused(out, "rule loop", "does not exist")
    assert not (loop_dir / DB_NAME).exists(), "the door must never create the loop database"


@pytest.mark.parametrize("data_dir", [None, "", "   "])
def test_apply_worked_with_no_data_dir_in_the_configuration(data_dir):
    _refused(check_approved_promotion(data_dir, KEY, 0.25), "data_dir")


def test_apply_worked_with_an_unapproved_row(loop_dir):
    make_loop_db(loop_dir, approved=0)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "approved")


def test_apply_worked_with_a_matching_key_but_another_value(loop_dir):
    make_loop_db(loop_dir, value=0.30)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "another value", "0.3")


def test_apply_worked_with_an_approved_row_for_another_key(loop_dir):
    make_loop_db(loop_dir, key="long_term_take_profit_fraction", value=0.25)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "approved", KEY)


def test_apply_worked_with_no_promotion_row_at_all(loop_dir):
    make_loop_db(loop_dir, key=None)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "approved")


@pytest.mark.parametrize("status", ["running", "failed", None])
def test_apply_worked_with_an_incomplete_run(loop_dir, status):
    """The run that produced the pass is `running`, `failed`, or missing: its rows cannot be trusted (the contract's
    `run.status = 'complete'` condition)."""
    make_loop_db(loop_dir, run_status=status)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "run")


def test_apply_worked_on_a_wrong_schema_loop_database(loop_dir):
    make_loop_db(loop_dir, schema_version="2")
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "schema", unreadable=True)


def test_apply_worked_on_a_loop_database_with_no_schema_version(loop_dir):
    make_loop_db(loop_dir, schema_version=None)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "schema", unreadable=True)


def test_apply_worked_on_an_unreadable_loop_file(loop_dir):
    (loop_dir / DB_NAME).write_bytes(b"this is not a sqlite database at all" * 100)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "rule loop", "could not be read", unreadable=True)


def test_apply_worked_on_a_sqlite_file_that_is_not_a_loop_database(loop_dir):
    other = sqlite3.connect(loop_dir / DB_NAME)
    other.execute("CREATE TABLE something_else (a INTEGER)")
    other.commit()
    other.close()
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "rule loop")


def test_apply_worked_with_a_locked_loop_database(loop_dir):
    """The nightly run holds the file open for writing. The door waits half a second, then refuses and says why; it never
    waits it out and never reads around the lock."""
    path = make_loop_db(loop_dir)
    holder = sqlite3.connect(path, isolation_level=None)
    holder.execute("BEGIN EXCLUSIVE")
    try:
        out = check_approved_promotion(loop_dir, KEY, 0.25)
    finally:
        holder.execute("ROLLBACK")
        holder.close()
    # the lock-specific sentence ("... the nightly run may be writing it. Try again in a few minutes"), not just the word "locked"
    # that the generic could-not-be-read text also carries
    _refused(out, "rule loop", "is locked", "nightly run may be writing it", "Try again", unreadable=True)


def test_a_boolean_true_in_the_loop_row_was_read_as_the_number_one(loop_dir):
    """Python says `True == 1.0`. A rule that named `true` for a number-valued key must not pass for the value `1.0`."""
    make_loop_db(loop_dir, key="long_term_target_dte", value_json="true")
    _refused(check_approved_promotion(loop_dir, "long_term_target_dte", 1.0))


def test_an_unparseable_value_in_the_loop_row_was_read_as_a_match(loop_dir):
    make_loop_db(loop_dir, value_json="not json {")
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "approved")


def test_one_good_row_among_bad_ones_is_enough_and_a_bad_one_never_lets_a_match_through(loop_dir):
    """Two promotion rows for the key: an approved one with another value, and an unapproved one with the right value.
    Neither passes. (An approved right-value row would.)"""
    path = make_loop_db(loop_dir, value=0.30)
    conn = sqlite3.connect(path)
    conn.execute(
        "INSERT INTO promotion(rule_id, version, rule_hash, paper_setting_key, "
        "paper_setting_value_json, s6_passed_at, run_id, approved) "
        "VALUES ('other', 1, 'rh', ?, '0.25', 'x', 'run-1', 0)", (KEY,))
    conn.commit()
    conn.close()
    _refused(check_approved_promotion(loop_dir, KEY, 0.25))


# ------------------------------------------------------- how the file is opened
def test_the_gate_opened_the_loop_database_for_writing_or_made_it(loop_dir):
    """The door reads the file and nothing else: the bytes are the same afterwards and no journal or other file appears
    beside it."""
    path = make_loop_db(loop_dir)
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    names_before = sorted(p.name for p in loop_dir.iterdir())
    assert check_approved_promotion(loop_dir, KEY, 0.25).ok is True
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert sorted(p.name for p in loop_dir.iterdir()) == names_before


def test_the_gate_opens_the_file_read_only_with_the_short_wait(loop_dir, monkeypatch):
    make_loop_db(loop_dir)
    seen = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        seen.append((database, kwargs))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    check_approved_promotion(loop_dir, KEY, 0.25)
    loop_calls = [(d, k) for d, k in seen if DB_NAME in str(d)]
    assert len(loop_calls) == 1, seen
    uri, kwargs = loop_calls[0]
    assert uri.startswith("file:") and uri.endswith("?mode=ro"), uri
    assert kwargs.get("uri") is True
    assert kwargs.get("timeout") == 0.5


def test_the_gate_read_the_loop_database_without_query_only(loop_dir, monkeypatch):
    """Finding F5 of the first review: a source-text test found `query_only` in the door's docstring, so removing `PRAGMA
    query_only=ON` survived it. This one asks the connection itself: the pragma is read back on the very connection the door
    answers from."""
    make_loop_db(loop_dir)
    seen = []
    real = rule_loop_door._answer

    def spy(conn, key, value):
        seen.append(conn.execute("PRAGMA query_only").fetchone()[0])
        return real(conn, key, value)

    monkeypatch.setattr(rule_loop_door, "_answer", spy)
    assert check_approved_promotion(loop_dir, KEY, 0.25).ok is True
    assert seen == [1], seen


def test_the_door_source_sets_query_only_in_code_and_not_only_in_its_docstring():
    tree = ast.parse((SRC / "learning" / "rule_loop_door.py").read_text())
    constants = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
    assert "PRAGMA query_only=ON" in constants


# ------------------------------------------------ what the door does with a hostile value
def test_a_deeply_nested_value_in_the_loop_row_raised_out_of_the_gate(loop_dir):
    """Finding F7: `json.loads` raises `RecursionError` on a deeply nested array, and the door caught only `TypeError` and
    `ValueError`, so the error left the door."""
    make_loop_db(loop_dir, value_json="[" * 200_000 + "]" * 200_000)
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "approved")


class _MetaFails:
    """A connection that answers the pragma and fails the first read, as a file with a hot journal does (SQLite cannot open
    the journal read-only and says so on the first query)."""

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
def test_a_hot_journal_read_as_not_a_loop_database(loop_dir, monkeypatch, message):
    """Finding F8: only `no such table: meta` means "not a loop database". Any other OperationalError means the file could
    not be read, and says so."""
    make_loop_db(loop_dir)
    real = sqlite3.connect
    monkeypatch.setattr(
        rule_loop_door.sqlite3, "connect",
        lambda database, *a, **k: _MetaFails(real(database, *a, **k), message)
        if DB_NAME in str(database) else real(database, *a, **k))
    out = _refused(check_approved_promotion(loop_dir, KEY, 0.25), "could not be read", message, unreadable=True)
    assert "not a rule loop database" not in out.reason


def test_a_missing_meta_table_is_still_said_to_be_no_loop_database(loop_dir):
    other = sqlite3.connect(loop_dir / DB_NAME)
    other.execute("CREATE TABLE something_else (a INTEGER)")
    other.commit()
    other.close()
    _refused(check_approved_promotion(loop_dir, KEY, 0.25), "not a rule loop database", "no meta table")


def test_the_door_docstring_said_it_never_creates_a_file_that_a_wal_file_may_get():
    """Finding F9: `mode=ro` never creates the database file itself. On a write-ahead-log file SQLite may create the -shm and
    -wal files beside it. The docstring says both."""
    flat = " ".join(rule_loop_door.__doc__.split())
    assert "never creates the database file" in flat
    assert "-shm" in flat and "-wal" in flat


def test_the_door_docstring_named_a_gate_that_no_longer_exists():
    """D12 (25 Nov 2026): the Apply gate, its resolver and the Apply route went with the model layer. A docstring that still
    describes them sends a reader to code that is not there. The door's one reader is `config_sync --set`."""
    flat = " ".join(rule_loop_door.__doc__.split())
    for gone in ("resolve_proposal", "long_term_proposal_resolution", "tbot.llm", "Apply route", "run_now_inputs"):
        assert gone not in flat, gone
    assert "config_sync" in flat


# ------------------------------------------------------- the module boundary
def _imports(path):
    out = []
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            out.extend(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            out.append(node.module)
    return out


def test_the_gate_imported_the_rules_package_config_sync_or_the_order_path():
    forbidden = ("tbot.shadow_learning.rules", "tbot.storage.config_sync", "tbot.engine",
                 "tbot.risk", "tbot.broker", "tbot.paper_trading", "tbot.app")
    path = SRC / "learning" / "rule_loop_door.py"
    offenders = [m for m in _imports(path) if any(m == f or m.startswith(f + ".") for f in forbidden)]
    assert not offenders, offenders


def test_the_boundary_text_matched_what_the_module_loads():
    """Finding N1 of the first review: the docstring must say what the module loads. A fresh interpreter says. Since D12 the
    door is the only thing imported (the resolver that loaded the risk layer through `tier_promotion` is gone), so none of the
    order path, the settings writer, the rules package or the app is loaded by it."""
    # The path is put on `sys.path` by the child itself, not through PYTHONPATH: this repository's main checkout has "https:"
    # in its path and PYTHONPATH splits at the colon.
    code = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(SRC.parent)!r})\n"
        "import tbot.learning.rule_loop_door\n"
        "names = ['tbot.risk', 'tbot.broker.base', 'tbot.engine', 'tbot.paper_trading.risk',\n"
        "         'tbot.storage.config_sync', 'tbot.shadow_learning.rules', 'tbot.app']\n"
        "print(json.dumps({n: n in sys.modules for n in names}))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         env=dict(os.environ), check=True).stdout
    loaded = json.loads(out.strip().splitlines()[-1])
    assert not any(loaded.values()), loaded


def test_a_line_ran_past_100_characters_in_the_door():
    """Finding N7: two earlier edits lost a line break and left a 178-character line in the door."""
    for number, line in enumerate((SRC / "learning" / "rule_loop_door.py").read_text().splitlines(), 1):
        assert len(line) <= 100, (number, len(line))


def test_the_door_uses_plain_sqlite_and_the_standard_library_only():
    allowed_roots = {"__future__", "dataclasses", "json", "math", "pathlib", "sqlite3", "typing", "collections", "logging"}
    path = SRC / "learning" / "rule_loop_door.py"
    roots = {m.split(".")[0] for m in _imports(path)}
    assert roots <= allowed_roots, roots - allowed_roots
