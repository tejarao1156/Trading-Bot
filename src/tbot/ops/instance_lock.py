"""One bot per data directory.

Until this module there was no single-instance guard anywhere in the
repository, and three independent paths lead to a second process on the same
``~/.trading-bot``:

* launchd's ``KeepAlive`` (``ops/service.py``) restarts the job on any non-zero
  exit, and does not consult a bot the operator started by hand;
* the operator's own shell -- ``tbot --once`` against the live service's data
  directory is one command and no warning;
* a restart that overlaps its predecessor's shutdown.

Two bots sharing a directory both rebuild the portfolio from the same fills,
both append new ones, both reconcile with the venue and both send orders.
Nothing raises. Each one looks healthy to itself and to its own dashboard, and
the account is the only place the truth shows up.

**Scoped to the data directory, never to the host.** The lock is a file inside
the directory being protected, so its identity is that directory's identity.
This is not incidental: the blue-green deploy boots a second process
deliberately, on its own ``TBOT_DATA_DIR`` and its own port, to prove the new
build comes up before the old one is stopped -- and a live blue-green boot on
the spare port is what surfaced the defect that cost 26 consecutive cycles
(``web/api.py``, ``intraday``). A host-wide lock -- a fixed path under /tmp, an
abstract socket, a PID file beside the code -- would have banned the safe
deploy in the name of preventing the unsafe double start.

**``fcntl.flock``, not a PID file, and not ``fcntl.lockf``.**

A PID file's existence is the lock, so it outlives its owner. ``kill -9`` runs
no handler, no ``finally`` and no ``atexit``; a power cut runs less. The file
stays, saying "taken", and the restart that is supposed to recover the outage
is refused by the corpse of the process it replaces. Reading the pid back and
asking whether it is alive does not repair this: pids are reused, so a live
answer can be about an unrelated process, and the check is a race in both
directions. ``flock`` has no staleness to detect. The kernel holds it, and
drops it when the last descriptor for that open file description closes --
which process death does, however violent.

``fcntl.lockf`` (POSIX record locks, ``F_SETLK``) is the wrong one of the two,
in two separate ways, and both are pinned by test rather than argued:

* Its locks belong to the *process*, and closing *any* descriptor for that file
  releases them all. A dashboard panel or a status command inside the bot's own
  process that opens the lockfile to see who holds it silently unlocks the
  running bot. Measured here, in one process:
  ``flock`` survives an unrelated open-and-close; ``lockf`` is dropped by it.
  ``test_a_status_read_released_the_running_bots_lock``.
* An exclusive record lock requires a descriptor open for writing --
  ``lockf(fd, LOCK_EX)`` on an ``O_RDONLY`` descriptor is ``EBADF`` (measured
  on darwin, errno 9). ``peek`` deliberately opens read-only, because an
  inspector must not need write access to the thing it inspects.

*Stated limitation, not an assumption.* ``flock`` is trustworthy on a local
filesystem. Over NFS, macOS has historically made it local-only and Linux
emulates it with POSIX locks; neither is a guarantee this module can make. The
data directory is local disk by design -- "Local disk is the primary store,
Postgres is a mirror" -- and that is the configuration this is verified for. A
data directory on a network mount is not covered, and nothing here pretends
otherwise.

**Three outcomes, three exit codes, and they are not the same failure.**

Verified against ``man launchd.plist`` on this machine, ``SuccessfulExit``: "If
true, the job will be restarted as long as the program exits and with an exit
status of zero. If false, the job will be restarted in the inverse condition."
``ops/service.py`` renders ``SuccessfulExit`` false with a 30-second
``ThrottleInterval``, so **non-zero means retry every 30 seconds** and zero
means stop for good. Those are the only two levers, and which one is right
depends entirely on whether a bot is running:

* *Another bot holds the directory* -- ``LOSER_EXIT_CODE``, zero. A bot **is**
  running; the desired end state holds and this process is redundant. Retrying
  every thirty seconds would spam the log with the one message it is trying to
  be seen in, forever, while nothing is wrong.

  **Except when the loser is the launchd service itself.** One label runs one
  process, so whatever beat the service is *not* the job launchd keeps alive:
  it is an operator's ``tbot --once`` or hand-run ``--serve``, and it will end.
  An exit of zero there stopped the service for good, and the moment the
  hand-run bot finished nothing was trading, with a success status on the way
  out (``test_the_service_lost_to_a_hand_run_bot_exited_zero_and_launchd_
  never_restarted_it``). So that one loser exits
  ``LOCK_UNAVAILABLE_EXIT_CODE`` and launchd's throttle brings it back when the
  holder lets go. The decision is made from what this process knows about
  *itself* -- its parent and launchd's ``XPC_SERVICE_NAME`` -- never from the
  holder's record, which anything with write access can clobber.
* *The lock could not be evaluated at all* -- ``LOCK_UNAVAILABLE_EXIT_CODE``,
  75 (``EX_TEMPFAIL``, "temporary failure, the user is invited to retry"). A
  lockfile left root-owned by a ``sudo tbot``, a read-only mount, a full disk
  -- including a full disk that only bites on the holder record, after the
  ``flock`` was already taken. Here **no bot is running**, and exiting zero
  would stop the job for the rest of the session with nothing trading and a
  success status on the way out --
  "a clean exit is a failure". A throttled retry is visible in the log and
  heals the instant an operator fixes the mode bit, so this one is non-zero.
* *The lock was taken* -- the caller carries on and releases on the way out.

The in-process ``Supervisor`` has the opposite polarity, restarting on a clean
*return* of the loop callable, and it is deliberately not involved: the lock is
taken in ``main`` before the supervisor exists, and a process that does not get
the lock returns from ``main`` without ever building one.

**Waiting is bounded, and only where launchd can restart us.** A restart that
overlaps its predecessor's shutdown is a real and ordinary event -- the
predecessor holds the lock through the whole of ``app.close()``, which flushes
sqlite, parquet and HTTP clients -- and a successor that refuses to wait for it
exits zero, which launchd never retries. That is a silent permanent outage,
mid-session, reported as success. So the looping paths wait ``LOCK_WAIT_S``.
``--once`` typed by an operator does not: a genuine double start should end at
once and loudly rather than sit there for half a minute looking alive.

This module imports nothing from ``tbot``. It runs before the configuration is
read and before logging is configured, and a lock that could not be taken
because pandas failed to import would be the guard causing the outage.
"""

