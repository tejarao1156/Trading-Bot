"""The resilience panel served the lock holder's host name and full command line.

``GET /api/resilience`` answered ``data_dir_owner.detail`` with
``Peek.describe()``, which is written for an operator at a terminal: it prints
the holder's host name and ``started as: <argv>``. The lock module hardens the
lockfile to 0600 *because* the command line can carry a key
(``instance_lock.py``: "The command line can carry a key"). The dashboard then
published that same record, unauthenticated, on a page that sits behind a
public quick tunnel -- measured on 13 Oct 2026 as a 23-character host name and
a 118-character argv holding an absolute path under the operator's home.

The page needs only the state, the pid and the time the lock was taken
(``owner()`` in ``index.html``). Everything else is an identifier the reader
did not ask for. These tests pin the contract on both ways a holder reaches
``peek``: the dashboard's own process (the real topology, read from the
in-process registry) and another process (read back off the lockfile).
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import sys
import types

import pytest
from fastapi.testclient import TestClient

from tbot.ops import instance_lock
from tbot.ops.instance_lock import HELD, LOCK_FILENAME, UNDETERMINED, acquire_for_process
from tbot.web.api import DashboardState, create_app

HOST = "Name-MacBook.local"
ARGV = ["/Users/someone/project/.venv/bin/tbot", "--serve", "--k=SECRET"]


def _resilience(data_dir) -> tuple[dict, str]:
    state = DashboardState(config={"data_dir": str(data_dir)})
    response = TestClient(create_app(state)).get("/api/resilience")
    assert response.status_code == 200
    return response.json()["data_dir_owner"], response.text


def _assert_no_identity(owner: dict, body: str, data_dir) -> None:
    for needle in (HOST, "Name-MacBook", "SECRET", "--k=", "--serve",
                   "/Users/someone", ".venv", "started as"):
        assert needle not in body, f"{needle!r} was served by /api/resilience"
    # An absolute filesystem path is an identifier too: the home directory
    # carries the operator's account name.
    assert str(data_dir) not in json.dumps(owner), owner


def test_the_resilience_panel_never_serves_the_lock_holders_argv_or_host_name(
        tmp_path, monkeypatch):
    """The dashboard's own process holds the lock, as it does on the live bot."""
    monkeypatch.setattr(instance_lock, "socket",
                        types.SimpleNamespace(gethostname=lambda: HOST))
    monkeypatch.setattr(sys, "argv", list(ARGV))
    data = tmp_path / "book"

    outcome = acquire_for_process(data)
    assert outcome.lock is not None, outcome
    try:
        # Not vacuous: the record really does hold both identifiers, so the
        # assertions below are about what the panel chose not to serve.
        held = instance_lock.peek(data).holder
        assert held is not None and held.host == HOST
        assert held.argv is not None and "--k=SECRET" in held.argv

        owner, body = _resilience(data)
    finally:
        outcome.lock.release()

    assert owner["state"] == HELD
    assert owner["pid"] == os.getpid()
    assert owner["since"] is not None, "and when it took it, on the market clock"
    assert owner["detail"], "the page draws it as a tooltip; it must still say something"
    _assert_no_identity(owner, body, data)


def test_the_resilience_panel_never_serves_a_lockfile_holders_argv_or_host_name(
        tmp_path):
    """Another process holds it: the record is read back off the lockfile."""
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_text(json.dumps({
        "pid": 424242,
        "host": HOST,
        "argv": " ".join(ARGV),
        "data_dir": str(data),
        "acquired_at": "2026-10-13T06:50:00+00:00",
        "acquired_at_et": "2026-10-13T02:50:00-04:00",
        "released_at": None,
    }))
    os.chmod(path, 0o600)
    # A second open file description conflicts with the flock the same way
    # another process would, without going through the module's registry.
    fd = os.open(path, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        held = instance_lock.peek(data)
        assert held.state == HELD and held.holder is not None
        assert held.holder.host == HOST and "--k=SECRET" in (held.holder.argv or "")

        owner, body = _resilience(data)
    finally:
        os.close(fd)

    assert owner["state"] == HELD
    assert owner["pid"] == 424242
    assert owner["since"] == "2026-10-13T02:50:00-04:00"
    assert owner["detail"]
    _assert_no_identity(owner, body, data)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a mode-000 file")
def test_an_unreadable_lockfile_is_reported_by_errno_without_its_path(tmp_path):
    """``undetermined`` keeps the reason and drops the path it was found at."""
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"{}")
    os.chmod(path, 0o000)
    try:
        owner, body = _resilience(data)
    finally:
        os.chmod(path, 0o600)

    assert owner["state"] == UNDETERMINED
    assert errno.errorcode[errno.EACCES] in owner["detail"], owner["detail"]
    assert str(tmp_path) not in body, owner["detail"]
    assert LOCK_FILENAME not in owner["detail"], owner["detail"]
