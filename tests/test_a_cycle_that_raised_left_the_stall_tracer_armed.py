"""M11 (review of W2-MONEY, 21 Nov 2026): a cycle that raised after the arm point left the tracer armed.

N2b arms ``faulthandler.dump_traceback_later`` right after the tick and cancels it in
``_finish_cycle_timer`` (the normal end) and at the top of the next cycle. ``Application.run`` catches an
exception out of ``run_once`` ("a cycle must never take the process down") and its ``finally`` cleared
``_cycle_timer`` but never cancelled the tracer, so a raise after the arm point left the 25 s timer
running through the idle gap: one spurious all-thread stack dump in the log. Diagnostic only, but the
cancel belongs in the same ``finally`` that tidies the cycle.
"""
from __future__ import annotations

import time

import pytest

import tbot.app as app_module

SHORT = 0.25


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "TAIL_TRACE_AFTER_S", SHORT)
    a = app_module.build({"TBOT_DATA_DIR": str(tmp_path / "data"), "TBOT_DRY_RUN": "true"})
    yield a
    a.close()


def test_a_cycle_that_raised_left_the_stall_tracer_armed(app, capfd):
    def run_once_that_arms_then_raises(*_a, **_k):
        assert app._arm_tail_tracer() is True, "premise: the tracer armed (a real stderr fileno)"
        app._stop = True                       # leave the loop after this cycle
        raise RuntimeError("a stage raised after the tick")

    app.run_once = run_once_that_arms_then_raises
    capfd.readouterr()

    app.run(max_cycles=1)

    time.sleep(SHORT * 3)
    err = capfd.readouterr().err
    assert "Timeout (" not in err, "the tracer was left armed by a cycle that raised"


def test_a_cycle_that_did_not_raise_still_leaves_the_tracer_disarmed(app, capfd):
    """The ordinary end is unchanged (``_finish_cycle_timer`` cancels it)."""
    def run_once_that_arms(*_a, **_k):
        app._arm_tail_tracer()
        app._finish_cycle_timer()
        app._stop = True
        return None

    app.run_once = run_once_that_arms
    capfd.readouterr()
    app.run(max_cycles=1)
    time.sleep(SHORT * 3)
    assert "Timeout (" not in capfd.readouterr().err
