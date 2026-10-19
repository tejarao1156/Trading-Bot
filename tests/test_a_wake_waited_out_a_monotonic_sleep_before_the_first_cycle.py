"""CADENCE-GUARD: a 45-second dark wake was spent finishing a wait the host slept through.

**The mistake this prevents.** The loop idles on ``Event.wait``, which runs on the
monotonic clock, and the monotonic clock does not advance while the Mac sleeps. A
cycle ends, the loop starts a 50-second wait, the lid closes after ten seconds, and
the machine wakes an hour later for 45 seconds: the wait still has 40 seconds to
run, so the dark wake is spent waiting and the cycle that would have run gets the
five seconds that are left. It needs 10 seconds at the median and 34 at the 99th
percentile (the 16 Oct cadence audit, 5a). That is why the bot ran a cycle in only
30 of the 40 wakes on 15-16 Oct, and why those cycles mostly finished on the *next*
wake.

**What these pin.** A poll thread reads wall-minus-monotonic every five seconds
(the existing ``host_sleep_gap_s``, 20 s) and, on the first poll after a wake, tells
the monitor and cuts the loop's idle wait so the first cycle starts at once. It
never cuts a cycle that is running, never leaves the shared stop event set (which
would make every later wait return immediately), and decides and sends nothing.
"""
import threading
import time

from tbot.app import Application
from tbot.engine import CycleResult
from tbot.ops.cadence import WakeSeen, WakeWatcher
from tbot.ops.health import Level
from tbot.risk.portfolio import Portfolio
from tests._cadence_support import TEN_AM, monitor_on
from tests._host_sleep_support import FakeHost


def _watcher(host, seen):
    return WakeWatcher(host, threshold_s=20.0, poll_s=5.0, on_wake=seen.append)


def test_a_wake_waited_out_a_monotonic_sleep_before_the_first_cycle():
    """The poll sees an hour of hidden time on its first look after a dark wake."""
    host, seen = FakeHost(TEN_AM), []
    watcher = _watcher(host, seen)
    assert watcher.poll_once() is None, "the baseline reading is not a wake"
    host.run(5.0)
    assert watcher.poll_once() is None
    host.sleep(3600.0, awake_s=1.0)                    # the lid closes; a dark wake
    found = watcher.poll_once()
    assert found is not None and 3590.0 < found.hidden_s <= 3600.0, found
    assert seen == [found]
    assert watcher.poll_once() is None, "one wake is one event"


def test_a_healthy_poll_reads_under_a_second_and_a_nap_over_twenty_is_a_wake():
    host, seen = FakeHost(TEN_AM), []
    watcher = _watcher(host, seen)
    watcher.poll_once()
    for _ in range(20):
        host.run(5.0)
        assert watcher.poll_once() is None
    host.sleep(19.0, awake_s=0.0)
    assert watcher.poll_once() is None, "19 s of hidden time is under the line"
    host.sleep(21.0, awake_s=0.0)
    assert watcher.poll_once() is not None
    assert len(seen) == 1


def test_an_unreadable_clock_is_said_once_and_never_raises():
    seen = []
    watcher = WakeWatcher(lambda: (_ for _ in ()).throw(RuntimeError("clock")),
                          threshold_s=20.0, on_wake=seen.append)
    assert watcher.poll_once() is None and seen == []

    naive = FakeHost(TEN_AM)
    watcher2 = WakeWatcher(lambda: (naive.wall.replace(tzinfo=None), naive.mono),
                           threshold_s=20.0, on_wake=seen.append)
    watcher2.poll_once()
    naive.sleep(3600.0)
    assert watcher2.poll_once() is None, "a naive stamp is an error, never a guess at UTC"


def test_a_handler_that_raises_does_not_kill_the_poll():
    host = FakeHost(TEN_AM)

    def boom(_seen):
        raise RuntimeError("handler")

    watcher = WakeWatcher(host, threshold_s=20.0, on_wake=boom)
    watcher.poll_once()
    host.sleep(600.0)
    assert watcher.poll_once() is not None
    host.sleep(600.0)
    assert watcher.poll_once() is not None


