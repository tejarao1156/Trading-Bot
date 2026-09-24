"""The operator repair script, run for real through ``main()``.

Two defects in ``scripts/repair_lessons_from_the_ledger.py``, both found by
the 2026-09-22 blind audit and both invisible to the tests that already covered
``LearningLoop.repair_from_ledger``, because those tests call the method and
never the script an operator actually types:

1. **Cross-venue lessons vanished from the output.** ``repair_from_ledger``
   refuses to re-price a lesson whose round trip was closed at a different
   venue from the one it opened at, and says so under ``report["cross_venue"]``.
   The script never printed that key. MEASURED against the live ledger
   (read-only) and a scratch copy of the live lessons: 26 lessons read,
   ``already_correct`` 10 + ``changed`` 7 + ``unjoinable`` 3 = 20 accounted
   for, and the six carrying a simulator sale price nobody paid were not
   mentioned by either the dry run or ``--apply``.

2. **``--apply`` wrote while the bot held the lessons in memory.** The
   docstring named the hazard and the code went straight to ``loop.save()``.
   A running bot rewrites the whole file from memory on its next save, so
   either the repair is silently reverted, or the script's save -- built from a
   snapshot loaded moments earlier -- overwrites a lesson the bot resolved in
   between. Either way the script had already printed ``APPLIED``.
   ``~/.trading-bot/tbot.lock`` exists and is held by the running service; the
   script never looked at it.

Requirement zero in both directions: the lock refuses ``--apply`` only while a
bot holds the directory, never refuses a dry run (the operator's only way to
look at a live bot's lessons), and never refuses when nothing is running.
"""

from __future__ import annotations

import fcntl
import importlib.util
import os
import sys
from pathlib import Path

import pytest

from tbot.learning.loop import LearningLoop
from tbot.ops.instance_lock import LOCK_FILENAME
from tbot.storage.db import connect, migrate
from tests.test_a_phantom_close_at_the_simulator_graded_a_webull_entry import (
    DID,
    _honest_round_trip,
    _lesson,
    _phantom_close,
)

SCRIPT = (Path(__file__).resolve().parents[1]
          / "scripts" / "repair_lessons_from_the_ledger.py")

# A second decision whose round trip is honest (webull both ways) and whose
# stored lesson disagrees with the ledger, so `--apply` has something to write.
HONEST = "entry|2026-09-21|TSLA260921P00355000:buy:1|1|0.82#0"


def _script():
    spec = importlib.util.spec_from_file_location("repair_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture()
def data_dir(tmp_path, monkeypatch):
    """A bot's data directory: its ledger and its lessons, side by side."""
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    _phantom_close(conn)
    _honest_round_trip(conn, HONEST)
    conn.commit()
    conn.close()

    loop = LearningLoop(path=tmp_path / "lessons.json")
    loop.reflections.resolved.append(_lesson(DID, realised=0.0))
    # Stored wrong on purpose: the ledger says (1.91 - 0.82) * 100 gross.
    loop.reflections.resolved.append(_lesson(HONEST, realised=1.0))
    assert loop.save()
    return tmp_path


def _run(mod, data_dir, *extra, monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        str(SCRIPT), "--db", str(data_dir / "tbot.sqlite3"),
        "--lessons", str(data_dir / "lessons.json"), *extra])
    return mod.main()


class _RunningBot:
    """Holds the data directory's lock exactly as the live service does.

    A separate open file description taking ``flock`` -- what a second
    process holds -- rather than the in-process registry, so the script meets
    the kernel's answer and not a shortcut.
    """

    def __init__(self, data_dir: Path):
        self.fd = os.open(data_dir / LOCK_FILENAME, os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def stop(self):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        os.close(self.fd)


# =========================================================================
# 1. The cross-venue lessons the script left alone, and never said so.
# =========================================================================
def test_the_repair_script_never_printed_the_cross_venue_lessons_it_left_alone(
        data_dir, monkeypatch, capsys):
    mod = _script()
    assert _run(mod, data_dir, monkeypatch=monkeypatch) == 0
    out = capsys.readouterr().out
    assert DID in out, (
        "a lesson the repair refused to price from a phantom simulator close "
        "is not in the operator's output at all")
    assert "webull->simulator" in out, "and the reason is not named"


def test_the_repair_script_accounts_for_every_lesson_it_read(
        data_dir, monkeypatch, capsys):
    """Every restored lesson lands in exactly one printed bucket."""
    mod = _script()
    assert _run(mod, data_dir, monkeypatch=monkeypatch) == 0
    out = capsys.readouterr().out
    assert "2 resolved lesson(s) read" in out
    assert "1 lesson(s) opened and closed at different venues" in out
    assert HONEST in out, "the one that would change is listed"


# =========================================================================
# 2. --apply while the bot holds the lessons in memory.
# =========================================================================
def test_the_repair_script_applied_while_the_bot_held_the_lessons_in_memory(
        data_dir, monkeypatch, capsys):
    lessons = data_dir / "lessons.json"
    before = lessons.read_bytes()
    bot = _RunningBot(data_dir)
    try:
        code = _run(_script(), data_dir, "--apply", monkeypatch=monkeypatch)
    finally:
        bot.stop()
    out = capsys.readouterr().out
    assert lessons.read_bytes() == before, (
        "the repair wrote lessons.json while a bot held the directory; its "
        "next save() reverts the repair or this save reverts the bot")
    assert code != 0, "a refused write must not exit as success"
    assert "APPLIED" not in out
    assert "stop" in out.lower()


def test_the_repair_script_dry_run_is_not_refused_while_the_bot_runs(
        data_dir, monkeypatch, capsys):
    """Requirement zero: looking is never refused. A dry run writes nothing."""
    bot = _RunningBot(data_dir)
    try:
        code = _run(_script(), data_dir, monkeypatch=monkeypatch)
    finally:
        bot.stop()
    assert code == 0
    assert "DRY RUN" in capsys.readouterr().out


def test_the_repair_script_applies_when_no_bot_holds_the_directory(
        data_dir, monkeypatch, capsys):
    """Requirement zero: with the bot stopped, the repair is written."""
    lessons = data_dir / "lessons.json"
    before = lessons.read_bytes()
    assert _run(_script(), data_dir, "--apply", monkeypatch=monkeypatch) == 0
    assert "APPLIED: 1 lesson(s)" in capsys.readouterr().out
    assert lessons.read_bytes() != before
    reread = LearningLoop(path=lessons)
    reread.load()
    by = {r.decision_id: r for r in reread.reflections.resolved}
    assert by[HONEST].outcome.realised_pnl == pytest.approx(109.0)
    assert by[DID].outcome.realised_pnl == 0.0, "the phantom row is untouched"


def test_the_repair_script_gives_the_lock_back_after_applying(
        data_dir, monkeypatch):
    """A script that kept the lock would stop the bot from ever starting."""
    assert _run(_script(), data_dir, "--apply", monkeypatch=monkeypatch) == 0
    bot = _RunningBot(data_dir)          # raises if the script still holds it
    bot.stop()
