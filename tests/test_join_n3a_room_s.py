"""JOIN TEST (N3a, the ``room_s`` pass-through). Integrator-owned; written by G-loop so the hunk and its
test land together. It needs G-spy's ``MacdRsiWatcher.run_cycle(now, *, room_s=None)`` and the join hunk
in ``Application._run_macd_rsi_watcher`` / ``run_once``.

The mistake: the tail budget computed the room left in the cycle and the watcher's request deadline never
heard of it, so a watcher started at second 50 of 60 still waited its full 8 s."""
from __future__ import annotations

import pytest

from tests.test_cycle_tail_budget import Rig, handler  # noqa: F401


class Watcher:
    def __init__(self):
        self.calls = []

    def run_cycle(self, at, *, room_s=None):
        self.calls.append(room_s)
        return {}


def _rig(monkeypatch, **kw):
    rig = Rig(monkeypatch, **kw)
    watcher = Watcher()
    rig.app.macd_rsi_watcher = watcher
    del rig.app._run_macd_rsi_watcher                    # the real method, not the spy
    return rig, watcher


def test_the_watcher_got_no_room_from_the_tail_budget(monkeypatch):
    rig, watcher = _rig(monkeypatch, tick_s=30.0)
    rig.cycle()
    assert len(watcher.calls) == 1 and watcher.calls[0] == pytest.approx(27.0), watcher.calls
    rig2, watcher2 = _rig(monkeypatch, tick_s=45.0)
    rig2.cycle()
    assert watcher2.calls == [pytest.approx(12.0)], watcher2.calls
    # the budget off (cycle_seconds 0): the call as it was, no room argument at all
    rig3, watcher3 = _rig(monkeypatch, tick_s=45.0, cycle_s=0.0)
    rig3.cycle()
    assert watcher3.calls == [None], watcher3.calls


def test_the_watcher_stub_without_room_s_still_ran(monkeypatch):
    """The old call, ``run_cycle(at)``, is still made when the room is unknown."""
    rig = Rig(monkeypatch, tick_s=1.0, cycle_s=0.0)
    seen = []

    class Old:
        def run_cycle(self, at):
            seen.append(at)

    rig.app.macd_rsi_watcher = Old()
    del rig.app._run_macd_rsi_watcher
    rig.cycle()
    assert len(seen) == 1