def test_the_thread_polls_and_stops_when_the_process_is_stopped():
    host, seen = FakeHost(TEN_AM), []
    stop = threading.Event()
    watcher = WakeWatcher(host, threshold_s=20.0, poll_s=0.01, on_wake=seen.append,
                          should_stop=stop.is_set)
    watcher.start()
    watcher.start()                                    # idempotent
    time.sleep(0.05)
    host.sleep(3600.0)
    deadline = time.monotonic() + 3.0
    while not seen and time.monotonic() < deadline:
        time.sleep(0.01)
    assert len(seen) == 1
    stop.set()
    deadline = time.monotonic() + 3.0
    while watcher.alive and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not watcher.alive, "the poll thread outlived the process's stop"


# ------------------------------------------------------- the loop's own wait
def _app(host, *, cycle_s=30.0, cls=Application):
    app = cls(config={"cycle_seconds": cycle_s, "host_sleep_gap_s": 20.0},
              engine=_Engine(host), fetcher=None, registry=None,
              cadence=monitor_on(host))
    app._wake_watcher = _NoThread()
    return app


class _StopArrivesAfterTheLoopCheck(Application):
    """An application whose process is told to stop in the one window the early-wake
    block of ``run`` has to survive.

    ``run`` tests ``self._stop`` at the top of its loop and, a few bytecodes later,
    reads ``self._woke_early`` to start the cycle the wake poll asked for. A SIGTERM
    handler runs on the main thread between any two bytecodes, so a stop can land
    exactly there: after the loop condition saw ``_stop`` False and before the
    early-wake block runs. Nothing in a test can wait for that window, so this class
    opens it: the first time the loop condition goes on to ask whether a restart was
    requested (it only asks once ``_stop`` has read False), ``request_stop`` is
    called, exactly as the signal handler calls it, and the answer is still "no
    restart". ``fired`` is how a test knows it really happened inside ``run``.
    """

    arm_stop: bool = False
    fired: bool = False
    _restart_flag: bool = False

    @property
    def _restart_loop(self) -> bool:
        if self.arm_stop and not self.fired:
            self.fired = True
            self.request_stop()
        return self._restart_flag

    @_restart_loop.setter
    def _restart_loop(self, value: bool) -> None:
        self._restart_flag = value


class _Engine:
    def __init__(self, host):
        self.host_clock = host
        self.portfolio = Portfolio(starting_cash=5000.0)


class _NoThread:
    def start(self):
        pass


def _result():
    return CycleResult(at=TEN_AM, level=Level.L4_FULL, market_open=True, news_items=0,
                       clusters=0, candidates=0)


def test_a_wake_cut_the_idle_wait_so_the_first_cycle_started_at_once():
    """A 30-second wait, a wake noticed 0.1 s into it: the second cycle starts within
    a second, not after the wait, and the stop event is not left set behind it."""
    host = FakeHost(TEN_AM)
    app = _app(host)
    seen = WakeSeen(at=host.wall, hidden_s=3600.0)
    stamps, event_state = [], []

    def run_once(now=None):
        stamps.append(time.monotonic())
        if len(stamps) == 1:
            threading.Timer(0.1, app._on_host_wake, args=(seen,)).start()
        else:
            event_state.append(app._wake.is_set())
            app.request_stop()
        return _result()

    app.run_once = run_once                            # type: ignore[method-assign]
    app.run(max_cycles=None)

    assert len(stamps) == 2
    assert stamps[1] - stamps[0] < 5.0, (
        f"the second cycle started {stamps[1] - stamps[0]:.1f}s after the first: "
        "the idle wait ran to its end")
    assert event_state == [False], (
        "the early-wake event was left set, so every later wait returns at once")
    assert app.cadence.last_wake() == seen


def test_a_wake_during_a_running_cycle_is_left_alone():
    host = FakeHost(TEN_AM)
    app = _app(host)
    seen = WakeSeen(at=host.wall, hidden_s=900.0)
    inside = []

    def run_once(now=None):
        app._on_host_wake(seen)                        # called on the poll thread in life
        inside.append((app._woke_early, app._wake.is_set()))
        app.request_stop()
        return _result()

    app.run_once = run_once                            # type: ignore[method-assign]
    app.run(max_cycles=None)
    assert inside == [(False, False)], inside
    assert app.cadence.last_wake() == seen, "it is still remembered for the gap's evidence"


