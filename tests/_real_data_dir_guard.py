"""No test writes into the live bot's data folder (DATA-DIR, 21 Nov 2026; widens the W2-RECORDS PD-2 guard).

N5 of the second verification of W2-RECORDS: a file `big_moves_nightly.json` appeared in the LIVE `~/.trading-bot/` at
14:29 ET on 21 Nov, written by a test. The PD-2 guard in `tests/conftest.py` wraps that ONE writer. The data folder has many
writers (the three nightly gates, `LearningLoop._write_atomically`, `Calibration.save`, the lab journal, the JSON logs ...),
and `config.DEFAULTS["data_dir"]` IS the live folder, so any test that builds a configuration with `load_config(env={})`
and runs a step that writes state is one line from this mistake. A wrapper per writer is the reactive pattern that produced
N5.

This module interposes on the Python-level calls that CHANGE a file or a folder instead, and refuses any whose target
resolves under the real data folder. The refusal is recorded and the test FAILS at teardown naming the call and the path (the
call itself is refused, so the live folder is never touched). Autouse, imported into `tests/conftest.py` by one import block.
The interposers live in `tests/_real_data_dir_guard_core.py` (standard library only), so that a child process can load them.

What it patches (`GUARDED_CALLS`, which a test keeps equal to what `install` patches): ``builtins.open`` and ``io.open``
(write, append, exclusive and update modes), ``io.FileIO`` (the same modes; it stays a class that real files are instances
of), ``os.open`` (write or create flags: this is what ``tempfile.mkstemp`` calls), ``os.replace`` and ``os.rename`` (either
end), ``os.mkdir`` (so ``os.makedirs`` and ``Path.mkdir``), ``os.unlink`` and ``os.remove`` (so ``Path.unlink``), ``os.rmdir``
(so ``Path.rmdir`` and ``os.removedirs``), ``os.truncate``, ``os.symlink`` (the new name), ``os.link`` (either end),
``shutil.rmtree``, and ``sqlite3.connect``, ``sqlite3.dbapi2.connect`` and ``_sqlite3.connect`` (a path under the real
folder, unless the URI says ``mode=ro``: the live ledger is read that way by a few tests). A call that names a file by a
folder descriptor (``dir_fd``) is placed by the descriptor's own path; one that cannot be placed is refused. Reads are never
refused.

A child process. The fixture passes the guard into a child PYTHON process that inherits the test's environment: it sets
``TBOT_GUARD_CHILD_ROOTS``, ``TBOT_GUARD_CHILD_LOG`` and ``TBOT_GUARD_CHILD_MODULE`` and puts `tests/_guard_child` (a
`sitecustomize.py`) on ``PYTHONPATH``. The child installs the same interposers and logs each refusal to a file, which the
fixture reads at teardown and turns into a failure of the test that started the child.

What it cannot see, said plainly (not covered): a child process that is not Python (git, a shell, the sqlite3 command), a
Python child started with its own environment (``env={...}`` without ``PYTHONPATH``) or with ``-I``, ``-S`` or ``-E``, or in
a repository path with a colon (``PYTHONPATH`` splits at it: run from an export, as CLAUDE.md says); writers in C (pyarrow's
parquet writer for the option book, whose folder is ``<data_dir>/parquet``); a write through an already-open connection or
file descriptor; a direct ``sqlite3.Connection(path)``; ``os.chmod`` and ``os.utime`` (metadata); a test that patches
``builtins.open`` itself. Found by the verifier of 22 Nov 2026 (not covered, and no module of ``src/`` uses them today):
``_io.open``, ``_io.FileIO`` and every ``posix.*`` call (importlib's atomic ``.pyc`` write uses them), ``tarfile`` writes
(it binds ``builtins.open`` at import), SQL ``ATTACH DATABASE`` and ``VACUUM INTO`` through a connection that was opened
elsewhere (``:memory:``), a ``file://localhost/...`` URI, ``os.mkfifo``, ``dbm`` and ``shelve`` (C writers), and a
``multiprocessing`` fork child (its refusal is enforced in the child and not reported, so the test passes). One
over-refusal: ``Path.mkdir(exist_ok=True)`` of a protected folder that already exists changes nothing and still fails
the test. The cure that needs no net is a test that never uses the real folder (a temporary ``data_dir``):
see the cycle tests of map item M3-7.

The real folder is taken from the password database, not from ``HOME`` (a test, or a guarded run, may set ``HOME`` to a
temporary folder). ``TBOT_GUARD_EXTRA_PROTECTED_DIRS`` adds folders to protect (the audit mode described there).
``_real_data_dir_for_guard`` is a fixture so the guard's own test can point it at a pretend folder.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from tests._real_data_dir_guard_core import GUARDED_CALLS, Patcher, install, resolve, sqlite_target

__all__ = ["GUARDED_CALLS", "Patcher", "_no_test_writes_under_the_real_data_dir", "_real_data_dir_for_guard", "install",
           "read_child_refusals", "real_data_dir"]

_HERE = Path(__file__).resolve().parent
_CHILD_FOLDER = _HERE / "_guard_child"
_CORE = _HERE / "_real_data_dir_guard_core.py"


def real_data_dir() -> Path:
    """The live bot's data folder, from the password database and not from HOME: ``<home of the user>/.trading-bot``."""
    import pwd

    return Path(pwd.getpwuid(os.getuid()).pw_dir) / ".trading-bot"


