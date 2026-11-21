"""N16 slice 2b (20 Nov 2026), rule R of the instant-sell brief (section 3.2, T2): the exit-only pass
skips its own reconcile when the cycle's reconcile ended 10 s ago or less.

The pass reconciles first (the venue is authoritative about what exists): 2 to 3 s on the live host. The
checkpoint after a tick runs a pass within seconds of the cycle's own reconcile, so that second look at
the venue learns nothing the first did not. The brief's rule: "the pass skips its own reconcile only when
the engine's last successful reconcile ended 10 s ago or less on the monotonic clock. In the idle gap
the last reconcile is older, so the pass reconciles. Add ``Engine._last_reconcile_ok_mono``, set in
``tick`` step 4 and in the pass."

Two details the rule's text does not state and the code needs, both on the side of reconciling:

* **Both clocks.** On macOS the monotonic clock stops while the host sleeps, so a click that wakes the
  loop an hour after the last cycle reads "3 s since the reconcile" on it. The wall clock says an hour,
  and the pass reconciles. A skip needs BOTH gaps in ``[0, 10]`` s (the engine's own host clock pair, the
  one the sleep guard reads).
* **What a skip leaves alone.** The pass keeps the cycle's discovery and its protection map (built from
  that reconcile, not older than 10 s); it does not rebuild the map with ``reconciled=False``, which would
  read every lot's standing sell as UNKNOWN. The exit's own interlock still asks the venue whether a sell
  rests on the contract just before it sends.

Nothing else changes: ``tick`` always reconciles; a pass after a failed reconcile reconciles; the timing
line is the pinned format (a skipped reconcile prints ``reconcile skipped``, as it always did for any
reconcile that did not run).
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging

import pytest

from tbot.engine import LANE_RECONCILE_SKIP_S, Engine
from tests.test_held_read_engine import OPEN, SpyBroker, chain_quote, snapshot_of
from tests.test_manual_close_fast_lane_engine import (
    OCC,
    Reads,
    SleepyClock,
    Trace,
    good_read,
    make,
    sold,
)


def _cycle_then_pass(*, gap_s: float, clock=None):
    """A real ``tick`` (its step 4 reconciles), ``gap_s`` seconds of the host's clocks, then the pass.
    Returns ``(engine, broker, reads, result)``."""
    clock = clock or SleepyClock()
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    reads = Reads(good_read(), clock=clock)
    eng, _pf, broker, _ = make(reads=reads, clock=clock, requested=(),
                               chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.tick(OPEN)
    assert reads.trace[:1] == ["reconcile"], reads.trace
    reads.trace.clear()
    clock.advance(gap_s)
    eng.manual_close_requested = frozenset({OCC})
    result = eng.run_requested_exits(OPEN + dt.timedelta(seconds=gap_s), [OCC])[0]
    return eng, broker, reads, result


def test_the_pass_reconciled_ten_seconds_after_the_cycle_did():
    """The mistake: a pass 3 s after the cycle's reconcile asked the venue the same question again
    (2 to 3 s on the live host) before it sold. Now it goes straight to the read."""
    _eng, broker, reads, result = _cycle_then_pass(gap_s=3.0)
    assert reads.trace == ["read", "submit"], reads.trace
    assert result.outcome == "closed" and sold(broker) == [OCC]
    assert result.reconcile_ran is False and result.reconcile_at is None


def test_the_edge_of_the_rule_is_ten_seconds():
    """At 10 s the cycle's reconcile still counts; a moment past it, it does not."""
    assert LANE_RECONCILE_SKIP_S == 10.0
    _eng, _broker, reads, _result = _cycle_then_pass(gap_s=LANE_RECONCILE_SKIP_S)
    assert "reconcile" not in reads.trace, reads.trace
    _eng, _broker, reads, result = _cycle_then_pass(gap_s=LANE_RECONCILE_SKIP_S + 0.1)
    assert reads.trace == ["reconcile", "read", "submit"], reads.trace
    assert result.reconcile_ran is True


def test_a_pass_in_the_idle_gap_still_reconciled():
    """The brief: in the idle gap the last reconcile is older, so the pass reconciles."""
    _eng, _broker, reads, result = _cycle_then_pass(gap_s=45.0)
    # (no sale is asserted: the canned read is 45 s old by now, which the 30 s rule refuses)
    assert reads.trace[:2] == ["reconcile", "read"], reads.trace
    assert result.reconcile_ran is True and result.reconcile_at is not None


