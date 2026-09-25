"""Isolation guards for the controlled-replay harness.

DESIGN §2 (`docs/audit/DESIGN-controlled-replay.md`) calls these "hard rules,
not preferences. A run that breaks any of them is void, and the harness
refuses to report it." This module is where H1-H8 are enforced in code, plus
the replay clock (§4.3) that every guarded cycle runs under.

Every guard here exists because of a stated, specific failure mode, not a
hypothetical one:

* **H1 (worktree location).** `python-dotenv`'s `find_dotenv` walks upward
  from the current directory. An arm export placed inside the repo checkout,
  or under `.claude/worktrees/`, would let that walk reach the live `.env`
  (F13), which holds Supabase, OpenRouter and Webull paper keys.
* **H2 (environment allowlist).** The arm process inherits nothing by
  default; anything beyond `PATH`, `HOME`, `TBOT_DATA_DIR`, `TZ`,
  `PYTHONHASHSEED` and the session's pinned `TBOT_*` keys is a leak the
  harness did not intend.
* **H3 (HOME / TBOT_DATA_DIR).** `data/sources.py` reads `TBOT_DATA_DIR` at
  import, and `_WEBULL_ARMED_AT_START` is fixed at import too (F13). Both
  must resolve inside scratch before `tbot` is ever imported.
* **H4 (`load_dotenv` is a no-op).** Without this, any code path that calls
  `load_dotenv()` -- directly or through `build()` -- reaches upward for a
  real `.env` the moment the arm's working directory has one in a parent,
  which H1 alone does not prevent for a *misconfigured* export path.
  `build()`'s own `load_dotenv()` is **not** `python-dotenv`'s: it is a
  hand-rolled function of the same name imported from
  `tbot.storage.postgres` (F13: "`storage/postgres.py:492` resolves `.env`
  from the working directory"), and never touches the `dotenv` package at
  all. Patching only the `dotenv` package's own functions -- this guard's
  earlier shape -- left that real call path completely unprotected, so this
  guard patches both.
* **H5 (network guard).** One arm reaching a live host would fetch data
  stamped after its own clock (lookahead) or, worse, place a call the design
  never authorised. `test_the_replay_reached_the_network` is the regression
  guard.
* **H7 (one clean interpreter per arm).** F12 measured that the repo's own
  `.venv` carries an editable `.pth` pinned to HEAD's `src`, so *any*
  interpreter using it imports HEAD regardless of `PYTHONPATH`. An arm that
  picked up the wrong export's code would silently compare the wrong
  behaviour.
* **H8 (no future data).** "Only the orchestrator holds the recording... The
  fill oracle also runs in the orchestrator, so no arm process ever holds a
  byte stamped after its clock" (§2). This is the check "at the arm end"
  that §4.3 requires for every `CYCLE` message.
* **H9's write half.** "The orchestrator checks the mtimes and sizes under
  `~/.trading-bot` and the repo tree before and after the run. Any change
  voids the run."
* **The live ledger.** CLAUDE.md: "The live ledger ... may be opened ONLY as
  mode=ro." `open_live_ledger_readonly` is the one way this module permits
  opening it, and `assert_connection_is_readonly` is the check that would
  catch a caller who opened it plainly instead.
* **The replay clock (§4.3).** "Every wall-clock read ... is frozen to `at`
  ... for the whole cycle." CLAUDE.md also requires every timestamp to be
  timezone-aware, so the clock refuses a naive instant rather than guessing a
  zone.

Scope note (CR-2a): this module owns H1-H8, the write half of H9, the ledger
guard, and the §4.3 wall clock only. The per-SHA seam probe, the arm process
and runner, and the §4.4 monotonic-deadline handling are a later wave and are
not implemented here.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import socket
import sqlite3
import traceback
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from freezegun import freeze_time

__all__ = [
    "BASE_ALLOWED_ENV_KEYS",
    "EnvironmentLeak",
    "ForeignCodeImported",
    "FutureDataHeld",
    "IsolationViolation",
    "LedgerOpenedWritable",
    "NaiveReplayClock",
    "ReplayNetworkAttempt",
    "ScratchWriteGuard",
    "ScratchWriteViolation",
    "WorktreeInsideRepo",
    "assert_connection_is_readonly",
    "assert_environment_allowlisted",
    "assert_export_outside_repo",
    "assert_home_and_data_dir_in_scratch",
    "assert_no_future_data",
    "assert_replay_instant",
    "assert_tbot_imported_from",
    "dotenv_disabled",
    "frozen_clock",
    "network_guard",
    "open_live_ledger_readonly",
]


# --------------------------------------------------------------- exceptions
class IsolationViolation(RuntimeError):
    """Base for every violation an isolation guard in this module can raise.

    Per §2: "A run that breaks any of them is void, and the harness refuses
    to report it." Callers outside this module should let these propagate
    rather than catching and degrading, because a cycle that raised one of
    these was never a valid cycle to record.
    """


class WorktreeInsideRepo(IsolationViolation):
    """H1: an arm's source export was created inside the repo tree."""


