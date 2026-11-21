"""F-L1b (20 Nov 2026, the loop verifier's N-1): the Sell lane's post-pass work and the cycle's own
manual-close pickups wait on the shared write lock with a bound, and a resolution the bound cut is not
lost.

After a Sell pass the lane resolved the request (``applied`` with the real fill), seeded the post-exit
trace and picked the request table up again. All three wait for the process-wide ``write_lock()`` that
the page's panels take on the same connection, and none of the waits had a bound: with a panel holding
the lock for 10 s the next cycle started 1.6 to 4.5 s late, and every OTHER held lot's stop and target
check started late with it (CLAUDE.md section 4, the Sell entry, known limit 10). The cycle's own
pre-tick pickup and the engine's T0 re-read had the same unbounded wait.

The poll already waits at most ``LANE_LOCK_WAIT_S`` (L1). This applies the same bound to the three steps
after a pass, and:

* a resolution skipped on a miss is NOT dropped: the lane keeps the symbols that left the book and the
  next cycle resolves them at its top, BEFORE its own pickup (the pre-N16 behaviour was that the cycle
  resolved a lane close through ``closed_now``; the lane's close is not in the next cycle's diff, so
  without the carry a sold lot's request would stay ``pending`` and sell a later re-buy of the same
  contract);
* the cycle's own pre-tick pickup and the engine's T0 re-read are bounded only while the fast lane is
  wired. With the switch off the cycle is the code before N16: unbounded, as it was.

Real clocks and real threads, scaled down: a lock held 1.5 s against the 0.2 s bound.
"""
from __future__ import annotations

import inspect
import threading
import time

import pytest

import tbot.app as app_module
from tbot.app import LANE_LOCK_WAIT_S, Application
from tbot.storage.manual_close import load_requests
from tests.test_sell_lane_loop import OCC, WALL0, Rig, _hold_write_lock


@pytest.fixture(autouse=True)
def _no_signal_handlers(monkeypatch):
    monkeypatch.setattr(app_module.signal, "signal", lambda *a, **k: None)


@pytest.fixture()
def rig(tmp_path, monkeypatch):
    """The lane tests' own fixture (``tests/test_sell_lane_loop.py``), built from its ``Rig``."""
    made: list[Rig] = []

    def make(**kw) -> Rig:
        r = Rig(tmp_path, monkeypatch, **kw)
        made.append(r)
        return r

    yield make
    for r in made:
        r.conn.close()
        assert r.engine.now_errors == [], r.engine.now_errors

HOLD_S = 1.5
SLACK_S = 0.45


def _statuses(r: Rig) -> list[str]:
    return [q.status for q in load_requests(r.conn)]


def test_the_post_pass_resolve_held_the_next_cycle_behind_a_page_read(rig):
    """The mistake. A page panel takes the write lock while the pass is running; the pass closes the
    lot; the wrapper's resolve, trace seed and second pickup then waited for the panel (1.5 s here, 10
    s in the verifier's run) and the gap ended late. Now the wrapper waits at most the bound, leaves
    the request ``pending`` for the moment, and the next cycle resolves it at its top."""
    r = rig(close=True)
    r.click(OCC)
    holders: list[threading.Thread] = []
    r.engine.on_pass = lambda: holders.append(_hold_write_lock(HOLD_S))
    t0 = time.monotonic()
    results = r.app._run_sell_lane("poll")
    took = time.monotonic() - t0
    assert len(results) == 1, results
    assert took < LANE_LOCK_WAIT_S + SLACK_S, (
        f"the post-pass steps waited {took:.2f} s for a lock another thread held ({HOLD_S} s): "
        f"the bound is {LANE_LOCK_WAIT_S} s")
    assert _statuses(r) == ["pending"], "the resolve ran without the lock"
    assert r.app._lane_unresolved == {OCC}, (
        "the closed lot was not remembered: its request would stay pending for ever")
    for holder in holders:
        holder.join(HOLD_S + 2.0)

    # The next cycle resolves it at its top, before its own pickup.
    r.quiet_stages()
    r.app.run_once(WALL0)
    assert _statuses(r) == ["applied"], "the next cycle did not resolve the lane's close"
    assert r.app._lane_unresolved == set()
    assert r.engine.manual_close_requested == frozenset(), (
        "the engine still holds a request for a lot that is gone")


def test_a_lane_close_the_bound_cut_lost_its_post_exit_trace(rig):
    """The trace is seeded for a lane close because the next cycle's own ``closed_now`` diff is empty
    (the lane closed it). A close whose seed the bound cut must still start its trace: the cycle that
    resolves the carry seeds it."""
    r = rig(close=True)
    r.click(OCC)
    holders: list[threading.Thread] = []
    r.engine.on_pass = lambda: holders.append(_hold_write_lock(HOLD_S))
    r.app._run_sell_lane("poll")
    for holder in holders:
        holder.join(HOLD_S + 2.0)
    assert OCC not in r.app._post_exit_tracked
    r.quiet_stages()
    r.app.run_once(WALL0)
    assert OCC in r.app._post_exit_tracked, "a close the lane made under a busy lock was never traced"