from __future__ import annotations

import datetime as dt
import errno
import json
import logging
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass, replace
from pathlib import Path
from types import TracebackType
from zoneinfo import ZoneInfo

try:                                      # pragma: no cover - POSIX only
    import fcntl
except ImportError:                       # pragma: no cover
    fcntl = None                          # type: ignore[assignment]

log = logging.getLogger(__name__)

__all__ = [
    "FREE",
    "HELD",
    "LOCK_FILENAME",
    "LOCK_UNAVAILABLE_EXIT_CODE",
    "LOCK_WAIT_S",
    "LOSER_EXIT_CODE",
    "SERVICE_LABEL",
    "UNDETERMINED",
    "AlreadyRunning",
    "Holder",
    "InstanceLock",
    "LockOutcome",
    "LockUnavailable",
    "LockUnsupported",
    "Peek",
    "acquire_for_process",
    "lock_path_for",
    "peek",
]

LOCK_FILENAME = "tbot.lock"
"""Inside the data directory, because the directory is what is being protected."""

LOSER_EXIT_CODE = 0
"""Zero: another bot is running, so the job's purpose is already served."""

LOCK_UNAVAILABLE_EXIT_CODE = 75
"""``EX_TEMPFAIL``. No bot is running and a human has to fix something; a
throttled retry is visible and self-healing, an exit of zero is a silent stop."""

