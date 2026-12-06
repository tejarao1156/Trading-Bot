"""A protected, versioned archive of every strategy's learning state (LEARNING-ARCHIVE, 22 Nov 2026).

The operator's words (Eastern time, 22 Nov 2026): 13:20:06 "can we do it for all? have 2 to 3 copies, one is running copy
and locked one which stores the versions of it. what say"; 13:28:01 "cool creating new copy everytime thats great".

THE MISTAKE IT GUARDS. ``lessons.json`` (the only copy of the real-fill lessons, the drive mark and the strategy records)
had one older copy, ``lessons.json.bak``, rewritten at every save and every shutdown. If both files were deleted,
``LearningLoop.load`` returned 0 and flagged nothing: the drive lock read a first start and ``opening_drive`` got its prior
back. The ledger cannot rebuild the lessons (the ``reflection`` table has no writer).

WHAT IT IS. A folder INSIDE the data folder, ``<data_dir>/learning-archive/``:

    README.txt        what this is, how to restore, how to unlock
    MANIFEST.jsonl    append-only (flag ``uappnd``), one JSON line per event, ``seq`` 1, 2, 3 with no gap
    .lock             flock file: one writer at a time
    versions/<name>/<UTC stamp>-<sha256 first 20 hex>.<ext>   mode 0444 + flag ``uchg``, written ONCE, never edited
    quarantine/<name>/...                                     a copy that failed a check, or was replaced: locked too

Every save of ``lessons.json`` writes a NEW version file (the hook in ``LearningLoop.save`` hands over the exact bytes). The
other state files are swept once per cycle (a new version only when the checksum moved). A version is never edited; only
the retention step (:meth:`StateArchive.prune`) removes the oldest, after clearing the flag.

WHAT "LOCKED" MEANS ON THIS MAC (tested 22 Nov 2026, Darwin 25.6, APFS). Mode ``0444`` does NOT stop the bot's own write
pattern (temp file plus ``os.replace`` silently replaced the file; ``unlink`` worked). The user-immutable flag ``uchg`` does:
open, chmod, unlink, rename and replace are all refused. This is protection against accident and against a bug in the bot.
A person on this account can still run ``chflags -R nouchg`` and delete everything. Nothing on one disk is safe from the
disk or from its owner; the off-machine copy (:data:`OFF_MACHINE_COPY`) is the answer to that and it does not exist yet.

THE SIX ANSWERS, EACH ONE NAMED CONSTANT, so a later answer from the operator is a one-line change (the defaults of the
research brief of 22 Nov 2026):

====  ================================================  =====================================================
Q1    :data:`OFF_MACHINE_COPY`                          None: not built now (later, with the ledger backup job)
Q2    :data:`RETAIN_NEWEST_PER_NAME`, ...               newest 30 + every version of 14 days + a daily one for 120 days
Q3    :data:`LEDGER_WITNESS_FAILS_CLOSED`               True: nothing but the ledger shows real fills: the drive is held
Q4    :data:`LOCK_VERSIONS_WITH_IMMUTABLE_FLAG`         True: 0444 + ``uchg`` (only when ``dry_run`` is false)
Q5    (retired, D12, 25 Nov 2026)                       the model sidecar's boards and spend ledgers left the daily set
Q6    :data:`RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY`  False: ERROR, drive held, wait for the restore command
====  ================================================  =====================================================

WRITER / CYCLE: the service process only (``build(read_only=False)``), under this folder's own flock: the hook in
``LearningLoop.save`` (every save), a class-O step after the tick (the sweep, once per cycle; the daily set from 16:30 ET),
a boot sweep and a bounded final sweep at shutdown. READER / VISIBLE: the boot line, ``/api/resilience`` ``learning_archive``,
the CLI (``python -m tbot.ops.state_archive status``). ACROSS A RESTART: the folder and its manifest are the memory.
WHICH VENUE: none; it holds no order and reads no setting. It never reaches the order path
(``tests/test_state_archive_cannot_reach_the_live_desk.py``). Standard library, ``tbot.compute.timeto`` and
``tbot.market_calendar`` only; the CLI imports ``tbot.config`` and ``tbot.ops.instance_lock`` inside its functions.

Every archive call is guarded: a failure logs WARNING (once an hour per cause) and the caller goes on. The boot never fails
because of the archive. The only effect on a decision is the fail-closed flag the restore rules give the drive lock
(``lock_unreadable``), set by the caller from the report.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import fcntl
import gzip
import hashlib
import io
import json
import logging
import os
import re
import shutil
import sqlite3
import stat
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import Any

from tbot.compute.timeto import market_date
from tbot.market_calendar import ET

log = logging.getLogger(__name__)

__all__ = [
    "ARCHIVE_DIRNAME",
    "CYCLE_SWEEP_BUDGET_S",
    "DAILY_SET_FROM_ET",
    "FINAL_SWEEP_BUDGET_S",
    "FOLDER_ENTRIES",
    "FREE_DISK_FLOOR_BYTES",
    "LEDGER_WITNESS_FAILS_CLOSED",
    "LESSONS",
    "LOCK_VERSIONS_WITH_IMMUTABLE_FLAG",
    "OFF_MACHINE_COPY",
    "RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY",
    "RETAIN_DAILY_COPIES",
    "RETAIN_DAILY_KEEP_DAYS",
    "RETAIN_NEWEST_PER_NAME",
    "RETAIN_RECENT_EASTERN_DAYS",
    "RETIRED_NAMES",
    "SIZE_CAP_BYTES",
    "TRACKED",
    "ArchivePolicy",
    "CaptureResult",
    "RestoreItem",
    "RestoreReport",
    "StateArchive",
    "SweepResult",
    "Tracked",
    "archive_dir_for",
    "main",
    "tracked_for",
]

ARCHIVE_DIRNAME = "learning-archive"
MANIFEST_NAME = "MANIFEST.jsonl"
LOCK_NAME = ".lock"
README_NAME = "README.txt"
LESSONS = "lessons.json"

# --------------------------------------------------------------------------- the six answers (one constant each)
OFF_MACHINE_COPY: str | None = None
"""Q1. Where the third copy goes (an external disk, iCloud Drive, another computer). ``None``: not built now; it is asked
again when the ledger backup job (OPS-4) is installed, and both use the same place. The archive works without it, but a dead
disk then loses everything: the status and the boot line say ``off-machine copy: none configured``."""

RETAIN_NEWEST_PER_NAME = 30
"""Q2. The newest good versions of each name that are kept whatever their age."""
RETAIN_RECENT_EASTERN_DAYS = 14
"""Q2. Every good version captured on one of the last this-many Eastern days is kept (a defect written on a Friday and found
on a Monday must still find a version from before it)."""
RETAIN_DAILY_KEEP_DAYS = 120
"""Q2. The LAST good version of each Eastern day is kept for this many days."""
RETAIN_DAILY_COPIES = 30
"""Q2. A name that is copied once a day (the lab journal, SQLite files) keeps this many daily copies."""

LEDGER_WITNESS_FAILS_CLOSED = True
"""Q3. ``lessons.json``, its ``.bak`` and the archive are all missing but the ledger shows real fills tagged with a
strategy: True makes that a lost record (``lock_unreadable``: the drive is held at 0.0) and not a first start."""

LOCK_VERSIONS_WITH_IMMUTABLE_FLAG = True
"""Q4. Version files get mode 0444 AND the user-immutable flag ``uchg`` (the manifest ``uappnd``). Set only while the run's
``dry_run`` is false (a blue-green candidate, a ``--once`` and the suite leave no immutable litter in a scratch folder)."""

# Q5 (retired, D12, 25 Nov 2026): the model sidecar's twelve boards and spend ledgers were once copied into the daily set
# (a constant named for them). The model layer was removed, so the set does not name them any more. The versions of them that
# the archive already holds stay as history, locked and never deleted by this change. They are RETIRED names (below), not
# unknown ones: ``verify`` lists them apart and does not fail on them, and ``forget <name> --apply`` (with the bot stopped)
# accepts them. Nothing else touches them: the sweep, the daily set, the boot restore and the retention ignore a retired name.

RETIRED_NAMES: frozenset[str] = frozenset({
    "council_nightly.json",
    "daily_review_nightly.json",
    "llm_board.json",
    "llm_trade_board.json",
    "llm_daily_review_board.json",
    "llm_daily_discussion_board.json",
    "llm_console_history.json",
    "llm.sqlite3",
    "llm_daily_review_paid.sqlite3",
    "llm_council_paid.sqlite3",
    "llm_quota.sqlite3",
    "llm_council_quota.sqlite3",
})
"""The twelve names of the removed model sidecar (D12, 25 Nov 2026), exactly the ones that left the allow-list that day. The live
archive holds locked versions of them. A name on this list is never on the allow-list (a test pins both); it is not an unknown
name, so ``verify`` does not count it as a problem and ``forget`` accepts it. A name that is neither tracked nor retired is
still unknown and still refused."""

RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY = False
"""Q6. A ``lessons.json`` that parses but holds FEWER resolved lessons than the newest good version (for example an emptied
file): False means ERROR, the drive held (``lock_unreadable``) and NO overwrite until the operator's ``restore`` command."""

# --------------------------------------------------------------------------- other named limits
DAILY_SET_FROM_ET = dt.time(16, 30)
"""The daily set (lab journal, SQLite files) is taken once per Eastern date from this time, trading day or not."""
FINAL_SWEEP_BUDGET_S = 1.0
"""The sweep at ``close()`` stops after this many seconds (a shutdown is never held by the archive)."""
CYCLE_SWEEP_BUDGET_S = 2.0
"""The per-cycle sweep stops after this many seconds."""
SIZE_CAP_BYTES = 1 << 30
"""Over this the archive logs ERROR and stops adding lab-journal copies first."""
FREE_DISK_FLOOR_BYTES = 5 << 30
"""Under this much free disk the archive skips with an ERROR and never blocks a save."""
DAILY_RETRY_S = 3600.0
"""A daily-set name that failed (the disk floor, a locked SQLite file, an error) is tried again after this many seconds, not at every cycle."""
WARN_EVERY_S = 3600.0
"""One WARNING per cause per this many seconds."""
STALE_AFTER_S = 300.0
"""The page turns amber when the newest ``lessons.json`` version is older than the working file by more than this."""
MAX_SWEEP_FILE_BYTES = 64 << 20
"""A per-cycle sweep file bigger than this is skipped (the lab journal is daily only)."""

_SECRET_NAME = re.compile(r"(secret|token|credential|passw|apikey|api_key|private|\.env|\.pem|\.key$|\.p12$|id_rsa)", re.I)
_LOCKED_MODE = 0o444
_UTC = dt.UTC
_STAMP = "%Y%m%dT%H%M%S%fZ"
_SQLITE_MAGIC = b"SQLite format 3\x00"