def test_a_pass_that_closed_nothing_under_a_busy_lock_carried_nothing(rig):
    """The control: a miss with no lot that left the book leaves nothing to carry (the request is still
    pending for a lot that is still held, and the cycle sells it as before)."""
    r = rig(close=False)
    r.click(OCC)
    holders: list[threading.Thread] = []
    r.engine.on_pass = lambda: holders.append(_hold_write_lock(HOLD_S))
    r.app._run_sell_lane("poll")
    for holder in holders:
        holder.join(HOLD_S + 2.0)
    assert r.app._lane_unresolved == set()
    assert _statuses(r) == ["pending"]


def test_a_free_lock_still_resolved_the_lane_close_at_once(rig):
    """The other direction: with the lock free the wrapper resolves, seeds and picks up in the pass,
    exactly as before the bound, and carries nothing."""
    r = rig(close=True)
    r.click(OCC)
    r.app._run_sell_lane("poll")
    assert _statuses(r) == ["applied"]
    assert r.app._lane_unresolved == set()
    assert OCC in r.app._post_exit_tracked
    assert r.engine.manual_close_requested == frozenset()


def test_the_pre_tick_pickup_waited_unbounded_on_a_page_read(rig):
    """The cycle's own pre-tick pickup (and the engine's T0 re-read) with the fast lane wired: a page
    panel holding the lock must cost the cycle the bound, not the hold. A miss skips that pickup; the
    cycle's other readers of the table (the T0 re-read, the checkpoint) and the next cycle see the
    request."""
    r = rig()
    r.click(OCC)
    holder = _hold_write_lock(HOLD_S)
    t0 = time.monotonic()
    r.app._apply_manual_close_requests(WALL0, lock_wait_s=LANE_LOCK_WAIT_S)
    took = time.monotonic() - t0
    holder.join(HOLD_S + 2.0)
    assert took < LANE_LOCK_WAIT_S + SLACK_S, f"the bounded pickup waited {took:.2f} s"
    assert r.engine.manual_close_requested == frozenset(), "a pickup that missed the lock changed the set"
    # the lock free again: the same call picks the request up
    r.app._apply_manual_close_requests(WALL0, lock_wait_s=LANE_LOCK_WAIT_S)
    assert r.engine.manual_close_requested == frozenset({OCC})


def test_run_once_bounded_its_pickup_only_with_the_lane_wired(rig):
    """``run_once`` passes the bound to its pre-tick pickup only while the fast lane is wired. With the
    switch off the cycle is the code before N16: the pickup waits for the lock, however long (the
    rollback row must leave the pre-N16 cycle byte for byte)."""
    for wired, expect_bound in ((True, True), (False, False)):
        r = rig(config_extra={"manual_close_fast_lane": wired})
        r.quiet_stages()
        calls = _spy_on_the_pickup(r)
        r.app.run_once(WALL0)
        pre_tick = calls[0]
        if expect_bound:
            assert pre_tick.get("lock_wait_s") == LANE_LOCK_WAIT_S, (wired, calls)
        else:
            assert pre_tick.get("lock_wait_s") is None, (wired, calls)


def _spy_on_the_pickup(r: Rig) -> list[dict]:
    calls: list[dict] = []
    real = r.app._apply_manual_close_requests

    def spy(at, **kw):
        calls.append(kw)
        return real(at, **kw)

    r.app._apply_manual_close_requests = spy              # type: ignore[method-assign]
    return calls


def test_the_t0_re_read_waited_unbounded_on_a_page_read(rig):
    """``_manual_close_refresh`` is wired only while the lane is: it runs inside the tick, so an
    unbounded wait there held the exit stage of every OTHER lot."""
    r = rig()
    r.click(OCC)
    holder = _hold_write_lock(HOLD_S)
    t0 = time.monotonic()
    r.app._manual_close_refresh()
    took = time.monotonic() - t0
    holder.join(HOLD_S + 2.0)
    assert took < LANE_LOCK_WAIT_S + SLACK_S, f"the T0 re-read waited {took:.2f} s"


def test_the_carry_is_resolved_before_the_pre_tick_pickup():
    """The order at the top of the cycle: the carried resolution, then the pickup. A pickup first would
    hand the engine a request for a lot that is gone."""
    text = inspect.getsource(Application.run_once)
    carry = text.index("_lane_unresolved")
    apply_at = text.index("self._apply_manual_close_requests(")
    assert carry < apply_at


def test_a_carried_symbol_held_again_was_resolved_and_traced(rig):
    """The guard ``carried - held_now`` (review mutant M5: a carry that includes a symbol held again
    survived). A symbol in the carry whose contract is held at the cycle's top was bought again: its
    pending request is a NEW request for the new lot and must stay pending, no post-exit trace may start
    for a lot that is open, and the carry is cleared either way."""
    r = rig()                                            # the lot is held
    r.click(OCC)
    r.app._lane_unresolved = {OCC}
    r.quiet_stages()
    r.app.run_once(WALL0)
    assert _statuses(r) == ["pending"], "a request for a lot held now was resolved by a stale carry"
    assert OCC not in r.app._post_exit_tracked, "a post-exit trace started for an open lot"
    assert r.app._lane_unresolved == set()