LOCK_WAIT_S = 30.0
"""How long a launchd-restartable path waits for its predecessor to let go.

Matched to ``ops/service.py``'s ``ThrottleInterval``, and pinned to it by
``test_a_restart_that_overlapped_its_predecessors_shutdown_never_came_back``:
launchd will not offer another attempt sooner than that, and it will not offer
one at all after an exit of zero, so this wait is the only recovery there is
for a shutdown that overlaps its own replacement."""

FILE_MODE = 0o600
"""The record carries the command line. ``ops/service.py`` writes its plist at
0600 for the same reason, and ``config_table.NEVER_SHARED`` states the rule."""

SERVICE_LABEL = "ai.wybe.tbot"
"""The launchd job's label, duplicated from ``ops/service.py`` because this
module imports nothing from ``tbot``; pinned equal to it by
``test_the_service_label_the_lock_recognises_drifted_from_the_installer``.
launchd puts it in the job's environment as ``XPC_SERVICE_NAME`` (measured on
the live service, pid 12250, 2026-09-23). A hand-run process inherits its
terminal application's name there instead, never this one."""

POLL_S = 0.05
"""How often a waiting process re-tries. Only reached when ``wait_s`` is given."""

ET = ZoneInfo("America/New_York")
"""Duplicated from ``market_calendar`` on purpose: importing that pulls in
pandas and pandas_market_calendars, and this module runs first and must not be
able to fail for a reason that has nothing to do with locking. It is a
timezone, not a calendar; no session or holiday question is answered here."""

FREE = "free"
HELD = "held"
UNDETERMINED = "undetermined"
"""Three answers, because "nobody holds it" and "I could not find out" are
different facts and only one of them means it is safe to start. Collapsing the
second into the first is the optimistic reading of absent data."""

_BUSY = frozenset({errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK})

_STORAGE = frozenset({errno.ENOSPC, errno.EDQUOT, errno.EIO, errno.EROFS})
"""Errors about the disk rather than about who owns the file, so the operator
message must not send anyone to ``chown``."""

_held: dict[Path, _Mine] = {}
"""Resolved lock paths this process holds. See ``_Mine``."""
_held_lock = threading.Lock()


class LockUnsupported(RuntimeError):
    """No ``fcntl`` on this interpreter, so no lock can be taken.

    Raised rather than shrugged. Running unlocked because the guard is
    unavailable is the optimistic reading of missing information that this
    project spends its rules forbidding.
    """


class LockUnavailable(RuntimeError):
    """The lock could not be evaluated -- not lost, *unknown*.

    A root-owned lockfile from a ``sudo tbot``, a read-only mount, a full disk.
    Distinct from ``AlreadyRunning`` because the operator response and the exit
    code are both different: nothing is running, so the process must not exit
    zero and let launchd close the job for the day.
    """

    def __init__(self, path: Path, cause: OSError):
        self.path = path
        self.data_dir = path.parent
        self.cause = cause
        super().__init__(self.operator_message())

    def operator_message(self) -> str:
        if self.cause.errno in _STORAGE:
            cause, fix = (
                "the disk holding the data directory is full, over quota, "
                "read-only or failing.",
                "free space (or fix the mount); the service retries on its "
                "own.")
        else:
            cause, fix = (
                "it was created by a different user (a `sudo tbot`, or a "
                "restored backup).",
                "chown it to the account that runs the bot, or delete it "
                "while no bot is running.")
        return (
            f"the single-instance lock could not be taken *or ruled out*, so "
            f"this bot is not starting.\n"
            f"    data directory: {self.data_dir}\n"
            f"    lock:           {self.path}\n"
            f"    the OS said:    [{errno.errorcode.get(self.cause.errno, '?')}] "
            f"{self.cause.strerror}\n"
            f"    This is not a second bot -- it is a lockfile this process "
            f"cannot open or write.\n"
            f"    Usual cause: {cause}\n"
            f"    Usual fix:   {fix}\n"
            f"    Exiting {LOCK_UNAVAILABLE_EXIT_CODE} so the service retries "
            f"rather than stopping for the day."
        )