def test_a_stop_asked_for_during_an_early_wake_is_not_lost():
    """The early-wake block of ``run`` clears the wake flag and the shared event; a
    stop that arrives between the loop's check and that block must survive it.

    The wake poll has cut the idle wait (``_woke_early`` and ``_wake`` are set, as
    ``_on_host_wake`` leaves them) and the process is then told to stop, after the
    loop condition has read ``_stop`` as False and before the block runs. The cycle
    the loop had already committed to still runs, and then the loop ends: it must
    not run another, and the stop must still be standing when ``run`` returns.
    A block that cleared ``_stop`` along with ``_woke_early`` would start that cycle
    with the stop already withdrawn and carry on trading until the next signal.
    """
    host = FakeHost(TEN_AM)
    app = _app(host, cycle_s=0.05, cls=_StopArrivesAfterTheLoopCheck)
    app._woke_early = True
    app._wake.set()
    app.arm_stop = True
    stop_standing_when_the_cycle_began = []

    def run_once(now=None):
        stop_standing_when_the_cycle_began.append(app._stop)
        if len(stop_standing_when_the_cycle_began) >= 3:
            app.request_stop()       # only so a loop that lost the stop ends the test
        return _result()

    app.run_once = run_once                            # type: ignore[method-assign]
    app.run(max_cycles=None)

    assert app.fired, "the stop never arrived inside run(); this test did not reach the window"
    assert app._woke_early is False, (
        "run() never executed its early-wake block, so this test pinned nothing about it")
    assert stop_standing_when_the_cycle_began == [True], (
        "the stop was cleared along with the early-wake flag: "
        f"{len(stop_standing_when_the_cycle_began)} cycle(s) began, stop standing at "
        f"each: {stop_standing_when_the_cycle_began}")
    assert app._stop is True, "the stop was lost"


def test_a_stop_asked_for_before_the_loop_started_runs_no_cycle():
    """A stop that is already standing when ``run`` is entered ends it at once, even
    with an early wake pending. (The first form of the test above, kept: it is the
    entry check's test, and it cannot reach the early-wake block.)"""
    host = FakeHost(TEN_AM)
    app = _app(host)
    app._woke_early = True
    app._wake.set()
    app.request_stop()
    runs = []
    app.run_once = lambda now=None: runs.append(1) or _result()   # type: ignore[method-assign]
    app.run(max_cycles=None)
    assert runs == [], "the loop ran a cycle with a stop already standing"


def test_a_finite_run_starts_no_poll_thread():
    host = FakeHost(TEN_AM)
    app = Application(config={"cycle_seconds": 60.0}, engine=_Engine(host), fetcher=None,
                      registry=None, cadence=monitor_on(host))
    app._start_wake_watcher(5)
    assert app._wake_watcher is None, "--once and --cycles N runs must not start a thread"
    app2 = Application(config={"cycle_seconds": 60.0}, engine=_Engine(host), fetcher=None,
                       registry=None, cadence=None)
    app2._start_wake_watcher(None)
    assert app2._wake_watcher is None, "no guard wired, no thread"


def test_the_poll_thread_is_started_once_for_an_indefinite_run():
    host = FakeHost(TEN_AM)
    app = Application(config={"cycle_seconds": 60.0, "host_sleep_gap_s": 20.0},
                      engine=_Engine(host), fetcher=None, registry=None,
                      cadence=monitor_on(host))
    try:
        app._start_wake_watcher(None)
        first = app._wake_watcher
        assert isinstance(first, WakeWatcher) and first.alive
        assert first.threshold_s == 20.0
        app._start_wake_watcher(None)                  # a supervisor restart of the loop
        assert app._wake_watcher is first
    finally:
        app._stop = True
        first.stop()


def test_closing_the_application_stops_the_poll_thread():
    """The shutdown path: the thread is a daemon and also ends on ``_stop``, but the
    close is what makes it prompt, and a stop that nobody calls is a stop that
    only the test suite ever exercised."""
    host = FakeHost(TEN_AM)
    app = Application(config={"cycle_seconds": 60.0, "host_sleep_gap_s": 20.0},
                      engine=_Engine(host), fetcher=_Closable(), registry=None,
                      cadence=monitor_on(host))
    app._start_wake_watcher(None)
    watcher = app._wake_watcher
    assert watcher.alive
    app.close()
    deadline = time.monotonic() + 3.0
    while watcher.alive and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not watcher.alive, "Application.close() left the host-wake poll running"


class _Closable:
    def close(self):
        pass
