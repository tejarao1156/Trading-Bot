"""CADENCE-GUARD: reading the host's power state must never cost the loop a cycle.

**The mistake this prevents.** A guard that exists to protect a 60-second loop
from a slow host must not itself ask the host a slow question on that loop. This
repository has already lost 8 of 22 live cycles to a ``time.sleep`` honouring a
crawl delay (CLAUDE.md, "honour a crawl delay by not asking, never by waiting"),
and ``pmset`` is a process spawn that can hang on a loaded or waking machine.

**What these pin.** The power state (``pmset -g batt``) and the lid
(``ioreg -r -k AppleClamshellState -d1``) are read by two read-only commands with a
2-second timeout each, on a background thread, at most once every five minutes
(plus once after a detected wake), and cached. ``PowerReader.read`` never blocks and
never raises; a missing binary, a timeout, a non-zero exit or output nobody can
parse is ``unknown`` -- never "on AC with the lid open". No other subprocess is
started, no host setting is written, and no ``caffeinate`` is spawned.
"""
import ast
import datetime as dt
import pathlib
import subprocess
import threading
import time

import pytest

import tbot.ops.cadence as cadence
from tbot.ops.cadence import PowerReader, parse_ioreg_clamshell, parse_pmset_batt

BATTERY = ("Now drawing from 'Battery Power'\n"
           " -InternalBattery-0 (id=4653155)\t87%; discharging; 5:23 remaining present: true\n")
AC = ("Now drawing from 'AC Power'\n"
      " -InternalBattery-0 (id=4653155)\t100%; charged; 0:00 remaining present: true\n")
DESKTOP = "Now drawing from 'AC Power'\n"
SRC = pathlib.Path(cadence.__file__)


class Clock:
    """A wall clock a test advances; the cache ages on this, not on the monotonic."""

    def __init__(self):
        self.now = dt.datetime(2026, 10, 6, 14, 0, tzinfo=dt.UTC)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += dt.timedelta(seconds=seconds)


def _wait_for(predicate, seconds=3.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


# ------------------------------------------------------------------ parsing
def test_the_power_source_is_read_from_the_first_line():
    assert parse_pmset_batt(BATTERY).state == "battery"
    assert parse_pmset_batt(BATTERY).charge_pct == 87
    assert parse_pmset_batt(BATTERY).detail == "discharging"
    assert parse_pmset_batt(AC).state == "ac" and parse_pmset_batt(AC).charge_pct == 100
    assert parse_pmset_batt("Now drawing from 'UPS Power'\n").state == "ac"


def test_a_desktop_with_no_battery_has_an_unknown_charge_not_a_zero_charge():
    got = parse_pmset_batt(DESKTOP)
    assert got.state == "ac" and got.charge_pct is None


def test_output_nobody_can_read_is_unknown_never_ac():
    for text in (None, "", "   ", "pmset: command not found", "Now drawing from 'Solar'"):
        assert parse_pmset_batt(text).state == "unknown", text
    assert parse_pmset_batt("Now drawing from 'Battery Power'\n 150%;").charge_pct is None


def test_the_lid_is_closed_only_when_ioreg_says_yes():
    assert parse_ioreg_clamshell('  | |   "AppleClamshellState" = Yes\n') == "closed"
    assert parse_ioreg_clamshell('  | |   "AppleClamshellState" = No\n') == "open"
    for text in (None, "", "no such key", '"AppleClamshellState" = Maybe'):
        assert parse_ioreg_clamshell(text) == "unknown", (
            f"{text!r} was read as an open lid: the optimistic default CLAUDE.md 2 forbids")


# --------------------------------------------------- never on the hot path
def test_a_pmset_timeout_stalled_the_cycle():
    """A ``pmset`` that hangs for the whole test must not delay ``read`` by a tick."""
    release = threading.Event()
    calls = []

    def hanging():
        calls.append("pmset")
        release.wait(10.0)
        return BATTERY

    reader = PowerReader(runner=hanging, lid_runner=lambda: None, clock=Clock())
    started = time.monotonic()
    first = reader.read()
    second = reader.read()
    elapsed = time.monotonic() - started
    try:
        assert elapsed < 0.5, f"read() waited {elapsed:.2f}s on a hung pmset"
        assert first.state == "unknown" and second.state == "unknown"
        assert _wait_for(lambda: len(calls) == 1)
        assert len(calls) == 1, "a second read started a second pmset while one was in flight"
    finally:
        release.set()
    assert _wait_for(lambda: reader.read().state == "battery")


def test_a_runner_that_raises_reads_as_unknown_and_never_reaches_the_caller():
    def boom():
        raise RuntimeError("pmset fell over")

    reader = PowerReader(runner=boom, lid_runner=boom, clock=Clock())
    state = reader.refresh_now()
    assert state.state == "unknown" and state.lid == "unknown"
    assert reader.read().state == "unknown"


def test_the_power_state_is_asked_at_most_once_every_five_minutes():
    clock, calls = Clock(), []

    def runner():
        calls.append(clock.now)
        return AC

    reader = PowerReader(runner=runner, lid_runner=lambda: None, clock=clock)
    reader.refresh_now()
    for _ in range(20):                              # twenty polls in the next 4 minutes
        clock.advance(11.0)
        reader.read()
    time.sleep(0.1)
    assert len(calls) == 1, f"pmset was run {len(calls)} times inside five minutes"
    clock.advance(120.0)                             # past five minutes
    reader.read()
    assert _wait_for(lambda: len(calls) == 2)
    clock.advance(10.0)
    reader.read()
    time.sleep(0.1)
    assert len(calls) == 2


def test_a_wake_makes_the_next_read_refresh_whatever_the_age():
    clock, calls = Clock(), []
    reader = PowerReader(runner=lambda: calls.append(1) or AC, lid_runner=lambda: None,
                         clock=clock)
    reader.refresh_now()
    reader.read()
    time.sleep(0.05)
    assert len(calls) == 1
    reader.invalidate()
    reader.read()
    assert _wait_for(lambda: len(calls) == 2)


def test_the_cache_ages_on_the_wall_clock_so_a_night_asleep_refreshes_it():
    clock, calls = Clock(), []
    reader = PowerReader(runner=lambda: calls.append(1) or BATTERY, lid_runner=lambda: None,
                         clock=clock)
    reader.refresh_now()
    clock.advance(9 * 3600.0)                        # the monotonic clock saw none of it
    reader.read()
    assert _wait_for(lambda: len(calls) == 2)


def test_the_lid_and_the_power_are_one_reading():
    reader = PowerReader(runner=lambda: BATTERY,
                         lid_runner=lambda: '"AppleClamshellState" = Yes', clock=Clock())
    state = reader.refresh_now()
    assert (state.state, state.charge_pct, state.lid) == ("battery", 87, "closed")
    # pmset failing does not throw the lid reading away, and the lid failing does not
    # throw the power reading away.
    only_lid = PowerReader(runner=lambda: None,
                           lid_runner=lambda: '"AppleClamshellState" = No', clock=Clock())
    assert (only_lid.refresh_now().state, only_lid.read().lid) == ("unknown", "open")


# -------------------------------------------------- the real subprocess calls
@pytest.fixture
def spawned(monkeypatch):
    calls = []

    def fake_run(argv, **kwargs):
        calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout="out", stderr="")

    monkeypatch.setattr(cadence.subprocess, "run", fake_run)
    monkeypatch.setattr(cadence, "_binary", lambda name: f"/usr/bin/{name}")
    return calls