@dataclass(frozen=True, slots=True)
class Holder:
    """Whoever holds the lock, as far as it can be established.

    Diagnostic only. The lock is the ``flock``; this is what gets printed so an
    operator knows which process to look at. Every field is optional and
    ``None`` means unknown -- the record is written by truncate-then-write, so a
    reader can catch it mid-write, and any process with write access can
    clobber it. An unreadable record must never produce a plausible-looking pid.
    """

    pid: int | None = None
    host: str | None = None
    argv: str | None = None
    acquired_at: str | None = None
    acquired_at_et: str | None = None
    released_at: str | None = None
    raw: str = ""

    @classmethod
    def from_bytes(cls, blob: bytes) -> Holder:
        raw = blob.decode("utf-8", "replace")
        try:
            record = json.loads(raw)
            if not isinstance(record, dict):
                raise ValueError("not an object")
        except Exception:
            return cls(raw=raw)

        pid = record.get("pid")
        # `isinstance(True, int)` is True, and a bool is not a pid.
        if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
            pid = None                    # unknown is not zero
        return cls(
            pid=pid,
            host=_text(record.get("host")),
            argv=_text(record.get("argv")),
            acquired_at=_text(record.get("acquired_at")),
            acquired_at_et=_text(record.get("acquired_at_et")),
            released_at=_text(record.get("released_at")),
            raw=raw,
        )

    def to_json(self, *, data_dir: str) -> bytes:
        return json.dumps({
            "pid": self.pid,
            "host": self.host,
            "argv": self.argv,
            "data_dir": data_dir,
            "acquired_at": self.acquired_at,
            "acquired_at_et": self.acquired_at_et,
            "released_at": self.released_at,
        }, indent=2).encode()

    def describe(self) -> str:
        if self.pid is None:
            return ("an unidentified process (the lockfile records nothing "
                    "readable, so the holder cannot be named)")
        where = f" on {self.host}" if self.host else ""
        since = f", holding since {self.acquired_at_et}" if self.acquired_at_et else ""
        what = f"\n    started as: {self.argv}" if self.argv else ""
        return f"pid {self.pid}{where}{since}{what}"


@dataclass(frozen=True, slots=True)
class _Mine:
    """A lock this process holds, and who this process actually is.

    The pid is remembered here rather than read back out of the lockfile,
    because the lockfile is world-writable-by-anything-with-access and is
    rewritten in place: a clobbered record would make the bot unable to name
    *itself*. When we hold the lock we know the answer for certain, and reading
    a certain fact back off disk to see whether disk agrees is the stale-PID
    -file bug wearing a different hat.
    """

    fd: int
    holder: Holder


@dataclass(frozen=True, slots=True)
class Peek:
    """What an inspector could establish about a data directory.

    ``state`` is ``FREE``, ``HELD`` or ``UNDETERMINED``. The third exists so
    that "I could not open the lockfile" is never reported as "nobody is
    running" -- they lead to opposite decisions.
    """

    state: str
    holder: Holder | None = None
    reason: str | None = None

    def describe(self) -> str:
        if self.state == FREE:
            return "no process holds this data directory"
        if self.state == HELD:
            return f"held by {(self.holder or Holder()).describe()}"
        return f"could not be determined ({self.reason})"


@dataclass(frozen=True, slots=True)
class LockOutcome:
    """The result of trying to take the lock at process start.

    Two fields rather than one, because the caller needs the exit code and
    ``None`` alone cannot carry it: losing to a healthy bot and failing to read
    the lockfile are different events with opposite correct exit statuses, and
    an entry point that returned only ``None`` would have to guess.
    """

    lock: InstanceLock | None
    exit_code: int


