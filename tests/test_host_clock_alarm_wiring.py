"""HOST-CLOCK-ALARM (25 Nov 2026), the loop: the one tail step, its budget, its guards and its reach.

The alarm is record only. It runs after the tick as a class-O tail step (skipped on a late cycle, forced after five skips: its cursor loses
nothing); nothing that trades can import it. The page and the review have their own files (``test_host_clock_alarm_page.py`` and
``test_host_clock_alarm_review.py``). Every test is named after the way it goes wrong.
"""
from __future__ import annotations

import ast
import inspect
import logging
import re
import textwrap
from pathlib import Path

import pytest
from _host_clock_support import ROOT, add_fill, new_ledger, rows_today

import tbot
import tbot.app as app_module
from tbot.app import TAIL_LOCAL_MIN_ROOM_S, TAIL_MAX_CONSECUTIVE_SKIPS, Application, build
from tbot.ops import clock_lead as cl
from tests._order_sites import assert_order_sites
from tests.test_cycle_tail_budget import AT, Rig

SRC = ROOT / "src" / "tbot"


def test_the_code_under_test_is_this_checkout():
    assert Path(tbot.__file__).resolve().is_relative_to(SRC.resolve().parent), tbot.__file__


@pytest.fixture()
def handler():
    """The application's own logger, because a caplog handler can be dropped by ``build``."""
    seen: list[logging.LogRecord] = []

    class _Keep(logging.Handler):
        def emit(self, record):
            seen.append(record)

    keep = _Keep(level=logging.DEBUG)
    app_module.log.addHandler(keep)
    old = app_module.log.level
    app_module.log.setLevel(logging.DEBUG)
    yield seen
    app_module.log.removeHandler(keep)
    app_module.log.setLevel(old)




class _Watch:
    """A watch that records that it was stepped, and with what."""

    def __init__(self, calls: list, reading: cl.ClockReading | None = None) -> None:
        self.calls, self.reading, self.nows = calls, reading, []

    def step(self, now):
        self.calls.append("watch.step")
        self.nows.append(now)
        return self.reading or cl.ClockReading(state="unknown", as_of=now)




# ============================================================================ the loop
def test_the_clock_check_ran_before_the_tick():
    """After the tick, so a ledger read can never sit in front of an exit or an entry; after the learning archive's sweep; once; in its own
    ``try`` that logs and never re-raises; a class-O step with the local room, resumable."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(Application.run_once)))
    first: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            first.setdefault(node.func.attr, node.lineno)
    order = ["tick", "_run_big_moves_nightly", "_run_state_archive", "_run_host_clock_watch", "publish_cycle", "_mirror_ledger"]
    assert [n for n in order if n not in first] == []
    lines = [first[n] for n in order]
    assert lines == sorted(lines), {n: first[n] for n in order}

    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and ast.unparse(n).startswith("self._run_host_clock_watch(")]
    assert len(calls) == 1
    tries = [n for n in ast.walk(tree) if isinstance(n, ast.Try)
             and any(ast.unparse(c).startswith("self._run_host_clock_watch(") for b in n.body for c in ast.walk(b)
                     if isinstance(c, ast.Call))]
    assert len(tries) == 1
    assert ast.unparse(tries[0].handlers[0].type) == "Exception"
    assert not any(isinstance(n, ast.Raise) for n in ast.walk(tries[0].handlers[0]))
    block = ast.unparse(tries[0])
    assert "_tail_may_run('clock_lead'" in block and "TAIL_LOCAL_MIN_ROOM_S" in block and "resumable=True" in block
    assert "self._step('clock_lead')" in block and "log.exception" in block


def test_a_clock_check_that_raised_stopped_the_cycle(monkeypatch, handler):
    rig = Rig(monkeypatch, tick_s=10.0)
    rig.app.host_clock_watch = _Watch(rig.calls)

    def boom(*a, **k):
        raise RuntimeError("the clock check fell over")

    rig.app._run_host_clock_watch = boom                    # type: ignore[method-assign]
    assert rig.cycle() is not None
    for name in ("_settle_postmortems", "_record_observability", "_learn", "_mirror_ledger"):
        assert name in rig.calls, f"{name} was lost to a raising clock check"
    assert any("host clock check failed" in r.getMessage() for r in handler)


def test_a_watch_that_raised_stopped_the_cycle(monkeypatch, handler):
    """The watch's own step is guarded too: a raise out of it reaches the step's ``try`` and the cycle goes on."""
    rig = Rig(monkeypatch, tick_s=10.0)

    class Boom:
        def step(self, now):
            raise RuntimeError("the watch fell over")

    rig.app.host_clock_watch = Boom()
    assert rig.cycle() is not None and "_mirror_ledger" in rig.calls
    assert any("host clock check failed" in r.getMessage() for r in handler)


def test_the_clock_check_ran_with_no_room_left(monkeypatch):
    """A tick of 57 s leaves no room (the reserve is 3 s): the check is skipped; with room it runs once, with the cycle's own clock."""
    late = Rig(monkeypatch, tick_s=57.0)
    late.app.host_clock_watch = _Watch(late.calls)
    late.cycle()
    assert "watch.step" not in late.calls, "the check ran with no room"

    fine = Rig(monkeypatch, tick_s=10.0)
    watch = _Watch(fine.calls)
    fine.app.host_clock_watch = watch
    fine.cycle()
    assert fine.calls.count("watch.step") == 1 and watch.nows == [AT]


