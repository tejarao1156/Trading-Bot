"""Build group DATA-HOUSEKEEPING, item 3 (PM-C-FOLLOW, the report script's sidecar files).

``scripts/premarket_report.py`` said it writes no file. It opened the ledger ``mode=ro``,
and SQLite, asked to read a WAL-mode database whose ``-wal`` and ``-shm`` files are absent
(a cleanly stopped bot removes them), CREATES both beside the ledger. On the live machine
the next morning the directory held two files nobody wrote on purpose.

The rule now: when NEITHER sidecar exists at open time the ledger is opened ``immutable=1``
(no sidecars, no locking: nothing is running that could be writing it); when either exists
the ordinary ``mode=ro`` connection is used so a running bot's WAL is read correctly. Either
way the connection refuses a write.

The script runs in a SUBPROCESS with ``sys.executable`` and never through ``PYTHONPATH``
(the repository path contains a colon): the script puts ``src`` on its own path.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sqlite3
import subprocess
import sys

import pytest
from _premarket_support import make_db, put_row, trading_days

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "premarket_report.py"
SIDECARS = ("-wal", "-shm")


def _load_script():
    spec = importlib.util.spec_from_file_location("premarket_report_sidecars_under_test", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _stopped_ledger(tmp_path: pathlib.Path, calls: int = 3) -> pathlib.Path:
    """A WAL-mode ledger whose last connection closed cleanly: just the one file."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    conn = make_db(tmp_path)
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    for i, day in enumerate(trading_days(calls)):
        put_row(conn, day, call="up", move=0.01 if i % 2 else -0.004)
    conn.commit()
    conn.close()
    ledger = tmp_path / "t.sqlite3"
    assert _listing(tmp_path) == ["t.sqlite3"], "the fixture was not a cleanly stopped ledger"
    return ledger


def _listing(directory: pathlib.Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir())


def _run(*args: str):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, env={}, timeout=600, check=False)


def test_the_premarket_report_wrote_sidecar_files_on_a_stopped_ledger(tmp_path):
    """Run on a stopped WAL ledger the script leaves the directory exactly as it found it
    (no ``-wal``, no ``-shm``), and the same holds for the connection it opens."""
    ledger = _stopped_ledger(tmp_path)

    done = _run("--sqlite", str(ledger))

    assert done.returncode == 0, done.stderr
    assert "PRE-MARKET CALL REPORT" in done.stdout
    assert _listing(tmp_path) == ["t.sqlite3"], (
        f"the report left {_listing(tmp_path)} beside a ledger it only reads")

    module = _load_script()
    conn = module.open_ledger_readonly(ledger)
    try:
        assert conn.execute("SELECT COUNT(*) FROM premarket_call").fetchone()[0] == 3
    finally:
        conn.close()
    assert _listing(tmp_path) == ["t.sqlite3"]


def test_the_connection_opened_for_a_stopped_ledger_accepted_a_write(tmp_path):
    """Without sidecars the connection is ``immutable``, which could be taken for a licence to
    write: it is not. SQLite refuses a delete and a new table, and the file is unchanged."""
    ledger = _stopped_ledger(tmp_path)
    before = ledger.read_bytes()
    conn = _load_script().open_ledger_readonly(ledger)
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM premarket_call")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("CREATE TABLE intruder (x)")
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("INSERT INTO premarket_call (market_date) VALUES ('2026-01-01')")
    finally:
        conn.close()
    assert ledger.read_bytes() == before
    assert _listing(tmp_path) == ["t.sqlite3"]


def test_the_report_read_a_running_bots_wal_as_if_the_bot_had_stopped(tmp_path):
    """The other half of the rule. A running bot holds rows in its WAL that the main file does
    not have yet; ``immutable`` would not see them (it reads the main file only). With a
    sidecar present the report uses the ordinary read-only connection and counts them."""
    ledger = _stopped_ledger(tmp_path, calls=3)
    bot = sqlite3.connect(ledger)
    try:
        bot.execute("PRAGMA wal_autocheckpoint=0")           # keep new rows in the WAL
        bot.row_factory = sqlite3.Row
        put_row(bot, trading_days(4)[-1], call="up", move=0.01)
        bot.commit()
        assert {p.name for p in tmp_path.iterdir()} >= {"t.sqlite3-wal", "t.sqlite3-shm"}
        in_main_file = sqlite3.connect(f"file:{ledger}?mode=ro&immutable=1", uri=True)
        try:
            assert in_main_file.execute(
                "SELECT COUNT(*) FROM premarket_call").fetchone()[0] == 3, (
                "the fixture's new row reached the main file; the WAL was not exercised")
        finally:
            in_main_file.close()

        conn = _load_script().open_ledger_readonly(ledger)
        try:
            assert conn.execute("SELECT COUNT(*) FROM premarket_call").fetchone()[0] == 4, (
                "the report did not see the rows a running bot holds in its WAL")
            with pytest.raises(sqlite3.OperationalError):
                conn.execute("DELETE FROM premarket_call")
        finally:
            conn.close()
    finally:
        bot.close()