def test_a_host_sleep_made_a_stale_reconcile_look_recent():
    """The monotonic clock does not advance while the host sleeps (the engine's own sleep guard is
    built on that fact): a click that wakes the loop an hour after the cycle sees 3 s on it. The wall
    clock says an hour, and the pass reconciles."""
    clock = SleepyClock()
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    reads = Reads(good_read(), clock=clock)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock, requested=(),
                                chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.tick(OPEN)
    reads.trace.clear()
    clock.advance(2.0)
    clock.sleep(3600.0)                      # the wall clock moves, the monotonic one does not
    eng.manual_close_requested = frozenset({OCC})
    eng.run_requested_exits(OPEN + dt.timedelta(hours=1), [OCC])
    assert "reconcile" in reads.trace, f"the pass trusted a reconcile an hour old: {reads.trace}"


def test_a_wall_clock_that_moved_back_never_counted_as_recent():
    """A negative wall gap is not 'within 10 s'."""
    clock = SleepyClock()
    eng, _pf, _broker, _ = make(reads=Reads(good_read(), clock=clock), clock=clock)
    eng._last_reconcile_ok_wall, eng._last_reconcile_ok_mono = clock.wall + dt.timedelta(minutes=5), clock.mono
    assert eng._reconcile_skip_why() is None


def test_a_cycle_whose_reconcile_failed_left_nothing_to_skip_on():
    """The mark is set by a SUCCESSFUL reconcile only. A tick whose reconcile raised (after the first)
    leaves the previous mark; the pass reconciles."""
    clock = SleepyClock()
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    reads = Reads(good_read(), clock=clock)
    eng, _pf, broker, _ = make(reads=reads, clock=clock, requested=(),
                               chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    assert eng._last_reconcile_ok_mono is None

    def failing():
        reads.trace.append("reconcile")
        raise RuntimeError("the venue is down")

    broker.reconcile = failing
    eng.tick(OPEN)                                   # `reconciled` was already true: a finding only
    assert eng._last_reconcile_ok_mono is None, "a failed reconcile was recorded as a good one"
    reads.trace.clear()
    clock.advance(2.0)
    eng.manual_close_requested = frozenset({OCC})
    eng.run_requested_exits(OPEN + dt.timedelta(seconds=2), [OCC])
    assert reads.trace[0] == "reconcile", reads.trace


def test_the_pass_that_reconciled_lets_the_next_pass_skip():
    """``set in tick step 4 and in the pass``: a second pass 4 s after a first that reconciled does not
    ask the venue again."""
    clock = SleepyClock()
    reads = Reads(good_read(), clock=clock)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock, reconciled=True)
    assert eng._last_reconcile_ok_mono is None
    eng.run_requested_exits(OPEN, [OCC])
    assert reads.trace[0] == "reconcile" and eng._last_reconcile_ok_mono is not None
    # the lot is gone after the first pass: put one back for the second
    eng2, _pf2, _broker2, _clock2 = make(reads=reads, clock=clock)
    eng2._last_reconcile_ok_wall, eng2._last_reconcile_ok_mono = clock.wall, clock.mono
    reads.trace.clear()
    clock.advance(4.0)
    eng2.run_requested_exits(OPEN, [OCC])
    assert "reconcile" not in reads.trace, reads.trace


def test_a_pass_whose_reconcile_failed_left_no_mark():
    clock = SleepyClock()
    reads = Reads(good_read(), clock=clock)
    eng, _pf, broker, _ = make(reads=reads, clock=clock)

    def failing():
        raise RuntimeError("the venue is down")

    broker.reconcile = failing
    eng.run_requested_exits(OPEN, [OCC])
    assert eng._last_reconcile_ok_mono is None


def test_a_tick_after_a_pass_that_skipped_still_reconciled():
    """Rule R is the pass's. ``tick`` reconciles every cycle, whatever the pass did."""
    clock = SleepyClock()
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    reads = Reads(good_read(), clock=clock)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock, requested=(),
                                chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.tick(OPEN)
    reads.trace.clear()
    clock.advance(2.0)
    eng.manual_close_requested = frozenset({OCC})
    eng.run_requested_exits(OPEN, [OCC])
    assert "reconcile" not in reads.trace
    reads.trace.clear()
    clock.advance(1.0)
    eng.tick(OPEN + dt.timedelta(seconds=3))
    assert reads.trace[:1] == ["reconcile"], reads.trace