def test_a_skipped_clock_check_was_never_forced(monkeypatch):
    """Resumable: skipped five cycles in a row, then run on the next (its cursor loses nothing, and an alarm that a starved loop never
    runs is not an alarm), and the count starts again."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.app.host_clock_watch = _Watch(rig.calls)
    ran_on = []
    for n in range(1, TAIL_MAX_CONSECUTIVE_SKIPS + 3):
        rig.calls.clear()
        rig.cycle()
        if "watch.step" in rig.calls:
            ran_on.append(n)
    assert ran_on == [TAIL_MAX_CONSECUTIVE_SKIPS + 1], ran_on
    assert TAIL_LOCAL_MIN_ROOM_S == 4.0


def test_the_clock_step_was_missing_from_the_cycle_late_line(monkeypatch, handler):
    """A skipped or slow clock check is named in the one ``cycle_late:`` line, as every other tail step is."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.app.host_clock_watch = _Watch(rig.calls)
    rig.cycle()
    late = [r.getMessage() for r in handler if r.getMessage().startswith("cycle_late:")]
    assert late and "clock_lead" in late[0], late


def test_a_cycle_with_no_clock_watch_called_one(monkeypatch):
    rig = Rig(monkeypatch, tick_s=10.0, dashboard=True)
    assert rig.app.host_clock_watch is None
    rig.cycle()
    assert rig.app._tail_streaks.get("clock_lead", 0) == 0
    assert rig.app.dashboard.host_clock_status is None, "a reading appeared with no watch"


def test_the_clock_reading_never_reached_the_page(monkeypatch):
    """The loop publishes the watch's reading into ``DashboardState.host_clock_status`` every cycle it runs the step; the page reads
    nothing else and asks the ledger nothing."""
    rig = Rig(monkeypatch, tick_s=10.0, dashboard=True)
    conn = new_ledger()
    for row in rows_today(n=2, lead=6.0):
        add_fill(conn, row)
    rig.app.host_clock_watch = cl.HostClockWatch(conn)
    rig.cycle()
    status = rig.app.dashboard.host_clock_status
    assert status["state"] == "fast" and status["fills"] == 2 and status["as_of"] == AT.isoformat(), status
    assert 5.9 < status["offset_lo_s"] < 6.1


def test_a_reporting_process_ran_the_clock_check(monkeypatch):
    """A process that only reports (``--status``) builds no watch and runs no step."""
    rig = Rig(monkeypatch, tick_s=10.0, dashboard=True)
    rig.app.host_clock_watch = _Watch(rig.calls)
    rig.app.read_only = True
    rig.cycle()
    assert "watch.step" not in rig.calls and rig.app.dashboard.host_clock_status is None