def _text(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def _now_utc() -> dt.datetime:
    """Timezone-aware, always. A naive datetime is an error, not a default."""
    return dt.datetime.now(dt.UTC)


class AlreadyRunning(RuntimeError):
    """Another process holds this data directory."""

    def __init__(self, path: Path, holder: Holder | None):
        self.path = path
        self.holder = holder or Holder()
        self.data_dir = path.parent
        super().__init__(self.operator_message())

    def operator_message(self) -> str:
        return (
            f"another bot already owns this data directory, so this one is "
            f"not starting.\n"
            f"    data directory: {self.data_dir}\n"
            f"    lock:           {self.path}\n"
            f"    held by:        {self.holder.describe()}\n"
            f"    Two bots on one directory both replay the ledger, both write "
            f"fills and both trade.\n"
            f"    To run a second bot deliberately -- a blue-green deploy -- "
            f"give it its own TBOT_DATA_DIR, as an environment variable.\n"
            f"    Not in .env: `app.build` calls `load_config` before "
            f"`load_dotenv`, so a data_dir set there is read after it was "
            f"needed and has no effect (measured; .env.example documents it "
            f"anyway)."
        )


def lock_path_for(data_dir: str | os.PathLike[str]) -> Path:
    """The lockfile for a data directory. Pure: it creates nothing.

    Two rules meet here.

    *It must not write.* This is what a read-only inspector calls, and a status
    panel that creates the directory it is reporting on is a writer -- "the
    dashboard is read-only", enforced by test. It used to ``mkdir(parents=
    True)``, so ``peek`` on a path that did not exist returned "nobody holds
    it" **and left behind the directory and an empty lockfile**. ``acquire``
    creates the directory itself, which is the one place creating it is right.

    *It must name the directory the app writes to.* It used to call
    ``expanduser``, which ``config.py`` does not, so ``TBOT_DATA_DIR='~/book'``
    had the app writing a literal ``./~/book/tbot.sqlite3`` while the lock
    guarded ``$HOME/book`` -- a guard on a directory nobody was using.
    Resolution is limited to what the app itself does, plus ``resolve()`` so
    that a symlinked deploy path and its target are one lock. The real identity
    is the inode, which ``flock`` uses whatever string was typed; resolving is
    what makes the printed messages and the in-process registry agree with it.
    """
    return Path(data_dir).resolve() / LOCK_FILENAME


def lock_dir_for(cfg: dict) -> str:
    """The directory whose lock actually guards ``cfg``'s ledger.

    NOT ``cfg["data_dir"]`` alone. ``sqlite_path`` can be set independently
    (``TBOT_SQLITE_PATH``), and ``service.install`` copies every ``TBOT_*``
    into the launchd job it writes -- so a deliberate blue-green deploy that
    gives each instance its own ``TBOT_DATA_DIR`` but has inherited one
    explicit ``TBOT_SQLITE_PATH`` from the environment it was installed from
    ends up with two data directories, two UNCONTESTED locks, and one ledger
    both write fills into. The default case is unaffected: ``sqlite_path``
    defaults to exactly ``data_dir/tbot.sqlite3`` (``config.py``), so this
    returns the same directory ``data_dir`` already named unless an operator
    overrode ``sqlite_path`` on its own.

    **Every caller that answers "who holds this data directory" must use
    this, not ``cfg["data_dir"]`` directly** -- the writer
    (``main()``'s ``acquire_for_process``) and every reader (the
    ``/api/resilience`` panel's ``data_dir_owner``) have to name the same
    directory, or the one the writer actually locks and the one a reader
    reports on can silently diverge, exactly in the blue-green scenario this
    function exists for. See
    ``test_data_dir_owner_reads_the_same_directory_the_lock_writer_locks``.
    """
    return str(Path(cfg["sqlite_path"]).resolve().parent)


class InstanceLock:
    """An advisory ``flock`` on ``<data_dir>/tbot.lock``.

    Usable as a context manager, or acquired and released by hand when the
    holder's lifetime is a whole process rather than a block.
    """

    def __init__(self, data_dir: str | os.PathLike[str]):
        self.path = lock_path_for(data_dir)
        self.data_dir = self.path.parent
        self.pid = os.getpid()
        self._fd: int | None = None

    # ------------------------------------------------------------- properties
    @property
    def held(self) -> bool:
        return self._fd is not None

    # ---------------------------------------------------------------- acquire
    def acquire(self, *, wait_s: float = 0.0) -> InstanceLock:
        """Take the lock, or raise ``AlreadyRunning`` / ``LockUnavailable``.

        ``wait_s`` is a bounded grace for a restart that overlaps its
        predecessor's shutdown. It defaults to not waiting: a double start typed
        by a human should end immediately rather than sit there looking alive.
        """
        if fcntl is None:                 # pragma: no cover - POSIX only
            raise LockUnsupported(
                "fcntl is unavailable on this interpreter, so a single-instance "
                "lock cannot be taken. The bot refuses to run unlocked: two "
                "bots on one data directory both trade.")
        if self.held:
            return self

        with _held_lock:
            mine = _held.get(self.path)
        if mine is not None:
            # Contending with ourselves. flock would report an anonymous
            # stranger; the registry knows it is us, without trusting the file.
            raise AlreadyRunning(self.path, mine.holder)

        try:
            self.data_dir.mkdir(parents=True, exist_ok=True)
            fd = os.open(self.path, os.O_RDWR | os.O_CREAT | os.O_CLOEXEC,
                         FILE_MODE)
        except OSError as exc:
            raise LockUnavailable(self.path, exc) from exc

        try:
            secret_safe = self._tighten(fd)
            deadline = time.monotonic() + max(wait_s, 0.0)
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError as exc:
                    if exc.errno not in _BUSY:
                        raise LockUnavailable(self.path, exc) from exc
                    if time.monotonic() >= deadline:
                        raise AlreadyRunning(self.path, _read_holder(fd)) from None
                    time.sleep(POLL_S)
        except BaseException:
            os.close(fd)
            raise

        # Read the pid now rather than at construction: a lock built before a
        # fork and taken after it would otherwise record the parent's pid, and a
        # pid that names the wrong process is the stale-PID-file bug again.
        self.pid = os.getpid()
        now = _now_utc()
        holder = Holder(
            pid=self.pid,
            host=socket.gethostname(),
            # The command line can carry a key. If the mode could not be
            # tightened, the record is still written -- an operator still needs
            # to know who holds the directory -- but without the argv.
            argv=" ".join(sys.argv) if secret_safe else None,
            acquired_at=now.isoformat(),
            acquired_at_et=now.astimezone(ET).isoformat(),
            released_at=None,
        )
        # The flock is taken, but a full disk, a quota or an I/O error can
        # still fail the ~300-byte record. That used to escape as a raw
        # OSError -- past `acquire_for_process`, out of `main` as a traceback
        # and exit 1 -- while this descriptor kept the lock. Give the lock
        # back and report it as what it is: a lock this process cannot use.
        try:
            self._write(fd, holder)
        except OSError as exc:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except OSError:               # pragma: no cover - close frees it
                pass
            finally:
                os.close(fd)
            raise LockUnavailable(self.path, exc) from exc
        self._fd = fd
        with _held_lock:
            _held[self.path] = _Mine(fd, holder)
        log.info("instance lock taken on %s (pid %d)", self.data_dir, self.pid)
        return self

    def _tighten(self, fd: int) -> bool:
        """Force 0600 on a file that may already exist, and say whether it took.

        ``os.open``'s mode argument applies only when the file is *created*, so
        a lockfile left behind at 0644 by an earlier build, an operator's
        ``touch``, or a restored backup keeps its old mode forever. Returns
        False if the file is still group- or world-readable, in which case the
        record is written without the command line rather than not at all: a
        mode bit must not be the reason no bot runs.
        """
        try:
            os.fchmod(fd, FILE_MODE)
        except OSError as exc:
            log.warning("could not tighten %s to 0600: %s", self.path, exc)
        try:
            return not (os.fstat(fd).st_mode & 0o077)
        except OSError:                   # pragma: no cover
            return False

    # ---------------------------------------------------------------- release
    def release(self) -> None:
        """Release and close. Idempotent, and it never unlinks the file.

        Unlinking is a race that admits two winners: B holds inode 1, A unlinks
        the path, C creates and locks a fresh inode 2 at the same path, and two
        bots are trading. The file is a few hundred bytes and is reused
        forever; the race is not worth removing it.

        The record is rewritten with a ``released_at`` first, so that the
        directory itself distinguishes a clean shutdown from a ``kill -9`` --
        the only way an operator can tell a deploy from a crash by looking. The
        acquisition details are carried over from what this process remembers
        acquiring, not read back off a file anything could have overwritten.
        """
        fd, self._fd = self._fd, None
        if fd is None:
            return
        with _held_lock:
            mine = _held.get(self.path)
            if mine is not None and mine.fd == fd:
                del _held[self.path]
        acquired = mine.holder if mine is not None else Holder(pid=self.pid)
        try:
            self._write(fd, replace(acquired,
                                    released_at=_now_utc().isoformat()))
        except OSError as exc:            # a shutdown must not fail on a note
            log.warning("could not record the lock release: %s", exc)
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError as exc:            # pragma: no cover
            log.warning("flock release reported %s; the close still frees it", exc)
        finally:
            os.close(fd)
        log.info("instance lock released on %s (pid %d)", self.data_dir, self.pid)

    # ---------------------------------------------------------- context manager
    def __enter__(self) -> InstanceLock:
        return self.acquire()

    def __exit__(self, exc_type: type[BaseException] | None,
                 exc: BaseException | None, tb: TracebackType | None) -> None:
        self.release()

    # ----------------------------------------------------------------- record
    def _write(self, fd: int, holder: Holder) -> None:
        payload = holder.to_json(data_dir=str(self.data_dir))
        os.lseek(fd, 0, os.SEEK_SET)
        os.ftruncate(fd, 0)
        os.write(fd, payload)
        os.fsync(fd)


# ------------------------------------------------------------------- reading
def _read_all(fd: int) -> bytes:
    os.lseek(fd, 0, os.SEEK_SET)
    chunks: list[bytes] = []
    while True:
        chunk = os.read(fd, 4096)
        if not chunk:
            return b"".join(chunks)
        chunks.append(chunk)


def _read_holder(fd: int) -> Holder | None:
    try:
        blob = _read_all(fd)
    except OSError:                       # pragma: no cover
        return None
    return Holder.from_bytes(blob) if blob.strip() else None


def peek(data_dir: str | os.PathLike[str]) -> Peek:
    """Who holds this data directory, without disturbing them and without lying.

    Answered by trying the lock and giving it straight back, because the
    lockfile's *content* is diagnostic and only the ``flock`` is authoritative:
    a file left behind by ``kill -9`` still names a pid, and believing it is the
    stale-PID-file bug in a different costume.

    Three things this must not do, each of which it used to:

    * **Create anything.** It opens read-only and creates no directory and no
      file, so a status panel pointed at a misspelled ``TBOT_DATA_DIR`` reports
      on it instead of bringing it into existence.
    * **Release the lock it is inspecting.** That safety is ``flock``-specific;
      with ``fcntl.lockf`` this function would drop the running bot's lock on
      its way out, and read-only is not even an option there.
    * **Report a failure as an all-clear.** An unreadable lockfile answers
      ``UNDETERMINED``, never ``FREE``.

    A missing lockfile is ``FREE``: ``flock`` needs a file, so a directory
    without one has no holder. (An operator who deletes the lockfile out from
    under a running bot defeats this, and the lock too -- the survivor holds an
    unlinked inode while the next start creates a new one. Nothing here can see
    that, and nothing here unlinks.)
    """
    if fcntl is None:                     # pragma: no cover
        return Peek(UNDETERMINED, reason="fcntl is unavailable")
    try:
        path = lock_path_for(data_dir)
    except OSError as exc:                # pragma: no cover
        return Peek(UNDETERMINED, reason=f"{data_dir}: {exc.strerror}")

    with _held_lock:
        mine = _held.get(path)
    if mine is not None:
        return Peek(HELD, holder=mine.holder)

    try:
        fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC)
    except FileNotFoundError:
        return Peek(FREE)
    except NotADirectoryError:
        return Peek(FREE)
    except OSError as exc:
        return Peek(UNDETERMINED,
                    reason=f"{path}: [{errno.errorcode.get(exc.errno, '?')}] "
                           f"{exc.strerror}")
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in _BUSY:
                return Peek(UNDETERMINED,
                            reason=f"{path}: "
                                   f"[{errno.errorcode.get(exc.errno, '?')}] "
                                   f"{exc.strerror}")
            return Peek(HELD, holder=_read_holder(fd) or Holder())
        fcntl.flock(fd, fcntl.LOCK_UN)
        return Peek(FREE)
    finally:
        os.close(fd)


