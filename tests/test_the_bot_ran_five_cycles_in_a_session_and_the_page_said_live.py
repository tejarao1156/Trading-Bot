"""CADENCE-GUARD: ``/api/status`` said ``live`` over a session the loop did not run.

**What happened (16 Oct 2026).** The Mac slept with its lid shut and woke for 45
seconds once an hour. Every wake ran one cycle, and a cycle refreshes the
heartbeat, so for about three minutes after each one ``/api/status`` read
``live: true`` and ``run_state: live`` over a day in which the loop had run five
times (it runs 388 on a healthy one). The heartbeat answers "did a cycle run a
moment ago"; it does not answer "has the loop been running". CLAUDE.md 7: a
dashboard that looks fine while the loop is dead is worse than one that is
obviously broken.

**What these pin.** The route serves a ``cadence`` object (state, cycles in the
last 30 minutes against the number expected, the longest gap, the age of the last
cycle, since when, the thresholds it was judged against, the power state and the
last gap), and ``live`` and ``run_state`` stop reading healthy while that state is
``asleep``. Every existing reader keeps working: with no guard wired the route
serves what it served before, plus ``cadence: null``.
"""
import datetime as dt

from fastapi.testclient import TestClient

from tbot.ops.cadence import CadenceMonitor
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app
from tests._cadence_support import TEN_AM, fixed_power
from tests._host_sleep_support import FakeHost

CONFIG = {"symbol": "TSLA", "capital": 5000.0, "dry_run": True, "cycle_seconds": 60}


def _serve(host: FakeHost, monitor: CadenceMonitor | None, *, heartbeat_fresh: bool = True):
    state = DashboardState(config=dict(CONFIG), portfolio=Portfolio(starting_cash=5000.0))
    state.cadence = monitor
    if heartbeat_fresh:
        state.last_heartbeat = dt.datetime.now(dt.UTC)
    return TestClient(create_app(state)).get("/api/status").json()


def _five_cycles_then_a_long_sleep(minutes: float):
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("battery", lid="open"))
    for i in range(5):
        mon.observe(host()[0])                    # 10:00 .. 10:04
        if i < 4:
            host.run(60.0)
    host.sleep(minutes * 60.0, awake_s=1.0)      # the lid closes at 10:04
    return host, mon


def test_the_bot_ran_five_cycles_in_a_session_and_the_page_said_live():
    """A 41-minute silence, then a dark-wake cycle: the heartbeat is fresh, the
    loop is not healthy. ``live`` must say so, and the cadence object must carry
    the numbers that make it checkable."""
    host, mon = _five_cycles_then_a_long_sleep(41)
    mon.observe(host()[0])                       # the cycle the wake ran

    body = _serve(host, mon)                     # heartbeat: a moment ago

    assert body["live"] is False, "a fresh heartbeat read as live over a lost session"
    assert body["run_state"] == "asleep", body["run_state"]
    cad = body["cadence"]
    assert cad["state"] == "asleep" and cad["in_session"] is True
    assert cad["longest_gap_s"] >= 41 * 60.0
    assert cad["cycles_last_30m"] == 1 and cad["expected"] == 30
    assert cad["entries_blocked"] is True
    assert cad["since"] is not None and cad["last_cycle_age_s"] == 0.0
    assert "41 minutes" in cad["message"], cad["message"]
    assert cad["last_gap"]["notice"].startswith("no cycle began from 10:04 to 10:45 ET")
    for key in ("late_after_s", "act_after_s", "asleep_after_s", "cycle_period_s"):
        assert cad[key] > 0, key


def test_a_page_served_by_a_stalled_loop_says_so_on_first_paint():
    """No wake, no new cycle: the page is served by the very process whose loop is
    not turning. The last cycle is 41 minutes old and counting; the first reading
    the page ever takes must already be ``asleep``, whatever the heartbeat says."""
    host, mon = _five_cycles_then_a_long_sleep(41)   # no observe: the loop is silent

    body = _serve(host, mon, heartbeat_fresh=True)

    assert body["cadence"]["state"] == "asleep"
    assert body["live"] is False and body["run_state"] == "asleep"
    assert "has not run a cycle for 41 minutes" in body["cadence"]["message"]
    assert "not watching the market or any position" in body["cadence"]["message"]

    stale = _serve(host, mon, heartbeat_fresh=False)
    assert stale["live"] is False and stale["run_state"] == "stale", (
        "a stale heartbeat keeps its own, harsher word")
    assert stale["cadence"]["state"] == "asleep"


def test_a_healthy_session_still_reads_live_and_says_nothing():
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    for _ in range(8):
        mon.observe(host()[0])
        host.run(60.0)
    body = _serve(host, mon)
    assert body["live"] is True and body["run_state"] == "live"
    assert body["cadence"]["state"] == "ok" and body["cadence"]["message"] == ""
    assert body["cadence"]["last_gap"] is None and body["cadence"]["entries_blocked"] is False


def test_the_first_paint_after_a_wake_is_held_until_the_loop_is_back_on_time():
    """Three on-time cycles after the gap, not one: the ladder is still holding
    entries until its second confirmation, and a header that said ``live`` while the
    desk refused entries would read healthier than the desk is."""
    host, mon = _five_cycles_then_a_long_sleep(41)
    mon.observe(host()[0])
    seen = []
    for _ in range(4):
        host.run(60.0)
        mon.observe(host()[0])
        body = _serve(host, mon)
        seen.append((body["live"], body["cadence"]["state"]))
    assert seen[:2] == [(False, "asleep")] * 2, seen
    assert seen[-1] == (True, "ok"), seen
    last = _serve(host, mon)["cadence"]["last_gap"]
    assert last is not None and last["notice"], (
        "once the loop is back the lost minutes are still on the page for the day")


def test_a_late_loop_is_still_live_but_the_page_says_it_is_late():
    host = FakeHost(TEN_AM)
    mon = CadenceMonitor(CONFIG, clock=host, power=fixed_power("ac"))
    mon.observe(host()[0])
    host.run(100.0)                               # over 90 s, under 120 s
    mon.observe(host()[0])
    body = _serve(host, mon)
    assert body["cadence"]["state"] == "late" and body["cadence"]["entries_blocked"] is False
    assert body["live"] is True, "late is slow, not absent: `live` keeps its meaning"


def test_a_state_with_no_guard_wired_serves_null_not_calm():
    body = _serve(FakeHost(TEN_AM), None)
    assert body["cadence"] is None
    assert body["live"] is True and body["run_state"] == "live"


def test_a_cadence_the_monitor_could_not_read_is_served_as_unknown():
    class Broken:
        def snapshot(self, **_kw):
            raise RuntimeError("the calendar fell over")

    body = _serve(FakeHost(TEN_AM), Broken())
    assert body["cadence"]["state"] == "unknown"
    assert "cannot say whether the loop is running on time" in body["cadence"]["message"]