# ============================================================================ built, and called
def test_the_clock_watch_was_built_and_never_called(tmp_path):
    """The call path from the entry point: ``build`` makes the watch over the bot's own connection and the shared write lock and hands it
    to the application; ``run_once`` calls it once. A reporting build makes none."""
    build_src = inspect.getsource(build)
    assert "HostClockWatch(conn, write_lock())" in build_src and "host_clock_watch=host_clock_watch" in build_src
    assert "None if read_only" in build_src.split("HostClockWatch(")[0].splitlines()[-1], "a reporting build made a watch"

    app = build({"TBOT_DATA_DIR": str(tmp_path / "paper"), "TBOT_DRY_RUN": "false"})
    try:
        assert isinstance(app.host_clock_watch, cl.HostClockWatch)
        assert app.host_clock_watch._conn is app.conn
    finally:
        app.close()
    reporter = build({"TBOT_DATA_DIR": str(tmp_path / "report"), "TBOT_DRY_RUN": "false"}, read_only=True)
    try:
        assert reporter.host_clock_watch is None
    finally:
        reporter.close()


def test_the_clock_alarm_reached_a_decision(monkeypatch):
    """The same cycles with a watch in state ``fast`` and with none give the same calls, the same results and the same engine
    inputs; the order sites of the engine and of the application are the base's (3 and 2; 0 and 4); only ``tbot.app`` imports the
    module; a fresh interpreter that imports the engine, the risk rules and the proposers loads none of it."""
    def run(with_watch: bool):
        rig = Rig(monkeypatch, tick_s=10.0, dashboard=True)
        seen = []
        real = rig.engine.tick
        rig.engine.tick = lambda at: (seen.append(at), real(at))[1]                # type: ignore[method-assign]
        if with_watch:
            conn = new_ledger()
            for row in rows_today(n=3, lead=8.0):
                add_fill(conn, row)
            rig.app.host_clock_watch = cl.HostClockWatch(conn)
        results = [rig.cycle() for _ in range(3)]
        return rig.calls, seen, results

    off_calls, off_seen, off_results = run(False)
    on_calls, on_seen, on_results = run(True)
    assert (on_calls, on_seen, on_results) == (off_calls, off_seen, off_results)

    engine = (SRC / "engine.py").read_text()
    app_text = (SRC / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app_text)

    importers = sorted(p.relative_to(SRC).as_posix() for p in SRC.rglob("*.py") if p.name != "clock_lead.py"
                       and re.search(r"^\s*(from|import) tbot\.ops\.clock_lead|^\s*from tbot\.ops import .*clock_lead",
                                     p.read_text(), re.M))
    assert importers == ["app.py", "research/host_clock_lines.py"], importers

    import json
    import os
    import subprocess
    import sys
    code = ("import sys, json\n"
            "import tbot.engine, tbot.risk.rules, tbot.paper_trading.compute.long_term, tbot.shadow_learning.compute.signal_desk\n"
            "print(json.dumps(sorted(m for m in sys.modules if 'clock_lead' in m or 'host_clock_lines' in m)))\n")
    env = {k: v for k, v in {**os.environ, "PYTHONPATH": str(SRC.parent)}.items() if k in ("PATH", "HOME", "PYTHONPATH")}
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, env=env, cwd=str(ROOT), check=True)
    assert json.loads(out.stdout.strip().splitlines()[-1]) == [], out.stdout


def test_the_clock_step_method_reached_past_the_watch_and_the_page():
    """``Application._run_host_clock_watch`` reads the watch and writes one dashboard field; it names no engine, no broker, no ledger."""
    method = ast.unparse(ast.parse(textwrap.dedent(inspect.getsource(Application._run_host_clock_watch))))
    for word in ("engine", "broker", "submit", "conn", "execute", "config"):
        assert word not in method.replace("host_clock_status", ""), word
    assert "host_clock_status" in method and ".step(" in method


def test_the_clock_fresh_bid_limit_drifted_from_the_exits():
    """The module's copy of the exits' 30 s bound and the exits' own number are one number."""
    exits = (SRC / "risk" / "exits.py").read_text()
    exits_limit = float(re.search(r"trail_max_quote_age_s: float = ([0-9.]+)", exits).group(1))
    assert exits_limit == cl.FRESH_BID_LIMIT_S