# ------------------------------------------------------------ the entry point
def acquire_for_process(data_dir: str | os.PathLike[str], *,
                        wait_s: float = 0.0) -> LockOutcome:
    """Take the lock for this process, or report why not and with what status.

    The shape ``main`` wants::

        outcome = acquire_for_process(cfg["data_dir"], wait_s=LOCK_WAIT_S)
        if outcome.lock is None:
            return outcome.exit_code

    The full explanation goes to stderr, because this runs before
    ``configure_logging`` and a guard whose one explanation is swallowed by an
    unconfigured logger has told nobody anything. launchd captures stderr to
    ``StandardErrorPath``, so the service path sees it too.

    The log gets one compact line instead of the same block again, and only
    when logging is actually configured. Printing *and* logging through an
    unconfigured logger emits it twice via ``logging.lastResort``, which also
    writes to stderr -- measured: the whole six-line block appeared twice on the
    stderr of a losing process.
    """
    lock = InstanceLock(data_dir)
    try:
        return LockOutcome(lock.acquire(wait_s=wait_s), 0)
    except AlreadyRunning as exc:
        # Zero tells launchd to stop for good. Right when this process is a
        # redundant hand-run start; wrong when this process *is* the service,
        # because then the holder is a hand-run bot that will end.
        service = _restartable_by_launchd()
        code = LOCK_UNAVAILABLE_EXIT_CODE if service else LOSER_EXIT_CODE
        block = exc.operator_message()
        if service:
            block += (
                f"\n    This is the launchd service and the holder is not, so "
                f"it will end.\n    Exiting {code} so the service retries "
                f"and takes over when it does, rather than stopping for the "
                f"day.")
        _report(block,
                "refusing to start: %s is already owned by %s (exit %d)",
                exc.data_dir,
                f"pid {exc.holder.pid}" if exc.holder.pid is not None
                else "an unidentified process", code)
        return LockOutcome(None, code)
    except LockUnavailable as exc:
        # Not a second bot: a lockfile this process cannot open. Nothing is
        # running, so this exit must be one launchd will retry.
        _report(exc.operator_message(),
                "refusing to start: %s could not be locked or ruled out (%s)",
                exc.data_dir, exc.cause)
        return LockOutcome(None, LOCK_UNAVAILABLE_EXIT_CODE)


def _restartable_by_launchd() -> bool:
    """Whether this process is the launchd job, whose exit status launchd acts on.

    Two independent signs, either sufficient, both measured on the live
    service (pid 12250, 2026-09-23): its parent is pid 1, and its environment
    carries ``XPC_SERVICE_NAME=ai.wybe.tbot``. The second survives a plist
    whose program is a wrapper that forks rather than ``exec``-ing python.

    A false "yes" costs a non-zero exit that nothing retries -- an orphaned
    hand-run process reparented to pid 1 exits 75 to a shell that has gone. A
    false "no" is the permanent stop this exists to prevent. So it leans yes.
    """
    return (os.getppid() == 1
            or os.environ.get("XPC_SERVICE_NAME") == SERVICE_LABEL)


def _report(block: str, compact: str, *args: object) -> None:
    print(f"tbot: {block}", file=sys.stderr, flush=True)
    if logging.getLogger().hasHandlers():
        log.error(compact, *args)
