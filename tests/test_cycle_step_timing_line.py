"""N2 (19 Nov 2026): a cycle that starts late says which step was slow.

On 18 Nov five cycles were late and the log named no step: the tick's end and the history write's
last line were all it held, and 44 to 70 seconds sat between them. The cycle now times each step
(wall and thread CPU seconds, with sub-steps), and when the cycle ran longer than its seconds, or a
step was skipped for lack of time, writes ONE warning line that names the slowest steps first.

Nothing sleeps: the tail's clocks are fakes that each stage spy moves. Every test is named after the
way the line goes wrong.
"""
from __future__ import annotations

import ast
import inspect
import logging
import textwrap

import pytest

import tbot.app as app_module
from tbot.app import Application
from tests.test_cycle_tail_budget import FakeClock, Rig, handler  # noqa: F401  (a fixture)


def _line(seen: list[logging.LogRecord]) -> str:
    lines = [r.getMessage() for r in seen if r.getMessage().startswith("cycle_late:")]
    assert len(lines) == 1, f"expected exactly one cycle_late line, got {lines}"
    return lines[0]


def test_a_late_cycle_did_not_say_which_step_was_slow(monkeypatch, handler):  # noqa: F811
    """The mistake: five late cycles and a log that cannot split the stall. One step takes 40
    seconds; the line is one WARNING that starts ``cycle_late:`` and names that step first with its
    seconds, the tick and the total."""
    rig = Rig(monkeypatch, tick_s=30.0, costs={"_record_refusals": 40.0})
    rig.cycle()
    line = _line(handler)
    record = next(r for r in handler if r.getMessage() == line)
    assert record.levelno == logging.WARNING
    assert "ran 70.0 s against 60 s" in line, line
    assert "10 s late" in line, line
    assert "Tick 30.0 s" in line, line
    after = line.split("After the tick, slowest first:")[1]
    assert after.strip().startswith("refusals 40.0 s"), line


def test_a_normal_cycle_wrote_a_late_line(monkeypatch, handler):  # noqa: F811
    """A cycle that ran 20 of its 60 seconds writes nothing: a line on every cycle would bury the one
    that matters."""
    rig = Rig(monkeypatch, tick_s=18.0, costs={"_record_history": 2.0})
    rig.cycle()
    assert not [r for r in handler if r.getMessage().startswith("cycle_late:")]
    assert rig.app.last_cycle_steps, "the steps of a normal cycle were not kept for a test or a page"
    names = [s[0] for s in rig.app.last_cycle_steps]
    assert "tick" in names and "history" in names


def test_the_history_step_hid_its_own_substeps(monkeypatch, handler):  # noqa: F811
    """44 to 70 seconds sat inside the history write on 18 Nov and the log could not split it. The
    line names the slow SUB-step of the history write, not only ``history``."""
    rig = Rig(monkeypatch, tick_s=20.0)
    app = rig.app
    del app._record_history                                # the real method times its sub-steps
    app.engine.last_snapshot = None
    app.conn = None
    app._record_news = lambda result: rig.clock.advance(55.0)
    app._record_signal_readings = lambda result, snap: rig.clock.advance(1.0)
    app._record_premarket_volume_flag = lambda result: None
    rig.cycle()
    line = _line(handler)
    assert "history 56.0 s" in line, line
    assert "history.news 55.0 s" in line, line
    assert "history.signal_readings 1.0 s" in line, line


def test_a_skipped_step_looked_like_a_slow_one(monkeypatch, handler):  # noqa: F811
    """A step skipped for lack of time took no seconds and must not be listed among the steps that
    ran; it has its own sentence."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.cycle()
    line = _line(handler)
    ran, skipped = line.split("Skipped for lack of time:")
    assert "lab" not in ran.split("After the tick, slowest first:")[1], line
    assert "lab (1 in a row)" in skipped, line
    assert "watcher (1 in a row)" in skipped and "mirror (1 in a row)" in skipped, line


def test_a_skip_count_said_one_in_a_row_every_time(monkeypatch, handler):  # noqa: F811
    """The count in the line is the streak: the second late cycle in a row says 2."""
    rig = Rig(monkeypatch, tick_s=58.0)
    rig.cycle()
    handler.clear()
    rig.cycle()
    assert "lab (2 in a row)" in _line(handler)


def test_the_line_hid_the_other_clock_and_the_watchdog(monkeypatch, handler):  # noqa: F811
    """The 300 second watchdog logged no stall in 18 Nov's five-minute gap, and the log could not say
    whether the host's wall clock and the monotonic clock agreed. The line carries both clocks and
    the watchdog's stall count."""
    rig = Rig(monkeypatch, tick_s=61.0)
    rig.app.watchdog.stalls = 2
    rig.cycle()
    line = _line(handler)
    assert "Wall clock 61.0 s, monotonic 61.0 s" in line, line
    assert "Watchdog stalls 2" in line, line
    assert "Load 1 min" in line, line


