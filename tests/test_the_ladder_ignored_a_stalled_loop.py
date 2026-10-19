"""CADENCE-GUARD: the capability ladder is judged inside a cycle, so it could not
say "no cycle ran".

**The mistake.** Every source the ladder weighs is judged when a cycle runs. A loop
that is not running is the one failure all of them are blind to: on the lost days
``capability_event`` recorded ``L0 venue unreachable``, ``critical source down:
webull_chain`` and ``L0 market closed`` at the hourly wakes -- true, specific to a
feed, and silent on the cause (the 16 Oct cadence audit, section 3). The declared
level did not reflect that the desk had been absent.

**What these pin.** ``host_cadence`` is one more *critical* row in the registry,
judged by the same ladder: the class of the gap the latest cycle start closed is
``ok`` (healthy), ``late`` (degraded: the ladder reads L3, half size), ``act`` and
``asleep`` (dead: L2, manage and exit only). It adds no rule to the ladder; the
ladder's own downgrade-at-once, upgrade-after-two-confirmations asymmetry does the
recovery. Before any cycle has begun the row is ``unknown``, which the ladder does
not count as an impairment.
"""
import datetime as dt

from tbot.ops.cadence import CadenceMonitor, classify, thresholds
from tbot.ops.health import CadenceSource, Level, Status
from tests._cadence_support import TEN_AM, fixed_power, ladder_with, monitor_on, refresh_feeds
from tests._host_sleep_support import FakeHost


def _after_a_gap(seconds: float):
    """A monitor that has seen one ordinary cycle and then one that closed a gap of
    ``seconds``, and the ladder that reads it."""
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    mon.observe(host()[0])
    ladder = ladder_with(mon, TEN_AM)
    host.run(seconds)
    mon.observe(host()[0])
    refresh_feeds(ladder, host()[0])             # the feeds answered: only the loop was away
    return host, mon, ladder


def test_the_ladder_ignored_a_stalled_loop():
    """A ten-minute silence: the row is dead and critical, so the very next
    evaluation is L2 with the cause named. Without the row it is L4."""
    host, _mon, ladder = _after_a_gap(600.0)
    now = host()[0]
    assert ladder.evaluate(now, market_open=True) is Level.L2_DEFENSIVE
    assert not ladder.level.may_open and ladder.level.may_close
    assert "host_cadence" in ladder.describe()

    bare = ladder_with(None, TEN_AM)
    refresh_feeds(bare, now)
    assert bare.evaluate(now, market_open=True) is Level.L4_FULL, (
        "the control: without the row the same cycle opens")


def test_each_class_of_gap_maps_to_one_status_and_one_level():
    expect = {
        60.0: (Status.HEALTHY, Level.L4_FULL),
        72.0: (Status.HEALTHY, Level.L4_FULL),      # the worst healthy gap on record
        90.0: (Status.HEALTHY, Level.L4_FULL),      # "within 1.5 periods"
        91.0: (Status.DEGRADED, Level.L3_REDUCED),
        119.0: (Status.DEGRADED, Level.L3_REDUCED),
        120.0: (Status.DEAD, Level.L2_DEFENSIVE),
        179.0: (Status.DEAD, Level.L2_DEFENSIVE),
        180.0: (Status.DEAD, Level.L2_DEFENSIVE),
        3600.0: (Status.DEAD, Level.L2_DEFENSIVE),
    }
    for gap, (status, level) in expect.items():
        host, _mon, ladder = _after_a_gap(gap)
        row = ladder.registry.sources["host_cadence"]
        assert row.status(host()[0]) is status, (gap, row.status(host()[0]))
        assert ladder.evaluate(host()[0], market_open=True) is level, (gap, ladder.level)


def test_the_row_is_critical_and_unknown_before_any_cycle():
    host = FakeHost(TEN_AM)
    mon = monitor_on(host)
    ladder = ladder_with(mon, TEN_AM)
    row = ladder.registry.sources["host_cadence"]
    assert isinstance(row, CadenceSource) and row.critical is True
    assert row.status(TEN_AM) is Status.UNKNOWN, "nothing was asked, so nothing is known"
    assert ladder.evaluate(TEN_AM, market_open=True) is Level.L4_FULL, (
        "an unknown row is not an impairment: the ladder starts as it always did")


def test_the_status_is_fixed_when_the_cycle_begins_not_by_the_clock_it_is_asked_with():
    """A slow ingest later in the same cycle, or a test's fixed clock, must not move
    the status: only the gap that opened the cycle counts."""
    host, _mon, ladder = _after_a_gap(60.0)
    row = ladder.registry.sources["host_cadence"]
    for years in (0, 1, 5):
        later = host()[0] + dt.timedelta(days=365 * years, hours=3)
        assert row.status(later) is Status.HEALTHY, years


def test_a_recovered_loop_climbs_back_through_the_ladders_own_confirmation():
    host, mon, ladder = _after_a_gap(900.0)
    assert ladder.evaluate(host()[0], market_open=True) is Level.L2_DEFENSIVE
    levels = []
    for _ in range(3):
        host.run(60.0)
        mon.observe(host()[0])
        refresh_feeds(ladder, host()[0])
        levels.append(ladder.evaluate(host()[0], market_open=True))
    assert levels == [Level.L2_DEFENSIVE, Level.L4_FULL, Level.L4_FULL], levels


def test_classify_and_thresholds_are_the_measured_ones():
    """90 / 120 / 180 s on a 60 s cadence, from the record (p99.9 63.6 s, max 72 s
    over 5,425 healthy gaps since 21 Sep), and they scale with the cadence."""
    th = thresholds({"cycle_seconds": 60})
    assert (th.late_after_s, th.act_after_s, th.asleep_after_s) == (90.0, 120.0, 180.0)
    slow = thresholds({"cycle_seconds": 300})
    assert slow.late_after_s < slow.act_after_s < slow.asleep_after_s, (
        "a slow cadence must not invert the classes", slow)
    assert [classify(g, th) for g in (60, 90, 91, 120, 179.9, 180)] == [
        "ok", "ok", "late", "act", "act", "asleep"]
    assert classify(None, th) == "ok" and classify(float("nan"), th) == "ok"


def test_a_loop_that_never_ran_is_not_called_ok_by_the_page_after_ten_minutes():
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor({"cycle_seconds": 60}, clock=host, power=fixed_power("ac"))
    host.run(5 * 60.0)
    assert mon.snapshot().state == "ok", "a cold first cycle is slow: five minutes is not a stall"
    host.run(6 * 60.0)
    snap = mon.snapshot()
    assert snap.state == "asleep" and "no cycle since this process started" in snap.message