def test_the_report_looked_for_a_running_bots_wal_beside_the_link_and_not_the_ledger(tmp_path):
    """The sidecars sit beside the REAL ledger, not beside a symlink to it. A report pointed at
    a link must find the running bot's ``-wal`` there (so it uses the ordinary read-only
    connection and counts the rows the WAL holds); looking beside the link finds nothing and
    would read the main file ``immutable``, a row short of what the bot has written."""
    real_dir, link_dir = tmp_path / "real", tmp_path / "linked"
    ledger = _stopped_ledger(real_dir, calls=3)
    link_dir.mkdir()
    link = link_dir / "t.sqlite3"
    link.symlink_to(ledger)
    bot = sqlite3.connect(ledger)
    try:
        bot.execute("PRAGMA wal_autocheckpoint=0")           # keep new rows in the WAL
        bot.row_factory = sqlite3.Row
        put_row(bot, trading_days(4)[-1], call="up", move=0.01)
        bot.commit()
        assert {p.name for p in real_dir.iterdir()} >= {"t.sqlite3-wal", "t.sqlite3-shm"}
        assert _listing(link_dir) == ["t.sqlite3"], "the fixture put a sidecar beside the link"

        conn = _load_script().open_ledger_readonly(link)
        try:
            assert conn.execute("SELECT COUNT(*) FROM premarket_call").fetchone()[0] == 4, (
                "the report looked for the bot's WAL beside the link and read the main file only")
        finally:
            conn.close()
    finally:
        bot.close()
    assert _listing(link_dir) == ["t.sqlite3"]


def _uris_used(module, monkeypatch) -> list[str]:
    """Every target the script's ``sqlite3.connect`` is handed from now on."""
    uris: list[str] = []
    real_connect = sqlite3.connect

    def spy(target, *args, **kwargs):
        uris.append(str(target))
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(module.sqlite3, "connect", spy)
    return uris


@pytest.mark.parametrize("present", SIDECARS)
def test_the_report_treated_a_half_present_wal_as_a_stopped_ledger(tmp_path, monkeypatch, present):
    """'Neither sidecar' means neither: with only one of the two beside the ledger the
    ordinary connection is used (a running bot may be starting or stopping), and the
    connection carries no ``immutable`` flag."""
    ledger = _stopped_ledger(tmp_path)
    (tmp_path / f"t.sqlite3{present}").write_bytes(b"")
    module = _load_script()
    uris = _uris_used(module, monkeypatch)

    module.open_ledger_readonly(ledger).close()

    assert len(uris) == 1 and "mode=ro" in uris[0] and "immutable" not in uris[0], uris


def test_the_report_opened_a_stopped_ledger_through_a_connection_that_creates_files(
    tmp_path, monkeypatch,
):
    """Seen from the URI: with no sidecar the connection says ``immutable=1`` (which is what
    keeps SQLite from creating them), and ``mode=ro`` with it."""
    ledger = _stopped_ledger(tmp_path)
    module = _load_script()
    uris = _uris_used(module, monkeypatch)

    module.open_ledger_readonly(ledger).close()

    assert len(uris) == 1 and "mode=ro" in uris[0] and "immutable=1" in uris[0], uris


def test_the_report_created_a_ledger_where_there_was_none(tmp_path):
    """``immutable=1`` alone does not promise the file must exist; with ``mode=ro`` beside it
    a missing ledger is an error (exit 3 from the script) and not a new empty database."""
    module = _load_script()
    missing = tmp_path / "not-there.sqlite3"

    with pytest.raises(sqlite3.Error):
        module.open_ledger_readonly(missing).execute("SELECT 1")

    assert not missing.exists() and _listing(tmp_path) == []
    done = _run("--sqlite", str(missing))
    assert done.returncode == 3 and "could not be read" in done.stdout + done.stderr
    assert _listing(tmp_path) == []