# --------------------------------------------------------------------------- what is tracked (a fixed tuple, no glob)
@dataclasses.dataclass(frozen=True)
class Tracked:
    """One state file in the archive's allow-list.

    ``kind``: ``json`` (a top-level object), ``jsonl`` (every line parses) or ``sqlite``. ``cadence``: ``sweep`` (looked at
    every cycle) or ``daily`` (once an Eastern day). ``restore``: ``missing`` (restored by itself at boot when the working file
    is missing) or ``command`` (only by the operator's command). ``gzip_copy``: the daily copy is stored compressed.
    """

    name: str
    kind: str
    cadence: str
    restore: str
    group: str = "service"
    gzip_copy: bool = False
    count_key: str | None = None

    @property
    def dirname(self) -> str:
        return self.name.replace("/", "__")

    @property
    def extension(self) -> str:
        if self.gzip_copy:
            return ".jsonl.gz"
        return {"json": ".json", "jsonl": ".jsonl", "sqlite": ".sqlite3"}[self.kind]


_SERVICE_SWEPT: tuple[Tracked, ...] = (
    Tracked(LESSONS, "json", "sweep", "missing", count_key="resolved"),
    Tracked("calibration.json", "json", "sweep", "command"),
    Tracked("opening_drive.json", "json", "sweep", "missing"),
    Tracked("macd_rsi.json", "json", "sweep", "missing"),
    Tracked("long_term.json", "json", "sweep", "missing"),
    Tracked("trials.json", "json", "sweep", "missing"),
    Tracked("losing_streak_halt.json", "json", "sweep", "missing"),
    Tracked("drawdown_halt.json", "json", "sweep", "missing"),
    Tracked("parameter_tuner_nightly.json", "json", "sweep", "missing"),
    Tracked("shadow_auto_promotion_nightly.json", "json", "sweep", "missing"),
    Tracked("drive_earn_back_nightly.json", "json", "sweep", "missing"),
    Tracked("big_moves_nightly.json", "json", "sweep", "missing"),
    Tracked("change_ledger.jsonl", "jsonl", "sweep", "missing"),
)
_SERVICE_DAILY: tuple[Tracked, ...] = (
    Tracked("lab_events.jsonl", "jsonl", "daily", "missing", gzip_copy=True),
    Tracked("rule_loop.sqlite3", "sqlite", "daily", "command"),
    Tracked("config_cache.json", "json", "daily", "command"),
)

FOLDER_ENTRIES: tuple[tuple[str, tuple[str, ...]], ...] = (("rules", (".json", ".jsonl")), ("rules/registered", (".json",)))
"""The two bounded folders the archive enumerates (each NOT recursive): the rule registry (``rules/registry_log.jsonl``,
``rules/trial_count.json``) and its write-once registered rules (``rules/registered/<rule>.v1.<sha256>.json``: the registry log names each
by its checksum, so a lost file is a ``RegistryDamaged`` at the next nightly run). Each file is a tracked name of its own, judged by
the same secret-name guard."""


def tracked_for() -> tuple[Tracked, ...]:
    """The allow-list: the files the service sweeps each cycle and the ones it copies once a day."""
    return _SERVICE_SWEPT + _SERVICE_DAILY


TRACKED: tuple[Tracked, ...] = tracked_for()


def archive_dir_for(data_dir: str | os.PathLike[str]) -> Path:
    """The archive folder of a data folder. The only place the path is made: from ``data_dir``, never from the home folder."""
    return Path(data_dir) / ARCHIVE_DIRNAME


def looks_secret(name: str) -> bool:
    """A name that looks like a credential file is never archived."""
    return bool(_SECRET_NAME.search(name))


# --------------------------------------------------------------------------- flags (one place, so the suite can turn them off)
def _flags_supported() -> bool:
    return hasattr(os, "chflags")


def _set_user_flags(path: str | os.PathLike[str], flags: int) -> bool:
    """Set ``flags`` (``stat.UF_IMMUTABLE`` or ``stat.UF_APPEND``) on ``path``. False when it cannot be done."""
    try:
        os.chflags(path, flags)             # type: ignore[attr-defined]
        return True
    except (OSError, AttributeError, NotImplementedError):
        return False


def _clear_user_flags(path: str | os.PathLike[str]) -> bool:
    """Clear every user flag on ``path`` (``chflags nouchg``). True when there was nothing to clear or it was cleared."""
    if not _flags_supported():
        return True
    try:
        os.chflags(path, 0)                 # type: ignore[attr-defined]
        return True
    except FileNotFoundError:
        return True
    except OSError:
        return False


def _user_flags_of(path: str | os.PathLike[str]) -> int:
    try:
        return int(getattr(os.stat(path), "st_flags", 0) or 0)
    except OSError:
        return 0


# --------------------------------------------------------------------------- policy, results and reports
@dataclasses.dataclass(frozen=True)
class ArchivePolicy:
    """The six answers as values of one object, read from the named constants when the object is made."""

    ledger_witness_fails_closed: bool = dataclasses.field(default_factory=lambda: LEDGER_WITNESS_FAILS_CLOSED)
    lock_with_immutable_flag: bool = dataclasses.field(default_factory=lambda: LOCK_VERSIONS_WITH_IMMUTABLE_FLAG)
    restore_parseable_automatically: bool = dataclasses.field(
        default_factory=lambda: RESTORE_DAMAGED_BUT_PARSEABLE_AUTOMATICALLY)
    retain_newest: int = dataclasses.field(default_factory=lambda: RETAIN_NEWEST_PER_NAME)
    retain_recent_days: int = dataclasses.field(default_factory=lambda: RETAIN_RECENT_EASTERN_DAYS)
    retain_daily_keep_days: int = dataclasses.field(default_factory=lambda: RETAIN_DAILY_KEEP_DAYS)
    retain_daily_copies: int = dataclasses.field(default_factory=lambda: RETAIN_DAILY_COPIES)
    size_cap_bytes: int = dataclasses.field(default_factory=lambda: SIZE_CAP_BYTES)
    free_disk_floor_bytes: int = dataclasses.field(default_factory=lambda: FREE_DISK_FLOOR_BYTES)
    off_machine: str | None = dataclasses.field(default_factory=lambda: OFF_MACHINE_COPY)


@dataclasses.dataclass
class CaptureResult:
    """What one capture did. ``status``: written, unchanged, quarantined, skipped or error."""

    name: str
    status: str
    file: str | None = None
    sha256: str | None = None
    parsed: bool | None = None
    detail: str = ""


@dataclasses.dataclass
class SweepResult:
    """What one sweep did: the names it wrote a version for, the ones it left alone, and the failures."""

    written: list[str] = dataclasses.field(default_factory=list)
    unchanged: list[str] = dataclasses.field(default_factory=list)
    quarantined: list[str] = dataclasses.field(default_factory=list)
    errors: list[str] = dataclasses.field(default_factory=list)
    skipped: str | None = None
    out_of_time: bool = False


@dataclasses.dataclass
class RestoreItem:
    """One thing ``restore_missing`` found or did. ``action``: restored, quarantined_damaged, left_to_bak, first_start,
    ledger_witness, ledger_unreadable, behind_archive, bak_behind_archive, no_good_version, archive_unusable, forgotten,
    restore_failed, older_restore_noted, would_restore."""

    name: str
    action: str
    detail: str = ""
    version_file: str | None = None
    captured_at: str | None = None
    age_s: float | None = None
    resolved: int | None = None


@dataclasses.dataclass
class RestoreReport:
    """What the boot restore found. ``lock_cause`` is the text the caller gives to ``LearningLoop.note_state_restore``: set
    for R4 (the ledger witness), R5 (an older version was restored), R7 (a short working file), a short or mark-less backup
    newer than the archive (fix round 2, V-1), a forgotten archive with no usable file (V-4), a restore that raised before it
    judged ``lessons.json`` while that file was not usable (V-2), and an older restore by command."""

    items: list[RestoreItem] = dataclasses.field(default_factory=list)
    lock_cause: str | None = None
    lessons_restored: bool = False
    lessons_source: str | None = None
    first_start: bool = False
    errors: list[str] = dataclasses.field(default_factory=list)