def test_the_skipped_pass_kept_the_cycles_protection_map():
    """A skip must not rebuild the map with ``reconciled=False`` (every lot UNKNOWN)."""
    _eng, _broker, reads, _result = _cycle_then_pass(gap_s=2.0)
    assert reads.trace == ["read", "submit"]
    calls: list[bool] = []
    real = Engine._refresh_protection

    def spy(self, now, result, *, reconciled):
        calls.append(reconciled)
        return real(self, now, result, reconciled=reconciled)

    Engine._refresh_protection = spy                 # type: ignore[method-assign]
    try:
        clock = SleepyClock()
        reads2 = Reads(good_read(), clock=clock)
        eng2, _pf, _broker2, _ = make(reads=reads2, clock=clock)
        eng2._last_reconcile_ok_wall, eng2._last_reconcile_ok_mono = clock.wall, clock.mono
        eng2.run_requested_exits(OPEN, [OCC])
        assert calls == [], f"a skipped pass rebuilt the protection map: {calls}"
        eng3, _pf3, _broker3, _ = make(reads=Reads(good_read()), clock=SleepyClock())
        eng3.run_requested_exits(OPEN, [OCC])
        assert calls == [True], calls
    finally:
        Engine._refresh_protection = real            # type: ignore[method-assign]


def test_a_lot_offered_after_the_reconcile_was_not_skipped():
    """The narrowing: an exit offer handed to the broker AFTER the cycle's reconcile may have filled
    late at the venue, and only a reconcile finds out. The pass reconciles (a second sell beside a sale
    that filled is the naked short the interlock exists to prevent)."""
    clock = SleepyClock()
    snap = snapshot_of(dataclasses.replace(chain_quote(OCC, bid=9.00, ask=9.20, last=9.10),
                                           quoted_at=OPEN - dt.timedelta(seconds=2)))
    reads = Reads(good_read(), clock=clock)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock, requested=(),
                                chain=(lambda _n: snap, lambda _n: []))
    eng.propose = lambda *_: []
    eng.tick(OPEN)
    reads.trace.clear()
    clock.advance(2.0)
    eng._manual_sent[OCC] = (8.9, clock.wall)                 # an offer, after the reconcile
    eng.manual_close_requested = frozenset({OCC})
    eng.run_requested_exits(OPEN, [OCC])
    assert reads.trace[0] == "reconcile", reads.trace


def test_an_offer_from_before_the_reconcile_does_not_block_the_skip():
    """The control: an offer older than the reconcile is already in the venue's answer."""
    clock = SleepyClock()
    reads = Reads(good_read(), clock=clock)
    eng, _pf, _broker, _ = make(reads=reads, clock=clock)
    eng._manual_sent[OCC] = (8.9, clock.wall)
    clock.advance(1.0)
    eng._last_reconcile_ok_wall, eng._last_reconcile_ok_mono = clock.wall, clock.mono
    clock.advance(2.0)
    assert eng._reconcile_skip_why([OCC]) is not None


def test_a_lot_with_an_unknown_exit_outcome_was_not_skipped():
    clock = SleepyClock()
    eng, _pf, _broker, _ = make(reads=Reads(good_read(), clock=clock), clock=clock)
    eng._last_reconcile_ok_wall, eng._last_reconcile_ok_mono = clock.wall, clock.mono
    assert eng._reconcile_skip_why([OCC]) is not None
    eng._exit_outcome_unknown.add(OCC)
    assert eng._reconcile_skip_why([OCC]) is None


def test_the_skip_says_so_in_the_log(caplog):
    with caplog.at_level(logging.INFO):
        _cycle_then_pass(gap_s=3.0)
    said = [r.getMessage() for r in caplog.records if "rule R" in r.getMessage()]
    assert len(said) == 1, [r.getMessage() for r in caplog.records]
    assert "3.0" in said[0] and "10" in said[0], said[0]
    assert not said[0].startswith("manual close lane:"), "the pinned timing line's prefix was reused"


def test_the_timing_line_for_a_skipped_reconcile_is_the_pinned_format():
    """The line the board's checker reads still builds, and a skipped reconcile prints the word it
    always printed for a reconcile that did not run."""
    from tbot.app import _lane_line

    _eng, _broker, _reads, result = _cycle_then_pass(gap_s=3.0)
    line = _lane_line(result, requested_at=OPEN - dt.timedelta(seconds=1), seen_at=OPEN, trigger="checkpoint")
    assert "reconcile skipped" in line and line.startswith("manual close lane: "), line


def test_the_pass_without_any_mark_still_reconciles():
    """The pass on a fresh process, or in a test that set ``reconciled`` by hand: no mark, no skip."""
    reads = Reads(good_read())
    eng, _pf, _broker, _ = make(reads=reads, reconciled=True)
    assert eng._last_reconcile_ok_mono is None
    eng.run_requested_exits(OPEN, [OCC])
    assert reads.trace[0] == "reconcile"
    assert isinstance(Trace(), list) and SpyBroker is not None
    assert pytest is not None
