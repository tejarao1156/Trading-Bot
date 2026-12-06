"""LEARNING-ARCHIVE (22 Nov 2026), the operator's commands: ``python -m tbot.ops.state_archive status | list | verify | restore | prune | lock | unlock | forget``.

Dry run by default; ``--apply`` needs the bot stopped (the instance lock, as ``scripts/repair_lessons_from_the_ledger.py`` does)."""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from pathlib import Path

import pytest

from tbot.ops import state_archive as sa
from tbot.ops.instance_lock import InstanceLock
from tbot.ops.state_archive import LESSONS, StateArchive, main

NOW = dt.datetime(2026, 11, 22, 18, 0, 0, tzinfo=dt.UTC)


def body(n: int) -> bytes:
    return json.dumps({"resolved": [{"decision_id": f"d{i}"} for i in range(n)]}).encode()


@pytest.fixture
def seeded(tmp_path):
    a = StateArchive(tmp_path, flags_enabled=lambda: False)
    for n in (2, 3, 4):
        a.on_save(LESSONS, body(n), now=NOW + dt.timedelta(minutes=n))
    (tmp_path / LESSONS).write_bytes(body(4))
    return tmp_path, a


def run(tmp_path, *args: str) -> int:
    return main(["--data-dir", str(tmp_path), *args])


def test_status_and_list_and_verify(seeded, capsys):
    tmp_path, _a = seeded
    assert run(tmp_path, "status") == 0
    assert json.loads(capsys.readouterr().out)["versions"] == 3
    assert run(tmp_path, "list", LESSONS) == 0
    assert capsys.readouterr().out.count("lessons.json  ") == 3
    assert run(tmp_path, "verify") == 0
    assert "3 version(s) checked, 0 problem(s)" in capsys.readouterr().out


def test_verify_exits_non_zero_on_a_damaged_version(seeded, capsys):
    tmp_path, _a = seeded
    victim = next((tmp_path / "learning-archive" / "versions" / LESSONS).iterdir())
    victim.chmod(0o644)
    victim.write_bytes(b"{")
    assert run(tmp_path, "verify") == 1
    assert "PROBLEM" in capsys.readouterr().out


def test_a_restore_dry_run_wrote(seeded, capsys):
    tmp_path, _a = seeded
    (tmp_path / LESSONS).write_bytes(body(1))
    assert run(tmp_path, "restore", LESSONS) == 0
    out = capsys.readouterr().out
    assert "would restore" in out and "dry run" in out
    assert (tmp_path / LESSONS).read_bytes() == body(1)


def test_a_restore_applied_while_the_bot_held_the_folder(seeded, capsys):
    tmp_path, _a = seeded
    (tmp_path / LESSONS).write_bytes(body(1))
    held = InstanceLock(tmp_path).acquire()
    try:
        assert run(tmp_path, "restore", LESSONS, "--apply") == 1
        assert "REFUSED" in capsys.readouterr().out
        assert (tmp_path / LESSONS).read_bytes() == body(1), "a restore wrote while a bot held the data folder"
    finally:
        held.release()
    assert run(tmp_path, "restore", LESSONS, "--apply") == 0
    assert (tmp_path / LESSONS).read_bytes() == body(4)
    assert list((tmp_path / "learning-archive" / "quarantine" / LESSONS).iterdir()), "the replaced copy was not kept first"


def test_a_restore_names_a_version_by_its_whole_name(seeded, capsys):
    tmp_path, a = seeded
    first = a.versions(LESSONS)[0]["file"]
    assert run(tmp_path, "restore", LESSONS, "--version", first[:8], "--apply") == 1
    assert "names" in capsys.readouterr().out
    assert run(tmp_path, "restore", LESSONS, "--version", first, "--apply") == 0
    assert (tmp_path / LESSONS).read_bytes() == body(2)
    assert "NOT the newest" in capsys.readouterr().out


def test_a_restore_of_an_unknown_name_is_refused(seeded, capsys):
    tmp_path, _a = seeded
    assert run(tmp_path, "restore", ".env", "--apply") == 1
    assert "allow-list" in capsys.readouterr().out
    assert run(tmp_path, "restore", "trials.json") == 1
    assert "no version" in capsys.readouterr().out


def test_a_sqlite_restore_needs_the_writers_stopped(tmp_path, capsys):
    """D12 (25 Nov 2026): the flag was ``--sidecar-stopped`` for the model sidecar's files. The model layer is gone;
    the one SQLite file left in the daily set (the nightly rule loop's database) keeps the same protection under a
    name that says what it is."""
    db = tmp_path / "rule_loop.sqlite3"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE t (x)")
    con.execute("INSERT INTO t VALUES (1)")
    con.commit()
    con.close()
    a = StateArchive(tmp_path, flags_enabled=lambda: False)
    a.daily_set(dt.datetime(2026, 11, 22, 22, 0, tzinfo=dt.UTC))
    db.unlink()
    assert run(tmp_path, "restore", "rule_loop.sqlite3", "--apply") == 1
    assert "writer" in capsys.readouterr().out and not db.exists()
    with pytest.raises(SystemExit):                                  # the old flag is not accepted
        run(tmp_path, "restore", "rule_loop.sqlite3", "--apply", "--sidecar-stopped")
    assert not db.exists()
    assert run(tmp_path, "restore", "rule_loop.sqlite3", "--apply", "--writers-stopped") == 0
    assert sqlite3.connect(db).execute("SELECT x FROM t").fetchone() == (1,)


def test_prune_is_a_dry_run_unless_applied(tmp_path, capsys):
    a = StateArchive(tmp_path, flags_enabled=lambda: False)
    tr = a.tracked("trials.json")
    for i in range(40):
        a.capture(tr, json.dumps({"i": i}).encode(), reason="sweep", now=dt.datetime(2025, 1, 1, 15, tzinfo=dt.UTC) + dt.timedelta(days=i))
    assert run(tmp_path, "prune") == 0
    assert "would be removed" in capsys.readouterr().out and len(a.versions("trials.json")) == 40
    assert run(tmp_path, "prune", "--apply") == 0
    a2 = StateArchive(tmp_path, flags_enabled=lambda: False)
    assert len(a2.versions("trials.json")) <= 30 + 1 + 14 + 120


def test_forget_and_lock_and_unlock_commands(seeded, capsys):
    tmp_path, _a = seeded
    assert run(tmp_path, "forget", LESSONS) == 0 and "would stop" in capsys.readouterr().out
    assert run(tmp_path, "forget", LESSONS, "--apply") == 0
    assert run(tmp_path, "lock") == 0 and "dry run" in capsys.readouterr().out
    assert run(tmp_path, "unlock", "--apply") == 0
    assert "unlock:" in capsys.readouterr().out


def test_the_module_runs_as_a_command():
    text = Path(sa.__file__).read_text()
    assert 'if __name__ == "__main__":' in text and "raise SystemExit(main())" in text
