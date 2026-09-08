"""Staying online: the supervisor, watchdog and checkpoint.

Every test here describes a way the system has to survive something nobody
wrote a branch for.
"""
import datetime as dt
import json

from tbot.ops.supervisor import Checkpoint, Supervisor, Watchdog

NOW = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)


def sup(run, **kw):
    """A supervisor whose sleep is instant, so tests do not wait on backoff."""
    kw.setdefault("sleep", lambda s: None)
    kw.setdefault("now", lambda: NOW)
    return Supervisor(run=run, **kw)


# ------------------------------------------------------------------- restarts
def test_an_unhandled_exception_restarts_the_loop():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("network gone")
        s.request_stop()

    s = sup(flaky)
    s.supervise()
    assert calls["n"] == 3, "it must keep going until it succeeds"


def test_an_error_no_one_anticipated_is_still_caught():
    """The point of the layer: failures nobody wrote a branch for.

    Not ValueError or ConnectionError, which somebody thought about, but
    something arbitrary from a library after an upgrade.
    """
    class SomethingNew(BaseException):
        pass

    calls = {"n": 0}

    def exotic():
        calls["n"] += 1
        if calls["n"] == 1:
            raise SomethingNew("a library changed under us")
        s.request_stop()

    s = sup(exotic)
    s.supervise()
    assert calls["n"] == 2


def test_a_clean_return_is_also_restarted():
    """A loop that exits without being asked has failed, quietly.

    This is the subtle one. Nothing raised, so nothing looks wrong, but the bot
    is no longer trading. Silence is not health.
    """
    calls = {"n": 0}

    def quits():
        calls["n"] += 1
        if calls["n"] >= 2:
            s.request_stop()

    s = sup(quits)
    s.supervise()
    assert calls["n"] == 2
    assert "clean exit" in s.restarts[0].reason


def test_a_requested_stop_does_not_restart():
    calls = {"n": 0}

    def obedient():
        calls["n"] += 1
        s.request_stop()

    s = sup(obedient)
    s.supervise()
    assert calls["n"] == 1
    assert s.restarts == []


def test_the_operator_interrupting_stops_it():
    """Ctrl-C means stop, not restart."""
    def interrupted():
        raise KeyboardInterrupt

    s = sup(interrupted)
    s.supervise()
    assert s.restarts == []


# -------------------------------------------------------------------- backoff
def test_backoff_grows_but_never_past_the_cap():
    """An outage at the open must not leave the bot asleep past the close."""
    s = sup(lambda: None, backoff_cap_s=60.0)
    assert all(s._backoff(n) <= 60.0 for n in range(1, 40))
    assert s._backoff(20) > s._backoff(1)


def test_backoff_is_jittered():
    """Without jitter, every restart hits a recovering source in lockstep."""
    s = sup(lambda: None)
    assert len({round(s._backoff(5), 6) for _ in range(20)}) > 1


def test_a_long_stable_run_resets_the_backoff():
    """A bad patch this morning must not slow recovery this afternoon."""
    import time
    calls = {"n": 0}
    clock = {"t": 0.0}

    def slow_then_fail():
        calls["n"] += 1
        clock["t"] += 10_000       # it stayed up a long time
        if calls["n"] >= 3:
            s.request_stop()
        raise RuntimeError("failed again, much later")

    s = sup(slow_then_fail, stable_after_s=300.0)
    real = time.monotonic
    time.monotonic = lambda: clock["t"]
    try:
        s.supervise()
    finally:
        time.monotonic = real
    assert all(r.attempt == 1 for r in s.restarts), "backoff should not accumulate"


def test_restarts_can_be_capped_for_tests():
    s = sup(lambda: (_ for _ in ()).throw(RuntimeError("x")), max_restarts=3)
    assert s.supervise() == 3


def test_a_failing_restart_hook_does_not_stop_recovery():
    """Recovery must not depend on the thing that reports it."""
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] >= 2:
            s.request_stop()
        raise RuntimeError("boom")

    def bad_hook(_r):
        raise RuntimeError("the alerting system is also down")

    s = sup(flaky, on_restart=bad_hook)
    s.supervise()
    assert calls["n"] == 2