# --------------------------------------------------------------------------- the archive
class StateArchive:
    """Capture, check, restore and prune the versions of the tracked state files. See the module docstring.

    ``flags_enabled`` is a callable read at the moment a file is locked: ``lambda: config.get("dry_run") is False`` in the
    service (``--once`` forces ``dry_run`` after the build, so a value read at build time would be wrong). ``clock`` makes the
    aware UTC instant. ``lessons_path`` is where the loop keeps ``lessons.json`` (it is not always the data folder).
    Nothing here raises to the caller: the public capture, sweep and restore methods log and return a result.
    """

    def __init__(self, data_dir: str | os.PathLike[str], *, flags_enabled: Callable[[], bool] | None = None,
                 clock: Callable[[], dt.datetime] | None = None, lessons_path: str | os.PathLike[str] | None = None,
                 policy: ArchivePolicy | None = None, writer: str = "tbot") -> None:
        self.data_dir = Path(data_dir)
        self.root = archive_dir_for(self.data_dir)
        self.policy = policy or ArchivePolicy()
        self._flags_enabled = flags_enabled or (lambda: False)
        self._clock = clock or (lambda: dt.datetime.now(_UTC))
        self._lessons_path = Path(lessons_path) if lessons_path is not None else self.data_dir / LESSONS
        self._writer = writer
        self._tracked = tracked_for()
        self._by_name = {t.name: t for t in self._tracked}
        # the manifest, replayed lazily: version lines per name, quarantine lines per name, the pruned files, the rest
        self._records: list[dict] | None = None
        self._versions: dict[str, list[dict]] = {}
        self._quarantined: dict[str, list[dict]] = {}
        self._gone: set[tuple[str, str]] = set()
        self._forget_seq: dict[str, int] = {}
        self._restores: list[dict] = []
        self._noted: set[int] = set()
        self._daily_done: dict[str, set[str]] = {}
        self._next_seq = 1
        self._manifest_size = 0
        self._bytes = 0
        # in-memory state
        self._seen: dict[str, tuple[int, int]] = {}
        self._layout_ok = False
        self._broken: str | None = None
        self._rlock = threading.RLock()
        self._depth = 0
        self._warned: dict[str, float] = {}
        self._flag_warned = False
        self._manifest_flag_done = False
        self._orphans_done = False
        self._prune_done_for: str | None = None
        self.last_error: str | None = None
        self.last_sweep_at: dt.datetime | None = None
        self._last_status: dict[str, Any] | None = None
        self._confirmed: dict[str, dt.datetime] = {}          # the last instant a name's working file was CONFIRMED (a version, or identical bytes)
        self._daily_failed: dict[tuple[str, str], float] = {}  # (date, name) -> monotonic time of the last failed daily attempt
        self._tail_ok = True                                   # the manifest ends with a newline (or is empty)

    # ------------------------------------------------------------------ small helpers
    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_NAME

    def now(self) -> dt.datetime:
        return self._clock()

    @staticmethod
    def _aware(now: dt.datetime | None, default: dt.datetime) -> dt.datetime:
        use = default if now is None else now
        if not isinstance(use, dt.datetime) or use.tzinfo is None or use.utcoffset() is None:
            raise ValueError("a time without a zone is refused: the archive writes aware UTC only")
        return use.astimezone(_UTC)

    def _warn_once(self, key: str, message: str, *args: object) -> None:
        """One WARNING per cause per :data:`WARN_EVERY_S`."""
        mono = time.monotonic()
        last = self._warned.get(key)
        self.last_error = (message % args) if args else message
        if last is not None and mono - last < WARN_EVERY_S:
            return
        self._warned[key] = mono
        log.warning(message, *args)

    def tracked(self, name: str) -> Tracked | None:
        """The allow-list entry of ``name`` (a fixed name or one file of an allowed folder), or ``None``."""
        found = self._by_name.get(name)
        if found is not None:
            return found
        for folder, suffixes in FOLDER_ENTRIES:
            if (name.startswith(folder + "/") and name.count("/") == folder.count("/") + 1 and name.endswith(suffixes)
                    and not looks_secret(name)):
                kind = "jsonl" if name.endswith(".jsonl") else "json"
                return Tracked(name, kind, "sweep", "missing")
        return None

    def path_of(self, tracked: Tracked) -> Path:
        return self._lessons_path if tracked.name == LESSONS else self.data_dir / tracked.name

    def _folder_files(self) -> list[Tracked]:
        out: list[Tracked] = []
        for folder, suffixes in FOLDER_ENTRIES:
            base = self.data_dir / folder
            try:
                names = sorted(p.name for p in base.iterdir() if p.is_file() and p.name.endswith(suffixes))
            except OSError:
                continue
            for each in names:
                found = self.tracked(f"{folder}/{each}")
                if found is not None:
                    out.append(found)
        return out

    def _swept(self) -> list[Tracked]:
        return [t for t in self._tracked if t.cadence == "sweep"] + self._folder_files()

    def _daily(self) -> list[Tracked]:
        return [t for t in self._tracked if t.cadence == "daily"]

    # ------------------------------------------------------------------ the folder, the lock, the flags
    def _ensure_layout(self) -> None:
        if self._layout_ok:
            return
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        (self.root / "versions").mkdir(mode=0o700, exist_ok=True)
        (self.root / "quarantine").mkdir(mode=0o700, exist_ok=True)
        readme = self.root / README_NAME
        if not readme.exists():
            readme.write_text(_README, encoding="utf-8")
        self._layout_ok = True

    @contextlib.contextmanager
    def _exclusive(self) -> Iterator[bool]:
        """The one-writer rule: yields True when this process holds the archive's flock (re-entrant), False when it could
        not (the folder cannot be made, or another process holds it: the caller skips). Never raises."""
        with self._rlock:
            if self._depth:
                self._depth += 1
                try:
                    yield True
                finally:
                    self._depth -= 1
                return
            fd: int | None = None
            try:
                self._ensure_layout()
                fd = os.open(self.root / LOCK_NAME, os.O_RDWR | os.O_CREAT, 0o600)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if fd is not None:
                    os.close(fd)
                yield False
                return
            except OSError as exc:
                if fd is not None:
                    os.close(fd)
                self._broken = f"{type(exc).__name__}: {exc}"
                self._warn_once("layout", "learning archive: the archive folder %s cannot be used (%s); nothing is archived, "
                                "the bot goes on as before", self.root, exc)
                yield False
                return
            self._broken = None
            self._depth = 1
            try:
                yield True
            finally:
                self._depth = 0
                with contextlib.suppress(OSError):
                    fcntl.flock(fd, fcntl.LOCK_UN)
                os.close(fd)

    def _lock_version_file(self, path: Path, *, append_only: bool = False) -> None:
        """Mode 0444 always; the immutable flag (``uappnd`` for the manifest) only when the run is not a dry run."""
        if not append_only:
            with contextlib.suppress(OSError):
                os.chmod(path, _LOCKED_MODE)
        if not self.policy.lock_with_immutable_flag:
            return
        try:
            enabled = self._flags_enabled() is True
        except Exception:
            enabled = False
        if not enabled:
            return
        if not _flags_supported():
            if not self._flag_warned:
                self._flag_warned = True
                log.warning("learning archive: this filesystem has no file flags; versions are locked by mode 0444 and the "
                            "checksum only")
            return
        want = stat.UF_APPEND if append_only else stat.UF_IMMUTABLE
        if not _set_user_flags(path, want) and not self._flag_warned:
            self._flag_warned = True
            log.warning("learning archive: could not set the immutable flag on %s; the file is locked by mode 0444 and the "
                        "checksum only", path)

    # ------------------------------------------------------------------ the manifest
    def _load_manifest(self, *, force: bool = False) -> None:
        if self._records is not None and not force:
            try:
                if self.manifest_path.stat().st_size == self._manifest_size:
                    return
            except OSError:
                if not self._records:
                    return
        self._records = []
        self._versions, self._quarantined, self._gone = {}, {}, set()
        self._forget_seq, self._restores, self._noted, self._daily_done = {}, [], set(), {}
        self._bytes, self._next_seq, self._manifest_size = 0, 1, 0
        try:
            raw = self.manifest_path.read_bytes()
        except FileNotFoundError:
            return
        except OSError as exc:
            self._warn_once("manifest-read", "learning archive: the manifest cannot be read (%s)", exc)
            return
        self._manifest_size = len(raw)
        self._tail_ok = (not raw) or raw.endswith(b"\n")
        bad = 0
        for line in raw.decode("utf-8", "replace").splitlines():
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                bad += 1
                continue
            if isinstance(rec, dict):
                self._index(rec)
        if bad:
            self._warn_once("manifest-lines", "learning archive: %d manifest line(s) could not be read and were skipped", bad)

    def _index(self, rec: dict) -> None:
        assert self._records is not None
        self._records.append(rec)
        seq = rec.get("seq")
        if isinstance(seq, int):
            self._next_seq = max(self._next_seq, seq + 1)
        kind, name = rec.get("kind"), rec.get("name")
        if kind in ("version", "adopted") and isinstance(name, str):
            self._versions.setdefault(name, []).append(rec)
            self._bytes += int(rec.get("bytes") or 0)
        elif kind == "quarantine" and isinstance(name, str):
            self._quarantined.setdefault(name, []).append(rec)
            self._bytes += int(rec.get("bytes") or 0)
        elif kind == "prune" and isinstance(name, str):
            self._gone.add((name, str(rec.get("file"))))
            self._bytes -= int(rec.get("bytes") or 0)
        elif kind == "restore":
            self._restores.append(rec)
        elif kind == "restore_noted":
            if isinstance(rec.get("restore_seq"), int):
                self._noted.add(rec["restore_seq"])
        elif kind == "forget" and isinstance(name, str) and isinstance(seq, int):
            self._forget_seq[name] = seq
        elif kind == "daily_set" and isinstance(rec.get("market_date"), str):
            self._daily_done.setdefault(rec["market_date"], set()).update(
                n for n in (rec.get("names") or []) if isinstance(n, str))

    def _append(self, record: dict) -> dict:
        """Append one line, with its ``seq`` and the writer, then fsync. The manifest is opened for append only."""
        self._load_manifest()
        rec = {"seq": self._next_seq, **record, "writer": {"pid": os.getpid(), "program": self._writer}}
        line = (json.dumps(rec, separators=(",", ":")) + "\n").encode("utf-8")
        if not self._tail_ok:
            line = b"\n" + line                 # a torn last line (a short write, a crash): end it, so this record is not glued to it
        fd = os.open(self.manifest_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            view = memoryview(line)
            while view:                         # `os.write` may write less than asked (a full disk): write the rest, never a torn line
                view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        self._tail_ok = True
        if not self._manifest_flag_done:
            self._lock_version_file(self.manifest_path, append_only=True)
            self._manifest_flag_done = self._flags_enabled() is True
        self._manifest_size += len(line)
        self._index(rec)
        return rec

    def _good_versions(self, name: str) -> list[dict]:
        """Version lines of ``name`` that have not been pruned, oldest first."""
        self._load_manifest()
        live = [v for v in self._versions.get(name, []) if (name, str(v.get("file"))) not in self._gone]
        return sorted(live, key=lambda r: (str(r.get("captured_at")), int(r.get("seq") or 0)))

    def _live_quarantine(self, name: str) -> list[dict]:
        self._load_manifest()
        return [v for v in self._quarantined.get(name, []) if (name, str(v.get("file"))) not in self._gone]

    def _version_path(self, tracked_name: str, file: str, *, quarantine: bool = False) -> Path:
        return self.root / ("quarantine" if quarantine else "versions") / tracked_name.replace("/", "__") / file

    # ------------------------------------------------------------------ checks
    @staticmethod
    def _sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    def _check(self, tracked: Tracked, data: bytes) -> tuple[bool, dict | None, str]:
        """Does ``data`` parse as what ``tracked`` says it is? Returns (parsed, summary, why-not)."""
        try:
            if tracked.kind == "sqlite":
                return (data[:16] == _SQLITE_MAGIC, None, "" if data[:16] == _SQLITE_MAGIC else "not a SQLite file")
            body = data
            if tracked.gzip_copy:
                body = gzip.decompress(data)
            if tracked.kind == "json":
                obj = json.loads(body)
                if not isinstance(obj, dict):
                    return False, None, "the top level is not an object"
                return True, (_lessons_summary(obj) if tracked.count_key else None), ""
            for line in body.decode("utf-8").splitlines():
                if line.strip():
                    json.loads(line)
            return True, None, ""
        except Exception as exc:
            return False, None, f"{type(exc).__name__}: {exc}"

    # ------------------------------------------------------------------ writing a version
    def _write_new_file(self, directory: Path, final: str, data: bytes) -> Path:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        path = directory / final
        if path.exists():
            return path
        fd, tmp = tempfile.mkstemp(dir=directory, prefix=".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
                fh.flush()
                os.fsync(fh.fileno())
            os.chmod(tmp, _LOCKED_MODE)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._lock_version_file(path)
        return path

    def _quarantine(self, tracked: Tracked, data: bytes, *, now: dt.datetime, reason: str, why: str = "") -> CaptureResult:
        sha = self._sha(data)
        for old in self._live_quarantine(tracked.name):
            if old.get("sha256") == sha and old.get("reason") == reason:
                return CaptureResult(tracked.name, "quarantined", old.get("file"), sha, False, why or reason)
        file = f"{now.strftime(_STAMP)}-{sha[:8]}{tracked.extension}"
        self._write_new_file(self.root / "quarantine" / tracked.dirname, file, data)
        self._append({"kind": "quarantine", "name": tracked.name, "file": file, "sha256": sha, "bytes": len(data),
                      "captured_at": now.isoformat(), "market_date": market_date(now).isoformat(), "reason": reason,
                      "parsed": False if reason != "replaced_by_restore" else None, "why": why})
        return CaptureResult(tracked.name, "quarantined", file, sha, False, why or reason)

    def capture(self, tracked: Tracked, data: bytes, *, reason: str, now: dt.datetime | None = None,
                mode: int | None = None) -> CaptureResult:
        """Make ``data`` a new version of ``tracked`` when it is good and differs from the newest one. Never raises.
        ``mode`` is the permission bits of the working file, kept in the manifest so a restore gives the file its ORIGINAL mode."""
        try:
            at = self._aware(now, self._clock())
            if not self._room_for(len(data)):
                return CaptureResult(tracked.name, "skipped", detail="the free-disk floor or the size cap")
            with self._exclusive() as got:
                if not got:
                    return CaptureResult(tracked.name, "skipped", detail="another writer or an unusable folder")
                return self._capture_locked(tracked, data, reason=reason, at=at, mode=mode)
        except Exception as exc:
            self._warn_once(f"capture-{tracked.name}", "learning archive: could not capture %s (%s: %s); the save is not affected",
                            tracked.name, type(exc).__name__, exc)
            return CaptureResult(tracked.name, "error", detail=f"{type(exc).__name__}: {exc}")

    def _capture_locked(self, tracked: Tracked, data: bytes, *, reason: str, at: dt.datetime, mode: int | None = None) -> CaptureResult:
        self._adopt_orphans()
        sha = self._sha(data)
        good = self._good_versions(tracked.name)
        if good and good[-1].get("sha256") == sha:
            self._confirmed[tracked.name] = at          # the working file holds what the newest version holds: confirmed now
            return CaptureResult(tracked.name, "unchanged", good[-1].get("file"), sha, True)
        if good:
            # A clock that went back (a host clock step) must not make an OLDER version the newest: versions are ordered by their
            # stamp, so a stamp at or before the newest one is moved to just after it (the manifest's `seq` keeps the true order).
            try:
                newest_at = dt.datetime.fromisoformat(str(good[-1].get("captured_at")))
                if at <= newest_at:
                    at = newest_at + dt.timedelta(microseconds=1)
            except ValueError:
                pass
        parsed, summary, why = self._check(tracked, data)
        if not parsed:
            result = self._quarantine(tracked, data, now=at, reason="unparseable", why=why)
            self._warn_once(f"bad-{tracked.name}", "learning archive: %s does not parse (%s); a locked copy is in quarantine "
                            "and it is not a good version", tracked.name, why)
            return result
        if tracked.count_key and summary is not None:
            floor = self._count_floor(tracked.name)
            have = int(summary.get("resolved") or 0)
            if floor is not None and have < floor:
                result = self._quarantine(tracked, data, now=at, reason="anomaly",
                                          why=f"{have} resolved lessons, the newest good version holds {floor}")
                self._warn_once(f"anomaly-{tracked.name}", "learning archive: %s holds %d resolved lessons and the newest good "
                                "version holds %d; the copy is in quarantine and is not a good version", tracked.name, have, floor)
                return result
        file = f"{at.strftime(_STAMP)}-{sha[:20]}{tracked.extension}"
        self._write_new_file(self.root / "versions" / tracked.dirname, file, data)
        line: dict[str, Any] = {"kind": "version", "name": tracked.name, "file": file, "sha256": sha, "bytes": len(data),
                                "captured_at": at.isoformat(), "market_date": market_date(at).isoformat(),
                                "reason": reason, "parsed": True}
        if summary is not None:
            line["summary"] = summary
        if mode is not None:
            line["mode"] = f"{stat.S_IMODE(mode):04o}"
        self._append(line)
        self._confirmed[tracked.name] = at
        return CaptureResult(tracked.name, "written", file, sha, True)

    def on_save(self, name: str, data: bytes, now: dt.datetime | None = None) -> CaptureResult | None:
        """The hook ``LearningLoop.save`` calls with the exact bytes it just wrote (``lessons.json`` only). Never raises."""
        tracked = self._by_name.get(name)
        if tracked is None:
            return None
        mode: int | None = None
        with contextlib.suppress(OSError):
            mode = os.stat(self.path_of(tracked)).st_mode
        result = self.capture(tracked, data, reason="save", now=now, mode=mode)
        if result.status in ("written", "unchanged"):
            with contextlib.suppress(OSError):
                st = os.stat(self.path_of(tracked))
                self._seen[name] = (st.st_mtime_ns, st.st_size)
        return result

    def _room_for(self, size: int) -> bool:
        """The free-disk floor and the size cap (checked cheaply, never blocking a save)."""
        try:
            free = shutil.disk_usage(self.root if self.root.exists() else self.data_dir).free
            if free - size < self.policy.free_disk_floor_bytes:
                self._warn_once("disk", "learning archive: under %d bytes free on the disk; nothing is archived until there is "
                                "room (the save is never blocked)", self.policy.free_disk_floor_bytes)
                return False
        except OSError:
            return True
        return True

    # ------------------------------------------------------------------ the source of each tracked name
    def _read_source(self, tracked: Tracked) -> bytes | None:
        """The bytes to archive for ``tracked`` now, or ``None`` when there is nothing to archive."""
        path = self.path_of(tracked)
        try:
            st = path.stat()
        except OSError:
            return None
        if tracked.kind == "sqlite":
            if st.st_size == 0:
                return None
            return _sqlite_snapshot(path)
        data = path.read_bytes()
        if tracked.gzip_copy:
            if data and not data.endswith(b"\n"):
                data = data[:data.rfind(b"\n") + 1]            # a torn last line is dropped, never copied
            buf = io.BytesIO()
            with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as gz:
                gz.write(data)
            return buf.getvalue()
        return data

    def capture_file(self, tracked: Tracked, *, reason: str, now: dt.datetime | None = None) -> CaptureResult:
        """Read ``tracked`` from the data folder and capture it. The disk floor and the size cap are looked at BEFORE the file is read and
        compressed (a 28 MB journal is not gzipped every cycle while the disk is low). Never raises."""
        path = self.path_of(tracked)
        mode: int | None = None
        try:
            st = path.stat()
            mode = st.st_mode
            if st.st_size > 0 and not self._room_for(st.st_size):
                return CaptureResult(tracked.name, "skipped", detail="the free-disk floor or the size cap")
            data = self._read_source(tracked)
        except FileNotFoundError:
            return CaptureResult(tracked.name, "skipped", detail="absent or empty")
        except Exception as exc:
            self._warn_once(f"read-{tracked.name}", "learning archive: could not read %s (%s: %s)", tracked.name,
                            type(exc).__name__, exc)
            return CaptureResult(tracked.name, "error", detail=f"{type(exc).__name__}: {exc}")
        if data is None:
            return CaptureResult(tracked.name, "skipped", detail="absent or empty")
        return self.capture(tracked, data, reason=reason, now=now, mode=mode)

    # ------------------------------------------------------------------ sweeps
    def sweep(self, now: dt.datetime | None = None, *, reason: str = "sweep", budget_s: float | None = None,
              include_daily: bool = False) -> SweepResult:
        """Look at every per-cycle name: ``stat``, a checksum only when (mtime, size) moved, a new version only when the
        content differs from the newest one. Two writes inside one cycle give one version (the later). Never raises."""
        result = SweepResult()
        try:
            at = self._aware(now, self._clock())
            self.last_sweep_at = at
            deadline = None if budget_s is None else time.monotonic() + budget_s
            names = self._swept() + (self._daily() if include_daily else [])
            for tracked in names:
                if deadline is not None and time.monotonic() > deadline:
                    result.out_of_time = True
                    break
                path = self.path_of(tracked)
                try:
                    st = path.stat()
                except OSError:
                    continue
                if tracked.cadence == "sweep" and st.st_size > MAX_SWEEP_FILE_BYTES:
                    continue
                if tracked.cadence == "sweep" and self._seen.get(tracked.name) == (st.st_mtime_ns, st.st_size):
                    result.unchanged.append(tracked.name)
                    continue
                got = self.capture_file(tracked, reason=reason, now=at)
                if got.status == "written":
                    result.written.append(tracked.name)
                elif got.status == "unchanged":
                    result.unchanged.append(tracked.name)
                elif got.status == "quarantined":
                    result.quarantined.append(tracked.name)
                elif got.status == "error":
                    result.errors.append(f"{tracked.name}: {got.detail}")
                    continue
                elif got.status == "skipped" and got.detail.startswith("another writer"):
                    result.skipped = got.detail
                    break
                if got.status in ("written", "unchanged", "quarantined") and tracked.cadence == "sweep":
                    self._seen[tracked.name] = (st.st_mtime_ns, st.st_size)
        except Exception as exc:
            self._warn_once("sweep", "learning archive: the sweep failed (%s: %s); the cycle is not affected",
                            type(exc).__name__, exc)
            result.errors.append(f"{type(exc).__name__}: {exc}")
        return result

    def daily_set(self, now: dt.datetime | None = None) -> SweepResult:
        """Once per Eastern date from :data:`DAILY_SET_FROM_ET` (trading day or not): the lab journal as ``.jsonl.gz``, the
        SQLite files through the backup API. Then the day's retention. Never raises."""
        result = SweepResult()
        try:
            at = self._aware(now, self._clock())
            local = at.astimezone(ET)
            if local.time() < DAILY_SET_FROM_ET:
                result.skipped = "before the daily-set time"
                return result
            key = market_date(at).isoformat()
            self._load_manifest()
            done = self._daily_done.setdefault(key, set())
            mono = time.monotonic()
            todo = [t for t in self._daily() if t.name not in done
                    and mono - self._daily_failed.get((key, t.name), -DAILY_RETRY_S) >= DAILY_RETRY_S]
            if todo:
                for tracked in todo:
                    if tracked.gzip_copy and self._bytes >= self.policy.size_cap_bytes:
                        self._warn_once("cap", "learning archive: the archive holds %d bytes (cap %d); lab-journal copies are "
                                        "stopped first", self._bytes, self.policy.size_cap_bytes)
                        done.add(tracked.name)
                        continue
                    got = self.capture_file(tracked, reason="daily", now=at)
                    if got.status in ("written", "unchanged"):
                        done.add(tracked.name)
                        (result.written if got.status == "written" else result.unchanged).append(tracked.name)
                    elif got.status == "skipped" and got.detail == "absent or empty":
                        done.add(tracked.name)
                    elif got.status == "quarantined":
                        done.add(tracked.name)
                        result.quarantined.append(tracked.name)
                    elif got.status == "skipped" and got.detail.startswith("another writer"):
                        result.skipped = got.detail
                        return result
                    else:
                        result.errors.append(f"{tracked.name}: {got.detail}")
                        self._daily_failed[(key, tracked.name)] = mono       # one more try in DAILY_RETRY_S, not at every cycle
                if all(t.name in done for t in self._daily()):
                    with self._exclusive() as got_lock:
                        if got_lock:
                            self._append({"kind": "daily_set", "market_date": key, "captured_at": at.isoformat(),
                                          "names": sorted(done)})
            if self._prune_done_for != key:
                self._prune_done_for = key
                self.prune(at, apply=True)
        except Exception as exc:
            self._warn_once("daily", "learning archive: the daily set failed (%s: %s); the cycle is not affected",
                            type(exc).__name__, exc)
            result.errors.append(f"{type(exc).__name__}: {exc}")
        return result

    # ------------------------------------------------------------------ orphans
    def _adopt_orphans(self) -> None:
        """A crash between the version file and its manifest line leaves a file the manifest does not name. Its name carries
        the checksum, so it is adopted (checked, flagged and written to the manifest) once per process."""
        if self._orphans_done:
            return
        self._orphans_done = True
        try:
            self._load_manifest()
            known = {(n, str(v.get("file"))) for n, lines in self._versions.items() for v in lines}
            vroot = self.root / "versions"
            if not vroot.is_dir():
                return
            for folder in sorted(vroot.iterdir()):
                if not folder.is_dir():
                    continue
                # the name of a folder is the tracked name with `/` turned into `__`; a deleted rule file has no working file to list
                tracked = self.tracked(folder.name.replace("__", "/")) or self._by_name.get(folder.name)
                if tracked is None:
                    continue
                for stale in folder.glob(".*.tmp"):
                    with contextlib.suppress(OSError):
                        stale.unlink()
                for file in sorted(folder.iterdir()):
                    if file.name.startswith(".") or (tracked.name, file.name) in known:
                        continue
                    m = re.match(r"^(\d{8}T\d{12}Z)-([0-9a-f]{20})", file.name)
                    if not m:
                        continue
                    data = file.read_bytes()
                    sha = self._sha(data)
                    if not sha.startswith(m.group(2)):
                        continue
                    parsed, summary, _ = self._check(tracked, data)
                    if not parsed:
                        continue
                    stamp = dt.datetime.strptime(m.group(1), _STAMP).replace(tzinfo=_UTC)
                    self._lock_version_file(file)
                    line: dict[str, Any] = {"kind": "adopted", "name": tracked.name, "file": file.name, "sha256": sha,
                                            "bytes": len(data), "captured_at": stamp.isoformat(),
                                            "market_date": market_date(stamp).isoformat(), "reason": "adopted",
                                            "parsed": True}
                    if summary is not None:
                        line["summary"] = summary
                    self._append(line)
        except Exception as exc:
            self._warn_once("orphans", "learning archive: orphan versions could not be adopted (%s: %s)", type(exc).__name__, exc)

    # ------------------------------------------------------------------ picking a version
    def _verify_version(self, tracked: Tracked, line: dict, *, quarantine: bool = False) -> tuple[bytes | None, str]:
        """The bytes of one version when its file is there, its checksum matches and it parses; else (None, why)."""
        path = self._version_path(tracked.name, str(line.get("file")), quarantine=quarantine)
        try:
            data = path.read_bytes()
        except OSError as exc:
            return None, f"the file cannot be read ({exc.__class__.__name__})"
        if self._sha(data) != line.get("sha256"):
            return None, "the checksum does not match: the file was changed after it was written"
        parsed, _summary, why = self._check(tracked, data)
        if not parsed:
            return None, f"it does not parse ({why})"
        return data, ""

    def _pick_good(self, tracked: Tracked, *, honour_forget: bool = True) -> tuple[dict | None, bytes | None, int]:
        """The newest version that passes every check, with its bytes, and how many NEWER versions failed (R5)."""
        forget = self._forget_seq.get(tracked.name, 0) if honour_forget else 0
        skipped = 0
        for line in reversed(self._good_versions(tracked.name)):
            if int(line.get("seq") or 0) < forget:
                break
            data, _why = self._verify_version(tracked, line)
            if data is not None:
                return line, data, skipped
            skipped += 1
        return None, None, skipped

    # ------------------------------------------------------------------ restore at boot
    def restore_missing(self, ledger_witness: Callable[[], tuple[int, list[str]]] | None = None, *,
                        now: dt.datetime | None = None, plan_only: bool = False) -> RestoreReport:
        """Before any loader reads a file (``build()``, the instance lock already held): put back what is missing. Rules R1
        to R7 of the research brief; see the CLAUDE.md entry. Never raises. ``plan_only`` reports and writes nothing.

        ``ledger_witness`` is a callable that returns (fills, strategies) of the real fills the ledger holds, given by the
        caller (this module reads no ledger). R4 uses it when ``lessons.json``, its backup and the archive are all missing.
        """
        report = RestoreReport()
        lessons_judged = False
        try:
            at = self._aware(now, self._clock())
            self._load_manifest()
            if not plan_only and (self.root / "versions").is_dir():
                # Adopt a version file the manifest does not name (a lost manifest, a crash between the file and its line) BEFORE the
                # restore looks at the archive. Only when the archive folder exists: a boot with no archive makes no folder here.
                with self._exclusive() as got:
                    if got:
                        self._adopt_orphans()
            self._older_restore_note(report, plan_only=plan_only)
            self._restore_lessons(report, ledger_witness, at, plan_only)
            lessons_judged = True
            for tracked in [*self._tracked, *self._folder_names_in_manifest()]:
                if tracked.name == LESSONS or tracked.restore != "missing":
                    continue
                path = self.path_of(tracked)
                if path.exists() or not self._good_versions(tracked.name):
                    continue
                line, data, skipped = self._pick_good(tracked)
                if line is None or data is None:
                    if self._forget_seq.get(tracked.name) is None:
                        report.items.append(RestoreItem(tracked.name, "no_good_version",
                                                        "the working file is missing and no archived version passes its checks"))
                    continue
                item = self._restored_item(tracked, line, at, "would_restore" if plan_only else "restored")
                if not plan_only:
                    with self._exclusive() as got:
                        if not got:
                            continue
                        self._put_back(tracked, path, data, line, at, by="boot", older=skipped > 0)
                report.items.append(item)
        except Exception as exc:
            report.errors.append(f"{type(exc).__name__}: {exc}")
            self._warn_once("restore", "learning archive: the boot restore failed (%s: %s); the bot boots as before",
                            type(exc).__name__, exc)
            # Fix round 2 (VERIFY-1, V-2): a restore that raised BEFORE it judged lessons.json, while that file is not usable, cannot tell a
            # first start from a lost record: fail closed, as R4 does when the ledger cannot be asked.
            if not lessons_judged and _classify_lessons(self._lessons_path)[0] != "valid":
                cause = (f"the boot restore failed before it judged lessons.json ({type(exc).__name__}: {exc}) and the working file is "
                         f"missing or damaged: a first start and a lost record cannot be told apart")
                report.lock_cause = report.lock_cause or cause
                report.items.append(RestoreItem(LESSONS, "restore_failed", cause))
        return report

    def _count_floor(self, name: str) -> int | None:
        """The resolved-lesson count below which a ``lessons.json`` is an anomaly (a capture) or short (R7): the count of the newest good
        version. The floor RESTARTS at a restore of an older version (by command, or at a boot because a newer one failed its checks: the
        restored count is what the bot holds now) and at a ``forget`` (a deliberate shorter file). Without it every later save was
        quarantined and R7 fired at every boot until the count caught up. Versions captured before the restart stay in the archive, good,
        for the restore command. After a restart with nothing captured yet, the floor is the restored version's own count."""
        line = self._floor_line(name)
        return _newest_count([line]) if line is not None else None

    def _floor_line(self, name: str) -> dict | None:
        """The version line whose resolved count is :meth:`_count_floor` (its summary also holds the judged marks the archive holds)."""
        good = self._good_versions(name)
        last = next((r for r in reversed(self._restores) if r.get("name") == name
                     and (r.get("by") == "command" or r.get("older_than_newest") is True)), None)
        last_seq = int(last.get("seq") or 0) if last else 0
        forget_seq = self._forget_seq.get(name, 0)
        base = max(last_seq, forget_seq)
        if base == 0:
            return _newest_counted(good)
        since = [v for v in good if int(v.get("seq") or 0) > base]
        if since:
            return _newest_counted(since)
        if last is not None and last_seq >= forget_seq:
            return _newest_counted([v for v in good if str(v.get("file")) == str(last.get("file"))])
        return None

    def _folder_names_in_manifest(self) -> list[Tracked]:
        out: list[Tracked] = []
        for name in sorted(self._versions):
            if name not in self._by_name:
                found = self.tracked(name)
                if found is not None:
                    out.append(found)
        return out

    def _restored_item(self, tracked: Tracked, line: dict, at: dt.datetime, action: str) -> RestoreItem:
        captured = str(line.get("captured_at"))
        try:
            age = (at - dt.datetime.fromisoformat(captured)).total_seconds()
        except ValueError:
            age = None
        resolved = (line.get("summary") or {}).get("resolved")
        return RestoreItem(tracked.name, action, version_file=str(line.get("file")), captured_at=captured, age_s=age,
                           resolved=resolved if isinstance(resolved, int) else None)

    def _put_back(self, tracked: Tracked, path: Path, data: bytes, line: dict, at: dt.datetime, *, by: str,
                  older: bool) -> None:
        body = gzip.decompress(data) if tracked.gzip_copy else data
        _write_working_file(path, body, mode=_restore_mode(tracked.name, line.get("mode")))
        self._append({"kind": "restore", "name": tracked.name, "file": line.get("file"), "sha256": line.get("sha256"),
                      "captured_at_of_version": line.get("captured_at"), "restored_at": at.isoformat(),
                      "market_date": market_date(at).isoformat(), "by": by, "older_than_newest": older,
                      "version_seq": line.get("seq")})
        self._seen.pop(tracked.name, None)

    def _older_restore_note(self, report: RestoreReport, *, plan_only: bool) -> None:
        """A restore BY COMMAND of an older ``lessons.json`` version may have no drive mark: the next boot flags the lock once."""
        for rec in reversed(self._restores):
            if rec.get("name") != LESSONS or rec.get("by") != "command":
                continue
            seq = rec.get("seq")
            if rec.get("older_than_newest") is True and isinstance(seq, int) and seq not in self._noted:
                cause = (f"lessons.json was restored by command from the version of {rec.get('captured_at_of_version')}, which is "
                         f"not the newest good version: judged marks may be missing")
                report.lock_cause = report.lock_cause or cause
                report.items.append(RestoreItem(LESSONS, "older_restore_noted", cause, version_file=str(rec.get("file"))))
                if not plan_only:
                    with self._exclusive() as got:
                        if got:
                            self._append({"kind": "restore_noted", "name": LESSONS, "restore_seq": seq})
            break

    def _restore_lessons(self, report: RestoreReport, ledger_witness: Callable[[], tuple[int, list[str]]] | None,
                         at: dt.datetime, plan_only: bool) -> None:
        tracked = self._by_name[LESSONS]
        path = self.path_of(tracked)
        bak = path.with_name(path.name + ".bak")
        state, working, count = _classify_lessons(path)
        line, data, skipped = self._pick_good(tracked)
        newest_count = self._count_floor(LESSONS)
        if state == "valid":
            if line is not None and newest_count is not None and count is not None and count < newest_count:
                detail = (f"lessons.json holds {count} resolved lessons and the newest good archived version holds "
                          f"{newest_count}: it is shorter than the archive")
                if not self.policy.restore_parseable_automatically or plan_only:
                    report.lock_cause = report.lock_cause or (
                        f"{detail}; it was NOT overwritten (the restore command decides)")
                    report.items.append(RestoreItem(LESSONS, "behind_archive", detail, version_file=str(line.get("file"))))
                    return
                self._quarantine_working(tracked, working, at, "shorter_than_archive", detail)
                self._restore_from(report, tracked, path, line, data, skipped, at, plan_only, replaced=True)
            return
        if state == "unreadable" and working is not None and not plan_only:
            with self._exclusive() as got:
                if got:
                    self._quarantine_working(tracked, working, at, "damaged_working_file", "lessons.json did not parse")
            report.items.append(RestoreItem(LESSONS, "quarantined_damaged",
                                            "the damaged working file was kept in the locked quarantine before anything changed"))
        bak_state, bak_raw, bak_count = _classify_lessons(bak)
        bak_ok = bak_state == "valid"
        if line is None or data is None:
            self._no_good_lessons(report, state, bak, bak_ok, ledger_witness, plan_only)
            return
        if bak_ok:
            try:
                newer = bak.stat().st_mtime > dt.datetime.fromisoformat(str(line["captured_at"])).timestamp()
            except (OSError, ValueError):
                newer = False
            if newer:
                short = self._bak_short_of_archive(bak_raw, bak_count, newest_count)
                if short is None:
                    report.items.append(RestoreItem(
                        LESSONS, "left_to_bak", "lessons.json.bak parses and is newer than the newest archived version: "
                        "LearningLoop.load reads it", version_file=str(line.get("file"))))
                    return
                # Fix round 2 (VERIFY-1, V-1): a backup shorter than the archive, or without a mark the archive holds, is the wrong write the
                # archive exists for (a hand copy put in place, or a shrunk save that `_keep_previous` made the backup). It is not trusted: the
                # newest good version is put back in front of it (`load` reads lessons.json first), the backup is kept in the quarantine
                # before the next save overwrites it, and the lock is flagged, as R7 flags a short working file.
                detail = f"{short}; the newest good archived version is restored in front of it and the backup is not read"
                report.lock_cause = report.lock_cause or detail
                report.items.append(RestoreItem(LESSONS, "bak_behind_archive", detail, version_file=str(line.get("file"))))
                if not plan_only and bak_raw is not None:
                    self._quarantine_working(tracked, bak_raw, at, "bak_shorter_than_archive", short)
                self._restore_from(report, tracked, path, line, data, skipped, at, plan_only, replaced=False)
                return
        self._restore_from(report, tracked, path, line, data, skipped, at, plan_only, replaced=False)

    def _bak_short_of_archive(self, raw: bytes | None, count: int | None, floor: int | None) -> str | None:
        """Why a ``lessons.json.bak`` newer than the archive must not be trusted: fewer resolved lessons than the archive's floor (the
        rule R7 applies to the working file), or no judged mark for a path whose mark the archive holds. ``None`` when it is not short."""
        if floor is not None and count is not None and count < floor:
            return (f"lessons.json.bak holds {count} resolved lessons and the newest good archived version holds {floor}: it is "
                    f"shorter than the archive")
        floor_line = self._floor_line(LESSONS)
        held = _marks_of((floor_line or {}).get("summary"))
        if held and raw is not None:
            try:
                have = _marks_of(_lessons_summary(json.loads(raw)))
            except ValueError:
                have = set()
            missing = sorted(held - have)
            if missing:
                return (f"lessons.json.bak has no judged mark for {', '.join(missing)}, which the newest good archived version "
                        f"holds")
        return None

    def _quarantine_working(self, tracked: Tracked, working: bytes, at: dt.datetime, reason: str, why: str) -> None:
        with self._exclusive() as got:
            if got:
                self._quarantine(tracked, working, now=at, reason=reason, why=why)

    def _restore_from(self, report: RestoreReport, tracked: Tracked, path: Path, line: dict, data: bytes, skipped: int,
                      at: dt.datetime, plan_only: bool, *, replaced: bool) -> None:
        item = self._restored_item(tracked, line, at, "would_restore" if plan_only else "restored")
        if skipped:
            item.detail = (f"{skipped} newer archived version(s) failed their checks; this older one was restored, so judged "
                           f"marks may be missing")
            report.lock_cause = report.lock_cause or (
                f"lessons.json was restored from an older archived version ({line.get('captured_at')}), because {skipped} "
                f"newer one(s) failed their checks: judged marks may be missing")
        if not plan_only:
            with self._exclusive() as got:
                if not got:
                    return
                self._put_back(tracked, path, data, line, at, by="boot", older=skipped > 0)
            report.lessons_restored = True
            report.lessons_source = str(line.get("file"))
        hand = sorted(p.name for p in path.parent.glob(path.name + ".bak.*")) if path.parent.is_dir() else []
        if hand:
            item.detail = (item.detail + " " if item.detail else "") + (
                f"Older hand copies exist ({len(hand)}) and are not used: they predate the drive mark.")
        report.items.append(item)

    def _no_good_lessons(self, report: RestoreReport, state: str, bak: Path, bak_ok: bool,
                         ledger_witness: Callable[[], tuple[int, list[str]]] | None, plan_only: bool) -> None:
        good = self._good_versions(LESSONS)
        forget = self._forget_seq.get(LESSONS, 0)
        # Fix round 2 (VERIFY-1, V-4): versions set aside by `forget` did not fail their checks; only the versions after it count here.
        had_versions = any(int(v.get("seq") or 0) > forget for v in good)
        forgotten = bool(good) and not had_versions
        if had_versions and bak_ok:
            # the loader reads the good backup, but an archive that went bad must not be silent (`verify` finds it; nothing runs it)
            detail = "every archived version of lessons.json failed its checks; the backup parses, so the loader reads it"
            report.items.append(RestoreItem(LESSONS, "archive_unusable", detail))
            return
        if bak_ok:
            return                                   # LearningLoop.load reads the backup
        if had_versions:
            cause = "every archived version of lessons.json failed its checks, and the working file and its backup are unusable"
            report.lock_cause = report.lock_cause or cause
            report.items.append(RestoreItem(LESSONS, "no_good_version", cause))
            return
        if forgotten:
            when = next((str(r.get("forgotten_at")) for r in reversed(self._records or [])
                         if r.get("kind") == "forget" and r.get("name") == LESSONS), "?")
            cause = (f"lessons.json and its backup are missing or unusable, and every archived version of it was set aside on purpose "
                     f"by `forget` ({when}); they are not damaged, and nothing is restored: the judged marks are not on disk, so the "
                     f"lock is held")
            report.lock_cause = report.lock_cause or cause
            report.items.append(RestoreItem(LESSONS, "forgotten", cause))
            return
        if state == "unreadable" or bak.exists():
            return                                   # the loop's own damage rule flags a file that exists and cannot be read
        # nothing anywhere: a first start, or a lost record? Only the ledger can tell (R4)
        fills, names = 0, []
        unreadable: str | None = None
        if ledger_witness is not None:
            try:
                fills, names = ledger_witness()
            except Exception as exc:
                unreadable = f"{type(exc).__name__}: {exc}"
        hand = sorted(p.name for p in self._lessons_path.parent.glob(LESSONS + ".bak.*")) if self._lessons_path.parent.is_dir() else []
        if unreadable is not None:
            # Fail closed (section 2, W3-DRIVELOCK): a ledger that cannot answer cannot tell a first start from a lost record, and the
            # open answer hands the drive its prior back. The cost of the closed answer is a held shadow strategy.
            log.error("learning archive: the ledger could not be asked whether this is a first start (%s)%s", unreadable,
                      "; the drive is held" if self.policy.ledger_witness_fails_closed else "; Q3 is off, so it is read as a first start")
            if self.policy.ledger_witness_fails_closed:
                cause = (f"lessons.json, its backup and the archive are all missing, and the ledger could not be asked whether this is "
                         f"a first start ({unreadable}): a first start and a lost record cannot be told apart")
                report.lock_cause = report.lock_cause or cause
                report.items.append(RestoreItem(LESSONS, "ledger_unreadable", cause))
                return
        if fills > 0:
            who = ", ".join(sorted(names)[:5]) or "unknown strategies"
            detail = (f"lessons.json, its backup and the archive are all missing, but the ledger holds {fills} real fill(s) of "
                      f"{len(names)} strategies ({who}): this is not a first start"
                      + (f"; {len(hand)} older hand copies exist and are not used" if hand else ""))
            if self.policy.ledger_witness_fails_closed:
                report.lock_cause = report.lock_cause or detail
            report.items.append(RestoreItem(LESSONS, "ledger_witness", detail))
            return
        report.first_start = True
        report.items.append(RestoreItem(LESSONS, "first_start", "first start: no lessons, no backup and no archive"
                                        + (f" ({len(hand)} older hand copies exist and are not used)" if hand else "")))

    # ------------------------------------------------------------------ retention
    def prune(self, now: dt.datetime | None = None, *, apply: bool = True) -> dict[str, list[str]]:
        """Remove the oldest versions beyond the retention rules (Q2), clearing the flag first. Never below the newest
        :attr:`ArchivePolicy.retain_newest` good versions of a name, never the version a restore named, never while the newest
        version of a name fails its check. Returns {name: [removed files]}. Never raises."""
        removed: dict[str, list[str]] = {}
        try:
            at = self._aware(now, self._clock())
            self._load_manifest()
            with self._exclusive() as got:
                if not got:
                    return removed
                for name in sorted(self._versions):
                    tracked = self.tracked(name)
                    if tracked is None:
                        continue
                    good = self._good_versions(name)
                    drop = self._drop_list(tracked, good, at)
                    if not drop:
                        continue
                    newest = good[-1] if good else None
                    if newest is not None and self._verify_version(tracked, newest)[0] is None:
                        self._warn_once(f"prune-{name}", "learning archive: the newest version of %s fails its check, so "
                                        "nothing of it is pruned", name)
                        continue
                    for line in drop:
                        if apply:
                            try:
                                self._remove_version(tracked, line, reason="retention")
                            except Exception as exc:
                                # a file whose flag cannot be cleared (written by sudo, a system flag) stays; the rest of the pass goes on
                                self._warn_once(f"prune-stuck-{name}", "learning archive: %s/%s could not be removed (%s: %s); it stays "
                                                "and the retention goes on", name, line.get("file"), type(exc).__name__, exc)
                                continue
                        removed.setdefault(name, []).append(str(line.get("file")))
                for name in sorted(self._quarantined):
                    tracked = self.tracked(name)
                    live = self._live_quarantine(name)
                    extra = live[:max(0, len(live) - self.policy.retain_newest)]
                    if tracked is None or not extra:
                        continue
                    for line in extra:
                        if apply:
                            try:
                                self._remove_version(tracked, line, reason="retention", quarantine=True)
                            except Exception as exc:
                                self._warn_once(f"prune-stuck-q-{name}", "learning archive: a quarantine file of %s could not be removed "
                                                "(%s: %s); it stays", name, type(exc).__name__, exc)
                                continue
                        removed.setdefault(name, []).append("quarantine/" + str(line.get("file")))
        except Exception as exc:
            self._warn_once("prune", "learning archive: the retention step failed (%s: %s)", type(exc).__name__, exc)
        return removed

    def _drop_list(self, tracked: Tracked, good: list[dict], at: dt.datetime) -> list[dict]:
        newest = self.policy.retain_newest if tracked.cadence == "sweep" else self.policy.retain_daily_copies
        if len(good) <= newest:
            return []
        keep: set[str] = {str(v.get("file")) for v in good[-newest:]}
        for rec in self._restores:
            if rec.get("name") == tracked.name:
                keep.add(str(rec.get("file")))
        if tracked.cadence == "sweep":
            today = market_date(at)
            recent_cut = (today - dt.timedelta(days=self.policy.retain_recent_days)).isoformat()
            daily_cut = (today - dt.timedelta(days=self.policy.retain_daily_keep_days)).isoformat()
            last_of_day: dict[str, dict] = {}
            for v in good:
                day = str(v.get("market_date"))
                if day >= recent_cut:
                    keep.add(str(v.get("file")))
                if day >= daily_cut:
                    last_of_day[day] = v                      # good is oldest first: the last one wins
            keep.update(str(v.get("file")) for v in last_of_day.values())
        return [v for v in good if str(v.get("file")) not in keep]

    def _remove_version(self, tracked: Tracked, line: dict, *, reason: str, quarantine: bool = False) -> None:
        path = self._version_path(tracked.name, str(line.get("file")), quarantine=quarantine)
        if not _clear_user_flags(path):
            raise PermissionError(f"the immutable flag of {path.name} could not be cleared")
        with contextlib.suppress(FileNotFoundError):
            os.chmod(path, 0o600)
            path.unlink()
        self._append({"kind": "prune", "name": tracked.name, "file": line.get("file"), "sha256": line.get("sha256"),
                      "bytes": line.get("bytes"), "reason": reason, "of": "quarantine" if quarantine else "version"})

    # ------------------------------------------------------------------ reading it back
    def versions(self, name: str) -> list[dict]:
        """The good version lines of ``name``, oldest first (a copy)."""
        return [dict(v) for v in self._good_versions(name)]

    def archived_names(self) -> list[str]:
        """Every name that has at least one good version, sorted."""
        self._load_manifest()
        return sorted(n for n in self._versions if self._good_versions(n))

    def status(self, now: dt.datetime | None = None) -> dict[str, Any]:
        """A small dict for the boot line, ``/api/resilience`` and the CLI. Reads the in-memory manifest; opens no data file.
        The dashboard thread calls it while the trading thread may be writing: it waits at most 0.2 s for the writer and
        otherwise answers with the last reading, marked ``busy``."""
        if not self._rlock.acquire(timeout=0.2):
            last = self._last_status
            return {**last, "busy": True} if last else {"enabled": True, "busy": True}
        try:
            out = self._status_locked(now)
            self._last_status = out
            return out
        finally:
            self._rlock.release()

    def _status_locked(self, now: dt.datetime | None) -> dict[str, Any]:
        try:
            at = self._aware(now, self._clock())
            self._load_manifest()
            names = sorted({n for n in self._versions if self._good_versions(n)})
            count = sum(len(self._good_versions(n)) for n in names)
            newest_at: dt.datetime | None = None
            reason: str | None = None
            good = self._good_versions(LESSONS)
            if good:
                with contextlib.suppress(ValueError):
                    newest_at = dt.datetime.fromisoformat(str(good[-1].get("captured_at")))
                reason = good[-1].get("reason")
            working_mtime: dt.datetime | None = None
            with contextlib.suppress(OSError):
                working_mtime = dt.datetime.fromtimestamp(self._lessons_path.stat().st_mtime, _UTC)
            # Stale: the working file was written after the last instant the archive CONFIRMED it (a new version, or a save or a sweep that
            # found the same bytes). The newest version's stamp alone said STALE after every quiet restart and every weekend.
            basis = max([x for x in (newest_at, self._confirmed.get(LESSONS)) if x is not None], default=None)
            stale = bool(basis is not None and working_mtime is not None
                         and (working_mtime - basis).total_seconds() > STALE_AFTER_S)
            last = self._restores[-1] if self._restores else None
            return {
                "enabled": True, "path": str(self.root), "names": len(names), "versions": count,
                "bytes": max(0, self._bytes), "quarantined": sum(len(self._live_quarantine(n)) for n in self._quarantined),
                "newest_lessons_at": newest_at.isoformat() if newest_at else None,
                # a negative age means the clock moved: unknown is not zero
                "newest_lessons_age_s": ((at - newest_at).total_seconds()
                                         if newest_at and at >= newest_at else None),
                "newest_lessons_reason": reason,
                "stale": stale,
                "locked": self._lock_mode(),
                "last_restore": ({"name": last.get("name"), "file": last.get("file"), "at": last.get("restored_at"),
                                  "by": last.get("by")} if last else None),
                "off_machine": self.policy.off_machine, "last_error": self.last_error,
                "broken": self._broken,
            }
        except Exception as exc:
            return {"enabled": False, "error": f"{type(exc).__name__}: {exc}"}

    def _lock_mode(self) -> str:
        if not self.policy.lock_with_immutable_flag:
            return "mode 0444 only (the flag is switched off)"
        try:
            if self._flags_enabled() is not True:
                return "mode 0444 only (a dry run sets no flags)"
        except Exception:
            return "mode 0444 only"
        return "uchg" if _flags_supported() else "mode 0444 only (no file flags here)"

    def verify(self, *, check_flags: bool = False) -> dict[str, Any]:
        """Check every version: file present, checksum, parse; the manifest's ``seq`` without a gap. With ``check_flags`` also that
        each version carries the immutable flag (only an archive written while ``dry_run`` was false has them). Read only.
        Returns {problems: [...], versions: n, retired: {name: versions held}}: the retired names of
        :data:`RETIRED_NAMES` are listed apart, never as a problem, and are not counted in ``versions``."""
        problems: list[str] = []
        retired: dict[str, int] = {}
        self._load_manifest(force=True)
        seqs = [r.get("seq") for r in (self._records or []) if isinstance(r.get("seq"), int)]
        if seqs != list(range(1, len(seqs) + 1)):
            problems.append("the manifest's seq numbers have a gap or a repeat")
        count = 0
        for name in sorted(self._versions):
            tracked = self.tracked(name)
            if tracked is None:
                if name in RETIRED_NAMES:
                    # D12 (25 Nov 2026): the removed sidecar's names. Their locked versions stay as history; they are
                    # reported apart and are not a problem. (They were: the command exited 1 for ever.)
                    held = len(self._good_versions(name))
                    if held:
                        retired[name] = held
                    continue
                problems.append(f"{name}: not on the allow-list")
                continue
            for line in self._good_versions(name):
                count += 1
                _data, why = self._verify_version(tracked, line)
                if why:
                    problems.append(f"{name}/{line.get('file')}: {why}")
                elif check_flags and _flags_supported() \
                        and not _user_flags_of(self._version_path(name, str(line.get("file")))) & stat.UF_IMMUTABLE:
                    problems.append(f"{name}/{line.get('file')}: the immutable flag is not set")
        return {"problems": problems, "versions": count, "retired": retired}

    # ------------------------------------------------------------------ the operator's commands
    def restore_version(self, name: str, version: str | None = None, *, apply: bool = False,
                        now: dt.datetime | None = None) -> dict[str, Any]:
        """The restore command: copy a chosen version (the newest good one by default) over the working file. The copy it
        replaces is archived first (quarantine, ``replaced_by_restore``). Dry run unless ``apply``. Returns a report dict."""
        at = self._aware(now, self._clock())
        tracked = self.tracked(name)
        if tracked is None:
            if name in RETIRED_NAMES:
                return {"ok": False, "message": f"{name} is a retired name (the removed model sidecar's): its versions stay as "
                        "history and nothing writes it back"}
            return {"ok": False, "message": f"{name} is not on the archive's allow-list"}
        self._load_manifest(force=True)
        good = self._good_versions(name)
        if not good:
            return {"ok": False, "message": f"the archive holds no version of {name}"}
        if version is None:
            line, data, _skipped = self._pick_good(tracked, honour_forget=False)
            if line is None or data is None:
                return {"ok": False, "message": f"no archived version of {name} passes its checks"}
        else:
            matches = [v for v in good if str(v.get("file")) == version or str(v.get("file")).startswith(version)]
            if len(matches) != 1:
                return {"ok": False, "message": f"{version!r} names {len(matches)} versions of {name}; give the whole file name"}
            line = matches[0]
            data, why = self._verify_version(tracked, line)
            if data is None:
                return {"ok": False, "message": f"that version fails its checks: {why}"}
        older = line is not good[-1] and str(line.get("file")) != str(good[-1].get("file"))
        path = self.path_of(tracked)
        body = gzip.decompress(data) if tracked.gzip_copy else data
        same = path.exists() and path.read_bytes() == body
        message = (f"{'would restore' if not apply else 'restored'} {name} from {line.get('file')} (captured "
                   f"{line.get('captured_at')}, {line.get('bytes')} bytes)"
                   + ("; it is NOT the newest good version, so the next boot flags the drive lock" if older else "")
                   + ("; the working file already holds these bytes" if same else ""))
        report = {"ok": True, "applied": False, "message": message, "file": line.get("file"), "older": older, "same": same}
        if not apply:
            return report
        with self._exclusive() as got:
            if not got:
                return {"ok": False, "message": "the archive is held by another writer; nothing was changed"}
            if path.exists() and not same:
                self._quarantine(tracked, path.read_bytes(), now=at, reason="replaced_by_restore",
                                 why="replaced by the restore command")
            if tracked.kind == "sqlite":
                for suffix in ("-wal", "-shm"):
                    side = path.with_name(path.name + suffix)
                    if side.exists():
                        side.rename(path.with_name(path.name + suffix + ".before-restore-" + at.strftime("%Y%m%dT%H%M%S")))
            self._put_back(tracked, path, data, line, at, by="command", older=older)
        report["applied"] = True
        return report

    def forget(self, name: str, *, apply: bool = False) -> dict[str, Any]:
        """Tell the boot restore to ignore the versions of ``name`` captured so far (so a deliberate deletion stays deleted).
        A newer version, captured after this line, is restorable again."""
        tracked = self.tracked(name)
        retired = tracked is None and name in RETIRED_NAMES
        if tracked is None and not retired:
            return {"ok": False, "message": f"{name} is not on the archive's allow-list"}
        if not apply:
            if retired:
                return {"ok": True, "applied": False, "message": f"{name} is a retired name (the removed model sidecar's): "
                        "nothing restores it, so this would only record that you set its versions aside"}
            return {"ok": True, "applied": False, "message": f"would stop the boot from restoring {name} from the versions held now"}
        with self._exclusive() as got:
            if not got:
                return {"ok": False, "message": "the archive is held by another writer; nothing was changed"}
            self._append({"kind": "forget", "name": name, "forgotten_at": self._clock().isoformat()})
        if retired:
            return {"ok": True, "applied": True, "message": f"{name} is a retired name: nothing restores it, and the line that records "
                    "your decision is in the manifest. Its locked versions are untouched"}
        return {"ok": True, "applied": True, "message": f"the boot will not restore {name} from versions captured before now"}

    def set_locks(self, *, lock: bool) -> int:
        """``lock``: set the flags on every version, quarantine file and the manifest. ``unlock``: clear them (so the owner can
        delete the folder). Returns the number of files changed."""
        changed = 0
        files = [p for sub in ("versions", "quarantine") for p in (self.root / sub).rglob("*") if p.is_file()]
        for path in files:
            if lock:
                self._lock_version_file(path)
            else:
                _clear_user_flags(path)
            changed += 1
        if self.manifest_path.exists():
            if lock:
                self._lock_version_file(self.manifest_path, append_only=True)
            else:
                _clear_user_flags(self.manifest_path)
            changed += 1
        return changed


# --------------------------------------------------------------------------- module helpers
def _lessons_summary(obj: Mapping[str, Any]) -> dict[str, Any]:
    resolved, pending = obj.get("resolved"), obj.get("pending")
    out: dict[str, Any] = {"resolved": len(resolved) if isinstance(resolved, list) else 0,
                           "pending": len(pending) if isinstance(pending, list) else 0}
    cal = obj.get("calibration")
    marks = cal.get("judged_at_floor") if isinstance(cal, Mapping) else None
    if isinstance(marks, Mapping):
        judged: dict[str, Any] = {}
        for path, row in marks.items():
            if isinstance(row, Mapping):
                judged[str(path)] = {"n": row.get("n"), "wins": row.get("wins"), "floor": row.get("floor")}
        if judged:
            out["judged_at_floor"] = judged
    return out


def _newest_counted(good: list[dict]) -> dict | None:
    """The newest line of ``good`` whose summary holds a resolved count."""
    for line in reversed(good):
        summary = line.get("summary")
        if isinstance(summary, Mapping) and isinstance(summary.get("resolved"), int):
            return line
    return None


def _newest_count(good: list[dict]) -> int | None:
    line = _newest_counted(good)
    return int(line["summary"]["resolved"]) if line is not None else None


def _marks_of(summary: object) -> set[str]:
    """The paths that carry a judged mark (``calibration.judged_at_floor``) in a lessons summary."""
    marks = summary.get("judged_at_floor") if isinstance(summary, Mapping) else None
    return {str(k) for k in marks} if isinstance(marks, Mapping) else set()


def _classify_lessons(path: Path) -> tuple[str, bytes | None, int | None]:
    """('missing' | 'valid' | 'unreadable', the bytes, the resolved count) of a lessons file."""
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return "missing", None, None
    except OSError:
        return "unreadable", None, None
    try:
        obj = json.loads(raw)
    except ValueError:
        return "unreadable", raw, None
    if not isinstance(obj, dict):
        return "unreadable", raw, None
    resolved = obj.get("resolved")
    return "valid", raw, len(resolved) if isinstance(resolved, list) else 0


def _restore_mode(name: str, recorded: object) -> int:
    """The mode a restored working file gets: its ORIGINAL mode (recorded at capture), so the nightly loop can append to a restored
    ``rules/registry_log.jsonl`` and a halt latch stays what the bot wrote. Only the write-once registered rules are 0444. A line with no
    recorded mode (a version captured before the mode was recorded) gets 0600; a recorded mode always keeps the owner's read and write bits."""
    if name.startswith("rules/registered/"):
        return 0o444
    try:
        recorded_bits = int(str(recorded), 8) & 0o777
    except (TypeError, ValueError):
        return 0o600
    return recorded_bits | 0o600


def _write_working_file(path: Path, body: bytes, *, mode: int = 0o600) -> None:
    """Temp file in the same folder, fsync, rename: whole file or old file, never a torn one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(body)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _sqlite_snapshot(path: Path) -> bytes | None:
    """A consistent copy of a SQLite file through the backup API, the source opened ``mode=ro`` and ``query_only``; the
    copy is integrity-checked and returned as bytes. ``None`` when the file is not a database."""
    uri = f"file:{path}?mode=ro"
    with tempfile.TemporaryDirectory(prefix="tbot-archive-") as tmpdir:
        target = Path(tmpdir) / "copy.sqlite3"
        src = sqlite3.connect(uri, uri=True, timeout=2.0)
        try:
            src.execute("PRAGMA query_only=ON")
            dst = sqlite3.connect(str(target))
            try:
                src.backup(dst)
                row = dst.execute("PRAGMA integrity_check").fetchone()
            finally:
                dst.close()
        finally:
            src.close()
        if not row or row[0] != "ok":
            raise ValueError(f"the copy of {path.name} failed PRAGMA integrity_check: {row}")
        return target.read_bytes()


_README = """LEARNING ARCHIVE (22 Nov 2026)

What this is: locked, versioned copies of the files the bot learns from (lessons.json and the other state files).
Every save of lessons.json writes a NEW file under versions/lessons.json/. A version is written once and never edited.
Only the retention step removes the oldest versions. MANIFEST.jsonl lists every event. It is append-only.

Locked means: mode 0444 and the macOS user-immutable flag (uchg). The flag stops rm, rm -rf, rename, chmod and an
os.replace over the file. It protects against an accident and against a bug in the bot. It does NOT protect against
you running `chflags -R nouchg` and deleting the folder, and it does NOT protect against a dead disk: there is no
off-machine copy yet.

Look:      python -m tbot.ops.state_archive status
           python -m tbot.ops.state_archive list lessons.json
           python -m tbot.ops.state_archive verify
Restore:   python -m tbot.ops.state_archive restore lessons.json              (dry run)
           python -m tbot.ops.state_archive restore lessons.json --apply      (the bot must be stopped)
           add --version <file name> to choose a version. The file it replaces is kept first, in quarantine/.
           Restoring a version that is NOT the newest makes the next boot hold the opening drive (lock_unreadable).
Unlock:    python -m tbot.ops.state_archive unlock --apply      (clears the flags so you can delete files; stop the bot first)
Lock:      python -m tbot.ops.state_archive lock --apply
Forget:    python -m tbot.ops.state_archive forget <name> --apply   (so a file you deleted on purpose is not restored)

To roll the feature back, see the CLAUDE.md entry "Learning archive". Clear the flags first, then remove this folder.
"""


# --------------------------------------------------------------------------- the CLI (python -m tbot.ops.state_archive)
def _cli_archive(args: argparse.Namespace) -> StateArchive:
    data_dir = args.data_dir or os.environ.get("TBOT_DATA_DIR")
    if not data_dir:
        from tbot.config import load_config  # a leaf module; the CLI is not part of the bot

        data_dir = load_config()["data_dir"]
    return StateArchive(data_dir, writer="state_archive command",
                        flags_enabled=lambda: _flags_supported())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m tbot.ops.state_archive", description=__doc__.split("\n\n")[0])
    parser.add_argument("--data-dir", default=None, help="the data folder (default: TBOT_DATA_DIR, then the configuration)")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    p_list = sub.add_parser("list")
    p_list.add_argument("name", nargs="?")
    sub.add_parser("verify")
    p_restore = sub.add_parser("restore")
    p_restore.add_argument("name")
    p_restore.add_argument("--version", default=None)
    p_restore.add_argument("--apply", action="store_true")
    p_restore.add_argument("--writers-stopped", action="store_true",
                           help="needed for a SQLite file: you stopped every other process that writes it (the nightly rule loop)")
    p_prune = sub.add_parser("prune")
    p_prune.add_argument("--apply", action="store_true")
    p_prune.add_argument("--dry-run", action="store_true")
    for each in ("lock", "unlock"):
        p = sub.add_parser(each)
        p.add_argument("--apply", action="store_true")
    p_forget = sub.add_parser("forget")
    p_forget.add_argument("name")
    p_forget.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    archive = _cli_archive(args)

    if args.command == "status":
        print(json.dumps(archive.status(), indent=2, default=str))
        return 0
    if args.command == "list":
        names = [args.name] if args.name else archive.archived_names()
        for name in names:
            for line in archive.versions(name):
                print(f"{name}  {line.get('file')}  {line.get('bytes')} B  {line.get('captured_at')}  {line.get('reason')}")
        return 0
    if args.command == "verify":
        flagged = bool(_user_flags_of(archive.manifest_path) & stat.UF_APPEND)      # a live archive is flagged: then check every version
        out = archive.verify(check_flags=flagged)
        for problem in out["problems"]:
            print("PROBLEM:", problem)
        print(f"{out['versions']} version(s) checked, {len(out['problems'])} problem(s)")
        if out.get("retired"):
            print(f"{sum(out['retired'].values())} retired version(s) of {len(out['retired'])} retired name(s) are kept as history "
                  "and were not checked (the removed model sidecar's files; not a problem)")
        return 1 if out["problems"] else 0

    needs_lock = args.command in ("restore", "prune", "lock", "unlock", "forget") and getattr(args, "apply", False)
    lock = None
    if needs_lock:
        from tbot.ops.instance_lock import (
            AlreadyRunning,
            InstanceLock,
            LockUnavailable,
            LockUnsupported,
        )

        try:
            lock = InstanceLock(archive.data_dir).acquire()
        except (AlreadyRunning, LockUnavailable, LockUnsupported) as exc:
            print(f"REFUSED: --apply needs the bot stopped, and it could not be shown to be.\n    {exc}\n    Nothing was changed.")
            return 1
    try:
        if args.command == "restore":
            tracked = archive.tracked(args.name)
            if tracked is not None and tracked.kind == "sqlite" and args.apply and not args.writers_stopped:
                print("REFUSED: this is a SQLite file, and another process (the nightly rule loop) may be writing it. Stop "
                      "every writer, then add --writers-stopped. Nothing was changed.")
                return 1
            out = archive.restore_version(args.name, args.version, apply=args.apply)
            print(out["message"])
            if not args.apply and out.get("ok"):
                print("(dry run: add --apply, with the bot stopped, to write it)")
            return 0 if out.get("ok") else 1
        if args.command == "prune":
            removed = archive.prune(apply=args.apply and not args.dry_run)
            for name, files in removed.items():
                print(f"{name}: {len(files)} version(s) {'removed' if args.apply and not args.dry_run else 'would be removed'}")
            if not removed:
                print("nothing to prune")
            return 0
        if args.command in ("lock", "unlock"):
            if not args.apply:
                print(f"dry run: {args.command} would change every version file, every quarantine file and the manifest")
                return 0
            print(f"{args.command}: {archive.set_locks(lock=args.command == 'lock')} file(s)")
            return 0
        if args.command == "forget":
            out = archive.forget(args.name, apply=args.apply)
            print(out["message"])
            return 0 if out.get("ok") else 1
    finally:
        if lock is not None:
            lock.release()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