class EnvironmentLeak(IsolationViolation):
    """H2: the arm's environment held a key outside its pinned allowlist."""


class ForeignCodeImported(IsolationViolation):
    """H7: the running `tbot` was not loaded from this arm's own export."""


class ReplayNetworkAttempt(IsolationViolation):
    """H5: an arm process tried to reach the network.

    One attempt on any cycle voids the segment; it is not counted as a stage
    error (§2).
    """

    def __init__(self, call: str, args: tuple[Any, ...], stack: str):
        self.call = call
        self.args = args
        self.stack = stack
        super().__init__(f"replay reached the network via {call}{args!r}\n{stack}")


class ScratchWriteViolation(IsolationViolation):
    """H9 (write half): something changed outside the run's declared scratch."""


class LedgerOpenedWritable(IsolationViolation):
    """The live ledger was connected to without `mode=ro`."""


class FutureDataHeld(IsolationViolation):
    """H8: an arm process held an input stamped after its own clock."""


class NaiveReplayClock(IsolationViolation):
    """CLAUDE.md: "a naive datetime is an error, not a default-to-UTC.\""""


# ---------------------------------------------------------- H1: worktree
_FORBIDDEN_EXPORT_SUBSTRINGS = (".claude/worktrees",)


def assert_export_outside_repo(export_dir: Path, repo_root: Path) -> None:
    """H1: "Arm worktrees live OUTSIDE the repo."

    Raises :class:`WorktreeInsideRepo` if ``export_dir`` is the repo root, is
    nested under it, or sits under a `.claude/worktrees/` segment anywhere
    (which would itself be nested under some checkout, just not necessarily
    the one passed as ``repo_root``).
    """
    export_dir = Path(export_dir).resolve()
    repo_root = Path(repo_root).resolve()

    reasons = []
    if export_dir == repo_root or repo_root in export_dir.parents:
        reasons.append(f"inside the repo tree {repo_root}")
    posix = export_dir.as_posix()
    for bad in _FORBIDDEN_EXPORT_SUBSTRINGS:
        if bad in posix:
            reasons.append(f"under a {bad!r} segment")
    if reasons:
        raise WorktreeInsideRepo(
            f"H1: arm export {export_dir} must live outside the repo: "
            + "; ".join(reasons)
        )


# ------------------------------------------------------- H2: env allowlist
BASE_ALLOWED_ENV_KEYS = frozenset({"PATH", "HOME", "TBOT_DATA_DIR", "TZ", "PYTHONHASHSEED"})


def assert_environment_allowlisted(
    env: Mapping[str, str], pinned_tbot_keys: Iterable[str] = ()
) -> None:
    """H2: "The allowlist is `PATH`..., and the pinned per-session `TBOT_*` keys."

    ``pinned_tbot_keys`` must themselves all be `TBOT_*`-prefixed -- a caller
    passing something else is not "pinning a session key", it is trying to
    widen the allowlist, and that is rejected the same as an unlisted key.
    """
    pinned = list(pinned_tbot_keys)
    not_tbot = [k for k in pinned if not k.startswith("TBOT_")]
    if not_tbot:
        raise EnvironmentLeak(
            "H2: pinned_tbot_keys must all be TBOT_*-prefixed, got: "
            + ", ".join(sorted(not_tbot))
        )
    allowed = BASE_ALLOWED_ENV_KEYS | set(pinned)
    extra = sorted(set(env) - allowed)
    if extra:
        raise EnvironmentLeak(
            "H2: arm environment carried keys outside the allowlist: " + ", ".join(extra)
        )


