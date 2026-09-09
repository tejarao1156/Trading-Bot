"""Regressions in the layer that keeps the bot alive and says so honestly.

`tests/test_supervisor.py` covers what the supervisor, watchdog and checkpoint
are *for*. These cover the times they were working and reporting it wrongly,
which is the worse failure of the two: an operator reading a green watchdog has
no reason to look further.
"""
import datetime as dt

from tbot.ops.supervisor import Supervisor, Watchdog

NOW = dt.datetime(2026, 9, 9, 5, 48, tzinfo=dt.UTC)


def sup(run, **kw):
    """A supervisor whose sleep is instant, so tests do not wait on backoff."""
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("now", lambda: NOW)
    return Supervisor(run=run, **kw)


# ------------------------------------------------------------------ the stall
def test_a_forced_restart_after_a_stall_is_not_reported_as_a_clean_exit():
    """The watchdog fires, and the operator is told nothing happened.

    `_serve`'s watch thread sees `expired()`, beats the watchdog itself so the
    warning fires once rather than every thirty seconds, and asks the loop to
    come back. The loop then *returns*, so the supervisor recorded the reason as
    "clean exit" -- the same words it uses for a loop that finished normally --
    and that string is what `/api/resilience` shows under `recent`. The one
    failure the watchdog exists to catch reached the dashboard as a non-event.
    """
    wd = Watchdog(timeout_s=0.0)
    calls = {"n": 0}

    def loop():
        calls["n"] += 1
        assert wd.expired()          # what the watch thread sees
        wd.beat()                    # so it fires once, not every 30s
        if calls["n"] >= 2:
            s.request_stop()

    s = sup(loop, watchdog=wd)
    s.supervise()

    assert s.restarts, "a forced restart must be recorded"
    reason = s.restarts[0].reason
    assert "clean exit" not in reason, (
        "a stall reported as a clean exit hides the failure it exists to catch")
    assert "stall" in reason


def test_a_stall_nobody_polled_is_still_named_by_the_supervisor():
    """The watch thread is one observer, and it can be the one that died.

    It is a daemon thread doing a 30-second sleep. If it is gone, or the loop
    returned before it looked, nothing has called `expired()` -- so the
    supervisor asks the watchdog itself rather than trusting that someone else
    already did.
    """
    wd = Watchdog(timeout_s=0.0)
    calls = {"n": 0}

    def loop():
        calls["n"] += 1
        if calls["n"] >= 2:
            s.request_stop()

    s = sup(loop, watchdog=wd)
    s.supervise()
    assert "stall" in s.restarts[0].reason


def test_beating_the_watchdog_does_not_erase_the_record_of_the_stall():
    """The watchdog's own reporting was what hid the failure.

    The watch thread beats the watchdog so the warning does not repeat, which
    resets the clock and advances `beats`. `expired()` then reads false and the
    cycle counter keeps climbing, so every subsequent reading says the loop is
    fine. The count of stall episodes is monotonic for exactly that reason.
    """
    wd = Watchdog(timeout_s=0.0)
    assert wd.expired()
    beats_before = wd.beats
    wd.beat()
    assert wd.beats == beats_before + 1, "the counter climbs, as it did live"
    assert wd.stalls == 1, "the fact must outlive the clock that was reset"
    assert wd.last_stall_idle_s is not None


def test_a_stall_is_counted_once_per_episode_not_once_per_observer():
    """`expired()` is asked by the watch thread and by every dashboard poll.

    Counting a stall on each call would make the number a measure of how often
    somebody looked.
    """
    wd = Watchdog(timeout_s=0.0)
    for _ in range(5):
        wd.expired()
    assert wd.stalls == 1
    wd.beat()                                 # progress: the episode is over
    assert wd.expired()
    assert wd.stalls == 2
