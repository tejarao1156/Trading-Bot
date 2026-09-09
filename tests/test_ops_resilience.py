"""Regressions in the layer that keeps the bot alive and says so honestly.

`tests/test_supervisor.py` covers what the supervisor, watchdog and checkpoint
are *for*. These cover the times they were working and reporting it wrongly,
which is the worse failure of the two: an operator reading a green watchdog has
no reason to look further.
"""
import datetime as dt
import os
import stat
import subprocess

import pytest

from tbot.ops import service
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


# ---------------------------------------------------------------- the service
@pytest.fixture()
def home(tmp_path, monkeypatch):
    """A HOME of our own, and launchctl replaced.

    Never the real one: `install` runs `launchctl load -w`, and this is a
    machine with the bot already running on it.
    """
    monkeypatch.setattr(service.Path, "home", staticmethod(lambda: tmp_path))
    ran = []
    monkeypatch.setattr(subprocess, "run",
                        lambda argv, **kw: ran.append(argv) or
                        subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr(service.sys, "platform", "darwin")
    return tmp_path, ran


def test_the_job_definition_is_not_world_readable_because_it_holds_secrets(home):
    """`--install-service` copies every ALPACA_/OPENROUTER_/SUPABASE_ variable
    into the plist so launchd, which reads no shell profile, can see them.

    It was written with `Path.write_text`, which creates at 0644 -- readable by
    every account on the machine. The project already states the rule for the
    same secrets in `config_table.NEVER_SHARED`: "they belong in .env at mode
    600, never in a table that anyone with read access can select from."
    """
    _tmp, _ran = home
    path = service.install(port=8787, executable="/usr/bin/tbot",
                           working_dir="/tmp/wd",
                           env={"ALPACA_API_SECRET": "s3cret"})
    assert "s3cret" in path.read_text(), "the secret really is in the file"
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_a_reinstall_tightens_a_plist_an_earlier_version_left_open(home):
    """The file already exists at 0644 on any machine installed before this
    change, and writing over it keeps the mode it had."""
    _tmp, _ran = home
    path = service.plist_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("old")
    path.chmod(0o644)
    service.install(port=8787, executable="/usr/bin/tbot", working_dir="/tmp/wd",
                    env={"SUPABASE_DB_URL": "postgresql://u:p%40x@h:6543/postgres"})
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600


def test_installing_where_there_is_no_launchd_says_so_instead_of_filenotfound(
        tmp_path, monkeypatch):
    """`subprocess.run(["launchctl", ...])` raises FileNotFoundError on Linux,
    from inside a function whose error the operator has to decode.

    Auto-start here is launchd, which is macOS only. Saying that is the honest
    answer; a traceback naming a missing binary is not.
    """
    monkeypatch.setattr(service.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(service.sys, "platform", "linux")
    with pytest.raises(service.ServiceUnsupported) as exc:
        service.install(port=8787, executable="/usr/bin/tbot",
                        working_dir="/tmp/wd")
    assert "launchd" in str(exc.value)
    assert not (tmp_path / "Library").exists(), (
        "nothing is written where it could never be loaded")


def test_reading_the_service_status_off_launchd_never_raises(tmp_path, monkeypatch):
    """Status is read-only and is called by `--service-status`. It must report
    that it cannot know, rather than fail."""
    monkeypatch.setattr(service.Path, "home", staticmethod(lambda: tmp_path))
    monkeypatch.setattr(service.sys, "platform", "linux")
    st = service.status()
    assert st["installed"] is False
    assert st["supported"] is False
    assert "launchd" in st["reason"]
    assert service.uninstall() is False


def test_a_missing_launchctl_on_a_mac_does_not_lose_the_written_job(home,
                                                                   monkeypatch):
    """A stripped or sandboxed macOS still has ~/Library/LaunchAgents.

    The plist is the durable half and is worth writing; failing to load it is
    reported rather than raised, because the operator can load it by hand.
    """
    _tmp, _ran = home

    def missing(*_a, **_k):
        raise FileNotFoundError(2, "No such file or directory", "launchctl")

    monkeypatch.setattr(subprocess, "run", missing)
    path = service.install(port=8787, executable="/usr/bin/tbot",
                           working_dir="/tmp/wd")
    assert path.exists()
