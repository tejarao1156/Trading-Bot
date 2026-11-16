"""``tbot.llm.run_now_inputs.RunNowDoor`` -- the sidecar's own read-only door onto
``run_now_request`` (RUN-NOW-TRIGGER, 15 Nov 2026). Mirrors ``param_council_inputs.
ProposalDoor``'s own discipline exactly: read-only by construction, no door `tbot.llm` has
ever had into the ledger may write to it.
"""
import ast
import datetime as dt
from pathlib import Path

import pytest

from tbot.llm.run_now_inputs import RunNowDoor
from tbot.storage.db import connect, migrate
from tbot.storage.run_now_request import insert_run_now_request

SRC = Path(__file__).resolve().parents[1] / "src" / "tbot" / "llm" / "run_now_inputs.py"


@pytest.fixture()
def ledger_path(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    return path


def test_latest_request_id_is_none_with_no_request(ledger_path):
    door = RunNowDoor(ledger_path)
    assert door.latest_request_id() is None


def test_latest_request_id_returns_the_real_value(ledger_path):
    conn = connect(ledger_path)
    row = insert_run_now_request(conn, requested_at=dt.datetime.now(dt.UTC), source="test")
    conn.commit()
    conn.close()

    door = RunNowDoor(ledger_path)
    assert door.latest_request_id() == row.id


def test_fails_open_on_a_missing_file(tmp_path):
    door = RunNowDoor(tmp_path / "does_not_exist.sqlite3")
    assert door.latest_request_id() is None


def test_fails_open_on_a_ledger_with_no_table(tmp_path):
    import sqlite3

    path = tmp_path / "t.sqlite3"
    sqlite3.connect(path).close()           # a real file, no schema at all
    door = RunNowDoor(path)
    assert door.latest_request_id() is None


def test_run_now_inputs_imports_only_stdlib():
    """Fast, local echo of test_model_layer_import_boundary.py: this module may never
    import tbot.storage/tbot.learning/tbot.config/tbot.web."""
    tree = ast.parse(SRC.read_text())
    forbidden = ("tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage",
                 "tbot.learning", "tbot.shadow_learning.learning", "tbot.paper_trading.learning",
                 "tbot.config", "tbot.web", "tbot.paper_trading.web")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names = [n.name for n in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        else:
            continue
        for name in names:
            assert not any(name == f or name.startswith(f + ".") for f in forbidden), name


# --------------------------------------------------------------- per-strategy (16 Nov 2026)


def test_strategy_for_request_returns_none_for_an_unscoped_click(ledger_path):
    conn = connect(ledger_path)
    row = insert_run_now_request(conn, requested_at=dt.datetime.now(dt.UTC), source="test")
    conn.commit()
    conn.close()
    door = RunNowDoor(ledger_path)
    assert door.strategy_for_request(row.id) is None


def test_strategy_for_request_returns_the_stored_value(ledger_path):
    conn = connect(ledger_path)
    row = insert_run_now_request(conn, requested_at=dt.datetime.now(dt.UTC), source="test",
                                 strategy="long_term")
    conn.commit()
    conn.close()
    door = RunNowDoor(ledger_path)
    assert door.strategy_for_request(row.id) == "long_term"


def test_strategy_for_request_fails_open_on_a_missing_file(tmp_path):
    door = RunNowDoor(tmp_path / "does_not_exist.sqlite3")
    assert door.strategy_for_request(1) is None


def test_strategy_for_request_fails_open_on_an_unknown_id(ledger_path):
    door = RunNowDoor(ledger_path)
    assert door.strategy_for_request(999999) is None


def test_run_now_door_never_writes():
    """Source-text check for any write verb -- the sidecar has never had a writable door
    into the ledger, and this one must not be the first."""
    text = SRC.read_text().upper()
    for verb in ("INSERT ", "UPDATE ", "DELETE ", "DROP ", "ALTER "):
        assert verb not in text, verb
