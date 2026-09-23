"""The instance lock's exit statuses, where launchd is the one reading them.

Two mistakes, both about what the process says on its way out rather than
about the lock itself:

* A write that failed *after* the ``flock`` was taken -- a full disk, a quota,
  an I/O error on the ~300-byte holder record -- escaped ``acquire`` as a raw
  ``OSError``. ``acquire_for_process`` catches only ``AlreadyRunning`` and
  ``LockUnavailable``, so ``main`` died with a traceback and exit 1 instead of
  the designed operator message and exit 75, and the module's own docstring
  names "a full disk" as a ``LockUnavailable`` cause.
* The launchd service that lost the lock to a *hand-run* bot exited zero. The
  plist says ``SuccessfulExit`` false, so zero means launchd never starts the
  job again. The moment the operator's ``tbot --once`` or hand-run ``--serve``
  ended, nothing was running -- for the rest of the session, reported as
  success.

The holder is a real child process where it matters, because the property
under test is what the *other* process does while a separate one holds the
kernel lock.
"""
from __future__ import annotations

import contextlib
import errno
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tbot.ops import instance_lock
from tbot.ops.instance_lock import (
    FREE,
    LOCK_UNAVAILABLE_EXIT_CODE,
    LOSER_EXIT_CODE,
    InstanceLock,
    LockUnavailable,
    acquire_for_process,
    peek,
)

CHILD = Path(__file__).parent / "fixtures" / "instance_lock_child.py"
SPAWN_TIMEOUT_S = 20.0


@pytest.fixture
def holder():
    """A separate bot-shaped process that holds the lock until told to stop.

    Stands in for the operator's hand-run ``tbot --once`` / ``--serve``: it is
    started from a shell, not by launchd, and it will end.
    """
    started: list[subprocess.Popen] = []

    def start(data_dir: Path) -> subprocess.Popen:
        env = dict(os.environ, PYTHONUNBUFFERED="1")
        proc = subprocess.Popen(
            [sys.executable, str(CHILD), str(data_dir), "0"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env=env)
        started.append(proc)
        deadline = time.monotonic() + SPAWN_TIMEOUT_S
        while time.monotonic() < deadline:
            line = proc.stdout.readline().strip()
            if line.startswith("HELD "):
                return proc
            if proc.poll() is not None:
                raise AssertionError(f"holder exited: {proc.stderr.read()}")
        raise AssertionError("holder never took the lock")

    yield start
    for proc in started:
        if proc.poll() is None:
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=5)
        for stream in (proc.stdin, proc.stdout, proc.stderr):
            if stream is not None:
                stream.close()


def _as_the_launchd_service(monkeypatch) -> None:
    """What launchd hands the live job, measured on pid 12250 on 2026-09-23:
    parent pid 1, and ``XPC_SERVICE_NAME=ai.wybe.tbot`` in its environment."""
    monkeypatch.setattr(os, "getppid", lambda: 1)
    monkeypatch.setenv("XPC_SERVICE_NAME", "ai.wybe.tbot")


def _as_an_operators_shell(monkeypatch) -> None:
    """A hand-run process: a shell's pid as parent, and whatever XPC name the
    terminal application carries (measured in this session:
    ``application.com.microsoft.VSCode.<n>.<n>``) -- never the job's label."""
    monkeypatch.setattr(os, "getppid", lambda: 4242)
    monkeypatch.setenv("XPC_SERVICE_NAME",
                       "application.com.microsoft.VSCode.194027794.194027803")


# ------------------------------------------ finding 29: exit zero to launchd
def test_the_service_lost_to_a_hand_run_bot_exited_zero_and_launchd_never_restarted_it(
        tmp_path, holder, monkeypatch, capsys):
    """A clean exit is a failure.

    Zero is right for a loser only while the holder is the thing launchd keeps
    alive. When the launchd service is the loser, the holder is by definition
    *not* that job -- one label runs one process -- so it is a person's
    process, and it will end. The service must exit non-zero so launchd's
    30-second throttle brings it back when the hand-run bot lets go.
    """
    data = tmp_path / "book"
    hand_run = holder(data)
    _as_the_launchd_service(monkeypatch)

    outcome = acquire_for_process(data)

    assert outcome.lock is None, "two bots on one directory"
    assert outcome.exit_code != 0, (
        "the launchd service exited 0 after losing to a hand-run bot; with "
        "SuccessfulExit=false launchd never starts it again")
    assert outcome.exit_code == LOCK_UNAVAILABLE_EXIT_CODE
    err = capsys.readouterr().err
    assert "already owns this data directory" in err, err
    assert f"Exiting {LOCK_UNAVAILABLE_EXIT_CODE}" in err, (
        "the operator is not told the service will come back on its own\n"
        + err)

    # And the retry launchd makes once the hand-run bot is gone succeeds.
    hand_run.stdin.write("release\n")
    hand_run.stdin.flush()
    assert hand_run.wait(timeout=SPAWN_TIMEOUT_S) == 0
    retry = acquire_for_process(data)
    try:
        assert retry.lock is not None and retry.exit_code == 0
    finally:
        if retry.lock is not None:
            retry.lock.release()


