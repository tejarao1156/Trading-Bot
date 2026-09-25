"""One bot per data directory.

Every test here is named after the mistake it prevents. The mistake at the top
of the list had not yet happened only because nobody had happened to start the
bot twice: there was no single-instance guard anywhere in the repository, while
launchd's ``KeepAlive`` and the operator's own shell are two independent ways to
start a second one on the same ``~/.trading-bot``.

Most of these spawn real processes. The property under test is that the
*kernel* drops an ``flock`` when a process dies, which no in-process double can
honestly imitate: a fake would have to fake the exact thing being measured.

Some of them deliberately do **not** spawn, and that is not laziness. The
hazard that makes ``flock`` the right primitive and ``fcntl.lockf`` the wrong
one is an *in-process* hazard -- a status read inside the bot's own process
dropping the bot's own lock -- and a test that puts the reader in a second
process exercises a scenario where the two primitives behave identically. That
test passed against ``lockf``. It does not any more; see
``test_a_status_read_released_the_running_bots_lock``.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tbot.ops.instance_lock import (
    FREE,
    HELD,
    LOCK_FILENAME,
    LOCK_UNAVAILABLE_EXIT_CODE,
    LOCK_WAIT_S,
    LOSER_EXIT_CODE,
    UNDETERMINED,
    AlreadyRunning,
    Holder,
    InstanceLock,
    LockUnavailable,
    acquire_for_process,
    lock_path_for,
    peek,
)

ROOT = Path(__file__).resolve().parents[1]
CHILD = Path(__file__).parent / "fixtures" / "instance_lock_child.py"
SPAWN_TIMEOUT_S = 20.0
"""Generous: a cold interpreter start on a loaded machine is not a failure."""


# --------------------------------------------------------------- child driving
class Child:
    """A spawned bot-shaped process, driven by line protocol."""

    def __init__(self, proc: subprocess.Popen):
        self.proc = proc
        self.first_line: str | None = None

    def readline(self, timeout_s: float = SPAWN_TIMEOUT_S) -> str:
        """The child's next line, or fail the test rather than hang forever."""
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            line = self.proc.stdout.readline()
            if line:
                return line.strip()
            if self.proc.poll() is not None:
                raise AssertionError(
                    f"child exited (code {self.proc.returncode}) without speaking; "
                    f"stderr: {self.proc.stderr.read()}")
            time.sleep(0.01)
        raise AssertionError(f"child said nothing within {timeout_s}s")

    def release(self) -> None:
        self.proc.stdin.write("release\n")
        self.proc.stdin.flush()

    def kill9(self) -> None:
        """The kill a process cannot clean up after. The whole point."""
        self.proc.send_signal(signal.SIGKILL)

    def wait(self, timeout_s: float = SPAWN_TIMEOUT_S) -> int:
        return self.proc.wait(timeout=timeout_s)