def test_pmset_runs_read_only_with_a_two_second_timeout(_no_test_spawns_pmset, spawned):
    real_pmset, real_ioreg = _no_test_spawns_pmset
    assert real_pmset() == "out" and real_ioreg() == "out"
    (pm_argv, pm_kw), (io_argv, io_kw) = spawned
    assert pm_argv == ["/usr/bin/pmset", "-g", "batt"]
    assert io_argv == ["/usr/bin/ioreg", "-r", "-k", "AppleClamshellState", "-d1"]
    for kw in (pm_kw, io_kw):
        assert kw["timeout"] == 2.0, "a power read without a 2 s timeout can hang the host's patience"
        assert kw["capture_output"] is True and kw["stdin"] == subprocess.DEVNULL
        assert kw.get("shell") in (None, False)


def test_a_pmset_that_times_out_or_is_missing_or_fails_is_none(_no_test_spawns_pmset, monkeypatch):
    real_pmset, real_ioreg = _no_test_spawns_pmset
    monkeypatch.setattr(cadence, "_binary", lambda name: f"/usr/bin/{name}")

    def timeout(argv, **kw):
        raise subprocess.TimeoutExpired(argv, kw["timeout"])

    for exc in (timeout, lambda a, **k: (_ for _ in ()).throw(FileNotFoundError("pmset")),
                lambda a, **k: (_ for _ in ()).throw(PermissionError("no")),
                lambda a, **k: subprocess.CompletedProcess(a, 1, stdout="x", stderr="")):
        monkeypatch.setattr(cadence.subprocess, "run", exc)
        assert real_pmset() is None and real_ioreg() is None
    monkeypatch.setattr(cadence, "_binary", lambda name: None)
    assert real_pmset() is None, "an absent binary must read as unknown, not raise"


def test_the_only_process_this_module_can_start_is_the_one_read_only_call():
    """By AST: one ``subprocess.run`` call site, no shell, no ``Popen``, no
    ``os.system``; and none of the strings that would change the host."""
    tree = ast.parse(SRC.read_text())
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)]
    spawns = [c for c in calls if isinstance(c.func, ast.Attribute)
              and c.func.attr in {"run", "Popen", "call", "check_output", "check_call",
                                  "system", "popen", "spawn", "exec"}
              and isinstance(c.func.value, ast.Name) and c.func.value.id in {"subprocess", "os"}]
    assert len(spawns) == 1, [ast.dump(c.func) for c in spawns]
    constants = {n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and isinstance(n.value, str)
                 and len(n.value) < 60}
    forbidden = {"caffeinate", "sudo", "disablesleep", "setsleep", "-a", "pmset -a"}
    assert not (constants & forbidden), constants & forbidden
    assert {"-g", "batt", "-r", "-k", "AppleClamshellState", "-d1"} <= constants
    assert "shell=True" not in SRC.read_text().replace(" ", "")


def test_nothing_in_a_cycle_waits_on_the_power_reader():
    """``observe`` never touches it; ``snapshot`` only reads the cache."""
    from tbot.ops.cadence import CadenceMonitor
    from tests._cadence_support import TEN_AM
    from tests._host_sleep_support import FakeHost

    release = threading.Event()
    reader = PowerReader(runner=lambda: release.wait(10.0) and BATTERY,
                         lid_runner=lambda: None, clock=Clock())
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor({"cycle_seconds": 60}, clock=host, power=reader)
    started = time.monotonic()
    for _ in range(5):
        mon.observe(host()[0])
        host.run(60.0)
        mon.snapshot()
    elapsed = time.monotonic() - started
    release.set()
    assert elapsed < 1.0, f"a cycle waited {elapsed:.2f}s on the power reader"
