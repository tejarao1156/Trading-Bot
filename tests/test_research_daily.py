"""The daily research runner (``scripts/research_daily.py``, ``tbot.research.research_daily``).

ENTRY-ARMS-2, ENTRY-TRACK and the exit-arms replay were built, tested and verified, and
nothing ran them and no page showed what they said. This is the caller, the report it writes
and the reader of that report. Every test is named after the way it goes wrong, and each was
proved by reinstating that mistake and watching the named test fail.

Nothing here touches the live data directory, the network, a broker or a model. The tools it
runs are fakes (real child processes, see ``tests/_research_daily_support.py``) except where a
test says it runs the real script.
"""
from __future__ import annotations

import ast
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from tbot.market_calendar import ET
from tbot.research import research_daily as rd
from tbot.research import research_daily_report as rdr
from tests._research_daily_support import (
    AFTER,
    EXIT_OUT,
    IN_SESSION,
    TODAY,
    TRACK_BODY,
    Env,
    Fake,
    add_trip,
    at,
    make_ledger,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "research_daily.py"
MODULE = ROOT / "src" / "tbot" / "research" / "research_daily.py"
REPORT_MODULE = ROOT / "src" / "tbot" / "research" / "research_daily_report.py"


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ------------------------------------------------------------ a failing step
def test_a_failing_research_step_stopped_the_daily_run(env):
    """The first tool crashed and the run ended there: no tracks, no exit arms, no report.

    A failing stage is recorded and the loop continues (CLAUDE.md section 6). The crash is a
    ``failed`` step carrying its own last line, the other two steps still run and say what
    they found, the overall state is ``failed`` and the exit code is 1.
    """
    env.write_fake("entry_arms", Fake(code=1, err="Traceback (most recent call last):\n"
                                                  "KeyError: 'sessions'\n"))
    res = env.run()
    assert [c["tool"] for c in env.calls()] == ["entry_arms", "entry_track", "exit_arms"]
    arms = env.step(res, "entry_arms")
    assert arms["status"] == "failed" and "KeyError" in arms["why"] and arms["exit_code"] == 1
    assert env.step(res, "entry_track")["status"] == "ok"
    assert env.step(res, "exit_arms")["status"] == "insufficient"
    assert res.report["overall"] == "failed" and res.exit_code == 1
    assert res.report_path is not None and res.report_path.is_file()
    assert res.report["counts"]["failed"] == 1


def test_a_runner_fault_inside_one_step_stopped_the_daily_run(env, monkeypatch):
    """A bug in the runner's own reading of one tool's output (not the tool's failure)
    raised out of ``run_daily`` and took the later steps and the report with it."""
    def boom(child):
        raise RuntimeError("the classifier had a bug")

    monkeypatch.setattr(rd, "classify_exit_arms", boom)
    res = env.run()
    assert env.step(res, "entry_arms")["status"] == "insufficient"
    exit_arms = env.step(res, "exit_arms")
    assert exit_arms["status"] == "failed" and "RuntimeError" in exit_arms["why"]
    assert res.report_path is not None and res.exit_code == 1


def test_a_timed_out_step_held_the_run_for_ever(env):
    """One tool that never returns held the whole run. Every step has a ceiling; a timeout
    is a recorded failure and the next step still runs."""
    env.write_fake("entry_arms", Fake(code=0, sleep=60.0, out="never seen\n"))
    res = env.run(timeout_s=2.0)
    arms = env.step(res, "entry_arms")
    assert arms["status"] == "failed" and "timed out after 2 s" in arms["why"]
    assert arms["exit_code"] is None
    assert env.step(res, "entry_track")["status"] == "ok"
    assert res.report["seconds"] < 30


def test_a_one_and_a_half_second_timeout_was_worded_as_two():
    """``:.0f`` rounded the ceiling in the sentence the report and the page show: a 1.5 s
    limit read 'timed out after 2 s'. Cosmetic, and it said a number nobody had set."""
    got = rd.run_child([sys.executable, "-c", "import time; time.sleep(30)"], timeout_s=1.5)
    assert got.exit_code is None
    assert got.error == "timed out after 1.5 s and was stopped"
    assert rd.run_child([sys.executable, "-c", "import time; time.sleep(30)"],
                        timeout_s=2.0).error == "timed out after 2 s and was stopped"


def test_a_child_ran_at_normal_priority(env):
    """The tools shared the live bot's CPU at the shell's own priority. Each child is niced
    to 19 between fork and exec; the runner's own process is left as it was.

    A parent that is ALREADY at 20 (a suite wrapper that nices twice) cannot be lowered to
    19 by an unprivileged child, and keeps 20: never less nice than 19, and exactly 19
    whenever the parent is nicer than that. The wiring and the request itself are pinned
    deterministically by the two tests below, which do not depend on the parent.
    """
    before = os.getpriority(os.PRIO_PROCESS, 0)
    env.run()
    got = {c["tool"]: c["nice"] for c in env.calls()}
    assert set(got) == {"entry_arms", "entry_track", "exit_arms"}
    expected = max(before, 19)
    assert all(n == expected for n in got.values()), (before, got)
    assert os.getpriority(os.PRIO_PROCESS, 0) == before


def test_the_renice_was_never_wired_into_the_child_launch(monkeypatch):
    """``run_child`` built the subprocess with no ``preexec_fn``, so every tool ran at the
    shell's priority and the only test that said so passed under a parent already at 19."""
    seen: dict = {}

    def fake_run(argv, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    rd.run_child(["tool"], timeout_s=5.0)
    assert seen.get("preexec_fn") is rd._renice
    assert seen["timeout"] == 5.0 and seen["stdin"] is subprocess.DEVNULL


def test_the_renice_asked_for_the_wrong_priority_or_raised_in_a_niced_parent(monkeypatch):
    """The child asks for 19 and, when it cannot have it (a parent at 20 is refused a LOWER
    niceness), carries on: ``preexec_fn`` raising would turn a tool that was already nice
    enough into a failed launch."""
    asked: list[tuple] = []
    monkeypatch.setattr(os, "setpriority", lambda *a: asked.append(a))
    rd._renice()
    assert asked == [(os.PRIO_PROCESS, 0, 19)]

    def refuse(*_a):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "setpriority", refuse)
    rd._renice()                                  # must not raise


# ------------------------------------------------------------ an empty step
@pytest.mark.parametrize("which,fake,expect", [
    ("entry_arms", Fake(code=0, out="wrote 0 record(s) and 0 fire(s) to /x/entry_arms.json\n"),
     "no_data"),
    ("entry_arms", Fake(code=4, out="NO FINDING: /x/parquet/option_book holds no trading-day "
                                    "partition in range, so nothing can be replayed.\n"),
     "no_data"),
    ("entry_arms", Fake(code=0, out="the replay ran\n"), "failed"),
    ("exit_arms", Fake(code=4, out="closed real lots: 0   trading days: 0   recorded bid rows "
                                   "up to each real exit: 0\nNO CLOSED WEBULL ROUND TRIPS WERE "
                                   "RECORDED: nothing was measured\n"), "no_data"),
    ("exit_arms", Fake(code=0, out="EXIT ARMS REPLAY (EA-1)\n"), "failed"),
    ("entry_track", Fake(code=0, body=TRACK_BODY.replace('"minutes_present": 5',
                                                         '"minutes_present": 0')), "no_data"),
    ("entry_track", Fake(code=0, out="digest only\n"), "failed"),
], ids=["arms-zero-records", "arms-no-book", "arms-exit-0-unverified", "exit-arms-no-trips",
        "exit-arms-exit-0-unverified", "tracks-no-quotes", "tracks-named-no-file"])
def test_an_empty_step_was_reported_ok(env, which, fake, expect):
    """A tool that exits 0 having measured nothing was recorded as ``ok``.

    Unknown is not zero, and a clean exit is not a measurement: a step is ``ok`` only when
    it printed a count of what it measured and the count is above zero. Exit 0 with no such
    count is a failure, not a quiet success.
    """
    env.write_fake(which, fake)
    res = env.run()
    got = env.step(res, which)
    assert got["status"] == expect, got
    assert got["status"] != "ok"
    assert res.report["overall"] != "ok"


def test_a_day_with_no_closed_trips_ran_the_tracker_on_nothing(tmp_path):
    """The tracker was run on an empty list and its empty files were called a result."""
    env = Env(tmp_path, trips=[(at(dt.date(2026, 10, 9), 10, 0), at(dt.date(2026, 10, 9), 10, 30))])
    res = env.run()
    tracks = env.step(res, "entry_track")
    assert tracks["status"] == "no_data" and tracks["ran"] is False
    assert "entry_track" not in {c["tool"] for c in env.calls()}
    assert tracks["facts"]["ledger_entries"] == 1, "an older trip is in the ledger, not the span"
    assert not (env.report_dir / "entry_track").exists()


def test_the_tracker_was_fed_every_trip_the_ledger_ever_closed(env):
    """The tracker's input was the whole ledger. It is the closed trips of the run's Eastern
    market date and the trading session before it, and nothing older."""
    res = env.run()
    entries_file_calls = [c for c in env.calls() if c["tool"] == "entry_track"]
    assert len(entries_file_calls) == 1
    assert res.report["ledger"]["closed_entries"] == 3
    assert res.report["ledger"]["entries_in_input_dates"] == 2
    assert res.report["input_dates"] == ["2026-10-12", "2026-10-13"]
    assert env.step(res, "entry_track")["facts"]["entries_fed"] == 2


# ------------------------------------------------------------ market hours
def test_the_daily_run_ran_inside_market_hours(env):
    """The research run started at 11:35 ET with the live bot trading, and its replays,
    its ledger copy and its tracks took the bot's CPU (CLAUDE.md working practice).

    Refused: nothing was read, nothing was written, no tool was started. ``force`` is the
    one explicit way past it, and the report says it was forced.
    """
    res = env.run(now=IN_SESSION)
    assert res.refused and "09:20" in res.refused and "16:05" in res.refused
    assert res.exit_code == 3 and res.report is None and res.report_path is None
    assert env.calls() == []
    assert not env.report_dir.exists()

    forced = env.run(now=IN_SESSION, force=True)
    assert forced.refused is None and forced.report["forced_inside_market_hours"] is True
    assert len(env.calls()) == 3
    after = env.run(now=AFTER)
    assert after.report["forced_inside_market_hours"] is False


@pytest.mark.parametrize("h,m,s,refused", [
    (9, 19, 59, False), (9, 20, 0, True), (11, 35, 0, True), (16, 4, 59, True),
    (16, 5, 0, False), (21, 34, 0, False), (7, 0, 0, False)])
def test_the_market_hours_window_edges_were_off_by_a_minute(h, m, s, refused):
    now = dt.datetime(2026, 10, 13, h, m, s, tzinfo=ET)
    assert (rd.refusal(now) is not None) is refused


def test_the_refusal_read_the_machines_local_clock_and_the_utc_date():
    """Eastern, not UTC and not the machine's zone: 11:35 ET is 15:35 UTC, and the same
    instant written in another zone is still refused. A weekend is not a weekday."""
    tokyo = dt.timezone(dt.timedelta(hours=9))
    assert rd.refusal(IN_SESSION.astimezone(tokyo)) is not None
    assert rd.refusal(IN_SESSION.astimezone(dt.UTC)) is not None
    saturday = dt.datetime(2026, 10, 17, 11, 35, tzinfo=ET)
    assert rd.refusal(saturday) is None
    with pytest.raises(ValueError, match="timezone-aware"):
        rd.refusal(dt.datetime(2026, 10, 13, 18, 0))


def test_the_command_refused_in_session_and_said_so(env, capsys):
    code = rd.main(["--data-dir", str(env.data)], now=IN_SESSION)
    out = capsys.readouterr().out
    assert code == 3 and out.startswith("REFUSED:") and "nothing was read or written" in out.lower()
    assert not env.report_dir.exists()


# ------------------------------------------------------------ the date
def test_the_report_was_dated_by_the_utc_day(tmp_path):
    """At 21:34 ET on Tuesday the UTC date is already Wednesday. The report, and the dates
    whose trips are tracked, are the market's Eastern dates."""
    env = Env(tmp_path)
    late = dt.datetime(2026, 10, 13, 21, 34, tzinfo=ET)
    assert late.astimezone(dt.UTC).date() == dt.date(2026, 10, 14)
    res = env.run(now=late.astimezone(dt.UTC))
    assert res.report_path.name == "2026-10-13.json"
    assert res.report["market_date"] == "2026-10-13"
    assert res.report["input_dates"] == ["2026-10-12", "2026-10-13"]


def test_yesterday_on_a_monday_was_an_empty_sunday():
    """The session before Monday is Friday, from the exchange calendar."""
    monday = dt.datetime(2026, 10, 19, 18, 0, tzinfo=ET)
    assert [d.isoformat() for d in rd.input_dates(monday)] == ["2026-10-16", "2026-10-19"]
    saturday = dt.datetime(2026, 10, 17, 12, 0, tzinfo=ET)
    assert [d.isoformat() for d in rd.input_dates(saturday)] == ["2026-10-16", "2026-10-17"]


# ------------------------------------------------------------ idempotence
def test_a_second_daily_run_duplicated_the_report(env):
    """A second run on the same date appended: a second report file, a doubled list of
    steps, or a track directory holding both runs' files.

    The report is ONE file named for the market date and rewritten whole; ``latest.json`` is
    a pointer, and a day's track directory holds only the newest run's files (a trade that
    closed between the runs gives a different run id, so the older pair is replaced).
    """
    first = env.run(now=AFTER)
    tracks = env.report_dir / "entry_track" / "2026-10-13"
    first_files = sorted(p.name for p in tracks.iterdir())
    assert len(first_files) == 2

    add_trip(env.ledger, 7, at(TODAY, 14, 0), at(TODAY, 14, 20))      # closed after run one
    second = env.run(now=AFTER + dt.timedelta(hours=1))
    third = env.run(now=AFTER + dt.timedelta(hours=2))

    assert sorted(p.name for p in env.report_dir.glob("*.json")) == ["2026-10-13.json",
                                                                     "latest.json"]
    assert len(third.report["steps"]) == 3
    second_files = sorted(p.name for p in tracks.iterdir())
    assert len(second_files) == 2 and second_files != first_files
    for p in tracks.iterdir():
        assert p.name in env.step(third, "entry_track")["facts"]["files"]
    assert env.step(second, "entry_track")["facts"]["superseded_files_removed"] == first_files

    def stable(report):
        """The report minus what is about THIS run: its clock, its timings, and which
        files it replaced."""
        body = {k: v for k, v in report.items()
                if k not in ("started_at", "generated_at", "seconds", "steps", "ledger")}
        body["ledger"] = {k: v for k, v in report["ledger"].items() if k != "seconds"}
        body["steps"] = [
            {k: ({a: b for a, b in v.items() if a != "superseded_files_removed"}
                 if k == "facts" else v)
             for k, v in s.items() if k not in ("seconds", "command")}
            for s in report["steps"]]
        return body
    assert stable(second.report) == stable(third.report), "the same inputs, a different report"
    pointer = json.loads((env.report_dir / "latest.json").read_text())
    assert pointer["report"] == "2026-10-13.json"
    assert first.report["market_date"] == third.report["market_date"]


def test_the_latest_pointer_moved_backwards(env):
    """A run for an earlier date (a catch-up, a clock set back) moved ``latest.json`` to the
    older report, and the page then showed yesterday's numbers as the newest."""
    env.run(now=AFTER)
    older = dt.datetime(2026, 10, 12, 18, 0, tzinfo=ET)
    env.run(now=older)
    assert sorted(p.name for p in env.report_dir.glob("*.json")) == [
        "2026-10-12.json", "2026-10-13.json", "latest.json"]
    pointer = json.loads((env.report_dir / "latest.json").read_text())
    assert pointer["report"] == "2026-10-13.json"


def test_a_failed_write_left_half_a_report_or_a_temp_behind(env, monkeypatch):
    """The report is whole or absent. A write that fails must not leave a partial file,
    nor a temporary name for the next reader to trip over."""
    real = os.replace

    def refuse(src, dst):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", refuse)
    res = env.run()
    monkeypatch.setattr(os, "replace", real)
    assert res.exit_code == rd.EXIT_UNWRITABLE and "could not be written" in res.error
    left = [p.name for p in env.report_dir.iterdir()] if env.report_dir.exists() else []
    assert not [n for n in left if n.endswith(".tmp") or n == "2026-10-13.json"], left


# ------------------------------------------------------------ the ledger
def test_the_research_daily_runner_wrote_to_the_live_ledger(env, monkeypatch):
    """The tools were handed the live ledger, or it was opened read-write to copy it.

    The ledger is read through one backup taken on a ``mode=ro`` connection, and every tool
    is handed THAT copy. A fake tool here writes a table into whatever ledger it is given
    (a tool that could): the live file must be byte-for-byte and mtime-for-mtime what it
    was, no argv may name it, and every connection to it must be a read-only URI.
    """
    env.write_fake("exit_arms", Fake(code=4, out=EXIT_OUT, body=(
        "import sqlite3 as _s\n"
        "_c = _s.connect(_arg('--sqlite'))\n"
        "_c.execute('CREATE TABLE IF NOT EXISTS written_by_a_tool (x)')\n"
        "_c.commit()\n_c.close()\n")))
    before = (hashlib.sha256(env.ledger.read_bytes()).hexdigest(), env.ledger.stat().st_mtime_ns)
    connects: list[tuple[str, bool]] = []
    real = sqlite3.connect

    def spy(database, *args, **kwargs):
        connects.append((str(database), bool(kwargs.get("uri"))))
        return real(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", spy)
    res = env.run()
    monkeypatch.undo()

    live = [(target, uri) for target, uri in connects if env.ledger.name in target]
    assert live, "the live ledger was never opened, so this test checks nothing"
    assert all(uri and "mode=ro" in target for target, uri in live), live
    after = (hashlib.sha256(env.ledger.read_bytes()).hexdigest(), env.ledger.stat().st_mtime_ns)
    assert after == before, "the live ledger changed"
    handed = [Path(c["argv"][c["argv"].index("--sqlite") + 1])
              for c in env.calls() if "--sqlite" in c["argv"]]
    assert len(handed) == 2
    for path in handed:
        assert path.name == "ledger.sqlite3" and path != env.ledger
        assert env.ledger.name not in str(path)
        assert not path.exists(), "the copy outlived the run"
    entry_track = next(c for c in env.calls() if c["tool"] == "entry_track")
    assert env.ledger.name not in " ".join(entry_track["argv"])
    check = sqlite3.connect(env.ledger)
    try:
        names = {r[0] for r in check.execute("SELECT name FROM sqlite_master")}
    finally:
        check.close()
    assert "written_by_a_tool" not in names
    assert res.report["ledger"]["copied"] is True


def test_an_uncopyable_ledger_was_reported_as_a_quiet_success(tmp_path):
    """A ledger that could not be copied ran no step, exited 0 and wrote a report that read
    as a day with nothing to say. It is a failure: every step is ``skipped`` with the reason
    and the run exits 1."""
    env = Env(tmp_path)
    env.ledger.unlink()
    res = env.run()
    assert env.calls() == []
    assert {s["status"] for s in res.report["steps"]} == {"skipped"}
    assert res.report["overall"] == "failed" and res.exit_code == 1
    assert "could not be copied" in res.report["ledger"]["error"]
    assert not env.ledger.exists(), "mode=ro created the missing ledger"


def test_an_unreadable_ledger_was_read_as_no_trades(tmp_path):
    """A file that is not a ledger read as 'no closed trips', and the tracker was called
    with nothing to do and reported ``no_data``. It is a failure with the reason."""
    env = Env(tmp_path)
    env.ledger.write_bytes(b"this is not a database" * 100)
    res = env.run()
    assert env.calls() == []
    assert res.report["overall"] == "failed" and res.exit_code == 1
    assert env.step(res, "entry_track")["status"] == "skipped"


@pytest.mark.parametrize("bad", ["#", "?", "%"])
def test_a_temp_directory_with_a_uri_character_broke_the_exit_arms_read(
        env, monkeypatch, tmp_path, bad):
    """The exit-arms replay opens ``file:{path}?mode=ro`` without percent-encoding, so a
    ledger copy under a TMPDIR holding ``#``, ``?`` or ``%`` was opened as another file (or an
    empty one was made at the cut name) and the step failed. The copy is made under the data
    directory's own scratch directory instead, and no path handed to a tool holds one."""
    unsafe = tmp_path / f"tmp{bad}dir"
    unsafe.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(unsafe))
    res = env.run()
    handed = [Path(c["argv"][c["argv"].index("--sqlite") + 1])
              for c in env.calls() if "--sqlite" in c["argv"]]
    assert len(handed) == 2, "both ledger readers should have been run"
    for path in handed:
        assert not (set("#?%") & set(str(path))), path
        assert str(env.data / "research_daily" / ".scratch") in str(path)
    assert res.report["ledger"]["copied"] is True and res.exit_code == 0
    assert not list(unsafe.iterdir()), "something was written under the unsafe directory"


def test_a_data_directory_with_a_uri_character_had_no_safe_place_for_the_copy(
        tmp_path, monkeypatch):
    """When neither the system temporary directory nor the data directory can carry the path
    unencoded, the ledger is not copied: every step is ``skipped`` with the reason and the run
    fails, instead of a tool reading whatever file the truncated path names."""
    env = Env(tmp_path / "x#y")
    unsafe = tmp_path / "t#mp"
    unsafe.mkdir()
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(unsafe))
    res = env.run()
    assert env.calls() == []
    ledger = res.report["ledger"]
    assert ledger["copied"] is False and "file: URI" in ledger["error"]
    assert {s["status"] for s in res.report["steps"]} == {"skipped"}
    assert res.report["overall"] == "failed" and res.exit_code == 1