def test_the_wall_clock_and_the_monotonic_clock_were_not_compared(monkeypatch, handler):  # noqa: F811
    """A host that slept inside the cycle: the monotonic clock did not advance, the wall clock did.
    Both are in the line, so a sleep reads as a sleep and not as a slow step."""
    rig = Rig(monkeypatch, tick_s=61.0)
    walls = iter([1_790_000_000.0, 1_790_000_300.0])

    def wall():
        return next(walls, 1_790_000_300.0)

    monkeypatch.setattr(app_module, "_tail_wall", wall)
    rig.cycle()
    line = _line(handler)
    assert "Wall clock 300.0 s, monotonic 61.0 s" in line, line


def test_a_line_longer_than_a_log_line_could_hold(monkeypatch, handler):  # noqa: F811
    """Thirty steps and nine sub-steps must still be one short line: the six slowest steps, three
    sub-steps each, and a count of the rest."""
    rig = Rig(monkeypatch, tick_s=61.0)
    app = rig.app
    del app._record_history
    app.conn = None
    app._record_news = lambda result: None
    app._record_signal_readings = lambda result, snap: None
    app._record_premarket_volume_flag = lambda result: None
    rig.cycle()
    line = _line(handler)
    assert len(line) < 1200, len(line)
    assert "others" in line, line


def test_the_step_timer_raised_into_the_cycle(monkeypatch):
    """A timer that fails costs the cycle nothing: ``_step`` outside a cycle is a no-op, a name that
    cannot be timed is not an error, and a clock that raises leaves ``run_once`` returning."""
    bare = Application.__new__(Application)
    with bare._step("anything"):
        pass
    rig = Rig(monkeypatch, tick_s=1.0)
    monkeypatch.setattr(app_module, "_tail_cpu", lambda: 1 / 0)
    assert rig.cycle() is not None


def test_the_step_timer_changed_the_order_of_the_stages():
    """The first-call order of the stages in ``run_once`` is the old order, and each A and B stage is
    still inside its own ``try`` (two existing tests read this from the source:
    ``test_premarket_wiring`` and ``test_the_postmortem_was_computed_and_nobody_ran_it``)."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(Application.run_once)))
    first: dict[str, int] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            first.setdefault(node.func.attr, node.lineno)
    assert (first["tick"] < first["_record_history"] < first["_record_premarket"]
            < first["_settle_postmortems"] < first["_record_observability"])

    guarded = ["_record_history", "_record_premarket", "_record_macd_rsi", "_run_macd_rsi_watcher",
               "_settle_postmortems", "_record_observability", "_run_lab",
               "_run_parameter_candidates", "_learn", "_run_parameter_tuner_nightly",
               "_run_vrp_shadow", "_run_shadow_auto_promotion", "_run_drive_earn_back_nightly",
               "_resolve_shadow_due", "_mirror_ledger"]
    for name in guarded:
        tries = [n for n in ast.walk(tree) if isinstance(n, ast.Try)
                 and any(isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute)
                         and c.func.attr == name for b in n.body for c in ast.walk(b))]
        assert tries, f"{name} is no longer inside a try"


def test_the_watchdog_thread_was_never_started():
    """Loop brief Q3: the watchdog logged no stall in 18 Nov's five-minute gap, and whether its watch
    thread started was never checked. Every way the bot loops (the plain loop and the served one)
    starts it: a loop that is only checked from inside itself cannot see its own hang."""
    src = inspect.getsource(app_module)
    tree = ast.parse(src)
    callers = {}
    for fn in tree.body:
        if isinstance(fn, ast.FunctionDef) and fn.name in ("_run_loop", "_serve"):
            callers[fn.name] = [n for n in ast.walk(fn) if isinstance(n, ast.Call)
                                and isinstance(n.func, ast.Name) and n.func.id == "_watch"]
    assert set(callers) == {"_run_loop", "_serve"}
    for name, calls in callers.items():
        assert len(calls) == 1, f"{name} does not start the watchdog thread exactly once"


def test_the_constants_are_module_level_and_not_dials():
    """Module constants, not locked to paper in code: there is no settings row and no ``TBOT_*``
    variable for them (the entry says so; a prod profile inherits them). A row would be a new dial
    nobody pinned."""
    from tbot.config import DEFAULTS

    for name in ("TAIL_RESERVE_S", "TAIL_NETWORK_MIN_ROOM_S", "TAIL_LOCAL_MIN_ROOM_S",
                 "TAIL_MAX_CONSECUTIVE_SKIPS", "LATE_LINE_TOLERANCE_S"):
        assert hasattr(app_module, name), name
        assert name.lower() not in DEFAULTS, name


def test_the_fake_clock_is_the_tails_clock():
    """The tests patch ``_tail_clock``; the production one is the monotonic clock."""
    import time

    assert abs(app_module._tail_clock() - time.monotonic()) < 5.0
    assert FakeClock()() == 5000.0
    _ = pytest