# ------------------------------------------------ H3: HOME / TBOT_DATA_DIR
def assert_home_and_data_dir_in_scratch(home: Path, data_dir: Path, scratch_root: Path) -> None:
    """H3: "Both are set before any `tbot` import... `~/.trading-bot`
    therefore resolves inside scratch."

    Must be checked (and both env vars set) before `tbot` is imported: F13
    notes `data/sources.py` reads `TBOT_DATA_DIR` at import time.
    """
    scratch_root = Path(scratch_root).resolve()
    for label, value in (("HOME", home), ("TBOT_DATA_DIR", data_dir)):
        resolved = Path(value).resolve()
        if resolved != scratch_root and scratch_root not in resolved.parents:
            raise IsolationViolation(
                f"H3: {label}={resolved} is not inside the scratch root "
                f"{scratch_root}"
            )


# ----------------------------------------------------- H4: dotenv is inert
@contextlib.contextmanager
def dotenv_disabled():
    """H4: "The runner replaces `dotenv.load_dotenv` and `dotenv.find_dotenv`
    before importing `tbot`."

    Must be entered before the first `tbot` import in the arm process, since
    `build()` calls `load_dotenv()` (F13). Restores the originals on exit,
    including on an exception, so it is safe to nest around a whole segment.

    **`build()` does not call `python-dotenv`.** It calls a hand-rolled
    function of the same name imported by name from `tbot.storage.postgres`
    (``from tbot.storage.postgres import ..., load_dotenv, ...`` at the top
    of `app.py`), which reads a literal ``.env`` relative to the current
    working directory with plain file I/O and has no relation whatsoever to
    the `dotenv` PyPI package. Patching only `dotenv.load_dotenv` /
    `dotenv.find_dotenv` therefore leaves `build()`'s actual `.env` loader
    completely unguarded, so this also patches
    `tbot.storage.postgres.load_dotenv` on the module itself.

    That import is safe to do here, before the arm's own `tbot.app` /
    `tbot.data.sources` are ever touched: `tbot.storage.postgres` pulls in
    only `tbot.storage.db` and `tbot.config`, neither of which reads
    `TBOT_DATA_DIR` or arms anything at import time (that happens in
    `tbot.data.sources` and `tbot.app`, which this guard never imports).
    Patching the module attribute here -- before the arm process performs
    its own first `import tbot` / `from tbot.storage.postgres import
    load_dotenv` -- is what makes the patch visible to that later `from
    ... import` statement: it binds to whatever `tbot.storage.postgres`
    holds *at the time it runs*, which is this no-op for as long as the
    guard is active.

    If `tbot.storage.postgres` cannot be imported at all (an arm export from
    a SHA old enough to lack the module), that half of the guard is skipped
    silently -- there is nothing on that SHA for it to protect -- and only
    the `dotenv` package patch applies.
    """
    import dotenv

    original_load_dotenv = dotenv.load_dotenv
    original_find_dotenv = dotenv.find_dotenv

    def _load_dotenv_noop(*_args: Any, **_kwargs: Any) -> bool:
        return False

    def _find_dotenv_noop(*_args: Any, **_kwargs: Any) -> str:
        return ""

    dotenv.load_dotenv = _load_dotenv_noop
    dotenv.find_dotenv = _find_dotenv_noop

    postgres_module: Any = None
    original_postgres_load_dotenv: Any = None
    try:
        import tbot.storage.postgres as postgres_module
    except ImportError:
        postgres_module = None

    if postgres_module is not None and hasattr(postgres_module, "load_dotenv"):
        original_postgres_load_dotenv = postgres_module.load_dotenv

        def _postgres_load_dotenv_noop(*_args: Any, **_kwargs: Any) -> int:
            return 0

        postgres_module.load_dotenv = _postgres_load_dotenv_noop
    else:
        postgres_module = None

    try:
        yield
    finally:
        dotenv.load_dotenv = original_load_dotenv
        dotenv.find_dotenv = original_find_dotenv
        if postgres_module is not None:
            postgres_module.load_dotenv = original_postgres_load_dotenv