def test_a_killed_run_left_its_ledger_copy_behind_for_ever(env, tmp_path):
    """A run killed before its cleanup left a ``research-daily-*`` directory holding a full
    copy of the ledger (205 MB on the live one), and nothing ever removed it. The next run
    sweeps only what is provably the runner's own and abandoned: a real directory, this
    runner's prefix, this user's, untouched for more than an hour, and whose owning process
    is gone. A concurrent run's directory, a younger one, another tool's, a file, and a
    symlink (never followed, so its target survives) are all left alone."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    old = time.time() - 2 * 3600
    finished = subprocess.Popen([sys.executable, "-c", "pass"])
    finished.wait()
    dead = str(finished.pid)

    def directory(name: str, *, owner: str | None, age: float = old) -> Path:
        path = scratch / name
        path.mkdir()
        (path / "ledger.sqlite3").write_bytes(b"x" * 1024)
        if owner is not None:
            (path / rd.OWNER_FILE).write_text(owner)
        os.utime(path, (age, age))
        return path

    directory("research-daily-abandoned", owner=dead)
    directory("research-daily-no-owner-file", owner=None)
    directory("research-daily-concurrent-run", owner=str(os.getpid()))
    directory("research-daily-younger-than-an-hour", owner=dead, age=time.time() - 600)
    directory("another-tools-directory", owner=dead)
    (scratch / "research-daily-a-file").write_text("not a directory")
    os.utime(scratch / "research-daily-a-file", (old, old))
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "precious").write_text("must survive")
    os.utime(outside, (old, old))     # old too: only the link itself may be what protects it
    link = scratch / "research-daily-a-symlink"
    link.symlink_to(outside, target_is_directory=True)
    os.utime(link, (old, old), follow_symlinks=False)

    res = env.run(scratch_dir=scratch)
    assert res.report["ledger"]["stale_copies_removed"] == [
        "research-daily-abandoned", "research-daily-no-owner-file"]
    assert sorted(p.name for p in scratch.iterdir()) == [
        "another-tools-directory", "research-daily-a-file", "research-daily-a-symlink",
        "research-daily-concurrent-run", "research-daily-younger-than-an-hour"]
    assert (outside / "precious").read_text() == "must survive"
    assert res.report["ledger"]["copied"] is True and res.exit_code == 0
    handed = [Path(c["argv"][c["argv"].index("--sqlite") + 1])
              for c in env.calls() if "--sqlite" in c["argv"]]
    assert all(p.parent.parent == scratch for p in handed), "the copy left the scratch parent"


def test_a_ledger_that_copied_but_was_not_a_ledger_was_read_as_no_trades(tmp_path):
    """The failed backup stops a file that is not a database (the test above). A valid sqlite
    file with none of the ledger's tables passes the copy, and only the tracker's own read can
    refuse it: that second guard had no test, and without it the tracker said ``no_data``
    (nothing to track) beside two tools that ran on a file with no trades in it."""
    env = Env(tmp_path)
    for suffix in ("", "-wal", "-shm"):
        Path(str(env.ledger) + suffix).unlink(missing_ok=True)
    con = sqlite3.connect(env.ledger)
    con.execute("CREATE TABLE unrelated (x)")
    con.commit()
    con.close()
    res = env.run()
    ledger = res.report["ledger"]
    assert ledger["copied"] is True, "the copy is what passed; the read is what must fail"
    assert ledger["error"] and "could not be read as a ledger" in ledger["error"]
    assert env.calls() == [], "a tool was run on a file that is not a ledger"
    assert {s["status"] for s in res.report["steps"]} == {"skipped"}
    assert env.step(res, "entry_track")["status"] == "skipped"
    assert res.report["overall"] == "failed" and res.exit_code == 1


def test_a_day_where_every_step_had_no_data_was_called_ok(tmp_path):
    """Three steps that each measured nothing read as ``ok`` overall: the named test for an
    empty step only asserted ``overall != ok`` with another step always below its floor.
    Nothing was measured, so the day is ``incomplete``, and still exit 0 (no step failed)."""
    older = dt.date(2026, 10, 9)
    env = Env(tmp_path, trips=[(at(older, 10, 0), at(older, 10, 30))])
    env.write_fake("entry_arms", Fake(code=4, out="NO FINDING: /x/parquet/option_book holds no "
                                                  "trading-day partition in range.\n"))
    env.write_fake("exit_arms", Fake(code=4, out="closed real lots: 0   trading days: 0\n"
                                                 "NO CLOSED WEBULL ROUND TRIPS WERE RECORDED\n"))
    res = env.run()
    assert {s["name"]: s["status"] for s in res.report["steps"]} == {
        "entry_arms": "no_data", "entry_track": "no_data", "exit_arms": "no_data"}
    assert res.report["overall"] == "incomplete"
    assert res.report["counts"]["no_data"] == 3 and res.exit_code == 0


# ------------------------------------------------------------ the classifiers
def _child(code, out="", err=""):
    return rd.Child(code, out, err, 0.1)


def test_a_signal_killed_tool_was_reported_as_an_exit_code():
    out = rd.classify_exit_arms(rd.Child(-9, "", "", 0.1))
    assert out.status == "failed" and "signal 9" in out.why


def test_a_below_the_floor_replay_was_reported_ok():
    """Exit 4 is INSUFFICIENT, not success: a description, not a finding."""
    out = rd.classify_exit_arms(_child(4, EXIT_OUT))
    assert out.status == "insufficient" and out.facts["closed_lots"] == 11
    assert rd.classify_exit_arms(_child(0, EXIT_OUT)).status == "ok"
    arms = rd.classify_entry_arms(_child(4, "wrote 14 record(s) and 1 fire(s) to /x/a.json\n"))
    assert arms.status == "insufficient" and arms.facts["records"] == 14
    withheld = rd.classify_entry_arms(_child(5, "wrote 14 record(s) and 1 fire(s) to /x/a.json\n"))
    assert withheld.status == "withheld"


def test_a_refusal_by_the_tool_was_reported_as_a_failure():
    """The replay declining to run (in session, a shut day, a changed registry) wrote
    nothing. It is ``refused`` with its own sentence, not a crash and not data."""
    said = ("REFUSED: Tue 13 Oct 11:35 ET is inside the trading day (09:30 to 16:05). This "
            "replay runs after the close on a trading day; nothing was read or written.\n")
    out = rd.classify_entry_arms(_child(3, said))
    assert out.status == "refused" and "inside the trading day" in out.why
    changed = rd.classify_entry_arms(_child(6, "REFUSED: /home/me/.trading-bot/entry_arms.json "
                                               "was written under registry abc and this run's "
                                               "is def. Nothing was written.\n"))
    # the report on disk is the operator's and keeps the path (it is what to move aside)
    assert changed.status == "refused" and "/home/me/.trading-bot/entry_arms.json" in changed.why


# The classifiers above are fed text the tests typed. These feed them what the REAL scripts
# print, run in-process with their own clock injected, so a reworded line in either tool
# fails here and not silently in the nightly report.
def _load(name: str, filename: str):
    """A script as a module under a name of this file's own, so another test's copy of the
    same script (registered in ``sys.modules`` under the script's name) is left alone."""
    probe = f"research_daily_probe_{name}"
    spec = importlib.util.spec_from_file_location(probe, ROOT / "scripts" / filename)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[probe] = mod
    spec.loader.exec_module(mod)
    return mod


def test_the_runner_read_the_real_entry_arms_report_wrongly(tmp_path, capsys):
    ra = _load("replay_entry_arms", "replay_entry_arms.py")
    from tests._entry_arms_support import DAY, OPEN_PX, drive_up, full_day, write_bars, write_book
    from tests._entry_arms_support import at as _at

    parquet, data, out = tmp_path / "parquet", tmp_path / "data", tmp_path / "entry_arms.json"
    base = ["--parquet", str(parquet), "--sqlite", str(tmp_path / "none.sqlite3"),
            "--data-dir", str(data), "--out", str(out)]
    after = _at(18, 0)

    code = ra.main(base, now=after)                      # no book at all
    got = rd.classify_entry_arms(_child(code, capsys.readouterr().out), out)
    assert code == 4 and got.status == "no_data" and "NO FINDING" in got.why

    code = ra.main(base, now=_at(11, 35))                # in session: the script's own refusal
    got = rd.classify_entry_arms(_child(code, capsys.readouterr().out), out)
    assert code == 3 and got.status == "refused" and "trading day" in got.why

    write_book(parquet, full_day(drive_up(DAY), day=DAY), day=DAY)
    write_bars(data, DAY, OPEN_PX)
    code = ra.main(base, now=after)
    printed = capsys.readouterr().out
    got = rd.classify_entry_arms(_child(code, printed), out)
    assert code == 4 and got.status == "insufficient", (code, printed[-600:])
    assert got.facts["records"] > 0 and got.facts["sessions_computed"] == 1
    assert got.facts["first_session"] == DAY.isoformat()


def test_the_runner_read_the_real_exit_arms_report_wrongly(capsys):
    ex = _load("replay_exit_arms", "replay_exit_arms.py")
    fixture = ROOT / "tests" / "fixtures" / "exit_arms_eleven_paths.json"
    code = ex.main(["--fixture", str(fixture)])
    got = rd.classify_exit_arms(_child(code, capsys.readouterr().out))
    assert code == 4 and got.status == "insufficient"
    assert got.facts["closed_lots"] == 11 and got.facts["trading_days"] >= 1


def test_the_runner_named_a_source_the_tool_does_not_read():
    """The provenance it records for each step is typed here; the tools' own constants are
    what they read. A tool that changes its venue or source must change this on purpose."""
    from tbot.shadow_learning.research import entry_arms as ea

    ex = _load("replay_exit_arms", "replay_exit_arms.py")
    assert rd.PROVENANCE["entry_arms"]["venue"] == ea.VENUE
    assert rd.PROVENANCE["entry_arms"]["source"] == ea.SOURCE
    assert rd.PROVENANCE["exit_arms"]["venue"] == ex.WEBULL
    assert rd.PROVENANCE["exit_arms"]["source"] == ex.WEBULL_BOOK_SOURCE
    assert set(rd.PROVENANCE) == set(rd.STEP_ORDER)
    for name in rd.STEP_ORDER:
        assert (ROOT / "scripts" / rd.SCRIPTS[name]).is_file(), name


def test_the_exit_arms_default_start_was_not_read_from_the_script(env):
    """``input_span.from`` was a typed date. It is the script's own default, read from its
    source, so a changed default is a changed report."""
    real = ROOT / "scripts" / "replay_exit_arms.py"
    assert rd._since_default(real) == "2026-09-28"
    assert rd._since_default(env.scripts / "does_not_exist.py") is None


# ------------------------------------------------------------ the page's reader
def _served(env, now):
    return rdr.served_view(env.data, now)


def test_the_research_report_was_served_with_no_age(env):
    """The report was served as a bare table: nothing said when it was written, which
    date it covers, or that a close had passed since. A dead runner then looked like
    yesterday's good numbers. Age, date and a stale flag are always served."""
    env.run(now=AFTER)
    fresh = _served(env, AFTER + dt.timedelta(minutes=30))
    assert fresh["available"] is True and fresh["market_date"] == "2026-10-13"
    assert fresh["input_dates"] == ["2026-10-12", "2026-10-13"]
    assert fresh["generated_at"] and fresh["generated_age_s"] is not None
    # the age is the injected 30 minutes plus however long the real run took between writing the report and
    # serving it; the upper bound was 100 s and failed under machine load (13 Oct, verifier finding F4)
    assert 1799 <= fresh["generated_age_s"] <= 1800 + 900 and fresh["stale"] is False

    next_evening = _served(env, dt.datetime(2026, 10, 14, 16, 30, tzinfo=ET))
    assert next_evening["stale"] is True
    assert any("since the last close" in r for r in next_evening["stale_reasons"])
    assert next_evening["generated_age_s"] > 20 * 3600
    # the morning after the run is not stale: no close has passed since it was written
    morning = _served(env, dt.datetime(2026, 10, 14, 8, 0, tzinfo=ET))
    assert morning["stale"] is False


def test_a_missing_research_report_was_served_as_an_empty_table(env):
    missing = _served(env, AFTER)
    assert missing["available"] is False and missing["status"] == "not_produced"
    assert "scripts/research_daily.py" in missing["why"] and missing["steps"] is None
    env.report_dir.mkdir(parents=True)
    (env.report_dir / "latest.json").write_text("{ not json")
    assert _served(env, AFTER)["status"] == "unreadable"
    env.run(now=AFTER)
    (env.report_dir / "2026-10-13.json").write_text(json.dumps({"kind": "other", "steps": []}))
    assert _served(env, AFTER)["status"] == "unreadable"
    (env.report_dir / "2026-10-13.json").unlink()
    assert _served(env, AFTER)["status"] == "not_produced"


def test_a_pointer_named_a_file_outside_the_report_directory(env):
    """``latest.json`` is data and names a file; a name with a path in it was followed, so a
    report-shaped file anywhere the process could read was served as the day's run."""
    res = env.run(now=AFTER)
    outside = env.data / "outside.json"
    outside.write_text(json.dumps(res.report))
    assert rdr.served_view(env.data, AFTER)["available"] is True
    for name in ("../outside.json", "/etc/hosts", "2026-10-13.json/../../outside.json", ""):
        (env.report_dir / "latest.json").write_text(json.dumps(
            {"schema": 1, "kind": rdr.POINTER_KIND, "report": name,
             "market_date": "2026-10-13", "generated_at": "x"}))
        got = rdr.served_view(env.data, AFTER)
        assert got["available"] is False and got["status"] == "unreadable", name


def test_the_served_report_leaked_an_absolute_path(env):
    """The page is reachable through a tunnel: a path is a username. The report on disk is
    the operator's and keeps what a person needs (the file to move aside); what is SERVED
    carries file names only, wherever a path could sit: a step's sentence, its facts and
    input span, its command, and the ledger's error."""
    env.write_fake("entry_arms", Fake(code=6, out="REFUSED: /Users/someone/.trading-bot/"
                                                  "entry_arms.json was written under registry "
                                                  "abc. Nothing was written.\n"))
    res = env.run(now=AFTER)
    assert "/Users/someone/.trading-bot/entry_arms.json" in env.step(res, "entry_arms")["why"]
    path = env.report_dir / "2026-10-13.json"
    doc = json.loads(path.read_text())
    doc["ledger"]["error"] = "could not open /Users/someone/.trading-bot/tbot.sqlite3"
    doc["steps"][1]["facts"]["wrote"] = "/Users/someone/.trading-bot/research_daily/x.jsonl"
    doc["steps"][1]["input_span"]["from_file"] = "/private/var/folders/xy/T/entries.json"
    doc["steps"][2]["why"] = "see /Users/someone/.trading-bot/logs/exit.txt for the rest"
    path.write_text(json.dumps(doc))
    body = json.dumps(rdr.served_view(env.data, AFTER))
    assert "/Users/" not in body and "/private/" not in body and str(env.root) not in body
    for kept in ("entry_arms.json", "tbot.sqlite3", "x.jsonl", "entries.json", "exit.txt"):
        assert kept in body, kept
    commands = [s["command"] for s in rdr.served_view(env.data, AFTER)["steps"] if s["command"]]
    assert commands and all("/" not in c.replace("scripts/", "") for c in commands), commands


def test_the_research_daily_endpoint_accepted_more_than_one_get(env):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    env.run(now=AFTER)      # the endpoint reads the wall clock; the file is what it serves
    client = TestClient(create_app(DashboardState(config={"data_dir": str(env.data)})))
    r = client.get("/api/research_daily")
    assert r.status_code == 200 and r.json()["available"] is True
    assert r.json()["generated_age_s"] is not None
    for verb in ("post", "put", "patch", "delete"):
        assert getattr(client, verb)("/api/research_daily").status_code == 405, verb
    empty = TestClient(create_app(DashboardState(config={"data_dir": str(env.root / "none")})))
    got = empty.get("/api/research_daily").json()
    assert got["available"] is False and got["why"]


def _draw(payload, tmp_path):
    from tests.page_harness import js, run_page

    return run_page(f"""
      renderResearchDaily({js(payload)});
      __out={{html:__els['researchdaily'].innerHTML,
              asof:__els['researchdaily-asof'].textContent,
              cls:__els['researchdaily-asof'].className,
              tag:__els['t-researchdaily'].textContent,
              note:__els['researchdaily-note'].textContent}};
    """, tmp_path=tmp_path)


def test_the_page_drew_a_run_with_no_age_and_a_stale_one_as_current(env, tmp_path):
    env.run(now=AFTER)
    fresh = _draw(_served(env, AFTER + dt.timedelta(minutes=30)), tmp_path)
    assert "ago" in fresh["asof"] and "2026-10-13" in fresh["asof"]
    assert "NOT CURRENT" not in fresh["asof"] and "warn" not in fresh["cls"]
    assert "Entry arms replay" in fresh["html"] and "INSUFFICIENT" in fresh["html"]
    assert "<button" not in fresh["html"] and "<form" not in fresh["html"]

    stale = _draw(_served(env, dt.datetime(2026, 10, 14, 16, 30, tzinfo=ET)), tmp_path)
    assert "NOT CURRENT" in stale["asof"] and "warn" in stale["cls"]
    assert "since the last close" in stale["asof"]


def test_the_page_drew_a_missing_run_as_a_run_that_found_nothing(env, tmp_path):
    out = _draw(_served(env, AFTER), tmp_path)
    assert "Not produced yet" in out["html"] and "<table" not in out["html"]
    assert "not a run that found nothing" in out["asof"] and out["tag"] == "not produced yet"
    dead = _draw(None, tmp_path)
    assert "did not answer" in dead["html"] and "nothing here is current" in dead["html"]
    assert dead["tag"] == "no reading"


def test_the_page_drew_a_failed_step_as_a_success(env, tmp_path):
    env.write_fake("exit_arms", Fake(code=1, err="Traceback\nValueError: bad\n"))
    env.write_fake("entry_arms", Fake(code=0, out="wrote 0 record(s) and 0 fire(s) to /x/a.json\n"))
    env.run(now=AFTER)
    out = _draw(_served(env, AFTER), tmp_path)
    assert "FAILED" in out["html"] and "var(--bad)" in out["html"]
    assert "NO DATA" in out["html"]
    assert re.search(r"failed", out["tag"]) and out["tag"].startswith("failed")


def test_the_page_drew_a_status_it_did_not_know(tmp_path):
    """The runner's vocabulary and the page's colour table were typed twice."""
    from tests.page_harness import run_page

    keys = run_page("__out=Object.keys(RD_STATUS);", tmp_path=tmp_path)
    assert sorted(keys) == sorted(rdr.STATUSES)


# ------------------------------------------------------------ structure
def _imports(path: Path) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            names.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


def test_the_dashboards_reader_could_run_or_write_something():
    """CLAUDE.md section 7: the dashboard is read-only. The module the endpoint imports
    cannot start a process, open a database, make a temporary file or call the runner."""
    banned = {"subprocess", "sqlite3", "tempfile", "shutil", "socket", "urllib", "requests",
              "tbot.research.research_daily", "tbot.broker", "tbot.app"}
    got = _imports(REPORT_MODULE)
    assert not (got & banned), got & banned
    tree = ast.parse(REPORT_MODULE.read_text())
    called = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    assert not (called & {"write_text", "write_bytes", "unlink", "mkdir", "replace", "rename",
                          "Popen", "system"}), called


def test_the_research_runner_can_place_no_order():
    """An analysis tool, off the trading path: no broker, no engine, no app, no model."""
    got = _imports(MODULE)
    assert not [m for m in got if m.startswith(("tbot.broker", "tbot.app", "tbot.engine",
                                                "tbot.llm", "tbot.models"))], got
    assert not (got & {"requests", "urllib", "httpx", "socket", "webull", "alpaca"})
    top_level = {n.module for n in ast.parse(MODULE.read_text()).body
                 if isinstance(n, ast.ImportFrom) and n.module}
    assert "tbot.research.entry_track" not in top_level, "the tracker is imported lazily"


def test_the_research_runner_is_actually_called_by_something():
    """A component that is built, tested and never called is not a feature: trace the call
    path from the command's own ``main``, and the reader's from the endpoint."""
    script = ast.parse(SCRIPT.read_text())
    imported = [n for n in script.body if isinstance(n, ast.ImportFrom)
                and n.module == "tbot.research.research_daily"]
    assert imported and {a.name for a in imported[0].names} >= {"main"}
    assert any(isinstance(n, ast.If) for n in script.body), "the script has no entry guard"

    tree = ast.parse(MODULE.read_text())
    calls: dict[str, set[str]] = {}
    for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
        names: set[str] = set()
        for c in ast.walk(fn):
            if isinstance(c, ast.Call):
                if isinstance(c.func, ast.Name):
                    names.add(c.func.id)
                elif isinstance(c.func, ast.Attribute):
                    names.add(c.func.attr)
        calls[fn.name] = names
    reachable: set[str] = set()
    frontier = ["main"]
    while frontier:
        cur = frontier.pop()
        if cur not in reachable:
            reachable.add(cur)
            frontier.extend(calls.get(cur, ()))
    for name in ("run_daily", "refusal", "input_dates", "snapshot_ledger", "tracked_entries",
                 "run_child", "classify_entry_arms", "classify_entry_track",
                 "classify_exit_arms", "_write_json_atomic", "_move_pointer",
                 "_prune_track_dir", "_since_default", "render"):
        assert name in reachable, f"nothing on the path from main() reaches {name}"

    api = ast.parse((ROOT / "src" / "tbot" / "web" / "api.py").read_text())
    handler = next(n for n in ast.walk(api) if isinstance(n, ast.FunctionDef)
                   and n.name == "research_daily")
    assert any(isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "served_view"
               for c in ast.walk(handler)), "the endpoint does not call the reader"


def test_the_page_never_fetched_the_research_report():
    from tests.test_dashboard_render import fetched_paths

    # LAYOUT C, group 1, step 8 (26 Nov 2026, his answer 9: "Stop the 8 unused data reads: yes"): the report has no panel on the page (it was
    # cut on 5 Nov 2026), so the page stopped reading the route. It stays served; tests/test_the_page_stopped_reading_what_nothing_draws.py
    # holds that the page does not read it and that the route is still there.
    assert not any(u.startswith("/api/data/research_daily") for u in fetched_paths())


def test_the_replay_cache_was_written_outside_the_data_directory(env):
    """``--out`` was left to the script's default (the home directory), so a data directory
    given with ``--data-dir`` still had the replay's cache written somewhere else."""
    env.run()
    arms = next(c for c in env.calls() if c["tool"] == "entry_arms")
    argv = arms["argv"]
    assert argv[argv.index("--out") + 1] == str(env.data / "entry_arms.json")
    assert argv[argv.index("--data-dir") + 1] == str(env.data)
    assert argv[argv.index("--parquet") + 1] == str(env.parquet)
    assert (env.data / "entry_arms.json").is_file()


# ------------------------------------------------------------ the real tools, end to end
def test_the_real_tools_were_never_run_by_the_runner(tmp_path):
    """The one run with the real scripts as children, on a synthetic book and ledger.

    The entry-arms replay keeps its own clock and refuses inside the trading day, so this
    asserts only what holds at any hour: the tracker and the exit arms ran for real and
    were classified from what they printed, and the arms step is a recorded outcome, never
    ``ok``, with the other two steps unaffected.
    """
    from tests.test_entry_track import _snaps, _walk, _write
    from tests.test_entry_track import at as tat

    data = tmp_path / "data"
    parquet = data / "parquet"
    _write(parquet, _snaps(tat(9, 58), tat(10, 35), _walk(tat(10, 0))))
    make_ledger(data / "tbot.sqlite3", [(at(TODAY, 10, 0), at(TODAY, 10, 30))])
    res = rd.run_daily(now=AFTER, data_dir=data, parquet_dir=parquet,
                       sqlite_path=data / "tbot.sqlite3")
    report = res.report
    steps = {s["name"]: s for s in report["steps"]}
    assert steps["entry_arms"]["status"] in {"refused", "no_data", "insufficient"}, steps
    assert steps["entry_track"]["status"] == "ok", steps["entry_track"]
    assert steps["entry_track"]["facts"]["entries_with_quotes"] == 1
    assert steps["exit_arms"]["status"] in {"insufficient", "no_data"}, steps["exit_arms"]
    assert all(s["nice"] == 19 for s in report["steps"])
    track_dir = data / "research_daily" / "entry_track" / "2026-10-13"
    assert sorted(p.suffix for p in track_dir.iterdir()) == [".jsonl", ".txt"]
    served = rdr.served_view(data, AFTER + dt.timedelta(minutes=5))
    assert served["available"] is True and [s["name"] for s in served["steps"]] == list(
        rd.STEP_ORDER)
    assert "/" not in (served["steps"][2]["command"] or "").replace("scripts/", "")


def test_the_defaults_were_not_the_configs(tmp_path, monkeypatch, capsys):
    """``--data-dir`` alone left the ledger and book at the config's own paths."""
    env = Env(tmp_path)
    captured: dict = {}

    def fake_run(**kw):
        captured.update(kw)
        return rd.DailyResult(None, None, "stop here", 3)

    monkeypatch.setattr(rd, "run_daily", fake_run)
    rd.main(["--data-dir", str(env.data)], now=AFTER)
    assert captured["data_dir"] == env.data
    assert captured["parquet_dir"] == env.data / "parquet"
    assert captured["sqlite_path"] == env.data / "tbot.sqlite3"
    rd.main(["--data-dir", str(env.data), "--sqlite", str(env.ledger)], now=AFTER)
    assert captured["sqlite_path"] == env.ledger
    capsys.readouterr()