def spawn(data_dir: Path, wait_s: float = 0.0) -> Child:
    """A real, separate interpreter. The child finds ``src`` for itself.

    Deliberately not via ``PYTHONPATH``: that variable is colon-separated and
    this checkout's directory name contains a colon, so the path arrives at the
    child truncated and every spawn dies on ``import tbot``. Measured -- nine of
    these tests failed that way before the child bootstrapped its own path.
    """
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    proc = subprocess.Popen(
        [sys.executable, str(CHILD), str(data_dir), str(wait_s)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, env=env)
    return Child(proc)


@pytest.fixture
def running(request):
    """Spawn children and guarantee none outlives its test."""
    started: list[Child] = []

    def start(data_dir: Path, wait_s: float = 0.0) -> Child:
        child = spawn(data_dir, wait_s)
        started.append(child)
        return child

    yield start
    for child in started:
        if child.proc.poll() is None:
            child.proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            child.proc.wait(timeout=5)
        for stream in (child.proc.stdin, child.proc.stdout, child.proc.stderr):
            if stream is not None:
                stream.close()


@pytest.fixture
def mine(tmp_path):
    """A lock held by *this* process, always released even when a test fails."""
    held: list[InstanceLock] = []

    def take(data_dir, **kw) -> InstanceLock:
        lock = InstanceLock(data_dir).acquire(**kw)
        held.append(lock)
        return lock

    yield take
    for lock in held:
        lock.release()


# ------------------------------------------------------- the mistake, directly
def test_two_bots_on_one_data_dir_both_replayed_the_ledger_and_both_traded(
        tmp_path, running):
    """The defect this module exists for.

    Two processes on one data directory both rebuild the portfolio from the same
    fills, both write new ones, and both send orders. Nothing raises: the second
    bot looks perfectly healthy to itself and to its dashboard.
    """
    data = tmp_path / "book"
    first = running(data)
    held = first.readline()
    assert held.startswith("HELD "), held

    second = running(data)
    assert second.readline() == f"LOST {LOSER_EXIT_CODE}"
    assert second.wait() == LOSER_EXIT_CODE

    # The loser has to say *who* holds it, or the operator is left guessing
    # which of two processes to kill.
    stderr = second.proc.stderr.read()
    holder_pid = held.split()[1]
    assert holder_pid in stderr, stderr
    assert str(data.resolve()) in stderr, stderr

    # And the winner is untouched -- it must not notice the attempt at all.
    assert first.proc.poll() is None


def test_the_losers_explanation_was_printed_twice(tmp_path, running):
    """Printing it *and* logging it through an unconfigured logger doubles it.

    ``acquire_for_process`` runs before ``configure_logging``, so ``log.error``
    falls through to ``logging.lastResort``, which writes to stderr -- the same
    place the print went. Measured: the whole six-line block appeared twice on a
    losing process's stderr.

    The assertion is in two halves on purpose. Counting the *block* catches a
    duplicated print; it does not catch the ``hasHandlers`` guard being removed,
    because the compact log line is worded differently by construction and slips
    past a count of the block's words. So the compact line is asserted absent by
    its own text: on a child with no logging configured, nothing of it may reach
    stderr. Mutating the guard to ``if True:`` fails this test.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")

    second = running(data)
    assert second.readline() == f"LOST {LOSER_EXIT_CODE}"
    second.wait()
    stderr = second.proc.stderr.read()
    assert stderr.count("already owns this data directory") == 1, stderr
    assert "refusing to start" not in stderr, (
        "the compact log line reached an unconfigured logger's lastResort "
        f"handler, which is stderr again:\n{stderr}")


def test_the_log_never_learned_a_second_bot_had_tried_to_start(tmp_path, caplog,
                                                               capsys, mine,
                                                               monkeypatch):
    """The other half of the guard: once logging *is* configured, it must log.

    A guard that silences the duplicate by never logging at all would pass the
    test above and leave the service's log file with no record that a second
    start was attempted. pytest's ``caplog`` installs a handler, so
    ``hasHandlers()`` is true here and the compact line is required.

    Pinned to an operator's shell, not the ambient one: on a machine running
    several other full suites in parallel tonight, a pytest process can itself
    be orphaned and reparented to pid 1 (proved by forking a grandchild whose
    immediate parent exits: its ``getppid()`` becomes 1 within a second) --
    which flips ``_restartable_by_launchd`` to true and this call's exit code
    from ``LOSER_EXIT_CODE`` to ``LOCK_UNAVAILABLE_EXIT_CODE``, exactly as
    happened under the full-suite run (survivor: test-integrity#8 round 2).
    This test is about the log line, not about who launched pytest, so the
    ancestry is pinned the same way ``test_instance_lock_exit_status.py``
    pins it for the hand-run case.
    """
    data = tmp_path / "book"
    monkeypatch.setattr(os, "getppid", lambda: 4242)
    monkeypatch.setenv("XPC_SERVICE_NAME",
                       "application.com.microsoft.VSCode.194027794.194027803")
    mine(data)
    with caplog.at_level("ERROR"):
        outcome = acquire_for_process(data)
    assert outcome.lock is None
    assert outcome.exit_code == LOSER_EXIT_CODE
    assert any("refusing to start" in r.getMessage() for r in caplog.records), (
        [r.getMessage() for r in caplog.records])
    # And still exactly one operator block on stderr, not two.
    assert capsys.readouterr().err.count("already owns this data directory") == 1


def test_blue_green_deploy_was_blocked_by_a_host_wide_lock(tmp_path, running):
    """The lock is scoped to the data directory, never to the host.

    The deploy procedure boots a second process on purpose, on its own
    ``TBOT_DATA_DIR`` and its own port, to prove the new build comes up before
    the old one is stopped. A host-wide lock -- a fixed path in /tmp, a named
    semaphore, a PID file beside the code -- would refuse exactly that, so the
    guard against a double start would have banned the safe deploy.
    """
    blue, green = tmp_path / "blue", tmp_path / "green"
    a, b = running(blue), running(green)
    assert a.readline().startswith("HELD ")
    assert b.readline().startswith("HELD ")
    assert a.proc.poll() is None and b.proc.poll() is None
    assert lock_path_for(blue) != lock_path_for(green)


def test_a_lockfile_left_by_kill_dash_nine_permanently_blocked_the_restart(
        tmp_path, running):
    """A PID file would have. An ``flock`` cannot.

    SIGKILL runs no handler, no ``finally``, no ``atexit``: whatever the dying
    process wrote on disk stays exactly as it was. A lockfile whose mere
    existence means "taken" therefore survives its owner, and launchd's restart
    -- the thing that is supposed to recover the outage -- is refused by the
    corpse of the process it is replacing. The kernel drops an ``flock`` when
    the last descriptor closes, and process death closes them all.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")

    first.kill9()
    assert first.wait() == -signal.SIGKILL

    # The lockfile is still there, and still says a process holds it.
    path = lock_path_for(data)
    assert path.exists(), "the file outlives the process; that is expected"
    record = json.loads(path.read_text())
    assert record["released_at"] is None, "it died before it could say otherwise"

    second = running(data)
    assert second.readline().startswith("HELD "), "the restart must not be blocked"


def test_a_clean_shutdown_left_the_lock_held(tmp_path, running):
    """Release on the ordinary path, not only on the violent one.

    Relying on process death alone would leave the lock held for the lifetime of
    a long-lived parent -- a test session, an operator's shell, anything that
    imports the app and stops the loop without exiting.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")
    first.release()
    assert first.readline() == "RELEASED"
    assert first.wait() == 0

    # A clean release is distinguishable from a kill, which is the only way an
    # operator can tell a deploy from a crash by looking at the directory.
    # Read before the successor starts, because the successor rewrites it.
    record = json.loads(lock_path_for(data).read_text())
    assert record["released_at"] is not None
    assert record["acquired_at"] is not None, "and it still says when it started"

    second = running(data)
    assert second.readline().startswith("HELD ")


# ----------------------------------------------------- the loser's exit status
def test_a_nonzero_loser_exit_became_a_launchd_restart_loop(tmp_path):
    """``KeepAlive`` restarts on the *inverse* of a successful exit.

    From ``man launchd.plist``, ``SuccessfulExit``: "If true, the job will be
    restarted as long as the program exits and with an exit status of zero. If
    false, the job will be restarted in the inverse condition."

    This used to assert ``LOSER_EXIT_CODE == 0`` and nothing else, with the
    whole argument in the docstring -- a tautology that would still pass if the
    plist were flipped to ``SuccessfulExit=true``, at which point zero would be
    the restart loop and the constant would be exactly backwards. So the
    polarity is now read out of the job definition the installer actually
    writes: if that changes, this fails and the constant gets re-derived.
    """
    from tbot.ops import service

    plist = service.render_plist(executable="/opt/tbot/bin/tbot",
                                 working_dir=str(tmp_path),
                                 log_dir=str(tmp_path / "logs"))
    assert "<key>SuccessfulExit</key><false/>" in plist, plist
    # ... therefore a *non-zero* exit is what launchd retries. A process that
    # lost the lock to a healthy bot must not be retried: nothing is wrong, and
    # a 30-second loop would bury the one line that explains it.
    assert LOSER_EXIT_CODE == 0
    # ... and a process that could not evaluate the lock at all must be, because
    # in that case no bot is running.
    assert LOCK_UNAVAILABLE_EXIT_CODE != 0


def test_a_restart_that_overlapped_its_predecessors_shutdown_never_came_back(
        tmp_path):
    """The wait exists because launchd offers the loser no second chance.

    A launchd restart can begin while the predecessor is still inside
    ``app.close()``, flushing sqlite, parquet and HTTP clients -- and the
    predecessor holds the lock for all of it. A successor that refuses to wait
    exits ``LOSER_EXIT_CODE``, which is zero, which ``SuccessfulExit=false``
    means launchd will **never** retry. The bot is then down for the rest of the
    session with a success status on the way out.

    So the looping paths wait, and they wait as long as the throttle: launchd
    would not offer another attempt sooner than that even if it were going to
    offer one at all. Pinned to the plist so the two cannot drift apart.
    """
    from tbot.ops import service

    plist = service.render_plist(executable="/opt/tbot/bin/tbot",
                                 working_dir=str(tmp_path),
                                 log_dir=str(tmp_path / "logs"))
    throttle = re.search(r"<key>ThrottleInterval</key><integer>(\d+)</integer>",
                         plist)
    assert throttle is not None, plist
    assert float(throttle.group(1)) <= LOCK_WAIT_S, (
        f"the wait ({LOCK_WAIT_S}s) is shorter than launchd's throttle "
        f"({throttle.group(1)}s), so a restart that overlaps its predecessor "
        f"gives up before launchd could have tried again -- and after an exit "
        f"of zero it never tries again at all")


def test_a_lockfile_this_process_could_not_open_became_a_restart_loop(
        tmp_path, running):
    """Losing the race and failing to read the lockfile are different events.

    A lockfile left root-owned by a ``sudo tbot``, or restored from a backup
    with someone else's ownership, makes ``os.open`` raise ``EACCES``. That used
    to escape ``acquire_for_process`` as a bare ``PermissionError``: a traceback
    out of ``main``, a non-zero exit, and launchd respawning every 30 seconds
    forever -- the exact anti-pattern the exit-code argument exists to avoid,
    reached by a permissions accident.

    It is now a typed ``LockUnavailable`` with an operator message naming the
    cause and the fix. The exit code is deliberately *not* the loser's zero:
    here no bot is running, and an exit of zero would stop the job for the day.
    """
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"{}")
    os.chmod(path, 0o000)
    try:
        blocked = running(data)
        assert blocked.readline() == f"LOST {LOCK_UNAVAILABLE_EXIT_CODE}"
        assert blocked.wait() == LOCK_UNAVAILABLE_EXIT_CODE
        stderr = blocked.proc.stderr.read()
        assert "could not be taken *or ruled out*" in stderr, stderr
        assert "EACCES" in stderr, stderr
        assert "another bot" not in stderr, (
            "it must not claim a second bot is running; nothing is running\n"
            + stderr)
        # And an inspector must say "I do not know", never "it is free".
        assert peek(data).state == UNDETERMINED
    finally:
        os.chmod(path, 0o600)


def test_a_lock_that_could_not_be_evaluated_was_reported_as_lost(tmp_path):
    """The typed error, at the boundary, in this process."""
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"{}")
    os.chmod(path, 0o000)
    try:
        with pytest.raises(LockUnavailable) as caught:
            InstanceLock(data).acquire()
        assert caught.value.cause.errno == 13
        assert not isinstance(caught.value, AlreadyRunning)
    finally:
        os.chmod(path, 0o600)


# -------------------------------------------------------- flock, not lockf/PID
def test_a_status_read_released_the_running_bots_lock(tmp_path, running, mine):
    """The reason it is ``flock`` and not ``fcntl.lockf``, tested where it bites.

    POSIX record locks are owned by the *process*, and closing **any**
    descriptor for the file releases every lock that process holds on it. The
    bot and its dashboard are one process (``--serve``), so a status panel that
    opens the lockfile to show who holds it would silently unlock the running
    bot, and the next start would be admitted alongside it.

    The earlier version of this test put the reader in a *second* process, where
    ``flock`` and ``lockf`` behave identically -- so it passed against ``lockf``
    and pinned nothing. The reader here is the holder's own process, which is
    the scenario that distinguishes them.
    """
    data = tmp_path / "book"
    lock = mine(data)

    for _ in range(5):
        # Exactly what a status command does: open the file, read it, close it.
        fd = os.open(lock.path, os.O_RDONLY)
        try:
            os.read(fd, 4096)
        finally:
            os.close(fd)
        # And the module's own inspector, which must be safe for the same reason.
        assert peek(data).state == HELD

    intruder = running(data)
    assert intruder.readline() == f"LOST {LOSER_EXIT_CODE}", (
        "a read inside the holder's own process dropped the kernel lock, so a "
        "second bot was admitted onto a live data directory")


def test_an_inspector_needed_write_access_to_the_lockfile(tmp_path, running):
    """``peek`` opens read-only, and that has to keep working.

    An exclusive POSIX record lock requires a writable descriptor --
    ``lockf(fd, LOCK_EX)`` on ``O_RDONLY`` is ``EBADF``, measured on darwin
    (errno 9). ``flock`` has no such requirement. A status panel must not need
    write access to the directory it is reporting on, so the read-only open is
    load-bearing rather than tidiness, and this pins it: swapping the primitive
    turns a ``HELD`` into an ``UNDETERMINED``.
    """
    data = tmp_path / "book"
    holder = running(data)
    line = holder.readline()
    assert line.startswith("HELD ")

    seen = peek(data)
    assert seen.state == HELD, seen
    assert seen.holder is not None and seen.holder.pid == int(line.split()[1])
    assert "pid" in seen.describe()


def test_reading_the_lockfile_dropped_the_holders_lock(tmp_path, running):
    """The cross-process half of the same rule.

    Weaker than the in-process test above -- both primitives survive this one --
    but it is the shape an out-of-process dashboard or an operator's ``cat``
    actually takes, so it is kept.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")

    for _ in range(5):
        lock_path_for(data).read_bytes()
        assert peek(data).state == HELD, "peeking must not release someone's lock"

    second = running(data)
    assert second.readline() == f"LOST {LOSER_EXIT_CODE}"


def test_the_lockfile_was_unlinked_on_release(tmp_path, running):
    """Deleting it on the way out is a race that admits two winners.

    B holds the lock on inode 1. A releases and unlinks the path. C creates a
    fresh file at the same path -- inode 2 -- locks it uncontended, and now two
    bots are trading. The file is cheap; the race is not. It is never removed.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")
    inode_before = lock_path_for(data).stat().st_ino
    first.release()
    assert first.readline() == "RELEASED"
    first.wait()

    assert lock_path_for(data).exists(), "release must not unlink"
    assert lock_path_for(data).stat().st_ino == inode_before


def test_the_same_directory_reached_by_another_path_was_treated_as_another_bot(
        tmp_path, running):
    """Identity is the inode, not the string.

    ``~/.trading-bot`` and ``/Users/x/.trading-bot`` are the same directory, and
    a symlinked deploy path is the same directory again. A lock keyed on the
    text of ``TBOT_DATA_DIR`` would let both through.
    """
    real = tmp_path / "book"
    real.mkdir()
    link = tmp_path / "current"
    link.symlink_to(real, target_is_directory=True)

    first = running(real)
    assert first.readline().startswith("HELD ")
    second = running(link)
    assert second.readline() == f"LOST {LOSER_EXIT_CODE}"


def test_a_tilde_in_the_data_dir_guarded_a_directory_the_app_never_wrote_to(
        tmp_path, monkeypatch):
    """The lock has to name the directory the app actually uses.

    ``config.py`` expands ``~`` only in its own default; a ``TBOT_DATA_DIR``
    supplied by an operator or by a launchd plist is passed to ``os.path.join``
    verbatim, so ``TBOT_DATA_DIR='~/book'`` has the bot writing a literal
    ``./~/book/tbot.sqlite3`` under the working directory. This module used to
    call ``expanduser``, so it guarded ``$HOME/book`` instead: a lock on a
    directory nobody was using, plus a phantom ``~``-named directory in $HOME.
    """
    from tbot.config import load_config

    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("TBOT_DATA_DIR", "~/book")
    data_dir = load_config()["data_dir"]

    app_writes_to = Path(os.path.join(data_dir, "tbot.sqlite3")).resolve().parent
    assert lock_path_for(data_dir).parent == app_writes_to, (
        "the lock guards a different directory than the app writes to")
    assert not (Path.home() / "book").exists(), (
        "and it must not have conjured one in $HOME on the way past")


# ------------------------------------------------------------- in-process edges
def test_one_process_took_the_same_lock_twice_and_believed_it(tmp_path, mine):
    """A second acquire inside one process is the same defect, not a no-op."""
    data = tmp_path / "book"
    mine(data)
    with pytest.raises(AlreadyRunning) as caught:
        InstanceLock(data).acquire()
    assert caught.value.holder.pid == os.getpid()


def test_a_clobbered_lockfile_made_the_bot_forget_its_own_identity(
        tmp_path, mine):
    """When we hold the lock we *know* who holds it. Disk is not consulted.

    The lockfile is diagnostic, rewritten in place, and writable by anything
    with access to the directory; a half-written or clobbered record is an
    expected state, not an exotic one. If the process that holds the lock
    identifies the holder by reading that file back, a clobber makes the bot
    unable to name itself -- ``describe()`` says "an unidentified process" about
    the very process asking. The in-process registry remembers the pid it
    acquired with, so a clobber costs nothing.

    Removing that registry passes every other test in this file: with ``flock``,
    a second acquire in the same process contends correctly and reads the pid
    back off an *intact* file. It is the clobbered file that separates them.
    """
    data = tmp_path / "book"
    lock = mine(data)
    lock.path.write_bytes(b"{ not json, someone else got here")

    with pytest.raises(AlreadyRunning) as caught:
        InstanceLock(data).acquire()
    assert caught.value.holder.pid == os.getpid(), (
        "the holder identified itself from a clobbered file instead of from "
        "what it knows")

    seen = peek(data)
    assert seen.state == HELD
    assert seen.holder is not None and seen.holder.pid == os.getpid()


def test_releasing_twice_raised(tmp_path):
    """Shutdown paths overlap; releasing an already-released lock is not news."""
    lock = InstanceLock(tmp_path / "book").acquire()
    lock.release()
    lock.release()
    assert not lock.held


def test_a_release_after_a_clobber_lost_the_acquisition_time(tmp_path):
    """``released_at`` alone cannot tell a deploy from a crash.

    The release record carries the acquisition timestamps through, so the file
    says both when this run started and when it ended. It used to re-read them
    off disk immediately before rewriting, so a clobbered file lost them and the
    directory could no longer say how long the run had been up.
    """
    data = tmp_path / "book"
    lock = InstanceLock(data).acquire()
    acquired = json.loads(lock.path.read_text())["acquired_at"]
    lock.path.write_bytes(b"garbage")
    lock.release()

    record = json.loads(lock.path.read_text())
    assert record["acquired_at"] == acquired
    assert record["released_at"] is not None
    assert record["pid"] == os.getpid()


def test_the_context_manager_released_on_an_exception(tmp_path):
    data = tmp_path / "book"
    with pytest.raises(RuntimeError):  # noqa: SIM117 - the nesting is the test
        with InstanceLock(data):
            raise RuntimeError("the cycle raised on the way up")
    with InstanceLock(data):
        pass


# ------------------------------------------------------------ unknown is not 0
@pytest.mark.parametrize("record, why", [
    (b'{"pid": 0}', "zero is not a pid, it is the absence of one"),
    (b'{"pid": -1}', "negative is a process *group* in kill(2), never an owner"),
    (b'{"pid": "17"}', "a string that looks like a number is still not one"),
    (b'{"pid": true}', "bools are ints in Python, and True would print as pid 1"),
    (b'{"pid": 12.0}', "a float is not a pid"),
    (b'{"pid": null}', "explicitly absent"),
    (b'{}', "the field is missing"),
    (b'{ not json at all', "caught mid-rewrite, or clobbered"),
    (b'[1, 2, 3]', "valid JSON, wrong shape"),
])
def test_an_unreadable_lockfile_reported_a_holder_of_pid_zero(record, why):
    """Unknown is not zero.

    The record is written by truncating and rewriting, so a reader can catch it
    mid-write and get half a document -- and a lockfile can be clobbered by
    anything with write access. Absent identification is ``None`` and says so in
    words, never a plausible-looking pid.

    This used to feed only ``b"{ not json at all"``, which fails ``json.loads``
    and returns the dataclass *default* of ``None`` without ever reaching the
    ``pid <= 0`` guard -- so the case in the test's own name was the one case it
    did not cover, and replacing that guard's ``None`` with ``0`` passed.
    """
    holder = Holder.from_bytes(record)
    assert holder.pid is None, why
    assert "unidentified" in holder.describe()
    assert "pid 0" not in holder.describe()


# --------------------------------------------------------------- the inspector
def test_a_dashboard_peek_created_the_data_directory_it_was_inspecting(tmp_path):
    """The dashboard is read-only, and that has to include the lock panel.

    ``lock_path_for`` used to ``mkdir(parents=True)`` and ``peek`` used to open
    ``O_CREAT``, so inspecting a path that did not exist reported "nobody holds
    it" *and left the directory and an empty lockfile behind*. Pointed at a
    misspelled ``TBOT_DATA_DIR``, a status panel would quietly create it.
    """
    absent = tmp_path / "no-such-deploy" / "nested"
    seen = peek(absent)
    assert seen.state == FREE
    assert not absent.exists(), "an inspector created the thing it inspected"
    assert not (tmp_path / "no-such-deploy").exists()
    assert list(tmp_path.iterdir()) == []


def test_an_unreadable_lockfile_was_reported_as_free(tmp_path):
    """"I could not find out" and "nobody is running" are different answers.

    ``peek`` used to swallow every ``OSError`` and return ``None``, which is
    also what it returns when the directory is genuinely idle. An unreadable
    lockfile therefore reported *safe to start* -- the optimistic reading of
    absent data, on the one question where being wrong starts a second bot.
    """
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"{}")
    os.chmod(path, 0o000)
    try:
        seen = peek(data)
        assert seen.state == UNDETERMINED
        assert seen.state != FREE
        assert "EACCES" in (seen.reason or ""), seen.reason
        assert "could not be determined" in seen.describe()
    finally:
        os.chmod(path, 0o600)


def test_peek_reported_a_holder_for_a_directory_nobody_holds(tmp_path):
    data = tmp_path / "book"
    data.mkdir()
    (data / LOCK_FILENAME).write_bytes(b'{"pid": 999999, "host": "ghost"}')
    seen = peek(data)
    assert seen.state == FREE, (
        "an abandoned record still names a pid; only the flock is authoritative")
    assert seen.holder is None


# ------------------------------------------------------------------ file modes
def test_the_lockfile_was_world_readable(tmp_path, mine):
    """It records the command line, which on this project can carry secrets.

    ``ops/service.py`` already writes the launchd plist at 0600 for the same
    reason, and ``config_table.NEVER_SHARED`` states the rule.
    """
    lock = mine(tmp_path / "book")
    assert lock.path.stat().st_mode & 0o077 == 0


def test_a_pre_existing_lockfile_kept_its_world_readable_mode(tmp_path, mine):
    """``os.open``'s mode applies only when the file is *created*.

    A lockfile left at 0644 by an earlier build, an operator's ``touch``, or a
    restored backup keeps that mode for the rest of its life, and the next
    acquire writes the command line into it. The test above cannot see this:
    with a normal umask a freshly created file is 0600 anyway, so it passed with
    the ``fchmod`` deleted. This one starts from a file that already exists.
    """
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"left over from a previous install\n")
    os.chmod(path, 0o644)
    assert path.stat().st_mode & 0o077 != 0, "the file starts out readable"

    lock = mine(data)
    assert lock.path.stat().st_mode & 0o077 == 0, (
        "an existing lockfile kept its old mode and then had argv written to it")
    assert json.loads(path.read_text())["argv"], (
        "and once it is tight, the command line is recorded again")


def test_a_lockfile_that_could_not_be_tightened_still_recorded_the_command_line(
        tmp_path, monkeypatch, mine):
    """A mode bit must not be why the bot does not start -- or why a key leaks.

    If ``fchmod`` fails (a file owned by another user on a directory this one
    can write), refusing to start would make an ownership accident an outage.
    Writing the command line into a group-readable file would put whatever is on
    the command line where other accounts can read it. So it starts, holds the
    lock, and omits the argv -- and says so in the log.
    """
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"")
    os.chmod(path, 0o644)

    real_fchmod = os.fchmod
    monkeypatch.setattr(os, "fchmod", lambda *a, **k: (_ for _ in ()).throw(
        PermissionError(1, "Operation not permitted")))
    lock = mine(data)
    monkeypatch.setattr(os, "fchmod", real_fchmod)

    assert lock.held, "an unfixable mode bit must not stop the bot"
    record = json.loads(path.read_text())
    assert record["argv"] is None, "argv must not be written where others read"
    assert record["pid"] == os.getpid(), "but the holder is still named"


# ---------------------------------------------------------------- the waiting
def test_a_loser_that_could_wait_for_a_handoff_gave_up_instantly(
        tmp_path, running):
    """The bounded wait, for the restart race rather than for a double start.

    launchd can start the replacement while the old process is still unwinding
    ``app.close()``. The window is not milliseconds -- that call flushes sqlite,
    parquet and every HTTP client -- and losing a restart to it is a permanent
    outage, because launchd never retries an exit of zero.
    """
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")

    second = running(data, wait_s=10.0)
    time.sleep(0.5)
    assert second.proc.poll() is None, "it should still be waiting"

    first.release()
    assert second.readline().startswith("HELD "), "it must take over on handoff"


def test_a_waiting_loser_waited_forever(tmp_path, running):
    """The wait is bounded. An unbounded one is a hang with no operator signal."""
    data = tmp_path / "book"
    first = running(data)
    assert first.readline().startswith("HELD ")

    started = time.monotonic()
    second = running(data, wait_s=1.0)
    assert second.readline() == f"LOST {LOSER_EXIT_CODE}"
    assert second.wait() == LOSER_EXIT_CODE
    assert time.monotonic() - started < SPAWN_TIMEOUT_S


# ------------------------------------------------------------------- the clock
def test_the_holder_record_carried_a_naive_timestamp(tmp_path, mine):
    """Every timestamp is timezone-aware. A naive one is an error, not UTC."""
    lock = mine(tmp_path / "book")
    record = json.loads(lock.path.read_text())
    acquired = dt.datetime.fromisoformat(record["acquired_at"])
    assert acquired.tzinfo is not None
    # And the market's own clock, because that is the one an operator reading a
    # lockfile at 21:40 needs in order to name the session.
    eastern = dt.datetime.fromisoformat(record["acquired_at_et"])
    assert eastern.tzinfo is not None
    assert eastern.utcoffset() in (dt.timedelta(hours=-5), dt.timedelta(hours=-4))


# --------------------------------------------------------------- and it is wired
def _resilience(data_dir) -> dict:
    """`/api/resilience` against a dashboard configured for this directory."""
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    state = DashboardState(config={"data_dir": str(data_dir)})
    return TestClient(create_app(state)).get("/api/resilience").json()


def test_the_dashboard_could_not_say_which_process_owned_the_data_directory(
        tmp_path, running):
    """A component built, tested and never called is not a feature.

    ``peek`` had no caller. This is the caller: the resilience panel names the
    process that owns the data directory, which is the one place a second bot
    would be visible before the account is.
    """
    data = tmp_path / "book"
    holder = running(data)
    line = holder.readline()
    assert line.startswith("HELD ")

    owner = _resilience(data)["data_dir_owner"]
    assert owner["state"] == HELD
    assert owner["pid"] == int(line.split()[1])
    assert owner["since"] is not None, "and when it took it, on the market clock"


def test_the_read_only_dashboard_created_the_directory_it_was_reporting_on(
        tmp_path):
    """Rule 7: the dashboard is read-only, and a panel is not an exception.

    Pointed at a data directory that does not exist -- a misspelled
    ``TBOT_DATA_DIR``, a deploy that has not booted yet -- the panel reports on
    it. It does not bring it into being.
    """
    absent = tmp_path / "never-booted"
    owner = _resilience(absent)["data_dir_owner"]
    assert owner["state"] == FREE
    assert not absent.exists()
    assert list(tmp_path.iterdir()) == []


def test_the_panel_reported_an_unreadable_lockfile_as_nobody_running(tmp_path):
    """Stale or unknown state must be visibly so, never rendered as an all-clear."""
    data = tmp_path / "book"
    data.mkdir()
    path = data / LOCK_FILENAME
    path.write_bytes(b"{}")
    os.chmod(path, 0o000)
    try:
        owner = _resilience(data)["data_dir_owner"]
        assert owner["state"] == UNDETERMINED
        assert owner["state"] != FREE
        assert "EACCES" in owner["detail"], owner["detail"]
    finally:
        os.chmod(path, 0o600)


def test_an_unconfigured_dashboard_inspected_the_operators_real_data_directory(
        tmp_path):
    """No data directory configured is not a licence to guess the default.

    Falling back to ``DEFAULTS["data_dir"]`` would have every test-constructed
    dashboard reaching into the live ``~/.trading-bot``.
    """
    from fastapi.testclient import TestClient

    from tbot.web.api import DashboardState, create_app

    body = TestClient(create_app(DashboardState())).get("/api/resilience").json()
    assert body["data_dir_owner"]["state"] == UNDETERMINED
    assert "no data directory" in body["data_dir_owner"]["detail"]


def test_the_owner_reached_the_api_and_stopped_there(tmp_path):
    """An API field no page reads is the same defect one step further along."""
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" /
            "static" / "index.html").read_text()
    assert "data_dir_owner" in page, "the panel never asks for it"
    assert "function owner(" in page, "and it is never rendered"
    # Three states drawn three ways. "could not find out" must not look like
    # "nobody is running", and neither must look like "a bot owns this".
    assert 'o.state==="held"' in page and 'o.state==="free"' in page
    assert "unowned" in page and "unknown" in page


def test_main_never_acquired_the_lock_so_two_bots_could_trade_one_account(
        monkeypatch):
    """696 lines, 36 tests, and no caller.

    `acquire_for_process` spells out the exact call `main` should make and
    nothing made it. Proved on the live system on 2026-09-14, while the launchd
    job traded with ``dry_run`` false: ``~/.trading-bot/tbot.lock`` did not
    exist, and ``/api/resilience`` reported the directory as *"free -- no
    process holds this data directory"*. The one panel built to answer "is a
    second bot about to start" was asserting nobody was running, with zero
    preconditions, while a live-armed bot traded that directory.

    Two processes share one ledger, both call ``rebuild_portfolio``, both
    ``reconcile()`` against the venue, and both ``submit()``. The maps that
    refuse a duplicate -- ``_by_key`` and ``_unsettled`` -- are per-process
    memory, so neither can see the other's working orders.

    This drives ``main`` in-process, so ``acquire_for_process``'s
    ``_restartable_by_launchd`` reads *this pytest process's* real ancestry.
    On a machine running several other full suites in parallel tonight that is
    not stable: a pytest process can itself be orphaned and reparented to pid
    1 when whatever invoked it exits first (proved by forking a grandchild
    whose immediate parent exits -- its ``getppid()`` reads 1 within a
    second), which would make this call look like the launchd service losing
    to a hand-run bot and exit ``LOCK_UNAVAILABLE_EXIT_CODE`` instead of
    ``LOSER_EXIT_CODE`` -- exactly the flip measured under the full-suite run
    (survivor: test-integrity#8 round 2). The property this test is pinning is
    "a second hand-run start loses", so the ancestry is pinned to an
    operator's shell rather than left to the machine's mood, the same way
    ``test_instance_lock_exit_status.py`` pins it.

    Round 2's own independent verifier found this test decorative against its
    own named defect (`docs/audit/fix-DEF-3-round2-required.md`): disabling
    the ``acquire_for_process`` call in ``main`` entirely (``if trading_path
    and False:``) still returned 0, because ``LOSER_EXIT_CODE == 0`` and a
    normal successful ``--once`` run *also* returns 0 -- ``assert code ==
    LOSER_EXIT_CODE`` cannot tell "correctly refused" from "the lock call
    never happened and the cycle ran to completion" apart. Proving that took
    159s per run, because with the lock skipped ``main`` fell through to a
    real ``build()`` and a real ``app.run_once()`` against live network
    sources.

    So this now asserts on the things that actually differ between those two
    outcomes, not on the exit code alone: `acquire_for_process` must actually
    have been called (a spy that delegates to the real function -- the lock
    logic itself stays real, so the ancestry-hazard mutant above still fails
    this the same way), it must have reported no lock, the first holder's own
    on-disk record must be untouched, and -- the one that would have caught
    2026-09-14 directly -- no cycle may have run: `build()`, which opens the
    ledger and replays the book, must never be reached. `build` is replaced
    with a spy that returns a stub `Application` rather than the real one, so
    a mutant that skips the lock is caught by the assertion in well under a
    second instead of discovered 159s later against real sources.
    """
    import tempfile
    from unittest.mock import MagicMock

    import tbot.app as app_module
    from tbot.app import main

    monkeypatch.setattr(os, "getppid", lambda: 4242)
    monkeypatch.setenv("XPC_SERVICE_NAME",
                       "application.com.microsoft.VSCode.194027794.194027803")
    data_dir = tempfile.mkdtemp()
    monkeypatch.setenv("TBOT_DATA_DIR", data_dir)

    first = InstanceLock(data_dir)
    assert first.acquire(wait_s=0.0) is not None
    try:
        record_path = lock_path_for(data_dir)
        record_before = record_path.read_bytes()

        # A spy, not a replacement: the lock decision itself must stay real,
        # or this test would no longer be exercising `InstanceLock` at all
        # and the ancestry-hazard mutant it is pinned against (docstring
        # above) would have nothing left to flip.
        real_acquire_for_process = acquire_for_process
        acquire_calls: list = []

        def spy_acquire_for_process(*args, **kwargs):
            outcome = real_acquire_for_process(*args, **kwargs)
            acquire_calls.append(outcome)
            return outcome

        monkeypatch.setattr(app_module, "acquire_for_process",
                            spy_acquire_for_process)

        # `build` opens the ledger and replays the book -- the one thing a
        # second, unlocked process must never do. Stubbed so a mutant that
        # reaches it is caught by the call-count assertion below instead of
        # by actually running a ~159s cycle against live sources.
        stub_app = MagicMock(name="stub_application")
        build_spy = MagicMock(name="build", return_value=stub_app)
        monkeypatch.setattr(app_module, "build", build_spy)

        # A second bot on the same directory, through the real entry point.
        # wait_s is 0.0 on the one-shot path, so this returns rather than
        # blocking for the launchd window.
        code = main(["--once"])

        assert code == LOSER_EXIT_CODE, (
            "a second process was allowed to start on a data directory another "
            "bot already holds")

        # The exit code alone is not enough -- LOSER_EXIT_CODE is 0, and so
        # is a normal successful --once run's exit code. Assert on what
        # actually differs.
        assert len(acquire_calls) == 1, (
            "main() must call acquire_for_process exactly once on the "
            "trading path; zero calls means the lock check was skipped "
            f"entirely and 0 was returned by coincidence: {acquire_calls!r}")
        assert acquire_calls[0].lock is None, (
            "the second process was handed a lock on a directory the first "
            "process already holds")

        # No cycle ran: the second process never opened the ledger.
        assert build_spy.call_count == 0, (
            "build() ran even though the lock was refused -- a second "
            "process replayed the book and could have traded on it")
        stub_app.run_once.assert_not_called()

        # And the first holder's own record is exactly as it left it.
        assert record_path.read_bytes() == record_before, (
            "the refused second process modified the first holder's lock "
            "record")
    finally:
        first.release()


def test_the_reporting_paths_can_still_look_at_a_running_bot():
    """`--status` and `--lab` must not be refused while the service runs.

    The lock exists to stop a second *trader*, not to stop the operator
    looking. Refusing these would take away the only way to inspect a live bot,
    which is a worse failure than the one being guarded -- so they are
    deliberately outside it, and this pins that choice so a later tidy-up
    cannot quietly fold them in.
    """
    import tempfile

    from tbot.app import main

    data_dir = tempfile.mkdtemp()
    os.environ["TBOT_DATA_DIR"] = data_dir
    held = InstanceLock(data_dir)
    assert held.acquire(wait_s=0.0) is not None
    try:
        assert main(["--status"]) == 0
    finally:
        held.release()