# -------------------------------------------------------- H5: no network
@contextlib.contextmanager
def network_guard():
    """H5: "A socket guard fails the run on any connect... every attempt is
    logged with its stack."

    Patches `socket.socket.connect`, `socket.socket.connect_ex`,
    `socket.create_connection` and `socket.getaddrinfo` so that any call
    raises :class:`ReplayNetworkAttempt` instead of touching a real socket.
    Yields the list of attempts recorded so far (appended to in place, so a
    reference taken at entry stays valid for the whole block).
    """
    attempts: list[dict[str, Any]] = []
    originals: dict[str, Any] = {
        "socket.connect": socket.socket.connect,
        "socket.connect_ex": socket.socket.connect_ex,
        "create_connection": socket.create_connection,
        "getaddrinfo": socket.getaddrinfo,
    }

    def _blocked(name: str):
        def _wrapper(*args: Any, **_kwargs: Any) -> Any:
            stack = "".join(traceback.format_stack())
            attempts.append({"call": name, "args": args[1:], "stack": stack})
            raise ReplayNetworkAttempt(name, args[1:], stack)

        return _wrapper

    socket.socket.connect = _blocked("socket.socket.connect")
    socket.socket.connect_ex = _blocked("socket.socket.connect_ex")
    socket.create_connection = _blocked("socket.create_connection")
    socket.getaddrinfo = _blocked("socket.getaddrinfo")
    try:
        yield attempts
    finally:
        socket.socket.connect = originals["socket.connect"]
        socket.socket.connect_ex = originals["socket.connect_ex"]
        socket.create_connection = originals["create_connection"]
        socket.getaddrinfo = originals["getaddrinfo"]


# --------------------------------------------------- H7: one interpreter
def assert_tbot_imported_from(export_dir: Path, tbot_module: Any = None) -> None:
    """H7: "on start asserts that `tbot.__file__` is inside its own export"
    (F12).

    ``tbot_module`` defaults to importing the real `tbot` package; a caller
    may inject a stand-in module object (anything with a `__file__`) to test
    the check itself without depending on where this interpreter's own
    `tbot` happens to live.
    """
    if tbot_module is None:
        import tbot as tbot_module  # local import: never at this module's import time

    module_file = Path(tbot_module.__file__).resolve()
    export_dir = Path(export_dir).resolve()
    if module_file != export_dir and export_dir not in module_file.parents:
        raise ForeignCodeImported(
            f"H7: tbot was loaded from {module_file}, which is not inside "
            f"this arm's own export {export_dir}"
        )


# --------------------------------------------- H9 (write half): scratch
def _snapshot_tree(root: Path) -> dict[str, tuple[int, int]]:
    root = Path(root)
    if not root.exists():
        return {}
    snapshot: dict[str, tuple[int, int]] = {}
    for path in root.rglob("*"):
        if not path.is_file():
            continue
        try:
            stat_result = path.stat()
        except OSError:
            continue
        snapshot[str(path)] = (stat_result.st_size, stat_result.st_mtime_ns)
    return snapshot


class ScratchWriteGuard:
    """H9: "The orchestrator checks the mtimes and sizes under
    `~/.trading-bot` and the repo tree before and after the run. Any change
    voids the run."

    Snapshots size and mtime of every file under each of ``watched_roots`` on
    entry. On a clean exit, any file under a watched root that was added,
    removed or changed -- and is not itself under one of ``scratch_roots``,
    where writes are expected -- raises :class:`ScratchWriteViolation`. An
    exception already in flight is left to propagate untouched; a run that
    already failed does not also need a spurious write-guard verdict.
    """

    def __init__(self, watched_roots: Sequence[Path], scratch_roots: Sequence[Path]):
        self.watched_roots = [Path(r) for r in watched_roots]
        self.scratch_roots = [Path(r).resolve() for r in scratch_roots]
        self._before: dict[str, tuple[int, int]] = {}

    def _in_scratch(self, path_str: str) -> bool:
        path = Path(path_str)
        return any(scratch == path or scratch in path.parents for scratch in self.scratch_roots)

    def __enter__(self) -> ScratchWriteGuard:
        self._before = {}
        for root in self.watched_roots:
            self._before.update(_snapshot_tree(root))
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if exc_type is not None:
            return
        after: dict[str, tuple[int, int]] = {}
        for root in self.watched_roots:
            after.update(_snapshot_tree(root))

        changed = sorted(
            path
            for path, value in after.items()
            if not self._in_scratch(path) and self._before.get(path) != value
        )
        removed = sorted(
            path
            for path in self._before
            if path not in after and not self._in_scratch(path)
        )
        offenders = changed + removed
        if offenders:
            shown = offenders[:20]
            more = f" (+{len(offenders) - 20} more)" if len(offenders) > 20 else ""
            raise ScratchWriteViolation(
                "H9: files changed outside scratch during the run: "
                + ", ".join(shown)
                + more
            )