def test_every_restart_is_recorded():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] >= 3:
            s.request_stop()
        raise ValueError("disk full")

    s = sup(flaky)
    s.supervise()
    assert len(s.restarts) == 2
    assert "ValueError" in s.restarts[0].reason
    assert "restart #1" in s.restarts[0].describe()


# ------------------------------------------------------------------- watchdog
def test_a_stalled_loop_is_detected_without_any_exception():
    """A hung read raises nothing. Only an outside clock can see it."""
    w = Watchdog(timeout_s=0.0)
    w.beat()
    assert w.expired()


def test_a_beating_loop_is_not_stalled():
    w = Watchdog(timeout_s=300.0)
    w.beat()
    assert not w.expired()
    assert w.beats == 1


def test_the_watchdog_reports_how_long_it_has_been_idle():
    w = Watchdog(timeout_s=300.0)
    w.beat()
    assert w.idle_s >= 0.0


# ----------------------------------------------------------------- checkpoint
def test_state_survives_the_process(tmp_path):
    c = Checkpoint(tmp_path / "state.json")
    assert c.save({"cycles": 42, "cash": 4931.20})
    assert c.load()["cycles"] == 42


def test_a_checkpoint_records_when_it_was_written(tmp_path):
    c = Checkpoint(tmp_path / "state.json")
    c.save({"cycles": 1})
    assert "saved_at" in c.load()


def test_no_checkpoint_yet_is_not_an_error(tmp_path):
    assert Checkpoint(tmp_path / "absent.json").load() == {}


def test_a_corrupt_checkpoint_starts_fresh_rather_than_refusing_to_boot(tmp_path):
    """The recovery layer must never be the cause of the outage."""
    p = tmp_path / "state.json"
    p.write_text("{ truncated mid-write")
    assert Checkpoint(p).load() == {}


def test_a_half_written_checkpoint_is_never_visible(tmp_path):
    """Atomic rename: a reader sees the whole old file or the whole new one."""
    p = tmp_path / "state.json"
    c = Checkpoint(p)
    c.save({"cycles": 1})
    c.save({"cycles": 2})
    assert json.loads(p.read_text())["cycles"] == 2
    assert not list(tmp_path.glob("*.tmp")), "no partial files left behind"


def test_an_unwritable_checkpoint_does_not_stop_the_bot(tmp_path):
    """Losing memory is bad. Refusing to trade because of it is worse."""
    c = Checkpoint(tmp_path / "state.json")
    c.path = tmp_path / "nonexistent-dir" / "deep" / "state.json"
    assert c.save({"cycles": 1}) is False


# -------------------------------------------------------------- auto-restart
def test_the_job_restarts_on_a_non_zero_exit(tmp_path):
    """KeepAlive/SuccessfulExit=false is what survives a kill or a reboot."""
    from tbot.ops.service import render_plist

    xml = render_plist(executable="/usr/local/bin/tbot",
                       working_dir=str(tmp_path), port=8000)
    assert "<key>KeepAlive</key>" in xml
    assert "<key>SuccessfulExit</key><false/>" in xml


def test_the_job_starts_itself_at_login(tmp_path):
    """Nobody should have to remember to start the bot."""
    from tbot.ops.service import render_plist

    assert "<key>RunAtLoad</key>\n  <true/>" in render_plist(
        executable="/x", working_dir=str(tmp_path)).replace("><", ">\n  <")


def test_a_job_that_fails_instantly_is_throttled(tmp_path):
    """Without this, a broken build spins launchd at full speed."""
    from tbot.ops.service import render_plist

    xml = render_plist(executable="/x", working_dir=str(tmp_path))
    assert "<key>ThrottleInterval</key><integer>30</integer>" in xml


def test_logs_are_captured_so_a_crash_leaves_evidence(tmp_path):
    from tbot.ops.service import render_plist

    xml = render_plist(executable="/x", working_dir=str(tmp_path))
    assert "tbot.err.log" in xml and "tbot.out.log" in xml
    assert (tmp_path / "logs").is_dir()


def test_it_is_a_user_agent_not_a_root_daemon():
    """A trading bot that needs sudo to install is a worse trade."""
    from tbot.ops.service import plist_path

    assert "LaunchAgents" in str(plist_path())
    assert not str(plist_path()).startswith("/Library")