def _extra_protected_dirs() -> tuple[str, ...]:
    """More folders the guard protects, from ``TBOT_GUARD_EXTRA_PROTECTED_DIRS`` (``os.pathsep`` separated). It only ADDS to
    the real folder, never replaces it. It exists for an audit run with a temporary ``HOME``: the default ``data_dir`` is then
    ``$HOME/.trading-bot``, and naming that folder here makes every test that writes to the DEFAULT data folder fail by name,
    without the run ever touching the live ``~/.trading-bot``."""
    raw = os.environ.get("TBOT_GUARD_EXTRA_PROTECTED_DIRS", "")
    return tuple(os.path.realpath(each) for each in raw.split(os.pathsep) if each)


def read_child_refusals(log: Path | str) -> list[str]:
    """The refusals that child processes logged to ``log``, one text per line."""
    try:
        return [line for line in Path(log).read_text().splitlines() if line.strip()]
    except OSError:
        return []


@pytest.fixture()
def _real_data_dir_for_guard() -> Path:
    """The folder the guard calls the real one. A fixture so the guard's own test can point it at a pretend folder."""
    return real_data_dir()


# Kept for the tests that import these two names from here: the pure helpers moved to the core module.
_resolve = resolve
_sqlite_target = sqlite_target


@pytest.fixture(autouse=True)
def _no_test_writes_under_the_real_data_dir(monkeypatch, _real_data_dir_for_guard):
    """Refuse and record every call that changes something under the real data folder; fail the test at teardown.

    Yields the list of refusals so the guard can be tested (``tests/test_the_suite_never_writes_under_the_real_data_dir.py``)."""
    root = os.path.realpath(os.fspath(_real_data_dir_for_guard))
    roots = (root, *_extra_protected_dirs())
    refused: list[str] = []
    install(roots, refused, monkeypatch)
    # Pass the guard into a child Python process that inherits this environment (see the module docstring).
    fd, name = tempfile.mkstemp(prefix="tbot-guard-child-", suffix=".log")
    os.close(fd)                                   # an open descriptor per test would run the suite out of them
    child_log = Path(name)
    monkeypatch.setenv("TBOT_GUARD_CHILD_ROOTS", os.pathsep.join(roots))
    monkeypatch.setenv("TBOT_GUARD_CHILD_LOG", str(child_log))
    monkeypatch.setenv("TBOT_GUARD_CHILD_MODULE", str(_CORE))
    # APPENDED, never prepended: the session exports a colon-free `tbot` shim as the FIRST entry of PYTHONPATH and
    # `tests/test_a_child_python_imported_the_main_checkout.py` pins that (found by the first green run of the fix round).
    previous = os.environ.get("PYTHONPATH", "")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(part for part in (previous, str(_CHILD_FOLDER)) if part))
    yield refused
    refused.extend(read_child_refusals(child_log))
    child_log.unlink(missing_ok=True)
    assert not refused, f"a test wrote under the real data folder ({root}): {refused}"