def test_the_service_lost_through_a_wrapper_script_and_still_exited_zero(
        tmp_path, holder, monkeypatch):
    """The label, not only the parent pid.

    A plist whose program is a wrapper that forks python rather than
    ``exec``-ing it gives the bot a parent other than launchd. launchd's
    ``XPC_SERVICE_NAME`` is inherited through the wrapper, so it still names
    the job.
    """
    data = tmp_path / "book"
    holder(data)
    monkeypatch.setattr(os, "getppid", lambda: 4242)
    monkeypatch.setenv("XPC_SERVICE_NAME", "ai.wybe.tbot")

    outcome = acquire_for_process(data)

    assert outcome.lock is None
    assert outcome.exit_code == LOCK_UNAVAILABLE_EXIT_CODE


def test_the_service_exited_zero_when_launchd_did_not_name_it(
        tmp_path, holder, monkeypatch):
    """The parent pid, not only the label.

    ``XPC_SERVICE_NAME`` is a launchd convention rather than a contract, and a
    job started by another supervisor -- or a future launchd that stops
    setting it -- would lose the label. A process whose parent is pid 1 is
    still one a supervisor, not a person, will act on.
    """
    data = tmp_path / "book"
    holder(data)
    monkeypatch.setattr(os, "getppid", lambda: 1)
    monkeypatch.delenv("XPC_SERVICE_NAME", raising=False)

    outcome = acquire_for_process(data)

    assert outcome.lock is None
    assert outcome.exit_code == LOCK_UNAVAILABLE_EXIT_CODE


def test_a_hand_run_double_start_still_exits_zero_for_the_operator(
        tmp_path, holder, monkeypatch):
    """Requirement zero, the other direction: nothing changes at a terminal.

    An operator's second ``tbot`` against a running bot still loses, still
    exits ``LOSER_EXIT_CODE``, and a second bot is still refused. Only the
    process launchd would act on changes its status.
    """
    data = tmp_path / "book"
    holder(data)
    _as_an_operators_shell(monkeypatch)

    outcome = acquire_for_process(data)

    assert outcome.lock is None
    assert outcome.exit_code == LOSER_EXIT_CODE == 0


def test_the_service_label_the_lock_recognises_drifted_from_the_installer():
    """The lock duplicates the label because it may import nothing from
    ``tbot``. Pinned here so a rename of the job cannot silently turn the
    wrapper-script case back into a permanent stop."""
    from tbot.ops import service

    assert instance_lock.SERVICE_LABEL == service.LABEL


# --------------------------- finding 28: a failed record write after flock
def _full_disk_after_truncate(self, fd, holder):
    """The real sequence up to the point a full disk bites: the record has been
    truncated, and the write of the new one fails."""
    os.lseek(fd, 0, os.SEEK_SET)
    os.ftruncate(fd, 0)
    raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))


def test_a_full_disk_after_the_flock_escaped_as_a_traceback_not_exit_75(
        tmp_path, monkeypatch, capsys):
    """The designed outcome for "a full disk" is ``LockUnavailable`` and exit
    75, and ``acquire_for_process`` is the boundary that must deliver it.

    It used to raise ``OSError`` straight out of ``main``: exit 1 and a
    traceback in ``tbot.err.log`` instead of an explanation.
    """
    data = tmp_path / "book"
    monkeypatch.setattr(InstanceLock, "_write", _full_disk_after_truncate)

    outcome = acquire_for_process(data)

    assert outcome.lock is None
    assert outcome.exit_code == LOCK_UNAVAILABLE_EXIT_CODE
    err = capsys.readouterr().err
    assert "ENOSPC" in err, err
    assert "another bot" not in err, err
    # The diagnosis is the harm this finding named, so it is pinned: a full
    # disk must not send the operator off to chown a file that is fine.
    assert "disk holding the data directory is full" in err, err
    assert "chown" not in err, err


def test_a_failed_holder_write_kept_the_flock_it_could_not_describe(
        tmp_path, monkeypatch):
    """The failure must give the lock back, or the next start is refused by a
    process that has already decided not to run.

    A second ``open`` of the same file in this process is a separate open file
    description, so ``flock`` contends with it exactly as another process
    would: if the failed attempt kept its descriptor locked, this raises.
    """
    data = tmp_path / "book"
    monkeypatch.setattr(InstanceLock, "_write", _full_disk_after_truncate)

    failed = InstanceLock(data)
    with pytest.raises(LockUnavailable) as caught:
        failed.acquire()
    assert caught.value.cause.errno == errno.ENOSPC
    assert not failed.held
    assert peek(data).state == FREE

    monkeypatch.undo()
    healed = InstanceLock(data).acquire()
    try:
        assert healed.held
    finally:
        healed.release()
