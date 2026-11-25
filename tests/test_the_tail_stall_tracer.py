"""N2b / M-6 (P21 wave 2, 21 Nov 2026): a hung step after the tick left no stack in the log.

N2 (``cycle_late:``) names the step that made a cycle late, but only after it ends. A step that HANGS
(a DNS lookup with no timeout, a wait on the shared write lock, a stuck sqlite call) never ends, so
nothing is written while it hangs, and the one 103.9 s read of 18 Nov was found by its absence. The
tracer is ``faulthandler.dump_traceback_later``: armed when the steps after the tick begin, it writes
the stack of EVERY thread to stderr (the log) if they run past ``TAIL_TRACE_AFTER_S``, and is
cancelled when the cycle ends. Diagnostic only, and inside the loop: a guard that raises there is a
stopped loop, so every call is guarded (a captured ``sys.stderr`` has no ``fileno``).

The tests use the real ``Application.run_once`` with every stage a spy (``tests/test_cycle_tail_
budget.py``'s ``Rig``) and the real ``faulthandler``, with the 25 s shortened to a fraction of a second.
"""
from __future__ import annotations

import io
import sys
import time

import pytest

import tbot.app as app_module
from tbot.app import TAIL_RESERVE_S, TAIL_TRACE_AFTER_S, Application
from tests.test_cycle_tail_budget import Rig

SHORT = 0.25


@pytest.fixture()
def short(monkeypatch):
    monkeypatch.setattr(app_module, "TAIL_TRACE_AFTER_S", SHORT)


def test_a_hung_tail_step_left_no_stack_in_the_log(monkeypatch, short, capfd):
    rig = Rig(monkeypatch, tick_s=1.0)

    def stuck_in_the_database(*a, **k):
        time.sleep(SHORT * 4)

    rig.app._learn = stuck_in_the_database
    result = rig.cycle()

    err = capfd.readouterr().err
    assert result is not None
    assert "Timeout (" in err, f"no stack was written while the step hung: {err!r}"
    assert "stuck_in_the_database" in err, "the dump does not name the step that hung"


def test_the_tracer_was_cancelled_after_a_tail_that_finished(monkeypatch, short, capfd):
    """A healthy cycle arms the tracer and cancels it: nothing is written later."""
    rig = Rig(monkeypatch, tick_s=1.0)
    rig.cycle()
    time.sleep(SHORT * 3)
    assert "Timeout (" not in capfd.readouterr().err, "the tracer fired after the cycle ended"


def test_a_stderr_without_a_fileno_raised_in_the_cycle(monkeypatch, short):
    """``faulthandler`` needs a real file descriptor. A captured or replaced ``sys.stderr`` has none:
    the tracer stays off, and the cycle is not touched."""
    rig = Rig(monkeypatch, tick_s=1.0)
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    result = rig.cycle()
    assert result is not None
    assert rig.app._arm_tail_tracer() is False
    assert rig.app._disarm_tail_tracer() is None            # nothing armed, nothing raised


def test_a_tracer_that_raised_stopped_the_cycle(monkeypatch, short):
    """Whatever ``faulthandler`` does, arming and cancelling are guarded: the loop must not stop."""
    rig = Rig(monkeypatch, tick_s=1.0)

    def boom(*a, **k):
        raise RuntimeError("faulthandler refused")

    monkeypatch.setattr(app_module.faulthandler, "dump_traceback_later", boom)
    monkeypatch.setattr(app_module.faulthandler, "cancel_dump_traceback_later", boom)
    assert rig.cycle() is not None


def test_the_tracer_is_armed_once_after_the_tick_and_cancelled_at_the_end(monkeypatch, short):
    rig = Rig(monkeypatch, tick_s=1.0)
    real_arm = app_module.faulthandler.dump_traceback_later
    real_cancel = app_module.faulthandler.cancel_dump_traceback_later

    armed_with: list[tuple] = []

    def arm(timeout, repeat=False, file=None, exit=False):
        # Recorded, not asserted here: the guard around this call would swallow an assertion.
        rig.calls.append("ARM")
        armed_with.append((timeout, repeat, exit))
        return real_arm(timeout, repeat=repeat, file=file, exit=exit)

    def cancel():
        rig.calls.append("CANCEL")
        return real_cancel()

    monkeypatch.setattr(app_module.faulthandler, "dump_traceback_later", arm)
    monkeypatch.setattr(app_module.faulthandler, "cancel_dump_traceback_later", cancel)
    rig.cycle()

    calls = rig.calls
    assert armed_with == [(SHORT, False, False)], armed_with     # one dump, never repeating, no exit
    assert calls.count("ARM") == 1, calls
    assert calls.index("ARM") < calls.index("_record_history"), "armed after the first tail step"
    assert calls.index("ARM") > calls.index("_apply_manual_close_requests"), "armed before the tick"
    # Two cancels: one as the cycle begins (a cycle that never ended leaves none armed) and one at
    # its end, after the last tail step.
    assert calls.count("CANCEL") == 2, calls
    assert calls.index("CANCEL") < calls.index("ARM")
    last_cancel = len(calls) - 1 - calls[::-1].index("CANCEL")
    assert last_cancel > calls.index("_mirror_ledger"), calls


def test_a_cycle_that_never_finished_left_the_tracer_for_the_next_one(monkeypatch, short, capfd):
    """A new cycle cancels a timer left armed by one that did not reach its end."""
    rig = Rig(monkeypatch, tick_s=1.0)
    assert rig.app._arm_tail_tracer() is True
    rig.cycle()                                  # the begin of this cycle cancels, then re-arms
    time.sleep(SHORT * 3)
    assert "Timeout (" not in capfd.readouterr().err


def test_the_tracer_wait_is_shorter_than_a_cycle():
    """Off (0.0) since 25 Nov 2026 (STALL-TRACER-OFF: a dump thread hung and wedged the live loop). Switched on, the
    wait must still be 25 s or so: past a healthy tail (3 to 10 s), inside the 60 s cycle less its reserve."""
    assert TAIL_TRACE_AFTER_S == 0.0 or 10.0 < TAIL_TRACE_AFTER_S < 60.0 - TAIL_RESERVE_S


def test_the_tracer_methods_exist_on_the_application_class():
    assert callable(Application._arm_tail_tracer) and callable(Application._disarm_tail_tracer)
