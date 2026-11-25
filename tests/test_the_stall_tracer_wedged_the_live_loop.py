"""STALL-TRACER-OFF (25 Nov 2026): the stall tracer (N2b, W2-MONEY M-6) wedged the live bot.

At 02:46 ET on Wed 25 Nov 2026 ``faulthandler``'s dump thread hung inside CPython while it wrote the stack of
the dashboard's thread: the log line stops after ``fastapi/routing.py"`` with no line number, and a native sample of
the live process 40 minutes later showed that one thread at 100 percent inside ``_Py_DumpTracebackThreads`` ->
``PyUnstable_InterpreterFrame_GetLine`` (all 2,157 samples) while every other thread waited. ``faulthandler.
cancel_dump_traceback_later()`` waits for the dump thread, so the loop thread blocked in the cancel at the end of its
cycle ("loop stalled for 316s; forcing a restart"), and the new loop thread blocked in the next arm (an arm cancels the
old timer first): the loop, the log and the dashboard stopped until the process was restarted by hand.

The tracer is a diagnostic. It must never be able to stop the loop. The shipped default is OFF (``TAIL_TRACE_AFTER_S``
0.0): nothing arms ``faulthandler`` and nothing calls its cancel, so the loop can never wait for a dump thread.
Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import threading
import time

import pytest

import tbot.app as app_module
from tbot.app import Application
from tests.test_cycle_tail_budget import Rig

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"


class _Spy:
    """A stand-in for the two ``faulthandler`` functions the tracer uses: records every call."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def dump_traceback_later(self, *a, **k):
        self.calls.append("ARM")

    def cancel_dump_traceback_later(self):
        self.calls.append("CANCEL")


@pytest.fixture()
def spy(monkeypatch):
    s = _Spy()
    monkeypatch.setattr(app_module.faulthandler, "dump_traceback_later", s.dump_traceback_later)
    monkeypatch.setattr(app_module.faulthandler, "cancel_dump_traceback_later", s.cancel_dump_traceback_later)
    return s


def test_the_stall_tracer_shipped_on_and_wedged_the_live_loop():
    """The shipped delay is 0.0 (off). A positive shipped value is the mistake: it arms a faulthandler dump in
    every slow cycle, and one dump hung for good on 25 Nov 2026."""
    assert app_module.TAIL_TRACE_AFTER_S == 0.0


def test_a_cycle_with_the_shipped_default_asked_faulthandler_for_nothing(monkeypatch, spy):
    """Through the real ``run_once`` with every stage a spy: with the shipped default the tracer neither arms a dump
    nor calls the cancel (the call that waits for a dump thread)."""
    rig = Rig(monkeypatch, tick_s=1.0)
    assert rig.cycle() is not None
    assert spy.calls == [], f"the loop called faulthandler: {spy.calls}"


def test_the_arm_and_the_disarm_with_the_shipped_default_call_nothing(spy):
    app = Application.__new__(Application)
    assert app._arm_tail_tracer() is False
    assert app._disarm_tail_tracer() is None
    assert spy.calls == []


def test_a_stuck_dump_thread_blocked_the_loop_in_the_cancel(monkeypatch):
    """The failure mode itself: ``cancel_dump_traceback_later`` waits for a dump thread that never finishes. With the
    shipped default the loop's disarm never calls it, so it returns at once even when the cancel would block for ever."""
    release = threading.Event()

    def cancel_that_waits_for_ever():
        release.wait(30)

    monkeypatch.setattr(app_module.faulthandler, "cancel_dump_traceback_later", cancel_that_waits_for_ever)
    app = Application.__new__(Application)
    done = threading.Event()

    def disarm():
        app._disarm_tail_tracer()
        done.set()

    worker = threading.Thread(target=disarm, daemon=True)
    started = time.monotonic()
    worker.start()
    finished = done.wait(5.0)
    release.set()
    worker.join(2.0)
    assert finished, "the loop's disarm waited for a stuck dump thread (the 25 Nov 2026 wedge)"
    assert time.monotonic() - started < 4.0


def test_a_stuck_dump_thread_blocked_the_loop_in_the_arm(monkeypatch):
    """The second half of the wedge: an arm cancels the previous timer first, so it waited too."""
    release = threading.Event()

    def arm_that_waits_for_ever(*a, **k):
        release.wait(30)

    monkeypatch.setattr(app_module.faulthandler, "dump_traceback_later", arm_that_waits_for_ever)
    app = Application.__new__(Application)
    done = threading.Event()
    result: list[object] = []

    def arm():
        result.append(app._arm_tail_tracer())
        done.set()

    worker = threading.Thread(target=arm, daemon=True)
    worker.start()
    finished = done.wait(5.0)
    release.set()
    worker.join(2.0)
    assert finished, "the loop's arm waited for a stuck dump thread (the 25 Nov 2026 wedge)"
    assert result == [False]


def test_switching_the_tracer_on_still_arms_and_cancels_it(monkeypatch, spy):
    """The rollback is one constant: a positive delay arms the dump and the disarm cancels it, as before."""
    monkeypatch.setattr(app_module, "TAIL_TRACE_AFTER_S", 0.25)
    app = Application.__new__(Application)
    assert app._arm_tail_tracer() is True
    assert app._disarm_tail_tracer() is None
    assert spy.calls == ["ARM", "CANCEL"]


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -5.0, 0.0])
def test_a_delay_that_is_not_a_positive_finite_number_left_the_tracer_off(monkeypatch, spy, bad):
    monkeypatch.setattr(app_module, "TAIL_TRACE_AFTER_S", bad)
    app = Application.__new__(Application)
    assert app._arm_tail_tracer() is False
    assert app._disarm_tail_tracer() is None
    assert spy.calls == []


def test_no_other_module_arms_a_faulthandler_dump():
    """The one arming site is ``Application._arm_tail_tracer``. A second ``dump_traceback_later`` anywhere in ``src``
    would be a second way to wedge a thread."""
    hits = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "dump_traceback_later" in text and path.name != "app.py":
            hits.append(str(path.relative_to(ROOT)))
    assert hits == [], f"faulthandler dump_traceback_later is named outside app.py: {hits}"
    app_text = (SRC / "app.py").read_text(encoding="utf-8")
    assert app_text.count("faulthandler.dump_traceback_later(") == 1
