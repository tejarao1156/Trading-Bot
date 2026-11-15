"""``python -m tbot.ops.manual_close``: the one way an operator writes a manual-close request.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import io

from tbot.ops import manual_close
from tbot.storage.db import connect, migrate
from tests._capital_cli_support import add_open_position
from tests._capital_support import MONDAY_PREOPEN

OCC = "TSLA261009C00380000"
NOT_HELD = "TSLA261009C00999999"


def _ledger(tmp_path):
    path = tmp_path / "tbot.sqlite3"
    conn = connect(path)
    migrate(conn)
    conn.close()
    add_open_position(path, occ=OCC)
    return path


def _run(tmp_path, *argv, now=MONDAY_PREOPEN, env=None):
    buf = io.StringIO()
    code = manual_close.main(list(argv), now=now, out=buf,
                             environ={"TBOT_DATA_DIR": str(tmp_path), **(env or {})})
    return code, buf.getvalue()


def _rows(path):
    import sqlite3

    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute(
            "SELECT occ_symbol, status, reason FROM manual_close_request "
            "ORDER BY id").fetchall()
    finally:
        conn.close()


def test_a_symbol_not_currently_held_is_refused(tmp_path):
    path = _ledger(tmp_path)
    code, out = _run(tmp_path, NOT_HELD)
    assert code == 1
    assert "not a currently open position" in out
    assert _rows(path) == []


def test_a_held_symbol_writes_one_pending_row(tmp_path):
    path = _ledger(tmp_path)
    code, out = _run(tmp_path, OCC, "--reason", "test close")
    assert code == 0, out
    rows = _rows(path)
    assert rows == [(OCC, "pending", "test close")]
    assert "recorded" in out


def test_dry_run_writes_nothing(tmp_path):
    path = _ledger(tmp_path)
    code, out = _run(tmp_path, OCC, "--dry-run")
    assert code == 0, out
    assert "dry run" in out
    assert _rows(path) == []


def test_a_second_request_for_an_already_pending_symbol_writes_nothing(tmp_path):
    path = _ledger(tmp_path)
    _run(tmp_path, OCC)
    code, out = _run(tmp_path, OCC)
    assert code == 0, out
    assert "already pending" in out
    assert len(_rows(path)) == 1


def test_list_is_read_only_and_shows_the_pending_request(tmp_path):
    path = _ledger(tmp_path)
    _run(tmp_path, OCC, "--reason", "closing it")
    code, out = _run(tmp_path, "--list")
    assert code == 0, out
    assert OCC in out
    assert "pending" in out
    assert "closing it" in out
    assert len(_rows(path)) == 1


def test_list_with_no_requests_says_so_rather_than_printing_nothing(tmp_path):
    _ledger(tmp_path)
    code, out = _run(tmp_path, "--list")
    assert code == 0, out
    assert "no manual-close requests" in out


def test_no_symbol_and_no_list_is_a_usage_error(tmp_path):
    _ledger(tmp_path)
    code, out = _run(tmp_path)
    assert code == 2
    assert "nothing to do" in out


def test_the_switch_off_refuses_to_write(tmp_path):
    """``manual_close_enabled`` off: the CLI refuses rather than record a request the bot
    does not pick up (mirroring ``capital_events_enabled``'s own refusal)."""
    path = _ledger(tmp_path)
    code, out = _run(tmp_path, OCC, env={"TBOT_MANUAL_CLOSE_ENABLED": "false"})
    assert code == 1
    assert "manual_close_enabled is false" in out
    assert _rows(path) == []


def test_an_absent_ledger_is_refused_and_none_is_created(tmp_path):
    code, out = _run(tmp_path, OCC)
    assert code == 1
    assert "no ledger" in out
    assert not (tmp_path / "tbot.sqlite3").exists()


def test_a_reason_that_looks_like_an_email_is_refused(tmp_path):
    _ledger(tmp_path)
    code, out = _run(tmp_path, OCC, "--reason", "contact me at a@b.com")
    assert code == 1
    assert "email address" in out