# ------------------------------------------------------------ live ledger
def open_live_ledger_readonly(path: Path) -> sqlite3.Connection:
    """The one way this design permits opening the live ledger.

    CLAUDE.md: "The live ledger ... may be opened ONLY as mode=ro." A plain
    `sqlite3.connect(path)` opens it writable even if the caller never issues
    a write, so this always builds the `mode=ro` URI and then proves the
    result really is read-only before handing it back.
    """
    uri = f"file:{Path(path).resolve()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    assert_connection_is_readonly(conn)
    return conn


def assert_connection_is_readonly(conn: sqlite3.Connection) -> None:
    """Prove a connection cannot write, by attempting a write and requiring
    it to fail.

    This is the check that would catch the mistake of opening the live
    ledger with a plain path (writable) instead of the `mode=ro` URI: on a
    writable connection the probe write below would succeed, and this raises
    :class:`LedgerOpenedWritable` instead of silently returning.
    """
    try:
        conn.execute("CREATE TABLE __isolation_write_probe__ (x)")
    except sqlite3.OperationalError:
        return
    else:
        conn.execute("DROP TABLE __isolation_write_probe__")
        conn.rollback()
        raise LedgerOpenedWritable(
            "the ledger connection accepted a write; it was not opened mode=ro"
        )


# --------------------------------------------- H8: no future data, clock
def assert_replay_instant(at: dt.datetime) -> None:
    """CLAUDE.md: "Every timestamp is timezone-aware. A naive datetime is an
    error, not a default-to-UTC."
    """
    if not isinstance(at, dt.datetime):
        raise NaiveReplayClock(f"replay instant must be a datetime, got {at!r}")
    if at.tzinfo is None or at.tzinfo.utcoffset(at) is None:
        raise NaiveReplayClock(
            f"replay instant {at!r} is naive; every timestamp must be "
            "timezone-aware"
        )


def assert_no_future_data(items: Iterable[Mapping[str, Any]], at: dt.datetime) -> None:
    """H8: "Every `inputs` item carries a `visible_at`. The runner rejects
    any item with `visible_at > at`; that is the H8 check at the arm end."

    An item with no `visible_at` key is not this guard's concern (some input
    kinds, like operator config, are pinned per session rather than served
    per cycle) and is passed over.
    """
    assert_replay_instant(at)
    offenders = []
    for item in items:
        visible_at = item.get("visible_at") if isinstance(item, Mapping) else None
        if visible_at is None:
            continue
        assert_replay_instant(visible_at)
        if visible_at > at:
            offenders.append(item)
    if offenders:
        raise FutureDataHeld(
            f"H8: {len(offenders)} input item(s) carried visible_at after "
            f"the cycle clock {at.isoformat()}: "
            + "; ".join(repr(item) for item in offenders[:5])
        )


@contextlib.contextmanager
def frozen_clock(at: dt.datetime):
    """§4.3: "Every wall-clock read ... is frozen to `at` ... for the whole
    cycle."

    Uses `freezegun`'s `tick=False` so nothing advances on its own; the
    §4.4 monotonic-deadline budget is a separate, explicit mechanism owned by
    the arm runner, not this clock. Rejects a naive ``at`` up front rather
    than freezing to an implicitly-UTC instant.
    """
    assert_replay_instant(at)
    with freeze_time(at, tick=False):
        yield
